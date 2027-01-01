import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def _tool_binary(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    catalog = yaml.safe_load((REPO_ROOT / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    os_name = "darwin" if platform.system().lower() == "darwin" else "linux"
    arch = "arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "amd64"
    cached = REPO_ROOT / f"deploy/tools/{os_name}-{arch}/{name}-{catalog['tools'][name]['version']}"
    if cached.is_file():
        return str(cached)
    pytest.fail(f"{name} CLI is required (run ./deploy/tools/download.py or install {name})")


def render_chart(chart_name: str, values: dict):
    chart = REPO_ROOT / "deploy/charts" / chart_name
    merged = {"image": f"registry.local/test/{chart_name}:0.2.0", **values}
    result = subprocess.run(
        [_tool_binary("helm"), "template", f"test-{chart_name}", str(chart), "-n", "honey", "-f", "-"],
        input=yaml.safe_dump(merged),
        text=True,
        capture_output=True,
        check=True,
    )
    return {(r["kind"], r["metadata"]["name"]): r for r in yaml.safe_load_all(result.stdout) if r}


@pytest.mark.parametrize("chart", ["backend", "frontend", "otel"])
def test_local_charts_require_explicit_image(chart):
    res = subprocess.run(
        [_tool_binary("helm"), "template", f"test-{chart}", str(REPO_ROOT / "deploy/charts" / chart)],
        text=True,
        capture_output=True,
    )
    assert res.returncode != 0
    assert "image is required" in res.stderr


@pytest.mark.parametrize("node_port", [1, 28080, 65535])
def test_frontend_and_backend_preserve_custom_node_port(node_port):
    fe = render_chart("frontend", {"service": {"type": "NodePort", "nodePort": node_port}})
    assert fe["Service", "frontend"]["spec"]["ports"][0]["nodePort"] == node_port
    be = render_chart("backend", {"service": {"type": "NodePort", "nodePort": node_port}})
    assert be["Service", "backend"]["spec"]["ports"][0]["nodePort"] == node_port


@pytest.fixture(scope="module")
def backend_manifests():
    return render_chart("backend", {})


@pytest.fixture(scope="module")
def collector_resources():
    manifests = render_chart("otel", {})
    return {kind: r for (kind, name), r in manifests.items() if name in {"otel-collector", "otel-data"}}


def test_backend_overrides():
    image = "registry.local/demo/fastapi-demo:0.2.0"
    resources = render_chart(
        "backend",
        {
            "image": image,
            "existingSecret": "site-secret",
            "dbSecret": {"name": "custom-db", "key": "DB_URL"},
            "replicaCount": 2,
            "service": {"type": "NodePort", "nodePort": 31080},
            "env": {"POOL_SIZE": "12", "OPENAPI_URL": "", "FUTURE_OPTION": "true", "no_proxy": "localhost"},
        },
    )
    assert resources["Service", "backend"]["spec"]["ports"][0]["nodePort"] == 31080
    backend = resources["Deployment", "backend"]["spec"]
    assert backend["replicas"] == 2
    env = {var["name"]: var for var in backend["template"]["spec"]["containers"][0]["env"]}
    assert env["POOL_SIZE"]["value"] == "12"
    assert env["OPENAPI_URL"]["value"] == ""
    assert env["FUTURE_OPTION"]["value"] == "true"
    assert env["DB_URL"]["valueFrom"]["secretKeyRef"] == {"name": "custom-db", "key": "DB_URL"}
    assert env["SECRET_KEY"]["valueFrom"]["secretKeyRef"] == {"name": "site-secret", "key": "SECRET_KEY"}
    assert env["no_proxy"]["value"] == "localhost"
    assert "REDIS_URL" not in env
    job = resources["Job", "backend-migration"]["spec"]["template"]["spec"]["containers"][0]
    assert job["env"] == [env["DB_URL"]]
    for (kind, _), resource in resources.items():
        if kind in {"Job", "Deployment"}:
            pod = resource["spec"]["template"]["spec"]
            for container in pod.get("initContainers", []) + pod["containers"]:
                assert container["image"] == image
                assert container["imagePullPolicy"] == "IfNotPresent"


def test_devspace_image_is_shared_by_backend_and_migration(backend_manifests):
    image = "registry.local/dev/fastapi-demo:manual-build"
    selector = {"kubernetes.io/arch": "amd64"}
    dev = render_chart("backend", {"image": image, "replicaCount": 1, "nodeSelector": selector})
    for key in (("Deployment", "backend"), ("Job", "backend-migration")):
        pod = dev[key]["spec"]["template"]["spec"]
        assert pod["containers"][0]["image"] == image
        assert pod["nodeSelector"] == selector
        assert "nodeSelector" not in backend_manifests[key]["spec"]["template"]["spec"]


def test_frontend_release_is_decoupled_from_migration():
    image = "registry.local/demo/fastapi-demo-frontend:0.2.0"
    fe = render_chart("frontend", {"image": image, "replicaCount": 3})
    assert all(kind != "Job" for kind, _ in fe), "Frontend upgrade must never trigger database migration hooks"
    dep = fe["Deployment", "frontend"]["spec"]
    assert dep["replicas"] == 3
    container = dep["template"]["spec"]["containers"][0]
    assert container["image"] == image
    assert container["readinessProbe"]["httpGet"] == {"path": "/healthz", "port": 8080}


def test_frontend_clusterip_override_omits_default_node_port():
    fe = render_chart("frontend", {"service": {"type": "ClusterIP"}})
    svc = fe["Service", "frontend"]["spec"]
    assert svc["type"] == "ClusterIP"
    assert "nodePort" not in svc["ports"][0]


def test_all_local_workloads_declare_non_root_security_context(backend_manifests, collector_resources):
    expected_pod = {
        "runAsNonRoot": True,
        "runAsUser": 10001,
        "runAsGroup": 10001,
        "seccompProfile": {"type": "RuntimeDefault"},
    }
    expected_container = {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
    }
    fe = render_chart("frontend", {})
    for pod_spec in (
        backend_manifests["Deployment", "backend"]["spec"]["template"]["spec"],
        backend_manifests["Job", "backend-migration"]["spec"]["template"]["spec"],
        fe["Deployment", "frontend"]["spec"]["template"]["spec"],
        collector_resources["Deployment"]["spec"]["template"]["spec"],
    ):
        for key, value in expected_pod.items():
            assert pod_spec["securityContext"][key] == value
        for container in pod_spec["containers"]:
            assert container["securityContext"] == expected_container

    otel_dep = collector_resources["Deployment"]
    assert otel_dep["metadata"]["labels"] == {"app": "otel-collector"}
    otel_container = otel_dep["spec"]["template"]["spec"]["containers"][0]
    assert otel_container["ports"] == [{"containerPort": 4318}, {"containerPort": 13133}]
    conf_mount = next(m for m in otel_container["volumeMounts"] if m["name"] == "config")
    assert conf_mount["readOnly"] is True


@pytest.mark.parametrize("chart", ["backend", "frontend"])
def test_optional_pod_settings_can_be_unset(chart):
    values = {"nodeSelector": None, "resources": None}
    if chart == "backend":
        values["env"] = None
    pod = render_chart(chart, values)["Deployment", chart]["spec"]["template"]["spec"]
    assert "nodeSelector" not in pod
    container = pod["containers"][0]
    assert "resources" not in container
    if chart == "backend":
        assert {"DB_URL", "SECRET_KEY", "OTEL_EXPORTER_OTLP_ENDPOINT"} <= {v["name"] for v in container["env"]}


def test_unset_otel_storage_class_uses_cluster_default():
    otel = render_chart("otel", {"storageClass": None, "resources": None})
    assert "storageClassName" not in otel["PersistentVolumeClaim", "otel-data"]["spec"]
    assert "resources" not in otel["Deployment", "otel-collector"]["spec"]["template"]["spec"]["containers"][0]


def test_partial_resources_override_preserves_defaults():
    be = render_chart("backend", {"resources": {"requests": {"cpu": "150m"}}})
    assert be["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]["resources"] == {
        "requests": {"cpu": "150m", "memory": "512Mi"},
        "limits": {"cpu": "1000m", "memory": "2Gi"},
    }
    fe = render_chart("frontend", {"resources": {"requests": {"cpu": "150m"}}})
    assert fe["Deployment", "frontend"]["spec"]["template"]["spec"]["containers"][0]["resources"] == {
        "requests": {"cpu": "150m", "memory": "64Mi"},
        "limits": {"cpu": "500m", "memory": "256Mi"},
    }
    otel = render_chart("otel", {"resources": {"requests": {"cpu": "150m"}}})
    assert otel["Deployment", "otel-collector"]["spec"]["template"]["spec"]["containers"][0]["resources"] == {
        "requests": {"cpu": "150m", "memory": "128Mi"},
        "limits": {"cpu": "500m", "memory": "512Mi"},
    }


def test_backend_immutable_image():
    be_digest = "sha256:" + "b" * 64
    fe_digest = "sha256:" + "c" * 64
    be_img = f"registry.local/demo/fastapi-demo:abc123def456@{be_digest}"
    fe_img = f"registry.local/demo/fastapi-demo-frontend:fedcba654321@{fe_digest}"
    res = render_chart("backend", {"image": be_img})
    api = res["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]
    mig = res["Job", "backend-migration"]["spec"]["template"]["spec"]["containers"][0]
    assert api["image"] == mig["image"] == be_img
    assert mig["command"] == ["alembic", "upgrade", "head"]

    fe = render_chart("frontend", {"image": fe_img})
    assert fe["Deployment", "frontend"]["spec"]["template"]["spec"]["containers"][0]["image"] == fe_img


def test_kubernetes_readiness_probe_uses_health(backend_manifests):
    assert backend_manifests["Deployment", "backend"]["spec"]["replicas"] == 4
    container = backend_manifests["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]
    probe = container["readinessProbe"]["httpGet"]
    assert probe["path"] == "/health"
    assert probe["port"] == container["ports"][0]["containerPort"] == 8000


def test_kubernetes_migration_uses_backend_image_and_database(backend_manifests):
    backend = backend_manifests["Deployment", "backend"]
    job = backend_manifests["Job", "backend-migration"]
    assert job["apiVersion"] == "batch/v1"
    assert job["kind"] == "Job"
    assert job["metadata"]["name"] == "backend-migration"
    assert job["metadata"]["namespace"] == backend["metadata"]["namespace"] == "honey"
    hooks = job["metadata"]["annotations"]
    assert hooks["helm.sh/hook"] == "pre-install,pre-upgrade"
    assert hooks["helm.sh/hook-delete-policy"] == "before-hook-creation,hook-succeeded"
    assert job["spec"]["backoffLimit"] == 0
    pod = job["spec"]["template"]["spec"]
    assert pod["restartPolicy"] == "Never"
    (migration,) = pod["containers"]
    api = backend["spec"]["template"]["spec"]["containers"][0]
    assert migration["image"] == api["image"]
    assert migration["env"] == [next(var for var in api["env"] if var["name"] == "DB_URL")]
    assert migration["command"] == ["alembic", "upgrade", "head"]


def test_only_kubernetes_enables_telemetry(backend_manifests, collector_resources):
    assert "OTEL_" not in (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    backend = backend_manifests["Deployment", "backend"]
    container = backend["spec"]["template"]["spec"]["containers"][0]
    assert container["command"][0] == "opentelemetry-instrument"
    assert "--no-access-log" not in container["args"]
    env = {var["name"]: var["value"] for var in container["env"] if "value" in var and var["name"].startswith("OTEL_")}
    assert env["OTEL_PYTHON_LOG_HANDLER_LEVEL"] == "error"
    assert env["OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE"] == "delta"

    resources = collector_resources
    pod = resources["Deployment"]["spec"]["template"]["spec"]
    service = resources["Service"]
    port = service["spec"]["ports"][0]
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == f"http://{service['metadata']['name']}:{port['port']}"
    target_port = port.get("targetPort", port["port"])
    assert target_port == 4318
    collector_container = pod["containers"][0]
    assert "startupProbe" not in collector_container
    assert collector_container["readinessProbe"] == {
        "httpGet": {"path": "/", "port": 13133},
        "periodSeconds": 30,
        "timeoutSeconds": 3,
    }
    assert "initContainers" not in pod
    assert {v["name"] for v in pod["volumes"]} == {"config", "data"}
    assert {v["name"] for v in collector_container["volumeMounts"]} == {"config", "data"}
    assert service["spec"]["ports"] == [{"port": 4318}]
    data = next(m for m in collector_container["volumeMounts"] if m["name"] == "data")
    assert data["mountPath"] == collector_container["workingDir"] == "/data"
    config = resources["ConfigMap"]
    assert any(v.get("configMap", {}).get("name") == config["metadata"]["name"] for v in pod["volumes"])
    collector = yaml.safe_load(config["data"]["otel-collector.yaml"])
    assert collector["extensions"]["health_check"]["endpoint"] == "0.0.0.0:13133"
    assert "health_check" in collector["service"]["extensions"]
    assert collector["receivers"]["otlp"]["protocols"]["http"]["endpoint"] == "0.0.0.0:4318"
    assert "file/logs" in collector["service"]["pipelines"]["logs"]["exporters"]


def test_collector_deployment_tracks_config_checksum(collector_resources):
    annotations = collector_resources["Deployment"]["spec"]["template"]["metadata"]["annotations"]
    assert re.fullmatch(r"[0-9a-f]{64}", annotations["checksum/config"])


def test_collector_uses_one_mounted_pattern_for_log_bodies_and_attributes(collector_resources):
    resources = collector_resources
    pod = resources["Deployment"]["spec"]["template"]["spec"]
    config = resources["ConfigMap"]
    volume = next(v for v in pod["volumes"] if v.get("configMap", {}).get("name") == config["metadata"]["name"])
    mount = next(m for m in pod["containers"][0]["volumeMounts"] if m["name"] == volume["name"])
    pattern = config["data"]["credentials.pattern"]
    assert pattern
    assert pattern == pattern.strip()
    reference = "${file:" + mount["mountPath"] + "/credentials.pattern}"
    collector = yaml.safe_load(config["data"]["otel-collector.yaml"])
    statements = collector["processors"]["transform"]["log_statements"]
    deletion = next(stmt for stmt in statements if stmt.startswith("delete_matching_keys(log.attributes, "))
    key_pattern = yaml.safe_load(deletion.split(", ", 1)[1][:-1])
    for key in ("token", "Authorization", "X-API-Key", "auth.access_token", "user[password]"):
        assert re.search(key_pattern, key)
    for key in ("token_count", "exception.stacktrace", "request_id"):
        assert not re.search(key_pattern, key)
    for target in ("log.body", "log.attributes"):
        assert any(target in stmt and reference in stmt for stmt in statements)


def test_collector_retention_fits_the_shared_volume(collector_resources):
    resources = collector_resources
    collector = yaml.safe_load(resources["ConfigMap"]["data"]["otel-collector.yaml"])
    assert resources["PersistentVolumeClaim"]["spec"]["resources"]["requests"]["storage"] == "4Gi"
    total_mib = 0
    for signal in ("traces", "metrics", "logs"):
        rotation = collector["exporters"][f"file/{signal}"]["rotation"]
        assert rotation["max_days"] == 14
        assert rotation["max_backups"] > 0
        total_mib += rotation["max_megabytes"] * (rotation["max_backups"] + 1)
    assert total_mib == 1920
    assert total_mib < 4 * 1024


def test_otel_chart_has_no_duplicate_image_version():
    path = REPO_ROOT / "deploy/charts/otel"
    values = yaml.safe_load((path / "values.yaml").read_text())
    chart_meta = yaml.safe_load((path / "Chart.yaml").read_text())
    assert values["image"] == ""
    assert "probeImage" not in values
    assert "appVersion" not in chart_meta


def test_deploy_scripts_syntax_and_release_manifest():
    subprocess.run(["bash", "-n", str(REPO_ROOT / "deploy/install.sh")], check=True)
    catalog = yaml.safe_load((REPO_ROOT / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    assert catalog["deps"]["localCharts"] == ["otel"]
    assert {c["name"] for c in catalog["deps"]["externalCharts"]} == {"cloudnative-pg", "cluster"}
    assert all(len(c["sha256"]) == 64 for c in catalog["deps"]["externalCharts"])
    assert set(catalog["deps"]["images"]) == {"cnpg", "postgresql", "otel"}
    assert all(
        meta["registry"] in {"docker.io", "ghcr.io"}
        and re.fullmatch(r"sha256:[0-9a-f]{64}", meta["amd64"])
        and re.fullmatch(r"sha256:[0-9a-f]{64}", meta["arm64"])
        for meta in catalog["deps"]["images"].values()
    )
    assert catalog["app"]["localCharts"] == ["backend", "frontend"]
    assert "helm-diff" in catalog["plugins"]
    for kind in ("deps", "app"):
        assert (REPO_ROOT / f"deploy/helmfile/{kind}.yaml.gotmpl").is_file()


def test_package_extracts_workload_images_and_cnpg_cluster():
    import importlib.util

    spec = importlib.util.spec_from_file_location("deploy_package", REPO_ROOT / "deploy/package.py")
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    rendered = yaml.safe_dump_all(
        [
            {
                "apiVersion": "postgresql.cnpg.io/v1",
                "kind": "Cluster",
                "metadata": {"name": "demo-pg"},
                "spec": {"imageName": "registry.check/offline/cloudnative-pg/postgresql:18.7-standard-trixie"},
            },
            {
                "apiVersion": "batch/v1",
                "kind": "CronJob",
                "metadata": {"name": "nightly-cleanup"},
                "spec": {
                    "jobTemplate": {
                        "spec": {
                            "template": {"spec": {"containers": [{"image": "registry.check/offline/archive:0.2.0"}]}}
                        }
                    }
                },
            },
            {
                "apiVersion": "batch/v1",
                "kind": "Job",
                "metadata": {"name": "migration", "annotations": {"helm.sh/hook": "pre-install,pre-upgrade"}},
                "spec": {
                    "template": {"spec": {"containers": [{"image": "registry.check/offline/fastapi-demo:0.2.0"}]}}
                },
            },
        ]
    )
    assert {ref for doc in yaml.safe_load_all(rendered) for ref in mod._iter_images(doc)} == {
        "registry.check/offline/archive:0.2.0",
        "registry.check/offline/cloudnative-pg/postgresql:18.7-standard-trixie",
        "registry.check/offline/fastapi-demo:0.2.0",
    }


@pytest.mark.parametrize("chart", ["backend", "frontend", "otel"])
def test_numeric_namespace_remains_a_string(chart):
    out = subprocess.check_output(
        [
            _tool_binary("helm"),
            "template",
            "test",
            REPO_ROOT / "deploy/charts" / chart,
            "-n",
            "123",
            "--set",
            f"image=registry.local/test/{chart}:1",
        ],
        text=True,
    )
    assert {doc["metadata"]["namespace"] for doc in yaml.safe_load_all(out) if doc} == {"123"}


@pytest.mark.parametrize("chart", ["backend", "frontend"])
def test_quantity_exponents(chart):
    out = subprocess.check_output(
        [
            _tool_binary("helm"),
            "template",
            "test",
            REPO_ROOT / "deploy/charts" / chart,
            "--set",
            f"image=registry.local/test/{chart}:1",
            "--set-string",
            "resources.requests.memory=129e6",
        ],
        text=True,
    )
    pod = next(d for d in yaml.safe_load_all(out) if d["kind"] == "Deployment")["spec"]["template"]["spec"]
    assert pod["containers"][0]["resources"]["requests"]["memory"] == "129e6"

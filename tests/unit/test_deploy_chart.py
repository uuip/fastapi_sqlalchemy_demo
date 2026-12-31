import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def render_chart(values):
    if shutil.which("helm") is None:
        pytest.fail("helm CLI is required to run chart tests")
    chart = REPO_ROOT / "deploy/chart"
    result = subprocess.run(
        ["helm", "template", "fastapi-demo", str(chart), "-n", "honey", "-f", "-"],
        input=yaml.safe_dump(values),
        text=True,
        capture_output=True,
        check=True,
    )
    return {(r["kind"], r["metadata"]["name"]): r for r in yaml.safe_load_all(result.stdout)}


@pytest.mark.parametrize(
    "values",
    [
        {"replicaCount": 0},
        {"backendImage": ""},
        {"registry": "demo"},
        {"registry": "demo/project"},
        {"registry": "https://harbor.example.local/demo"},
        {"registry": "harbor.example.local/demo/"},
        {"registry": "harbor.example.local:5000:6000"},
        {"service": {"nodPort": 30080}},
        {"service": {"nodePort": 0}},
        {"service": {"nodePort": 65536}},
        {"backendNodeSelector": {"kubernetes.io/arch": 64}},
        {"env": {"DB_URL": "invalid"}},
        {"env": {"SECRET_KEY": "invalid"}},
        {"env": {"OTEL_SERVICE_NAME": "invalid"}},
        {"env": {"POOL_SIZE": 12}},
        {"otel": {"storageSize": "1Gi"}},
    ],
)
def test_chart_rejects_invalid_values(values):
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_chart(values)
    assert "schema" in error.value.stderr.lower()


@pytest.mark.parametrize("node_port", [1, 28080, 65535])
def test_chart_preserves_custom_node_port(node_port):
    resources = render_chart({"service": {"nodePort": node_port}})
    assert resources["Service", "backend"]["spec"]["ports"][0]["nodePort"] == node_port


@pytest.fixture(scope="module")
def manifests():
    return render_chart({})


@pytest.fixture(scope="module")
def collector_resources(manifests):
    return {kind: r for (kind, name), r in manifests.items() if name in {"otel-collector", "otel-data"}}


def test_chart_renders_values_example():
    example = yaml.safe_load((REPO_ROOT / "deploy/values.example.yaml").read_text(encoding="utf-8"))
    resources = render_chart(example)
    backend_image = resources["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]["image"]
    assert backend_image.startswith(f"{example['registry']}/")


def test_chart_site_overrides():
    resources = render_chart(
        {
            "registry": "registry.local/demo",
            "existingSecret": "site-secret",
            "replicaCount": 2,
            "service": {"nodePort": 31080},
            "env": {"POOL_SIZE": "12", "OPENAPI_URL": "", "FUTURE_OPTION": "true"},
        }
    )
    assert resources["Service", "backend"]["spec"]["ports"][0]["nodePort"] == 31080
    backend = resources["Deployment", "backend"]["spec"]
    assert backend["replicas"] == 2
    env = {var["name"]: var for var in backend["template"]["spec"]["containers"][0]["env"]}
    assert env["POOL_SIZE"]["value"] == "12"
    assert env["OPENAPI_URL"]["value"] == ""
    assert env["FUTURE_OPTION"]["value"] == "true"
    for key in ("DB_URL", "SECRET_KEY"):
        assert env[key]["valueFrom"]["secretKeyRef"] == {"name": "site-secret", "key": key}
    job = resources["Job", "backend-migration"]["spec"]["template"]["spec"]["containers"][0]
    assert job["env"] == [env["DB_URL"]]
    for (kind, _), resource in resources.items():
        if kind in {"Job", "Deployment"}:
            pod = resource["spec"]["template"]["spec"]
            for container in pod.get("initContainers", []) + pod["containers"]:
                assert container["image"].startswith("registry.local/demo/")
                assert container["imagePullPolicy"] == "IfNotPresent"


def test_devspace_image_is_shared_by_backend_and_migration(manifests):
    image = "registry.local/dev/fastapi-demo:manual-build"
    selector = {"kubernetes.io/arch": "amd64"}
    dev = render_chart({"backendImage": image, "replicaCount": 1, "backendNodeSelector": selector})
    for key in (("Deployment", "backend"), ("Job", "backend-migration")):
        pod = dev[key]["spec"]["template"]["spec"]
        assert pod["containers"][0]["image"] == image
        assert pod["nodeSelector"] == selector
        assert "nodeSelector" not in manifests[key]["spec"]["template"]["spec"]
    assert dev["Deployment", "otel-collector"] == manifests["Deployment", "otel-collector"]


def test_kubernetes_readiness_probe_uses_health(manifests):
    assert manifests["Deployment", "backend"]["spec"]["replicas"] == 4
    assert manifests["Service", "backend"]["spec"]["ports"][0]["nodePort"] == 30080
    container = manifests["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]
    probe = container["readinessProbe"]["httpGet"]
    assert probe["path"] == "/health"
    assert probe["port"] == container["ports"][0]["containerPort"] == 8000


def test_kubernetes_migration_uses_backend_image_and_database(manifests):
    backend = manifests["Deployment", "backend"]
    job = manifests["Job", "backend-migration"]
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
    assert migration["command"] == ["sh", "-c", "python -m migrations.ensure_db && alembic upgrade head"]


def test_only_kubernetes_enables_telemetry(manifests, collector_resources):
    assert "OTEL_" not in (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    backend = manifests["Deployment", "backend"]
    container = backend["spec"]["template"]["spec"]["containers"][0]
    assert container["command"][0] == "opentelemetry-instrument"
    assert "--no-access-log" not in container["args"]
    env = {var["name"]: var["value"] for var in container["env"] if var["name"].startswith("OTEL_")}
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
    assert collector_container["readinessProbe"]["periodSeconds"] == 300
    probe = collector_container["readinessProbe"].get("exec")
    assert probe, "TCP alone cannot detect a read-only collector volume"
    script = probe["command"][-1]
    assert f"nc -z 127.0.0.1 {target_port}" in script
    data = next(m for m in collector_container["volumeMounts"] if m["name"] == "data")
    assert data["mountPath"] == collector_container["workingDir"] == "/data"
    assert "mktemp /data/" in script
    assert "conv=fsync" in script
    config = resources["ConfigMap"]
    assert any(v.get("configMap", {}).get("name") == config["metadata"]["name"] for v in pod["volumes"])
    collector = yaml.safe_load(config["data"]["otel-collector.yaml"])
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
    for target in ("log.body", "log.attributes"):
        assert any(target in stmt and reference in stmt for stmt in statements)


def test_collector_retention_fits_the_shared_volume(collector_resources):
    resources = collector_resources
    collector = yaml.safe_load(resources["ConfigMap"]["data"]["otel-collector.yaml"])
    assert resources["PersistentVolumeClaim"]["spec"]["resources"]["requests"]["storage"] == "2Gi"
    total_mib = 0
    for signal in ("traces", "metrics", "logs"):
        rotation = collector["exporters"][f"file/{signal}"]["rotation"]
        assert rotation["max_days"] == 14
        assert rotation["max_backups"] > 0
        total_mib += rotation["max_megabytes"] * (rotation["max_backups"] + 1)
    assert total_mib == 2 * 1024 - 128  # Leave 128 MiB free for log rotation and disk overhead.

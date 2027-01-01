"""Regression tests for deploy/tools/download.py, deploy/package.py, and deploy/install.sh."""

import base64
import hashlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def _host_platform() -> tuple[str, str]:
    os_name = "darwin" if platform.system().lower() == "darwin" else "linux"
    arch = "arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "amd64"
    return os_name, arch


def _tool_binary(name: str) -> Path:
    catalog = yaml.safe_load((REPO_ROOT / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    os_name, arch = _host_platform()
    cached = REPO_ROOT / f"deploy/tools/{os_name}-{arch}/{name}-{catalog['tools'][name]['version']}"
    if cached.is_file():
        return cached
    found = shutil.which(name)
    if found:
        return Path(found)
    pytest.fail(f"{name} CLI is required (run ./deploy/tools/download.py or install {name})")


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _executable(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\nset -eu\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _copy_package_workspace(tmp_path: Path, *, include_tools: bool = False) -> Path:
    ignore = None if include_tools else shutil.ignore_patterns("tools")
    shutil.copytree(REPO_ROOT / "deploy", tmp_path / "deploy", ignore=ignore)
    shutil.copy2(REPO_ROOT / "docker-bake.hcl", tmp_path / "docker-bake.hcl")
    return tmp_path


def test_catalog_locks_sha256_for_all_tools_and_plugins():
    catalog = yaml.safe_load((REPO_ROOT / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    assert "regsync" not in catalog
    assert set(catalog["tools"]) == {"regctl", "helm", "helmfile", "yq"}
    all_platforms = {"darwin-arm64", "darwin-amd64", "linux-arm64", "linux-amd64"}
    linux_platforms = {"linux-arm64", "linux-amd64"}
    for name in ("regctl", "helm", "helmfile"):
        hashes = catalog["tools"][name]["sha256"]
        assert set(hashes) == all_platforms
        assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values())
    for hashes in (catalog["tools"]["yq"]["sha256"], catalog["plugins"]["helm-diff"]["sha256"]):
        assert set(hashes) == linux_platforms
        assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values())


@pytest.mark.parametrize(
    ("system", "machine", "arch"),
    [("Darwin", "arm64", "arm64"), ("Linux", "x86_64", "amd64"), ("Linux", "aarch64", "arm64")],
)
def test_download_visits_each_tool_once(monkeypatch, system, machine, arch):
    mod = _load_module("deploy_download", REPO_ROOT / "deploy/tools/download.py")
    seen: list[Path] = []
    monkeypatch.setattr(os, "uname", lambda: os.uname_result((system, "", "", "", machine)))
    monkeypatch.setattr(mod, "download_item", lambda meta, dest, *args, **kwargs: seen.append(dest))
    mod.main()
    assert len(seen) == len(set(seen))
    host_tools = {"helm", "helmfile", "regctl"}
    expected = {f"linux-{arch}": host_tools | {"yq", "helm-diff"}}
    if system == "Darwin":
        expected[f"darwin-{arch}"] = host_tools
    assert {(f.parent.name, f.name.split("-v")[0]) for f in seen} == {
        (platform_key, name) for platform_key, names in expected.items() for name in names
    }


def test_download_verifies_sha256_and_extracts_tar_member(tmp_path, monkeypatch):
    mod = _load_module("deploy_download", REPO_ROOT / "deploy/tools/download.py")
    payload = b"#!/bin/sh\necho ok\n"
    expected_sha = hashlib.sha256(payload).hexdigest()
    meta = {
        "version": "v1.0.0",
        "url": "https://example.invalid/tool-{os}-{arch}",
        "sha256": {"linux-arm64": expected_sha},
    }
    dest = tmp_path / "linux-arm64/tool-v1.0.0"

    calls: list[str] = []

    def fake_urlopen(url: str, timeout: int = 120):
        calls.append(url)
        return io.BytesIO(current_payload)

    monkeypatch.setattr(mod, "urlopen", fake_urlopen)

    # Reject tampered payload before writing destination or leaving temp files.
    current_payload = b"tampered-bytes"
    with pytest.raises(RuntimeError, match="SHA256 mismatch"):
        mod.download_item(meta, dest, "linux", "arm64")
    assert not dest.exists()
    assert not list(dest.parent.glob("*.tmp.*"))

    # Valid payload succeeds, sets executable mode, and skips repeat download.
    current_payload = payload
    mod.download_item(meta, dest, "linux", "arm64")
    assert dest.read_bytes() == payload
    assert os.access(dest, os.X_OK)
    assert len(calls) == 2

    mod.download_item(meta, dest, "linux", "arm64")
    assert len(calls) == 2

    # Corrupted existing file on disk is detected and re-downloaded.
    dest.write_bytes(b"corrupted")
    mod.download_item(meta, dest, "linux", "arm64")
    assert dest.read_bytes() == payload
    assert len(calls) == 3

    # Archive member extraction uses Python tarfile (no external tar binary).
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("linux-amd64/mytool")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    current_payload = buf.getvalue()
    tar_meta = {
        "version": "v1.0.0",
        "url": "https://example.invalid/mytool-{os}-{arch}.tar.gz",
        "member": "{os}-{arch}/mytool",
        "sha256": {"linux-amd64": hashlib.sha256(current_payload).hexdigest()},
    }
    tar_dest = tmp_path / "linux-amd64/mytool-v1.0.0"
    mod.download_item(tar_meta, tar_dest, "linux", "amd64")
    assert tar_dest.read_bytes() == payload
    assert os.access(tar_dest, os.X_OK)

    # Missing platform checksum fails fast before touching the network.
    with pytest.raises(RuntimeError, match="Missing sha256"):
        mod.download_item(meta, tmp_path / "linux-amd64/tool-v1.0.0", "linux", "amd64")


def test_package_deps_rejects_cli_version(tmp_path):
    _copy_package_workspace(tmp_path)
    result = subprocess.run(
        [sys.executable, str(tmp_path / "deploy/package.py"), "deps", "0.3.0"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "catalog.yaml" in result.stderr
    assert not (tmp_path / "dist").exists()


def test_package_missing_tools_require_download_script(tmp_path):
    _copy_package_workspace(tmp_path)
    result = subprocess.run(
        [sys.executable, str(tmp_path / "deploy/package.py"), "deps"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "./deploy/tools/download.py" in result.stderr
    assert not (tmp_path / "dist").exists()


def test_package_all_applies_cli_version_only_to_app(tmp_path, monkeypatch):
    mod = _load_module("deploy_package", REPO_ROOT / "deploy/package.py")
    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(sys, "argv", ["package.py", "all", "0.9.0"])
    monkeypatch.setattr(mod, "tool", lambda cfg, plat, name: tmp_path / plat / name)
    monkeypatch.setattr(mod, "git_commit", lambda: "abc1234")
    monkeypatch.setattr(
        mod,
        "package_bundle",
        lambda cfg, tools, installer, release: seen.append((release["bundle"], release["version"])) or tmp_path / "out",
    )
    mod.main()
    catalog = yaml.safe_load((REPO_ROOT / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    assert seen == [("deps", str(catalog["deps"]["version"])), ("app", "0.9.0")]


def test_package_app_uses_bake_output_and_bundles_regctl(tmp_path):
    """Exercise real package.py OCI import, chart packaging, and regctl bundling with a local Bake fixture."""
    _copy_package_workspace(tmp_path)
    catalog = yaml.safe_load((tmp_path / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    # A Helm test image must not be needed in the offline bundle.
    (tmp_path / "deploy/charts/backend/templates/test.yaml").write_text("""apiVersion: v1
kind: Pod
metadata:
  name: backend-test
  annotations:
    helm.sh/hook: test-success
spec:
  containers:
    - name: test
      image: example.invalid/test-only:1
""")
    os_name, arch = _host_platform()

    host_dir = tmp_path / f"deploy/tools/{os_name}-{arch}"
    linux_dir = tmp_path / f"deploy/tools/linux-{arch}"
    host_dir.mkdir(parents=True, exist_ok=True)
    linux_dir.mkdir(parents=True, exist_ok=True)

    # Host build tools do not include yq.
    for name in ("regctl", "helm", "helmfile"):
        ver = catalog["tools"][name]["version"]
        (host_dir / f"{name}-{ver}").symlink_to(_tool_binary(name))
    for name in ("regctl", "helm", "helmfile", "yq"):
        ver = catalog["tools"][name]["version"]
        target = linux_dir / f"{name}-{ver}"
        if not target.exists():
            _executable(target, "exit 0\n")

    # Minimal valid helm-diff archive for staging verification.
    diff_ver = catalog["plugins"]["helm-diff"]["version"]
    diff_tgz = linux_dir / f"helm-diff-{diff_ver}.tgz"
    with tarfile.open(diff_tgz, "w:gz") as tar:
        info = tarfile.TarInfo("diff/plugin.yaml")
        body = b"name: diff\nversion: 3.15.16\n"
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))

    (tmp_path / "app").mkdir()
    (tmp_path / "frontend").mkdir()
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    _executable(
        fake_bin / "docker",
        f"""
echo "$* | APP_VERSION=${{APP_VERSION:-}}" >> "{tmp_path}/calls"
[[ $1 == buildx && $2 == bake ]]
meta=""
prev=""
for arg in "$@"; do
  if [[ $prev == --metadata-file ]]; then meta=$arg; break; fi
  prev=$arg
done
[[ -n $meta ]]
for target in backend frontend; do
  source=$target
  if [[ $target == backend ]]; then source=app; fi
  revision=$(cat "$source/version")
  ref="ocidir://$OCI_DIR/$target:fixture"
  "{_tool_binary("regctl")}" image create "$ref" --platform "linux/{arch}" --label "revision=$revision"
  "{_tool_binary("regctl")}" image export "$ref" "$OCI_DIR/$target.tar"
done
cat > "$meta" <<'JSON'
{{"backend":{{"image.name":"docker.io/library/fastapi-demo:dev"}},"frontend":{{"image.name":"docker.io/acme/fastapi-demo-frontend:dev"}}}}
JSON
""",
    )
    (tmp_path / "frontend/version").write_text("unchanged", encoding="utf-8")

    def pack(version: str) -> dict[str, tuple[str, str]]:
        env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}", APP_VERSION="")
        subprocess.run(
            [sys.executable, str(tmp_path / "deploy/package.py"), "app", version],
            cwd=tmp_path,
            env=env,
            check=True,
        )
        archive = tmp_path / f"dist/fastapi-demo-app-{version}-linux-{arch}.tar.gz"
        assert archive.is_file()
        checksum = tmp_path / f"dist/{archive.name}.sha256"
        assert checksum.is_file()
        expected_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert checksum.read_text(encoding="utf-8") == f"{expected_sha}  {archive.name}\n"
        root = f"fastapi-demo-app-{version}-linux-{arch}"
        with tarfile.open(archive) as bundle:
            names = set(bundle.getnames())
            for required in (
                f"{root}/install.sh",
                f"{root}/bin/regctl",
                f"{root}/bin/helm",
                f"{root}/bin/helmfile",
                f"{root}/bin/yq",
                f"{root}/plugins/diff/plugin.yaml",
                f"{root}/charts/backend.tgz",
                f"{root}/charts/frontend.tgz",
                f"{root}/config/values.example.yaml",
            ):
                assert required in names, f"Missing {required} in bundle"
            assert f"{root}/bin/regsync" not in names
            assert f"{root}/images/regsync.yaml" not in names

            # Packaged app charts must have bundle version stamped.
            for chart_name in ("backend", "frontend"):
                chart_bytes = bundle.extractfile(f"{root}/charts/{chart_name}.tgz").read()
                with tarfile.open(fileobj=io.BytesIO(chart_bytes)) as chart_tar:
                    chart_meta = yaml.safe_load(chart_tar.extractfile(f"{chart_name}/Chart.yaml").read())
                    assert chart_meta["version"] == version
                    assert chart_meta["appVersion"] == version

            release = yaml.safe_load(bundle.extractfile(f"{root}/release.yaml"))["release"]
            assert release["bundle"] == "app"
            assert release["version"] == version
            assert release["targetArch"] == arch

            result = {}
            for name, image in release["images"].items():
                digest = image["digest"].split(":")[1]
                raw = bundle.extractfile(f"{root}/images/oci/blobs/sha256/{digest}").read()
                assert hashlib.sha256(raw).hexdigest() == digest
                config_digest = json.loads(raw)["config"]["digest"].split(":")[1]
                cfg = json.load(bundle.extractfile(f"{root}/images/oci/blobs/sha256/{config_digest}"))
                result[name] = (image["repository"], cfg["config"]["Labels"]["revision"])
            return result

    (tmp_path / "app/version").write_text("one", encoding="utf-8")
    first = pack("0.3.0")
    (tmp_path / "app/version").write_text("two", encoding="utf-8")
    second = pack("0.3.1")
    assert first["backend"] == ("fastapi-demo", "one")
    assert second["backend"] == ("fastapi-demo", "two")
    assert first["frontend"] == second["frontend"] == ("acme/fastapi-demo-frontend", "unchanged")
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    assert len(calls) == 2
    assert all(line.endswith("APP_VERSION=") for line in calls)


def _make_stub_bundle(tmp_path: Path, bundle_kind: str) -> tuple[Path, Path, dict]:
    _, arch = _host_platform()
    bundle_dir = tmp_path / f"bundle-{bundle_kind}"
    for sub in ("bin", "plugins", "charts", "config", "images"):
        (bundle_dir / sub).mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "deploy/install.sh", bundle_dir / "install.sh")
    (bundle_dir / "install.sh").chmod(0o755)
    shutil.copy2(REPO_ROOT / f"deploy/helmfile/{bundle_kind}.yaml.gotmpl", bundle_dir / "helmfile.yaml.gotmpl")

    helm_bin = _tool_binary("helm")
    catalog = yaml.safe_load((REPO_ROOT / "deploy/catalog.yaml").read_text(encoding="utf-8"))
    for chart in catalog[bundle_kind]["localCharts"]:
        subprocess.run(
            [str(helm_bin), "package", str(REPO_ROOT / "deploy/charts" / chart), "-d", str(bundle_dir / "charts")],
            check=True,
            capture_output=True,
        )
        next((bundle_dir / "charts").glob(f"{chart}-*.tgz")).rename(bundle_dir / "charts" / f"{chart}.tgz")

    for name in ("helm", "helmfile", "yq"):
        (bundle_dir / "bin" / name).symlink_to(_tool_binary(name))

    if bundle_kind == "app":
        images = {
            "backend": {"repository": "fastapi-demo", "tag": "abc404", "digest": "sha256:" + "a" * 64},
            "frontend": {"repository": "fastapi-demo-frontend", "tag": "def404", "digest": "sha256:" + "b" * 64},
        }
    else:
        images = {
            k: {"repository": v["repository"], "tag": f"{v['tag']}-{arch}", "digest": v[arch]}
            for k, v in catalog["deps"]["images"].items()
        }

    (bundle_dir / "release.yaml").write_text(
        yaml.safe_dump(
            {
                "release": {
                    "bundle": bundle_kind,
                    "version": "0.2.0",
                    "targetArch": arch,
                    "images": images,
                }
            }
        ),
        encoding="utf-8",
    )

    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"registry": "registry:4043/demo", "namespace": "honey"}), encoding="utf-8")
    return bundle_dir, site, images


def test_install_rejects_incompatible_bundle_binaries(tmp_path):
    bundle, site, _ = _make_stub_bundle(tmp_path, "app")
    (bundle / "bin/yq").unlink()
    (bundle / "bin/yq").write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 56)
    (bundle / "bin/yq").chmod(0o755)
    res = subprocess.run(
        ["/bin/bash", bundle / "install.sh", "-f", site],
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "Bundle binaries cannot run on" in res.stderr


@pytest.mark.parametrize("kind", ["app", "deps"])
@pytest.mark.parametrize(
    ("site_values", "expected_error"),
    [
        ({"registry": "harbor.example.local"}, "Invalid registry"),
        ({"registry": "harbor/demo"}, "Invalid registry"),
        ({"registry": "demo"}, "Invalid registry"),
        ({"registry": "https://harbor.example.local/demo"}, "Invalid registry"),
        ({"registry": "harbor.example.local/demo/"}, "Invalid registry"),
        ({"registry": "/demo"}, "Invalid registry"),
        ({"registry": "harbor.example.local/bad space"}, "Invalid registry"),
    ],
)
def test_install_rejects_invalid_site_before_cluster_or_registry_access(tmp_path, kind, site_values, expected_error):
    bundle, site, _ = _make_stub_bundle(tmp_path, kind)
    site.write_text(yaml.safe_dump(site_values))
    _executable(bundle / "bin/kubectl", "touch accessed; exit 1")
    _executable(
        bundle / "bin/regctl",
        f"""
if [[ $1 == ref ]]; then exec "{_tool_binary("regctl")}" "$@"; fi
touch accessed; exit 1
""",
    )
    result = subprocess.run(
        [bundle / "install.sh", "-f", site],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert expected_error in result.stderr
    assert not (bundle / "accessed").exists()


@pytest.mark.parametrize(
    ("case", "sync_mode", "expect_ok", "expected"),
    [
        ("missing-db-secret", "", False, "Secret 'demo-pg-app' with key 'uri' is missing"),
        ("missing-custom-db-key", "", False, "Secret 'custom-db' with key 'DB_URL' is missing"),
        ("missing-secret", "", False, "restore 'backend-secret' from backup"),
        ("deployment-denied", "", False, "forbidden: deployments"),
        ("existing", "unauthorized", False, "unauthorized"),
        ("existing", "ok", True, ""),
        ("fresh", "ok", True, ""),
    ],
)
def test_install_app_checks_secrets_and_syncs_images(tmp_path, case, sync_mode, expect_ok, expected):
    bundle_dir, site, images = _make_stub_bundle(tmp_path, "app")
    cfg = yaml.safe_load(site.read_text(encoding="utf-8"))
    if case == "missing-custom-db-key":
        cfg["backend"] = {"dbSecret": {"name": "custom-db", "key": "DB_URL"}}
    cfg["otel"] = {"storageClass": "fast"}
    site.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    stub_bin = bundle_dir / "bin"
    _executable(
        stub_bin / "kubectl",
        """
case "$*" in
  'config current-context') echo isolated ;;
  *'get namespace '*) echo "namespace read forbidden" >&2; exit 1 ;;
  *'cluster.postgresql.cnpg.io/demo-pg'*) echo "unexpected CNPG cluster lookup" >&2; exit 2 ;;
  *"get secret/$DB_SECRET_NAME --ignore-not-found -o json") echo "$DB_SECRET_JSON" ;;
  *"get secret/backend-secret --ignore-not-found -o name") echo "$SECRET_NAME" ;;
  *'get deployment/backend --ignore-not-found -o name')
    if [[ "$CASE" == deployment-denied ]]; then echo "forbidden: deployments" >&2; exit 1; fi
    if [[ "$CASE" != fresh ]]; then echo deployment/backend; fi ;;
  *'create secret generic backend-secret --from-env-file=/dev/stdin')
    cat > created-secret.env ;;
  *) echo "unexpected kubectl $*" >&2; exit 2 ;;
esac
""",
    )
    _executable(
        stub_bin / "regctl",
        """
if [[ "$1" == ref ]]; then exec "$REAL_REGCTL" "$@"; fi
printf '%s\\n' "$*" >> regctl.log
case "$1 $2" in
  "image copy")
    if [[ "$SYNC_MODE" == unauthorized ]]; then echo "unauthorized" >&2; exit 1; fi
    exit 0 ;;
  *) echo "unexpected regctl $*" >&2; exit 2 ;;
esac
""",
    )
    (stub_bin / "helmfile").unlink()
    _executable(
        stub_bin / "helmfile",
        """
if [[ " $* " == *" apply "* ]]; then touch applied; exit 0; fi
exec "$REAL_HELMFILE" "$@"
""",
    )

    db_secret_name = "custom-db" if case == "missing-custom-db-key" else "demo-pg-app"
    if case == "missing-db-secret":
        db_secret_json = ""
    elif case == "missing-custom-db-key":
        db_secret_json = json.dumps({"data": {"uri": base64.b64encode(b"postgresql://u:p@h/d").decode()}})
    else:
        db_uri = "postgresql://demo:private-value@demo-pg-rw:5432/demo"
        db_secret_json = json.dumps({"data": {"uri": base64.b64encode(db_uri.encode()).decode()}})

    secret_name = "" if case in ("missing-secret", "deployment-denied", "fresh") else "secret/backend-secret"

    res = subprocess.run(
        [str(bundle_dir / "install.sh"), "-f", str(site)],
        env=dict(
            os.environ,
            KUBECONFIG=os.devnull,
            DB_SECRET_NAME=db_secret_name,
            DB_SECRET_JSON=db_secret_json,
            SECRET_NAME=secret_name,
            CASE=case,
            SYNC_MODE=sync_mode,
            REAL_HELMFILE=str(_tool_binary("helmfile")),
            REAL_REGCTL=str(_tool_binary("regctl")),
        ),
        capture_output=True,
        text=True,
    )
    combined = res.stdout + res.stderr
    assert "private-value" not in combined
    if expect_ok:
        assert res.returncode == 0, combined
        assert (bundle_dir / "applied").exists()
        log = (bundle_dir / "regctl.log").read_text(encoding="utf-8")
        for item in images.values():
            target = f"registry:4043/demo/{item['repository']}:{item['tag']}"
            assert f"image copy ocidir://images/oci@{item['digest']} {target}" in log
        if case == "fresh":
            created = (bundle_dir / "created-secret.env").read_text(encoding="utf-8").strip()
            assert re.fullmatch(r"SECRET_KEY=[0-9a-f]{64}", created)
        else:
            assert not (bundle_dir / "created-secret.env").exists()
    else:
        assert res.returncode != 0
        assert expected in combined
        assert not (bundle_dir / "applied").exists()
        assert (bundle_dir / "regctl.log").exists() == (case == "existing")


def test_install_deps_syncs_applies_and_waits_ready(tmp_path):
    bundle_dir, site, images = _make_stub_bundle(tmp_path, "deps")
    for ext_chart in ("cloudnative-pg", "cluster"):
        src = tmp_path / f"stub-{ext_chart}"
        (src / "templates").mkdir(parents=True)
        (src / "Chart.yaml").write_text(f"apiVersion: v2\nname: {ext_chart}\nversion: 0.1.0\n", encoding="utf-8")
        subprocess.run(
            [str(_tool_binary("helm")), "package", str(src), "-d", str(bundle_dir / "charts")],
            check=True,
            capture_output=True,
        )
        next((bundle_dir / "charts").glob(f"{ext_chart}-*.tgz")).rename(bundle_dir / "charts" / f"{ext_chart}.tgz")

    stub_bin = bundle_dir / "bin"
    _executable(
        stub_bin / "kubectl",
        """
printf '%s\\n' "$*" >> kubectl.log
case "$*" in
  'config current-context') echo isolated ;;
  *'wait --for=condition=Ready cluster.postgresql.cnpg.io/demo-pg --timeout=600s') ;;
  *) echo "unexpected kubectl $*" >&2; exit 2 ;;
esac
""",
    )
    _executable(
        stub_bin / "regctl",
        """
if [[ "$1" == ref ]]; then exec "$REAL_REGCTL" "$@"; fi
printf '%s\\n' "$*" >> regctl.log
[[ "$1 $2" == "image copy" ]]
""",
    )
    (stub_bin / "helmfile").unlink()
    _executable(
        stub_bin / "helmfile",
        """
if [[ " $* " == *" apply "* ]]; then touch applied; exit 0; fi
exec "$REAL_HELMFILE" "$@"
""",
    )

    res = subprocess.run(
        [str(bundle_dir / "install.sh"), "-f", str(site)],
        env=dict(
            os.environ,
            KUBECONFIG=os.devnull,
            REAL_HELMFILE=str(_tool_binary("helmfile")),
            REAL_REGCTL=str(_tool_binary("regctl")),
        ),
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    assert (bundle_dir / "applied").exists()
    klog = (bundle_dir / "kubectl.log").read_text(encoding="utf-8")
    assert "wait --for=condition=Ready cluster.postgresql.cnpg.io/demo-pg --timeout=600s" in klog
    assert "create namespace" not in klog
    rlog = (bundle_dir / "regctl.log").read_text(encoding="utf-8")
    for item in images.values():
        target = f"registry:4043/demo/{item['repository']}:{item['tag']}"
        assert f"image copy ocidir://images/oci@{item['digest']} {target}" in rlog


def test_app_helmfile_matches_devspace_and_wires_overrides(tmp_path):
    bundle_dir, site, images = _make_stub_bundle(tmp_path, "app")
    site.write_text(
        yaml.safe_dump(
            {
                "registry": "registry.local/demo",
                "namespace": "honey",
                "backend": {
                    "replicaCount": 2,
                    "otelEndpoint": "http://custom:4318",
                    "service": {"type": "NodePort", "nodePort": 31234},
                },
                "frontend": {"replicaCount": 1, "service": {"nodePort": 31235}},
            }
        ),
        encoding="utf-8",
    )

    def run_hf(cmd: str) -> str:
        return subprocess.check_output(
            [
                str(_tool_binary("helmfile")),
                "--helm-binary",
                str(_tool_binary("helm")),
                "--skip-deps",
                "-f",
                "helmfile.yaml.gotmpl",
                "--state-values-file",
                str(site),
                cmd,
            ],
            cwd=bundle_dir,
            env=dict(os.environ, KUBECONFIG=os.devnull),
            text=True,
        )

    state = yaml.safe_load(run_hf("build"))
    assert state["helmDefaults"].get("createNamespace") is False
    releases = state["releases"]
    devspace = yaml.safe_load((REPO_ROOT / "devspace.yaml").read_text(encoding="utf-8"))["deployments"]
    assert {r["name"]: Path(r["chart"]).stem for r in releases} == {
        name: Path(cfg["helm"]["chart"]["name"]).name for name, cfg in devspace.items()
    }
    for cfg in devspace.values():
        assert set(cfg["helm"]["values"]) == {"image"}

    resources = {(r["kind"], r["metadata"]["name"]): r for r in yaml.safe_load_all(run_hf("template")) if r}
    assert resources["Service", "backend"]["spec"]["ports"][0]["nodePort"] == 31234
    assert resources["Service", "frontend"]["spec"]["ports"][0]["nodePort"] == 31235
    be_c = resources["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]
    fe_c = resources["Deployment", "frontend"]["spec"]["template"]["spec"]["containers"][0]
    assert be_c["image"] == f"registry.local/demo/fastapi-demo:abc404@{images['backend']['digest']}"
    assert fe_c["image"] == f"registry.local/demo/fastapi-demo-frontend:def404@{images['frontend']['digest']}"
    assert {"name": "OTEL_EXPORTER_OTLP_ENDPOINT", "value": "http://custom:4318"} in be_c["env"]
    env_by_name = {var["name"]: var for var in be_c["env"]}
    assert env_by_name["DB_URL"]["valueFrom"]["secretKeyRef"] == {"name": "demo-pg-app", "key": "uri"}
    assert env_by_name["SECRET_KEY"]["valueFrom"]["secretKeyRef"] == {"name": "backend-secret", "key": "SECRET_KEY"}


def test_deps_helmfile_wires_releases(tmp_path):
    bundle_dir, site, images = _make_stub_bundle(tmp_path, "deps")
    site.write_text(
        yaml.safe_dump(
            {
                "registry": "registry.local/demo",
                "namespace": "review",
                "postgresql": {
                    "operatorNamespace": "operators",
                    "owner": "book-reader",
                    "database": "book-store",
                    "storageSize": "10G",
                },
                "otel": {"storageClass": "fast"},
            }
        ),
        encoding="utf-8",
    )
    out = subprocess.check_output(
        [
            str(_tool_binary("helmfile")),
            "--helm-binary",
            str(_tool_binary("helm")),
            "--skip-deps",
            "-f",
            "helmfile.yaml.gotmpl",
            "--state-values-file",
            str(site),
            "build",
        ],
        cwd=bundle_dir,
        env=dict(os.environ, KUBECONFIG=os.devnull),
        text=True,
    )
    state = yaml.safe_load(out)
    assert state["helmDefaults"].get("createNamespace") is True
    releases = {r["name"]: r for r in state["releases"]}
    assert set(releases) == {"cnpg-operator", "fastapi-demo-postgres", "fastapi-demo-otel"}
    assert releases["cnpg-operator"]["namespace"] == "operators"
    assert "pullPolicy" not in releases["cnpg-operator"]["values"][0]["image"]
    postgres = releases["fastapi-demo-postgres"]
    assert postgres["chart"] == "./charts/cluster.tgz"
    assert postgres["needs"] == ["operators/cnpg-operator"]
    assert postgres["namespace"] == "review"
    values = postgres["values"][0]
    assert values["fullnameOverride"] == "demo-pg"
    assert "version" not in values
    pg = values["cluster"]
    assert pg["annotations"] == {"helm.sh/resource-policy": "keep"}
    image = images["postgresql"]
    assert pg["imageName"] == f"registry.local/demo/{image['repository']}:{image['tag']}@{image['digest']}"
    assert pg["instances"] == 3
    assert pg["enableSuperuserAccess"] is False
    assert pg["affinity"] == {
        "podAntiAffinityType": "required",
        "topologyKey": "kubernetes.io/hostname",
    }
    assert pg["storage"] == {"size": "10G", "storageClass": ""}
    assert pg["initdb"] == {"database": "book-store", "owner": "book-reader"}
    assert releases["fastapi-demo-otel"]["values"][0] == {"storageClass": "fast"}


def test_deps_helmfile_renders_real_external_charts_without_redundancy(tmp_path):
    cnpg_chart = REPO_ROOT / ".cache/charts/cloudnative-pg-0.30.0.tgz"
    cluster_chart = REPO_ROOT / ".cache/charts/cluster-0.9.0.tgz"
    if not (cnpg_chart.is_file() and cluster_chart.is_file()):
        pytest.skip("Cached CNPG charts not available")

    bundle_dir, site, images = _make_stub_bundle(tmp_path, "deps")
    shutil.copy2(cnpg_chart, bundle_dir / "charts/cloudnative-pg.tgz")
    shutil.copy2(cluster_chart, bundle_dir / "charts/cluster.tgz")
    site.write_text(yaml.safe_dump({"registry": "registry:4043/demo", "postgresql": {"owner": None}}))

    out = subprocess.check_output(
        [
            str(_tool_binary("helmfile")),
            "--helm-binary",
            str(_tool_binary("helm")),
            "--skip-deps",
            "-f",
            "helmfile.yaml.gotmpl",
            "--state-values-file",
            str(site),
            "--state-values-set-string",
            "namespace=honey",
            "template",
            "--skip-tests",
        ],
        cwd=bundle_dir,
        env=dict(os.environ, KUBECONFIG=os.devnull),
        text=True,
    )
    docs = [d for d in yaml.safe_load_all(out) if d]
    by_kind_name = {(d["kind"], d["metadata"]["name"]): d for d in docs}

    op_deploy = by_kind_name["Deployment", "cnpg-operator-cloudnative-pg"]
    op_container = op_deploy["spec"]["template"]["spec"]["containers"][0]
    cnpg_img = images["cnpg"]
    assert (
        op_container["image"] == f"registry:4043/demo/{cnpg_img['repository']}:{cnpg_img['tag']}@{cnpg_img['digest']}"
    )
    assert op_container["imagePullPolicy"] == "IfNotPresent"

    cluster = by_kind_name["Cluster", "demo-pg"]
    pg_img = images["postgresql"]
    assert (
        cluster["spec"]["imageName"] == f"registry:4043/demo/{pg_img['repository']}:{pg_img['tag']}@{pg_img['digest']}"
    )
    assert cluster["spec"]["imagePullPolicy"] == "IfNotPresent"
    assert cluster["metadata"]["namespace"] == "honey"
    assert cluster["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"
    assert cluster["spec"]["bootstrap"]["initdb"]["owner"] == "demo"
    assert cluster["spec"]["storage"] == {"size": "10Gi"}
    assert ("ConfigMap", "demo-pg-monitoring-logical-replication") not in by_kind_name


def test_helmfiles_require_release_images_and_accept_null_sections(tmp_path):
    app_dir, app_site, _ = _make_stub_bundle(tmp_path / "app-null", "app")
    app_site.write_text(
        yaml.safe_dump(
            {
                "registry": "registry.local/demo",
                "namespace": "honey",
                "backend": None,
                "frontend": {"service": {"type": "ClusterIP"}},
            }
        ),
        encoding="utf-8",
    )
    out = subprocess.check_output(
        [
            str(_tool_binary("helmfile")),
            "--helm-binary",
            str(_tool_binary("helm")),
            "--skip-deps",
            "-f",
            "helmfile.yaml.gotmpl",
            "--state-values-file",
            str(app_site),
            "template",
            "--skip-tests",
        ],
        cwd=app_dir,
        env=dict(os.environ, KUBECONFIG=os.devnull),
        text=True,
    )
    resources = {(r["kind"], r["metadata"]["name"]): r for r in yaml.safe_load_all(out) if r}
    assert resources["Service", "frontend"]["spec"]["type"] == "ClusterIP"
    assert "nodePort" not in resources["Service", "frontend"]["spec"]["ports"][0]

    # Missing release image entry must fail fast instead of falling back to chart default image.
    release_doc = yaml.safe_load((app_dir / "release.yaml").read_text(encoding="utf-8"))
    del release_doc["release"]["images"]["backend"]
    (app_dir / "release.yaml").write_text(yaml.safe_dump(release_doc), encoding="utf-8")
    broken = subprocess.run(
        [
            str(_tool_binary("helmfile")),
            "--helm-binary",
            str(_tool_binary("helm")),
            "--skip-deps",
            "-f",
            "helmfile.yaml.gotmpl",
            "--state-values-file",
            str(app_site),
            "build",
        ],
        cwd=app_dir,
        env=dict(os.environ, KUBECONFIG=os.devnull),
        capture_output=True,
        text=True,
    )
    assert broken.returncode != 0
    assert "backend" in (broken.stderr + broken.stdout)

    # deps helmfile accepts null otel and null postgresql.resources sections cleanly.
    deps_dir, deps_site, _ = _make_stub_bundle(tmp_path / "deps-null", "deps")
    deps_site.write_text(
        yaml.safe_dump(
            {"registry": "registry.local/demo", "namespace": "honey", "otel": None, "postgresql": {"resources": None}}
        ),
        encoding="utf-8",
    )
    deps_state = yaml.safe_load(
        subprocess.check_output(
            [
                str(_tool_binary("helmfile")),
                "--helm-binary",
                str(_tool_binary("helm")),
                "--skip-deps",
                "-f",
                "helmfile.yaml.gotmpl",
                "--state-values-file",
                str(deps_site),
                "build",
            ],
            cwd=deps_dir,
            env=dict(os.environ, KUBECONFIG=os.devnull),
            text=True,
        )
    )
    releases = {r["name"]: r for r in deps_state["releases"]}
    assert releases["fastapi-demo-otel"]["values"][0] == {}
    assert releases["fastapi-demo-postgres"]["values"][0]["cluster"]["resources"] in ({}, None)


def test_pull_deps_images_uses_digest_even_when_tag_is_missing(tmp_path, monkeypatch):
    mod = _load_module("deploy_package", REPO_ROOT / "deploy/package.py")
    regctl = _tool_binary("regctl")
    upstream = f"ocidir://{tmp_path}/upstream"
    source = f"{upstream}/busybox:seed"
    subprocess.run([regctl, "image", "create", source, "--platform", "linux/arm64"], check=True)
    digest = subprocess.check_output([regctl, "image", "digest", source], text=True).strip()
    image = {"registry": upstream, "repository": "busybox", "tag": "1.38.0-musl", "arm64": digest}
    cfg = {"deps": {"images": {"busybox": image}}}
    monkeypatch.setattr(mod, "CACHE_DIR", tmp_path / "cache")
    for stage in ("cold", "warm"):
        bundle = f"ocidir://{tmp_path}/{stage}"
        locked = mod.pull_deps_images(cfg, "arm64", regctl, bundle)
        assert locked == {"busybox": {"repository": "busybox", "tag": "1.38.0-musl-arm64", "digest": digest}}
        assert subprocess.check_output([regctl, "image", "digest", f"{bundle}:busybox"], text=True).strip() == digest
        image["registry"] = f"ocidir://{tmp_path}/unavailable"


def test_otel_chart_templates_are_split_by_resource():
    templates = {p.name for p in (REPO_ROOT / "deploy/charts/otel/templates").iterdir() if p.is_file()}
    assert templates == {"configmap.yaml", "deployment.yaml", "pvc.yaml", "service.yaml"}


@pytest.mark.parametrize("override", [False, True])
def test_values_example_renders_full_deps_and_app_topology(tmp_path, override):
    cnpg_chart = REPO_ROOT / ".cache/charts/cloudnative-pg-0.30.0.tgz"
    cluster_chart = REPO_ROOT / ".cache/charts/cluster-0.9.0.tgz"
    if not (cnpg_chart.is_file() and cluster_chart.is_file()):
        pytest.skip("Cached CNPG charts not available")

    site = tmp_path / "site.yaml"
    site_cfg = yaml.safe_load((REPO_ROOT / "deploy/values.example.yaml").read_text())
    assert set(site_cfg) == {"registry"}
    if override:
        site_cfg.update(
            namespace="production",
            postgresql={"storageSize": "20Gi"},
            otel={"storageClass": "fast"},
            backend={"env": {"POOL_SIZE": "20"}, "resources": {"requests": {"cpu": "300m"}}},
            frontend={"service": {"type": "ClusterIP"}},
        )
    site.write_text(yaml.safe_dump(site_cfg))
    registry = site_cfg["registry"]
    ns = site_cfg.get("namespace", "honey")

    pkg_mod = _load_module("deploy_package_render_check", REPO_ROOT / "deploy/package.py")
    all_docs = []
    for kind in ("deps", "app"):
        bundle_dir, _, images = _make_stub_bundle(tmp_path / kind, kind)
        if kind == "deps":
            shutil.copy2(cnpg_chart, bundle_dir / "charts/cloudnative-pg.tgz")
            shutil.copy2(cluster_chart, bundle_dir / "charts/cluster.tgz")
        rendered = subprocess.check_output(
            [
                str(_tool_binary("helmfile")),
                "--helm-binary",
                str(_tool_binary("helm")),
                "--skip-deps",
                "-f",
                "helmfile.yaml.gotmpl",
                "--state-values-file",
                str(site),
                "--state-values-set-string",
                f"namespace={ns}",
                "template",
                "--skip-tests",
            ],
            cwd=bundle_dir,
            env=dict(os.environ, KUBECONFIG=os.devnull),
            text=True,
        )
        docs = [d for d in yaml.safe_load_all(rendered) if d]
        all_docs.extend(docs)
        expected_imgs = {f"{registry}/{m['repository']}:{m['tag']}@{m['digest']}" for m in images.values()}
        actual_imgs = {ref for doc in docs for ref in pkg_mod._iter_images(doc)}
        assert actual_imgs == expected_imgs

    by_kn = {(d["kind"], d["metadata"]["name"]): d for d in all_docs}
    assert len(all_docs) == 32
    for name in ("backend", "frontend", "otel-collector"):
        svc = by_kn["Service", name]
        dep = by_kn["Deployment", name]
        assert svc["metadata"]["namespace"] == dep["metadata"]["namespace"] == ns
        assert svc["spec"]["selector"].items() <= dep["spec"]["template"]["metadata"]["labels"].items()
        svc_port = svc["spec"]["ports"][0]
        target_port = svc_port.get("targetPort", svc_port["port"])
        assert dep["spec"]["template"]["spec"]["containers"][0]["ports"][0]["containerPort"] == target_port

    be_c = by_kn["Deployment", "backend"]["spec"]["template"]["spec"]["containers"][0]
    be_env = {e["name"]: e for e in be_c["env"]}
    fe_env = {
        e["name"]: e["value"]
        for e in by_kn["Deployment", "frontend"]["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert fe_env["BACKEND_UPSTREAM"] == f"http://backend:{by_kn['Service', 'backend']['spec']['ports'][0]['port']}"
    assert (
        be_env["OTEL_EXPORTER_OTLP_ENDPOINT"]["value"]
        == f"http://otel-collector:{by_kn['Service', 'otel-collector']['spec']['ports'][0]['port']}"
    )
    assert by_kn["Cluster", "demo-pg"]["spec"]["storage"]["size"] == ("20Gi" if override else "10Gi")
    pvc = by_kn["PersistentVolumeClaim", "otel-data"]["spec"]
    assert pvc["resources"]["requests"]["storage"] == "4Gi"
    assert pvc.get("storageClassName") == ("fast" if override else None)
    assert be_c["resources"]["requests"] == {"cpu": "300m" if override else "250m", "memory": "512Mi"}
    frontend = by_kn["Service", "frontend"]["spec"]
    if override:
        assert be_env["POOL_SIZE"]["value"] == "20"
        assert frontend["type"] == "ClusterIP"
        assert "nodePort" not in frontend["ports"][0]
    else:
        assert "POOL_SIZE" not in be_env
        assert frontend["ports"][0]["nodePort"] == 30080

    expected_db_secret = {"name": f"{by_kn['Cluster', 'demo-pg']['metadata']['name']}-app", "key": "uri"}
    assert be_env["DB_URL"]["valueFrom"]["secretKeyRef"] == expected_db_secret
    assert by_kn["Job", "backend-migration"]["spec"]["template"]["spec"]["containers"][0]["env"] == [
        {"name": "DB_URL", "valueFrom": {"secretKeyRef": expected_db_secret}}
    ]


def test_verify_images_checks_full_image_set(tmp_path):
    package = _load_module("deploy_package", REPO_ROOT / "deploy/package.py")
    bundle, _, images = _make_stub_bundle(tmp_path, "app")
    tools = {name: _tool_binary(name) for name in ("helmfile", "helm")}
    package.verify_images(bundle, tools, images)
    state = bundle / "helmfile.yaml.gotmpl"
    text = state.read_text()
    text = text.replace('"%s/%s:%s@%s" $registry $beImg.repository', '"%s:%s@%s" $beImg.repository')
    state.write_text(text)
    with pytest.raises(RuntimeError, match="Image set mismatch"):
        package.verify_images(bundle, tools, images)


def test_explicit_nulls_unset_chart_defaults(tmp_path):
    bundle, site, _ = _make_stub_bundle(tmp_path, "app")
    site.write_text(
        yaml.safe_dump(
            {
                "registry": "registry.local/demo",
                "namespace": "honey",
                "backend": {"dbSecret": {"key": "custom"}, "resources": None},
                "frontend": {"service": {"nodePort": None}},
            }
        )
    )
    rendered = subprocess.check_output(
        [
            _tool_binary("helmfile"),
            "--helm-binary",
            _tool_binary("helm"),
            "--skip-deps",
            "--state-values-file",
            site,
            "template",
            "--skip-tests",
        ],
        cwd=bundle,
        text=True,
    )
    docs = {(d["kind"], d["metadata"]["name"]): d["spec"] for d in yaml.safe_load_all(rendered) if d}
    backend = docs["Deployment", "backend"]
    assert backend["replicas"] == 4
    container = backend["template"]["spec"]["containers"][0]
    assert "resources" not in container
    db = next(e for e in container["env"] if e["name"] == "DB_URL")
    assert db["valueFrom"]["secretKeyRef"] == {"name": "demo-pg-app", "key": "custom"}
    assert "nodePort" not in docs["Service", "frontend"]["ports"][0]


@pytest.mark.parametrize("flag", ["-n", "--namespace"])
def test_install_rejects_cli_namespace_flag(tmp_path, flag):
    bundle_dir, site, _ = _make_stub_bundle(tmp_path, "app")
    res = subprocess.run(
        [str(bundle_dir / "install.sh"), "-f", str(site), flag, "prod"],
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "Usage:" in res.stderr

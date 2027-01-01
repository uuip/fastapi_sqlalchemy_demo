#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.5"]
# ///
import argparse
import json
import os
import tarfile
from collections.abc import Iterator
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from shutil import copy2
from subprocess import DEVNULL, CalledProcessError, check_call, check_output, run
from tempfile import TemporaryDirectory

import yaml

DEPLOY = Path(__file__).resolve().parent
ROOT = DEPLOY.parent
CACHE_DIR = ROOT / ".cache"
DIST = ROOT / "dist"
REGISTRY = "registry.check/offline"
ARCH_MAP = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
HOST_TOOLS = ("helm", "helmfile", "regctl")


def tool(cfg: dict, platform: str, name: str) -> Path:
    if name in cfg["plugins"]:
        filename = f"{name}-{cfg['plugins'][name]['version']}.tgz"
    else:
        filename = f"{name}-{cfg['tools'][name]['version']}"
    path = DEPLOY / "tools" / platform / filename
    if not path.is_file():
        raise FileNotFoundError(f"Missing {path}. Run ./deploy/tools/download.py first.")
    return path


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def stage_files(cfg: dict, kind: str, installer: dict, bundle: Path) -> None:
    for sub in ("bin", "plugins", "charts", "config"):
        (bundle / sub).mkdir(parents=True, exist_ok=True)
    for name in cfg["tools"]:
        copy2(installer[name], bundle / "bin" / name)
    for name in cfg["plugins"]:
        with tarfile.open(installer[name]) as tar:
            tar.extractall(bundle / "plugins", filter="data")
    for dst, src in (
        ("config/values.example.yaml", DEPLOY / "values.example.yaml"),
        ("install.sh", DEPLOY / "install.sh"),
        ("README.md", DEPLOY / "README.install.md"),
        ("helmfile.yaml.gotmpl", DEPLOY / "helmfile" / f"{kind}.yaml.gotmpl"),
    ):
        copy2(src, bundle / dst)


def cached_chart(helm: Path, chart: dict) -> Path:
    cached = CACHE_DIR / "charts" / f"{chart['name']}-{chart['version']}.tgz"
    if cached.is_file() and sha256(cached) == chart["sha256"]:
        return cached

    cached.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=cached.parent) as tmp:
        check_call([helm, "pull", chart["name"], "--repo", chart["repo"], "--version", chart["version"], "-d", tmp])
        downloaded = Path(tmp) / cached.name
        if (actual := sha256(downloaded)) != chart["sha256"]:
            raise RuntimeError(f"Chart {cached.name} sha256 mismatch: {actual} != {chart['sha256']}")
        return downloaded.replace(cached)


def stage_charts(spec: dict, helm: Path, charts: Path, version: str, *, set_app_version: bool) -> None:
    for chart in spec.get("externalCharts", ()):
        copy2(cached_chart(helm, chart), charts / f"{chart['name']}.tgz")
    flags = ["--version", version, *(["--app-version", version] if set_app_version else [])]
    for name in spec["localCharts"]:
        with TemporaryDirectory(dir=charts) as tmp:
            check_call([helm, "package", DEPLOY / "charts" / name, "-d", tmp, *flags])
            next(Path(tmp).glob("*.tgz")).replace(charts / f"{name}.tgz")


def build_app_images(regctl: Path, oci: str, work: Path) -> dict:
    bake = work / "bake"
    bake.mkdir()
    metadata = bake / "build.json"
    cmd = ["docker", "buildx", "bake", "-f", "docker-bake.hcl", "--provenance=false", "--metadata-file", metadata]
    check_call(cmd, cwd=ROOT, env=os.environ | {"OCI_DIR": str(bake)})
    images = {}
    for name, info in json.loads(metadata.read_text()).items():
        repo = info["image.name"].rsplit(":", 1)[0].removeprefix("docker.io/library/").removeprefix("docker.io/")
        ref = f"{oci}:{name}"
        check_call([regctl, "image", "import", ref, bake / f"{name}.tar"])
        digest = check_output([regctl, "image", "digest", ref], text=True).strip()
        images[name] = {"repository": repo, "tag": digest.removeprefix("sha256:")[:12], "digest": digest}
    return images


def pull_deps_images(cfg: dict, arch: str, regctl: Path, bundle_oci: str) -> dict:
    cache = f"ocidir://{CACHE_DIR / 'oci'}"
    images = {}
    for name, meta in cfg["deps"]["images"].items():
        repo, digest = meta["repository"], meta[arch]
        # A cached manifest alone cannot guarantee that all layers are present.
        copy = [regctl, "image", "copy", f"{cache}@{digest}", f"{bundle_oci}:{name}"]
        if run(copy, stdout=DEVNULL, stderr=DEVNULL).returncode:
            source = f"{meta['registry']}/{repo}@{digest}"
            tag = digest.removeprefix("sha256:")
            check_call([regctl, "image", "copy", "--force-recursive", source, f"{cache}:{tag}"])
            check_call(copy)
        images[name] = {"repository": repo, "tag": f"{meta['tag']}-{arch}", "digest": digest}
    return images


def git_commit() -> str:
    try:
        return check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, stderr=DEVNULL, text=True).strip()
    except FileNotFoundError, CalledProcessError:
        return "unknown"


def _iter_images(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        for key in ("image", "imageName"):
            if isinstance(value := node.get(key), str) and value:
                yield value
        for value in node.values():
            yield from _iter_images(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_images(item)


def verify_images(bundle: Path, tools: dict, images: dict) -> None:
    args = ["--helm-binary", tools["helm"], "--state-values-set", f"registry={REGISTRY},namespace=check"]
    rendered = check_output([tools["helmfile"], *args, "template", "--skip-tests"], cwd=bundle, text=True)
    actual = {ref for doc in yaml.safe_load_all(rendered) if doc for ref in _iter_images(doc)}
    expected = {f"{REGISTRY}/{m['repository']}:{m['tag']}@{m['digest']}" for m in images.values()}
    if actual != expected:
        raise RuntimeError(
            f"Image set mismatch!\n  Only in manifests: {sorted(actual - expected)}\n"
            f"  Only in catalog:   {sorted(expected - actual)}"
        )


def package_bundle(cfg: dict, tools: dict, installer: dict, release: dict) -> Path:
    kind, version, arch = release["bundle"], release["version"], release["targetArch"]
    name = f"fastapi-demo-{kind}-{version}-linux-{arch}"
    DIST.mkdir(exist_ok=True)
    # Stage on the output filesystem so only a finished archive replaces the old one.
    with TemporaryDirectory(dir=DIST) as tmp:
        work = Path(tmp)
        bundle = work / name
        stage_files(cfg, kind, installer, bundle)
        stage_charts(cfg[kind], tools["helm"], bundle / "charts", version, set_app_version=kind == "app")
        oci = f"ocidir://{bundle / 'images/oci'}"
        images = (
            build_app_images(tools["regctl"], oci, work)
            if kind == "app"
            else pull_deps_images(cfg, arch, tools["regctl"], oci)
        )
        built_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        manifest = {"release": {**release, "builtAt": built_at, "images": images}}
        (bundle / "release.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False))
        verify_images(bundle, tools, images)
        archive = work / f"{name}.tar.gz"
        with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
            tar.add(bundle, arcname=name)
        checksum = work / f"{archive.name}.sha256"
        checksum.write_text(f"{sha256(archive)}  {archive.name}\n")
        out = archive.replace(DIST / archive.name)
        checksum.replace(DIST / checksum.name)
        return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Build offline Kubernetes delivery bundles.")
    parser.add_argument("kind", choices=("deps", "app", "all"))
    parser.add_argument("version", nargs="?")
    args = parser.parse_args()
    if args.kind == "deps" and args.version is not None:
        parser.error("deps version is configured in catalog.yaml; do not pass a CLI version")

    host = os.uname()
    host_os = host.sysname.lower()
    arch = ARCH_MAP.get(host.machine.lower())
    if host_os not in ("darwin", "linux") or not arch:
        parser.error(f"Unsupported host platform: {host.sysname} {host.machine}")

    cfg = yaml.safe_load((DEPLOY / "catalog.yaml").read_text())
    helm = CACHE_DIR / "helm"
    os.environ.update(
        HELM_CACHE_HOME=str(helm / "cache"),
        HELM_CONFIG_HOME=str(helm / "config"),
        HELM_DATA_HOME=str(helm / "data"),
        HELMFILE_CACHE_HOME=str(helm / "helmfile"),
    )

    installer = {name: tool(cfg, f"linux-{arch}", name) for name in (*cfg["tools"], *cfg["plugins"])}
    tools = installer if host_os == "linux" else {name: tool(cfg, f"{host_os}-{arch}", name) for name in HOST_TOOLS}

    versions = {
        "deps": str(cfg["deps"]["version"]),
        "app": str(cfg["app"]["version"]) if args.version is None else args.version,
    }
    commit = git_commit()
    for kind in ("deps", "app") if args.kind == "all" else (args.kind,):
        release = {"bundle": kind, "version": versions[kind], "gitCommit": commit, "targetArch": arch}
        print(package_bundle(cfg, tools, installer, release))


if __name__ == "__main__":
    main()

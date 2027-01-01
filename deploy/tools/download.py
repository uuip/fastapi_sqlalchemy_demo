#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.5"]
# ///
import hashlib
import io
import os
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.request import urlopen

import yaml

DEPLOY_DIR = Path(__file__).resolve().parents[1]
TOOLS_DIR = DEPLOY_DIR / "tools"
ARCH_MAP = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
HOST_TOOLS = ("helm", "helmfile", "regctl")


def host_platform() -> tuple[str, str]:
    host = os.uname()
    host_os = host.sysname.lower()
    arch = ARCH_MAP.get(host.machine.lower())
    if host_os not in ("darwin", "linux") or not arch:
        raise RuntimeError(f"Unsupported host platform: {host.sysname} {host.machine}")
    return host_os, arch


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download_item(meta: dict[str, Any], dest: Path, os_name: str, arch: str, *, executable: bool = True) -> None:
    """Download and SHA256-verify one tool or plugin into deploy/tools/."""
    platform_key = f"{os_name}-{arch}"
    expected_sha = meta.get("sha256", {}).get(platform_key)
    if not expected_sha:
        raise RuntimeError(f"Missing sha256 in catalog.yaml for {dest.name} ({platform_key})")
    rel = f"{platform_key}/{dest.name}"
    if dest.is_file():
        if meta.get("member") or sha256(dest) == expected_sha:
            print(f"[skip] {rel}")
            return
        print(f"[re-download] {rel} (sha256 mismatch)")

    dest.parent.mkdir(parents=True, exist_ok=True)
    ctx = {"ver": meta["version"], "ver_no_v": meta["version"].lstrip("v"), "os": os_name, "arch": arch}
    url = meta["url"].format(**ctx)
    print(f"[download] {url} -> {rel}")
    with urlopen(url, timeout=120) as resp:
        raw = resp.read()
    if (actual_sha := hashlib.sha256(raw).hexdigest()) != expected_sha:
        raise RuntimeError(f"SHA256 mismatch for {rel}: got {actual_sha}, expected {expected_sha}")

    if member := meta.get("member"):
        member_path = member.format(**ctx)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
            extracted = tar.extractfile(member_path)
            if extracted is None:
                raise RuntimeError(f"Missing {member_path} in {rel}")
            raw = extracted.read()

    with TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_bytes(raw)
        if executable:
            staged.chmod(0o755)
        staged.replace(dest)


def main() -> None:
    """Download host build tools and Linux installer tools/plugins for this machine's CPU arch."""
    cfg = yaml.safe_load((DEPLOY_DIR / "catalog.yaml").read_text(encoding="utf-8"))
    host_os, arch = host_platform()
    linux_dir = TOOLS_DIR / f"linux-{arch}"

    for name, meta in cfg["tools"].items():
        download_item(meta, linux_dir / f"{name}-{meta['version']}", "linux", arch)
    for name, meta in cfg["plugins"].items():
        download_item(meta, linux_dir / f"{name}-{meta['version']}.tgz", "linux", arch, executable=False)

    if host_os != "linux":
        host_dir = TOOLS_DIR / f"{host_os}-{arch}"
        for name in HOST_TOOLS:
            meta = cfg["tools"][name]
            download_item(meta, host_dir / f"{name}-{meta['version']}", host_os, arch)


if __name__ == "__main__":
    main()

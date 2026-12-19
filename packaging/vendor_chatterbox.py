#!/usr/bin/env python3
"""Vendor the pinned Chatterbox + Perth source into the runtime staging dir.

BUILD-TIME ONLY. Run by packaging/build_windows_runtime.ps1 (or manually on
a dev machine) while assembling the MSIX package. The shipped app contains
this code inside the package and never downloads code at runtime
(Microsoft Store policy 10.2.2: no dynamic code inclusion).

What it does:
  1. Reads packaging/chatterbox-pin.json.
  2. Clones each repo into a temp dir and checks out the pinned commit.
  3. Verifies HEAD == pinned commit (fails the build otherwise).
  4. Copies the package source + LICENSE into
     <staging>/site-packages/{chatterbox,perth} and writes
     <staging>/VENDORED.json recording repo/commit/license.

Usage:
  python packaging/vendor_chatterbox.py --staging build/runtime
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE / "chatterbox-pin.json").read_text())


def run(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def write_dist_info(staging: Path, package: str, clone: Path) -> str:
    """Write pip-style dist-info for a vendored package.

    chatterbox/__init__.py does ``version("chatterbox-tts")`` via
    importlib.metadata at import time, so copying source alone is not
    enough: without dist-info the import raises PackageNotFoundError
    (an ImportError subclass) and generation fails. Name/Version come
    from the pinned repo's own pyproject.toml.
    """
    project = tomllib.loads((clone / "pyproject.toml").read_text())["project"]
    dist_name, version = project["name"], project["version"]
    dist_info = staging / "site-packages" / f"{dist_name.replace('-', '_')}-{version}.dist-info"
    if dist_info.exists():
        shutil.rmtree(dist_info)
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\n"
        f"Name: {dist_name}\n"
        f"Version: {version}\n"
        f"Summary: {project.get('description', '')}\n")
    (dist_info / "top_level.txt").write_text(package + "\n")
    (dist_info / "INSTALLER").write_text("voiceforge-vendor\n")
    (dist_info / "RECORD").write_text(
        f"{package}/__init__.py,,\n"
        f"{dist_info.name}/METADATA,,\n"
        f"{dist_info.name}/RECORD,,\n")
    print(f"dist-info {dist_name} {version} -> {dist_info}")
    return version


def vendor(name: str, repo: str, commit: str, src_rel: str,
           staging: Path, record: dict) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / name
        run("git", "clone", "--filter=blob:none", repo, str(clone))
        run("git", "checkout", "--detach", commit, cwd=clone)
        head = run("git", "rev-parse", "HEAD", cwd=clone)
        if head != commit:
            raise SystemExit(f"{name}: HEAD {head} != pinned {commit}")
        src = clone / src_rel
        if not src.is_dir():
            raise SystemExit(f"{name}: expected package dir {src_rel} not found")
        dest = staging / "site-packages" / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if not (dest / "__init__.py").exists():
            raise SystemExit(f"{name}: vendored {dest} has no __init__.py")
        licence = clone / "LICENSE"
        if licence.exists():
            shutil.copy2(licence, staging / f"LICENSE-{name}")
        version = write_dist_info(staging, name, clone)
        record[name] = {"repo": repo, "commit": commit, "version": version}
        print(f"vendored {name} @ {commit[:12]} -> {dest}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staging", required=True,
                    help="runtime staging dir (created if missing)")
    args = ap.parse_args()
    staging = Path(args.staging)
    (staging / "site-packages").mkdir(parents=True, exist_ok=True)

    record: dict = {}
    cb = PIN["chatterbox"]
    vendor("chatterbox", cb["repo"], cb["commit"], "src/chatterbox",
           staging, record)
    perth = PIN["perth_watermarker"]
    # Perth repo layout at the pinned commit: package dir is src/perth
    # (verified 2026-12-19). The first Windows test build used "perth"
    # here, vendor() exited, the build script did not check the exit
    # code, and the shipped app had no perth package at all.
    vendor("perth", perth["repo"], perth["commit"], "src/perth",
           staging, record)

    (staging / "VENDORED.json").write_text(json.dumps(record, indent=2))
    print(f"wrote {staging / 'VENDORED.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

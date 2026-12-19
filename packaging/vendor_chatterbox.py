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
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE / "chatterbox-pin.json").read_text())


def run(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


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
        record[name] = {"repo": repo, "commit": commit}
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

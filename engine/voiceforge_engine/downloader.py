"""Resumable, checksum-verified downloader for model-pack data files.

Downloads to ``<dest>.part`` and resumes with an HTTP Range request when the
server supports it. The finished file is only moved into place after its
SHA-256 matches the pinned manifest value.
"""
from __future__ import annotations

import hashlib
import os
import urllib.request
from collections.abc import Callable
from pathlib import Path

from .errors import EngineError

ProgressFn = Callable[[int, int | None], None]  # (bytes_done, bytes_total)


def sha256_of(path: Path, block: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(block), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(
    url: str,
    dest: Path,
    expected_sha256: str,
    progress: ProgressFn | None = None,
    opener=None,
    timeout: float = 60.0,
) -> Path:
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise EngineError("INSECURE_URL", "Model downloads must use HTTPS.")
    if not expected_sha256:
        raise EngineError("CHECKSUM_MISSING",
                          "Refusing to download a model file without a pinned checksum.")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and sha256_of(dest) == expected_sha256:
        if progress:
            progress(dest.stat().st_size, dest.stat().st_size)
        return dest

    part = dest.with_suffix(dest.suffix + ".part")
    existing = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"User-Agent": "VoiceForgeLocal/0.1"})
    if existing:
        request.add_header("Range", f"bytes={existing}-")

    open_fn = opener.open if opener is not None else urllib.request.urlopen
    try:
        response = open_fn(request, timeout=timeout)
    except Exception as exc:  # network errors surface as structured errors
        raise EngineError("DOWNLOAD_FAILED", f"Download failed: {exc}",
                          hint="Check your internet connection and try again; "
                               "the download will resume where it stopped.") from exc

    with response:
        status = getattr(response, "status", 200)
        resumed = existing > 0 and status == 206
        if existing and not resumed:
            existing = 0  # server ignored Range; start over
        length = response.headers.get("Content-Length")
        total = (existing + int(length)) if length else None
        mode = "ab" if resumed else "wb"
        done = existing
        with open(part, mode) as fh:
            while True:
                block = response.read(256 * 1024)
                if not block:
                    break
                fh.write(block)
                done += len(block)
                if progress:
                    progress(done, total)

    actual = sha256_of(part)
    if actual != expected_sha256:
        part.unlink(missing_ok=True)
        raise EngineError("CHECKSUM_MISMATCH",
                          "Downloaded file failed checksum verification and was discarded.")
    os.replace(part, dest)
    return dest

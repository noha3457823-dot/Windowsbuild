"""Stdlib HTTP server bridging the UI and the engine.

In the installed app this runs as a bundled sidecar on 127.0.0.1 only,
spawned by the Tauri shell with a free port and an app-data directory:

    python run_server.py --port <port> --data-dir <app-data>

Endpoints:
  GET    /health
  GET    /packs                          (installed verified on disk)
  POST   /packs/<id>/download            (starts async job, 202)
  GET    /packs/<id>/download            (job status + byte progress)
  GET    /voices
  POST   /voices                         (profile with existing path)
  POST   /voices/sample                  (base64 audio -> app-data file)
  GET    /voices/<id>/sample             (sample audio for playback)
  DELETE /voices/<id>
  POST   /generate                       (voice_id or voice_sample_path;
                                          {"async": true} -> 202 + job)
  GET    /generate/status                (async job: chunk progress)
  GET    /files/output.wav

All errors are structured JSON. No audio is ever fabricated.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import json
import mimetypes
import os
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import __version__
from .adapter import GenerateRequest, device_info, generate
from .chunking import chunk_text, estimate_seconds
from .downloader import download_file
from .errors import EngineError
from .packs import CATALOG, Pack, get_pack, pack_total_bytes, validate_pack
from .voices import VoiceStore


def default_data_dir() -> Path:
    env = os.environ.get("VOICEFORGE_DATA_DIR")
    if env:
        return Path(env)
    return Path.home() / ".voiceforge-local"


def pack_file_dest(models_dir: Path, pack: Pack, f) -> Path:
    return models_dir / ("shared" if f.shared else pack.id) / f.name


def pack_installed(models_dir: Path, pack: Pack) -> bool:
    """Installed = every pinned file present with the pinned byte size.

    Checksums are verified at download time; re-hashing ~2 GB on every
    status poll would be wasteful. A size mismatch means not installed.
    """
    for f in pack.files:
        dest = pack_file_dest(models_dir, pack, f)
        if not dest.exists() or dest.stat().st_size != f.size_bytes:
            return False
    return True


class DownloadManager:
    """One background download job per pack, with byte-level progress."""

    def __init__(self, models_dir: Path):
        self.models_dir = Path(models_dir)
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}

    def status(self, pack: Pack) -> dict:
        with self._lock:
            job = dict(self._jobs.get(pack.id) or {})
        installed = pack_installed(self.models_dir, pack)
        if not job:
            job = {"state": "done" if installed else "idle"}
        job.update({
            "pack": pack.id,
            "installed": installed,
            "bytes_total": pack_total_bytes(pack),
        })
        total = job["bytes_total"]
        done = job.get("bytes_done", total if installed else 0)
        job["bytes_done"] = done
        job["percent"] = round(100.0 * done / total, 1) if total else 0.0
        return job

    def start(self, pack: Pack) -> dict:
        problems = validate_pack(pack)
        if problems:
            raise EngineError(
                "MANIFEST_INCOMPLETE",
                "This pack cannot be downloaded yet: " + "; ".join(problems),
                hint="Its model files are not pinned yet. English Light is "
                     "ready; other packs will be enabled when pinned.")
        with self._lock:
            current = self._jobs.get(pack.id)
            if current and current.get("state") == "downloading":
                return self.status(pack)
            self._jobs[pack.id] = {
                "state": "downloading", "bytes_done": 0, "file": None,
                "error": None,
            }
        thread = threading.Thread(target=self._run, args=(pack,),
                                  daemon=True, name=f"download-{pack.id}")
        thread.start()
        return self.status(pack)

    def _set(self, pack_id: str, **fields) -> None:
        with self._lock:
            self._jobs.setdefault(pack_id, {}).update(fields)

    def _run(self, pack: Pack) -> None:
        completed = 0
        try:
            for f in pack.files:
                dest = pack_file_dest(self.models_dir, pack, f)
                self._set(pack.id, file=f.name, bytes_done=completed)

                def progress(done, _total, base=completed):
                    self._set(pack.id, bytes_done=base + done)

                download_file(f.url, dest, f.sha256, progress=progress)
                completed += f.size_bytes or dest.stat().st_size
                self._set(pack.id, bytes_done=completed)
            self._set(pack.id, state="done", file=None,
                      bytes_done=pack_total_bytes(pack))
        except EngineError as exc:
            self._set(pack.id, state="error", error=exc.to_dict())
        except Exception as exc:
            self._set(pack.id, state="error",
                      error={"code": "INTERNAL", "message": str(exc)})


class GenerateManager:
    """One async generation job with real chunk progress.

    A 2,000-word script is ~55 chunks and can run for many minutes; the
    UI polls /generate/status and shows "part X of Y" instead of a fake
    progress bar. The synchronous POST /generate path stays for tests
    and simple callers.
    """

    def __init__(self, models_dir: Path, output_dir: Path):
        self.models_dir = Path(models_dir)
        self.output_dir = Path(output_dir)
        self._lock = threading.Lock()
        self._job: dict = {"state": "idle"}

    def status(self) -> dict:
        with self._lock:
            return dict(self._job)

    def start(self, req: GenerateRequest) -> dict:
        with self._lock:
            if self._job.get("state") == "running":
                raise EngineError(
                    "GENERATION_BUSY",
                    "A generation is already running.",
                    hint="Wait for it to finish, then generate again.")
            self._job = {"state": "running", "chunks_done": 0,
                         "chunks_total": len(chunk_text(req.text)),
                         "error": None}
        threading.Thread(target=self._run, args=(req,), daemon=True,
                         name="generate").start()
        return self.status()

    def _run(self, req: GenerateRequest) -> None:
        def progress(done, total):
            with self._lock:
                self._job.update(chunks_done=done, chunks_total=total)
        try:
            out = generate(req, self.models_dir, self.output_dir,
                           progress=progress)
            with self._lock:
                self._job.update(
                    state="done", output_path=str(out),
                    chunks_done=self._job.get("chunks_total", 0),
                    estimated_seconds=estimate_seconds(req.text))
        except EngineError as exc:
            with self._lock:
                self._job.update(state="error", error=exc.to_dict())
        except Exception as exc:
            with self._lock:
                self._job.update(state="error",
                                 error={"code": "INTERNAL",
                                        "message": str(exc)})


def make_handler(data_dir: Path):
    data_dir = Path(data_dir)
    models_dir = data_dir / "models"
    store = VoiceStore(data_dir)
    downloads = DownloadManager(models_dir)
    generate_jobs = GenerateManager(models_dir, data_dir / "output")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods",
                             "GET, POST, DELETE, OPTIONS")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path) -> None:
            body = path.read_bytes()
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            return json.loads(self.rfile.read(length) or b"{}")

        def log_message(self, *args):
            pass

        def do_OPTIONS(self):
            self._send(204, {})

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == "/health":
                    self._send(200, {"ok": True, "version": __version__,
                                     "data_dir": str(data_dir),
                                     "device": device_info()})
                elif path == "/generate/status":
                    self._send(200, generate_jobs.status())
                elif path == "/packs":
                    packs = []
                    for pack in CATALOG:
                        entry = pack.to_dict()
                        entry["installed"] = pack_installed(models_dir, pack)
                        entry["manifest_problems"] = validate_pack(pack)
                        entry["download"] = downloads.status(pack)
                        packs.append(entry)
                    self._send(200, {"packs": packs})
                elif path.startswith("/packs/") and path.endswith("/download"):
                    pack = get_pack(path.split("/")[2])
                    self._send(200, downloads.status(pack))
                elif path == "/voices":
                    self._send(200, {"voices": [asdict(v) for v in store.list()]})
                elif path.startswith("/voices/") and path.endswith("/sample"):
                    profile = store.get(path.split("/")[2])
                    sample = Path(profile.sample_path)
                    if not profile.sample_path or not sample.exists():
                        raise EngineError("SAMPLE_MISSING",
                                          "The reference voice sample file "
                                          "could not be found.")
                    self._send_file(sample)
                elif path == "/files/output.wav":
                    out = data_dir / "output" / "output.wav"
                    if not out.exists():
                        self._send(404, {"error": {"code": "NOT_FOUND",
                                                   "message": "No generated audio yet."}})
                    else:
                        self._send_file(out)
                else:
                    self._send(404, {"error": {"code": "NOT_FOUND", "message": path}})
            except EngineError as exc:
                self._send(400, {"error": exc.to_dict()})

        def do_DELETE(self):
            path = urlparse(self.path).path
            if path.startswith("/voices/"):
                store.delete(path.rsplit("/", 1)[1])
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": {"code": "NOT_FOUND", "message": path}})

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                body = self._body()
                if path == "/voices/sample":
                    raw = body.get("audio_base64", "")
                    if "," in raw[:64]:
                        raw = raw.split(",", 1)[1]
                    try:
                        audio = base64.b64decode(raw, validate=True)
                    except (binascii.Error, ValueError) as exc:
                        raise EngineError("SAMPLE_ENCODING",
                                          "Sample audio was not valid base64.") from exc
                    filename = body.get("filename", "sample.webm")
                    ext = Path(filename).suffix or ".webm"
                    profile = store.add_sample(
                        name=body.get("name", ""), audio=audio, extension=ext,
                        duration_seconds=body.get("duration_seconds"),
                        consent_confirmed=bool(body.get("consent_confirmed")))
                    self._send(201, {"voice": asdict(profile)})
                elif path == "/voices":
                    profile = store.add(
                        name=body.get("name", ""),
                        sample_path=body.get("sample_path", ""),
                        duration_seconds=body.get("duration_seconds"),
                        consent_confirmed=bool(body.get("consent_confirmed")))
                    self._send(201, {"voice": asdict(profile)})
                elif path.startswith("/packs/") and path.endswith("/download"):
                    pack = get_pack(path.split("/")[2])
                    self._send(202, downloads.start(pack))
                elif path == "/generate":
                    sample_path = body.get("voice_sample_path", "")
                    voice_id = body.get("voice_id")
                    if voice_id:
                        profile = store.get(voice_id)
                        sample_path = profile.sample_path
                    if not sample_path:
                        raise EngineError(
                            "SAMPLE_MISSING",
                            "This voice has no sample file on disk yet.",
                            hint="Add the voice again so its sample is saved "
                                 "in the app folder, then generate.")
                    text = body.get("text", "")
                    req = GenerateRequest(
                        text=text, voice_sample_path=sample_path,
                        pack_id=body.get("pack_id", "english-light"),
                        language=body.get("language", "en"),
                        settings=body.get("settings"))
                    if body.get("async"):
                        self._send(202, generate_jobs.start(req))
                    else:
                        out = generate(req, models_dir, data_dir / "output")
                        self._send(200, {"ok": True, "output_path": str(out),
                                         "chunks": len(chunk_text(text)),
                                         "estimated_seconds": estimate_seconds(text)})
                else:
                    self._send(404, {"error": {"code": "NOT_FOUND", "message": path}})
            except EngineError as exc:
                self._send(400, {"error": exc.to_dict()})
            except Exception as exc:
                self._send(500, {"error": {"code": "INTERNAL", "message": str(exc)}})

    return Handler


def make_server(port: int = 8765, data_dir: Path | None = None) -> ThreadingHTTPServer:
    data_dir = Path(data_dir) if data_dir else default_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(data_dir))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="VoiceForge Local engine")
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("VOICEFORGE_ENGINE_PORT", "8765")))
    parser.add_argument("--data-dir", default=None,
                        help="app-data directory (voices, models, output)")
    args = parser.parse_args(argv)
    server = make_server(args.port,
                         Path(args.data_dir) if args.data_dir else None)
    print(f"VOICEFORGE_ENGINE_READY port={server.server_address[1]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()

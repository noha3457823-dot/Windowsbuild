import base64
import hashlib
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from voiceforge_engine.packs import Pack, PackFile
from voiceforge_engine.server import DownloadManager, make_server, pack_installed
from voiceforge_engine.voices import VoiceStore


def call(base, method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_server(0, Path(self.tmp.name))
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_sample_saved_to_app_data_and_used_by_voice_id(self):
        audio = b"RIFF-fake-wav-bytes-for-storage-test"
        status, body = call(self.base, "POST", "/voices/sample", {
            "name": "Mine", "filename": "mine.wav", "duration_seconds": 20,
            "consent_confirmed": True,
            "audio_base64": base64.b64encode(audio).decode()})
        self.assertEqual(status, 201)
        voice = body["voice"]
        sample = Path(voice["sample_path"])
        self.assertTrue(sample.exists())
        self.assertEqual(sample.parent.name, "voices")
        self.assertEqual(sample.read_bytes(), audio)

        # Playback endpoint serves the saved file.
        with urllib.request.urlopen(
                f"{self.base}/voices/{voice['id']}/sample", timeout=5) as res:
            self.assertEqual(res.read(), audio)

        # Generate by voice_id resolves the on-disk sample; it then fails
        # honestly on the missing runtime/model, never fabricating audio.
        status, body = call(self.base, "POST", "/generate", {
            "text": "Hello world.", "voice_id": voice["id"],
            "pack_id": "english-light", "language": "en"})
        self.assertEqual(status, 400)
        self.assertIn(body["error"]["code"],
                      ("RUNTIME_MISSING", "MODEL_NOT_INSTALLED"))

        # Delete removes profile and sample file.
        status, _ = call(self.base, "DELETE", f"/voices/{voice['id']}")
        self.assertEqual(status, 200)
        self.assertFalse(sample.exists())

    def test_sample_requires_consent_and_known_format(self):
        payload = {"name": "Mine", "filename": "mine.exe",
                   "duration_seconds": 20, "consent_confirmed": True,
                   "audio_base64": base64.b64encode(b"x").decode()}
        status, body = call(self.base, "POST", "/voices/sample", payload)
        self.assertEqual((status, body["error"]["code"]), (400, "SAMPLE_FORMAT"))
        payload.update(filename="mine.wav", consent_confirmed=False)
        status, body = call(self.base, "POST", "/voices/sample", payload)
        self.assertEqual(body["error"]["code"], "CONSENT_REQUIRED")

    def test_packs_installed_verified_and_unpinned_refused(self):
        status, body = call(self.base, "GET", "/packs")
        self.assertEqual(status, 200)
        packs = {p["id"]: p for p in body["packs"]}
        self.assertFalse(packs["english-light"]["installed"])
        self.assertEqual(packs["english-light"]["download"]["state"], "idle")
        self.assertEqual(packs["english-light"]["download"]["bytes_total"],
                         1_942_099_748)
        status, body = call(self.base, "POST", "/packs/bangla-beta/download", {})
        self.assertEqual((status, body["error"]["code"]),
                         (400, "MANIFEST_INCOMPLETE"))

    def test_health_reports_device_and_async_generate_job(self):
        status, body = call(self.base, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertIn(body["device"]["device"], ("cpu", "cuda"))
        # Async job: fails honestly (no pack/runtime here) but reports
        # chunk progress fields instead of hanging the request.
        status, body = call(self.base, "POST", "/voices/sample", {
            "name": "Mine", "filename": "mine.wav", "duration_seconds": 20,
            "consent_confirmed": True,
            "audio_base64": base64.b64encode(b"RIFF-fake").decode()})
        voice = body["voice"]
        status, body = call(self.base, "POST", "/generate", {
            "async": True, "text": "Hello world. Another sentence here.",
            "voice_id": voice["id"], "pack_id": "english-light",
            "language": "en"})
        self.assertEqual(status, 202)
        self.assertEqual(body["state"], "running")
        self.assertGreaterEqual(body["chunks_total"], 1)
        deadline = time.time() + 10
        while time.time() < deadline:
            status, body = call(self.base, "GET", "/generate/status")
            if body["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(body["state"], "error")
        self.assertIn(body["error"]["code"],
                      ("RUNTIME_MISSING", "MODEL_NOT_INSTALLED"))


class DownloadManagerTests(unittest.TestCase):
    def test_real_download_progress_and_installed(self):
        blob = b"model-bytes" * 5000
        sha = hashlib.sha256(blob).hexdigest()

        class FileHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

            def log_message(self, *args):
                pass

        file_server = ThreadingHTTPServer(("127.0.0.1", 0), FileHandler)
        threading.Thread(target=file_server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                models = Path(tmp) / "models"
                pack = Pack(
                    id="tiny", name="Tiny", tagline="", model="test",
                    languages=["en"], approx_size_gb=0.0, cpu_friendly=True,
                    files=[PackFile(
                        name="tiny.bin", size_bytes=len(blob),
                        url=f"http://127.0.0.1:{file_server.server_address[1]}/tiny.bin",
                        sha256=sha)])
                # Drive the job body directly (start() rightly refuses
                # non-https manifests for real packs).
                manager = DownloadManager(models)
                manager._jobs["tiny"] = {"state": "downloading",
                                         "bytes_done": 0}
                manager._run(pack)
                status = manager.status(pack)
                self.assertEqual(status["state"], "done")
                self.assertEqual(status["percent"], 100.0)
                self.assertTrue(status["installed"])
                self.assertTrue(pack_installed(models, pack))
        finally:
            file_server.shutdown()
            file_server.server_close()


class VoiceStoreSampleTests(unittest.TestCase):
    def test_add_sample_writes_under_voices_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VoiceStore(Path(tmp))
            profile = store.add_sample("Mine", b"abc", "wav", 20, True)
            self.assertTrue(Path(profile.sample_path).exists())
            self.assertEqual(Path(profile.sample_path).suffix, ".wav")


if __name__ == "__main__":
    unittest.main()

import hashlib
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from voiceforge_engine.downloader import download_file
from voiceforge_engine.errors import EngineError

PAYLOAD = b"voiceforge-model-data-" * 5000  # ~110 KB
SHA = hashlib.sha256(PAYLOAD).hexdigest()


class RangeHandler(BaseHTTPRequestHandler):
    seen_ranges = []

    def do_GET(self):
        RangeHandler.seen_ranges.append(self.headers.get("Range"))
        start = 0
        if self.headers.get("Range"):
            start = int(self.headers["Range"].removeprefix("bytes=").rstrip("-"))
            body = PAYLOAD[start:]
            self.send_response(206)
            self.send_header("Content-Range",
                             f"bytes {start}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}")
        else:
            body = PAYLOAD
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class DownloaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def url(self):
        return f"http://127.0.0.1:{self.port}/model.safetensors"

    def test_fresh_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "model.safetensors"
            seen = []
            download_file(self.url(), dest, SHA,
                          progress=lambda d, t: seen.append((d, t)))
            self.assertEqual(dest.read_bytes(), PAYLOAD)
            self.assertEqual(seen[-1], (len(PAYLOAD), len(PAYLOAD)))

    def test_resume_from_part_file(self):
        RangeHandler.seen_ranges.clear()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "model.safetensors"
            part = dest.with_suffix(dest.suffix + ".part")
            part.write_bytes(PAYLOAD[:40000])
            download_file(self.url(), dest, SHA)
            self.assertEqual(dest.read_bytes(), PAYLOAD)
            self.assertIn("bytes=40000-", RangeHandler.seen_ranges)

    def test_checksum_mismatch_discards(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "model.safetensors"
            with self.assertRaises(EngineError) as ctx:
                download_file(self.url(), dest, "0" * 64)
            self.assertEqual(ctx.exception.code, "CHECKSUM_MISMATCH")
            self.assertFalse(dest.exists())

    def test_refuses_insecure_and_unpinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "m.bin"
            with self.assertRaises(EngineError):
                download_file("http://example.com/m.bin", dest, SHA)
            with self.assertRaises(EngineError):
                download_file(self.url(), dest, "")


if __name__ == "__main__":
    unittest.main()

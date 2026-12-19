"""Adapter must load only from the local pack dir, never download.

Uses fake torch/chatterbox modules — no real runtime or weights here.
"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))

from voiceforge_engine import adapter
from voiceforge_engine.errors import EngineError
from voiceforge_engine.packs import get_pack


def _fake_modules(calls):
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)

    turbo = types.ModuleType("chatterbox.tts_turbo")

    class FakeTurbo:
        @classmethod
        def from_local(cls, ckpt_dir, device, nano=False):
            calls.append(("from_local", Path(ckpt_dir), device, nano))
            return cls()

        @classmethod
        def from_pretrained(cls, *a, **k):  # must never be called
            raise AssertionError("from_pretrained would download at runtime")

    turbo.ChatterboxTurboTTS = FakeTurbo
    chatterbox = types.ModuleType("chatterbox")
    chatterbox.tts_turbo = turbo
    return {"torch": torch, "chatterbox": chatterbox,
            "chatterbox.tts_turbo": turbo}


class AdapterOfflineTests(unittest.TestCase):
    def _make_pack(self, tmp):
        pack = get_pack("english-light")
        pack_dir = Path(tmp) / pack.id
        pack_dir.mkdir(parents=True)
        for f in pack.files:
            (pack_dir / f.name).write_bytes(b"x")
        return pack, pack_dir

    def test_english_light_loads_from_local_with_nano(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            pack, pack_dir = self._make_pack(tmp)
            with mock.patch.dict(sys.modules, _fake_modules(calls)), \
                    mock.patch.dict(os.environ, {}, clear=False):
                for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
                    os.environ.pop(key, None)
                model = adapter._load_model(pack, Path(tmp))
                self.assertIsNotNone(model)
                self.assertEqual(os.environ.get("HF_HUB_OFFLINE"), "1")
                self.assertEqual(os.environ.get("TRANSFORMERS_OFFLINE"), "1")
            self.assertEqual(calls, [("from_local", pack_dir, "cpu", True)])

    def test_import_error_detail_is_surfaced(self):
        # First Windows test: a missing vendored 'perth' package hid
        # behind a generic message. The real cause must reach the UI.
        calls = []
        mods = _fake_modules(calls)

        class BrokenTurbo:
            @classmethod
            def from_local(cls, *a, **k):
                raise ImportError("No module named 'perth'")

        mods["chatterbox.tts_turbo"].ChatterboxTurboTTS = BrokenTurbo
        with tempfile.TemporaryDirectory() as tmp:
            pack, _ = self._make_pack(tmp)
            with mock.patch.dict(sys.modules, mods):
                with self.assertRaises(EngineError) as ctx:
                    adapter._load_model(pack, Path(tmp))
            self.assertEqual(ctx.exception.code, "RUNTIME_MISSING")
            self.assertIn("No module named 'perth'", ctx.exception.message)

    def test_torch_import_error_detail_is_surfaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack, _ = self._make_pack(tmp)
            with mock.patch.dict(sys.modules, {"torch": None}):
                with self.assertRaises(EngineError) as ctx:
                    adapter._load_model(pack, Path(tmp))
            self.assertEqual(ctx.exception.code, "RUNTIME_MISSING")
            self.assertIn("torch", ctx.exception.message)

    def test_missing_pack_files_reported_before_runtime(self):
        pack = get_pack("english-light")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(EngineError) as ctx:
                adapter._load_model(pack, Path(tmp))
            self.assertEqual(ctx.exception.code, "MODEL_NOT_INSTALLED")
            self.assertIn("t3_nano_v1.safetensors", ctx.exception.message)


if __name__ == "__main__":
    unittest.main()

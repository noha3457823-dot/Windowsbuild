"""Multi-chunk generation must join chunks and save plain PCM16 WAV.

Regression: chunks were saved as float32 WAV (WAVE format 3) and joined
with the stdlib wave module, which raised "unknown format: 3" on the
first multi-chunk script on the user's PC. Single-chunk scripts worked
because no join happened.
"""
import struct
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))

from voiceforge_engine import adapter
from voiceforge_engine.packs import get_pack


class FakeTensor:
    """Minimal stand-in for a [1, T] float waveform tensor."""

    def __init__(self, samples):
        self.samples = list(samples)

    def dim(self):
        return 2

    def unsqueeze(self, dim):
        return self

    def detach(self):
        return self

    def cpu(self):
        return self


def _fake_modules(save_calls):
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    torch.cat = lambda tensors, dim=-1: FakeTensor(
        [s for t in tensors for s in t.samples])

    turbo = types.ModuleType("chatterbox.tts_turbo")

    class FakeTurbo:
        sr = 24000

        @classmethod
        def from_local(cls, ckpt_dir, device, nano=False):
            return cls()

        def generate(self, text, audio_prompt_path=None, **kwargs):
            # 100 samples per chunk, value encodes chunk length parity.
            return FakeTensor([0.25] * 100)

    turbo.ChatterboxTurboTTS = FakeTurbo
    chatterbox = types.ModuleType("chatterbox")
    chatterbox.tts_turbo = turbo

    torchaudio = types.ModuleType("torchaudio")

    def fake_save(path, tensor, sample_rate, encoding=None,
                  bits_per_sample=None):
        save_calls.append((encoding, bits_per_sample, sample_rate))
        assert encoding == "PCM_S" and bits_per_sample == 16
        frames = b"".join(
            struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767))
            for s in tensor.samples)
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(sample_rate)
            fh.writeframes(frames)

    torchaudio.save = fake_save
    return {"torch": torch, "chatterbox": chatterbox,
            "chatterbox.tts_turbo": turbo, "torchaudio": torchaudio}


class GenerateJoinTests(unittest.TestCase):
    def _run(self, text):
        save_calls = []
        with tempfile.TemporaryDirectory() as tmp:
            pack = get_pack("english-light")
            pack_dir = Path(tmp) / "models" / pack.id
            pack_dir.mkdir(parents=True)
            for f in pack.files:
                (pack_dir / f.name).write_bytes(b"x")
            sample = Path(tmp) / "sample.wav"
            sample.write_bytes(b"x")
            req = adapter.GenerateRequest(
                text=text, voice_sample_path=str(sample),
                pack_id="english-light")
            with mock.patch.dict(sys.modules, _fake_modules(save_calls)):
                out = adapter.generate(req, Path(tmp) / "models",
                                       Path(tmp) / "work")
            with wave.open(str(out), "rb") as fh:
                params = (fh.getnchannels(), fh.getsampwidth(),
                          fh.getframerate(), fh.getnframes())
            return save_calls, params

    def test_multi_chunk_joins_and_saves_pcm16(self):
        sentence = ("This is a documentary sentence written to test the "
                    "voice generation pipeline on a local computer. ")
        text = sentence * 12  # ~1,300 chars -> several chunks
        self.assertGreater(len(adapter.chunk_text(text)), 1)
        save_calls, params = self._run(text)
        chunks = len(adapter.chunk_text(text))
        self.assertEqual(save_calls, [("PCM_S", 16, 24000)])
        self.assertEqual(params, (1, 2, 24000, 100 * chunks))

    def test_single_chunk_also_pcm16(self):
        save_calls, params = self._run("Hello world.")
        self.assertEqual(save_calls, [("PCM_S", 16, 24000)])
        self.assertEqual(params, (1, 2, 24000, 100))


class _FlakyTurbo:
    """Fails a scripted number of times per device, then succeeds."""
    sr = 24000
    plan = {}          # device -> list of exceptions to raise first
    loads = []         # devices from_local was called with

    @classmethod
    def from_local(cls, ckpt_dir, device, nano=False):
        cls.loads.append(device)
        obj = cls()
        obj.device = device
        return obj

    def generate(self, text, audio_prompt_path=None, **kwargs):
        queue = self.plan.get(self.device) or []
        if queue:
            raise queue.pop(0)
        return FakeTensor([0.25] * 100)


def _modules_with(turbo_cls, cuda_available):
    save_calls = []
    modules = _fake_modules(save_calls)
    modules["chatterbox.tts_turbo"].ChatterboxTurboTTS = turbo_cls
    modules["torch"].cuda = types.SimpleNamespace(
        is_available=lambda: cuda_available,
        empty_cache=lambda: None,
        get_device_properties=lambda i: types.SimpleNamespace(
            name="NVIDIA GeForce RTX 4060", total_memory=8_000_000_000))
    modules["torch"].__version__ = "2.6.0+cu124"
    return modules


class RetryFallbackTests(unittest.TestCase):
    def _run(self, text, turbo_cls, cuda_available):
        _FlakyTurbo.loads = []
        adapter._DEVICE_INFO = None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pack = get_pack("english-light")
                pack_dir = Path(tmp) / "models" / pack.id
                pack_dir.mkdir(parents=True)
                for f in pack.files:
                    (pack_dir / f.name).write_bytes(b"x")
                sample = Path(tmp) / "sample.wav"
                sample.write_bytes(b"x")
                req = adapter.GenerateRequest(
                    text=text, voice_sample_path=str(sample),
                    pack_id="english-light")
                progress = []
                with mock.patch.dict(
                        sys.modules,
                        _modules_with(turbo_cls, cuda_available)):
                    out = adapter.generate(
                        req, Path(tmp) / "models", Path(tmp) / "work",
                        progress=lambda d, t: progress.append((d, t)))
                self.assertTrue(out.exists())
                return progress
        finally:
            adapter._DEVICE_INFO = None

    def test_chunk_retries_then_succeeds(self):
        _FlakyTurbo.plan = {"cpu": [RuntimeError("boom"),
                                     RuntimeError("boom again")]}
        progress = self._run("Hello world.", _FlakyTurbo, False)
        self.assertEqual(progress, [(1, 1)])
        self.assertEqual(_FlakyTurbo.loads, ["cpu"])

    def test_cuda_oom_falls_back_to_cpu_and_finishes(self):
        _FlakyTurbo.plan = {
            "cuda": [RuntimeError("CUDA out of memory. Tried to allocate")],
            "cpu": [],
        }
        sentence = ("This is a documentary sentence written to test the "
                    "voice generation pipeline on a local computer. ")
        progress = self._run(sentence * 12, _FlakyTurbo, True)
        self.assertEqual(_FlakyTurbo.loads, ["cuda", "cpu"])
        self.assertEqual(progress[-1][0], progress[-1][1])
        self.assertGreater(progress[-1][1], 1)

    def test_permanent_failure_names_the_chunk(self):
        _FlakyTurbo.plan = {"cpu": [RuntimeError("always")] * 10}
        adapter._DEVICE_INFO = None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pack = get_pack("english-light")
                pack_dir = Path(tmp) / "models" / pack.id
                pack_dir.mkdir(parents=True)
                for f in pack.files:
                    (pack_dir / f.name).write_bytes(b"x")
                sample = Path(tmp) / "sample.wav"
                sample.write_bytes(b"x")
                req = adapter.GenerateRequest(
                    text="Hello world this is the opening line.",
                    voice_sample_path=str(sample), pack_id="english-light")
                with mock.patch.dict(sys.modules,
                                     _modules_with(_FlakyTurbo, False)):
                    with self.assertRaises(Exception) as ctx:
                        adapter.generate(req, Path(tmp) / "models",
                                         Path(tmp) / "work")
                self.assertEqual(ctx.exception.code, "CHUNK_FAILED")
                self.assertIn("part 1 of 1", ctx.exception.message)
                self.assertIn("Hello world", ctx.exception.message)
        finally:
            adapter._DEVICE_INFO = None

    def test_device_info_reports_gpu_name_and_vram(self):
        adapter._DEVICE_INFO = None
        try:
            with mock.patch.dict(sys.modules,
                                 _modules_with(_FlakyTurbo, True)):
                info = adapter.device_info()
            self.assertEqual(info["device"], "cuda")
            self.assertIn("RTX 4060", info["gpu_name"])
            self.assertEqual(info["vram_gb"], 8.0)
        finally:
            adapter._DEVICE_INFO = None


if __name__ == "__main__":
    unittest.main()

"""Chatterbox generation adapter.

torch / chatterbox-tts are lazy-imported only when real generation runs, so
the prototype engine works (and tests pass) on machines without them. If the
runtime or the downloaded model pack is missing, this raises a structured
EngineError — it never fabricates audio.

Loading policy (offline promise): models load ONLY from the local pack
directory the in-app GET download created, via ``from_local`` in the pinned
Chatterbox source (commit ab55923c27757c90cfcc407baa57dc25a7d25217, MIT;
see packaging/chatterbox-pin.json). ``from_pretrained`` is never called —
it would download from Hugging Face at generation time. HF offline env
flags are set before importing chatterbox/transformers so even the
tokenizer load cannot reach the network. The pip ``chatterbox-tts`` 0.1.7
package has no ``nano=True`` support, so the Store build bundles the
pinned source instead (packaging/vendor_chatterbox.py).

Device policy (user instruction 2026-12-19): use the NVIDIA GPU by
default when one is present, fall back to CPU when there is none — and
also fall back to CPU mid-generation if CUDA fails (OOM/driver), so a
long script still finishes. The bundled runtime therefore ships CUDA
PyTorch (cu124), which runs on CPU too when no GPU/driver is present.
First real generation succeeded on the user's PC 2026-12-19 (33 s of
audio in ~2 min on CPU). Never fake audio.
"""
from __future__ import annotations

import inspect
import os
from dataclasses import dataclass
from pathlib import Path

from .chunking import MAX_WORDS_PER_GENERATION, chunk_text, count_words
from .errors import EngineError
from .packs import Pack, get_pack

DEFAULT_SETTINGS = {
    "temperature": 0.3,
    "exaggeration": 0.5,
    "cfg_weight": 0.5,
    "repetition_penalty": 1.2,
}


@dataclass
class GenerateRequest:
    text: str
    voice_sample_path: str
    pack_id: str
    language: str = "en"
    settings: dict | None = None


def _force_offline() -> None:
    """Block any implicit Hugging Face download during generation."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def pack_dir_for(pack: Pack, models_dir: Path) -> Path:
    return Path(models_dir) / pack.id


def missing_pack_files(pack: Pack, models_dir: Path) -> list[str]:
    pack_dir = pack_dir_for(pack, models_dir)
    return [f.name for f in pack.files if not (pack_dir / f.name).exists()]


_DEVICE_INFO: dict | None = None


def device_info() -> dict:
    """What will generation run on? GPU name/VRAM when CUDA is usable.

    Cached after first call. Importing torch here (health check) costs a
    few seconds once; the UI shows the result in the sidebar so the user
    can see for themselves whether their GPU is being used.
    """
    global _DEVICE_INFO
    if _DEVICE_INFO is not None:
        return _DEVICE_INFO
    info = {"device": "cpu", "gpu_name": None, "vram_gb": None,
            "cuda_available": False, "torch_version": None}
    try:
        import torch
        info["torch_version"] = torch.__version__
        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            info.update(device="cuda", cuda_available=True,
                        gpu_name=props.name,
                        vram_gb=round(props.total_memory / 1e9, 1))
    except Exception as exc:  # broken runtime: health must still answer
        info["error"] = repr(exc)
    _DEVICE_INFO = info
    return info


def _is_cuda_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return "cuda" in text or "out of memory" in text or "cudnn" in text


def _load_model(pack: Pack, models_dir: Path, device: str | None = None):
    pack_dir = pack_dir_for(pack, models_dir)
    missing = missing_pack_files(pack, models_dir)
    if missing:
        raise EngineError(
            "MODEL_NOT_INSTALLED",
            f"The '{pack.name}' pack is not downloaded yet "
            f"(missing: {', '.join(missing)}).",
            hint="Open Language Packs and tap GET to download it once, "
                 "then generation works offline.")

    _force_offline()
    try:
        import torch
    except ImportError as exc:
        raise EngineError(
            "RUNTIME_MISSING",
            "The local voice engine runtime (PyTorch) could not be loaded: "
            f"{exc!r}",
            hint="The bundled runtime is incomplete or a DLL it needs is "
                 "missing. The detail above names the exact module/DLL.") from exc

    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        if pack.id in ("english-light", "english-pro"):
            from chatterbox.tts_turbo import ChatterboxTurboTTS
            return ChatterboxTurboTTS.from_local(
                pack_dir, device, nano=(pack.id == "english-light"))
        # Multilingual-family packs: same local-only policy. Their manifests
        # are not pinned yet, so this path is unreachable until GET can
        # download them; keep it local-only regardless.
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        return ChatterboxMultilingualTTS.from_local(pack_dir, device)
    except ImportError as exc:
        # Include the real cause: on the first Windows test this hid a
        # missing vendored 'perth' package behind a generic message.
        raise EngineError(
            "RUNTIME_MISSING",
            "The bundled voice engine could not be loaded: "
            f"{exc!r}",
            hint="A bundled module or DLL is missing from the app runtime. "
                 "The detail above names it exactly; please report it.") from exc


def _filtered_kwargs(fn, wanted: dict) -> dict:
    params = inspect.signature(fn).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return wanted
    return {k: v for k, v in wanted.items() if k in params}


def generate(req: GenerateRequest, models_dir: Path, work_dir: Path,
             progress=None) -> Path:
    if not req.text.strip():
        raise EngineError("EMPTY_TEXT", "Type or paste some text first.")
    words = count_words(req.text)
    if words > MAX_WORDS_PER_GENERATION:
        raise EngineError(
            "WORD_LIMIT",
            f"One generation can be at most {MAX_WORDS_PER_GENERATION:,} words; "
            f"this script has {words:,} words.",
            hint="Shorten the script, or generate it in parts of "
                 f"{MAX_WORDS_PER_GENERATION:,} words or less.")
    if not Path(req.voice_sample_path).exists():
        raise EngineError("SAMPLE_MISSING",
                          "The reference voice sample file could not be found.")
    pack = get_pack(req.pack_id)
    if req.language not in pack.languages:
        raise EngineError(
            "LANGUAGE_NOT_IN_PACK",
            f"'{pack.name}' does not include language '{req.language}'.")
    settings = {**DEFAULT_SETTINGS, **(req.settings or {})}
    chunks = chunk_text(req.text)
    device = device_info()["device"]
    try:
        model = _load_model(pack, Path(models_dir))
    except EngineError:
        raise
    except Exception as exc:
        # GPU present but model load failed on it (OOM/driver): CPU still
        # gets the job done, just slower.
        if device_info()["device"] != "cuda" or not _is_cuda_error(exc):
            raise
        model = _load_model(pack, Path(models_dir), device="cpu")
        device = "cpu"

    try:
        import torch
        import torchaudio  # lazy; only reached with a real runtime installed
    except ImportError as exc:
        raise EngineError(
            "RUNTIME_MISSING",
            f"The bundled audio library could not be loaded: {exc!r}",
            hint="A bundled module or DLL is missing from the app runtime. "
                 "The detail above names it exactly; please report it.") from exc

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    # Keep chunk tensors in memory and save once at the end. The old path
    # saved each chunk as float32 WAV (WAVE format 3) and joined with the
    # stdlib wave module, which cannot read float WAV ("unknown format: 3"
    # on the first multi-chunk script). Memory is fine: the 2,000-word cap
    # is roughly 13 minutes of mono 24 kHz float32 audio, about 75 MB.
    #
    # Reliability (user instruction 2026-12-19): up to 2,000 words must
    # finish without the user babysitting it. Each chunk gets up to 3
    # attempts; a CUDA failure (OOM/driver) reloads the model on CPU and
    # continues from the same chunk — finished chunks are kept, the whole
    # job is never silently lost. Only if a chunk still fails after that
    # do we stop, naming the chunk and its opening words.
    wavs = []
    for i, chunk in enumerate(chunks):
        wanted = {
            "audio_prompt_path": req.voice_sample_path,
            "language_id": req.language,
            **settings,
        }
        wav = None
        last_exc: Exception | None = None
        attempts_left = 3
        while attempts_left > 0:
            attempts_left -= 1
            try:
                wav = model.generate(
                    chunk, **_filtered_kwargs(model.generate, wanted))
                break
            except Exception as exc:  # model/runtime failure: retry policy
                last_exc = exc
                if device == "cuda" and (_is_cuda_error(exc)
                                         or attempts_left == 0):
                    # GPU path is failing: free VRAM, reload on CPU, and
                    # give this chunk a fresh set of attempts there. The
                    # remaining chunks then run on CPU too.
                    try:
                        torch.cuda.empty_cache()
                    except Exception:
                        pass
                    model = _load_model(pack, Path(models_dir), device="cpu")
                    device = "cpu"
                    attempts_left = max(attempts_left, 2)
        if wav is None:
            opening = " ".join(chunk.split()[:8])
            raise EngineError(
                "CHUNK_FAILED",
                f"Generation stopped at part {i + 1} of {len(chunks)} "
                f"(starting “{opening}…”): {last_exc!r}",
                hint="The earlier parts were generated but the full file "
                     "was not saved. Try again, or split the script "
                     "around that part.") from last_exc
        if wav.dim() == 1:
            wav = wav.unsqueeze(0)
        if hasattr(wav, "detach"):
            wav = wav.detach().cpu()
        wavs.append(wav)
        if progress:
            progress(i + 1, len(chunks))

    out_path = work_dir / "output.wav"
    full = wavs[0] if len(wavs) == 1 else torch.cat(wavs, dim=-1)
    # PCM16 so Premiere Pro and every player accept the file directly.
    torchaudio.save(str(out_path), full, model.sr,
                    encoding="PCM_S", bits_per_sample=16)
    return out_path

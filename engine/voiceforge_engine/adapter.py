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

Still UNTESTED with real weights: no torch/model pack exists in this
prototype environment. First real test is on Windows with the bundled
runtime (packaging/RUNTIME.md). Never fake audio.
"""
from __future__ import annotations

import inspect
import os
import wave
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


def _load_model(pack: Pack, models_dir: Path):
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


def _join_wavs(parts: list[Path], out_path: Path) -> None:
    with wave.open(str(parts[0]), "rb") as first:
        params = first.getparams()
    with wave.open(str(out_path), "wb") as out:
        out.setparams(params)
        for part in parts:
            with wave.open(str(part), "rb") as fh:
                if fh.getparams()[:3] != params[:3]:
                    raise EngineError("AUDIO_MISMATCH",
                                      "Generated chunks have mismatched audio formats.")
                out.writeframes(fh.readframes(fh.getnframes()))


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
    model = _load_model(pack, Path(models_dir))

    try:
        import torchaudio  # lazy; only reached with a real runtime installed
    except ImportError as exc:
        raise EngineError(
            "RUNTIME_MISSING",
            f"The bundled audio library could not be loaded: {exc!r}",
            hint="A bundled module or DLL is missing from the app runtime. "
                 "The detail above names it exactly; please report it.") from exc

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    part_paths: list[Path] = []
    for i, chunk in enumerate(chunks):
        wanted = {
            "audio_prompt_path": req.voice_sample_path,
            "language_id": req.language,
            **settings,
        }
        wav = model.generate(chunk, **_filtered_kwargs(model.generate, wanted))
        part = work_dir / f"chunk_{i:03d}.wav"
        torchaudio.save(str(part), wav, model.sr)
        part_paths.append(part)
        if progress:
            progress(i + 1, len(chunks))

    out_path = work_dir / "output.wav"
    if len(part_paths) == 1:
        part_paths[0].replace(out_path)
    else:
        _join_wavs(part_paths, out_path)
    return out_path

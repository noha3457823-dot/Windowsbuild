"""Language/model pack catalog.

Only model *data* is downloaded in-app (Microsoft Store rule: all executable
code ships inside the MSIX package).

English Light is fully pinned (2026-12-19): every file the pinned Chatterbox
loader (``ChatterboxTurboTTS.from_local(..., nano=True)`` at commit
ab55923c27757c90cfcc407baa57dc25a7d25217) reads from the pack directory,
with byte size + SHA-256 from Hugging Face metadata for
``ResembleAI/chatterbox-nano`` revision
71ccd1d0081b430592cea481f4307e764e07bc64 (MIT). The loader reads
``ve.safetensors``, ``t3_nano_v1.safetensors``,
``s3gen_meanflow.safetensors``, the GPT-2 tokenizer files
(``tokenizer_config.json``, ``vocab.json``, ``merges.txt``,
``added_tokens.json``, ``special_tokens_map.json``) and, if present,
``conds.pt`` (built-in voice). It does NOT read ``s3gen.safetensors``
(1,056,484,620 bytes — excluded, saving ~1 GB) or ``t3_nano_v1.yaml``
(training artifact — excluded).

All other packs are still UNPINNED (url/sha256 = None): the downloader
refuses them and ``validate_pack`` reports why. Pin each pack the same way
(loader file list + HF revision + size + SHA-256) before enabling its GET.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .errors import EngineError


@dataclass(frozen=True)
class PackFile:
    name: str
    size_bytes: int | None = None
    url: str | None = None
    sha256: str | None = None
    shared: bool = False  # reused across packs; downloaded once


@dataclass(frozen=True)
class Pack:
    id: str
    name: str
    tagline: str
    model: str
    languages: list[str]
    approx_size_gb: float
    cpu_friendly: bool
    experimental: bool = False
    warning: str | None = None
    files: list[PackFile] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_SHARED_DECODER = PackFile(name="s3gen.safetensors", shared=True)
_VOICE_ENCODER = PackFile(name="ve.safetensors", shared=True)

CATALOG: list[Pack] = [
    Pack(
        id="english-light", name="English Light",
        tagline="Fast and gentle on CPU PCs",
        model="ResembleAI/chatterbox-nano (110M) @ 71ccd1d0081b",
        languages=["en"], approx_size_gb=1.94, cpu_friendly=True,
        files=[
            PackFile(name="t3_nano_v1.safetensors", size_bytes=869899204, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/t3_nano_v1.safetensors",
                     sha256="72b110185087d945dbdf54dee4e333848e1811bdd5fd6cb16ceb8da50006f0c9"),
            PackFile(name="s3gen_meanflow.safetensors", size_bytes=1064875036, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/s3gen_meanflow.safetensors",
                     sha256="d65cb687a2ed581ee6cc297e919ffefa63386944f42364ae13b78a594945514f"),
            PackFile(name="ve.safetensors", size_bytes=5695784, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/ve.safetensors",
                     sha256="f0921cab452fa278bc25cd23ffd59d36f816d7dc5181dd1bef9751a7fb61f63c"),
            PackFile(name="conds.pt", size_bytes=169454, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/conds.pt",
                     sha256="b1852099306fd6a7814eb9d0bd10186caba7249596cc23868f78a0eefbfa5033"),
            PackFile(name="tokenizer_config.json", size_bytes=3878, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/tokenizer_config.json",
                     sha256="bca16a2ac1ddbd78b8d6228f0031884cc74b6ea54b967d6f6d2ebae9ccde23e6"),
            PackFile(name="vocab.json", size_bytes=999186, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/vocab.json",
                     sha256="f6bd25a65e4e63ca31360e9fb11c7e4f9a391a78385d640acd814092dd6eee4f"),
            PackFile(name="merges.txt", size_bytes=456318, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/merges.txt",
                     sha256="1ce1664773c50f3e0cc8842619a93edc4624525b728b188a9e0be33b7726adc5"),
            PackFile(name="added_tokens.json", size_bytes=418, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/added_tokens.json",
                     sha256="72e4ab6acb0d9309ac3df4b526ae5fd80a2da5bc5ab7bb02d85096a374f69193"),
            PackFile(name="special_tokens_map.json", size_bytes=470, url="https://huggingface.co/ResembleAI/chatterbox-nano/resolve/71ccd1d0081b430592cea481f4307e764e07bc64/special_tokens_map.json",
                     sha256="92ba8063bf40aa163eadebbfe0de07c2aebe44cf0d4a9e8726580b0781fd2640"),
        ],
    ),
    Pack(
        id="english-pro", name="English Pro",
        tagline="Best English quality, emotion tags like [laugh]",
        model="ResembleAI/chatterbox-turbo (350M)",
        languages=["en"], approx_size_gb=3.0, cpu_friendly=False,
        files=[PackFile(name="t3_turbo_v1.safetensors"), _SHARED_DECODER, _VOICE_ENCODER],
    ),
    Pack(
        id="multilingual", name="Multilingual",
        tagline="23 languages in one pack, Hindi included",
        model="ResembleAI/chatterbox Multilingual V3 (500M)",
        languages=["ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi",
                   "it", "ja", "ko", "ms", "nl", "no", "pl", "pt", "ru", "sv",
                   "sw", "tr", "zh"],
        approx_size_gb=3.2, cpu_friendly=False,
        files=[PackFile(name="t3_mtl23ls_v3.safetensors"), _SHARED_DECODER, _VOICE_ENCODER],
    ),
    Pack(
        id="hindi-special", name="Hindi Special",
        tagline="Dedicated Hindi model for stronger delivery",
        model="ResembleAI/Chatterbox-Multilingual-hi (500M)",
        languages=["hi"], approx_size_gb=3.2, cpu_friendly=False,
        files=[PackFile(name="t3_hi.safetensors"), _SHARED_DECODER, _VOICE_ENCODER],
    ),
    Pack(
        id="bangla-beta", name="Bangla Beta",
        tagline="Experimental Bangla model",
        model="EMTIAZZ/bangladeshi-bangla-tts-chatterbox-888k",
        languages=["bn"], approx_size_gb=3.2, cpu_friendly=False,
        experimental=True,
        warning=("Experimental: Bangla pronunciation and voice match may be "
                 "poor. Test a short line before any long script."),
        files=[PackFile(name="t3_bangla_888k.safetensors"), _SHARED_DECODER, _VOICE_ENCODER],
    ),
]


def get_pack(pack_id: str) -> Pack:
    for pack in CATALOG:
        if pack.id == pack_id:
            return pack
    raise EngineError("UNKNOWN_PACK", f"Unknown language pack: {pack_id}")


def validate_pack(pack: Pack) -> list[str]:
    """Return a list of manifest problems (empty = ready to download)."""
    problems = []
    if not pack.files:
        problems.append("pack has no files")
    for f in pack.files:
        if not f.url:
            problems.append(f"{f.name}: download URL not pinned yet")
        elif not f.url.startswith("https://"):
            problems.append(f"{f.name}: URL must be https")
        if not f.sha256:
            problems.append(f"{f.name}: sha256 checksum not pinned yet")
        elif len(f.sha256) != 64 or any(c not in "0123456789abcdef" for c in f.sha256):
            problems.append(f"{f.name}: sha256 is not a 64-char hex digest")
        if f.url and not f.size_bytes:
            problems.append(f"{f.name}: byte size not pinned yet")
    return problems


def pack_total_bytes(pack: Pack) -> int:
    """Exact download size when every file size is pinned, else 0."""
    if any(f.size_bytes is None for f in pack.files):
        return 0
    return sum(f.size_bytes or 0 for f in pack.files)


def is_pinned(pack: Pack) -> bool:
    return not validate_pack(pack)

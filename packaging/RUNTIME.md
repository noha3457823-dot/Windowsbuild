# Windows runtime bundle — plan and status

Goal: English Light (Chatterbox Nano) real generation on Windows —
NVIDIA GPU by default when present, CPU fallback when not (user
instruction 2026-12-19; the user reports an ~8 GB dedicated GPU) — fully
offline after the one-time pack GET download. Everything executable
ships inside the MSIX; only model-pack **data** downloads in-app.
First real generation: 2026-12-19 on the user's PC, 33 s audio in ~2 min
on CPU (the old CPU-only bundle could not see any GPU).

Status 2026-12-19: foundation pinned and scripted, **not yet built or
run on Windows** (prototype VM is Linux, no Windows toolchain). No fake
audio anywhere: without runtime + pack the engine returns structured
errors.

## Pinned pieces (verified 2026-12-19, metadata/source read only)

| Piece | Pin | Licence |
|---|---|---|
| Chatterbox source | `resemble-ai/chatterbox` commit `ab55923c27757c90cfcc407baa57dc25a7d25217` (2026-11-04) | MIT |
| Perth watermarker | `resemble-ai/Perth` commit `ff1c8ac55a976971245cdd53c18d6131ca00d993` | MIT |
| English Light model | `ResembleAI/chatterbox-nano` revision `71ccd1d0081b430592cea481f4307e764e07bc64` | MIT |
| Python | embedded 3.11.9 amd64 (~11 MiB zip) | PSF |
| PyTorch | `torch==2.6.0` + `torchaudio==2.6.0`, **CUDA cu124 wheels** (`download.pytorch.org/whl/cu124`; torch wheel 2,532,350,702 B measured 2026-12-19 vs 206,540,444 B for +cpu; runs on CPU when no GPU/driver) | BSD |
| Other deps | `packaging/requirements-runtime.txt` (upstream pyproject versions; gradio dropped) | various |

Why pinned source, not pip: `chatterbox-tts` 0.1.7 has no `nano=True`.
The pinned commit's `ChatterboxTurboTTS.from_local(ckpt_dir, device,
nano=True)` is the loader we call. Upstream retired Chatterbox in
Aug 2026 (archive, MIT) — maintenance is ours from here.

Record: `packaging/chatterbox-pin.json`. Vendor step:
`packaging/vendor_chatterbox.py` (build-time clone + checkout + HEAD
verify + copy `src/chatterbox`, `src/perth`, licences into staging).

> First Windows test (2026-12-19): the app ran, Engine connected,
> English Light installed, sample saved — but Generate failed with a
> generic "bundled Chatterbox source not available". Root cause: the
> vendor step looked for `perth/` at the Perth repo root (it is
> `src/perth`), exited, and `build_windows_runtime.ps1` never checked
> native exit codes, so CI stayed green and shipped an app with no
> perth package; `import perth` then failed inside `tts_turbo`.
> Fixed: correct vendor path, every native build step is
> exit-code-checked, CI smoke imports every chatterbox/perth
> submodule and constructs the watermarker, and adapter errors now
> surface the real ImportError detail in the UI.

## English Light pack (GET download, data only)

Manifest in `engine/voiceforge_engine/packs.py`: 9 files,
**1,942,099,748 bytes** total, each with pinned-revision HTTPS URL,
byte size and SHA-256. File list = exactly what `from_local(nano=True)`
reads: `t3_nano_v1.safetensors` (869,899,204 B),
`s3gen_meanflow.safetensors` (1,064,875,036 B), `ve.safetensors`,
`conds.pt` (built-in voice, optional at load), and the GPT-2 tokenizer
files (`tokenizer_config.json`, `vocab.json`, `merges.txt`,
`added_tokens.json`, `special_tokens_map.json`).
Excluded: `s3gen.safetensors` (1,056,484,620 B — loader uses the
meanflow decoder) and `t3_nano_v1.yaml` (training artifact).

Other packs (English Pro, Multilingual, Hindi, Bangla) are **unpinned**
— GET refuses them until each is pinned the same way.

Adapter policy: `from_local` only, never `from_pretrained`;
`HF_HUB_OFFLINE=1` + `TRANSFORMERS_OFFLINE=1` set before import, so
generation cannot reach the network.

## Bundle build

`packaging/build_windows_runtime.ps1` (Windows / `windows-latest` CI):
embedded Python → pip (build-time) → CUDA torch → requirements →
vendor pinned source → copy engine → ffmpeg + VC++ DLLs (TODOs in
script) → import smoke checks (`torch`, nano loader signature) →
`RUNTIME-MANIFEST.txt` with total size + `pip freeze`.

FFmpeg: needed only to decode non-WAV reference samples (mp3/m4a via
librosa/audioread). Ship a pinned **LGPL** build + licences; WAV-only
flow works without it. TODO: pin build + SHA-256 on first Windows run.

VC++ runtime: embedded Python includes `vcruntime140.dll`; torch needs
VC++ 2015–2022 x64 (`msvcp140.dll` etc.). Plan: app-local DLL copies
next to `python.exe`. TODO: verify on a clean Windows VM without the
redistributable installed.

Expected MSIX size: roughly 3 GB class (CUDA/cuDNN DLLs dominate;
test artifact zip ~2.9 GB vs ~0.48 GB for the old CPU bundle).
Safe trims only: torch headers, .lib import libraries, __pycache__ —
never DLLs. Measure on the GPU build; strip more only with a re-test.

## Still to do (in order)

1. First Windows run of `build_windows_runtime.ps1` (CI or dev PC);
   fix TODOs (embed zip hash, get-pip, ffmpeg pin, VC++ DLL list,
   embed/get-pip hashes, ffmpeg pin, VC++ DLL list).
2. Freeze resolved deps into `requirements-runtime.lock.txt`.
3. Tauri shell spawns `runtime/python/python.exe engine/run_server.py`,
   passes port to UI; voice samples move from localStorage to app-data
   files (engine needs a real sample path).
4. Real generation test on the target PC (below).
5. MSIX packing with Partner Center identity, AI declaration, privacy
   policy, report path, certification pass (see MSIX_NOTES.md).

## First test on the user's PC (16 GB RAM, no GPU)

1. Install the test build (MSIX sideload or unpacked folder from CI).
2. Open VoiceForge → Packs → English Light **GET** (~1.94 GB, resumable,
   checksum-verified; use own internet, then offline).
3. Voices → upload/record a clean 10–30 s sample, tick consent, save.
4. Studio → short English text first (1–2 sentences), Generate.
   Expect CPU generation slower than realtime for long text; Nano is
   upstream-rated ~3× realtime on 8 cores, this PC's core count is
   unknown — measure, don't promise.
5. Check: voice similarity, emotion tags (`[laugh]`), WAV export,
   RAM use, time per sentence chunk, Perth watermark present.
6. Then a 200–300 word script; confirm chunk joining and the
   2,000-word cap behaviour.

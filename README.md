# VoiceForge Local

A fully local Windows voice-cloning + text-to-voice studio for the Microsoft
Store. Add your own voice sample, download one language pack, then type text
and generate speech in your cloned voice — offline, unlimited, private.

**Core flow:** add sample voice (record or upload 10–30 s, consent checkbox)
→ clone profile ready instantly (Chatterbox zero-shot, no training)
→ type/paste text → Generate → play / export WAV. Long text is auto-split
into sentence chunks (100–250 chars, max 300), generated separately and
joined, because one model call caps at ~40 s of audio. One generation is
capped at **2,000 words** (enforced in the UI and the engine).

Created by [Saiful Noble](https://www.facebook.com/saifulnoble).

## বাংলা সারসংক্ষেপ

এটা VoiceForge Local-এর প্রথম কার্যকর প্রোটোটাইপ। অনুমোদিত Apple-ধাঁচের
ল্যাভেন্ডার UI, ভয়েস যোগ করা (রেকর্ড/আপলোড + সম্মতি), ভাষার প্যাকের
GET ডাউনলোড ফ্লো, স্ক্রিপ্ট এডিটর, প্রিসেট/স্লাইডার, Generate ও Library —
সব পেজ তৈরি। Python ইঞ্জিনে টেক্সট ভাগ করা, প্যাক ক্যাটালগ, resume-সহ
checksum-যাচাই ডাউনলোডার, ভয়েস প্রোফাইল আর Chatterbox অ্যাডাপ্টার আছে,
টেস্টসহ। অ্যাপ খুললে Tauri shell নিজে থেকে বান্ডল করা Python ইঞ্জিন
চালু করে, ভয়েস স্যাম্পল অ্যাপের নিজের ফোল্ডারে (app-data) ফাইল হিসেবে
সেভ হয়, আর English Light-এর GET আসল পিন করা ১.৯৪ GB প্যাক resume ও
checksum যাচাইসহ ডাউনলোড করে। **আসল ভয়েস জেনারেশন এখনো Windows
টেস্ট বিল্ডে যাচাই হয়নি** — ভুয়া অডিও বানানো হয় না; ইঞ্জিন/মডেল না
থাকলে অ্যাপ পরিষ্কার এরর দেখায়।

## What works now (prototype)

- **UI (React + TypeScript + custom CSS design system)** implementing the
  approved v4 design: lavender (#7c6cf0 / #b18cff), frosted-glass sidebar
  (Studio / Voices / Packs / Library), breathing Siri-like orb, Voice Memos
  waveform, App Store GET pill → circular download ring, iOS grouped rows
  with hairlines, iOS sliders, thin 4 px progress bar, segmented presets
  (Natural / Documentary / Dramatic / Calm), Segoe UI Variable typography,
  light + dark, keyboard focus, ARIA labels.
  - **Studio:** orb, active voice + sample playback, pack rows, script
    editor with character/chunk/duration counts, presets, sliders
    (Emotion = exaggeration, Stability = cfg_weight, Creativity),
    Generate with progress, generated-audio player + export link.
  - **Voices:** record via MediaRecorder (when available) or upload audio,
    duration detection, name, **consent checkbox required**, saved profiles
    in `localStorage`, select/delete, sample playback.
  - **Packs:** full catalog, GET download progress ring, installed / active /
    delete states, Bangla Beta quality warning.
  - **Library:** generated items list with empty state.
  - State persists locally (`localStorage`).
- **Python engine (stdlib-only)** in `engine/`:
  - `chunking.py` — sentence splitting (incl. Bengali/Hindi danda) and
    100–250 / max-300-char chunk packing.
  - `packs.py` — pack catalog + manifest validation.
  - `downloader.py` — resumable (HTTP Range, `.part` files), SHA-256
    verified, HTTPS-only model downloader with progress callbacks.
  - `voices.py` — local voice-profile store with consent enforcement.
  - `adapter.py` — Chatterbox adapter: lazy-imports torch/chatterbox-tts
    only for real generation, applies settings (temperature 0.3,
    exaggeration 0.5, cfg_weight 0.5, repetition_penalty 1.2 defaults),
    chunks + joins WAVs. Missing runtime/model → structured error,
    **never fake audio**.
  - `server.py` — stdlib HTTP API on 127.0.0.1:8765 with CORS:
    `GET /health`, `GET /packs`, `GET/POST /voices`, `DELETE /voices/<id>`,
    `POST /packs/<id>/download`, `POST /generate`, `GET /files/output.wav`.
  - 23 engine unit tests (chunking/2,000-word cap, pinned manifest, voices,
    downloader resume/checksum, adapter offline `from_local` behaviour).
- **Tauri 2 scaffold** in `src-tauri/` (config, minimal Rust main, placeholder
  icon) — **untested**: no cargo on the prototype VM.
- **Runtime/MSIX plan** in `packaging/RUNTIME.md` + `packaging/MSIX_NOTES.md`,
  pinned-source record `packaging/chatterbox-pin.json`, vendor + Windows
  runtime build scripts, and a GitHub Actions Windows workflow
  (`.github/workflows/windows-store.yml`) — all untested on Windows yet.

## What is prototype / simulated (honest list)

- **No real voice generation yet.** Torch/Chatterbox and model weights are
  not installed or downloaded in this environment. Generate calls the local
  engine; without the bundled runtime + a downloaded pack it returns a
  structured error (`RUNTIME_MISSING` / `MODEL_NOT_INSTALLED`) and the UI
  shows it. No audio is faked.
- **English Light pack is pinned** (9 files, 1,942,099,748 bytes, SHA-256
  per file, HF revision 71ccd1d0…): with the engine running, GET downloads
  the real pack. Other packs are unpinned and refused; UI-only mode shows a
  clearly-labelled simulation. See `packaging/RUNTIME.md`.
- Voice samples in the dev UI are stored as data URLs in `localStorage`
  (size-guarded). The Store build must store sample files in app data via
  the engine/Tauri layer instead.
- Tauri shell, MSIX packaging, and the CI workflow are scaffolds/drafts.
- MP3 export, watermark UI, and report-inappropriate-output flow are not
  built yet (WAV export path exists via the engine output file).

## Run it

```bash
npm install
npm run dev          # UI at http://127.0.0.1:5173
npm run engine       # optional: Python engine at http://127.0.0.1:8765
npm run build        # type-check + production UI build
npm run test:engine  # Python unit tests
curl http://127.0.0.1:8765/health
```

Requirements for dev: Node 24, Python 3.11+ (3.12 used here). End users will
need none of this — everything ships inside the MSIX package.

## Architecture

```
Tauri 2 shell (Rust) ── WebView ── React/TypeScript UI (this repo: src/)
        │ spawns (Store build)
        ▼
Python engine sidecar (engine/) ── 127.0.0.1 HTTP API
        │ lazy import, only for generation
        ▼
PyTorch + Chatterbox  ←  model packs downloaded once (data only, verified)
```

- **Stack:** Tauri 2 + React/TypeScript + embedded Python Chatterbox/PyTorch
  sidecar. Custom CSS design system (no Tailwind dependency).
- **Privacy:** no account, no uploads; voice samples, scripts, packs and
  output stay on the PC. Generation is offline after the one-time pack
  download over the user's own internet.

## Language packs

| Pack | Model | Size (approx) | Notes |
|---|---|---|---|
| English Light | Chatterbox Nano 110M | 1.94 GB (pinned) | GPU by default, CPU fallback; recommended first |
| English Pro | Chatterbox Turbo 350M | ~3.0 GB | Emotion tags like `[laugh]` |
| Multilingual | Chatterbox Multilingual V3 500M | ~3.2 GB | 23 languages in one pack (Hindi incl.; no Bangla) |
| Hindi Special | Chatterbox-Multilingual-hi 500M | ~3.2 GB | Dedicated Hindi |
| Bangla Beta | EMTIAZZ Bangla Chatterbox fine-tune | ~3.2 GB | **Experimental — quality warning shown in UI** |

English Light size is exact (pinned manifest). Other pack sizes are
estimates until their manifests are pinned the same way.

## Microsoft Store / MSIX plan

See `packaging/MSIX_NOTES.md`. In short: MSIX package (Microsoft re-signs,
Store updates), **all executable code bundled** (UI, shell, embedded Python,
PyTorch/Chatterbox, FFmpeg, VC++ runtime), only model-pack **data**
downloaded in-app with pinned checksums, download disclosed at the top of
the listing, live-AI declaration (policy 11.16), consent + privacy policy +
AI-voice marking, report path for inappropriate output.

## Honest next steps

1. ~~Pin English Light~~ done 2026-12-19 (see `packaging/RUNTIME.md`);
   pin the other packs the same way before enabling their GET.
2. First Windows run of `packaging/build_windows_runtime.ps1` (embedded
   Python 3.11 + CUDA PyTorch (cu124, GPU default / CPU fallback) +
   vendored pinned Chatterbox/Perth source +
   FFmpeg LGPL + VC++ app-local DLLs); resolve its TODOs, freeze the
   requirements lockfile, measure MSIX size.
3. ~~Wire Tauri shell to spawn/kill the sidecar and pass its port to the
   UI; move voice-sample storage from `localStorage` to app-data files~~
   done 2026-12-19 (sidecar on a free port via `engine_url` command,
   samples under app-data `voices/`, real pack GET with byte progress);
   first compile/run is the GitHub Actions Windows build.
4. Test end-to-end on a real Windows PC (target: 16 GB RAM, Intel UHD, no
   NVIDIA GPU → English Light/Nano first): install, GET pack, add voice,
   generate, export; measure speed and memory.
5. MP3 export, output watermark/marking check, report flow, privacy policy.
6. Partner Center: reserve name, identity values into MSIX manifest, final
   icons/tiles/screenshots, age rating, AI declaration, certification pass.


## GitHub-এ আপলোড ও Windows টেস্ট বিল্ড (বাংলা নির্দেশনা)

Repo: https://github.com/noha3457823-dot/Windowsbuild

**আপলোড (GitHub Desktop — সুপারিশ করা পথ):**

1. https://desktop.github.com থেকে GitHub Desktop ইনস্টল করে নিজের
   GitHub অ্যাকাউন্টে সাইন ইন করো।
2. **File → Clone repository** → `noha3457823-dot/Windowsbuild` বেছে
   PC-তে একটা ফোল্ডারে ক্লোন করো।
3. `voiceforge-repo.zip` Extract করে ভেতরের **সব ফাইল ও ফোল্ডার**
   ক্লোন করা ফোল্ডারের ভেতরে কপি করো (`.github` ফোল্ডারসহ — এটা
   লুকানো থাকতে পারে, File Explorer-এ View → Show → Hidden items চালু
   করে নাও)।
4. GitHub Desktop-এ ফিরে গেলে সব ফাইল পরিবর্তন হিসেবে দেখাবে।
   নিচে Summary-তে লিখো `VoiceForge Local first upload`, তারপর
   **Commit to main** → উপরে **Push origin**।

ওয়েবসাইট দিয়ে আপলোডও সম্ভব (repo পেজে **Add file → Upload files**),
কিন্তু একবারে সর্বোচ্চ ১০০ ফাইল ও প্রতি ফাইল ২৫ MB সীমা আছে, আর
`.github/workflows` ফোল্ডারের গঠন হাতে বানাতে হয় — তাই Desktop পথটাই
সহজ ও নির্ভরযোগ্য।

**বিল্ড চালানো:**

1. Repo পেজে **Actions** ট্যাব → বাঁয়ে **Windows test build** →
   **Run workflow** → আবার **Run workflow** বাটন।
2. বিল্ড শেষ হতে কিছুক্ষণ লাগতে পারে (runtime বান্ডলে PyTorch নামে)।
   সবুজ টিক এলে ওই রানে ক্লিক করে নিচে **Artifacts** থেকে
   `voiceforge-windows-test` ডাউনলোড করো।
3. ভেতরের `voiceforge-windows-test.zip` Extract করে
   `VoiceForgeLocal.exe` চালাও (`runtime` ফোল্ডারটা exe-র পাশেই
   রাখতে হবে)। Unsigned টেস্ট বিল্ড বলে SmartScreen সতর্কবার্তা দিতে
   পারে: **More info → Run anyway**। Store সংস্করণ Microsoft সাইন
   করবে, তখন এই সতর্কবার্তা থাকবে না।
4. কোনো ধাপে লাল ক্রস এলে ওই ধাপে ক্লিক করে এরর লেখাটা কপি করে
   পাঠাও — ঠিক করে আবার আপলোডের নির্দেশনা দেওয়া হবে।

**প্রথম টেস্ট:** অ্যাপ খুলে বাঁয়ে "Engine connected" দেখা যাচ্ছে কিনা
দেখো → **Packs**-এ English Light **GET** (১.৯৪ GB, মাঝপথে বন্ধ হলেও
আবার GET চাপলে resume হবে) → **Voices**-এ নিজের ১০–৩০ সেকেন্ডের
স্যাম্পল + সম্মতি-চেকবক্স → **Studio**-তে ছোট ইংরেজি লাইন লিখে
**Generate** → কতক্ষণ লাগল আর ভয়েস কতটা মিলল জানাও।

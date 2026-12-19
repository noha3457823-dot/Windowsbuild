# VoiceForge Local — build the bundled Windows voice-engine runtime.
# BUILD-TIME ONLY (dev PC or GitHub Actions windows runner). Produces
# build/runtime/ which ships INSIDE the MSIX package. The app itself
# downloads only model-pack data, never code.
#
# Layout produced:
#   build/runtime/
#     python/            embedded Python 3.11 (python.exe, DLLs, Lib)
#     site-packages/     torch CPU, deps, vendored chatterbox + perth
#     engine/            our voiceforge_engine package + run_server.py
#     ffmpeg/            ffmpeg.exe (LGPL build) for sample decoding
#     VENDORED.json      pinned upstream commits actually vendored
#     RUNTIME-MANIFEST.txt  versions + sizes for the build record
#
# UNTESTED as of 2026-12-19: written on Linux, first run must be on
# Windows / windows-latest CI. Steps marked TODO need that first run.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Staging = Join-Path $Root "build\runtime"
$PythonVersion = "3.11.9"   # embeddable zip exists for 3.11.x (~11 MiB)
$TorchVersion = "2.6.0"     # pinned by upstream pyproject for py<3.14

New-Item -ItemType Directory -Force $Staging | Out-Null

# --- 1. Embedded Python 3.11 ---------------------------------------------
# TODO(first Windows run): pin the exact embed zip SHA-256 here after
# downloading once from python.org and verifying.
$EmbedZip = Join-Path $env:TEMP "python-$PythonVersion-embed-amd64.zip"
if (-not (Test-Path $EmbedZip)) {
  Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $EmbedZip
}
Expand-Archive $EmbedZip -DestinationPath (Join-Path $Staging "python") -Force
# Embedded Python ignores PYTHONPATH by default; enable site-packages and
# our staging dir via the ._pth file.
$Pth = Get-ChildItem (Join-Path $Staging "python") -Filter "python*._pth" | Select-Object -First 1
@"
python311.zip
.
..\site-packages
..\engine
import site
"@ | Set-Content $Pth.FullName
$Py = Join-Path $Staging "python\python.exe"

# --- 2. pip into the embedded Python (build-time only) --------------------
# TODO(first Windows run): pin get-pip.py hash, or bootstrap pip from the
# runner's Python with `python -m pip install --target`.
Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile "$env:TEMP\get-pip.py"
& $Py "$env:TEMP\get-pip.py" --no-warn-script-location

# --- 3. CPU PyTorch (never the CUDA build) --------------------------------
# torch 2.6.0+cpu win_amd64 wheel is ~200 MB class; torchaudio much smaller.
# Exact sizes are recorded in RUNTIME-MANIFEST.txt by the build.
& $Py -m pip install --target (Join-Path $Staging "site-packages") `
  --index-url https://download.pytorch.org/whl/cpu `
  "torch==$TorchVersion" "torchaudio==$TorchVersion"

# --- 4. Remaining runtime dependencies ------------------------------------
& $Py -m pip install --target (Join-Path $Staging "site-packages") `
  -r (Join-Path $PSScriptRoot "requirements-runtime.txt")

# --- 5. Vendor pinned Chatterbox + Perth source ---------------------------
& $Py (Join-Path $PSScriptRoot "vendor_chatterbox.py") --staging $Staging

# --- 6. Our engine ---------------------------------------------------------
Copy-Item (Join-Path $Root "engine\voiceforge_engine") `
  (Join-Path $Staging "engine\voiceforge_engine") -Recurse -Force
Copy-Item (Join-Path $Root "engine\run_server.py") `
  (Join-Path $Staging "engine\run_server.py") -Force

# --- 7. FFmpeg (sample decoding: mp3/m4a reference clips via librosa) -----
# TODO(first Windows run): fetch a pinned LGPL ffmpeg build (e.g. BtbN
# ffmpeg-master-latest-win64-lgpl), verify SHA-256, copy ffmpeg.exe +
# licence files into build/runtime/ffmpeg. WAV-only samples work without
# it; mp3 samples need it. Do NOT ship a GPL build without a licence
# review.
Write-Host "TODO: stage pinned LGPL ffmpeg.exe into $Staging\ffmpeg"

# --- 8. VC++ runtime --------------------------------------------------------
# Embedded Python ships vcruntime140.dll; torch wheels need the VC++
# 2015-2022 x64 runtime (msvcp140.dll etc.). App-local deployment:
# TODO(first Windows run): copy msvcp140.dll, msvcp140_1.dll,
# vcruntime140.dll, vcruntime140_1.dll from the VS redistributable merge
# modules into build/runtime/python (next to python.exe) and confirm the
# engine starts on a clean Windows VM with no VC++ redist installed.

# --- 9. Smoke check + manifest ---------------------------------------------
& $Py -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"
& $Py -c "from chatterbox.tts_turbo import ChatterboxTurboTTS; import inspect; assert 'nano' in inspect.signature(ChatterboxTurboTTS.from_local).parameters; print('nano loader OK')"
# NOTE: no model pack here, so no generation smoke test in CI. Real
# generation is tested on the target PC after the GET download.
Get-ChildItem $Staging -Recurse -File |
  Measure-Object Length -Sum |
  ForEach-Object { "runtime bytes: $($_.Sum)" } |
  Set-Content (Join-Path $Staging "RUNTIME-MANIFEST.txt")
& $Py -m pip freeze --path (Join-Path $Staging "site-packages") |
  Add-Content (Join-Path $Staging "RUNTIME-MANIFEST.txt")
Write-Host "Runtime staged at $Staging"

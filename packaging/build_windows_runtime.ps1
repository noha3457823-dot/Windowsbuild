# VoiceForge Local — build the bundled Windows voice-engine runtime.
# BUILD-TIME ONLY (dev PC or GitHub Actions windows runner). Produces
# build/runtime/ which ships INSIDE the MSIX package. The app itself
# downloads only model-pack data, never code.
#
# Layout produced:
#   build/runtime/
#     python/            embedded Python 3.11 (python.exe, DLLs, Lib)
#     site-packages/     torch CUDA (cu124), deps, vendored chatterbox + perth
#     engine/            our voiceforge_engine package + run_server.py
#     ffmpeg/            ffmpeg.exe (LGPL build) for sample decoding
#     VENDORED.json      pinned upstream commits actually vendored
#     RUNTIME-MANIFEST.txt  versions + sizes for the build record
#
# First CI run 2026-12-19 produced a working app but silently shipped
# without the vendored perth package (wrong vendor path + unchecked
# native exit codes). Both fixed; every native call is Invoke-Checked
# and the smoke imports all chatterbox/perth submodules.
$ErrorActionPreference = "Stop"
# Native commands (python/pip) do NOT stop the script on failure by
# default, even with ErrorActionPreference=Stop. The first Windows
# build shipped without the vendored perth package because vendor +
# smoke failures were silently ignored. Every native call below goes
# through Invoke-Checked, which throws on a non-zero exit code.
function Invoke-Checked {
  param([string]$What, [scriptblock]$Cmd)
  & $Cmd
  if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}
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
Invoke-Checked "get-pip" { & $Py "$env:TEMP\get-pip.py" --no-warn-script-location }

# --- 3. CUDA PyTorch (GPU by default, CPU fallback) ------------------------
# User instruction 2026-12-19: PCs with an NVIDIA GPU must use it by
# default; no GPU -> CPU. One build does both only with the CUDA wheel:
# torch 2.6.0+cu124 runs on CPU when no GPU/driver is present
# (torch.cuda.is_available() is simply False), while the old +cpu wheel
# could never touch a GPU.
# SIZE COST (measured 2026-12-19, wheel download sizes):
#   torch 2.6.0+cu124 cp311 win_amd64 = 2,532,350,702 bytes (~2.53 GB)
#   torch 2.6.0+cpu   cp311 win_amd64 =   206,540,444 bytes (~0.21 GB)
#   torchaudio cu124 ~4.2 MB. Unpacked runtime grows by roughly 5 GB
#   (CUDA/cuDNN DLLs); the test artifact zip grows from ~0.48 GB to
#   roughly 2.9 GB, and an MSIX would be in the same class. That is the
#   price of one build for GPU + CPU PCs; a separate CPU-only Store
#   edition remains an option if download size hurts.
# Driver note: CUDA 12.4 needs NVIDIA driver >= 551.78; older drivers
# report cuda unavailable and the app falls back to CPU automatically.
Invoke-Checked "pip install torch" { & $Py -m pip install --target (Join-Path $Staging "site-packages") `
  --index-url https://download.pytorch.org/whl/cu124 `
  "torch==$TorchVersion" "torchaudio==$TorchVersion" }

# Safe trims only (no DLL removal -- CUDA/cuDNN DLLs are all kept, even
# ones that look unused; guessing there breaks generation on user PCs):
# C++ headers and import libraries are build-time only, __pycache__ is
# regenerated. The smoke check below runs AFTER trimming, so a bad trim
# fails CI, not the user.
$SitePackages = Join-Path $Staging "site-packages"
$TrimTargets = @(
  (Join-Path $SitePackages "torch\include"),
  (Join-Path $SitePackages "torchaudio\include")
)
foreach ($t in $TrimTargets) {
  if (Test-Path $t) { Remove-Item $t -Recurse -Force }
}
Get-ChildItem (Join-Path $SitePackages "torch\lib") -Filter "*.lib" -ErrorAction SilentlyContinue |
  Remove-Item -Force
Get-ChildItem $SitePackages -Directory -Recurse -Filter "__pycache__" -ErrorAction SilentlyContinue |
  Remove-Item -Recurse -Force
Write-Host "trimmed build-time-only files (headers, .lib, __pycache__); all DLLs kept"

# --- 4. Remaining runtime dependencies ------------------------------------
Invoke-Checked "pip install requirements" { & $Py -m pip install --target (Join-Path $Staging "site-packages") `
  -r (Join-Path $PSScriptRoot "requirements-runtime.txt") }

# --- 5. Vendor pinned Chatterbox + Perth source ---------------------------
Invoke-Checked "vendor chatterbox/perth" { & $Py (Join-Path $PSScriptRoot "vendor_chatterbox.py") --staging $Staging }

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
# CI runners have no GPU: cuda False here is EXPECTED, not a failure.
# On a user PC with an NVIDIA GPU + recent driver this prints True and
# the app sidebar shows the GPU name.
Invoke-Checked "smoke: torch" { & $Py -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())" }
# Import EVERY submodule of the vendored packages, not just the loader
# class: a missing dependency must fail here in CI, not on the user's
# PC at Generate time (first Windows test: perth was absent entirely).
# Also construct the Perth watermarker, which loads its bundled
# checkpoint data -- that path needs no model pack.
$Smoke = @'
import importlib, inspect, pkgutil, sys
import chatterbox, perth
failed = []
for pkg in (chatterbox, perth):
    for mod in pkgutil.walk_packages(pkg.__path__, pkg.__name__ + "."):
        try:
            importlib.import_module(mod.name)
        except Exception as exc:
            failed.append(f"{mod.name}: {exc!r}")
if failed:
    print("SMOKE IMPORT FAILURES:")
    print("\n".join(failed))
    sys.exit(1)
from chatterbox.tts_turbo import ChatterboxTurboTTS
assert "nano" in inspect.signature(ChatterboxTurboTTS.from_local).parameters
assert perth.PerthImplicitWatermarker is not None, "perth watermarker unavailable"
perth.PerthImplicitWatermarker()
import torchaudio
print("smoke OK: all chatterbox/perth submodules import, nano loader present, watermarker loads")
'@
$SmokeFile = Join-Path $env:TEMP "voiceforge-smoke.py"
Set-Content $SmokeFile $Smoke
Invoke-Checked "smoke: chatterbox/perth imports" { & $Py $SmokeFile }
# NOTE: no model pack here, so no generation smoke test in CI. Real
# generation is tested on the target PC after the GET download.
Get-ChildItem $Staging -Recurse -File |
  Measure-Object Length -Sum |
  ForEach-Object { "runtime bytes: $($_.Sum)" } |
  Set-Content (Join-Path $Staging "RUNTIME-MANIFEST.txt")
Invoke-Checked "pip freeze" { & $Py -m pip freeze --path (Join-Path $Staging "site-packages") |
  Add-Content (Join-Path $Staging "RUNTIME-MANIFEST.txt") }
Write-Host "Runtime staged at $Staging"

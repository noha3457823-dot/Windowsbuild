# Microsoft Store / MSIX packaging notes (draft, untested)

Status: planning notes only. Nothing here has been built or submitted yet.
No cargo/Windows toolchain exists on the prototype VM.

## Packaging route

- Ship an **MSIX** package, not NSIS/MSI. Microsoft re-signs MSIX for free,
  hosts updates, and there is no SmartScreen warning or certificate to buy.
- Tauri 2 does not emit MSIX itself. Build the Tauri app on Windows, then pack
  the output folder into MSIX with Microsoft's `winapp` CLI or `MakeAppx`
  (Windows SDK), using the identity values from Partner Center
  (Package/Identity/Name, Publisher, PublisherDisplayName — copied exactly).
- The app is a full-trust desktop app: declare `runFullTrust` in the manifest,
  plus `microphone` capability for in-app voice recording.
- Leave Tauri's own updater out of the Store build; the Store updates MSIX.

## Store policy constraints that shape the design

1. **All executable code ships inside the package** (policy 10.2.2, dynamic
   code inclusion): UI, Rust shell, embedded Python, PyTorch + Chatterbox,
   FFmpeg, and the VC++ runtime must all be bundled. The app must never
   download a script/binary and run it.
2. **Only model-pack data downloads in-app** after install, over HTTPS, with
   pinned SHA-256 checksums, resumable, deletable. This must be disclosed at
   the **start of the Store listing description** (policy 10.1.5), e.g.:
   "On first use, VoiceForge downloads the language model you choose once,
   stores it on your device, and then runs entirely offline. Your voice
   sample is never uploaded."
3. **Live generative AI declaration** (policy 11.16): declare AI features in
   Partner Center and in listing metadata; provide a way to report
   inappropriate output, and respond to reports.
4. **Voice consent + disclosure**: in-app consent checkbox before cloning
   (already in UI), AI-voice marking/watermark on output (Chatterbox Perth
   watermark is built into the model output), privacy policy URL required.
5. Age rating questionnaire, screenshots, and a testable first-run flow:
   reviewers must reach value quickly — the English Light GET flow and a
   bundled demo voice/script should be considered for certification.

## Bundle size reality

- UPDATED 2026-12-19 (user instruction): GPU by default where an NVIDIA
  GPU exists, CPU fallback elsewhere, in ONE build. That means CUDA
  PyTorch (cu124) in the package: torch wheel alone is 2.53 GB download
  (vs 0.21 GB CPU wheel), so the MSIX will be roughly 3 GB class and the
  unpacked install ~6 GB class. Acceptable only if Store delivery/listing
  discloses it; a separate small CPU-only edition is still possible later
  (two listings/packages), but the single-build GPU+CPU behaviour is the
  current product decision. CUDA code must ship in-package — it can never
  be downloaded at runtime (no-downloaded-code rule).

## Build pipeline (draft)

See `.github/workflows/windows-store.yml` — GitHub Actions workflow
(windows runner: engine tests, build UI, build runtime bundle via
`packaging/build_windows_runtime.ps1`, build Tauri, pack MSIX placeholder).
Runtime details/pins: `packaging/RUNTIME.md` + `packaging/chatterbox-pin.json`.
It is **untested** and needs: first Windows run to resolve script TODOs
(ffmpeg LGPL pin, VC++ app-local DLLs, Perth layout, lockfile), Partner
Center identity values as repo variables, and MSIX
manifest assets.

## Open items before submission

- [ ] Partner Center developer account + reserve app name
- [ ] Final icon/tile artwork + screenshots
- [ ] Privacy policy page (hosted URL)
- [x] English Light pinned (URLs + sizes + SHA-256, 2026-12-19);
      other packs still to pin the same way
- [ ] Bundle + test engine sidecar on a real Windows PC (user's PC: 16 GB
      RAM, Intel UHD, no NVIDIA GPU — English Light/Nano is the target)
- [ ] AI declaration + report-inappropriate-output path
- [ ] Certification test pass on a clean Windows install

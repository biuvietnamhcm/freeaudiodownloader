# Changelog

## v1.0.7

### Fixed
- Preserve Vietnamese accents and other Unicode characters in downloaded audio
  and video filenames.

### Added
- Publish a portable Windows ZIP containing the EXE and its bundled dependencies.

## Unreleased

### Changed
- **Complete UI redesign.** Replaced the mismatched corner-radii, ad-hoc
  bootstrap-style colors, and manual hover-event bindings with a single
  consistent design system: one indigo/violet accent theme (with a working
  Light/Dark toggle), consistent card and button styling, a real progress
  bar, and a status indicator. Added a new brand mark (`assets/app_icon.png`,
  regenerated `logo.ico`) to match.
- Replaced the old "hacker terminal" boot sequence (per-frame font/color
  recreation, fake "system check" lines) with a short, lightweight opacity
  fade — cheaper to render and less likely to stutter on low-end machines.
- Download progress/log updates are now always dispatched through
  `root.after(...)`, so worker-thread callbacks never touch Tk widgets
  directly (previously a latent thread-safety issue). Log lines are also
  throttled to a few updates per second instead of one per progress-hook
  tick, so fast downloads no longer flood and slow down the log widget.
- Window is now resizable with a sane minimum size and a responsive grid
  layout, so the app holds up at both small and large window sizes.

### Added
- `Makefile` with cross-platform build targets — `make build` auto-detects the
  host OS and produces a Windows `.msi` or a Linux app/AppImage accordingly.
- `ffmpeg_utils.py`: shared, cross-platform ffmpeg/ffprobe locator with
  automatic static-build download (Windows + Linux) used both at runtime and
  at build time.
- `tools/fetch_ffmpeg.py`: build-time helper so ffmpeg ships bundled inside
  the packaged app — end users no longer need ffmpeg installed at all.
- `.github/workflows/build.yml`: CI that builds the Windows MSI and Linux
  app/AppImage on every tagged release.
- `requirements.txt`, `pyproject.toml`, `LICENSE`, `.gitignore`, this
  changelog, and a proper `README.md`.

### Fixed
- **Crash on Linux/macOS at startup**: `iconbitmap()` was called unconditionally
  with a `.ico` file. Tk's `iconbitmap` only accepts native `.ico` on Windows —
  on Linux/macOS it expects an X11 XBM bitmap and raises `TclError: bitmap
  "...logo.ico" not defined`. Added `set_window_icon()`, which uses
  `iconbitmap` on Windows and converts the icon via Pillow + `iconphoto`
  everywhere else. Verified against a real Tk session on Linux (Xvfb): the
  old code reproduces the exact crash, the new code doesn't.
- The Windows ffmpeg auto-downloader existed in the source but was never
  actually called — on a machine without ffmpeg on `PATH`, the app would
  fail with "FFmpeg not found" instead of downloading it. It's now wired up
  and also works on Linux (previously Linux/macOS had no fallback at all).
- Removed several unused imports left over from earlier iterations.

### Removed
- `app.spec`, `main.spec`, and `setup.py` (cx_Freeze) — superseded by the
  single canonical `YTB-Audio-Downloader.spec` already used by the WiX
  installer project, now also driven by the `Makefile`.

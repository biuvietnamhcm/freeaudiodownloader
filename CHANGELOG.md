# Changelog

## Unreleased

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

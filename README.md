# YTB Audio Downloader

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey.svg)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)

A simple desktop app for downloading audio from YouTube videos and playlists
as MP3, built with [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter)
and [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Features

- 🎵 Download a single video or an entire playlist as MP3
- 🎚️ Choose your bitrate (128–320 kbps)
- 📋 One-click paste from clipboard
- 📁 Pick a custom output folder, and open it when you're done
- 📊 Live progress, speed, and ETA in a built-in log
- 🎬 **No manual ffmpeg setup required** — it's bundled into the packaged
  builds, and if it's ever missing, the app downloads a static copy
  automatically on first run (Windows and Linux)

## Installation

Download the latest build for your platform from the
[Releases](../../releases) page:

- **Windows** — run the `.msi` installer, or extract the portable ZIP and run
  `YTB-Audio-Downloader.exe` from the extracted folder
- **Linux** — extract the `.tar.gz` and run `YTB-Audio-Downloader`, or use
  the `.AppImage` if one is provided

No separate ffmpeg install is needed — see [FFmpeg handling](#ffmpeg-handling) below.

## Usage

1. Paste a YouTube video or playlist URL
2. (Optional) check "Treat as playlist" to download every item
3. Pick a bitrate and output folder
4. Click **Download Audio**

## Building from source

### Prerequisites

| Platform | Requirements |
|---|---|
| Linux    | Python 3.9+, `python3-venv`, `python3-tk` (e.g. `sudo apt install python3-venv python3-tk`) |
| Windows  | Python 3.9+, [.NET SDK](https://dotnet.microsoft.com/download) + [WiX Toolset](https://wixtoolset.org/) v6 for the `.msi` (the `.wix/` folder already vendors the WiX extensions used) |

Everything else (Python dependencies, PyInstaller, ffmpeg) is handled by the
`Makefile` in an isolated virtual environment — you don't need to `pip
install` anything by hand.

### Common commands

```bash
make help          # list all available targets
make run           # run the app from source, no packaging
make build         # build the packaged app for your current OS
make build TARGET=windows   # force a Windows .msi build (must run on Windows)
make build TARGET=linux     # force a Linux app/AppImage build (must run on Linux)
make clean         # remove build artifacts
make distclean     # clean + remove the .venv
```

`make build` auto-detects your OS and does the right thing:

- **On Windows** → builds the PyInstaller bundle, then invokes WiX
  (`dotnet build Installer.wixproj`) to produce a `.msi` installer.
- **On Linux** → builds the PyInstaller bundle, packages it as a portable
  `.tar.gz`, and additionally produces a self-contained `.AppImage` if
  [`appimagetool`](https://github.com/AppImage/appimagetool) is available
  on your `PATH`.

Cross-compiling isn't supported (PyInstaller and WiX both need to run on
their target OS) — the [`build.yml`](.github/workflows/build.yml) GitHub
Actions workflow builds both platforms in CI on tagged releases, so you
don't need both a Windows and a Linux machine to cut a release.

## FFmpeg handling

MP3 conversion needs ffmpeg. This project handles it in two layers so users
never have to think about it:

1. **Build time** — `make fetch-ffmpeg` (run automatically as part of
   `make build`) downloads a static ffmpeg/ffprobe build for the target OS
   into `internal/ffmpeg/bin/`, and the PyInstaller spec bundles it straight
   into the packaged app. Nothing extra to install for end users.
2. **Run time** — as a safety net, `ffmpeg_utils.ensure_ffmpeg()` checks (in
   order) the bundled copy, the system `PATH`, and finally downloads a
   static build automatically if neither is found. This covers Windows and
   Linux; on macOS it will ask you to install ffmpeg via Homebrew.

## Project structure

```
main.py                       App entry point (UI + download logic)
ffmpeg_utils.py                Shared ffmpeg locate/auto-download logic
tools/fetch_ffmpeg.py          Build-time helper that bundles ffmpeg into the app
YTB-Audio-Downloader.spec      PyInstaller build spec (canonical — used by the Makefile & installer)
product.wxs / Installer.wixproj  WiX definition for the Windows .msi
packaging/                     AppImage desktop entry + AppRun launcher
Makefile                       Build entry point (see `make help`)
.github/workflows/build.yml    CI: builds the Windows MSI and portable ZIP on tagged releases
```

## License

[MIT](LICENSE)

"""Cross-platform ffmpeg / ffprobe locator and auto-downloader.

Resolution order:
  1. A copy already bundled next to the app (``dest_root/bin``) — this is
     how the packaged Windows/Linux builds ship ffmpeg out of the box.
  2. ``ffmpeg`` / ``ffprobe`` already on the system PATH.
  3. A static build downloaded on the fly (Windows and Linux only).

This module is intentionally dependency-light (stdlib + ``requests``) so it
can be imported both by the running app (``main.py``) and by the build-time
helper (``tools/fetch_ffmpeg.py``) without pulling in any GUI toolkit.
"""

from __future__ import annotations

import os
import platform
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Optional

import requests

# Static, license-compliant (GPL) builds published by BtbN/FFmpeg-Builds.
# "latest" always resolves to the most recent release.
FFMPEG_BUILDS = {
    "Windows": {
        "url": "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip",
        "archive": "zip",
        "binaries": ("ffmpeg.exe", "ffprobe.exe"),
    },
    "Linux": {
        "url": "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-linux64-gpl.tar.xz",
        "archive": "tar",
        "binaries": ("ffmpeg", "ffprobe"),
    },
}


def _extract(archive_path: Path, dest_dir: Path, kind: str) -> None:
    if kind == "zip":
        with zipfile.ZipFile(archive_path) as zf:
            zf.extractall(dest_dir)
    else:
        with tarfile.open(archive_path) as tf:
            tf.extractall(dest_dir)


def ensure_ffmpeg(
    dest_root: Path,
    log: Callable[[str], None] = print,
    system: Optional[str] = None,
    force: bool = False,
) -> Optional[Path]:
    """Make sure ffmpeg/ffprobe are available.

    Args:
        dest_root: directory that should contain a ``bin/`` subfolder with
            the binaries (either already bundled, or where a fresh
            download will be placed).
        log: callback used for status messages.
        system: override for ``platform.system()`` (used by build tooling
            to fetch binaries for a target OS different from the host).
        force: skip the "already on PATH" shortcut and always ensure a
            local copy exists in ``dest_root/bin``. Used at build time so
            the app can be packaged with ffmpeg bundled in, even if the
            build machine happens to already have ffmpeg installed.

    Returns:
        The directory containing ffmpeg/ffprobe to point yt-dlp at, or
        ``None`` if the system PATH copy should be used instead.

    Raises:
        RuntimeError: ffmpeg is required but could not be found or
            downloaded.
    """
    system = system or platform.system()
    build = FFMPEG_BUILDS.get(system)
    bin_names = build["binaries"] if build else ("ffmpeg", "ffprobe")

    dest_bin = dest_root / "bin"
    if all((dest_bin / name).exists() for name in bin_names):
        return dest_bin

    if not force and shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return None

    if not build:
        log(
            f"ffmpeg not found on PATH and no automatic download is available for "
            f"{system}. Please install it manually (e.g. `brew install ffmpeg` on macOS)."
        )
        return None

    dest_bin.mkdir(parents=True, exist_ok=True)
    log(f"ffmpeg not found — downloading a static build for {system}...")

    try:
        with tempfile.TemporaryDirectory() as tmpd:
            suffix = "zip" if build["archive"] == "zip" else "tar.xz"
            tmp_archive = Path(tmpd) / f"ffmpeg.{suffix}"

            with requests.get(build["url"], stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp_archive, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        if chunk:
                            f.write(chunk)

            _extract(tmp_archive, Path(tmpd), build["archive"])

            root = next(
                (Path(tmpd) / p for p in os.listdir(tmpd) if p.lower().startswith("ffmpeg")),
                None,
            )
            if root is None:
                raise RuntimeError("ffmpeg archive extracted but its contents were not found.")

            src_bin = root / "bin"
            if not src_bin.exists():
                src_bin = root

            for name in bin_names:
                shutil.copy2(src_bin / name, dest_bin / name)
                if system != "Windows":
                    os.chmod(dest_bin / name, 0o755)

        log("ffmpeg downloaded successfully.")
        return dest_bin
    except Exception as exc:
        log(f"ffmpeg download failed: {exc}")
        raise RuntimeError(
            "Unable to auto-download ffmpeg. Please install it manually and restart the app."
        ) from exc

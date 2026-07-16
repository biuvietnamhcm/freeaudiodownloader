#!/usr/bin/env python3
"""Build-time helper: download ffmpeg/ffprobe so they can be bundled into
the packaged app/installer directly.

This means end users of the packaged .msi / Linux app never need ffmpeg
installed at all. It's a *build-time* counterpart to the runtime
auto-download already built into the app (see ffmpeg_utils.py / main.py) —
that runtime fallback still kicks in as a safety net if a binary ever ships
without ffmpeg bundled.

Usage:
    python tools/fetch_ffmpeg.py <windows|linux> <dest-bin-dir>

Example (from the project root):
    python tools/fetch_ffmpeg.py windows internal/ffmpeg/bin
    python tools/fetch_ffmpeg.py linux   internal/ffmpeg/bin
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ffmpeg_utils import FFMPEG_BUILDS, ensure_ffmpeg  # noqa: E402

TARGET_TO_SYSTEM = {"windows": "Windows", "linux": "Linux"}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in TARGET_TO_SYSTEM:
        print(f"Usage: {sys.argv[0]} <{'|'.join(TARGET_TO_SYSTEM)}> <dest-bin-dir>")
        return 1

    target_os, dest_dir = sys.argv[1], sys.argv[2]
    # dest_dir is expected to be a "bin" folder; ensure_ffmpeg wants its parent.
    dest_root = Path(dest_dir).parent
    system_name = TARGET_TO_SYSTEM[target_os]

    try:
        # force=True: always fetch a local copy for bundling, even if the
        # build machine itself happens to already have ffmpeg on PATH.
        ensure_ffmpeg(dest_root, log=print, system=system_name, force=True)
    except Exception as exc:
        print(f"Failed to fetch ffmpeg: {exc}")
        return 1

    print(f"ffmpeg ready in {dest_root / 'bin'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

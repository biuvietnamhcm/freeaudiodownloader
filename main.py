from __future__ import annotations

import os
import sys
import threading
import platform
import time
from pathlib import Path
from typing import Dict, Any, Optional, Callable

try:
    import customtkinter as ctk
except ImportError:
    print("Installing required packages...")
    os.system("pip install customtkinter")
    import customtkinter as ctk

import requests
import yt_dlp

from ffmpeg_utils import ensure_ffmpeg

# ---------------------------------------------------------------------------
# Design system
# ---------------------------------------------------------------------------
# A single source of truth for color, type and spacing so every widget in the
# app pulls from the same palette instead of one-off hex codes. Colors are
# given as (light, dark) tuples wherever CustomTkinter supports it, which
# lets the whole UI re-theme instantly when the appearance mode is switched.

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")  # base theme; overridden by COLORS below

APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_VERSION = "1.1.0"


def _font_family() -> str:
    system = platform.system()
    if system == "Windows":
        return "Segoe UI"
    if system == "Darwin":
        return "Helvetica Neue"
    return "DejaVu Sans"


def _mono_font_family() -> str:
    system = platform.system()
    if system == "Windows":
        return "Consolas"
    if system == "Darwin":
        return "Menlo"
    return "DejaVu Sans Mono"


FONT = _font_family()
MONO = _mono_font_family()

# Indigo -> violet accent, matched to the app icon.
ACCENT = "#6366F1"
ACCENT_HOVER = ("#4F46E5", "#818CF8")
ACCENT_PRESSED = ("#4338CA", "#6D6CF2")

COLORS = {
    "bg_app": ("#F3F4F8", "#0B0D12"),
    "bg_surface": ("#FFFFFF", "#141821"),
    "bg_surface_alt": ("#F7F8FC", "#191D27"),
    "bg_input": ("#EFF1F6", "#1B1F29"),
    "border": ("#E4E6ED", "#232836"),
    "border_strong": ("#D3D6E1", "#2E3444"),
    "text": ("#171A21", "#F1F5F9"),
    "text_secondary": ("#5B6472", "#9AA4B2"),
    "text_muted": ("#9096A2", "#5B6472"),
    "accent": ACCENT,
    "accent_soft": ("#EEF0FE", "#1E2035"),
    "accent_hover": ACCENT_HOVER,
    "accent_pressed": ACCENT_PRESSED,
    "success": ("#059669", "#34D399"),
    "danger": ("#DC2626", "#F87171"),
    "danger_hover": ("#FEE2E2", "#3A2230"),
    "log_bg": ("#12141A", "#0B0D12"),
    "log_border": ("#232836", "#1C202B"),
}

LOG_TAG_COLORS = {
    "info": ("#5B6472", "#9AA4B2"),
    "success": ("#059669", "#34D399"),
    "error": ("#DC2626", "#F87171"),
    "accent": (ACCENT, ACCENT),
}

RADIUS_CARD = 16
RADIUS_BTN = 10
RADIUS_INPUT = 8
RADIUS_PILL = 999

PAD_OUTER = 20
PAD_CARD = 18
GAP = 10


def human_bytes(n: Optional[float]) -> str:
    if n is None:
        return "?"
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    n = float(n)
    while n >= 1024 and i < len(units) - 1:
        n /= 1024.0
        i += 1
    return f"{n:.1f} {units[i]}"


def set_window_icon(window) -> None:
    """Set a window's icon in a way that works on every platform.

    Tk's ``iconbitmap`` only accepts the native .ico format on Windows; on
    Linux/macOS it expects an X11 XBM bitmap and raises TclError if handed
    a .ico file. Everywhere else, convert it via Pillow and use
    ``iconphoto`` instead, which is the portable equivalent.
    """
    icon_path = APP_DIR / "logo.ico"
    try:
        if platform.system() == "Windows":
            window.iconbitmap(str(icon_path))
        else:
            from PIL import Image, ImageTk
            icon_image = ImageTk.PhotoImage(Image.open(icon_path))
            window.iconphoto(True, icon_image)
            # Keep a reference alive - Tk drops the icon if it's garbage collected.
            window._icon_image_ref = icon_image
    except Exception as e:
        print(f"Could not set window icon: {e}")


def load_icon_image(size: int):
    """Load the bundled brand mark as a CTkImage, or None if unavailable."""
    try:
        from PIL import Image
        path = APP_DIR / "assets" / "app_icon.png"
        img = Image.open(path)
        return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
    except Exception:
        return None


def make_icon_label(parent, image, fallback_size: int = 32, **label_kwargs):
    """Build a CTkLabel showing ``image`` (a CTkImage), falling back to a
    simple text glyph if rendering the image fails for any reason.

    CTkImage only actually touches PIL.ImageTk (and can raise) once it's
    handed to a real widget — a missing/broken piece of the Pillow-Tk glue
    (e.g. ``PIL._tkinter_finder`` not being bundled by a packager) only
    surfaces here, not when the image is first loaded. This keeps that
    failure cosmetic instead of fatal.
    """
    if image is not None:
        try:
            return ctk.CTkLabel(parent, image=image, text="", **label_kwargs)
        except Exception as e:
            print(f"Could not render icon image, using fallback glyph: {e}")
    return ctk.CTkLabel(
        parent, text="♪", text_color=ACCENT,
        font=ctk.CTkFont(family=FONT, size=fallback_size, weight="bold"),
        **label_kwargs,
    )


def fade_window(window, target: float, on_done: Optional[Callable] = None, step: float = 0.09) -> None:
    """Smoothly animate a toplevel's opacity toward ``target`` (0..1).

    Falls back to an immediate jump (and still calls ``on_done``) on
    platforms where ``-alpha`` isn't supported, so it never blocks startup.
    """
    try:
        current = window.attributes("-alpha")
    except Exception:
        if on_done:
            on_done()
        return

    if current is None:
        current = 0.0

    if target >= current:
        nxt = min(target, current + step)
    else:
        nxt = max(target, current - step)

    try:
        window.attributes("-alpha", nxt)
    except Exception:
        if on_done:
            on_done()
        return

    if abs(nxt - target) > 1e-3:
        window.after(15, lambda: fade_window(window, target, on_done, step))
    elif on_done:
        on_done()


# ---------------------------------------------------------------------------
# Download worker
# ---------------------------------------------------------------------------
class DLWorker(threading.Thread):
    """Runs yt-dlp on a background thread. All UI updates are delivered via
    the provided callbacks, which the app wraps in ``root.after`` so nothing
    ever touches Tk widgets off the main thread."""

    def __init__(
        self,
        url: str,
        save_dir: Path,
        bitrate_kbps: int,
        as_playlist: bool,
        log_callback: Callable[[str, str], None],
        progress_callback: Callable[[float], None],
        ffmpeg_dir: Optional[Path],
    ):
        super().__init__(daemon=True)
        self.url = url.strip()
        self.save_dir = save_dir
        self.bitrate = bitrate_kbps
        self.as_playlist = as_playlist
        self.log_callback = log_callback
        self.progress_callback = progress_callback
        self.ffmpeg_dir = ffmpeg_dir

    def run(self) -> None:
        self.save_dir.mkdir(parents=True, exist_ok=True)
        last_log_at = 0.0

        def hook(d: Dict[str, Any]):
            nonlocal last_log_at
            status = d.get("status")
            if status == "downloading":
                downloaded = d.get("downloaded_bytes")
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                speed = d.get("speed")
                eta = d.get("eta")
                pct = (downloaded / total) if downloaded and total else None

                if pct is not None:
                    self.progress_callback(pct)

                # Throttle log lines so a fast download doesn't flood the
                # textbox with thousands of rows and stall the UI thread.
                now = time.monotonic()
                if now - last_log_at >= 0.5:
                    last_log_at = now
                    pct_str = f"{pct * 100:.1f}%" if pct is not None else "…"
                    speed_str = f"{human_bytes(speed)}/s" if speed else "…"
                    eta_str = f"{eta}s" if eta is not None else "…"
                    self.log_callback(
                        f"Downloading {pct_str}  ·  {human_bytes(downloaded)} / {human_bytes(total)}"
                        f"  ·  {speed_str}  ·  ETA {eta_str}",
                        "info",
                    )
            elif status == "finished":
                self.progress_callback(1.0)
                self.log_callback("Download finished — converting to MP3…", "accent")

        ydl_opts: Dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": str(self.save_dir / "%(title)s.%(ext)s"),
            "noplaylist": not self.as_playlist,
            "ignoreerrors": True,
            "progress_hooks": [hook],
            "concurrent_fragment_downloads": 5,
            "retries": 10,
            "fragment_retries": 10,
            "restrictfilenames": True,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": str(self.bitrate),
                }
            ],
            "extractor_args": {"youtube": {"player_client": "android"}},
            "postprocessor_args": ["-vn"],
            "final_ext": "mp3",
        }
        if self.ffmpeg_dir:
            ydl_opts["ffmpeg_location"] = str(self.ffmpeg_dir)

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([self.url])
            self.progress_callback(1.0)
            self.log_callback("Download completed successfully.", "success")
        except Exception as e:
            self.log_callback(f"Error: {e}", "error")


# ---------------------------------------------------------------------------
# Splash screen
# ---------------------------------------------------------------------------
class SplashScreen:
    """A brief, lightweight branded splash. Uses a plain opacity fade
    (cheap on every machine) instead of per-frame font/color churn."""

    WIDTH, HEIGHT = 420, 260
    HOLD_MS = 550

    def __init__(self, parent, on_done: Callable[[], None], icon_image):
        self.on_done = on_done
        self.win = ctk.CTkToplevel(parent)
        self.win.title("")
        self.win.overrideredirect(True)
        self.win.configure(fg_color="#0B0D12")
        set_window_icon(self.win)

        self.win.update_idletasks()
        sx = (self.win.winfo_screenwidth() - self.WIDTH) // 2
        sy = (self.win.winfo_screenheight() - self.HEIGHT) // 2
        self.win.geometry(f"{self.WIDTH}x{self.HEIGHT}+{sx}+{sy}")

        try:
            self.win.attributes("-alpha", 0.0)
        except Exception:
            pass

        content = ctk.CTkFrame(self.win, fg_color="transparent")
        content.pack(expand=True, fill="both")

        if icon_image is not None:
            ctk.CTkLabel(content, image=icon_image, text="").pack(pady=(48, 16))
        else:
            ctk.CTkLabel(
                content, text="♪", font=ctk.CTkFont(family=FONT, size=40, weight="bold"),
                text_color=ACCENT,
            ).pack(pady=(48, 16))

        ctk.CTkLabel(
            content, text="Audio Downloader",
            font=ctk.CTkFont(family=FONT, size=20, weight="bold"),
            text_color="#F1F5F9",
        ).pack()
        ctk.CTkLabel(
            content, text="by mintdangw",
            font=ctk.CTkFont(family=FONT, size=12),
            text_color="#5B6472",
        ).pack(pady=(3, 0))

        fade_window(self.win, 1.0, self._on_fade_in_done)

    def _on_fade_in_done(self):
        self.win.after(self.HOLD_MS, lambda: fade_window(self.win, 0.0, self._close))

    def _close(self):
        self.win.destroy()
        self.on_done()


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
class AudioDownloaderApp:
    def __init__(self):
        self.root = ctk.CTk()
        self.root.title("Audio Downloader")
        self.root.geometry("940x820")
        self.root.minsize(780, 700)
        self.root.resizable(True, True)
        self.root.configure(fg_color=COLORS["bg_app"])
        set_window_icon(self.root)
        self.root.withdraw()
        try:
            self.root.attributes("-alpha", 0.0)
        except Exception:
            pass

        self.worker: Optional[DLWorker] = None
        self.ffmpeg_dir: Optional[Path] = None

        self.icon_header = load_icon_image(36)
        self.icon_splash = load_icon_image(88)

        self.setup_ffmpeg()

        SplashScreen(self.root, self.show_main_app, self.icon_splash)

    # ------------------------------------------------------------------
    def setup_ffmpeg(self):
        """Locate ffmpeg/ffprobe, falling back to an automatic download
        (Windows/Linux) if they aren't bundled or on PATH."""
        try:
            self.ffmpeg_dir = ensure_ffmpeg(APP_DIR / "ffmpeg", log=print)
            if self.ffmpeg_dir:
                print(f"Using ffmpeg at: {self.ffmpeg_dir}")
            else:
                print("Using system ffmpeg from PATH")
        except Exception as e:
            print(f"ffmpeg setup failed: {e}")
            self.ffmpeg_dir = None

    def show_main_app(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

        self.root.update_idletasks()
        w, h = 940, 820
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        self.build_ui()
        fade_window(self.root, 1.0)

    # ------------------------------------------------------------------
    # Small style helpers — every widget pulls from these so the whole
    # app stays visually consistent instead of drifting per-section.
    # ------------------------------------------------------------------
    def _card(self, parent, **kwargs):
        defaults = dict(fg_color=COLORS["bg_surface"], corner_radius=RADIUS_CARD,
                         border_width=1, border_color=COLORS["border"])
        defaults.update(kwargs)
        return ctk.CTkFrame(parent, **defaults)

    def _label(self, parent, text, size=13, weight="normal", color=None, **kwargs):
        return ctk.CTkLabel(
            parent, text=text,
            font=ctk.CTkFont(family=FONT, size=size, weight=weight),
            text_color=color or COLORS["text"],
            **kwargs,
        )

    def _entry(self, parent, placeholder="", **kwargs):
        defaults = dict(
            placeholder_text=placeholder, height=38, corner_radius=RADIUS_INPUT,
            fg_color=COLORS["bg_input"], border_width=1, border_color=COLORS["border"],
            text_color=COLORS["text"], font=ctk.CTkFont(family=FONT, size=12),
        )
        defaults.update(kwargs)
        return ctk.CTkEntry(parent, **defaults)

    def _button(self, parent, text, command, kind="primary", height=38, width=120, **kwargs):
        styles = {
            "primary": dict(
                fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
                text_color="#FFFFFF", border_width=0,
            ),
            "secondary": dict(
                fg_color="transparent", hover_color=COLORS["bg_input"],
                text_color=COLORS["text"], border_width=1, border_color=COLORS["border_strong"],
            ),
            "ghost": dict(
                fg_color="transparent", hover_color=COLORS["bg_surface_alt"],
                text_color=COLORS["text_secondary"], border_width=0,
            ),
        }
        style = styles.get(kind, styles["primary"])
        return ctk.CTkButton(
            parent, text=text, command=command, width=width, height=height,
            corner_radius=RADIUS_BTN, font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
            **style, **kwargs,
        )

    # ------------------------------------------------------------------
    def build_ui(self):
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        outer = ctk.CTkFrame(self.root, fg_color="transparent")
        outer.grid(row=0, column=0, sticky="nsew", padx=PAD_OUTER, pady=PAD_OUTER)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(4, weight=1)  # log card row grows/shrinks with the window

        self._build_header(outer)
        self._build_source_card(outer)
        self._build_output_card(outer)
        self._build_actions(outer)
        self._build_log_card(outer)
        self._build_footer(outer)

        self.log("Ready. Paste a link and hit Download.", "info")

    # ------------------------------------------------------------------
    def _build_header(self, parent):
        header = ctk.CTkFrame(parent, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, GAP + 6))
        header.grid_columnconfigure(1, weight=1)

        if self.icon_header is not None:
            ctk.CTkLabel(header, image=self.icon_header, text="").grid(
                row=0, column=0, rowspan=2, padx=(0, 14), sticky="w"
            )

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.grid(row=0, column=1, sticky="w")
        self._label(title_box, "Audio Downloader", size=20, weight="bold").pack(anchor="w")
        self._label(
            title_box, "YouTube to MP3 — fast, clean, and simple",
            size=12, color=COLORS["text_secondary"]
        ).pack(anchor="w")

        appearance = ctk.CTkSegmentedButton(
            header, values=["Light", "Dark"], command=self._on_appearance_change,
            width=140, height=32, corner_radius=RADIUS_PILL,
            fg_color=COLORS["bg_input"], selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"], unselected_hover_color=COLORS["bg_surface_alt"],
            text_color=COLORS["text_secondary"], font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        appearance.set("Dark")
        appearance.grid(row=0, column=2, sticky="e")

    def _on_appearance_change(self, value: str):
        ctk.set_appearance_mode(value)
        self._refresh_log_tag_colors()

    # ------------------------------------------------------------------
    def _build_source_card(self, parent):
        card = self._card(parent)
        card.grid(row=1, column=0, sticky="ew", pady=(0, GAP))
        card.grid_columnconfigure(0, weight=1)

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=PAD_CARD, pady=PAD_CARD)
        inner.grid_columnconfigure(0, weight=1)

        self._label(inner, "YouTube URL or playlist link", size=13, weight="bold").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )

        self.url_entry = self._entry(inner, placeholder="https://youtube.com/watch?v=…")
        self.url_entry.grid(row=1, column=0, sticky="ew", padx=(0, 10))

        self._button(inner, "Paste", self.paste_url, kind="secondary", width=90, height=38).grid(
            row=1, column=1, sticky="e"
        )

        self.playlist_var = ctk.BooleanVar()
        ctk.CTkCheckBox(
            inner, text="Download entire playlist", variable=self.playlist_var,
            font=ctk.CTkFont(family=FONT, size=12), text_color=COLORS["text_secondary"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            border_color=COLORS["border_strong"], checkmark_color="#FFFFFF",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(14, 0))

    # ------------------------------------------------------------------
    def _build_output_card(self, parent):
        card = self._card(parent)
        card.grid(row=2, column=0, sticky="ew", pady=(0, GAP))
        card.grid_columnconfigure(0, weight=0)
        card.grid_columnconfigure(1, weight=1)

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=PAD_CARD, pady=PAD_CARD)
        inner.grid_columnconfigure(0, weight=0, minsize=150)
        inner.grid_columnconfigure(1, weight=1)

        # Quality
        quality_box = ctk.CTkFrame(inner, fg_color="transparent")
        quality_box.grid(row=0, column=0, sticky="nw", padx=(0, 20))
        self._label(quality_box, "MP3 bitrate", size=13, weight="bold").pack(anchor="w", pady=(0, 8))
        self.quality_combo = ctk.CTkComboBox(
            quality_box, values=["128", "160", "192", "256", "320"], width=130, height=38,
            corner_radius=RADIUS_INPUT, fg_color=COLORS["bg_input"], border_color=COLORS["border"],
            button_color=COLORS["accent"], button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_surface"], text_color=COLORS["text"],
            font=ctk.CTkFont(family=FONT, size=12), state="readonly",
        )
        self.quality_combo.set("192")
        self.quality_combo.pack(anchor="w")
        self._label(quality_box, "kbps", size=11, color=COLORS["text_muted"]).pack(anchor="w", pady=(4, 0))

        # Output folder
        output_box = ctk.CTkFrame(inner, fg_color="transparent")
        output_box.grid(row=0, column=1, sticky="nsew")
        output_box.grid_columnconfigure(0, weight=1)
        self._label(output_box, "Save to folder", size=13, weight="bold").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )
        self.output_entry = self._entry(output_box, placeholder="Choose a destination folder…")
        self.output_entry.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self._button(output_box, "Browse", self.browse_folder, kind="secondary", width=90, height=38).grid(
            row=1, column=1, sticky="e"
        )

    # ------------------------------------------------------------------
    def _build_actions(self, parent):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=3, column=0, sticky="ew", pady=(0, GAP))
        box.grid_columnconfigure(0, weight=1)

        self.download_btn = self._button(
            box, "Download Audio", self.start_download, kind="primary", height=48
        )
        self.download_btn.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        row2 = ctk.CTkFrame(box, fg_color="transparent")
        row2.grid(row=1, column=0, sticky="ew")
        row2.grid_columnconfigure(0, weight=1)
        row2.grid_columnconfigure(1, weight=1)

        self._button(row2, "Open Folder", self.open_folder, kind="secondary", height=36).grid(
            row=0, column=0, sticky="ew", padx=(0, 8)
        )
        self._button(row2, "Exit", self.root.quit, kind="ghost", height=36).grid(
            row=0, column=1, sticky="ew", padx=(8, 0)
        )

        # Status pill + progress bar, updated live during downloads.
        status_row = ctk.CTkFrame(box, fg_color="transparent")
        status_row.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        status_row.grid_columnconfigure(1, weight=1)

        self.status_dot = self._label(status_row, "●", size=11, color=COLORS["text_muted"])
        self.status_dot.grid(row=0, column=0, padx=(0, 6))
        self.status_label = self._label(
            status_row, "Idle", size=12, color=COLORS["text_secondary"]
        )
        self.status_label.grid(row=0, column=1, sticky="w")

        self.progress_bar = ctk.CTkProgressBar(
            box, height=8, corner_radius=RADIUS_PILL,
            fg_color=COLORS["bg_input"], progress_color=COLORS["accent"],
        )
        self.progress_bar.set(0)
        self.progress_bar.grid(row=3, column=0, sticky="ew", pady=(10, 0))

    # ------------------------------------------------------------------
    def _build_log_card(self, parent):
        card = self._card(parent)
        card.grid(row=4, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)

        header_row = ctk.CTkFrame(card, fg_color="transparent")
        header_row.grid(row=0, column=0, sticky="ew", padx=PAD_CARD, pady=(PAD_CARD, 8))
        header_row.grid_columnconfigure(0, weight=1)
        self._label(header_row, "Activity log", size=13, weight="bold").grid(row=0, column=0, sticky="w")
        self._button(header_row, "Clear", self.clear_log, kind="ghost", width=70, height=28).grid(
            row=0, column=1, sticky="e"
        )

        self.log_text = ctk.CTkTextbox(
            card, corner_radius=RADIUS_INPUT, wrap="word",
            font=ctk.CTkFont(family=MONO, size=12),
            fg_color=COLORS["log_bg"], border_width=1, border_color=COLORS["log_border"],
            text_color=COLORS["text_secondary"], activate_scrollbars=True,
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", padx=PAD_CARD, pady=(0, PAD_CARD))
        self._configure_log_tags()

    def _build_footer(self, parent):
        self._label(
            parent, f"Audio Downloader  ·  v{APP_VERSION}  ·  by mintdangw",
            size=11, color=COLORS["text_muted"],
        ).grid(row=5, column=0, pady=(GAP, 0))

    # ------------------------------------------------------------------
    # Log helpers
    # ------------------------------------------------------------------
    def _configure_log_tags(self):
        mode_idx = 1 if ctk.get_appearance_mode() == "Dark" else 0
        for tag, colors in LOG_TAG_COLORS.items():
            self.log_text.tag_config(tag, foreground=colors[mode_idx])

    def _refresh_log_tag_colors(self):
        if hasattr(self, "log_text"):
            self._configure_log_tags()

    def log(self, message: str, tag: str = "info"):
        """Thread-safe: always schedules the actual widget update on the
        main thread via ``after``, even when called from the worker."""
        self.root.after(0, self._append_log, message, tag)

    def _append_log(self, message: str, tag: str):
        timestamp = time.strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{timestamp}] ", ("info",))
        self.log_text.insert("end", f"{message}\n", (tag,))
        self.log_text.see("end")

    def clear_log(self):
        self.log_text.delete("1.0", "end")

    def set_progress(self, value: float):
        self.root.after(0, self.progress_bar.set, max(0.0, min(1.0, value)))

    def set_status(self, text: str, color_key: str = "text_muted"):
        self.root.after(0, self._apply_status, text, color_key)

    def _apply_status(self, text: str, color_key: str):
        color = COLORS.get(color_key, COLORS["text_muted"])
        self.status_label.configure(text=text)
        self.status_dot.configure(text_color=color)
        self.status_label.configure(text_color=color if color_key != "text_muted" else COLORS["text_secondary"])

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def paste_url(self):
        try:
            clipboard_content = self.root.clipboard_get()
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, clipboard_content)
            self.log("URL pasted from clipboard.", "info")
        except Exception:
            self.log("Clipboard is empty or unavailable.", "error")

    def browse_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory()
        if folder:
            self.output_entry.delete(0, "end")
            self.output_entry.insert(0, folder)
            self.log(f"Output folder set to: {folder}", "info")

    def open_folder(self):
        path = self.output_entry.get() or str(Path.cwd())
        if path and Path(path).exists():
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                os.system(f"open '{path}'")
            else:
                os.system(f"xdg-open '{path}'")
            self.log(f"Opened folder: {path}", "info")
        else:
            self.log("That folder doesn't exist yet.", "error")

    def start_download(self):
        url = self.url_entry.get().strip()
        output_dir = self.output_entry.get() or str(Path.cwd())
        bitrate = int(self.quality_combo.get())
        as_playlist = self.playlist_var.get()

        if not url:
            self.log("Please enter a YouTube URL first.", "error")
            return

        if self.worker and self.worker.is_alive():
            self.log("A download is already in progress — please wait.", "error")
            return

        self.download_btn.configure(state="disabled", text="Downloading…")
        self.set_status("Downloading…", "accent")
        self.set_progress(0)

        self.log("Starting download…", "accent")
        self.log(f"URL: {url}", "info")
        self.log(f"Output: {output_dir}", "info")
        self.log(f"Quality: {bitrate} kbps  ·  Playlist: {'Yes' if as_playlist else 'No'}", "info")

        self.worker = DLWorker(
            url=url,
            save_dir=Path(output_dir),
            bitrate_kbps=bitrate,
            as_playlist=as_playlist,
            log_callback=self.log,
            progress_callback=self.set_progress,
            ffmpeg_dir=self.ffmpeg_dir,
        )
        self.worker.start()
        self.monitor_download()

    def monitor_download(self):
        if self.worker and self.worker.is_alive():
            self.root.after(400, self.monitor_download)
        else:
            self.download_btn.configure(state="normal", text="Download Audio")
            self.set_status("Ready for next download", "success")
            self.root.after(2500, lambda: (self.set_status("Idle", "text_muted"), self.set_progress(0)))

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app = AudioDownloaderApp()
    app.run()

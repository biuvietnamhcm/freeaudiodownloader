from __future__ import annotations

import os
import sys
import threading
import platform
import time
import tkinter as tk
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
# Deliberately restrained: a plain, single-accent palette, small corner radii
# and bordered "groupbox" style sections rather than floating cards, so the
# app reads like an ordinary desktop utility instead of a themed web app.

ctk.set_appearance_mode("Light")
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

# A single muted steel-blue accent used sparingly — for the primary action
# and small status indicators only, not for decoration.
ACCENT = "#2E5A88"
ACCENT_HOVER = ("#254A70", "#4A7DAD")
ACCENT_PRESSED = ("#1D3B59", "#3D6690")

COLORS = {
    "bg_app": ("#ECECEC", "#1E1E1E"),
    "bg_header": ("#F5F5F5", "#242424"),
    "bg_surface": ("#F7F7F7", "#262626"),
    "bg_input": ("#FFFFFF", "#1B1B1B"),
    "bg_statusbar": ("#E4E4E4", "#181818"),
    "border": ("#C9C9C9", "#3A3A3A"),
    "border_strong": ("#A8A8A8", "#4C4C4C"),
    "text": ("#202020", "#E6E6E6"),
    "text_secondary": ("#5A5A5A", "#ACACAC"),
    "text_muted": ("#8A8A8A", "#767676"),
    "accent": ACCENT,
    "accent_hover": ACCENT_HOVER,
    "accent_pressed": ACCENT_PRESSED,
    "success": ("#2A7A34", "#5CBE6A"),
    "danger": ("#A43A32", "#E0776D"),
    "danger_hover": ("#F3E1DF", "#3A2622"),
    "log_bg": ("#FFFFFF", "#161616"),
    "log_border": ("#C9C9C9", "#333333"),
}

LOG_TAG_COLORS = {
    "info": ("#5A5A5A", "#ACACAC"),
    "success": ("#2A7A34", "#5CBE6A"),
    "error": ("#A43A32", "#E0776D"),
    "accent": (ACCENT, "#5C8FBE"),
}

RADIUS_PANEL = 4
RADIUS_BTN = 3
RADIUS_INPUT = 3

PAD_OUTER = 14
PAD_GROUP = 14
GAP = 10

SIDEBAR_WIDTH = 250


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
        mode: str = "audio",
        video_height: Optional[int] = None,
    ):
        super().__init__(daemon=True)
        self.url = url.strip()
        self.save_dir = save_dir
        self.bitrate = bitrate_kbps
        self.as_playlist = as_playlist
        self.log_callback = log_callback
        self.progress_callback = progress_callback
        self.ffmpeg_dir = ffmpeg_dir
        self.mode = mode  # "audio" or "video"
        self.video_height = video_height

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
                if self.mode == "video":
                    self.log_callback("Download finished — merging video and audio…", "accent")
                else:
                    self.log_callback("Download finished — converting to MP3…", "accent")

        base_opts: Dict[str, Any] = {
            "outtmpl": str(self.save_dir / "%(title)s.%(ext)s"),
            "noplaylist": not self.as_playlist,
            "ignoreerrors": True,
            "progress_hooks": [hook],
            "concurrent_fragment_downloads": 5,
            "retries": 10,
            "fragment_retries": 10,
            "restrictfilenames": True,
            "extractor_args": {"youtube": {"player_client": "android"}},
        }

        if self.mode == "video":
            height_filter = f"[height<={self.video_height}]" if self.video_height else ""
            ydl_opts: Dict[str, Any] = {
                **base_opts,
                "format": f"bestvideo{height_filter}+bestaudio/best{height_filter}",
                "merge_output_format": "mp4",
            }
        else:
            ydl_opts = {
                **base_opts,
                "format": "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": str(self.bitrate),
                    }
                ],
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
    """A brief, plain branded splash — a bordered box with the icon and
    app name, no gradients or motion beyond a simple fade."""

    WIDTH, HEIGHT = 380, 220
    HOLD_MS = 450

    def __init__(self, parent, on_done: Callable[[], None], icon_image):
        self.on_done = on_done
        self.win = ctk.CTkToplevel(parent)
        self.win.title("")
        self.win.overrideredirect(True)
        self.win.configure(fg_color=("#F7F7F7", "#202020"))
        set_window_icon(self.win)

        self.win.update_idletasks()
        sx = (self.win.winfo_screenwidth() - self.WIDTH) // 2
        sy = (self.win.winfo_screenheight() - self.HEIGHT) // 2
        self.win.geometry(f"{self.WIDTH}x{self.HEIGHT}+{sx}+{sy}")

        border = ctk.CTkFrame(
            self.win, fg_color="transparent", border_width=1,
            border_color=("#C9C9C9", "#3A3A3A"), corner_radius=0,
        )
        border.pack(expand=True, fill="both", padx=1, pady=1)

        try:
            self.win.attributes("-alpha", 0.0)
        except Exception:
            pass

        content = ctk.CTkFrame(border, fg_color="transparent")
        content.pack(expand=True, fill="both")

        if icon_image is not None:
            ctk.CTkLabel(content, image=icon_image, text="").pack(pady=(44, 14))
        else:
            ctk.CTkLabel(
                content, text="♪", font=ctk.CTkFont(family=FONT, size=34, weight="bold"),
                text_color=ACCENT,
            ).pack(pady=(44, 14))

        ctk.CTkLabel(
            content, text="Audio Downloader",
            font=ctk.CTkFont(family=FONT, size=17, weight="bold"),
            text_color=("#202020", "#E6E6E6"),
        ).pack()
        ctk.CTkLabel(
            content, text="by mintdangw",
            font=ctk.CTkFont(family=FONT, size=11),
            text_color=("#8A8A8A", "#767676"),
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
        self.root.geometry("900x680")
        self.root.minsize(820, 600)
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
        self.theme_var = tk.StringVar(value="Light")

        self.icon_header = load_icon_image(22)
        self.icon_splash = load_icon_image(72)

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
        w, h = 900, 680
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        self.build_ui()
        fade_window(self.root, 1.0)

    # ------------------------------------------------------------------
    # Small style helpers — every widget pulls from these so the whole
    # app stays visually consistent instead of drifting per-section.
    # ------------------------------------------------------------------
    def _label(self, parent, text, size=12, weight="normal", color=None, **kwargs):
        return ctk.CTkLabel(
            parent, text=text,
            font=ctk.CTkFont(family=FONT, size=size, weight=weight),
            text_color=color or COLORS["text"],
            **kwargs,
        )

    def _entry(self, parent, placeholder="", **kwargs):
        defaults = dict(
            placeholder_text=placeholder, height=32, corner_radius=RADIUS_INPUT,
            fg_color=COLORS["bg_input"], border_width=1, border_color=COLORS["border"],
            text_color=COLORS["text"], font=ctk.CTkFont(family=FONT, size=12),
        )
        defaults.update(kwargs)
        return ctk.CTkEntry(parent, **defaults)

    def _button(self, parent, text, command, kind="primary", height=32, width=110, **kwargs):
        styles = {
            "primary": dict(
                fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
                text_color="#FFFFFF", border_width=0,
            ),
            "secondary": dict(
                fg_color=COLORS["bg_input"], hover_color=COLORS["bg_surface"],
                text_color=COLORS["text"], border_width=1, border_color=COLORS["border_strong"],
            ),
            "ghost": dict(
                fg_color="transparent", hover_color=COLORS["bg_surface"],
                text_color=COLORS["text_secondary"], border_width=0,
            ),
        }
        style = styles.get(kind, styles["primary"])
        return ctk.CTkButton(
            parent, text=text, command=command, width=width, height=height,
            corner_radius=RADIUS_BTN, font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            **style, **kwargs,
        )

    def _groupbox(self, parent, title):
        """A plain bordered section with a small caption label — the
        classic 'groupbox' look, used instead of floating drop-shadow cards."""
        frame = ctk.CTkFrame(
            parent, fg_color=COLORS["bg_surface"], corner_radius=RADIUS_PANEL,
            border_width=1, border_color=COLORS["border"],
        )
        cap = self._label(
            frame, title.upper(), size=10, weight="bold", color=COLORS["text_muted"]
        )
        cap.pack(anchor="w", padx=PAD_GROUP, pady=(10, 6))
        sep = ctk.CTkFrame(frame, height=1, fg_color=COLORS["border"])
        sep.pack(fill="x", padx=PAD_GROUP)
        body = ctk.CTkFrame(frame, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=PAD_GROUP, pady=(10, PAD_GROUP))
        return frame, body

    # ------------------------------------------------------------------
    def build_ui(self):
        self._build_menu_bar()

        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        self._build_header()
        self._build_main_area()
        self._build_action_bar()
        self._build_status_bar()

        self.log("Ready. Paste a link and click Download.", "info")

    # ------------------------------------------------------------------
    def _build_menu_bar(self):
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Open Output Folder", command=self.open_folder)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)
        menubar.add_cascade(label="File", menu=file_menu)

        view_menu = tk.Menu(menubar, tearoff=False)
        view_menu.add_radiobutton(
            label="Light Mode", variable=self.theme_var, value="Light",
            command=lambda: self._on_appearance_change("Light"),
        )
        view_menu.add_radiobutton(
            label="Dark Mode", variable=self.theme_var, value="Dark",
            command=lambda: self._on_appearance_change("Dark"),
        )
        menubar.add_cascade(label="View", menu=view_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="About", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.configure(menu=menubar)

    def _show_about(self):
        self.log(f"Audio Downloader v{APP_VERSION} — by mintdangw", "info")

    def _on_appearance_change(self, value: str):
        ctk.set_appearance_mode(value)
        self._refresh_log_tag_colors()

    def _on_mode_change(self, value: str):
        is_video = value == "Video + Audio"
        self.current_mode = "video" if is_video else "audio"
        if is_video:
            self.quality_label.configure(text="Video resolution")
            self.quality_combo.pack_forget()
            self.video_quality_combo.pack(fill="x")
        else:
            self.quality_label.configure(text="MP3 bitrate (kbps)")
            self.video_quality_combo.pack_forget()
            self.quality_combo.pack(fill="x")
        if hasattr(self, "download_btn"):
            self.download_btn.configure(text="Download Video" if is_video else "Download Audio")

    # ------------------------------------------------------------------
    def _build_header(self):
        header = ctk.CTkFrame(
            self.root, fg_color=COLORS["bg_header"], corner_radius=0,
            border_width=0, height=48,
        )
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(1, weight=1)

        if self.icon_header is not None:
            ctk.CTkLabel(header, image=self.icon_header, text="").grid(
                row=0, column=0, padx=(PAD_OUTER, 8), pady=8
            )
        self._label(header, "Audio Downloader", size=14, weight="bold").grid(
            row=0, column=1, sticky="w"
        )
        self._label(
            header, f"v{APP_VERSION}", size=11, color=COLORS["text_muted"]
        ).grid(row=0, column=2, sticky="e", padx=(0, PAD_OUTER))

        rule = ctk.CTkFrame(self.root, height=1, fg_color=COLORS["border"], corner_radius=0)
        rule.grid(row=0, column=0, sticky="sew")

    # ------------------------------------------------------------------
    def _build_main_area(self):
        main = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        main.grid(row=1, column=0, sticky="nsew", padx=PAD_OUTER, pady=(PAD_OUTER, GAP))
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, minsize=SIDEBAR_WIDTH, weight=0)
        main.grid_columnconfigure(1, weight=0)
        main.grid_columnconfigure(2, weight=1)

        self._build_sidebar(main)

        divider = ctk.CTkFrame(main, width=1, fg_color=COLORS["border"], corner_radius=0)
        divider.grid(row=0, column=1, sticky="ns", padx=GAP)

        self._build_content(main)

    # ------------------------------------------------------------------
    def _build_sidebar(self, parent):
        sidebar = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)

        # Download mode — audio-only vs full video
        mode_frame, mode_body = self._groupbox(sidebar, "Download Mode")
        mode_frame.grid(row=0, column=0, sticky="ew", pady=(0, GAP))
        self.mode_switch = ctk.CTkSegmentedButton(
            mode_body, values=["Audio Only", "Video + Audio"],
            command=self._on_mode_change, height=32, corner_radius=RADIUS_INPUT,
            fg_color=COLORS["bg_input"], selected_color=COLORS["accent"],
            selected_hover_color=COLORS["accent_hover"], unselected_color=COLORS["bg_input"],
            unselected_hover_color=COLORS["bg_surface"], text_color=COLORS["text"],
            font=ctk.CTkFont(family=FONT, size=12),
        )
        self.mode_switch.set("Audio Only")
        self.mode_switch.pack(fill="x")
        self.current_mode = "audio"  # "audio" or "video"

        # Quality — shows MP3 bitrate in audio mode, resolution in video mode
        quality_frame, quality_body = self._groupbox(sidebar, "Quality")
        quality_frame.grid(row=1, column=0, sticky="ew", pady=(0, GAP))
        self.quality_label = self._label(quality_body, "MP3 bitrate (kbps)", size=12)
        self.quality_label.pack(anchor="w", pady=(0, 6))
        self.quality_combo = ctk.CTkComboBox(
            quality_body, values=["128", "160", "192", "256", "320"], height=32,
            corner_radius=RADIUS_INPUT, fg_color=COLORS["bg_input"], border_color=COLORS["border"],
            border_width=1, button_color=COLORS["accent"], button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_surface"], text_color=COLORS["text"],
            font=ctk.CTkFont(family=FONT, size=12), state="readonly",
        )
        self.quality_combo.set("192")
        self.quality_combo.pack(fill="x")
        self.video_quality_combo = ctk.CTkComboBox(
            quality_body, values=["360p", "480p", "720p", "1080p", "Best available"], height=32,
            corner_radius=RADIUS_INPUT, fg_color=COLORS["bg_input"], border_color=COLORS["border"],
            border_width=1, button_color=COLORS["accent"], button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_surface"], text_color=COLORS["text"],
            font=ctk.CTkFont(family=FONT, size=12), state="readonly",
        )
        self.video_quality_combo.set("1080p")
        # Not packed yet — swapped in for quality_combo when video mode is selected.

        # Output folder
        output_frame, output_body = self._groupbox(sidebar, "Output Folder")
        output_frame.grid(row=2, column=0, sticky="ew", pady=(0, GAP))
        self.output_entry = self._entry(output_body, placeholder="Destination folder…")
        self.output_entry.pack(fill="x", pady=(0, 8))
        self._button(
            output_body, "Browse…", self.browse_folder, kind="secondary", height=30
        ).pack(fill="x")

        # Status summary (idle/downloading state lives here too, next to
        # the settings that drive it)
        status_frame, status_body = self._groupbox(sidebar, "Status")
        status_frame.grid(row=3, column=0, sticky="ew")

        row = ctk.CTkFrame(status_body, fg_color="transparent")
        row.pack(fill="x")
        self.status_dot = self._label(row, "●", size=11, color=COLORS["text_muted"])
        self.status_dot.pack(side="left", padx=(0, 6))
        self.status_label = self._label(row, "Idle", size=12, color=COLORS["text_secondary"])
        self.status_label.pack(side="left")

        self.progress_bar = ctk.CTkProgressBar(
            status_body, height=6, corner_radius=RADIUS_INPUT,
            fg_color=COLORS["bg_input"], progress_color=COLORS["accent"],
        )
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", pady=(10, 0))

    # ------------------------------------------------------------------
    def _build_content(self, parent):
        content = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=0)
        content.grid(row=0, column=2, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)

        # Source
        source_frame, source_body = self._groupbox(content, "Video Source")
        source_frame.grid(row=0, column=0, sticky="ew", pady=(0, GAP))
        source_body.grid_columnconfigure(0, weight=1)

        self._label(source_body, "YouTube URL or playlist link", size=12).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6)
        )
        self.url_entry = self._entry(source_body, placeholder="https://youtube.com/watch?v=…")
        self.url_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self._button(source_body, "Paste", self.paste_url, kind="secondary", width=80, height=32).grid(
            row=1, column=1, sticky="e"
        )

        self.playlist_var = ctk.BooleanVar()
        ctk.CTkCheckBox(
            source_body, text="Download entire playlist", variable=self.playlist_var,
            font=ctk.CTkFont(family=FONT, size=12), text_color=COLORS["text_secondary"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            border_color=COLORS["border_strong"], checkmark_color="#FFFFFF",
            corner_radius=RADIUS_INPUT,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))

        # Activity log (built directly rather than via _groupbox, since its
        # header row needs an extra "Clear" button alongside the caption)
        log_frame = ctk.CTkFrame(
            content, fg_color=COLORS["bg_surface"], corner_radius=RADIUS_PANEL,
            border_width=1, border_color=COLORS["border"],
        )
        log_frame.grid(row=1, column=0, sticky="nsew")

        header_row = ctk.CTkFrame(log_frame, fg_color="transparent")
        header_row.pack(fill="x", padx=PAD_GROUP, pady=(10, 6))
        header_row.grid_columnconfigure(0, weight=1)
        cap = self._label(header_row, "ACTIVITY LOG", size=10, weight="bold", color=COLORS["text_muted"])
        cap.grid(row=0, column=0, sticky="w")
        self._button(header_row, "Clear", self.clear_log, kind="ghost", width=60, height=24).grid(
            row=0, column=1, sticky="e"
        )
        sep = ctk.CTkFrame(log_frame, height=1, fg_color=COLORS["border"])
        sep.pack(fill="x", padx=PAD_GROUP)

        self.log_text = ctk.CTkTextbox(
            log_frame, corner_radius=RADIUS_INPUT, wrap="word",
            font=ctk.CTkFont(family=MONO, size=12),
            fg_color=COLORS["log_bg"], border_width=1, border_color=COLORS["log_border"],
            text_color=COLORS["text_secondary"], activate_scrollbars=True,
        )
        self.log_text.pack(fill="both", expand=True, padx=PAD_GROUP, pady=(8, PAD_GROUP))
        self._configure_log_tags()

    # ------------------------------------------------------------------
    def _build_action_bar(self):
        bar = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        bar.grid(row=2, column=0, sticky="ew", padx=PAD_OUTER, pady=(0, GAP))
        bar.grid_columnconfigure(0, weight=1)

        self.download_btn = self._button(
            bar, "Download Audio", self.start_download, kind="primary", height=38
        )
        self.download_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self._button(bar, "Open Folder", self.open_folder, kind="secondary", height=38, width=130).grid(
            row=0, column=1, sticky="e"
        )

    def _build_status_bar(self):
        bar = ctk.CTkFrame(
            self.root, fg_color=COLORS["bg_statusbar"], corner_radius=0, height=26,
        )
        bar.grid(row=3, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)

        rule = ctk.CTkFrame(self.root, height=1, fg_color=COLORS["border"], corner_radius=0)
        rule.grid(row=3, column=0, sticky="new")

        self._label(
            bar, "Audio Downloader  ·  by mintdangw", size=10, color=COLORS["text_muted"]
        ).grid(row=0, column=0, sticky="w", padx=PAD_OUTER)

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
        as_playlist = self.playlist_var.get()
        mode = self.current_mode

        bitrate = int(self.quality_combo.get())
        video_height: Optional[int] = None
        if mode == "video":
            res = self.video_quality_combo.get()
            if res != "Best available":
                video_height = int(res.rstrip("p"))

        if not url:
            self.log("Please enter a YouTube URL first.", "error")
            return

        if self.worker and self.worker.is_alive():
            self.log("A download is already in progress — please wait.", "error")
            return

        busy_text = "Downloading…"
        self.download_btn.configure(state="disabled", text=busy_text)
        self.set_status("Downloading…", "accent")
        self.set_progress(0)

        self.log("Starting download…", "accent")
        self.log(f"URL: {url}", "info")
        self.log(f"Output: {output_dir}", "info")
        if mode == "video":
            self.log(
                f"Mode: Video (MP4)  ·  Resolution: {self.video_quality_combo.get()}"
                f"  ·  Playlist: {'Yes' if as_playlist else 'No'}",
                "info",
            )
        else:
            self.log(
                f"Mode: Audio (MP3)  ·  Quality: {bitrate} kbps"
                f"  ·  Playlist: {'Yes' if as_playlist else 'No'}",
                "info",
            )

        self.worker = DLWorker(
            url=url,
            save_dir=Path(output_dir),
            bitrate_kbps=bitrate,
            as_playlist=as_playlist,
            log_callback=self.log,
            progress_callback=self.set_progress,
            ffmpeg_dir=self.ffmpeg_dir,
            mode=mode,
            video_height=video_height,
        )
        self.worker.start()
        self.monitor_download()

    def monitor_download(self):
        if self.worker and self.worker.is_alive():
            self.root.after(400, self.monitor_download)
        else:
            idle_text = "Download Video" if self.current_mode == "video" else "Download Audio"
            self.download_btn.configure(state="normal", text=idle_text)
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

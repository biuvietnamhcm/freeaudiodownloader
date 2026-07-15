from __future__ import annotations

import os
import sys
import threading
import queue
import shutil
import platform
import tempfile
import zipfile
import time
import tkinter as tk
from pathlib import Path
from typing import Dict, Any, Optional
import math

try:
    import customtkinter as ctk
except ImportError:
    print("Installing required packages...")
    os.system("pip install customtkinter")
    import customtkinter as ctk

import requests
import yt_dlp

# Configure CustomTkinter appearance
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ---------------------------
# Utilities (from original)
# ---------------------------
APP_DIR = Path(getattr(sys, '_MEIPASS', Path.cwd()))
BUNDLE_FFMPEG_BIN = APP_DIR / 'ffmpeg' / 'bin'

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

def ensure_ffmpeg_windows(dest_root: Path) -> Optional[Path]:
    """Ensure ffmpeg/ffprobe exist. If not, download a known-good static build on Windows."""
    if shutil.which('ffmpeg') and shutil.which('ffprobe'):
        return None

    dest_bin = dest_root / 'bin'
    ffmpeg_exe = dest_bin / 'ffmpeg.exe'
    ffprobe_exe = dest_bin / 'ffprobe.exe'
    if ffmpeg_exe.exists() and ffprobe_exe.exists():
        return dest_root / 'bin'

    dest_bin.mkdir(parents=True, exist_ok=True)

    url = 'https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip'
    
    try:
        with tempfile.TemporaryDirectory() as tmpd:
            tmp_zip = Path(tmpd) / 'ffmpeg.zip'
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(tmp_zip, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        if chunk:
                            f.write(chunk)

            with zipfile.ZipFile(tmp_zip) as z:
                z.extractall(tmpd)

            root = next((Path(tmpd) / p for p in os.listdir(tmpd) if str(p).lower().startswith('ffmpeg')), None)
            if not root:
                raise RuntimeError('ffmpeg archive extracted but content not found.')
            src_bin = root / 'bin'
            if not src_bin.exists():
                src_bin = root

            shutil.copy2(src_bin / 'ffmpeg.exe', ffmpeg_exe)
            shutil.copy2(src_bin / 'ffprobe.exe', ffprobe_exe)
            return dest_root / 'bin'
    except Exception as e:
        print(f"ffmpeg download attempt failed: {e}")
        raise RuntimeError('Unable to auto-download ffmpeg. Install it and restart the app.')

# ---------------------------
# Download Worker (from original)
# ---------------------------
class DLWorker(threading.Thread):
    def __init__(self, url: str, save_dir: Path, bitrate_kbps: int, as_playlist: bool, log_callback, ffmpeg_dir: Optional[Path]):
        super().__init__(daemon=True)
        self.url = url.strip()
        self.save_dir = save_dir
        self.bitrate = bitrate_kbps
        self.as_playlist = as_playlist
        self.log_callback = log_callback
        self.ffmpeg_dir = ffmpeg_dir

    def _log(self, msg: str) -> None:
        self.log_callback(msg)

    def run(self) -> None:
        self.save_dir.mkdir(parents=True, exist_ok=True)

        def hook(d: Dict[str, Any]):
            status = d.get('status')
            if status == 'downloading':
                downloaded = d.get('downloaded_bytes')
                total = d.get('total_bytes') or d.get('total_bytes_estimate')
                speed = d.get('speed')
                eta = d.get('eta')
                pct = f"{(downloaded/total*100):.1f}%" if downloaded and total else "?%"
                line = f"Downloading {pct} | {human_bytes(downloaded)} / {human_bytes(total)} | {human_bytes(speed)}/s | ETA {eta or '?'}s"
                self._log(line)
            elif status == 'finished':
                self._log('Download finished. Converting to MP3...')

        ydl_opts: Dict[str, Any] = {
            'format': 'bestaudio/best',
            'outtmpl': str(self.save_dir / '%(title)s.%(ext)s'),
            'noplaylist': not self.as_playlist,
            'ignoreerrors': True,
            'progress_hooks': [hook],
            'concurrent_fragment_downloads': 5,
            'retries': 10,
            'fragment_retries': 10,
            'restrictfilenames': True,
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': str(self.bitrate)
            }],
            'extractor_args': {'youtube': {'player_client': 'android'}},
            'postprocessor_args': ['-vn'],
            'final_ext': 'mp3'
        }
        if self.ffmpeg_dir:
            ydl_opts['ffmpeg_location'] = str(self.ffmpeg_dir)

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([self.url])
            self._log('✅ Download completed successfully!')
        except Exception as e:
            self._log(f'❌ Error: {e}')

# ---------------------------
# Sony-inspired Intro Animation with System Initialization
# ---------------------------
class IntroAnimation:
    def __init__(self, parent, callback):
        self.parent = parent
        self.callback = callback
        self.intro_window = None
        self.status_label = None
        
    def show_intro(self):
        # Create intro window
        self.intro_window = ctk.CTkToplevel()
        self.intro_window.title("")
        self.intro_window.iconbitmap(str(APP_DIR / "logo.ico"))
        self.intro_window.geometry("800x600")
        self.intro_window.configure(fg_color="#000000")
        self.intro_window.resizable(False, False)
        
        # Center the window
        self.intro_window.update_idletasks()
        x = (self.intro_window.winfo_screenwidth() // 2) - (800 // 2)
        y = (self.intro_window.winfo_screenheight() // 2) - (600 // 2)
        self.intro_window.geometry(f"800x600+{x}+{y}")
        
        # Remove window decorations for cinematic effect
        self.intro_window.overrideredirect(True)
        
        # Create main frame
        main_frame = ctk.CTkFrame(self.intro_window, fg_color="#000000", corner_radius=0)
        main_frame.pack(fill="both", expand=True)
        
        # Sony-style logo text
        self.logo_label = ctk.CTkLabel(
            main_frame,
            text="YTB AUDIO DOWNLOADER",
            font=ctk.CTkFont(family="Arial", size=48, weight="bold"),
            text_color="#FFFFFF"
        )
        self.logo_label.place(relx=0.5, rely=0.4, anchor="center")
        
        self.brand_label = ctk.CTkLabel(
            main_frame,
            text="by mintdangw",
            font=ctk.CTkFont(family="Arial", size=16, weight="normal"),
            text_color="#888888"
        )
        self.brand_label.place(relx=0.5, rely=0.52, anchor="center")
        
        self.status_label = ctk.CTkLabel(
            main_frame,
            text="System Initializing...",
            font=ctk.CTkFont(family="Arial", size=14, weight="normal"),
            text_color="#00ff00"
        )
        self.status_label.place(relx=0.5, rely=0.7, anchor="center")
        
        # Initially hide the text
        self.logo_label.configure(text_color="#000000")
        self.brand_label.configure(text_color="#000000")
        self.status_label.configure(text_color="#000000")
        
        # Start animation sequence
        self.animate_intro()
        
    def animate_intro(self):
        # Phase 1: Fade in text
        self.fade_in_text()
        
    def fade_in_text(self):
        steps = 30
        for i in range(steps + 1):
            alpha = i / steps
            logo_color_value = int(255 * alpha)
            logo_color = f"#{logo_color_value:02x}{logo_color_value:02x}{logo_color_value:02x}"
            
            brand_color_value = int(136 * alpha)  # 136 is the gray value for #888888
            brand_color = f"#{brand_color_value:02x}{brand_color_value:02x}{brand_color_value:02x}"
            
            self.intro_window.after(i * 50, lambda lc=logo_color, bc=brand_color: (
                self.logo_label.configure(text_color=lc),
                self.brand_label.configure(text_color=bc)
            ))
        
        # After fade in, start system initialization
        self.intro_window.after(1500, self.start_system_init)
        
    def start_system_init(self):
        self.status_label.configure(text_color="#00ff00")
        
        # Simulate system checks
        init_steps = [
            "Checking system requirements...",
            "Verifying FFmpeg installation...",
            "Loading audio codecs...",
            "Initializing download engine...",
            "System ready!"
        ]
        
        def show_step(step_index):
            if step_index < len(init_steps):
                self.status_label.configure(text=init_steps[step_index])
                if step_index == len(init_steps) - 1:
                    # Last step - show "Initialized" and proceed
                    self.intro_window.after(1000, lambda: self.status_label.configure(text="Initialized"))
                    self.intro_window.after(2000, self.add_glow_effect)
                else:
                    self.intro_window.after(800, lambda: show_step(step_index + 1))
        
        show_step(0)
        
    def add_glow_effect(self):
        # Create glow effect with multiple labels
        glow_colors = ["#333333", "#666666", "#999999", "#CCCCCC"]
        
        for i, color in enumerate(glow_colors):
            glow_label = ctk.CTkLabel(
                self.intro_window,
                text="YTB AUDIO DOWNLOADER",
                font=ctk.CTkFont(family="Arial", size=48 + i*2, weight="bold"),
                text_color=color
            )
            glow_label.place(relx=0.5, rely=0.4, anchor="center")
            glow_label.lower()  # Put behind main text
        
        # Pulse effect
        self.pulse_effect()
        
    def pulse_effect(self):
        def pulse():
            for scale in [1.0, 1.05, 1.1, 1.05, 1.0]:
                font_size = int(48 * scale)
                self.intro_window.after(
                    100, 
                    lambda s=font_size: self.logo_label.configure(
                        font=ctk.CTkFont(family="Arial", size=s, weight="bold")
                    )
                )
        
        pulse()
        
        # End intro after pulse
        self.intro_window.after(2000, self.end_intro)
        
    def end_intro(self):
        # Fade out
        steps = 20
        for i in range(steps + 1):
            alpha = 1 - (i / steps)
            color_value = int(255 * alpha)
            color = f"#{color_value:02x}{color_value:02x}{color_value:02x}"
            
            self.intro_window.after(i * 30, lambda c=color: (
                self.logo_label.configure(text_color=c),
                self.brand_label.configure(text_color=c),
                self.status_label.configure(text_color=c)
            ))
        
        # Close intro and show main app
        self.intro_window.after(1000, self.close_intro)
        
    def close_intro(self):
        self.intro_window.destroy()
        self.callback()

# ---------------------------
# Professional Main Application
# ---------------------------
class YTBAudioDownloaderPro:
    def __init__(self):
        self.root = ctk.CTk()
        self.root.title("mintdangw ytb audio downloader | v1.0 25/08/25")
        self.root.geometry("900x700")
        self.root.iconbitmap(str(APP_DIR / "logo.ico"))
        self.root.configure(fg_color="#1a1a1a")
        
        # Hide main window initially
        self.root.withdraw()
        
        # Initialize variables
        self.worker = None
        self.ffmpeg_dir = None
        
        # Setup ffmpeg
        self.setup_ffmpeg()
        
        # Show intro animation first
        intro = IntroAnimation(self.root, self.show_main_app)
        intro.show_intro()
        
    def setup_ffmpeg(self):
        try:
            if platform.system() == 'Windows':
                bundle = BUNDLE_FFMPEG_BIN
            # Prefer the bundled binaries
                if (bundle / 'ffmpeg.exe').exists() and (bundle / 'ffprobe.exe').exists():
                    self.ffmpeg_dir = bundle
                    print(f'Using bundled ffmpeg at: {bundle}')
                    return
            # Fallback: system PATH
                if shutil.which('ffmpeg') and shutil.which('ffprobe'):
                    self.ffmpeg_dir = None
                    print('Using system ffmpeg from PATH')
                    return
            # Final: clear message, no download
                raise RuntimeError('FFmpeg not found. Please include ffmpeg/bin in the app folder.')
            else:
                # macOS/Linux – rely on system ffmpeg
                if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
                    print('ffmpeg not found on PATH. Please install ffmpeg via your package manager.')
        except Exception as e:
            print(f'ffmpeg setup failed: {e}')
    
    def show_main_app(self):
        # Show and setup main window
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        
        # Center the window
        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth() // 2) - (900 // 2)
        y = (self.root.winfo_screenheight() // 2) - (700 // 2)
        self.root.geometry(f"900x700+{x}+{y}")
        
        self.create_widgets()
        
    def create_widgets(self):
        # Main container with padding
        main_frame = ctk.CTkFrame(self.root, fg_color="#2b2b2b", corner_radius=15)
        main_frame.pack(fill="both", expand=True, padx=20, pady=20)
        
        # Header with Sony-style branding
        header_frame = ctk.CTkFrame(main_frame, fg_color="#1f1f1f", height=80, corner_radius=10)
        header_frame.pack(fill="x", padx=20, pady=(20, 10))
        header_frame.pack_propagate(False)
        
        title_label = ctk.CTkLabel(
            header_frame,
            text="YTB AUDIO DOWNLOADER by mintdangw",
            font=ctk.CTkFont(family="Arial", size=24, weight="bold"),
            text_color="#ffffff"
        )
        title_label.pack(expand=True)
        
        # Input section
        input_frame = ctk.CTkFrame(main_frame, fg_color="#333333", corner_radius=10)
        input_frame.pack(fill="x", padx=20, pady=10)
        
        # URL input
        url_label = ctk.CTkLabel(input_frame, text="YouTube URL or Playlist:", 
                                font=ctk.CTkFont(size=14, weight="bold"))
        url_label.pack(anchor="w", padx=20, pady=(20, 5))
        
        url_input_frame = ctk.CTkFrame(input_frame, fg_color="transparent")
        url_input_frame.pack(fill="x", padx=20, pady=(0, 10))
        
        self.url_entry = ctk.CTkEntry(
            url_input_frame,
            placeholder_text="Paste YouTube URL here...",
            height=40,
            font=ctk.CTkFont(size=12),
            corner_radius=5  # Reduced corner radius for more rectangular look
        )
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        
        paste_btn = ctk.CTkButton(
            url_input_frame,
            text="Paste",
            width=80,
            height=40,
            command=self.paste_url,
            corner_radius=5,  # More rectangular
            fg_color="#0078d4",
            hover_color="#1e88e5",  # Enhanced hover color
            font=ctk.CTkFont(size=12, weight="bold")
        )
        paste_btn.pack(side="right")
        
        # Bind hover events for enhanced effects
        def on_paste_enter(event):
            paste_btn.configure(fg_color="#1e88e5", cursor="hand2")
        
        def on_paste_leave(event):
            paste_btn.configure(fg_color="#0078d4", cursor="")
        
        paste_btn.bind("<Enter>", on_paste_enter)
        paste_btn.bind("<Leave>", on_paste_leave)

        # Options section
        options_frame = ctk.CTkFrame(input_frame, fg_color="transparent")
        options_frame.pack(fill="x", padx=20, pady=(0, 20))
        
        # Playlist checkbox
        self.playlist_var = ctk.BooleanVar()
        playlist_check = ctk.CTkCheckBox(
            options_frame,
            text="Treat as playlist (download all)",
            variable=self.playlist_var,
            font=ctk.CTkFont(size=12)
        )
        playlist_check.pack(anchor="w", pady=(0, 10))
        
        # Quality and output directory
        quality_output_frame = ctk.CTkFrame(options_frame, fg_color="transparent")
        quality_output_frame.pack(fill="x")
        
        # Quality selection
        quality_frame = ctk.CTkFrame(quality_output_frame, fg_color="transparent")
        quality_frame.pack(side="left", fill="x", expand=True, padx=(0, 10))
        
        quality_label = ctk.CTkLabel(quality_frame, text="MP3 Bitrate (kbps):", 
                                   font=ctk.CTkFont(size=12, weight="bold"))
        quality_label.pack(anchor="w")
        
        self.quality_combo = ctk.CTkComboBox(
            quality_frame,
            values=['128', '160', '192', '256', '320'],
            width=120,
            height=35,
            corner_radius=8
        )
        self.quality_combo.set('192')
        self.quality_combo.pack(anchor="w", pady=(5, 0))
        
        # Output directory
        output_frame = ctk.CTkFrame(quality_output_frame, fg_color="transparent")
        output_frame.pack(side="right", fill="x", expand=True)
        
        output_label = ctk.CTkLabel(output_frame, text="Save to folder:", 
                                  font=ctk.CTkFont(size=12, weight="bold"))
        output_label.pack(anchor="w")
        
        output_input_frame = ctk.CTkFrame(output_frame, fg_color="transparent")
        output_input_frame.pack(fill="x", pady=(5, 0))
        
        self.output_entry = ctk.CTkEntry(
            output_input_frame,
            placeholder_text="Select output folder...",
            height=35,
            corner_radius=5  # More rectangular
        )
        self.output_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        
        browse_btn = ctk.CTkButton(
            output_input_frame,
            text="Browse",
            width=80,
            height=35,
            command=self.browse_folder,
            corner_radius=5,  # More rectangular
            fg_color="#28a745",
            hover_color="#34ce57",  # Enhanced hover color
            font=ctk.CTkFont(size=12, weight="bold")
        )
        browse_btn.pack(side="right")
        
        # Bind hover events
        def on_browse_enter(event):
            browse_btn.configure(fg_color="#34ce57", cursor="hand2")
        
        def on_browse_leave(event):
            browse_btn.configure(fg_color="#28a745", cursor="")
        
        browse_btn.bind("<Enter>", on_browse_enter)
        browse_btn.bind("<Leave>", on_browse_leave)
        
        # Action buttons
        button_frame = ctk.CTkFrame(main_frame, fg_color="#333333", corner_radius=10)
        button_frame.pack(fill="x", padx=20, pady=10)
        
        buttons_container = ctk.CTkFrame(button_frame, fg_color="transparent")
        buttons_container.pack(pady=20)
        
        self.download_btn = ctk.CTkButton(
            buttons_container,
            text="🎵 Download Audio",
            width=150,
            height=45,
            command=self.start_download,
            corner_radius=5,  # More rectangular
            fg_color="#dc3545",
            hover_color="#e74c3c",  # Enhanced hover color
            font=ctk.CTkFont(size=14, weight="bold")
        )
        self.download_btn.pack(side="left", padx=(0, 10))
        
        # Bind hover events for download button
        def on_download_enter(event):
            if self.download_btn.cget("state") == "normal":
                self.download_btn.configure(fg_color="#e74c3c", cursor="hand2")
        
        def on_download_leave(event):
            if self.download_btn.cget("state") == "normal":
                self.download_btn.configure(fg_color="#dc3545", cursor="")
        
        self.download_btn.bind("<Enter>", on_download_enter)
        self.download_btn.bind("<Leave>", on_download_leave)
        
        open_folder_btn = ctk.CTkButton(
            buttons_container,
            text="📁 Open Folder",
            width=120,
            height=45,
            command=self.open_folder,
            corner_radius=5,  # More rectangular
            fg_color="#6c757d",
            hover_color="#7c848b",  # Enhanced hover color
            font=ctk.CTkFont(size=14, weight="bold")
        )
        open_folder_btn.pack(side="left", padx=(0, 10))
        
        # Bind hover events
        def on_folder_enter(event):
            open_folder_btn.configure(fg_color="#7c848b", cursor="hand2")
        
        def on_folder_leave(event):
            open_folder_btn.configure(fg_color="#6c757d", cursor="")
        
        open_folder_btn.bind("<Enter>", on_folder_enter)
        open_folder_btn.bind("<Leave>", on_folder_leave)
        
        exit_btn = ctk.CTkButton(
            buttons_container,
            text="❌ Exit",
            width=100,
            height=45,
            command=self.root.quit,
            corner_radius=5,  # More rectangular
            fg_color="#6c757d",
            hover_color="#7c848b",  # Enhanced hover color
            font=ctk.CTkFont(size=14, weight="bold")
        )
        exit_btn.pack(side="left")
        
        # Bind hover events
        def on_exit_enter(event):
            exit_btn.configure(fg_color="#7c848b", cursor="hand2")
        
        def on_exit_leave(event):
            exit_btn.configure(fg_color="#6c757d", cursor="")
        
        exit_btn.bind("<Enter>", on_exit_enter)
        exit_btn.bind("<Leave>", on_exit_leave)

        # Log section
        log_frame = ctk.CTkFrame(main_frame, fg_color="#333333", corner_radius=10)
        log_frame.pack(fill="both", expand=True, padx=20, pady=(10, 20))
        
        log_label = ctk.CTkLabel(log_frame, text="Download Log:", 
                               font=ctk.CTkFont(size=14, weight="bold"))
        log_label.pack(anchor="w", padx=20, pady=(20, 10))
        
        self.log_text = ctk.CTkTextbox(
            log_frame,
            height=200,
            corner_radius=8,
            font=ctk.CTkFont(family="Consolas", size=11),
            fg_color="#1a1a1a",
            text_color="#00ff00"
        )
        self.log_text.pack(fill="both", expand=True, padx=20, pady=(0, 20))
        
        # Initial log message
        self.log_message("System Initialized.")
        
    def paste_url(self):
        try:
            clipboard_content = self.root.clipboard_get()
            self.url_entry.delete(0, 'end')
            self.url_entry.insert(0, clipboard_content)
            self.log_message("📋 URL pasted from clipboard")
        except:
            self.log_message("❌ Failed to paste from clipboard")
    
    def browse_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory()
        if folder:
            self.output_entry.delete(0, 'end')
            self.output_entry.insert(0, folder)
            self.log_message(f"📁 Output folder selected: {folder}")
    
    def open_folder(self):
        path = self.output_entry.get() or str(Path.cwd())
        if path and Path(path).exists():
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                os.system(f"open '{path}'")
            else:
                os.system(f"xdg-open '{path}'")
            self.log_message(f"📂 Opened folder: {path}")
        else:
            self.log_message("❌ Invalid folder path")
    
    def log_message(self, message):
        timestamp = time.strftime("%H:%M:%S")
        formatted_message = f"[{timestamp}] {message}\n"
        self.log_text.insert("end", formatted_message)
        self.log_text.see("end")
        self.root.update_idletasks()
    
    def start_download(self):
        url = self.url_entry.get().strip()
        output_dir = self.output_entry.get() or str(Path.cwd())
        bitrate = int(self.quality_combo.get())
        as_playlist = self.playlist_var.get()
        
        if not url:
            self.log_message("❌ Please enter a YouTube URL")
            return
        
        if self.worker and self.worker.is_alive():
            self.log_message("⚠️ Download already in progress. Please wait...")
            return
        
        # Disable download button during download
        self.download_btn.configure(state="disabled", text="⏳ Downloading...")
        
        self.log_message("🎯 Starting download...")
        self.log_message(f"🔗 URL: {url}")
        self.log_message(f"📁 Output: {output_dir}")
        self.log_message(f"🎵 Quality: {bitrate} kbps")
        self.log_message(f"📋 Playlist mode: {'Yes' if as_playlist else 'No'}")
        
        # Start download worker
        self.worker = DLWorker(
            url=url,
            save_dir=Path(output_dir),
            bitrate_kbps=bitrate,
            as_playlist=as_playlist,
            log_callback=self.log_message,
            ffmpeg_dir=self.ffmpeg_dir
        )
        self.worker.start()
        
        # Monitor worker completion
        self.monitor_download()
    
    def monitor_download(self):
        if self.worker and self.worker.is_alive():
            # Check again in 1 second
            self.root.after(1000, self.monitor_download)
        else:
            # Download finished, re-enable button
            self.download_btn.configure(state="normal", text="🎵 Download Audio")
            self.log_message("✨ Ready for next download!")
    
    def run(self):
        self.root.mainloop()

# ---------------------------
# Main Entry Point
# ---------------------------
if __name__ == "__main__":
    app = YTBAudioDownloaderPro()
    app.run()

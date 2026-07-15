from cx_Freeze import setup, Executable

setup(
    name="YTB Audio Downloader",
    version="1.0",
    description="Download audio from YTB",
    executables=[Executable("main.py")],
)
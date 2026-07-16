# ==============================================================================
# YTB Audio Downloader — Build System
#
#   make build              Build the packaged app for the current OS
#   make build TARGET=msi   Force a Windows MSI build   (must run on Windows)
#   make build TARGET=linux Force a Linux app/AppImage build (must run on Linux)
#
# Run `make help` for the full target list.
# ==============================================================================

APP_NAME   := YTB-Audio-Downloader
SPEC_FILE  := YTB-Audio-Downloader.spec
DIST_DIR   := dist
BUILD_DIR  := build
FFMPEG_DIR := internal/ffmpeg/bin

PYTHON   ?= python3
VENV_DIR := .venv

# --- Detect the host OS (override the *build* target with TARGET=...) -------
ifeq ($(OS),Windows_NT)
	HOST_OS := windows
	PYTHON  := python
	VENV_PY := $(VENV_DIR)/Scripts/python.exe
else
	UNAME_S := $(shell uname -s)
	ifeq ($(UNAME_S),Linux)
		HOST_OS := linux
	else ifeq ($(UNAME_S),Darwin)
		HOST_OS := macos
	else
		HOST_OS := unknown
	endif
	VENV_PY := $(VENV_DIR)/bin/python
endif

# TARGET selects what `make build`/`make fetch-ffmpeg` produce.
# Defaults to the host OS, but can be overridden, e.g. `make fetch-ffmpeg TARGET=windows`.
TARGET ?= $(HOST_OS)

.DEFAULT_GOAL := help

.PHONY: help deps run fetch-ffmpeg exe msi linux-app appimage build package clean distclean

help: ## Show this help message
	@echo "YTB Audio Downloader -- build targets  (detected host OS: $(HOST_OS))"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Override the packaged target with TARGET=windows or TARGET=linux, e.g.:"
	@echo "    make build TARGET=linux"

# Builds an isolated virtualenv so `make` never fights your system Python
# (and never trips PEP 668 "externally managed environment" errors).
$(VENV_PY):
	$(PYTHON) -m venv $(VENV_DIR)

deps: $(VENV_PY) ## Install Python dependencies (into an isolated .venv) needed to run/build the app
	$(VENV_PY) -m pip install --upgrade pip
	$(VENV_PY) -m pip install -r requirements.txt
	$(VENV_PY) -m pip install pyinstaller

run: deps ## Run the app directly from source (no packaging)
	$(VENV_PY) main.py

fetch-ffmpeg: deps ## Download a static ffmpeg build so it ships bundled inside the packaged app
	@mkdir -p $(FFMPEG_DIR)
ifeq ($(TARGET),windows)
	$(VENV_PY) tools/fetch_ffmpeg.py windows "$(FFMPEG_DIR)"
else ifeq ($(TARGET),linux)
	$(VENV_PY) tools/fetch_ffmpeg.py linux "$(FFMPEG_DIR)"
else
	@echo "No automated ffmpeg fetch for TARGET=$(TARGET) -- the app will download it on first run instead."
endif

exe: deps fetch-ffmpeg ## Build the PyInstaller onedir bundle (dist/$(APP_NAME)/)
	$(VENV_PY) -m PyInstaller --noconfirm --clean $(SPEC_FILE)

msi: ## Build the Windows .msi installer (must run on Windows, needs dotnet + WiX)
ifneq ($(HOST_OS),windows)
	$(error make msi must run on Windows (found host OS "$(HOST_OS)"). Use `make linux-app`, or run this target in Windows CI)
endif
	@command -v dotnet >/dev/null 2>&1 || (echo "dotnet SDK not found -- install it from https://dotnet.microsoft.com/download" && exit 1)
	$(MAKE) exe TARGET=windows
	dotnet build Installer.wixproj -c Release
	@echo ""
	@echo "MSI built -- look under bin/x64/Release/ for $(APP_NAME).msi"

linux-app: ## Build a portable Linux app (dist/$(APP_NAME)/ + a .tar.gz), plus an AppImage if appimagetool is available
ifneq ($(HOST_OS),linux)
	$(error make linux-app must run on Linux (found host OS "$(HOST_OS)"). Use `make msi`, or run this target in Linux CI)
endif
	$(MAKE) exe TARGET=linux
	@mkdir -p $(DIST_DIR)
	tar -C $(DIST_DIR) -czf $(DIST_DIR)/$(APP_NAME)-linux-x86_64.tar.gz $(APP_NAME)
	@echo "Portable build ready: $(DIST_DIR)/$(APP_NAME)-linux-x86_64.tar.gz"
	@if command -v appimagetool >/dev/null 2>&1; then \
		$(MAKE) appimage ; \
	else \
		echo "(appimagetool not found in PATH -- skipping .AppImage; the tar.gz above is fully usable on its own)" ; \
	fi

appimage: ## Package the Linux build as a self-contained .AppImage (requires appimagetool in PATH)
	@command -v appimagetool >/dev/null 2>&1 || (echo "appimagetool not found in PATH -- see https://github.com/AppImage/appimagetool" && exit 1)
	rm -rf $(BUILD_DIR)/AppDir
	mkdir -p $(BUILD_DIR)/AppDir/usr/bin
	cp -r $(DIST_DIR)/$(APP_NAME)/* $(BUILD_DIR)/AppDir/usr/bin/
	cp packaging/AppRun $(BUILD_DIR)/AppDir/AppRun
	chmod +x $(BUILD_DIR)/AppDir/AppRun
	cp packaging/$(APP_NAME).desktop $(BUILD_DIR)/AppDir/
	@$(VENV_PY) -c "from PIL import Image; Image.open('logo.ico').save('$(BUILD_DIR)/AppDir/$(APP_NAME).png')" \
		2>/dev/null || echo "(Pillow unavailable -- AppImage will use a default icon)"
	appimagetool $(BUILD_DIR)/AppDir $(DIST_DIR)/$(APP_NAME)-x86_64.AppImage
	@echo "AppImage ready: $(DIST_DIR)/$(APP_NAME)-x86_64.AppImage"

build: ## Build the packaged app for TARGET (default: host OS -- msi on Windows, app/AppImage on Linux)
ifeq ($(TARGET),windows)
	$(MAKE) msi
else ifeq ($(TARGET),linux)
	$(MAKE) linux-app
else
	$(error Unsupported TARGET "$(TARGET)". Use TARGET=windows or TARGET=linux)
endif

package: build ## Alias for `build`

clean: ## Remove build artifacts (dist/, build/, PyInstaller and WiX outputs, downloaded ffmpeg)
	rm -rf $(DIST_DIR) $(BUILD_DIR) obj bin internal
	find . -name "__pycache__" -type d -prune -exec rm -rf {} +

distclean: clean ## clean + also remove the .venv (forces a fresh dependency install next time)
	rm -rf $(VENV_DIR)

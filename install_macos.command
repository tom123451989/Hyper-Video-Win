#!/usr/bin/env bash
# ==============================================================================
# Hyper Set Tools v2.0.0 - Universal macOS Installer (.app + Homebrew + FFmpeg)
# Developed by Chotu TPP
# Works on Apple Silicon (arm64) & Intel (x86_64) macOS.
# Installs: Hyper Set Tools.app, FFmpeg/FFprobe, Python 3 venv, PySide6, psutil,
# pytest, bundled Source Code, HTML User Guide, CLI command, & Uninstaller.
# ==============================================================================

set -euo pipefail

APP_NAME="Hyper Set Tools"
APP_BUNDLE_NAME="Hyper Set Tools.app"
VERSION="2.1.0"
AUTHOR="Chotu TPP"

AUTO_YES=0
CREATE_DESKTOP=1
DO_UNINSTALL=0
INSTALL_BASE=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        -y|--yes)        AUTO_YES=1; shift ;;
        --system)        INSTALL_BASE="/Applications"; shift ;;
        --user)          INSTALL_BASE="${HOME}/Applications"; shift ;;
        --no-desktop)    CREATE_DESKTOP=0; shift ;;
        --uninstall)     DO_UNINSTALL=1; shift ;;
        -h|--help)
            cat <<EOF
Hyper Set Tools v${VERSION} - macOS Installer (By ${AUTHOR})

Usage: ./install_macos.command [OPTIONS]
  -y, --yes         Non-interactive installation
      --system      Install into /Applications (default if writable or sudo)
      --user        Install into ~/Applications
      --no-desktop  Skip Desktop shortcut alias
      --uninstall   Uninstall Hyper Set Tools cleanly
  -h, --help        Show this help message
EOF
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -z "$INSTALL_BASE" ]]; then
    if [[ -w "/Applications" ]]; then
        INSTALL_BASE="/Applications"
    else
        INSTALL_BASE="${HOME}/Applications"
    fi
fi

APP_DEST="${INSTALL_BASE}/${APP_BUNDLE_NAME}"
MAC_DB_PATH="${HOME}/Library/Application Support/HyperVideoWin/hyper_video.db"
LEGACY_DB_PATH="${HOME}/HyperVideoWin/hyper_video.db"

log_info() { printf "\033[1;34m[INFO]\033[0m %s\n" "$*"; }
log_ok()   { printf "\033[1;32m[OK]\033[0m   %s\n" "$*"; }
log_warn() { printf "\033[1;33m[WARN]\033[0m %s\n" "$*"; }
log_err()  { printf "\033[1;31m[ERR]\033[0m  %s\n" "$*" >&2; }

# Ensure Homebrew paths are visible even if shell profile wasn't sourced
export PATH="/opt/homebrew/bin:/usr/local/bin:${PATH}"

do_uninstall() {
    echo "============================================================"
    echo "  ${APP_NAME} - macOS Uninstaller (By ${AUTHOR})"
    echo "============================================================"
    for candidate in "/Applications/${APP_BUNDLE_NAME}" "${HOME}/Applications/${APP_BUNDLE_NAME}"; do
        if [[ -d "$candidate" ]]; then
            log_info "Removing bundle: $candidate"
            rm -rf "$candidate" || sudo rm -rf "$candidate"
        fi
    done
    rm -f "${HOME}/Desktop/${APP_NAME}" "${HOME}/Desktop/${APP_BUNDLE_NAME}"
    rm -f "${HOME}/.local/bin/hypersettools" "${HOME}/.local/bin/hypervideowin"
    rm -f "/usr/local/bin/hypersettools" "/usr/local/bin/hypervideowin" 2>/dev/null || true

    for db_file in "$MAC_DB_PATH" "$LEGACY_DB_PATH"; do
        if [[ -f "$db_file" ]]; then
            if [[ "$AUTO_YES" -eq 1 ]]; then
                log_ok "Preserved user database: $db_file"
            else
                read -r -p "Delete saved user data & job history at '$db_file'? [y/N]: " ans
                if [[ "$ans" == "y" || "$ans" == "Y" || "$ans" == "yes" ]]; then
                    rm -rf "$(dirname "$db_file")"
                    log_ok "Removed user data directory."
                else
                    log_ok "Retained user database across all 3 apps: $db_file"
                fi
            fi
        fi
    done
    log_ok "${APP_NAME} has been uninstalled."
    exit 0
}

if [[ "$DO_UNINSTALL" -eq 1 ]]; then
    do_uninstall
fi

echo "============================================================"
echo "  ${APP_NAME} v${VERSION} - macOS Installer"
echo "  Includes: HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer"
echo "  Developer: ${AUTHOR}"
echo "============================================================"
echo ""
log_info "Target bundle: ${APP_DEST}"

# 1. Preserve (or optionally reset) existing user data
check_db_choice() {
    local db_file="$1"
    log_ok "Existing user database detected at: ${db_file}"
    if [[ "$AUTO_YES" -eq 1 ]]; then
        log_ok "Unattended mode: All job history, MP4Auto settings & Renamer undo state will be RETAINED."
    else
        echo "  [1] Keep existing user data & database across all 3 apps (Recommended)"
        echo "  [2] Fresh start (Delete existing user database)"
        read -r -p "Choose [1/2] (default 1): " db_choice
        if [[ "$db_choice" == "2" ]]; then
            rm -rf "$(dirname "$db_file")"
            log_warn "Deleted previous user database for a fresh start."
        else
            log_ok "All job history, MP4Auto settings, and Renamer state will be RETAINED."
        fi
    fi
}

if [[ -f "$MAC_DB_PATH" ]]; then
    check_db_choice "$MAC_DB_PATH"
elif [[ -f "$LEGACY_DB_PATH" ]]; then
    check_db_choice "$LEGACY_DB_PATH"
fi

# 2. Ensure Homebrew, Python 3, and FFmpeg
if ! command -v brew >/dev/null 2>&1; then
    log_warn "Homebrew not found. Homebrew provides Python 3 & FFmpeg for macOS."
    install_brew=1
    if [[ "$AUTO_YES" -eq 0 ]]; then
        read -r -p "Install Homebrew now? [Y/n]: " b_ans
        if [[ "$b_ans" == "n" || "$b_ans" == "N" ]]; then
            install_brew=0
        fi
    fi
    if [[ "$install_brew" -eq 1 ]]; then
        log_info "[1/5] Installing Homebrew..."
        NONINTERACTIVE="${AUTO_YES}" /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
        export PATH="/opt/homebrew/bin:/usr/local/bin:${PATH}"
    fi
fi

if command -v brew >/dev/null 2>&1; then
    log_info "[1/5] Checking Python 3 and FFmpeg via Homebrew..."
    if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
        brew install ffmpeg
    else
        log_ok "FFmpeg already available: $(command -v ffmpeg)"
    fi
    if ! command -v python3 >/dev/null 2>&1; then
        brew install python@3.13
    else
        log_ok "Python 3 already available: $(python3 --version)"
    fi
else
    log_info "[1/5] Verifying pre-installed Python 3 & FFmpeg..."
fi

PYTHON_BIN="$(command -v python3 || true)"
if [[ -z "$PYTHON_BIN" ]]; then
    log_err "python3 not found. Please install Python 3.10+ (or Homebrew) and re-run."
    exit 1
fi

# 3. Create macOS .app bundle structure & copy source + docs + resources
log_info "[2/5] Building '${APP_DEST}' bundle with source code & docs..."
mkdir -p "${INSTALL_BASE}"
rm -rf "${APP_DEST}"
mkdir -p \
    "${APP_DEST}/Contents/MacOS" \
    "${APP_DEST}/Contents/Resources/source" \
    "${APP_DEST}/Contents/Resources/docs" \
    "${APP_DEST}/Contents/Resources/resources"

for item in main.py requirements.txt README.md setup_environment.bat HyperVideoWin.spec install_linux.sh install_macos.command core gui tests docs resources linux macos; do
    if [[ -e "${SCRIPT_DIR}/${item}" ]]; then
        cp -R "${SCRIPT_DIR}/${item}" "${APP_DEST}/Contents/Resources/source/"
    fi
done
find "${APP_DEST}/Contents/Resources/source" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

if [[ -d "${SCRIPT_DIR}/docs" ]]; then
    cp -R "${SCRIPT_DIR}/docs/." "${APP_DEST}/Contents/Resources/docs/"
fi
if [[ -d "${SCRIPT_DIR}/resources" ]]; then
    cp -R "${SCRIPT_DIR}/resources/." "${APP_DEST}/Contents/Resources/resources/"
fi

# Copy bundled ffmpeg binaries if shipped alongside installer
if [[ -f "${SCRIPT_DIR}/ffmpeg/ffmpeg" ]]; then
    mkdir -p "${APP_DEST}/Contents/Resources/ffmpeg/bin"
    cp -R "${SCRIPT_DIR}/ffmpeg/." "${APP_DEST}/Contents/Resources/ffmpeg/bin/"
    chmod +x "${APP_DEST}/Contents/Resources/ffmpeg/bin/"* 2>/dev/null || true
fi

# Convert PNG icon to native macOS AppIcon.icns using built-in sips + iconutil
ICON_FILE="icon.png"
if [[ -f "${SCRIPT_DIR}/resources/icon.png" ]] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
    ICONSET_DIR="$(mktemp -d)/AppIcon.iconset"
    mkdir -p "$ICONSET_DIR"
    SRC_PNG="${SCRIPT_DIR}/resources/icon.png"
    sips -z 16 16     "$SRC_PNG" --out "${ICONSET_DIR}/icon_16x16.png"      >/dev/null 2>&1 || true
    sips -z 32 32     "$SRC_PNG" --out "${ICONSET_DIR}/icon_16x16@2x.png"   >/dev/null 2>&1 || true
    sips -z 32 32     "$SRC_PNG" --out "${ICONSET_DIR}/icon_32x32.png"      >/dev/null 2>&1 || true
    sips -z 64 64     "$SRC_PNG" --out "${ICONSET_DIR}/icon_32x32@2x.png"   >/dev/null 2>&1 || true
    sips -z 128 128   "$SRC_PNG" --out "${ICONSET_DIR}/icon_128x128.png"    >/dev/null 2>&1 || true
    sips -z 256 256   "$SRC_PNG" --out "${ICONSET_DIR}/icon_128x128@2x.png" >/dev/null 2>&1 || true
    sips -z 256 256   "$SRC_PNG" --out "${ICONSET_DIR}/icon_256x256.png"    >/dev/null 2>&1 || true
    sips -z 512 512   "$SRC_PNG" --out "${ICONSET_DIR}/icon_256x256@2x.png" >/dev/null 2>&1 || true
    if iconutil -c icns "$ICONSET_DIR" -o "${APP_DEST}/Contents/Resources/AppIcon.icns" 2>/dev/null; then
        ICON_FILE="AppIcon.icns"
    fi
    rm -rf "$(dirname "$ICONSET_DIR")"
fi

cat > "${APP_DEST}/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>Hyper Set Tools</string>
    <key>CFBundleExecutable</key>
    <string>HyperSetTools</string>
    <key>CFBundleIconFile</key>
    <string>${ICON_FILE}</string>
    <key>CFBundleIdentifier</key>
    <string>com.chotutpp.hypersettools</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Hyper Set Tools</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>${VERSION}</string>
    <key>LSMinimumSystemVersion</key>
    <string>12.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOF

# 4. Create isolated venv & install Python deps inside Contents/Resources/venv
log_info "[3/5] Installing PySide6, psutil, pytest into app bundle venv..."
"$PYTHON_BIN" -m venv "${APP_DEST}/Contents/Resources/venv"
"${APP_DEST}/Contents/Resources/venv/bin/python" -m pip install --upgrade pip wheel
if [[ -f "${APP_DEST}/Contents/Resources/source/requirements.txt" ]]; then
    "${APP_DEST}/Contents/Resources/venv/bin/pip" install -r "${APP_DEST}/Contents/Resources/source/requirements.txt"
else
    "${APP_DEST}/Contents/Resources/venv/bin/pip" install PySide6 psutil pytest
fi

# Native macOS app launcher script
cat > "${APP_DEST}/Contents/MacOS/HyperSetTools" <<'EOF'
#!/usr/bin/env bash
CONTENTS_DIR="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="${CONTENTS_DIR}/Resources/ffmpeg/bin:/opt/homebrew/bin:/usr/local/bin:${PATH}"
export QT_MAC_WANTS_LAYER=1
exec "${CONTENTS_DIR}/Resources/venv/bin/python" "${CONTENTS_DIR}/Resources/source/main.py" "$@"
EOF
chmod +x "${APP_DEST}/Contents/MacOS/HyperSetTools"

# Create CLI symlink & optional Desktop shortcut
log_info "[4/5] Creating Terminal launcher, Desktop shortcut & Uninstaller..."
BIN_DIR="${HOME}/.local/bin"
mkdir -p "${BIN_DIR}"
ln -sf "${APP_DEST}/Contents/MacOS/HyperSetTools" "${BIN_DIR}/hypersettools"
ln -sf "${APP_DEST}/Contents/MacOS/HyperSetTools" "${BIN_DIR}/hypervideowin"

if [[ "$CREATE_DESKTOP" -eq 1 && -d "${HOME}/Desktop" ]]; then
    ln -sfn "${APP_DEST}" "${HOME}/Desktop/${APP_BUNDLE_NAME}"
fi

# Create embedded macOS uninstaller
cat > "${APP_DEST}/Contents/Resources/uninstall_macos.command" <<EOF
#!/usr/bin/env bash
set -euo pipefail
echo "============================================================"
echo "  Uninstalling ${APP_NAME} (By ${AUTHOR})"
echo "============================================================"
rm -rf "${APP_DEST}"
rm -f "${HOME}/Desktop/${APP_BUNDLE_NAME}" "${HOME}/Desktop/${APP_NAME}"
rm -f "${BIN_DIR}/hypersettools" "${BIN_DIR}/hypervideowin"
for db in "${MAC_DB_PATH}" "${LEGACY_DB_PATH}"; do
    if [[ -f "\$db" ]]; then
        read -r -p "Delete saved user database & history at '\$db'? [y/N]: " ans
        if [[ "\$ans" == "y" || "\$ans" == "Y" || "\$ans" == "yes" ]]; then
            rm -rf "\$(dirname "\$db")"
            echo "[OK] User database removed."
        else
            echo "[OK] Preserved user database at: \$db"
        fi
    fi
done
echo "[OK] ${APP_NAME} uninstalled."
EOF
chmod +x "${APP_DEST}/Contents/Resources/uninstall_macos.command"

# Remove macOS quarantine attribute if present
xattr -dr com.apple.quarantine "${APP_DEST}" 2>/dev/null || true

# 5. Smoke test
log_info "[5/5] Verifying macOS hardware & FFmpeg integration..."
"${APP_DEST}/Contents/MacOS/HyperSetTools" --test-hardware || true

echo ""
echo "============================================================"
echo "  ${APP_NAME} v${VERSION} Installed on macOS!"
echo "============================================================"
echo "  Application  : ${APP_DEST}"
echo "  Source Code  : ${APP_DEST}/Contents/Resources/source"
echo "  User Guide   : ${APP_DEST}/Contents/Resources/docs/USER_GUIDE.html"
echo "  User Data    : ${MAC_DB_PATH}"
echo "  Uninstaller  : ${APP_DEST}/Contents/Resources/uninstall_macos.command"
echo "============================================================"
if [[ "$AUTO_YES" -eq 0 ]]; then
    read -r -p "Press Enter to close..."
fi

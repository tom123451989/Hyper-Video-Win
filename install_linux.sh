#!/usr/bin/env bash
# ==============================================================================
# Hyper Set Tools v2.0.0 - Universal Linux / Ubuntu Installer (By Chotu TPP)
# Bundles & configures: Python 3, venv, PySide6 (Qt6 + XCB libs), FFmpeg/FFprobe,
# psutil, pytest, bundled Source Code, HTML User Guide, Menu/Desktop Icons,
# Clean Upgrade/Uninstall retaining user SQLite database across all 3 apps.
# ==============================================================================

set -euo pipefail

APP_NAME="Hyper Set Tools"
APP_ID="hypersettools"
VERSION="2.1.0"
AUTHOR="Chotu TPP"

AUTO_YES=0
INSTALL_MODE=""   # "system" (/opt/HyperSetTools) or "user" (~/.local/share/HyperSetTools)
CREATE_DESKTOP=1
DO_UNINSTALL=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        -y|--yes)        AUTO_YES=1; shift ;;
        --system)        INSTALL_MODE="system"; shift ;;
        --user)          INSTALL_MODE="user"; shift ;;
        --no-desktop)    CREATE_DESKTOP=0; shift ;;
        --uninstall)     DO_UNINSTALL=1; shift ;;
        -h|--help)
            cat <<EOF
Hyper Set Tools v${VERSION} - Linux / Ubuntu Installer (By ${AUTHOR})

Usage: ./install_linux.sh [OPTIONS]
  -y, --yes         Non-interactive installation with sensible defaults
      --system      Install system-wide into /opt/HyperSetTools (uses sudo)
      --user        Install for current user into ~/.local/share/HyperSetTools
      --no-desktop  Skip creating ~/Desktop shortcut
      --uninstall   Uninstall Hyper Set Tools cleanly
  -h, --help        Show this help message
EOF
            exit 0
            ;;
        *)
            echo "Unknown option: $1 (use --help)"
            exit 1
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -z "$INSTALL_MODE" ]]; then
    if [[ ${EUID:-$(id -u)} -eq 0 ]]; then
        INSTALL_MODE="system"
    else
        INSTALL_MODE="user"
    fi
fi

if [[ "$INSTALL_MODE" == "system" ]]; then
    INSTALL_DIR="/opt/HyperSetTools"
    BIN_DIR="/usr/local/bin"
    DESKTOP_APPS_DIR="/usr/share/applications"
    ICON_DIR="/usr/share/icons/hicolor/256x256/apps"
    SUDO_CMD=""
    if [[ ${EUID:-$(id -u)} -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
        SUDO_CMD="sudo"
    fi
else
    INSTALL_DIR="${HOME}/.local/share/HyperSetTools"
    BIN_DIR="${HOME}/.local/bin"
    DESKTOP_APPS_DIR="${HOME}/.local/share/applications"
    ICON_DIR="${HOME}/.local/share/icons/hicolor/256x256/apps"
    SUDO_CMD=""
fi

USER_DATA_DIR="${XDG_DATA_HOME:-${HOME}/.local/share}/HyperVideoWin"
USER_DB_PATH="${USER_DATA_DIR}/hyper_video.db"
LEGACY_DB_PATH="${HOME}/HyperVideoWin/hyper_video.db"

log_info()  { printf "\033[1;34m[INFO]\033[0m %s\n" "$*"; }
log_ok()    { printf "\033[1;32m[OK]\033[0m   %s\n" "$*"; }
log_warn()  { printf "\033[1;33m[WARN]\033[0m %s\n" "$*"; }
log_err()   { printf "\033[1;31m[ERR]\033[0m  %s\n" "$*" >&2; }

run_priv() {
    if [[ -n "$SUDO_CMD" ]]; then
        $SUDO_CMD "$@"
    else
        "$@"
    fi
}

do_uninstall() {
    echo "============================================================"
    echo "  ${APP_NAME} - Linux Uninstaller (By ${AUTHOR})"
    echo "============================================================"

    if [[ -f "${INSTALL_DIR}/uninstall_linux.sh" && "${INSTALL_DIR}" != "${SCRIPT_DIR}" ]]; then
        bash "${INSTALL_DIR}/uninstall_linux.sh"
        exit $?
    fi

    for target_dir in "/opt/HyperSetTools" "${HOME}/.local/share/HyperSetTools"; do
        if [[ -d "$target_dir" ]]; then
            log_info "Removing application directory: $target_dir"
            if [[ "$target_dir" == /opt/* && ${EUID:-$(id -u)} -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
                sudo rm -rf "$target_dir"
            else
                rm -rf "$target_dir"
            fi
        fi
    done

    rm -f "${HOME}/.local/bin/hypersettools" "${HOME}/.local/bin/hypervideowin"
    rm -f "${HOME}/.local/share/applications/${APP_ID}.desktop"
    rm -f "${HOME}/Desktop/Hyper Set Tools.desktop"
    if [[ -w "/usr/local/bin" ]]; then
        rm -f "/usr/local/bin/hypersettools" "/usr/local/bin/hypervideowin"
        rm -f "/usr/share/applications/${APP_ID}.desktop"
    elif command -v sudo >/dev/null 2>&1 && [[ -f "/usr/local/bin/hypersettools" || -f "/usr/share/applications/${APP_ID}.desktop" ]]; then
        sudo rm -f "/usr/local/bin/hypersettools" "/usr/local/bin/hypervideowin" "/usr/share/applications/${APP_ID}.desktop" || true
    fi

    for db_file in "$USER_DB_PATH" "$LEGACY_DB_PATH"; do
        if [[ -f "$db_file" ]]; then
            if [[ "$AUTO_YES" -eq 1 ]]; then
                log_ok "Preserved user database: $db_file"
            else
                read -r -p "Delete saved user data & job history at '$db_file'? [y/N]: " ans
                if [[ "${ans,,}" == "y" || "${ans,,}" == "yes" ]]; then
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
echo "  ${APP_NAME} v${VERSION} - Linux / Ubuntu Installer"
echo "  Includes: HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer"
echo "  Developer: ${AUTHOR}"
echo "============================================================"
echo ""
log_info "Install mode : ${INSTALL_MODE} (${INSTALL_DIR})"

# 1. Check and preserve (or optionally reset) existing user database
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

if [[ -f "$USER_DB_PATH" ]]; then
    check_db_choice "$USER_DB_PATH"
elif [[ -f "$LEGACY_DB_PATH" ]]; then
    check_db_choice "$LEGACY_DB_PATH"
fi

# 2. Install OS packages (Python 3, venv, FFmpeg, Qt6 XCB runtime libs)
install_system_packages() {
    local pkg_sudo=""
    if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
        if command -v sudo >/dev/null 2>&1; then
            pkg_sudo="sudo"
        else
            log_warn "No 'sudo' found and not root; skipping system package installation."
            return 0
        fi
    fi

    if command -v apt-get >/dev/null 2>&1; then
        log_info "[1/5] Installing/verifying system packages via apt (Ubuntu/Debian)..."
        $pkg_sudo apt-get update -y
        # Base dependencies + Qt6 XCB runtime libs needed on headless/minimal Ubuntu 22.04/24.04
        $pkg_sudo apt-get install -y \
            python3 python3-venv python3-pip ffmpeg xdg-utils \
            libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-image0 \
            libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 \
            libxkbcommon-x11-0 libegl1 libgl1 libdbus-1-3 libfontconfig1
    elif command -v dnf >/dev/null 2>&1; then
        log_info "[1/5] Installing/verifying system packages via dnf (Fedora/RHEL)..."
        $pkg_sudo dnf install -y python3 python3-pip ffmpeg xdg-utils mesa-libEGL mesa-libGL libxkbcommon-x11 xcb-util-cursor || true
    elif command -v pacman >/dev/null 2>&1; then
        log_info "[1/5] Installing/verifying system packages via pacman (Arch)..."
        $pkg_sudo pacman -Sy --noconfirm --needed python python-pip ffmpeg xdg-utils xcb-util-cursor libxkbcommon-x11 || true
    elif command -v zypper >/dev/null 2>&1; then
        log_info "[1/5] Installing/verifying system packages via zypper (openSUSE)..."
        $pkg_sudo zypper install -y python3 python3-pip ffmpeg xdg-utils libxcb-cursor0 || true
    else
        log_warn "Unsupported package manager. Ensure python3 (>=3.10), venv, and ffmpeg are installed."
    fi
}

need_sys_install=0
if ! command -v python3 >/dev/null 2>&1 || ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
    need_sys_install=1
elif command -v dpkg >/dev/null 2>&1 && ! dpkg -s libxcb-cursor0 >/dev/null 2>&1; then
    need_sys_install=1
fi

if [[ "$need_sys_install" -eq 1 ]]; then
    if [[ "$AUTO_YES" -eq 1 ]]; then
        install_system_packages
    else
        read -r -p "Install required OS packages (Python 3, FFmpeg, Qt XCB libraries)? [Y/n]: " resp
        if [[ -z "$resp" || "${resp,,}" == "y" || "${resp,,}" == "yes" ]]; then
            install_system_packages
        else
            log_warn "Skipped OS package installation. Proceeding with existing system tools."
        fi
    fi
else
    log_ok "[1/5] Python 3, FFmpeg, FFprobe, and Qt runtime libraries verified."
fi

PYTHON_BIN="$(command -v python3 || true)"
if [[ -z "$PYTHON_BIN" ]]; then
    log_err "python3 not found. Please install Python 3.10+ and re-run."
    exit 1
fi

# 3. Copy source, docs, and resources cleanly into $INSTALL_DIR
log_info "[2/5] Installing application files & bundled source code to ${INSTALL_DIR}..."
run_priv mkdir -p "${INSTALL_DIR}/source" "${INSTALL_DIR}/docs" "${INSTALL_DIR}/resources"

copy_items=(main.py requirements.txt README.md setup_environment.bat HyperVideoWin.spec install_linux.sh install_macos.command core gui tests docs resources linux macos)
for item in "${copy_items[@]}"; do
    if [[ -e "${SCRIPT_DIR}/${item}" ]]; then
        run_priv cp -a "${SCRIPT_DIR}/${item}" "${INSTALL_DIR}/source/"
    fi
done
# Cleanup any compiled caches inside copied source
run_priv find "${INSTALL_DIR}/source" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

if [[ -d "${SCRIPT_DIR}/docs" ]]; then
    run_priv cp -a "${SCRIPT_DIR}/docs/." "${INSTALL_DIR}/docs/"
fi
if [[ -d "${SCRIPT_DIR}/resources" ]]; then
    run_priv cp -a "${SCRIPT_DIR}/resources/." "${INSTALL_DIR}/resources/"
fi

# Bundle local static ffmpeg binaries if included in installer folder
if [[ -f "${SCRIPT_DIR}/ffmpeg/ffmpeg" ]]; then
    run_priv mkdir -p "${INSTALL_DIR}/ffmpeg"
    run_priv cp -a "${SCRIPT_DIR}/ffmpeg/." "${INSTALL_DIR}/ffmpeg/"
    run_priv chmod +x "${INSTALL_DIR}/ffmpeg/ffmpeg" "${INSTALL_DIR}/ffmpeg/ffprobe" 2>/dev/null || true
fi

# 4. Create dedicated Python virtual environment & install PySide6, psutil, pytest
log_info "[3/5] Setting up isolated Python environment (${INSTALL_DIR}/venv)..."
if [[ ! -d "${INSTALL_DIR}/venv" ]]; then
    run_priv "$PYTHON_BIN" -m venv "${INSTALL_DIR}/venv"
fi
run_priv "${INSTALL_DIR}/venv/bin/python" -m pip install --upgrade pip wheel
if [[ -f "${INSTALL_DIR}/source/requirements.txt" ]]; then
    run_priv "${INSTALL_DIR}/venv/bin/pip" install -r "${INSTALL_DIR}/source/requirements.txt"
else
    run_priv "${INSTALL_DIR}/venv/bin/pip" install PySide6 psutil pytest
fi

# 5. Install CLI wrapper, icons, .desktop Application Menu entry, Desktop shortcut & Uninstaller
log_info "[4/5] Creating launchers, Application Menu icon, and uninstaller..."
run_priv mkdir -p "${BIN_DIR}" "${DESKTOP_APPS_DIR}" "${ICON_DIR}"

LAUNCHER_TMP="$(mktemp)"
cat > "$LAUNCHER_TMP" <<EOF
#!/usr/bin/env bash
export QT_ENABLE_HIGHDPI_SCALING=1
exec "${INSTALL_DIR}/venv/bin/python" "${INSTALL_DIR}/source/main.py" "\$@"
EOF
run_priv mv "$LAUNCHER_TMP" "${BIN_DIR}/${APP_ID}"
run_priv chmod 755 "${BIN_DIR}/${APP_ID}"
run_priv ln -sf "${BIN_DIR}/${APP_ID}" "${BIN_DIR}/hypervideowin"

if [[ -f "${INSTALL_DIR}/resources/icon.png" ]]; then
    run_priv cp -f "${INSTALL_DIR}/resources/icon.png" "${ICON_DIR}/${APP_ID}.png"
fi

DESKTOP_TMP="$(mktemp)"
cat > "$DESKTOP_TMP" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Hyper Set Tools
GenericName=Video Speed-Up, MP4Auto Merger & Batch Renamer
Comment=HyperVideo Win, MP4Auto Processor & HyperBatch Renamer (By Chotu TPP)
Exec=${BIN_DIR}/${APP_ID} %F
Icon=${APP_ID}
Terminal=false
Categories=AudioVideo;Video;Utility;
StartupWMClass=Hyper Set Tools
StartupNotify=true
EOF
run_priv mv "$DESKTOP_TMP" "${DESKTOP_APPS_DIR}/${APP_ID}.desktop"
run_priv chmod 644 "${DESKTOP_APPS_DIR}/${APP_ID}.desktop"

if [[ -f "${INSTALL_DIR}/docs/USER_GUIDE.html" ]]; then
    DOC_DESKTOP_TMP="$(mktemp)"
    cat > "$DOC_DESKTOP_TMP" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Hyper Set Tools - User Guide
Comment=Open Complete Offline HTML Documentation
Exec=xdg-open ${INSTALL_DIR}/docs/USER_GUIDE.html
Icon=help-browser
Terminal=false
Categories=AudioVideo;Documentation;
EOF
    run_priv mv "$DOC_DESKTOP_TMP" "${DESKTOP_APPS_DIR}/${APP_ID}-docs.desktop"
    run_priv chmod 644 "${DESKTOP_APPS_DIR}/${APP_ID}-docs.desktop"
fi

if [[ "$CREATE_DESKTOP" -eq 1 && -d "${HOME}/Desktop" ]]; then
    cp -f "${DESKTOP_APPS_DIR}/${APP_ID}.desktop" "${HOME}/Desktop/Hyper Set Tools.desktop"
    chmod +x "${HOME}/Desktop/Hyper Set Tools.desktop"
    if command -v gio >/dev/null 2>&1; then
        gio set "${HOME}/Desktop/Hyper Set Tools.desktop" metadata::trusted true 2>/dev/null || true
    fi
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    run_priv update-desktop-database "${DESKTOP_APPS_DIR}" 2>/dev/null || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    run_priv gtk-update-icon-cache -f -t "$(dirname "$(dirname "$ICON_DIR")")" 2>/dev/null || true
fi

# Generate standalone uninstaller inside $INSTALL_DIR
UNINSTALL_TMP="$(mktemp)"
cat > "$UNINSTALL_TMP" <<EOF
#!/usr/bin/env bash
set -euo pipefail
echo "============================================================"
echo "  Uninstalling ${APP_NAME} (By ${AUTHOR})"
echo "============================================================"
if [[ -d "${INSTALL_DIR}" ]]; then
    if [[ "${INSTALL_DIR}" == /opt/* && \${EUID:-\$(id -u)} -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
        sudo rm -rf "${INSTALL_DIR}"
        sudo rm -f "${BIN_DIR}/${APP_ID}" "${BIN_DIR}/hypervideowin"
        sudo rm -f "${DESKTOP_APPS_DIR}/${APP_ID}.desktop" "${DESKTOP_APPS_DIR}/${APP_ID}-docs.desktop"
        sudo rm -f "${ICON_DIR}/${APP_ID}.png"
    else
        rm -rf "${INSTALL_DIR}"
        rm -f "${BIN_DIR}/${APP_ID}" "${BIN_DIR}/hypervideowin"
        rm -f "${DESKTOP_APPS_DIR}/${APP_ID}.desktop" "${DESKTOP_APPS_DIR}/${APP_ID}-docs.desktop"
        rm -f "${ICON_DIR}/${APP_ID}.png"
    fi
fi
rm -f "${HOME}/Desktop/Hyper Set Tools.desktop"

for db in "${USER_DB_PATH}" "${LEGACY_DB_PATH}"; do
    if [[ -f "\$db" ]]; then
        read -r -p "Delete saved user database & history at '\$db'? [y/N]: " keep_ans
        if [[ "\${keep_ans,,}" == "y" || "\${keep_ans,,}" == "yes" ]]; then
            rm -rf "\$(dirname "\$db")"
            echo "[OK] User database removed."
        else
            echo "[OK] Preserved user database at: \$db"
        fi
    fi
done
echo "[OK] ${APP_NAME} uninstalled."
EOF
run_priv mv "$UNINSTALL_TMP" "${INSTALL_DIR}/uninstall_linux.sh"
run_priv chmod 755 "${INSTALL_DIR}/uninstall_linux.sh"

# 6. Smoke Verification
log_info "[5/5] Verifying installation & hardware detection..."
if "${INSTALL_DIR}/venv/bin/python" "${INSTALL_DIR}/source/main.py" --test-hardware; then
    log_ok "Hardware & FFmpeg verification succeeded!"
else
    log_warn "Smoke check returned non-zero (headless or missing display is expected on SSH)."
fi

echo ""
echo "============================================================"
echo "  ${APP_NAME} v${VERSION} Installed Successfully!"
echo "============================================================"
echo "  Launch Command : ${BIN_DIR}/${APP_ID}"
echo "  Source Code    : ${INSTALL_DIR}/source"
echo "  User Guide     : ${INSTALL_DIR}/docs/USER_GUIDE.html"
echo "  User Database  : ${USER_DB_PATH}"
echo "  Uninstaller    : ${INSTALL_DIR}/uninstall_linux.sh"
if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
    echo ""
    echo "  NOTE: Add '${BIN_DIR}' to your PATH or launch from your Ubuntu Applications Menu."
fi
echo "============================================================"

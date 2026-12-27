#!/usr/bin/env bash
# ==============================================================================
# Hyper Set Tools - Native macOS .app & .dmg Builder (By Chotu TPP)
# Must be executed on macOS with Python 3, PyInstaller, sips, iconutil, hdiutil.
# Outputs: dist/Hyper Set Tools.app and HyperSetTools_7.0.0_macOS_<arch>.dmg
# ==============================================================================

set -euo pipefail

APP_NAME="Hyper Set Tools"
VERSION="7.0.0"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

export PATH="${PATH}:/opt/homebrew/bin:/usr/local/bin"
ARCH="$(uname -m)"
PYTHON_BIN="${PYTHON:-$(command -v python || command -v python3)}"

echo "============================================================"
echo "  Building ${APP_NAME} v${VERSION} macOS .app & .dmg (${ARCH})"
echo "  Using Python: ${PYTHON_BIN}"
echo "============================================================"

rm -rf build dist "${ROOT_DIR}"/HyperSetTools_*.dmg
mkdir -p build

# 1. Convert PNG -> Apple AppIcon.icns inside build/
if [[ -f "${ROOT_DIR}/resources/icon.png" ]] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
    ICONSET_DIR="$(mktemp -d)/AppIcon.iconset"
    mkdir -p "$ICONSET_DIR"
    SRC_PNG="${ROOT_DIR}/resources/icon.png"
    sips -z 16 16     "$SRC_PNG" --out "${ICONSET_DIR}/icon_16x16.png"      >/dev/null 2>&1 || true
    sips -z 32 32     "$SRC_PNG" --out "${ICONSET_DIR}/icon_16x16@2x.png"   >/dev/null 2>&1 || true
    sips -z 32 32     "$SRC_PNG" --out "${ICONSET_DIR}/icon_32x32.png"      >/dev/null 2>&1 || true
    sips -z 64 64     "$SRC_PNG" --out "${ICONSET_DIR}/icon_32x32@2x.png"   >/dev/null 2>&1 || true
    sips -z 128 128   "$SRC_PNG" --out "${ICONSET_DIR}/icon_128x128.png"    >/dev/null 2>&1 || true
    sips -z 256 256   "$SRC_PNG" --out "${ICONSET_DIR}/icon_128x128@2x.png" >/dev/null 2>&1 || true
    sips -z 256 256   "$SRC_PNG" --out "${ICONSET_DIR}/icon_256x256.png"    >/dev/null 2>&1 || true
    sips -z 512 512   "$SRC_PNG" --out "${ICONSET_DIR}/icon_256x256@2x.png" >/dev/null 2>&1 || true
    iconutil -c icns "$ICONSET_DIR" -o "${ROOT_DIR}/build/AppIcon.icns" || true
    rm -rf "$(dirname "$ICONSET_DIR")"
fi

# 2. Build standalone .app via PyInstaller
"$PYTHON_BIN" -m pip install --upgrade pip pyinstaller
"$PYTHON_BIN" -m pip install -r requirements.txt
"$PYTHON_BIN" -m PyInstaller --clean -y HyperVideoWin.spec

APP_BUNDLE="${ROOT_DIR}/dist/${APP_NAME}.app"
if [[ ! -d "$APP_BUNDLE" ]]; then
    echo "[ERROR] Expected .app bundle not found at: ${APP_BUNDLE}"
    exit 1
fi

# 3. Embed bundled source code, docs & ffmpeg binaries (if available) inside Resources
RES_DIR="${APP_BUNDLE}/Contents/Resources"
mkdir -p "${RES_DIR}/source" "${RES_DIR}/docs"
for item in main.py requirements.txt README.md setup_environment.bat HyperVideoWin.spec install_linux.sh install_macos.command core gui tests docs resources linux macos; do
    if [[ -e "${ROOT_DIR}/${item}" ]]; then
        cp -R "${ROOT_DIR}/${item}" "${RES_DIR}/source/"
    fi
done
find "${RES_DIR}/source" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
cp -R "${ROOT_DIR}/docs/." "${RES_DIR}/docs/"

# Bundle ffmpeg & ffprobe binaries if present in ./ffmpeg or Homebrew Cellar/static bin
if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    FF_PATH="$(command -v ffmpeg)"
    FP_PATH="$(command -v ffprobe)"
    mkdir -p "${RES_DIR}/ffmpeg/bin"
    cp -L "$FF_PATH" "${RES_DIR}/ffmpeg/bin/ffmpeg" || true
    cp -L "$FP_PATH" "${RES_DIR}/ffmpeg/bin/ffprobe" || true
    chmod +x "${RES_DIR}/ffmpeg/bin/"* 2>/dev/null || true
fi

# Embedded Uninstaller inside DMG & Bundle
cat > "${RES_DIR}/uninstall_macos.command" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
echo "============================================================"
echo "  Uninstalling Hyper Set Tools (By Chotu TPP)"
echo "============================================================"
rm -rf "/Applications/Hyper Set Tools.app" "${HOME}/Applications/Hyper Set Tools.app"
rm -f "${HOME}/Desktop/Hyper Set Tools.app" "${HOME}/Desktop/Hyper Set Tools"
DB_MAC="${HOME}/Library/Application Support/HyperVideoWin/hyper_video.db"
if [[ -f "$DB_MAC" ]]; then
    read -r -p "Delete saved user database & history at '$DB_MAC'? [y/N]: " ans
    if [[ "$ans" == "y" || "$ans" == "Y" || "$ans" == "yes" ]]; then
        rm -rf "$(dirname "$DB_MAC")"
        echo "[OK] User database removed."
    else
        echo "[OK] Retained user database at: $DB_MAC"
    fi
fi
echo "[OK] Uninstalled Hyper Set Tools."
EOF
chmod +x "${RES_DIR}/uninstall_macos.command"

# Ad-hoc codesign bundle so Gatekeeper accepts local signature cleanly
if command -v codesign >/dev/null 2>&1; then
    codesign --force --deep --sign - "${APP_BUNDLE}" || true
fi

# 4. Stage and create compressed .dmg disk image with Applications symlink
DMG_STAGE="${ROOT_DIR}/build/macos_stage"
mkdir -p "${DMG_STAGE}"
cp -R "${APP_BUNDLE}" "${DMG_STAGE}/"
ln -sf "/Applications" "${DMG_STAGE}/Applications"
cp "${ROOT_DIR}/install_macos.command" "${DMG_STAGE}/Install Dependencies & App (Terminal).command"
chmod +x "${DMG_STAGE}/Install Dependencies & App (Terminal).command"

cat > "${DMG_STAGE}/README.txt" <<'EOF'
Hyper Set Tools v7.0.0 Prism Workspace OS - macOS Edition (By Chotu TPP)
===================================================================

1. Drag "Hyper Set Tools.app" into the "Applications" folder shortcut.
2. First launch: Right-click "Hyper Set Tools.app" -> Open (if macOS Gatekeeper prompts).
3. If your Mac needs FFmpeg installed or you want to run from source,
   double-click "Install Dependencies & App (Terminal).command".
4. Your saved job history & settings persist safely in:
   ~/Library/Application Support/HyperVideoWin/hyper_video.db
5. Full source code & User Guide are included inside the .app bundle
   and accessible directly from the Welcome Screen ("Source Code" & "About & Docs").
EOF

DMG_OUT="${ROOT_DIR}/HyperSetTools_${VERSION}_macOS_${ARCH}.dmg"
rm -f "${DMG_OUT}"
for attempt in 1 2 3; do
    if hdiutil create \
        -volname "Hyper Set Tools ${VERSION}" \
        -srcfolder "${DMG_STAGE}" \
        -ov \
        -format UDZO \
        "${DMG_OUT}"; then
        break
    fi
    sleep 3
    if [[ "$attempt" -eq 3 ]]; then
        echo "[ERROR] hdiutil create failed after 3 attempts."
        exit 1
    fi
done

echo "[OK] Built native macOS DMG installer: ${DMG_OUT}"

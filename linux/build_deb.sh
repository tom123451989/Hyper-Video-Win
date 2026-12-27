#!/usr/bin/env bash
# ==============================================================================
# Hyper Set Tools - Native Ubuntu/Debian .deb + Portable .tar.gz Packager
# Builds a standalone PyInstaller executable + bundles source code, docs,
# application menu entry, icon, CLI command, and data-preserving postrm hooks.
# Must be executed on Ubuntu / Debian Linux with python3, pip, dpkg-deb, ffmpeg.
# ==============================================================================

set -euo pipefail

APP_NAME="Hyper Set Tools"
PKG_NAME="hypersettools"
VERSION="7.0.0"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

ARCH="$(dpkg --print-architecture 2>/dev/null || uname -m)"
if [[ "$ARCH" == "x86_64" ]]; then ARCH="amd64"; fi
if [[ "$ARCH" == "aarch64" ]]; then ARCH="arm64"; fi

echo "============================================================"
echo "  Building ${APP_NAME} v${VERSION} (${ARCH}) .deb & .tar.gz"
echo "============================================================"

# 1. Clean previous artifacts (stage inside build/ so linux/ never copies into itself)
rm -rf build dist "${ROOT_DIR}"/HyperSetTools_*.deb "${ROOT_DIR}"/HyperSetTools_*.tar.gz

PYTHON_BIN="${PYTHON:-$(command -v python || command -v python3)}"

# 2. Build standalone binary with PyInstaller
"$PYTHON_BIN" -m pip install --upgrade pip pyinstaller
"$PYTHON_BIN" -m pip install -r requirements.txt
"$PYTHON_BIN" -m PyInstaller --clean -y HyperVideoWin.spec

BIN_PATH="${ROOT_DIR}/dist/HyperSetTools"
if [[ ! -f "$BIN_PATH" ]]; then
    echo "[ERROR] Expected PyInstaller binary not found at: ${BIN_PATH}"
    exit 1
fi
chmod 755 "$BIN_PATH"

# 3. Stage .deb package layout inside build/deb_pkg_root
PKG_ROOT="${ROOT_DIR}/build/deb_pkg_root"
mkdir -p \
    "${PKG_ROOT}/DEBIAN" \
    "${PKG_ROOT}/opt/HyperSetTools/source" \
    "${PKG_ROOT}/opt/HyperSetTools/docs" \
    "${PKG_ROOT}/opt/HyperSetTools/resources" \
    "${PKG_ROOT}/usr/bin" \
    "${PKG_ROOT}/usr/share/applications" \
    "${PKG_ROOT}/usr/share/icons/hicolor/256x256/apps"

cp "$BIN_PATH" "${PKG_ROOT}/opt/HyperSetTools/HyperSetTools"
chmod 755 "${PKG_ROOT}/opt/HyperSetTools/HyperSetTools"

# Copy bundled source code (matching {app}\source in Windows installer)
for item in main.py requirements.txt README.md setup_environment.bat HyperVideoWin.spec install_linux.sh install_macos.command core gui tests docs resources linux macos; do
    if [[ -e "${ROOT_DIR}/${item}" ]]; then
        cp -a "${ROOT_DIR}/${item}" "${PKG_ROOT}/opt/HyperSetTools/source/"
    fi
done
find "${PKG_ROOT}/opt/HyperSetTools/source" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

cp -a "${ROOT_DIR}/docs/." "${PKG_ROOT}/opt/HyperSetTools/docs/"
cp -a "${ROOT_DIR}/resources/." "${PKG_ROOT}/opt/HyperSetTools/resources/"
cp "${ROOT_DIR}/resources/icon.png" "${PKG_ROOT}/usr/share/icons/hicolor/256x256/apps/${PKG_NAME}.png"

cat > "${PKG_ROOT}/usr/bin/${PKG_NAME}" <<'EOF'
#!/usr/bin/env bash
export QT_ENABLE_HIGHDPI_SCALING=1
exec /opt/HyperSetTools/HyperSetTools "$@"
EOF
chmod 755 "${PKG_ROOT}/usr/bin/${PKG_NAME}"
ln -sf "/usr/bin/${PKG_NAME}" "${PKG_ROOT}/usr/bin/hypervideowin"

cat > "${PKG_ROOT}/usr/share/applications/${PKG_NAME}.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Version=1.0
Name=Hyper Set Tools
GenericName=Video Speed-Up, MP4Auto Merger & Batch Renamer
Comment=HyperVideo Win, MP4Auto Processor & HyperBatch Renamer (By Chotu TPP)
Exec=/opt/HyperSetTools/HyperSetTools %F
Icon=hypersettools
Terminal=false
Categories=AudioVideo;Video;Utility;
StartupWMClass=Hyper Set Tools
StartupNotify=true
EOF
chmod 644 "${PKG_ROOT}/usr/share/applications/${PKG_NAME}.desktop"

INSTALLED_SIZE_KB="$(du -sk "${PKG_ROOT}/opt" | cut -f1)"

cat > "${PKG_ROOT}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: video
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_SIZE_KB}
Depends: ffmpeg, xdg-utils, libxcb-cursor0, libxcb-xinerama0, libxkbcommon-x11-0, libgl1, libegl1, libdbus-1-3, libfontconfig1
Maintainer: Chotu TPP <https://github.com/tom123451989/Hyper-Video-Win>
Homepage: https://github.com/tom123451989/Hyper-Video-Win
Description: Hyper Set Tools v7.0.0 Prism Workspace OS (11-App Media, Docs, Mantra & Spreadsheet Suite)
 All-in-one production media, file, Markdown, Mantra Jaap, PDF, grid & spreadsheet suite by Chotu TPP:
  - Prism Workspace OS Shell: Spatial multi-pane layouts (1x1, Split L|R, Split T|B, 1+2 Cockpit, 2x2 Quad), Workspace Scenes, Asset Shelf, Mica/Acrylic DWM, Reduce Motion & Focus Mode (F11)
  - HyperVideo Win: High-speed multi-round video speedup, stream-copy join, per-job Auto-Chain & telemetry
  - MP4Auto Processor: Cumulative prefix MP4 merger with automated folder retention
  - HyperBatch Renamer: Atomic batch renamer with sequential/template modes & safe undo
  - Text Writer: Freeze-proof rolling 2-100 page Markdown notebook with live split preview
  - Mantra Jaap & MC6: Offline jaap/108-bead mala & hyper-ops (1-10) counter with daily history
  - HyperSheets Grid: Virtualized QTableView spreadsheet with 4-quadrant Freeze Panes, formulas & .xlsx I/O
  - VL1 Grid, PDFViewer4, 500x Image Grid & 100x Audio Looper: Complete offline media & document suite
 Bundles full source code and offline HTML documentation inside /opt/HyperSetTools.
EOF

cat > "${PKG_ROOT}/DEBIAN/postinst" <<'EOF'
#!/usr/bin/env bash
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
exit 0
EOF
chmod 755 "${PKG_ROOT}/DEBIAN/postinst"

cat > "${PKG_ROOT}/DEBIAN/postrm" <<'EOF'
#!/usr/bin/env bash
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
echo "NOTE: Per-user job history & app settings remain safely preserved in ~/.local/share/HyperVideoWin/hyper_video.db"
exit 0
EOF
chmod 755 "${PKG_ROOT}/DEBIAN/postrm"

DEB_OUT="${ROOT_DIR}/HyperSetTools_${VERSION}_linux_${ARCH}.deb"
dpkg-deb --root-owner-group --build "${PKG_ROOT}" "${DEB_OUT}"
echo "[OK] Built native Ubuntu/Debian package: ${DEB_OUT}"

# 4. Also create Portable Tarball for Fedora, Arch, openSUSE, Ubuntu
TAR_STAGE="${ROOT_DIR}/build/tar_stage/HyperSetTools-${VERSION}-Linux-${ARCH}"
mkdir -p "${TAR_STAGE}"
cp -a "${PKG_ROOT}/opt/HyperSetTools/." "${TAR_STAGE}/"
cp "${ROOT_DIR}/install_linux.sh" "${TAR_STAGE}/"
chmod +x "${TAR_STAGE}/install_linux.sh" "${TAR_STAGE}/HyperSetTools"

TAR_OUT="${ROOT_DIR}/HyperSetTools_${VERSION}_linux_${ARCH}.tar.gz"
tar -C "${ROOT_DIR}/build/tar_stage" -czf "${TAR_OUT}" "HyperSetTools-${VERSION}-Linux-${ARCH}"
echo "[OK] Built portable Linux tarball: ${TAR_OUT}"

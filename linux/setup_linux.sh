#!/usr/bin/env bash
# ==============================================================================
# Hyper Set Tools (By Chotu TPP) - Linux Developer Environment Setup
# Mirrors setup_environment.bat for Ubuntu / Debian / Fedora / Arch developers.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

echo "========================================================"
echo "  Hyper Set Tools - Linux Developer Environment Setup"
echo "========================================================"
echo ""

echo "[1/3] Checking FFmpeg & Python 3..."
if command -v apt-get >/dev/null 2>&1; then
    if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1; then
        sudo apt-get update -y
        sudo apt-get install -y python3 python3-venv python3-pip ffmpeg libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1
    fi
fi

echo "  [OK] FFmpeg : $(command -v ffmpeg || echo 'NOT FOUND')"
echo "  [OK] Python : $(python3 --version 2>/dev/null || echo 'NOT FOUND')"
echo ""

echo "[2/3] Creating/updating .venv and installing dependencies..."
if [[ ! -d ".venv" ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
echo ""

echo "[3/3] Running automated test suite..."
.venv/bin/python -m pytest tests/ -v
echo ""
echo "========================================================"
echo "  Setup completed! Run: .venv/bin/python main.py"
echo "========================================================"

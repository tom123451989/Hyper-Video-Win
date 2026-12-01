#!/usr/bin/env bash
# ==============================================================================
# Hyper Set Tools (By Chotu TPP) - macOS Developer Environment Setup
# Mirrors setup_environment.bat for macOS developers.
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

export PATH="/opt/homebrew/bin:/usr/local/bin:${PATH}"

echo "========================================================"
echo "  Hyper Set Tools - macOS Developer Environment Setup"
echo "========================================================"
echo ""

echo "[1/3] Checking Homebrew, FFmpeg & Python 3..."
if command -v brew >/dev/null 2>&1; then
    command -v ffmpeg >/dev/null 2>&1 || brew install ffmpeg
    command -v python3 >/dev/null 2>&1 || brew install python@3.13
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

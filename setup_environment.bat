@echo off
title Hyper Video Win - Dependencies Setup
echo ========================================================
echo   Hyper Video Win - Automated Prerequisites Installer
echo ========================================================
echo.

echo [1/3] Checking FFmpeg installation...
ffmpeg -version >nul 2>&1
if %errorlevel% equ 0 (
    echo   [OK] FFmpeg is already installed and in PATH.
) else (
    echo   [!] FFmpeg not detected. Installing via winget...
    winget install Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
    if %errorlevel% neq 0 (
        echo   [!] winget failed or unavailable. Please install FFmpeg from https://gyan.dev/ffmpeg/builds/
    ) else (
        echo   [OK] FFmpeg installed successfully.
    )
)
echo.

echo [2/3] Checking Python installation...
python --version >nul 2>&1
if %errorlevel% equ 0 (
    echo   [OK] Python is installed.
) else (
    echo   [!] Python not detected. Installing Python 3.13 via winget...
    winget install Python.Python.3.13 --accept-package-agreements --accept-source-agreements
)
echo.

echo [3/3] Installing Python dependencies (PySide6, pytest, psutil)...
python -m pip install --upgrade pip
python -m pip install PySide6 pytest psutil
echo.

echo ========================================================
echo   Verification: Running automated test suite...
echo ========================================================
python -m pytest tests\ -v
echo.
echo ========================================================
echo   Setup completed! You can now run "python main.py".
echo ========================================================
pause

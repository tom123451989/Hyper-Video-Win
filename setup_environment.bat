@echo off
title Hyper Set Tools (By Chotu TPP) - Environment Setup
echo ========================================================
echo   Hyper Set Tools - Developer Environment Setup
echo ========================================================
echo.

echo [1/3] Checking FFmpeg installation...
if exist "%~dp0ffmpeg.exe" (
    echo   [OK] Bundled FFmpeg found in application folder.
) else (
    ffmpeg -version >nul 2>&1
    if %errorlevel% equ 0 (
        echo   [OK] FFmpeg is already installed in PATH.
    ) else (
        echo   [!] FFmpeg not detected. Installing via winget...
        winget install Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
    )
)
echo.

echo [2/3] Checking Python 3.13 installation...
set "PY_CMD=python"
python --version >nul 2>&1
if %errorlevel% equ 0 (
    echo   [OK] Python is installed.
) else (
    if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
        set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        echo   [OK] Found Python 3.13 at %LOCALAPPDATA%\Programs\Python\Python313
    ) else (
        echo   [!] Python not detected. Installing Python 3.13 via winget...
        winget install Python.Python.3.13 --accept-package-agreements --accept-source-agreements
        if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
            set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        )
    )
)
echo.

echo [3/3] Installing Python dependencies (PySide6, pytest, psutil)...
"%PY_CMD%" -m pip install --upgrade pip
"%PY_CMD%" -m pip install PySide6 pytest psutil
echo.

echo ========================================================
echo   Verification: Running automated test suite...
echo ========================================================
"%PY_CMD%" -m pytest tests\ -v
echo.
echo ========================================================
echo   Setup completed! You can run "%PY_CMD%" main.py
echo ========================================================
pause

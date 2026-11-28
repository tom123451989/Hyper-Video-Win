@echo off
title Hyper Video Win - Production Edition
cd /d "%~dp0"
if exist "HyperVideoWin.exe" (
    echo Launching HyperVideoWin.exe...
    start "" "HyperVideoWin.exe"
) else if exist "dist\HyperVideoWin.exe" (
    echo Launching dist\HyperVideoWin.exe...
    start "" "dist\HyperVideoWin.exe"
) else (
    echo Launching via Python...
    python main.py
)

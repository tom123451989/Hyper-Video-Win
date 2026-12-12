# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the standalone Frameless Windows 11 Setup Bootstrapper."""

import os

added_files = [
    ('../resources/icon.png', 'resources'),
    ('../resources/icon.ico', 'resources'),
    ('../build/HyperSetTools_InnoPayload.exe', 'build'),
    ('../build/payload_meta.json', 'build'),
]

ver_file = '../build/setup_version_info.txt' if os.path.exists('../build/setup_version_info.txt') else None
icon_file = '../resources/icon.ico' if os.path.exists('../resources/icon.ico') else None

a = Analysis(
    ['setup_ui.py'],
    pathex=['.'],
    binaries=[],
    datas=added_files,
    hiddenimports=['PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PySide6.QtWebEngineCore',
        'PySide6.QtWebEngineWidgets',
        'PySide6.QtWebEngineQuick',
        'PySide6.QtPdf',
        'PySide6.QtPdfWidgets',
        'PySide6.QtMultimedia',
        'PySide6.QtDataVisualization',
        'openpyxl',
        'PIL',
        'tkinter',
        'unittest',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='HyperSetTools_Setup',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=icon_file,
    version=ver_file,
)

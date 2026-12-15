# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the standalone Frameless Windows 11 Setup Bootstrapper."""

import os

ROOT_DIR = os.path.dirname(os.path.abspath(SPECPATH))

added_files = [
    (os.path.join(ROOT_DIR, 'resources', 'icon.png'), 'resources'),
    (os.path.join(ROOT_DIR, 'resources', 'icon.ico'), 'resources'),
    (os.path.join(ROOT_DIR, 'build', 'HyperSetTools_Payload.zip'), 'build'),
    (os.path.join(ROOT_DIR, 'build', 'payload_meta.json'), 'build'),
]

_ver_candidate = os.path.join(ROOT_DIR, 'build', 'setup_version_info.txt')
_icon_candidate = os.path.join(ROOT_DIR, 'resources', 'icon.ico')
ver_file = _ver_candidate if os.path.exists(_ver_candidate) else None
icon_file = _icon_candidate if os.path.exists(_icon_candidate) else None

a = Analysis(
    [os.path.join(SPECPATH, 'setup_ui.py')],
    pathex=[SPECPATH],
    binaries=[],
    datas=added_files,
    hiddenimports=['PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets', 'win_integration'],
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

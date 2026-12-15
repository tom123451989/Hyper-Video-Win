# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the lightweight standalone HyperSetTools Uninstaller."""

import os

ROOT_DIR = os.path.dirname(os.path.abspath(SPECPATH))
_ver_candidate = os.path.join(ROOT_DIR, 'build', 'uninstall_version_info.txt')
_icon_candidate = os.path.join(ROOT_DIR, 'resources', 'icon.ico')
ver_file = _ver_candidate if os.path.exists(_ver_candidate) else None
icon_file = _icon_candidate if os.path.exists(_icon_candidate) else None

a = Analysis(
    [os.path.join(SPECPATH, 'uninstall_ui.py')],
    pathex=[SPECPATH],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PySide6',
        'shiboken6',
        'openpyxl',
        'PIL',
        'psutil',
        'tkinter',
        'unittest',
        'email',
        'http',
        'xml',
        'pydoc',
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
    name='HyperSetTools_Uninstall',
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

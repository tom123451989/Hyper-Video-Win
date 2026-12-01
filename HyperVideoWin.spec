# -*- mode: python ; coding: utf-8 -*-

import os
from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

added_files = [
    ('resources', 'resources'),
    ('docs', 'docs'),
]

hidden_imports = [
    'PySide6.QtCore',
    'PySide6.QtGui',
    'PySide6.QtWidgets',
    'sqlite3',
    'ctypes',
    'ctypes.wintypes',
    'core',
    'core.database',
    'core.hardware',
    'core.audio',
    'core.forecaster',
    'core.ffmpeg_engine',
    'core.verifier',
    'core.scheduler',
    'core.process_utils',
    'core.mp4auto_engine',
    'core.renamer_engine',
    'gui',
    'gui.theme',
    'gui.components',
    'gui.welcome_screen',
    'gui.tab_mp4auto',
    'gui.tab_renamer',
    'gui.about_dialog',
    'gui.tab_queue',
    'gui.tab_active',
    'gui.tab_hardware',
    'gui.tab_history',
    'gui.tab_settings',
    'gui.main_window',
]

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=added_files,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'numpy', 'scipy', 'IPython', 'notebook'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='HyperVideoWin',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='resources/icon.ico',
)

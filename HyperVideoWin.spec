# -*- mode: python ; coding: utf-8 -*-

import os
import sys

block_cipher = None

added_files = [
    ('resources', 'resources'),
    ('docs', 'docs'),
]

hidden_imports = [
    'PySide6.QtCore',
    'PySide6.QtGui',
    'PySide6.QtWidgets',
    'PySide6.QtPrintSupport',
    'sqlite3',
    'ctypes',
    'openpyxl',
    'et_xmlfile',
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
    'core.text_writer_engine',
    'core.mantra_jaap_engine',
    'core.spreadsheet_engine',
    'gui',
    'gui.theme',
    'gui.components',
    'gui.welcome_screen',
    'gui.tab_mp4auto',
    'gui.tab_renamer',
    'gui.tab_text_writer',
    'gui.tab_mantra_jaap',
    'gui.tab_spreadsheet',
    'gui.about_dialog',
    'gui.tab_queue',
    'gui.tab_active',
    'gui.tab_hardware',
    'gui.tab_history',
    'gui.tab_settings',
    'gui.main_window',
]

if sys.platform == 'win32':
    hidden_imports.append('ctypes.wintypes')
    app_name = 'HyperVideoWin'
    icon_file = 'resources/icon.ico' if os.path.exists('resources/icon.ico') else None
elif sys.platform == 'darwin':
    app_name = 'HyperSetTools'
    if os.path.exists('build/AppIcon.icns'):
        icon_file = 'build/AppIcon.icns'
    elif os.path.exists('macos/AppIcon.icns'):
        icon_file = 'macos/AppIcon.icns'
    elif os.path.exists('resources/icon.png'):
        icon_file = 'resources/icon.png'
    else:
        icon_file = None
else:
    app_name = 'HyperSetTools'
    icon_file = 'resources/icon.png' if os.path.exists('resources/icon.png') else None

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

if sys.platform == 'darwin':
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=app_name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=icon_file,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        name=app_name,
    )
    app = BUNDLE(
        coll,
        name='Hyper Set Tools.app',
        icon=icon_file,
        bundle_identifier='com.chotutpp.hypersettools',
        info_plist={
            'CFBundleDisplayName': 'Hyper Set Tools',
            'CFBundleName': 'Hyper Set Tools',
            'CFBundleShortVersionString': '2.4.0',
            'CFBundleVersion': '2.4.0',
            'NSHighResolutionCapable': True,
            'NSPrincipalClass': 'NSApplication',
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name=app_name,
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
        icon=icon_file,
    )

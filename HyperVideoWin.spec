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
    'PySide6.QtNetwork',
    'PySide6.QtPdf',
    'PySide6.QtPdfWidgets',
    'PySide6.QtWebEngineCore',
    'PySide6.QtWebEngineWidgets',
    'PySide6.QtMultimedia',
    'PySide6.QtMultimediaWidgets',
    'PySide6.QtSvg',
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
    'core.hyper_mantra_engine',
    'core.local_media_server',
    'core.vl1_engine',
    'core.pdf_thumbs_engine',
    'core.image_grid_engine',
    'core.loop100_engine',
    'core.native_media_backend',
    'core.cloud_backup',
    'core.workflow_pipeline',
    'core.app_updater',
    'gui',
    'gui.theme',
    'gui.icons',
    'gui.workspace_registry',
    'gui.studio_chrome',
    'gui.components',
    'gui.welcome_screen',
    'gui.web_host',
    'gui.system_tray',
    'gui.workflow_dialog',
    'gui.cloud_backup_dialog',
    'gui.tab_mp4auto',
    'gui.tab_renamer',
    'gui.tab_text_writer',
    'gui.tab_mantra_jaap',
    'gui.tab_spreadsheet',
    'gui.tab_hyper_mantra',
    'gui.tab_vl1_grid',
    'gui.tab_pdf_viewer',
    'gui.tab_image_grid',
    'gui.tab_loop100',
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
            'CFBundleShortVersionString': '4.0.6',
            'CFBundleVersion': '4.0.6',
            'NSHighResolutionCapable': True,
            'NSPrincipalClass': 'NSApplication',
        },
    )
elif sys.platform == 'win32':
    ver_file = 'build/file_version_info.txt' if os.path.exists('build/file_version_info.txt') else None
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
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=icon_file,
        version=ver_file,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name=app_name,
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

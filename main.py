"""Hyper Video Win - Windows 11 Fluent Video Speed-Up & Concat Production Suite.
Application entry point and GUI bootloader.
"""

from __future__ import annotations
import sys
import os
import argparse
import ctypes

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon

from gui.main_window import MainWindow

APP_ID = "HyperVideoWin.Production.Windows11.App"

def get_resource_path(relative_path: str) -> str:
    """Get absolute path to resource, works for dev and for PyInstaller."""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

def set_windows_app_id() -> None:
    """Set explicit Windows App User Model ID for clean taskbar grouping."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass

def main() -> None:
    parser = argparse.ArgumentParser(description="Hyper Video Win - Video Speed-Up and Join Suite")
    parser.add_argument("--db", type=str, default=None, help="Custom path to SQLite database")
    parser.add_argument("--test-hardware", action="store_true", help="Print detected hardware devices and exit")
    args = parser.parse_args()

    if args.test_hardware:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            try:
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
        from core.hardware import HardwareManager
        mgr = HardwareManager()
        print("=== Detected Hardware Acceleration Devices ===")
        for d in mgr.devices:
            print(f" - {d.display_name}")
        sys.exit(0)

    set_windows_app_id()

    # Enable High DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Hyper Set Tools")
    app.setOrganizationName("Chotu TPP")

    # Set Application Icon (prefer .ico on Windows, .png on Linux/macOS)
    if sys.platform == "win32":
        icon_candidates = [
            get_resource_path(os.path.join("resources", "icon.ico")),
            get_resource_path(os.path.join("resources", "icon.png")),
        ]
    else:
        icon_candidates = [
            get_resource_path(os.path.join("resources", "icon.png")),
            get_resource_path(os.path.join("resources", "icon.ico")),
        ]
    icon_path = next((p for p in icon_candidates if os.path.exists(p)), "")
    if icon_path:
        app.setWindowIcon(QIcon(icon_path))

    # Set default modern sans font per OS
    if sys.platform == "darwin":
        font_family = "Helvetica Neue"
    elif sys.platform.startswith("linux"):
        font_family = "Ubuntu"
    else:
        font_family = "Segoe UI Variable Text"
    font = QFont(font_family, 10)
    font.setStyleHint(QFont.SansSerif)
    app.setFont(font)

    window = MainWindow(db_path=args.db)
    if icon_path:
        window.setWindowIcon(QIcon(icon_path))
    window.show()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()

"""Hyper Video Win - Windows 11 Fluent Video Speed-Up & Concat Production Suite.
Application entry point and GUI bootloader.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
from typing import Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from gui.main_window import MainWindow
from gui.workspace_registry import get_workspace_spec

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


def parse_launch_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse CLI launch flags (--db, --test-hardware, --app, optional open_path)."""
    parser = argparse.ArgumentParser(description="Hyper Video Win - Video Speed-Up and Join Suite")
    parser.add_argument("--db", type=str, default=None, help="Custom path to SQLite database")
    parser.add_argument("--test-hardware", action="store_true", help="Print detected hardware devices and exit")
    parser.add_argument("--app", dest="app_key", type=str, default=None, help="Open a specific workspace directly")
    parser.add_argument("open_path", nargs="?", default=None, help="Optional file or folder to open")
    return parser.parse_args(list(argv) if argv is not None else None)


def apply_launch_options(
    window: MainWindow,
    args: argparse.Namespace,
    app: Optional[QApplication] = None,
) -> None:
    """Apply ``--app <workspace_key>`` and positional ``open_path`` on ``window`` safely."""
    app_key = getattr(args, "app_key", None)
    open_path = getattr(args, "open_path", None)

    if app_key:
        spec = get_workspace_spec(app_key)
        if spec is None:
            window.switch_app("welcome")
            msg = f"Unknown workspace '{app_key}'. Opened Aurora Studio Hub."
            if hasattr(window, "lbl_status_context"):
                window.lbl_status_context.setText(msg)
            if hasattr(window, "toast_overlay"):
                window.toast_overlay.show_toast("Unknown Workspace", msg, level="warning", duration_ms=4000)
            return

        path_ok = True
        if open_path:
            path_ok = bool(window.open_local_path(open_path, app_key=spec.key))
        else:
            window.switch_app(spec.key)

        if path_ok:
            badge_candidates = [
                get_resource_path(os.path.join("resources", "app_icons", f"{spec.key}.ico")),
                get_resource_path(os.path.join("resources", "app_icons", f"{spec.key}.png")),
            ]
            badge_path = next((p for p in badge_candidates if os.path.exists(p)), "")
            if badge_path:
                badge_icon = QIcon(badge_path)
                if not badge_icon.isNull():
                    window.setWindowIcon(badge_icon)
                    if app is not None:
                        app.setWindowIcon(badge_icon)
        return

    if open_path:
        window.open_local_path(open_path)


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = parse_launch_args(argv)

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
    apply_launch_options(window, args, app=app)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()

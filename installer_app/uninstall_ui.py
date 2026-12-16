"""Lightweight native Windows GUI/Silent uninstaller for Hyper Set Tools."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile

# Allow running both directly (script) and frozen via PyInstaller
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from win_integration import (  # noqa: E402
    APP_NAME,
    APP_VERSION,
    default_db_dir,
    default_install_dir,
    unregister_installed_app,
)

# Win32 MessageBox flags
_MB_OK = 0x00000000
_MB_YESNO = 0x00000004
_MB_ICONQUESTION = 0x00000020
_MB_ICONINFORMATION = 0x00000040
_MB_DEFBUTTON2 = 0x00000100
_IDYES = 6


def _msgbox(text: str, title: str, flags: int) -> int:
    if os.name != "nt":
        return _IDYES
    return int(ctypes.windll.user32.MessageBoxW(None, text, title, flags))


def _resolve_target_dir(argv: list[str]) -> str:
    for i, arg in enumerate(argv):
        if arg.startswith("--target="):
            return os.path.abspath(arg.split("=", 1)[1])
        if arg == "--target" and i + 1 < len(argv):
            return os.path.abspath(argv[i + 1])
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return default_install_dir()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    args_low = {a.lower() for a in args}
    silent = bool(args_low & {"/verysilent", "/silent", "/s", "--silent"})
    delete_db = "--delete-db" in args_low
    is_worker = "--uninstall-worker" in args_low
    target_dir = _resolve_target_dir(args)

    if not is_worker:
        if not silent:
            ans = _msgbox(
                f"Are you sure you want to completely remove {APP_NAME} v{APP_VERSION} "
                f"and all of its shortcuts and components?",
                f"Uninstall {APP_NAME}",
                _MB_YESNO | _MB_ICONQUESTION | _MB_DEFBUTTON2,
            )
            if ans != _IDYES:
                return 0

            db_file = os.path.join(default_db_dir(), "hyper_video.db")
            if os.path.exists(db_file):
                db_ans = _msgbox(
                    "Do you also want to delete all saved user data across all 11 apps in hyper_video.db?\n\n"
                    'Select "Yes" to remove all user data, or "No" to keep it for future reinstalls.',
                    f"{APP_NAME} User Data",
                    _MB_YESNO | _MB_ICONQUESTION | _MB_DEFBUTTON2,
                )
                delete_db = db_ans == _IDYES

        # Self-relocate to %TEMP% when frozen inside target_dir so target_dir unlocks cleanly
        if getattr(sys, "frozen", False):
            tmp_exe = os.path.join(tempfile.gettempdir(), f"HyperSetTools_Uninstall_{os.getpid()}.exe")
            try:
                shutil.copy2(sys.executable, tmp_exe)
                worker_cmd = [tmp_exe, "--uninstall-worker", f"--target={target_dir}"]
                if delete_db:
                    worker_cmd.append("--delete-db")
                if silent:
                    worker_cmd.append("/VERYSILENT")
                subprocess.Popen(
                    worker_cmd,
                    cwd=tempfile.gettempdir(),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                return 0
            except Exception:
                # Fallback to inline execution if copy fails
                pass

    unregister_installed_app(target_dir, delete_db=delete_db, silent=silent)

    if getattr(sys, "frozen", False) and is_worker and os.name == "nt":
        # Schedule delayed self-removal of the temp uninstaller executable
        exe_self = os.path.abspath(sys.executable)
        subprocess.Popen(
            ["cmd.exe", "/c", f'ping -n 3 127.0.0.1 >nul & del /f /q "{exe_self}"'],
            cwd=tempfile.gettempdir(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )

    if not silent:
        _msgbox(
            f"{APP_NAME} v{APP_VERSION} was successfully removed from your computer.",
            f"{APP_NAME} Uninstall",
            _MB_OK | _MB_ICONINFORMATION,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

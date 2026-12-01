"""Process execution utilities to guarantee clean, cross-platform execution
with zero command prompt window flickers on Windows and native helpers on Linux/macOS.
"""

from __future__ import annotations
import os
import sys
import shutil
import subprocess
from typing import Optional, List, Any, Tuple

def get_silent_flags() -> Tuple[int, Optional[Any]]:
    """Return creationflags and startupinfo configured to completely hide console windows on Windows."""
    creationflags = 0
    startupinfo = None
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0  # SW_HIDE
    return creationflags, startupinfo

def run_silent(
    cmd: List[str],
    timeout: Optional[float] = None,
    text: bool = True,
    **kwargs: Any
) -> subprocess.CompletedProcess:
    """Execute a subprocess quietly with no console window flashing on Windows."""
    creationflags, startupinfo = get_silent_flags()

    if os.name == "nt":
        # Merge creationflags if caller passed any
        existing_flags = kwargs.pop("creationflags", 0)
        flags = existing_flags | creationflags

        existing_si = kwargs.pop("startupinfo", None)
        si = existing_si or startupinfo

        return subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            text=text,
            creationflags=flags,
            startupinfo=si,
            **kwargs
        )

    kwargs.pop("creationflags", None)
    kwargs.pop("startupinfo", None)
    return subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        text=text,
        **kwargs
    )

def open_path(path: str) -> bool:
    """Open a file, folder, or script using the native OS shell (Windows/macOS/Linux)."""
    if not path:
        return False
    try:
        if os.name == "nt":
            os.startfile(path)
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", path], start_new_session=True)
            return True
        subprocess.Popen(["xdg-open", path], start_new_session=True)
        return True
    except Exception:
        return False

def find_ffmpeg_binary(bin_name: str = "ffmpeg") -> str:
    """Find the best available ffmpeg or ffprobe binary across PATH, app bundle, Homebrew, and WinGet."""
    # 1. Check system PATH
    found = shutil.which(bin_name)
    if found and os.path.exists(found):
        return found

    if os.name == "nt":
        exe_name = f"{bin_name}.exe" if not bin_name.endswith(".exe") else bin_name
    else:
        exe_name = bin_name[:-4] if bin_name.endswith(".exe") else bin_name

    # 2. Check directory of current running executable, bundle, or script
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    app_dirs = [
        exe_dir,
        os.path.dirname(os.path.abspath(__file__)),
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    ]
    if hasattr(sys, "_MEIPASS"):
        app_dirs.insert(0, sys._MEIPASS)
    if sys.platform == "darwin":
        # Support macOS .app bundle Contents/Resources & Contents/MacOS
        app_dirs.append(os.path.abspath(os.path.join(exe_dir, "..", "Resources")))

    for d in app_dirs:
        for rel in (exe_name, os.path.join("ffmpeg", "bin", exe_name), os.path.join("ffmpeg", exe_name)):
            candidate = os.path.join(d, rel)
            if os.path.isfile(candidate):
                return candidate

    # 3. Check OS-specific standard install locations
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            winget_path = os.path.join(local_app_data, "Microsoft", "WinGet", "Links", exe_name)
            if os.path.isfile(winget_path):
                return winget_path
    else:
        posix_dirs = [
            "/opt/homebrew/bin",  # Apple Silicon Homebrew
            "/usr/local/bin",     # Intel macOS Homebrew / Linux local
            "/usr/bin",
            "/snap/bin",
            os.path.expanduser("~/.local/bin"),
            "/opt/HyperSetTools/ffmpeg",
        ]
        for d in posix_dirs:
            candidate = os.path.join(d, exe_name)
            if os.path.isfile(candidate):
                return candidate

    # Fallback to bare command name
    return exe_name

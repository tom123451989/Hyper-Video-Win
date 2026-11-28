"""Process execution utilities to guarantee 100% silent execution
with zero command prompt window flickers on Windows.
"""

from __future__ import annotations
import os
import subprocess
from typing import Optional, List, Any, Tuple

def get_silent_flags() -> Tuple[int, Optional[subprocess.STARTUPINFO]]:
    """Return creationflags and startupinfo configured to completely hide console windows."""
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

def find_ffmpeg_binary(bin_name: str = "ffmpeg") -> str:
    """Find the best available ffmpeg or ffprobe binary path across system PATH, app dir, and winget."""
    import shutil
    import sys
    
    # 1. Check system PATH
    found = shutil.which(bin_name)
    if found and os.path.exists(found):
        return found
        
    exe_name = f"{bin_name}.exe" if not bin_name.endswith(".exe") else bin_name
    
    # 2. Check directory of current running executable or script
    app_dirs = [
        os.path.dirname(os.path.abspath(sys.argv[0])),
        os.path.dirname(os.path.abspath(__file__)),
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ]
    if hasattr(sys, "_MEIPASS"):
        app_dirs.insert(0, sys._MEIPASS)
        
    for d in app_dirs:
        candidate = os.path.join(d, exe_name)
        if os.path.isfile(candidate):
            return candidate
        candidate_bin = os.path.join(d, "ffmpeg", "bin", exe_name)
        if os.path.isfile(candidate_bin):
            return candidate_bin

    # 3. Check standard WinGet link location
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        winget_path = os.path.join(local_app_data, "Microsoft", "WinGet", "Links", exe_name)
        if os.path.isfile(winget_path):
            return winget_path

    # Fallback to bare command name
    return bin_name

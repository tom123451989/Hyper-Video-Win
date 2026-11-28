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

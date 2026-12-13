"""One-Click Release Automation Script for Hyper Set Tools v4.0.0 Aurora Studio (Windows).

Builds:
  1. Multi-resolution icon (resources/icon.ico, resources/icon.png)
  2. PE version metadata (build/file_version_info.txt & setup_version_info.txt)
  3. Main application --onedir bundle via PyInstaller -> dist/HyperVideoWin/
  4. Silent Inno Setup 7 backend payload -> build/HyperSetTools_InnoPayload.exe
  5. Standalone Frameless Windows 11 Setup Bootstrapper -> release/HyperSetTools_Setup.exe
  6. Portable Windows x64 archive -> release/HyperSetTools_Win64_Portable.zip
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
VERSION = "4.0.0"
VERSION_TUPLE = (4, 0, 0, 0)


def _run(cmd: list[str], cwd: str = ROOT) -> None:
    print(f">>> Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {proc.returncode}: {' '.join(cmd)}")


def _write_pe_version_file(dest_path: str, original_filename: str, description: str) -> None:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    v1, v2, v3, v4 = VERSION_TUPLE
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({v1}, {v2}, {v3}, {v4}),
    prodvers=({v1}, {v2}, {v3}, {v4}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Chotu TPP'),
          StringStruct('FileDescription', '{description}'),
          StringStruct('FileVersion', '{VERSION}.0'),
          StringStruct('InternalName', '{os.path.splitext(original_filename)[0]}'),
          StringStruct('LegalCopyright', 'Copyright (c) Chotu TPP'),
          StringStruct('OriginalFilename', '{original_filename}'),
          StringStruct('ProductName', 'Hyper Set Tools'),
          StringStruct('ProductVersion', '{VERSION}.0')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    with open(dest_path, "w", encoding="utf-8") as f:
        f.write(content)


def _find_iscc() -> str:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found and os.path.exists(found):
        return found
    for cand in (
        r"C:\Program Files\Inno Setup 7\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    ):
        if os.path.exists(cand):
            return cand
    raise FileNotFoundError("Inno Setup compiler (ISCC.exe) not found.")


def _dir_size(path: str) -> int:
    total = 0
    for dp, _, fns in os.walk(path):
        for fn in fns:
            p = os.path.join(dp, fn)
            if os.path.isfile(p):
                total += os.path.getsize(p)
    return total


def main() -> None:
    os.chdir(ROOT)
    print(f"=== Building Hyper Set Tools v{VERSION} Windows Release ===")

    # 1. Verify / generate multi-resolution icon
    _run([sys.executable, "create_icon.py"])

    # 2. Generate PE Version Resource files
    _write_pe_version_file(
        os.path.join(ROOT, "build", "file_version_info.txt"),
        "HyperVideoWin.exe",
        "Hyper Set Tools - 11-in-1 Desktop Media, Mantra & Productivity Suite",
    )
    _write_pe_version_file(
        os.path.join(ROOT, "build", "setup_version_info.txt"),
        "HyperSetTools_Setup.exe",
        "Hyper Set Tools Windows 11 Installer",
    )

    # 3. Build --onedir Main Application
    dist_app_dir = os.path.join(ROOT, "dist", "HyperVideoWin")
    if os.path.exists(dist_app_dir):
        shutil.rmtree(dist_app_dir, ignore_errors=True)
    _run([sys.executable, "-m", "PyInstaller", "--clean", "-y", "HyperVideoWin.spec"])
    main_exe = os.path.join(dist_app_dir, "HyperVideoWin.exe")
    if not os.path.isfile(main_exe):
        raise FileNotFoundError(f"Expected --onedir executable not found: {main_exe}")

    # 4. Write uncompressed footprint telemetry for smooth installer progress bar
    expected_bytes = _dir_size(dist_app_dir) + 120_000_000  # incl. ffmpeg + bundled source
    with open(os.path.join(ROOT, "build", "payload_meta.json"), "w", encoding="utf-8") as f:
        json.dump({"version": VERSION, "expected_bytes": expected_bytes}, f, indent=2)

    # 5. Compile Silent Inno Setup Payload
    iscc = _find_iscc()
    _run([iscc, "installer.iss"])
    payload_exe = os.path.join(ROOT, "build", "HyperSetTools_InnoPayload.exe")
    if not os.path.isfile(payload_exe):
        raise FileNotFoundError(f"Inno Setup payload not generated: {payload_exe}")

    # 6. Build Standalone Frameless Windows 11 Custom Installer Bootstrapper
    release_dir = os.path.join(ROOT, "release")
    os.makedirs(release_dir, exist_ok=True)
    _run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "-y",
            "--distpath",
            release_dir,
            os.path.join("installer_app", "SetupBootstrapper.spec"),
        ]
    )
    setup_out = os.path.join(release_dir, "HyperSetTools_Setup.exe")
    if not os.path.isfile(setup_out):
        raise FileNotFoundError(f"Final custom installer not found: {setup_out}")

    # Keep root convenience copy synced cleanly for GitHub workflows & direct access
    shutil.copy2(setup_out, os.path.join(ROOT, "HyperSetTools_Setup.exe"))

    # 7. Package Portable Win64 Zip
    portable_zip = os.path.join(release_dir, "HyperSetTools_Win64_Portable.zip")
    with zipfile.ZipFile(portable_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dp, _, fns in os.walk(dist_app_dir):
            for fn in fns:
                fp = os.path.join(dp, fn)
                arc = os.path.relpath(fp, os.path.join(ROOT, "dist"))
                zf.write(fp, arc)
        for ff in ("ffmpeg.exe", "ffprobe.exe"):
            ffp = os.path.join(ROOT, "vendor", "ffmpeg", ff)
            if os.path.isfile(ffp):
                zf.write(ffp, os.path.join("HyperVideoWin", ff))

    print("\n=== BUILD SUCCESSFUL ===")
    print(f"  --onedir App : {main_exe}")
    print(f"  Setup Exe    : {setup_out} ({os.path.getsize(setup_out) / (1024 * 1024):.1f} MB)")
    print(f"  Portable Zip : {portable_zip} ({os.path.getsize(portable_zip) / (1024 * 1024):.1f} MB)")


if __name__ == "__main__":
    main()

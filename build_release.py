"""One-Click Release Automation Script for Hyper Set Tools v7.0.0 Prism Workspace OS (Windows x64 & ARM64).

Builds:
  1. Multi-resolution icon (resources/icon.ico, resources/icon.png)
  2. PE version metadata (build/file_version_info.txt, uninstall_version_info.txt, setup_version_info.txt)
  3. Main application --onedir bundle via PyInstaller -> dist/HyperVideoWin/
  4. Native Windows uninstaller -> build/HyperSetTools_Uninstall.exe
  5. Single-pass payload archive -> build/HyperSetTools_Payload.zip & payload_meta.json
  6. Standalone Frameless Windows 11 Setup Bootstrapper -> release/HyperSetTools[_WinARM64]_Setup.exe
  7. Portable Windows archive -> release/HyperSetTools_Win64_Portable.zip / WinARM64_Portable.zip
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
VERSION = "7.0.0"
VERSION_TUPLE = (7, 0, 0, 0)


def resolve_target_arch(arch_arg: str = "") -> str:
    val = (arch_arg or "").strip().lower()
    if val in ("arm64", "aarch64"):
        return "arm64"
    if val in ("x64", "amd64", "x86_64"):
        return "x64"
    return "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"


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


def _add_dir_to_zip(zf: zipfile.ZipFile, src_dir: str, arc_prefix: str = "") -> tuple[int, int]:
    total_bytes = 0
    total_files = 0
    for dp, dns, fns in os.walk(src_dir):
        dns[:] = [d for d in dns if d != "__pycache__"]
        for fn in fns:
            if fn.endswith((".pyc", ".pyo")):
                continue
            fp = os.path.join(dp, fn)
            if not os.path.isfile(fp):
                continue
            rel = os.path.relpath(fp, src_dir)
            arc = os.path.join(arc_prefix, rel) if arc_prefix else rel
            zf.write(fp, arc.replace("\\", "/"))
            total_bytes += os.path.getsize(fp)
            total_files += 1
    return total_bytes, total_files


def _build_payload_archive(dist_app_dir: str, uninstall_exe: str, out_zip: str) -> tuple[int, int]:
    total_bytes = 0
    total_files = 0
    os.makedirs(os.path.dirname(out_zip), exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as zf:
        def add_file(src_path: str, arc_path: str) -> None:
            nonlocal total_bytes, total_files
            if os.path.isfile(src_path):
                zf.write(src_path, arc_path.replace("\\", "/"))
                total_bytes += os.path.getsize(src_path)
                total_files += 1

        # Main --onedir application runtime
        b, n = _add_dir_to_zip(zf, dist_app_dir, "")
        total_bytes += b
        total_files += n

        # Native uninstaller & FFmpeg binaries
        add_file(uninstall_exe, os.path.basename(uninstall_exe))
        for ff in ("ffmpeg.exe", "ffprobe.exe"):
            add_file(os.path.join(ROOT, "vendor", "ffmpeg", ff), ff)

        add_file(os.path.join(ROOT, "resources", "icon.ico"), "resources/icon.ico")
        add_file(os.path.join(ROOT, "resources", "icon.png"), "resources/icon.png")
        app_icons_dir = os.path.join(ROOT, "resources", "app_icons")
        if os.path.isdir(app_icons_dir):
            for fn in sorted(os.listdir(app_icons_dir)):
                if fn.lower().endswith(".ico"):
                    add_file(os.path.join(app_icons_dir, fn), f"resources/app_icons/{fn}")
        add_file(os.path.join(ROOT, "docs", "USER_GUIDE.html"), "docs/USER_GUIDE.html")
        add_file(os.path.join(ROOT, "setup_environment.bat"), "setup_environment.bat")

        # Bundled developer source tree ({app}/source)
        root_source_files = (
            "main.py",
            "HyperVideoWin.spec",
            "build_release.py",
            "installer.iss",
            "create_icon.py",
            "run_app.bat",
            "setup_environment.bat",
            "README.md",
            "DESIGN.md",
            "requirements.txt",
            "install_linux.sh",
            "install_macos.command",
            "Multi_Round_Video_Speed_Up_+_Join.ipynb",
        )
        for rel in root_source_files:
            add_file(os.path.join(ROOT, rel), f"source/{rel}")
        for sub_dir in ("core", "gui", "installer_app", "tests", "linux", "macos", "docs", "resources"):
            sub_path = os.path.join(ROOT, sub_dir)
            if os.path.isdir(sub_path):
                b, n = _add_dir_to_zip(zf, sub_path, f"source/{sub_dir}")
                total_bytes += b
                total_files += n

    return total_bytes, total_files


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build Hyper Set Tools Windows release")
    parser.add_argument("--arch", default="", choices=("", "x64", "arm64", "amd64", "aarch64"))
    args = parser.parse_args(argv)
    arch = resolve_target_arch(args.arch)
    setup_name = "HyperSetTools_WinARM64_Setup.exe" if arch == "arm64" else "HyperSetTools_Setup.exe"
    portable_name = "HyperSetTools_WinARM64_Portable.zip" if arch == "arm64" else "HyperSetTools_Win64_Portable.zip"

    os.chdir(ROOT)
    print(f"=== Building Hyper Set Tools v{VERSION} Windows ({arch.upper()}) Release ===")

    # 1. Verify / generate multi-resolution icon
    _run([sys.executable, "create_icon.py"])

    # 2. Generate PE Version Resource files
    _write_pe_version_file(
        os.path.join(ROOT, "build", "file_version_info.txt"),
        "HyperVideoWin.exe",
        "Hyper Set Tools - 11-in-1 Desktop Media, Mantra & Productivity Suite",
    )
    _write_pe_version_file(
        os.path.join(ROOT, "build", "uninstall_version_info.txt"),
        "HyperSetTools_Uninstall.exe",
        "Hyper Set Tools Uninstaller",
    )
    _write_pe_version_file(
        os.path.join(ROOT, "build", "setup_version_info.txt"),
        setup_name,
        f"Hyper Set Tools Windows 11 ({arch.upper()}) Installer",
    )

    # 3. Build --onedir Main Application
    dist_app_dir = os.path.join(ROOT, "dist", "HyperVideoWin")
    if os.path.exists(dist_app_dir):
        shutil.rmtree(dist_app_dir, ignore_errors=True)
    _run([sys.executable, "-m", "PyInstaller", "--clean", "-y", "HyperVideoWin.spec"])
    main_exe = os.path.join(dist_app_dir, "HyperVideoWin.exe")
    if not os.path.isfile(main_exe):
        raise FileNotFoundError(f"Expected --onedir executable not found: {main_exe}")

    # 4. Build Lightweight Native Windows Uninstaller
    build_dir = os.path.join(ROOT, "build")
    os.makedirs(build_dir, exist_ok=True)
    _run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "-y",
            "--distpath",
            build_dir,
            os.path.join("installer_app", "Uninstaller.spec"),
        ]
    )
    uninstall_exe = os.path.join(build_dir, "HyperSetTools_Uninstall.exe")
    if not os.path.isfile(uninstall_exe):
        raise FileNotFoundError(f"Native uninstaller not generated: {uninstall_exe}")

    # 5. Package Single-Pass Payload Archive & Exact Byte Telemetry
    payload_zip = os.path.join(build_dir, "HyperSetTools_Payload.zip")
    expected_bytes, total_files = _build_payload_archive(dist_app_dir, uninstall_exe, payload_zip)
    with open(os.path.join(build_dir, "payload_meta.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"version": VERSION, "arch": arch, "expected_bytes": expected_bytes, "total_files": total_files},
            f,
            indent=2,
        )
    print(f">>> Payload archive ready: {payload_zip} ({total_files:,} files, {expected_bytes / (1024 * 1024):.1f} MB uncompressed)")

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
    built_setup = os.path.join(release_dir, "HyperSetTools_Setup.exe")
    if not os.path.isfile(built_setup):
        raise FileNotFoundError(f"Final custom installer not found: {built_setup}")

    setup_out = os.path.join(release_dir, setup_name)
    if os.path.abspath(built_setup) != os.path.abspath(setup_out):
        os.replace(built_setup, setup_out)

    # Keep root convenience copy synced cleanly for GitHub workflows & direct access
    shutil.copy2(setup_out, os.path.join(ROOT, setup_name))

    # 7. Package Portable Archive
    portable_zip = os.path.join(release_dir, portable_name)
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

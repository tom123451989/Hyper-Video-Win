"""Windows 10/11 native shell integration, shortcuts, PATH & registry helpers."""

from __future__ import annotations

import ctypes
import datetime
import os
import shutil
import subprocess
import sys
from typing import Iterable, Optional

if os.name == "nt":
    import winreg
else:  # pragma: no cover - non-Windows stubs for CI unit tests
    winreg = None  # type: ignore[assignment]

APP_NAME = "Hyper Set Tools"
APP_VERSION = "6.0.0"
APP_PUBLISHER = "Chotu TPP"
APP_EXE_NAME = "HyperVideoWin.exe"
UNINSTALL_EXE_NAME = "HyperSetTools_Uninstall.exe"
APP_USER_MODEL_ID = "HyperVideoWin.Production.Windows11.App"
APP_GUID = "{B58F8D69-823E-4B7C-901D-2879E3352A89}"
UNINSTALL_REG_SUBKEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_GUID}_is1"
LEGACY_UNINSTALL_SUBKEYS = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall\HyperVideoWin",
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall\HyperSetTools",
)


def default_install_dir() -> str:
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(local, "Programs", APP_NAME)


def default_db_dir() -> str:
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(local, "HyperVideoWin")


def _desktop_dir() -> str:
    if os.name == "nt":
        try:
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY = 0x0010
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def desktop_shortcut_path() -> str:
    return os.path.join(_desktop_dir(), f"{APP_NAME}.lnk")


def start_menu_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", APP_NAME)


def start_menu_apps_dir() -> str:
    return os.path.join(start_menu_dir(), "Apps")


def quick_launch_shortcut_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "Microsoft", "Internet Explorer", "Quick Launch", f"{APP_NAME}.lnk")


def stop_running_app() -> None:
    if os.name != "nt":
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", APP_EXE_NAME],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            timeout=10,
        )
    except Exception:
        pass


def clean_previous_install_files(target_dir: str) -> None:
    """Clean old binary/source files cleanly while keeping any stray .db files intact."""
    if not os.path.isdir(target_dir):
        return
    for sub in ("source", "_internal"):
        sub_p = os.path.join(target_dir, sub)
        if os.path.isdir(sub_p):
            shutil.rmtree(sub_p, ignore_errors=True)
    try:
        for entry in os.scandir(target_dir):
            if entry.is_file() and ".db" not in entry.name.lower():
                try:
                    os.remove(entry.path)
                except OSError:
                    pass
    except OSError:
        pass


def delete_user_database() -> None:
    db_dir = default_db_dir()
    db_file = os.path.join(db_dir, "hyper_video.db")
    for candidate in (db_file, db_file + "-wal", db_file + "-shm"):
        if os.path.exists(candidate):
            try:
                os.remove(candidate)
            except OSError:
                pass


if os.name == "nt":
    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, s: str) -> "_GUID":
            import uuid

            u = uuid.UUID(s)
            d4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
            return cls(u.time_low, u.time_mid, u.time_hi_version, d4)


    class _PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_uint32)]


    class _PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_uint16),
            ("wReserved1", ctypes.c_uint16),
            ("wReserved2", ctypes.c_uint16),
            ("wReserved3", ctypes.c_uint16),
            ("pwszVal", ctypes.c_wchar_p),
            ("padding", ctypes.c_uint64),
        ]


def _com_vtable_fn(ptr: ctypes.c_void_p, index: int, restype, *argtypes):
    vtable = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtable[index])


def create_windows_shortcut(
    lnk_path: str,
    target_path: str,
    working_dir: Optional[str] = None,
    icon_path: Optional[str] = None,
    description: str = "",
    app_user_model_id: Optional[str] = None,
    arguments: str = "",
) -> None:
    """Create a Windows .lnk shortcut via COM IShellLinkW + IPersistFile + AppUserModelID."""
    os.makedirs(os.path.dirname(lnk_path), exist_ok=True)
    if os.name != "nt":
        return

    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    shell_link = ctypes.c_void_p()
    persist_file = ctypes.c_void_p()
    prop_store = ctypes.c_void_p()
    try:
        clsid_shell_link = _GUID.from_str("{00021401-0000-0000-C000-000000000046}")
        iid_ishell_link_w = _GUID.from_str("{000214F9-0000-0000-C000-000000000046}")
        iid_ipersist_file = _GUID.from_str("{0000010b-0000-0000-C000-000000000046}")
        iid_iprop_store = _GUID.from_str("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")

        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid_shell_link),
            None,
            1,  # CLSCTX_INPROC_SERVER
            ctypes.byref(iid_ishell_link_w),
            ctypes.byref(shell_link),
        )
        if hr != 0 or not shell_link.value:
            raise OSError(f"CoCreateInstance CLSID_ShellLink failed: 0x{hr & 0xFFFFFFFF:08X}")

        # IShellLinkW::SetPath (vtable 20)
        set_path = _com_vtable_fn(shell_link, 20, ctypes.c_long, ctypes.c_wchar_p)
        set_path(shell_link, target_path)

        if arguments:
            # IShellLinkW::SetArguments (vtable 11)
            set_args = _com_vtable_fn(shell_link, 11, ctypes.c_long, ctypes.c_wchar_p)
            set_args(shell_link, arguments)

        if working_dir:
            set_wd = _com_vtable_fn(shell_link, 9, ctypes.c_long, ctypes.c_wchar_p)
            set_wd(shell_link, working_dir)

        if icon_path and os.path.exists(icon_path):
            set_icon = _com_vtable_fn(shell_link, 17, ctypes.c_long, ctypes.c_wchar_p, ctypes.c_int)
            set_icon(shell_link, icon_path, 0)

        if description:
            set_desc = _com_vtable_fn(shell_link, 7, ctypes.c_long, ctypes.c_wchar_p)
            set_desc(shell_link, description)

        # QueryInterface (vtable 0)
        qi = _com_vtable_fn(shell_link, 0, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))

        if app_user_model_id:
            if qi(shell_link, ctypes.byref(iid_iprop_store), ctypes.byref(prop_store)) == 0 and prop_store.value:
                pkey = _PROPERTYKEY(_GUID.from_str("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5)
                pv = _PROPVARIANT()
                pv.vt = 31  # VT_LPWSTR
                pv.pwszVal = app_user_model_id
                set_val = _com_vtable_fn(
                    prop_store, 6, ctypes.c_long, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)
                )
                set_val(prop_store, ctypes.byref(pkey), ctypes.byref(pv))
                commit = _com_vtable_fn(prop_store, 7, ctypes.c_long)
                commit(prop_store)

        hr_pf = qi(shell_link, ctypes.byref(iid_ipersist_file), ctypes.byref(persist_file))
        if hr_pf != 0 or not persist_file.value:
            raise OSError(f"QueryInterface IPersistFile failed: 0x{hr_pf & 0xFFFFFFFF:08X}")
        save_fn = _com_vtable_fn(persist_file, 6, ctypes.c_long, ctypes.c_wchar_p, ctypes.c_int)
        hr_save = save_fn(persist_file, lnk_path, 1)
        if hr_save != 0:
            raise OSError(f"IPersistFile::Save failed: 0x{hr_save & 0xFFFFFFFF:08X}")
    finally:
        for obj in (prop_store, persist_file, shell_link):
            if obj.value:
                rel = _com_vtable_fn(obj, 2, ctypes.c_ulong)
                rel(obj)
        ole32.CoUninitialize()


def _broadcast_env_change() -> None:
    if os.name != "nt":
        return
    try:
        # WM_SETTINGCHANGE = 0x001A, HWND_BROADCAST = 0xFFFF, SMTO_ABORTIFHUNG = 0x0002
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 2000, None)
    except Exception:
        pass


def update_user_path(target_dir: str, add: bool = True) -> None:
    if os.name != "nt" or winreg is None:
        return
    norm_target = os.path.normpath(target_dir).rstrip("\\")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            try:
                cur_val, reg_type = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                cur_val, reg_type = "", winreg.REG_EXPAND_SZ
            parts = [p for p in str(cur_val).split(";") if p.strip()]
            filtered = [p for p in parts if os.path.normpath(p).rstrip("\\").lower() != norm_target.lower()]
            if add:
                filtered.append(norm_target)
            new_val = ";".join(filtered)
            if new_val != cur_val:
                winreg.SetValueEx(
                    key,
                    "Path",
                    0,
                    reg_type if reg_type in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else winreg.REG_EXPAND_SZ,
                    new_val,
                )
                _broadcast_env_change()
    except OSError:
        pass


def _find_stale_hklm_uninstall_entries() -> list[tuple[str, int, str]]:
    """Return list of (subkey, wow_flag, reg_view_arg) found under HKLM Uninstall."""
    if os.name != "nt" or winreg is None:
        return []
    wow64 = getattr(winreg, "KEY_WOW64_64KEY", 0x0100)
    wow32 = getattr(winreg, "KEY_WOW64_32KEY", 0x0200)
    base = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    known_tails = {s.rsplit("\\", 1)[-1].lower() for s in (UNINSTALL_REG_SUBKEY, *LEGACY_UNINSTALL_SUBKEYS)}
    found: list[tuple[str, int, str]] = []
    seen: set[tuple[str, str]] = set()

    for wow_flag, reg_arg in ((wow64, "/reg:64"), (wow32, "/reg:32")):
        try:
            bk = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0, winreg.KEY_READ | wow_flag)
        except OSError:
            continue
        with bk:
            try:
                num_sub = winreg.QueryInfoKey(bk)[0]
            except OSError:
                num_sub = 0
            for i in range(num_sub):
                try:
                    sub_tail = winreg.EnumKey(bk, i)
                except OSError:
                    continue
                matched = sub_tail.lower() in known_tails
                if not matched:
                    try:
                        with winreg.OpenKey(bk, sub_tail, 0, winreg.KEY_READ) as sk:
                            dn, _ = winreg.QueryValueEx(sk, "DisplayName")
                            dn_low = str(dn).strip().lower()
                            if dn_low.startswith("hyper set tools") or dn_low.startswith("hypervideo win"):
                                matched = True
                    except OSError:
                        pass
                if matched:
                    full_sub = f"{base}\\{sub_tail}"
                    if (full_sub.lower(), reg_arg) not in seen:
                        seen.add((full_sub.lower(), reg_arg))
                        found.append((full_sub, wow_flag, reg_arg))
    return found


def cleanup_stale_hklm_uninstall_entries(allow_elevation: bool = True) -> bool:
    """Delete stale HKLM Uninstall keys (e.g. old Inno Setup installs) so Programs & Features shows 1 entry."""
    entries = _find_stale_hklm_uninstall_entries()
    if not entries or winreg is None:
        return True

    remaining: list[tuple[str, str]] = []
    for full_sub, wow_flag, reg_arg in entries:
        try:
            winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, full_sub, wow_flag, 0)
        except OSError:
            remaining.append((full_sub, reg_arg))

    if not remaining:
        return True
    if not allow_elevation or os.name != "nt":
        return False

    # Run one elevated cmd.exe /c reg delete chain via ShellExecuteExW so only 1 UAC prompt appears
    delete_cmds = " & ".join(f'reg delete "HKLM\\{sub}" /f {reg_arg}' for sub, reg_arg in remaining)
    try:
        class _SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint32),
                ("fMask", ctypes.c_ulong),
                ("hwnd", ctypes.c_void_p),
                ("lpVerb", ctypes.c_wchar_p),
                ("lpFile", ctypes.c_wchar_p),
                ("lpParameters", ctypes.c_wchar_p),
                ("lpDirectory", ctypes.c_wchar_p),
                ("nShow", ctypes.c_int),
                ("hInstApp", ctypes.c_void_p),
                ("lpIDList", ctypes.c_void_p),
                ("lpClass", ctypes.c_wchar_p),
                ("hkeyClass", ctypes.c_void_p),
                ("dwHotKey", ctypes.c_uint32),
                ("hMonitor", ctypes.c_void_p),
                ("hProcess", ctypes.c_void_p),
            ]

        sei = _SHELLEXECUTEINFOW()
        sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
        sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
        sei.lpVerb = "runas"
        sei.lpFile = "cmd.exe"
        sei.lpParameters = f"/c {delete_cmds}"
        sei.nShow = 0  # SW_HIDE
        if ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)) and sei.hProcess:
            ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 15000)
            ctypes.windll.kernel32.CloseHandle(sei.hProcess)
    except Exception:
        return False

    return len(_find_stale_hklm_uninstall_entries()) == 0


_DEFAULT_APP_SHORTCUTS: tuple[tuple[str, str], ...] = (
    ("hypervideo", "HyperVideo Win"),
    ("mp4auto", "MP4Auto Processor"),
    ("renamer", "HyperBatch Renamer"),
    ("textwriter", "Text Writer"),
    ("mantrajaap", "Mantra Jaap"),
    ("spreadsheet", "HyperSheets Grid"),
    ("mc6", "Hyper Mantra Counter"),
    ("vl1", "MP4 Grid Player (1–10K)"),
    ("pdfviewer4", "PDF Thumbnail Viewer"),
    ("500i", "500x Image Grid"),
    ("loop100", "100x Audio Looper"),
)


def _iter_workspace_shortcut_specs() -> list[tuple[str, str]]:
    try:
        from gui.workspace_registry import WORKSPACE_SPECS

        return [(s.key, s.title) for s in WORKSPACE_SPECS]
    except Exception:
        return list(_DEFAULT_APP_SHORTCUTS)


def _safe_shortcut_name(title: str, fallback: str) -> str:
    cleaned = "".join(ch if ch not in '<>:"/\\|?*' else "-" for ch in (title or "").strip())
    cleaned = cleaned.strip(" .")
    return cleaned or fallback


def create_app_shortcut(
    target_dir: str,
    app_key: str,
    title: str,
    location: str = "desktop",
    icon_path: Optional[str] = None,
    app_user_model_id: str = APP_USER_MODEL_ID,
) -> str:
    """Create a Desktop or Start Menu Apps .lnk shortcut launching ``--app <app_key>``."""
    exe_candidate = os.path.join(target_dir, APP_EXE_NAME)
    main_py = os.path.join(target_dir, "main.py")
    if os.path.isfile(exe_candidate):
        launch_exe = exe_candidate
        launch_args = f"--app {app_key}"
    elif os.path.isfile(main_py):
        launch_exe = sys.executable
        launch_args = f'"{main_py}" --app {app_key}'
    else:
        launch_exe = exe_candidate
        launch_args = f"--app {app_key}"

    resolved_icon = icon_path
    if not resolved_icon:
        icon_candidates = (
            os.path.join(target_dir, "resources", "app_icons", f"{app_key}.ico"),
            os.path.join(target_dir, "_internal", "resources", "app_icons", f"{app_key}.ico"),
            os.path.join(target_dir, "resources", "icon.ico"),
            os.path.join(target_dir, "_internal", "resources", "icon.ico"),
        )
        resolved_icon = next((p for p in icon_candidates if os.path.exists(p)), launch_exe)

    loc = (location or "desktop").strip().lower()
    base_dir = start_menu_apps_dir() if loc in ("startmenu", "start_menu", "apps") else _desktop_dir()
    lnk_path = os.path.join(base_dir, f"{_safe_shortcut_name(title, app_key)}.lnk")
    create_windows_shortcut(
        lnk_path,
        launch_exe,
        working_dir=target_dir,
        icon_path=resolved_icon,
        description=f"{title} ({APP_NAME})",
        app_user_model_id=app_user_model_id,
        arguments=launch_args,
    )
    return lnk_path


def register_installed_app(
    target_dir: str,
    total_bytes: int,
    desktop: bool,
    startmenu: bool,
    add_path: bool,
    app_shortcuts: bool = False,
) -> None:
    """Create Start Menu/Desktop shortcuts, update PATH, and register Windows Installed Apps."""
    exe_path = os.path.join(target_dir, APP_EXE_NAME)
    icon_path = os.path.join(target_dir, "resources", "icon.ico")
    if not os.path.exists(icon_path):
        icon_path = exe_path
    uninstall_exe = os.path.join(target_dir, UNINSTALL_EXE_NAME)

    if desktop:
        create_windows_shortcut(
            desktop_shortcut_path(),
            exe_path,
            working_dir=target_dir,
            icon_path=icon_path,
            description=f"{APP_NAME} v{APP_VERSION}",
            app_user_model_id=APP_USER_MODEL_ID,
        )

    if startmenu:
        sm_dir = start_menu_dir()
        create_windows_shortcut(
            os.path.join(sm_dir, f"{APP_NAME}.lnk"),
            exe_path,
            working_dir=target_dir,
            icon_path=icon_path,
            description=f"{APP_NAME} v{APP_VERSION}",
            app_user_model_id=APP_USER_MODEL_ID,
        )
        guide_path = os.path.join(target_dir, "docs", "USER_GUIDE.html")
        if os.path.exists(guide_path):
            create_windows_shortcut(
                os.path.join(sm_dir, f"{APP_NAME} User Guide.lnk"),
                guide_path,
                working_dir=os.path.dirname(guide_path),
                description=f"{APP_NAME} User Guide",
            )
        src_dir = os.path.join(target_dir, "source")
        if os.path.isdir(src_dir):
            create_windows_shortcut(
                os.path.join(sm_dir, f"{APP_NAME} Source Code.lnk"),
                src_dir,
                working_dir=src_dir,
                description=f"{APP_NAME} Source Code",
            )

    if app_shortcuts:
        for app_key, app_title in _iter_workspace_shortcut_specs():
            create_app_shortcut(
                target_dir,
                app_key=app_key,
                title=app_title,
                location="startmenu",
                app_user_model_id=APP_USER_MODEL_ID,
            )

    if add_path:
        update_user_path(target_dir, add=True)

    if os.name == "nt" and winreg is not None:
        # Clean legacy/duplicate entries in both HKCU and stale HKLM Inno installs
        for old_key in LEGACY_UNINSTALL_SUBKEYS:
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, old_key)
            except OSError:
                pass
        cleanup_stale_hklm_uninstall_entries(allow_elevation=True)

        estimated_kb = max(1024, int(total_bytes // 1024))
        install_date = datetime.date.today().strftime("%Y%m%d")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_SUBKEY, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, f"{APP_NAME} v{APP_VERSION}")
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, APP_PUBLISHER)
            winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, f"{exe_path},0")
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, target_dir)
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{uninstall_exe}"')
            winreg.SetValueEx(key, "QuietUninstallString", 0, winreg.REG_SZ, f'"{uninstall_exe}" /VERYSILENT')
            winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, estimated_kb)
            winreg.SetValueEx(key, "InstallDate", 0, winreg.REG_SZ, install_date)
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


def unregister_installed_app(target_dir: str, delete_db: bool = False, silent: bool = False) -> None:
    """Remove shortcuts, PATH entry, Uninstall registry keys, app folder, and optionally DB."""
    stop_running_app()

    for path in (desktop_shortcut_path(), quick_launch_shortcut_path()):
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    sm_apps_dir = start_menu_apps_dir()
    if os.path.isdir(sm_apps_dir):
        shutil.rmtree(sm_apps_dir, ignore_errors=True)

    sm_dir = start_menu_dir()
    if os.path.isdir(sm_dir):
        shutil.rmtree(sm_dir, ignore_errors=True)

    update_user_path(target_dir, add=False)

    if os.name == "nt" and winreg is not None:
        for subkey in (UNINSTALL_REG_SUBKEY, *LEGACY_UNINSTALL_SUBKEYS):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
            except OSError:
                pass
        cleanup_stale_hklm_uninstall_entries(allow_elevation=not silent)

    if os.path.isdir(target_dir):
        shutil.rmtree(target_dir, ignore_errors=True)

    if delete_db:
        delete_user_database()
        db_dir = default_db_dir()
        try:
            if os.path.isdir(db_dir) and not os.listdir(db_dir):
                os.rmdir(db_dir)
        except OSError:
            pass

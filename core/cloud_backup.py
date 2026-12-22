"""Cloud Backup & Retrieve Engine for Hyper Set Tools.

Supports both:
1. Zero-setup Local Cloud Sync Folders (auto-detects Google Drive Desktop,
   Dropbox, OneDrive, iCloud Drive, and Custom Sync/Network folders).
2. Direct Browser OAuth2 (PKCE) & Token API integration without desktop sync
   clients: Google Drive API v3, Dropbox API v2, and WebDAV servers.

All network I/O uses Python's standard library (`urllib`, `http.server`,
`hashlib`, `xml.etree.ElementTree`) so standalone PyInstaller builds have zero
extra runtime dependencies.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import http.server
import json
import os
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.database import JobDatabase

BACKUP_FOLDER_NAME = "HyperSetTools Backups"
BACKUP_EXTENSIONS = (".db", ".sqlite", ".sqlite3", ".json")
CONFIG_SETTING_KEY = "cloud_backup_config_json"


@dataclass
class CloudProviderTarget:
    """Detected or configured cloud storage destination."""

    provider_id: str
    label: str
    kind: str  # local_folder | google_drive_api | dropbox_api | webdav
    location: str
    detected: bool = False
    hint: str = ""


@dataclass
class CloudBackupEntry:
    """Metadata describing a backup snapshot available for retrieval."""

    name: str
    remote_ref: str
    size_bytes: int
    modified_iso: str
    provider_id: str


DEFAULT_CLOUD_CONFIG: Dict[str, Any] = {
    "last_provider": "",
    "custom_folder": "",
    "auto_schedule": {
        "enabled": False,
        "interval_minutes": 60,
        "on_exit": False,
        "keep_last_n": 10,
        "format": "db",
        "last_run_iso": "",
    },
    "google_drive": {
        "client_id": "",
        "client_secret": "",
        "access_token": "",
        "refresh_token": "",
        "token_expiry": 0,
        "folder_name": BACKUP_FOLDER_NAME,
    },
    "dropbox": {
        "app_key": "",
        "access_token": "",
        "refresh_token": "",
        "token_expiry": 0,
        "folder_path": f"/{BACKUP_FOLDER_NAME}",
    },
    "webdav": {
        "url": "",
        "username": "",
        "password": "",
    },
}


def load_cloud_config(db: Optional[JobDatabase]) -> Dict[str, Any]:
    """Load persisted cloud sync configuration from JobDatabase safely."""
    cfg = json.loads(json.dumps(DEFAULT_CLOUD_CONFIG))
    if not db:
        return cfg
    raw = db.get_setting(CONFIG_SETTING_KEY, "") or ""
    if not raw:
        return cfg
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            for k in ("last_provider", "custom_folder"):
                if k in parsed and isinstance(parsed[k], str):
                    cfg[k] = parsed[k]
            for sect in ("auto_schedule", "google_drive", "dropbox", "webdav"):
                if isinstance(parsed.get(sect), dict):
                    cfg[sect].update(parsed[sect])
    except Exception:
        pass
    sched = cfg["auto_schedule"]
    sched["enabled"] = bool(sched.get("enabled", False))
    sched["on_exit"] = bool(sched.get("on_exit", False))
    try:
        sched["interval_minutes"] = max(5, min(1440, int(sched.get("interval_minutes", 60))))
    except (TypeError, ValueError):
        sched["interval_minutes"] = 60
    try:
        sched["keep_last_n"] = max(0, min(500, int(sched.get("keep_last_n", 10))))
    except (TypeError, ValueError):
        sched["keep_last_n"] = 10
    sched["format"] = "json" if str(sched.get("format") or "db").lower() == "json" else "db"
    sched["last_run_iso"] = str(sched.get("last_run_iso") or "")
    return cfg


def save_cloud_config(db: Optional[JobDatabase], cfg: Dict[str, Any]) -> None:
    """Persist cloud sync configuration into SQLite app_settings."""
    if not db:
        return
    db.set_setting(CONFIG_SETTING_KEY, json.dumps(cfg, ensure_ascii=False))


def _is_backup_filename(name: str) -> bool:
    low = (name or "").lower()
    if ".pre_import_" in low:
        return False
    return low.endswith(BACKUP_EXTENSIONS)


def _timestamp_iso(epoch_sec: float) -> str:
    try:
        dt = datetime.datetime.fromtimestamp(epoch_sec, tz=datetime.timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return ""


def _parse_dropbox_info_paths(home_dir: str, env: Dict[str, str]) -> List[str]:
    candidates = [
        os.path.join(home_dir, ".dropbox", "info.json"),
        os.path.join(env.get("LOCALAPPDATA", ""), "Dropbox", "info.json") if env.get("LOCALAPPDATA") else "",
        os.path.join(env.get("APPDATA", ""), "Dropbox", "info.json") if env.get("APPDATA") else "",
    ]
    found: List[str] = []
    for p in candidates:
        if p and os.path.isfile(p):
            try:
                data = json.loads(open(p, "r", encoding="utf-8").read())
                for acct in ("personal", "business"):
                    path_val = (data.get(acct) or {}).get("path")
                    if path_val and os.path.isdir(path_val):
                        found.append(path_val)
            except Exception:
                pass
    return found


def detect_local_cloud_targets(
    home_dir: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    custom_folder: str = "",
) -> List[CloudProviderTarget]:
    """Discover local Google Drive, Dropbox, OneDrive, iCloud, and Custom sync folders."""
    home = os.path.expanduser(home_dir) if home_dir else os.path.expanduser("~")
    e = dict(os.environ if env is None else env)
    cloud_storage_mac = os.path.join(home, "Library", "CloudStorage")

    def _first_dir(paths: List[str]) -> str:
        for p in paths:
            if p and os.path.isdir(p):
                return os.path.abspath(p)
        return ""

    # 1. Google Drive Desktop candidates
    gdrive_candidates = [
        os.path.join(home, "Google Drive", "My Drive"),
        os.path.join(home, "Google Drive"),
        os.path.join(home, "My Drive"),
    ]
    for drv in ("G:", "H:", "I:", "D:", "E:"):
        gdrive_candidates.append(os.path.join(drv + os.sep, "My Drive"))
    if os.path.isdir(cloud_storage_mac):
        for entry in sorted(os.listdir(cloud_storage_mac)):
            if entry.startswith("GoogleDrive"):
                root_mac = os.path.join(cloud_storage_mac, entry)
                gdrive_candidates.extend([os.path.join(root_mac, "My Drive"), root_mac])
    gdrive_root = _first_dir(gdrive_candidates)

    # 2. Dropbox candidates
    dbx_candidates = _parse_dropbox_info_paths(home, e) + [
        os.path.join(home, "Dropbox"),
        os.path.join(cloud_storage_mac, "Dropbox"),
    ]
    dbx_root = _first_dir(dbx_candidates)

    # 3. OneDrive candidates
    onedrive_candidates = [
        e.get("OneDrive", ""),
        e.get("OneDriveConsumer", ""),
        e.get("OneDriveCommercial", ""),
        os.path.join(home, "OneDrive"),
    ]
    if os.path.isdir(cloud_storage_mac):
        for entry in sorted(os.listdir(cloud_storage_mac)):
            if entry.startswith("OneDrive"):
                onedrive_candidates.append(os.path.join(cloud_storage_mac, entry))
    onedrive_root = _first_dir(onedrive_candidates)

    # 4. iCloud Drive candidates
    icloud_candidates = [
        os.path.join(home, "iCloudDrive"),
        os.path.join(home, "Library", "Mobile Documents", "com~apple~CloudDocs"),
    ]
    icloud_root = _first_dir(icloud_candidates)

    targets: List[CloudProviderTarget] = []
    if gdrive_root:
        targets.append(
            CloudProviderTarget(
                provider_id="local_gdrive",
                label="Google Drive (Synced Folder)",
                kind="local_folder",
                location=os.path.join(gdrive_root, BACKUP_FOLDER_NAME),
                detected=True,
                hint=f"Detected at {gdrive_root}",
            )
        )
    if dbx_root:
        targets.append(
            CloudProviderTarget(
                provider_id="local_dropbox",
                label="Dropbox (Synced Folder)",
                kind="local_folder",
                location=os.path.join(dbx_root, BACKUP_FOLDER_NAME),
                detected=True,
                hint=f"Detected at {dbx_root}",
            )
        )
    if onedrive_root:
        targets.append(
            CloudProviderTarget(
                provider_id="local_onedrive",
                label="OneDrive (Synced Folder)",
                kind="local_folder",
                location=os.path.join(onedrive_root, BACKUP_FOLDER_NAME),
                detected=True,
                hint=f"Detected at {onedrive_root}",
            )
        )
    if icloud_root:
        targets.append(
            CloudProviderTarget(
                provider_id="local_icloud",
                label="iCloud Drive (Synced Folder)",
                kind="local_folder",
                location=os.path.join(icloud_root, BACKUP_FOLDER_NAME),
                detected=True,
                hint=f"Detected at {icloud_root}",
            )
        )
    if custom_folder and os.path.isdir(custom_folder):
        base = os.path.abspath(custom_folder)
        loc = base if os.path.basename(base) == BACKUP_FOLDER_NAME else os.path.join(base, BACKUP_FOLDER_NAME)
        targets.append(
            CloudProviderTarget(
                provider_id="custom_folder",
                label="Custom Cloud / Sync Folder",
                kind="local_folder",
                location=loc,
                detected=True,
                hint=base,
            )
        )

    return targets


# ---------------------------------------------------------------------------
# HTTP & OAuth2 PKCE Loopback Helpers (Pure Stdlib)
# ---------------------------------------------------------------------------


def _http_request(
    url: str,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    data: Optional[bytes] = None,
    timeout: float = 30.0,
) -> Tuple[int, bytes, Dict[str, str]]:
    """Execute an HTTP request and raise a readable RuntimeError on failure."""
    req_headers = {"User-Agent": "HyperSetTools/5.0.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            resp_hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), body, resp_hdrs
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code} ({exc.reason}): {err_body or url}") from exc
    except Exception as exc:
        raise RuntimeError(f"Network error contacting {url}: {exc}") from exc


def generate_pkce_pair() -> Tuple[str, str]:
    """Return `(code_verifier, code_challenge_s256)` for RFC 7636 OAuth PKCE."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def exchange_oauth_code(
    token_url: str,
    code: str,
    redirect_uri: str,
    client_id: str,
    code_verifier: str,
    client_secret: str = "",
) -> Dict[str, Any]:
    """Exchange an authorization code + PKCE verifier for access/refresh tokens."""
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": code_verifier,
    }
    if client_secret:
        form["client_secret"] = client_secret
    payload = urllib.parse.urlencode(form).encode("utf-8")
    _, body, _ = _http_request(
        token_url,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=payload,
    )
    return json.loads(body.decode("utf-8"))


def refresh_oauth_token(
    token_url: str,
    refresh_token: str,
    client_id: str,
    client_secret: str = "",
) -> Dict[str, Any]:
    """Refresh an expired OAuth2 access token."""
    form = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }
    if client_secret:
        form["client_secret"] = client_secret
    payload = urllib.parse.urlencode(form).encode("utf-8")
    _, body, _ = _http_request(
        token_url,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=payload,
    )
    return json.loads(body.decode("utf-8"))


def run_browser_oauth_pkce(
    provider: str,
    client_id: str,
    client_secret: str = "",
    timeout_seconds: float = 120.0,
    open_browser_fn: Callable[[str], Any] = webbrowser.open,
) -> Dict[str, Any]:
    """Run loopback HTTP OAuth2 PKCE flow in default browser for 'google_drive' or 'dropbox'."""
    cid = (client_id or "").strip()
    if not cid:
        raise ValueError("Client ID / App Key is required for Browser OAuth sign-in.")

    verifier, challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(16)
    captured: Dict[str, str] = {}
    done_evt = threading.Event()

    class _CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            captured["code"] = (qs.get("code") or [""])[0]
            captured["state"] = (qs.get("state") or [""])[0]
            captured["error"] = (qs.get("error") or [""])[0]

            ok = bool(captured["code"] and not captured["error"])
            html_msg = (
                "<h2>Hyper Set Tools connected!</h2><p>You may close this browser tab and return to the app.</p>"
                if ok
                else f"<h2>Authorization not completed</h2><p>{captured.get('error') or 'Missing code'}</p>"
            )
            body = f"<html><body style='font-family:Segoe UI,sans-serif;padding:32px'>{html_msg}</body></html>".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done_evt.set()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"

    if provider == "google_drive":
        auth_base = "https://accounts.google.com/o/oauth2/v2/auth"
        token_url = "https://oauth2.googleapis.com/token"
        params = {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "https://www.googleapis.com/auth/drive.file",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    elif provider == "dropbox":
        auth_base = "https://www.dropbox.com/oauth2/authorize"
        token_url = "https://api.dropboxapi.com/oauth2/token"
        params = {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "token_access_type": "offline",
            "state": state,
        }
    else:
        server.server_close()
        raise ValueError(f"Unsupported OAuth provider: {provider}")

    def _serve_loop() -> None:
        server.timeout = 0.5
        while not done_evt.is_set():
            server.handle_request()

    t = threading.Thread(target=_serve_loop, daemon=True)
    t.start()
    try:
        auth_url = f"{auth_base}?{urllib.parse.urlencode(params)}"
        open_browser_fn(auth_url)
        if not done_evt.wait(timeout=timeout_seconds):
            raise TimeoutError("Timed out waiting for browser OAuth sign-in callback.")
        if captured.get("error"):
            raise RuntimeError(f"OAuth authorization failed: {captured['error']}")
        if captured.get("state") != state:
            raise RuntimeError("OAuth state mismatch; aborted for security.")
        tok = exchange_oauth_code(
            token_url=token_url,
            code=captured["code"],
            redirect_uri=redirect_uri,
            client_id=cid,
            code_verifier=verifier,
            client_secret=client_secret,
        )
        return tok
    finally:
        done_evt.set()
        try:
            server.server_close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Provider API Clients
# ---------------------------------------------------------------------------


class GoogleDriveApiClient:
    """Minimal Google Drive API v3 client using urllib."""

    DRIVE_API = "https://www.googleapis.com/drive/v3/files"
    UPLOAD_API = "https://www.googleapis.com/upload/drive/v3/files"

    def __init__(self, access_token: str, folder_name: str = BACKUP_FOLDER_NAME):
        self.access_token = (access_token or "").strip()
        self.folder_name = folder_name or BACKUP_FOLDER_NAME
        if not self.access_token:
            raise ValueError("Google Drive access token is empty. Connect or paste a token first.")

    def _auth_hdr(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    def ensure_backup_folder(self) -> str:
        safe_name = self.folder_name.replace("'", "\\'")
        q = f"name = '{safe_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        url = f"{self.DRIVE_API}?{urllib.parse.urlencode({'q': q, 'fields': 'files(id,name)', 'spaces': 'drive'})}"
        _, body, _ = _http_request(url, headers=self._auth_hdr())
        files = json.loads(body.decode("utf-8")).get("files", [])
        if files:
            return str(files[0]["id"])

        meta = json.dumps({
            "name": self.folder_name,
            "mimeType": "application/vnd.google-apps.folder",
        }).encode("utf-8")
        hdrs = self._auth_hdr()
        hdrs["Content-Type"] = "application/json; charset=utf-8"
        _, created, _ = _http_request(self.DRIVE_API, method="POST", headers=hdrs, data=meta)
        return str(json.loads(created.decode("utf-8"))["id"])

    def upload_file(self, local_path: str, filename: str) -> CloudBackupEntry:
        folder_id = self.ensure_backup_folder()
        raw_bytes = open(local_path, "rb").read()
        boundary = f"----HyperSetBoundary{secrets.token_hex(8)}"
        meta_json = json.dumps({"name": filename, "parents": [folder_id]}).encode("utf-8")
        ctype = "application/json" if filename.lower().endswith(".json") else "application/x-sqlite3"

        body = (
            f"--{boundary}\r\n"
            "Content-Type: application/json; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + meta_json + (
            f"\r\n--{boundary}\r\n"
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode("utf-8") + raw_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

        hdrs = self._auth_hdr()
        hdrs["Content-Type"] = f"multipart/related; boundary={boundary}"
        url = f"{self.UPLOAD_API}?uploadType=multipart&fields=id,name,size,modifiedTime"
        _, resp_body, _ = _http_request(url, method="POST", headers=hdrs, data=body, timeout=120.0)
        obj = json.loads(resp_body.decode("utf-8"))
        return CloudBackupEntry(
            name=str(obj.get("name") or filename),
            remote_ref=str(obj.get("id") or ""),
            size_bytes=int(obj.get("size") or len(raw_bytes)),
            modified_iso=str(obj.get("modifiedTime") or ""),
            provider_id="api_gdrive",
        )

    def list_backups(self) -> List[CloudBackupEntry]:
        folder_id = self.ensure_backup_folder()
        q = f"'{folder_id}' in parents and trashed = false"
        params = urllib.parse.urlencode({
            "q": q,
            "orderBy": "modifiedTime desc",
            "fields": "files(id,name,size,modifiedTime)",
            "pageSize": 50,
        })
        _, body, _ = _http_request(f"{self.DRIVE_API}?{params}", headers=self._auth_hdr())
        files = json.loads(body.decode("utf-8")).get("files", [])
        out: List[CloudBackupEntry] = []
        for f in files:
            name = str(f.get("name") or "")
            if _is_backup_filename(name):
                out.append(
                    CloudBackupEntry(
                        name=name,
                        remote_ref=str(f.get("id") or ""),
                        size_bytes=int(f.get("size") or 0),
                        modified_iso=str(f.get("modifiedTime") or ""),
                        provider_id="api_gdrive",
                    )
                )
        return out

    def download_file(self, file_id: str, dest_path: str) -> str:
        url = f"{self.DRIVE_API}/{urllib.parse.quote(file_id)}?alt=media"
        _, raw, _ = _http_request(url, headers=self._auth_hdr(), timeout=120.0)
        with open(dest_path, "wb") as f:
            f.write(raw)
        return dest_path

    def delete_file(self, file_id: str) -> None:
        url = f"{self.DRIVE_API}/{urllib.parse.quote(file_id)}"
        _http_request(url, method="DELETE", headers=self._auth_hdr(), timeout=30.0)


class DropboxApiClient:
    """Minimal Dropbox API v2 client using urllib."""

    RPC_LIST = "https://api.dropboxapi.com/2/files/list_folder"
    CONTENT_UPLOAD = "https://content.dropboxapi.com/2/files/upload"
    CONTENT_DOWNLOAD = "https://content.dropboxapi.com/2/files/download"

    def __init__(self, access_token: str, folder_path: str = f"/{BACKUP_FOLDER_NAME}"):
        self.access_token = (access_token or "").strip()
        fp = (folder_path or f"/{BACKUP_FOLDER_NAME}").strip()
        if not fp.startswith("/"):
            fp = "/" + fp
        self.folder_path = fp.rstrip("/")
        if not self.access_token:
            raise ValueError("Dropbox access token is empty. Connect or paste a token first.")

    def upload_file(self, local_path: str, filename: str) -> CloudBackupEntry:
        remote_path = f"{self.folder_path}/{filename}"
        raw_bytes = open(local_path, "rb").read()
        arg = json.dumps({"path": remote_path, "mode": "overwrite", "autorename": True, "mute": False})
        hdrs = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/octet-stream",
            "Dropbox-API-Arg": arg,
        }
        _, body, _ = _http_request(self.CONTENT_UPLOAD, method="POST", headers=hdrs, data=raw_bytes, timeout=120.0)
        obj = json.loads(body.decode("utf-8"))
        return CloudBackupEntry(
            name=str(obj.get("name") or filename),
            remote_ref=str(obj.get("path_lower") or remote_path),
            size_bytes=int(obj.get("size") or len(raw_bytes)),
            modified_iso=str(obj.get("server_modified") or ""),
            provider_id="api_dropbox",
        )

    def list_backups(self) -> List[CloudBackupEntry]:
        hdrs = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }
        payload = json.dumps({"path": self.folder_path, "recursive": False}).encode("utf-8")
        try:
            _, body, _ = _http_request(self.RPC_LIST, method="POST", headers=hdrs, data=payload)
        except RuntimeError as exc:
            if "not_found" in str(exc):
                return []
            raise
        entries = json.loads(body.decode("utf-8")).get("entries", [])
        out: List[CloudBackupEntry] = []
        for ent in entries:
            if ent.get(".tag") != "file":
                continue
            name = str(ent.get("name") or "")
            if _is_backup_filename(name):
                out.append(
                    CloudBackupEntry(
                        name=name,
                        remote_ref=str(ent.get("path_lower") or ent.get("path_display") or ""),
                        size_bytes=int(ent.get("size") or 0),
                        modified_iso=str(ent.get("server_modified") or ""),
                        provider_id="api_dropbox",
                    )
                )
        out.sort(key=lambda e: e.modified_iso or e.name, reverse=True)
        return out

    def download_file(self, remote_path: str, dest_path: str) -> str:
        hdrs = {
            "Authorization": f"Bearer {self.access_token}",
            "Dropbox-API-Arg": json.dumps({"path": remote_path}),
        }
        _, raw, _ = _http_request(self.CONTENT_DOWNLOAD, method="POST", headers=hdrs, data=b"", timeout=120.0)
        with open(dest_path, "wb") as f:
            f.write(raw)
        return dest_path

    def delete_file(self, remote_path: str) -> None:
        hdrs = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }
        payload = json.dumps({"path": remote_path}).encode("utf-8")
        _http_request(
            "https://api.dropboxapi.com/2/files/delete_v2",
            method="POST",
            headers=hdrs,
            data=payload,
            timeout=30.0,
        )


class WebDAVClient:
    """Standard WebDAV client (Nextcloud, ownCloud, Synology NAS, custom WebDAV)."""

    def __init__(self, base_url: str, username: str = "", password: str = ""):
        u = (base_url or "").strip().rstrip("/")
        if not u or not (u.startswith("https://") or u.startswith("http://")):
            raise ValueError("Enter a valid WebDAV URL starting with https:// or http://.")
        self.base_url = u
        self.username = username or ""
        self.password = password or ""

    def _auth_hdr(self) -> Dict[str, str]:
        if not self.username and not self.password:
            return {}
        tok = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {tok}"}

    def _ensure_dir(self) -> None:
        try:
            _http_request(self.base_url + "/", method="MKCOL", headers=self._auth_hdr())
        except RuntimeError:
            # 405 Method Not Allowed is expected when folder already exists on WebDAV
            pass

    def upload_file(self, local_path: str, filename: str) -> CloudBackupEntry:
        self._ensure_dir()
        raw = open(local_path, "rb").read()
        target_url = f"{self.base_url}/{urllib.parse.quote(filename)}"
        hdrs = self._auth_hdr()
        hdrs["Content-Type"] = "application/octet-stream"
        _http_request(target_url, method="PUT", headers=hdrs, data=raw, timeout=120.0)
        return CloudBackupEntry(
            name=filename,
            remote_ref=target_url,
            size_bytes=len(raw),
            modified_iso=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            provider_id="webdav",
        )

    def list_backups(self) -> List[CloudBackupEntry]:
        hdrs = self._auth_hdr()
        hdrs.update({"Depth": "1", "Content-Type": "application/xml"})
        prop_body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:propfind xmlns:d="DAV:"><d:prop>'
            '<d:getcontentlength/><d:getlastmodified/>'
            '</d:prop></d:propfind>'
        ).encode("utf-8")
        _, body, _ = _http_request(self.base_url + "/", method="PROPFIND", headers=hdrs, data=prop_body)
        root = ET.fromstring(body)
        out: List[CloudBackupEntry] = []
        base_parsed = urllib.parse.urlparse(self.base_url)
        for resp in root.findall(".//{*}response"):
            href_el = resp.find("{*}href")
            if href_el is None or not href_el.text:
                continue
            href = href_el.text.strip()
            name = urllib.parse.unquote(href.rstrip("/").rsplit("/", 1)[-1])
            if not _is_backup_filename(name):
                continue
            size_el = resp.find(".//{*}getcontentlength")
            mod_el = resp.find(".//{*}getlastmodified")
            if href.startswith("http://") or href.startswith("https://"):
                file_url = href
            else:
                file_url = f"{base_parsed.scheme}://{base_parsed.netloc}{href}"
            out.append(
                CloudBackupEntry(
                    name=name,
                    remote_ref=file_url,
                    size_bytes=int(size_el.text) if (size_el is not None and (size_el.text or "").isdigit()) else 0,
                    modified_iso=str(mod_el.text or "") if mod_el is not None else "",
                    provider_id="webdav",
                )
            )
        out.sort(key=lambda e: e.name, reverse=True)
        return out

    def download_file(self, remote_url: str, dest_path: str) -> str:
        _, raw, _ = _http_request(remote_url, headers=self._auth_hdr(), timeout=120.0)
        with open(dest_path, "wb") as f:
            f.write(raw)
        return dest_path

    def delete_file(self, remote_url: str) -> None:
        _http_request(remote_url, method="DELETE", headers=self._auth_hdr(), timeout=30.0)


# ---------------------------------------------------------------------------
# Unified CloudBackupManager
# ---------------------------------------------------------------------------


class CloudBackupManager:
    """High-level backup upload, listing, retrieval, and validation across providers."""

    @staticmethod
    def build_backup_filename(fmt: str = "db") -> str:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        ext = "json" if (fmt or "db").lower() == "json" else "db"
        return f"HyperSetTools_CloudBackup_{stamp}.{ext}"

    @staticmethod
    def _ensure_fresh_token(cfg: Dict[str, Any], provider_kind: str, db: Optional[JobDatabase]) -> str:
        sect_key = "google_drive" if provider_kind == "google_drive_api" else "dropbox"
        sect = cfg.setdefault(sect_key, {})
        token = (sect.get("access_token") or "").strip()
        ref = (sect.get("refresh_token") or "").strip()
        exp = float(sect.get("token_expiry") or 0)
        now = datetime.datetime.now(datetime.timezone.utc).timestamp()

        if ref and (not token or (exp > 0 and now >= exp - 60)):
            token_url = (
                "https://oauth2.googleapis.com/token"
                if provider_kind == "google_drive_api"
                else "https://api.dropboxapi.com/oauth2/token"
            )
            cid = (sect.get("client_id") or sect.get("app_key") or "").strip()
            csec = (sect.get("client_secret") or "").strip()
            if cid:
                refreshed = refresh_oauth_token(token_url, ref, cid, csec)
                if refreshed.get("access_token"):
                    sect["access_token"] = refreshed["access_token"]
                    if refreshed.get("expires_in"):
                        sect["token_expiry"] = int(now + int(refreshed["expires_in"]))
                    save_cloud_config(db, cfg)
                    return str(sect["access_token"])
        return token

    @classmethod
    def upload_from_stage_file(
        cls,
        staged_file: str,
        filename: str,
        target: CloudProviderTarget,
        cfg: Dict[str, Any],
        db: Optional[JobDatabase] = None,
    ) -> CloudBackupEntry:
        """Upload a pre-exported staged .db or .json file to the selected cloud target."""
        if target.kind == "local_folder":
            os.makedirs(target.location, exist_ok=True)
            dest = os.path.join(target.location, filename)
            shutil.copy2(staged_file, dest)
            st = os.stat(dest)
            return CloudBackupEntry(
                name=filename,
                remote_ref=dest,
                size_bytes=st.st_size,
                modified_iso=_timestamp_iso(st.st_mtime),
                provider_id=target.provider_id,
            )
        if target.kind == "google_drive_api":
            tok = cls._ensure_fresh_token(cfg, target.kind, db)
            folder_name = (cfg.get("google_drive") or {}).get("folder_name") or BACKUP_FOLDER_NAME
            return GoogleDriveApiClient(tok, folder_name=folder_name).upload_file(staged_file, filename)
        if target.kind == "dropbox_api":
            tok = cls._ensure_fresh_token(cfg, target.kind, db)
            folder_path = (cfg.get("dropbox") or {}).get("folder_path") or f"/{BACKUP_FOLDER_NAME}"
            return DropboxApiClient(tok, folder_path=folder_path).upload_file(staged_file, filename)
        if target.kind == "webdav":
            wd = cfg.get("webdav") or {}
            return WebDAVClient(wd.get("url", ""), wd.get("username", ""), wd.get("password", "")).upload_file(
                staged_file, filename
            )
        raise ValueError(f"Unsupported cloud target kind: {target.kind}")

    @classmethod
    def list_backups(
        cls,
        target: CloudProviderTarget,
        cfg: Dict[str, Any],
        db: Optional[JobDatabase] = None,
    ) -> List[CloudBackupEntry]:
        """List available backup snapshots on the selected local sync or remote API target."""
        if target.kind == "local_folder":
            if not os.path.isdir(target.location):
                return []
            items: List[Tuple[float, CloudBackupEntry]] = []
            for entry in os.scandir(target.location):
                if entry.is_file() and _is_backup_filename(entry.name):
                    st = entry.stat()
                    items.append(
                        (
                            st.st_mtime,
                            CloudBackupEntry(
                                name=entry.name,
                                remote_ref=entry.path,
                                size_bytes=st.st_size,
                                modified_iso=_timestamp_iso(st.st_mtime),
                                provider_id=target.provider_id,
                            ),
                        )
                    )
            items.sort(key=lambda tup: (tup[0], tup[1].name), reverse=True)
            return [x[1] for x in items]
        if target.kind == "google_drive_api":
            tok = cls._ensure_fresh_token(cfg, target.kind, db)
            folder_name = (cfg.get("google_drive") or {}).get("folder_name") or BACKUP_FOLDER_NAME
            return GoogleDriveApiClient(tok, folder_name=folder_name).list_backups()
        if target.kind == "dropbox_api":
            tok = cls._ensure_fresh_token(cfg, target.kind, db)
            folder_path = (cfg.get("dropbox") or {}).get("folder_path") or f"/{BACKUP_FOLDER_NAME}"
            return DropboxApiClient(tok, folder_path=folder_path).list_backups()
        if target.kind == "webdav":
            wd = cfg.get("webdav") or {}
            return WebDAVClient(wd.get("url", ""), wd.get("username", ""), wd.get("password", "")).list_backups()
        raise ValueError(f"Unsupported cloud target kind: {target.kind}")

    @classmethod
    def retrieve_to_temp(
        cls,
        entry: CloudBackupEntry,
        target: CloudProviderTarget,
        cfg: Dict[str, Any],
        dest_dir: str,
        db: Optional[JobDatabase] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """Download or copy a backup snapshot into `dest_dir` and validate with JobDatabase."""
        os.makedirs(dest_dir, exist_ok=True)
        local_dest = os.path.join(dest_dir, entry.name)
        if target.kind == "local_folder":
            if not os.path.isfile(entry.remote_ref):
                raise FileNotFoundError(f"Backup file no longer exists at: {entry.remote_ref}")
            shutil.copy2(entry.remote_ref, local_dest)
        elif target.kind == "google_drive_api":
            tok = cls._ensure_fresh_token(cfg, target.kind, db)
            folder_name = (cfg.get("google_drive") or {}).get("folder_name") or BACKUP_FOLDER_NAME
            GoogleDriveApiClient(tok, folder_name=folder_name).download_file(entry.remote_ref, local_dest)
        elif target.kind == "dropbox_api":
            tok = cls._ensure_fresh_token(cfg, target.kind, db)
            folder_path = (cfg.get("dropbox") or {}).get("folder_path") or f"/{BACKUP_FOLDER_NAME}"
            DropboxApiClient(tok, folder_path=folder_path).download_file(entry.remote_ref, local_dest)
        elif target.kind == "webdav":
            wd = cfg.get("webdav") or {}
            WebDAVClient(wd.get("url", ""), wd.get("username", ""), wd.get("password", "")).download_file(
                entry.remote_ref, local_dest
            )
        else:
            raise ValueError(f"Unsupported cloud target kind: {target.kind}")

        inspect_info = JobDatabase.inspect_global_backup(local_dest)
        return local_dest, inspect_info

    @classmethod
    def prune_old_backups(
        cls,
        target: CloudProviderTarget,
        cfg: Dict[str, Any],
        keep_last_n: int,
        db: Optional[JobDatabase] = None,
    ) -> List[str]:
        """Keep the newest ``keep_last_n`` backups and delete older snapshots safely."""
        keep = int(keep_last_n or 0)
        if keep <= 0:
            return []
        entries = cls.list_backups(target, cfg, db=db)
        if len(entries) <= keep:
            return []

        to_delete = entries[keep:]
        removed: List[str] = []
        for ent in to_delete:
            try:
                if target.kind == "local_folder":
                    if os.path.isfile(ent.remote_ref):
                        os.remove(ent.remote_ref)
                        removed.append(ent.name)
                elif target.kind == "google_drive_api":
                    tok = cls._ensure_fresh_token(cfg, target.kind, db)
                    folder_name = (cfg.get("google_drive") or {}).get("folder_name") or BACKUP_FOLDER_NAME
                    GoogleDriveApiClient(tok, folder_name=folder_name).delete_file(ent.remote_ref)
                    removed.append(ent.name)
                elif target.kind == "dropbox_api":
                    tok = cls._ensure_fresh_token(cfg, target.kind, db)
                    folder_path = (cfg.get("dropbox") or {}).get("folder_path") or f"/{BACKUP_FOLDER_NAME}"
                    DropboxApiClient(tok, folder_path=folder_path).delete_file(ent.remote_ref)
                    removed.append(ent.name)
                elif target.kind == "webdav":
                    wd = cfg.get("webdav") or {}
                    WebDAVClient(wd.get("url", ""), wd.get("username", ""), wd.get("password", "")).delete_file(
                        ent.remote_ref
                    )
                    removed.append(ent.name)
            except Exception:
                continue
        return removed


def resolve_target_from_config(cfg: Dict[str, Any]) -> Optional[CloudProviderTarget]:
    """Resolve the active CloudProviderTarget configured in ``cfg`` (for background scheduling)."""
    last_id = str(cfg.get("last_provider") or "").strip()
    local_targets = detect_local_cloud_targets(custom_folder=str(cfg.get("custom_folder") or ""))
    candidates: List[CloudProviderTarget] = list(local_targets)
    if last_id == "api_gdrive" and (cfg.get("google_drive") or {}).get("access_token"):
        return CloudProviderTarget(
            provider_id="api_gdrive",
            label="Google Drive (API)",
            kind="google_drive_api",
            location=(cfg.get("google_drive") or {}).get("folder_name") or BACKUP_FOLDER_NAME,
            detected=True,
        )
    if last_id == "api_dropbox" and (cfg.get("dropbox") or {}).get("access_token"):
        return CloudProviderTarget(
            provider_id="api_dropbox",
            label="Dropbox (API)",
            kind="dropbox_api",
            location=(cfg.get("dropbox") or {}).get("folder_path") or f"/{BACKUP_FOLDER_NAME}",
            detected=True,
        )
    if last_id == "webdav" and (cfg.get("webdav") or {}).get("url"):
        return CloudProviderTarget(
            provider_id="webdav",
            label="WebDAV",
            kind="webdav",
            location=(cfg.get("webdav") or {}).get("url") or "",
            detected=True,
        )
    for t in candidates:
        if t.provider_id == last_id and t.location:
            return t
    for t in candidates:
        if t.detected and t.location:
            return t
    return None


class CloudBackupScheduler:
    """Evaluates due intervals and performs scheduled auto-backup + retention pruning."""

    @staticmethod
    def is_due(cfg: Dict[str, Any], now_ts: Optional[float] = None) -> bool:
        sched = cfg.get("auto_schedule") or {}
        if not sched.get("enabled"):
            return False
        interval_sec = max(300, int(sched.get("interval_minutes", 60) or 60) * 60)
        last_iso = str(sched.get("last_run_iso") or "").strip()
        if not last_iso:
            return True
        try:
            dt = datetime.datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
            last_ts = dt.timestamp()
        except Exception:
            return True
        now = time.time() if now_ts is None else float(now_ts)
        return (now - last_ts) >= interval_sec

    @classmethod
    def run_backup_once(
        cls,
        db: JobDatabase,
        stage_export_fn: Callable[[str, str], None],
        keep_last_n: Optional[int] = None,
        fmt: Optional[str] = None,
        target: Optional[CloudProviderTarget] = None,
    ) -> Dict[str, Any]:
        """Stage a global backup snapshot, upload to target, prune older snapshots, and record timestamp."""
        import tempfile

        cfg = load_cloud_config(db)
        sched = cfg.setdefault("auto_schedule", {})
        resolved_target = target or resolve_target_from_config(cfg)
        if resolved_target is None:
            return {"ok": False, "error": "No configured cloud backup target found.", "pruned": []}

        use_fmt = (fmt or sched.get("format") or "db").lower()
        keep = int(sched.get("keep_last_n", 10) if keep_last_n is None else keep_last_n)
        filename = CloudBackupManager.build_backup_filename(use_fmt)

        with tempfile.TemporaryDirectory(prefix="hst_autobackup_") as tmpdir:
            staged_path = os.path.join(tmpdir, filename)
            stage_export_fn(staged_path, use_fmt)
            entry = CloudBackupManager.upload_from_stage_file(staged_path, filename, resolved_target, cfg, db=db)

        pruned = CloudBackupManager.prune_old_backups(resolved_target, cfg, keep_last_n=keep, db=db)
        sched["last_run_iso"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        save_cloud_config(db, cfg)
        return {
            "ok": True,
            "entry": entry,
            "pruned": pruned,
            "target": resolved_target.label,
        }

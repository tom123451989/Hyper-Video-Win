"""Verified In-App GitHub Releases Updater for Hyper Set Tools v5.0.0.

Queries the GitHub Releases API, selects the exact platform/architecture
installer binary, downloads to a temporary `.part` file, verifies file size
and SHA-256 checksum (when published or provided), and launches the installer
using safe process invocation.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.process_utils import get_silent_flags, open_path

APP_VERSION = "5.0.0"
RELEASE_REPO = "tom123451989/Hyper-Video-Win"
DOCS_URL = f"https://github.com/{RELEASE_REPO}#readme"
RELEASES_URL = f"https://github.com/{RELEASE_REPO}/releases"
ALLOWED_INSTALLER_EXTENSIONS = (".exe", ".msi", ".deb", ".dmg", ".zip", ".tar.gz")


def parse_semver(ver: str) -> Tuple[int, ...]:
    """Extract numeric version tuple (e.g. 'v5.0.0' -> (5, 0, 0))."""
    nums = [int(p) for p in re.findall(r"\d+", str(ver or ""))]
    return tuple(nums) if nums else (0,)


def compare_release_versions(current_ver: str, latest_tag: str) -> bool:
    """Return True if ``latest_tag`` represents a strictly newer version than ``current_ver``."""
    c = list(parse_semver(current_ver))
    l = list(parse_semver(latest_tag))
    width = max(len(c), len(l))
    c.extend([0] * (width - len(c)))
    l.extend([0] * (width - len(l)))
    return tuple(l) > tuple(c)


def _norm_arch(machine: Optional[str] = None) -> str:
    raw = (machine or platform.machine() or "").strip().lower()
    if raw in ("arm64", "aarch64"):
        return "arm64"
    return "amd64"


def select_release_asset(
    assets: List[Dict[str, Any]],
    platform_name: Optional[str] = None,
    machine: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Select the primary installer asset matching ``platform_name`` and ``machine``."""
    if not assets:
        return None
    plat = (platform_name or sys.platform).strip().lower()
    arch = _norm_arch(machine)

    valid: List[Dict[str, Any]] = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        url = str(asset.get("browser_download_url") or "").strip()
        low = name.lower()
        if not name or not url or low.endswith(".sha256") or low.endswith(".sig"):
            continue
        valid.append(asset)

    if not valid:
        return None

    def _pick(predicate: Callable[[str], bool]) -> Optional[Dict[str, Any]]:
        for a in valid:
            if predicate(str(a.get("name") or "").lower()):
                return a
        return None

    if plat.startswith("win"):
        if arch == "arm64":
            return (
                _pick(lambda n: n.endswith(".exe") and "arm64" in n and "setup" in n)
                or _pick(lambda n: n.endswith(".exe") and "arm64" in n)
                or _pick(lambda n: n.endswith(".zip") and "arm64" in n)
                or _pick(lambda n: n.endswith(".exe") and "setup" in n)
            )
        return (
            _pick(lambda n: n.endswith(".exe") and "setup" in n and "arm64" not in n)
            or _pick(lambda n: n.endswith(".zip") and "win64" in n)
            or _pick(lambda n: n.endswith(".exe"))
        )

    if plat.startswith("linux"):
        if arch == "arm64":
            return (
                _pick(lambda n: n.endswith(".deb") and ("arm64" in n or "aarch64" in n))
                or _pick(lambda n: n.endswith(".tar.gz") and ("arm64" in n or "aarch64" in n))
                or _pick(lambda n: n.endswith(".deb"))
            )
        return (
            _pick(lambda n: n.endswith(".deb") and ("amd64" in n or "x86_64" in n))
            or _pick(lambda n: n.endswith(".deb"))
            or _pick(lambda n: n.endswith(".tar.gz") and "linux" in n)
        )

    if plat == "darwin":
        if arch == "arm64":
            return (
                _pick(lambda n: n.endswith(".dmg") and "arm64" in n)
                or _pick(lambda n: n.endswith(".dmg"))
            )
        return (
            _pick(lambda n: n.endswith(".dmg") and ("x86_64" in n or "intel" in n or "amd64" in n))
            or _pick(lambda n: n.endswith(".dmg"))
        )

    return valid[0]


def parse_sha256_text(text: str, asset_name: str = "") -> str:
    """Extract a 64-char hex SHA-256 digest from `.sha256` or `SHA256SUMS.txt` content."""
    target = (asset_name or "").strip().lower()
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    if target:
        for ln in lines:
            m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", ln)
            if m and os.path.basename(m.group(2).strip()).lower() == target:
                return m.group(1).lower()
    for ln in lines:
        m = re.search(r"\b([0-9a-fA-F]{64})\b", ln)
        if m:
            return m.group(1).lower()
    return ""


def _find_checksum_for_asset(assets: List[Dict[str, Any]], asset_name: str) -> str:
    target_sha = f"{asset_name}.sha256".lower()
    sha_asset = None
    sums_asset = None
    for a in assets:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("name") or "").strip().lower()
        if nm == target_sha:
            sha_asset = a
            break
        if nm in ("sha256sums.txt", "sha256sums", "checksums.sha256"):
            sums_asset = a

    chosen = sha_asset or sums_asset
    if chosen is None:
        return ""
    url = str(chosen.get("browser_download_url") or "").strip()
    if not url:
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"HyperSetTools/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
        return parse_sha256_text(txt, asset_name=asset_name)
    except Exception:
        return ""


def fetch_latest_release(
    repo: str = RELEASE_REPO,
    timeout: float = 6.0,
    platform_name: Optional[str] = None,
    machine: Optional[str] = None,
) -> Dict[str, Any]:
    """Query GitHub Releases API and resolve platform-specific installer & SHA-256."""
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={"User-Agent": f"HyperSetTools/{APP_VERSION}", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        latest_tag = str(data.get("tag_name") or "").strip()
        html_url = str(data.get("html_url") or RELEASES_URL).strip()
        assets = data.get("assets") or []
        asset = select_release_asset(assets, platform_name=platform_name, machine=machine)
        sha256_hex = ""
        if asset is not None:
            sha256_hex = _find_checksum_for_asset(assets, str(asset.get("name") or ""))
        return {
            "ok": True,
            "current": APP_VERSION,
            "latest": latest_tag,
            "has_update": compare_release_versions(APP_VERSION, latest_tag),
            "url": html_url,
            "asset": asset,
            "sha256": sha256_hex,
            "release_notes": str(data.get("body") or "").strip(),
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "current": APP_VERSION,
            "latest": "",
            "has_update": False,
            "url": RELEASES_URL,
            "asset": None,
            "sha256": "",
            "release_notes": "",
            "error": str(exc),
        }


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def verify_sha256(file_path: str, expected_hex: str) -> bool:
    expected = (expected_hex or "").strip().lower()
    if not expected or not os.path.isfile(file_path):
        return False
    return compute_sha256(file_path) == expected


def download_verified_asset(
    url: str,
    dest_path: str,
    expected_sha256: str = "",
    expected_size: int = 0,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Download installer asset atomically to `.part`, verify size & SHA-256, then swap."""
    low = dest_path.lower()
    if not low.endswith(ALLOWED_INSTALLER_EXTENSIONS):
        raise ValueError(f"Unsupported installer asset extension: {os.path.basename(dest_path)}")

    parent = os.path.dirname(os.path.abspath(dest_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    part_path = f"{dest_path}.part"
    if os.path.exists(part_path):
        os.remove(part_path)

    req = urllib.request.Request(url, headers={"User-Agent": f"HyperSetTools/{APP_VERSION}"})
    downloaded = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(part_path, "wb") as out:
            header_len = resp.headers.get("Content-Length") if resp.headers else None
            total_size = int(header_len) if (header_len and str(header_len).isdigit()) else int(expected_size or 0)
            while True:
                buf = resp.read(65536)
                if not buf:
                    break
                out.write(buf)
                downloaded += len(buf)
                if progress_cb is not None:
                    progress_cb(downloaded, total_size)

        if downloaded <= 0:
            raise ValueError("Downloaded installer file is empty (0 bytes).")
        if expected_size > 0 and downloaded != expected_size:
            raise ValueError(f"Downloaded size mismatch: got {downloaded} bytes, expected {expected_size}.")

        actual_sha = compute_sha256(part_path)
        exp_sha = (expected_sha256 or "").strip().lower()
        if exp_sha and actual_sha != exp_sha:
            raise ValueError("SHA-256 checksum verification failed — download rejected.")

        os.replace(part_path, dest_path)
        return {
            "path": dest_path,
            "size_bytes": downloaded,
            "sha256": actual_sha,
            "sha256_verified": bool(exp_sha),
        }
    except Exception:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise


def launch_downloaded_installer(file_path: str) -> bool:
    """Safely launch a verified local installer file without shell injection."""
    if not file_path or not os.path.isfile(file_path):
        return False
    low = file_path.lower()
    if not low.endswith(ALLOWED_INSTALLER_EXTENSIONS):
        raise ValueError("Refusing to launch non-installer file extension.")

    if sys.platform.startswith("win") and low.endswith(".exe"):
        flags, si = get_silent_flags()
        subprocess.Popen([file_path], creationflags=flags, startupinfo=si)
        return True
    open_path(file_path)
    return True

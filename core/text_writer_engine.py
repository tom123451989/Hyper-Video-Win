"""Core engine for Text Writer — freeze-proof rolling page Markdown notebook."""

from __future__ import annotations
import base64
import colorsys
import datetime
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import threading
import random
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_CHARS_PER_PAGE = 3000
DEFAULT_PAGES = 3
MIN_PAGES = 2
MAX_PAGES = 100
PAGE_LIMIT_OPTIONS = (2, 3, 5, 10, 15, 25, 50, 100)
VAULT_PREFIX = "HSTVAULT1:"
_VAULT_ITERATIONS = 120_000
_VAULT_SALT_BYTES = 16
_VAULT_AUTH_DOMAIN = b"HSTVAULT1|"

_GOLDEN_CONJUGATE = 0.6180339887498949


def _splitmix64(x: int) -> int:
    """High-entropy 64-bit mixer so indices never form repeating modulo cycles."""
    x = (x + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return (x ^ (x >> 31)) & 0xFFFFFFFFFFFFFFFF


def pick_random_color(index: int, seed: int, theme: str = "dark") -> str:
    """
    Generate a unique, readable true-color hex string (#RRGGBB) using continuous
    Golden-Angle HSL distribution + SplitMix64 entropy so colors never repeat in a fixed cycle.
    """
    is_light_surface = (theme or "").lower() in ("light", "neumorphism", "neumorphic", "soft")

    # Independent high-entropy 64-bit state per (index, seed)
    mixed = _splitmix64(((index + 1) * 0xD6E8FEB86659FD93) ^ (seed * 0xA5A3564E27F8865B))

    # Golden-angle quasi-random hue + per-item continuous entropy offset -> zero cyclic repeats
    u_hue = ((mixed >> 40) & 0xFFFFFF) / 16777216.0
    seed_phase = ((seed * 0x9E3779B9) & 0xFFFFFFFF) / 4294967296.0
    hue = (index * _GOLDEN_CONJUGATE + seed_phase + u_hue * 0.23) % 1.0

    u_sat = ((mixed >> 20) & 0xFFFFF) / 1048576.0
    u_lit = (mixed & 0xFFFFF) / 1048576.0

    saturation = 0.72 + (u_sat * 0.26)  # Vivid 72%..98%

    if is_light_surface:
        # Deeper jewel tones for crisp contrast on white/clay backgrounds
        base_min, base_span = (0.24, 0.11) if (0.12 <= hue <= 0.48) else (0.28, 0.16)
    else:
        # Luminous bright tones for dark/liquid-glass backgrounds
        base_min, base_span = (0.72, 0.14) if (0.58 <= hue <= 0.80) else (0.65, 0.19)

    lightness = base_min + (u_lit * base_span)
    r, g, b = colorsys.hls_to_rgb(hue, lightness, saturation)
    return f"#{int(round(r * 255)):02X}{int(round(g * 255)):02X}{int(round(b * 255)):02X}"


def new_color_seed() -> int:
    """Generate a fresh random seed for shuffling line/word colors."""
    return random.SystemRandom().randint(1, 2_000_000_000)


@dataclass
class TextStats:
    chars: int
    words: int
    lines: int
    pages_used: float
    max_chars: int
    fill_percent: float


def compute_max_chars(pages: int = DEFAULT_PAGES, chars_per_page: int = DEFAULT_CHARS_PER_PAGE) -> int:
    """Compute character capacity for the configured rolling page count."""
    clamped_pages = max(1, min(1000, int(pages)))
    per_page = max(500, int(chars_per_page))
    return clamped_pages * per_page


def compute_trim_pos(text: str, max_chars: int) -> int:
    """
    Compute the prefix character index to purge from the start of `text` so the
    remaining suffix stays within `max_chars`.
    Prefers snapping forward slightly to a clean newline or space boundary when
    available within a short window, while guaranteeing O(excess) trim and
    strictly enforcing remaining length <= max_chars even for unbroken text.
    """
    total_len = len(text)
    if max_chars <= 0 or total_len <= max_chars:
        return 0

    raw_cut = total_len - max_chars
    # Search forward up to +160 chars for a clean line break or space so we don't chop a word,
    # which leaves slightly LESS than max_chars remaining (still guaranteed <= max_chars).
    search_end = min(total_len, raw_cut + 160)
    newline_idx = text.find("\n", raw_cut, search_end)
    if newline_idx != -1:
        return newline_idx + 1

    space_idx = text.find(" ", raw_cut, search_end)
    if space_idx != -1:
        return space_idx + 1

    # Fallback: cut at exact capacity boundary (handles giant unbroken strings safely)
    return raw_cut


def compute_trim_pos_from_head(head_text: str, raw_cut: int, doc_len: int) -> int:
    """
    O(excess) boundary snap matching `compute_trim_pos` using ONLY the leading
    `head_text = doc[0 : min(doc_len, raw_cut + 160)]` slice, avoiding full-document copies.
    """
    if raw_cut <= 0 or doc_len <= 0:
        return 0
    if len(head_text) < raw_cut:
        return min(raw_cut, doc_len)

    search_end = min(len(head_text), doc_len, raw_cut + 160)
    newline_idx = head_text.find("\n", raw_cut, search_end)
    if newline_idx != -1:
        return newline_idx + 1

    space_idx = head_text.find(" ", raw_cut, search_end)
    if space_idx != -1:
        return space_idx + 1

    return raw_cut


def trim_rolling_text(text: str, max_chars: int) -> Tuple[str, str]:
    """Return (purged_prefix, kept_suffix) cleanly trimmed to <= max_chars."""
    cut = compute_trim_pos(text, max_chars)
    if cut <= 0:
        return "", text
    return text[:cut], text[cut:]


def compute_text_stats(
    text: str,
    pages: int = DEFAULT_PAGES,
    chars_per_page: int = DEFAULT_CHARS_PER_PAGE,
) -> TextStats:
    """Calculate live character, word, line, and rolling page usage statistics."""
    max_chars = compute_max_chars(pages, chars_per_page)
    chars = len(text)
    words = len(text.split()) if text.strip() else 0
    lines = text.count("\n") + 1 if text else 0
    pages_used = round(chars / float(chars_per_page), 2) if chars_per_page > 0 else 0.0
    fill_pct = min(100.0, (chars / float(max_chars)) * 100.0) if max_chars > 0 else 0.0
    return TextStats(
        chars=chars,
        words=words,
        lines=lines,
        pages_used=pages_used,
        max_chars=max_chars,
        fill_percent=fill_pct,
    )


class PurgedArchiveWriter:
    """
    Optional non-blocking background writer that appends purged text chunks to
    a Markdown archive file without blocking the GUI typing thread.
    """

    def __init__(self) -> None:
        self._queue: queue.Queue[Optional[Tuple[str, str]]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    def _ensure_started(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop_event.clear()
                self._thread = threading.Thread(target=self._worker, daemon=True, name="TextWriterArchive")
                self._thread.start()

    def enqueue(self, file_path: str, chunk: str) -> None:
        if not file_path or not chunk:
            return
        self._ensure_started()
        self._queue.put((file_path, chunk))

    def _worker(self) -> None:
        while not self._stop_event.is_set() or not self._queue.empty():
            try:
                item = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None:
                self._queue.task_done()
                break
            path, chunk = item
            try:
                parent = os.path.dirname(os.path.abspath(path))
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(path, "a", encoding="utf-8") as f:
                    f.write(chunk)
            except Exception:
                pass
            finally:
                self._queue.task_done()

    def flush_and_stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout=timeout)


def _derive_vault_keys(
    passphrase: str,
    salt: bytes,
    iterations: int = _VAULT_ITERATIONS,
) -> Tuple[bytes, bytes]:
    """Derive separate 32-byte encryption and MAC keys via PBKDF2-HMAC-SHA256."""
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        salt,
        iterations,
        dklen=64,
    )
    return dk[:32], dk[32:64]


def _xor_keystream(data: bytes, enc_key: bytes) -> bytes:
    """Apply counter-mode SHA-256 XOR keystream to arbitrary-length bytes."""
    if not data:
        return b""
    n = len(data)
    blocks_needed = (n + 31) // 32
    keystream = b"".join(
        hashlib.sha256(enc_key + counter.to_bytes(8, "big")).digest()
        for counter in range(blocks_needed)
    )[:n]
    xored = int.from_bytes(data, "big") ^ int.from_bytes(keystream, "big")
    return xored.to_bytes(n, "big")


def _compute_vault_mac(mac_key: bytes, salt: bytes, iterations: int, ciphertext: bytes) -> bytes:
    """Compute HMAC-SHA256 integrity tag covering version domain, salt, iteration count, and ciphertext."""
    msg = _VAULT_AUTH_DOMAIN + salt + iterations.to_bytes(4, "big") + ciphertext
    return hmac.new(mac_key, msg, hashlib.sha256).digest()


def is_vault_locked_payload(text: str) -> bool:
    """Return True when text carries an encrypted Note Vault payload prefix."""
    return isinstance(text, str) and text.startswith(VAULT_PREFIX)


def seal_note_vault(plaintext: str, passphrase: str) -> str:
    """Encrypt and authenticate plaintext note content with PBKDF2-SHA256 + HMAC-SHA256."""
    if not isinstance(passphrase, str) or not passphrase:
        raise ValueError("Passphrase must not be empty.")
    if not isinstance(plaintext, str):
        raise ValueError("Plaintext must be a string.")

    salt = secrets.token_bytes(_VAULT_SALT_BYTES)
    enc_key, mac_key = _derive_vault_keys(passphrase, salt, _VAULT_ITERATIONS)
    pt_bytes = plaintext.encode("utf-8")
    ct_bytes = _xor_keystream(pt_bytes, enc_key)
    tag = _compute_vault_mac(mac_key, salt, _VAULT_ITERATIONS, ct_bytes)

    payload = {
        "v": 1,
        "iter": _VAULT_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "ct": base64.b64encode(ct_bytes).decode("ascii"),
        "mac": base64.b64encode(tag).decode("ascii"),
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    return f"{VAULT_PREFIX}{encoded}"


def unseal_note_vault(token: str, passphrase: str) -> str:
    """Verify HMAC-SHA256 tag and decrypt a sealed Note Vault payload, failing closed on mismatch."""
    err_msg = "Invalid passphrase or corrupted vault note"
    if not is_vault_locked_payload(token) or not isinstance(passphrase, str) or not passphrase:
        raise ValueError(err_msg)

    raw_b64 = token[len(VAULT_PREFIX):]
    try:
        raw_json = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
        payload = json.loads(raw_json.decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("v") != 1:
            raise ValueError(err_msg)
        iterations = payload.get("iter")
        if not isinstance(iterations, int) or isinstance(iterations, bool) or not (10_000 <= iterations <= 5_000_000):
            raise ValueError(err_msg)
        salt = base64.b64decode(str(payload["salt"]).encode("ascii"), validate=True)
        ct_bytes = base64.b64decode(str(payload["ct"]).encode("ascii"), validate=True)
        tag = base64.b64decode(str(payload["mac"]).encode("ascii"), validate=True)
        if len(salt) != _VAULT_SALT_BYTES or len(tag) != 32:
            raise ValueError(err_msg)
    except Exception as exc:
        raise ValueError(err_msg) from exc

    enc_key, mac_key = _derive_vault_keys(passphrase, salt, iterations)
    expected_tag = _compute_vault_mac(mac_key, salt, iterations, ct_bytes)
    if not hmac.compare_digest(expected_tag, tag):
        raise ValueError(err_msg)

    pt_bytes = _xor_keystream(ct_bytes, enc_key)
    try:
        return pt_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(err_msg) from exc


_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_SNIPPET_TRIGGER_RE = re.compile(r"(?:^|\s)(;(?:date|ts|time|hr|s[1-9]))( )?$")


def extract_markdown_headings(text: str) -> List[Dict[str, Any]]:
    """Extract # H1, ## H2, ### H3 headings (ignoring fenced code blocks) with block_index and 1-based line."""
    if not text:
        return []
    headings: List[Dict[str, Any]] = []
    in_fence = False
    for idx, raw_line in enumerate(text.splitlines()):
        if _FENCE_RE.match(raw_line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _HEADING_RE.match(raw_line)
        if m:
            hashes, title = m.group(1), m.group(2).strip()
            if title:
                headings.append(
                    {
                        "level": len(hashes),
                        "title": title,
                        "block_index": idx,
                        "line": idx + 1,
                    }
                )
    return headings


def expand_snippet_trigger(
    text_before_cursor: str,
    pinned_snippets: Optional[List[str]] = None,
    now: Optional[datetime.datetime] = None,
) -> Optional[Tuple[int, str]]:
    """Resolve auto-expanding ;date, ;ts, ;hr, or ;s1..;s9 triggers at cursor boundary."""
    if not text_before_cursor:
        return None
    m = _SNIPPET_TRIGGER_RE.search(text_before_cursor)
    if not m:
        return None
    token = m.group(1)
    trailing_space = m.group(2) or ""
    replace_len = len(token) + len(trailing_space)
    ts_now = now or datetime.datetime.now()

    if token == ";date":
        return replace_len, ts_now.strftime("%Y-%m-%d") + trailing_space
    if token in (";ts", ";time"):
        return replace_len, ts_now.strftime("%Y-%m-%d %H:%M:%S") + trailing_space
    if token == ";hr":
        return replace_len, "\n---\n"
    if token.startswith(";s") and len(token) == 3 and token[2].isdigit():
        slot = int(token[2]) - 1
        snips = pinned_snippets or []
        if 0 <= slot < len(snips) and snips[slot]:
            return replace_len, str(snips[slot]) + trailing_space
    return None

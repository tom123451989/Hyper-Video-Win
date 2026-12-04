"""Core engine for Text Writer — freeze-proof rolling page Markdown notebook."""

from __future__ import annotations
import colorsys
import os
import queue
import threading
import random
from dataclasses import dataclass
from typing import Optional, Tuple


DEFAULT_CHARS_PER_PAGE = 3000
DEFAULT_PAGES = 3
MIN_PAGES = 2
MAX_PAGES = 100
PAGE_LIMIT_OPTIONS = (2, 3, 5, 10, 15, 25, 50, 100)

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

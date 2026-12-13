"""Offline PDF Thumbnail Engine (pdfviewer4 desktop port).

Plans eager first-5-page priority rendering + lazy viewport page scheduling
and bounded LRU caching paired with PySide6.QtPdf.QPdfDocument.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

THUMB_PRESETS: List[Tuple[str, int]] = [
    ("Ultra Compact (60px)", 60),
    ("Compact (110px)", 110),
    ("Medium (180px)", 180),
    ("Large (280px)", 280),
]

EAGER_INITIAL_PAGES = 5
MAX_LRU_THUMBNAILS = 250
MAX_RECENT_PDFS = 15
MAX_PIXMAP_CACHE_KB = 32768


def build_pdf_pixmap_cache_key(owner_id: int, pdf_path: str, thumb_width: int, page_idx: int) -> str:
    """Return a deterministic QPixmapCache key scoped to viewer instance, file, width, and page."""
    return f"pdfthumb:{owner_id}:{pdf_path}:{int(thumb_width)}:{int(page_idx)}"


def compute_thumb_size(page_pt_w: float, page_pt_h: float, target_width: int) -> Tuple[int, int]:
    """Compute crisp aspect-preserving pixel dimensions for a target thumbnail width."""
    w = max(24, int(target_width))
    if page_pt_w <= 0 or page_pt_h <= 0:
        return (w, int(round(w * 1.414)))
    h = max(24, int(round(w * (float(page_pt_h) / float(page_pt_w)))))
    return (w, h)


def plan_thumbnail_render_order(
    page_count: int,
    visible_indices: List[int],
    already_cached: set[int],
    eager_count: int = EAGER_INITIAL_PAGES,
) -> List[int]:
    """Order uncached pages cleanly: visible viewport first, then eager 1..5 batch."""
    if page_count <= 0:
        return []
    ordered: List[int] = []
    seen = set()
    for idx in visible_indices:
        if 0 <= idx < page_count and idx not in already_cached and idx not in seen:
            ordered.append(idx)
            seen.add(idx)
    for idx in range(min(eager_count, page_count)):
        if idx not in already_cached and idx not in seen:
            ordered.append(idx)
            seen.add(idx)
    return ordered


class ThumbnailLruCache:
    """Bounded LRU store mapping page index -> rendered thumbnail object."""

    def __init__(self, max_items: int = MAX_LRU_THUMBNAILS) -> None:
        self.max_items = max(16, int(max_items))
        self._store: OrderedDict[int, Any] = OrderedDict()

    def get(self, page_idx: int) -> Optional[Any]:
        val = self._store.get(page_idx)
        if val is not None:
            self._store.move_to_end(page_idx)
        return val

    def put(self, page_idx: int, pixmap: Any) -> None:
        if page_idx in self._store:
            self._store.move_to_end(page_idx)
        self._store[page_idx] = pixmap
        while len(self._store) > self.max_items:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()

    def keys(self) -> set[int]:
        return set(self._store.keys())

    def __len__(self) -> int:
        return len(self._store)


class PdfThumbsEngine:
    """Persistent state model for PDF Thumbnail Viewer (pdfviewer4)."""

    def __init__(self, state_dict: Optional[Dict[str, Any]] = None) -> None:
        self.last_pdf_path: str = ""
        self.thumb_width: int = 110
        self.recent_pdfs: List[str] = []
        if state_dict:
            self.load_dict(state_dict)

    def load_dict(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        self.last_pdf_path = str(data.get("last_pdf_path") or "")
        try:
            self.thumb_width = max(40, min(400, int(data.get("thumb_width") or 110)))
        except Exception:
            self.thumb_width = 110
        self.recent_pdfs = [str(p) for p in (data.get("recent_pdfs") or []) if p][:MAX_RECENT_PDFS]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "last_pdf_path": self.last_pdf_path,
            "thumb_width": int(self.thumb_width),
            "recent_pdfs": list(self.recent_pdfs[:MAX_RECENT_PDFS]),
        }

    def record_pdf_path(self, path: str) -> None:
        self.last_pdf_path = path
        cleaned = [p for p in self.recent_pdfs if p != path]
        cleaned.insert(0, path)
        self.recent_pdfs = cleaned[:MAX_RECENT_PDFS]

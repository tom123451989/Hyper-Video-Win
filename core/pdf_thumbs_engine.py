"""Offline PDF Thumbnail Engine (pdfviewer4 desktop port).

Plans eager first-5-page priority rendering + lazy viewport page scheduling
and bounded LRU caching paired with PySide6.QtPdf.QPdfDocument.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import json
import os
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QMarginsF, QRectF, QSize, QSizeF
from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
from PySide6.QtPdf import QPdfDocument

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
PDF_BOOKMARKS_SETTINGS_KEY = "pdf_bookmarks_json"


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


def normalize_pdf_path(pdf_path: str) -> str:
    """Return a canonical path key for bookmark storage across separators and casing."""
    raw = str(pdf_path or "").strip()
    if not raw:
        return ""
    return os.path.normcase(os.path.abspath(os.path.expanduser(raw)))


class PdfBookmarksStore:
    """SQLite-persisted per-PDF page bookmarks and short notes store."""

    def __init__(self, db: Optional[Any] = None, settings_key: str = PDF_BOOKMARKS_SETTINGS_KEY) -> None:
        self.db = db
        self.settings_key = settings_key
        self._data: Dict[str, Dict[int, Dict[str, Any]]] = {}
        if self.db is not None:
            self.load()

    def load(self) -> None:
        """Load bookmarks JSON payload from SQLite app_settings."""
        self._data.clear()
        if self.db is None:
            return
        raw = self.db.get_setting(self.settings_key)
        parsed: Any = None
        if isinstance(raw, dict):
            parsed = raw
        elif isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except Exception:
                return
        if not isinstance(parsed, dict):
            return
        for raw_path, entries in parsed.items():
            key = normalize_pdf_path(str(raw_path))
            if not key or not isinstance(entries, list):
                continue
            bucket: Dict[int, Dict[str, Any]] = {}
            for item in entries:
                if not isinstance(item, dict):
                    continue
                try:
                    page = int(item.get("page", -1))
                except Exception:
                    continue
                if page < 0:
                    continue
                bucket[page] = {
                    "page": page,
                    "note": str(item.get("note") or ""),
                    "updated_at": str(item.get("updated_at") or ""),
                }
            if bucket:
                self._data[key] = bucket

    def save(self) -> None:
        """Persist current bookmarks map to SQLite app_settings."""
        if self.db is None:
            return
        payload: Dict[str, List[Dict[str, Any]]] = {}
        for path_key, bucket in self._data.items():
            if bucket:
                payload[path_key] = [dict(bucket[p]) for p in sorted(bucket.keys())]
        self.db.set_setting(self.settings_key, json.dumps(payload, ensure_ascii=False))

    def add_or_update(self, pdf_path: str, page: int, note: str = "") -> Dict[str, Any]:
        """Add or update a bookmark and optional short note for a 0-based PDF page."""
        key = normalize_pdf_path(pdf_path)
        if not key:
            raise ValueError("PDF path must not be empty.")
        page_idx = int(page)
        if page_idx < 0:
            raise ValueError("Page index must be >= 0.")
        entry = {
            "page": page_idx,
            "note": str(note or "").strip(),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        self._data.setdefault(key, {})[page_idx] = entry
        self.save()
        return dict(entry)

    def remove(self, pdf_path: str, page: int) -> bool:
        """Remove a bookmark for (pdf_path, page); returns True if an entry was removed."""
        key = normalize_pdf_path(pdf_path)
        bucket = self._data.get(key)
        if not bucket:
            return False
        page_idx = int(page)
        if page_idx not in bucket:
            return False
        del bucket[page_idx]
        if not bucket:
            del self._data[key]
        self.save()
        return True

    def get(self, pdf_path: str, page: int) -> Optional[Dict[str, Any]]:
        """Return bookmark dict for (pdf_path, page), or None if absent."""
        bucket = self._data.get(normalize_pdf_path(pdf_path))
        if not bucket:
            return None
        entry = bucket.get(int(page))
        return dict(entry) if entry is not None else None

    def list_bookmarks(self, pdf_path: str) -> List[Dict[str, Any]]:
        """Return all saved bookmarks for pdf_path sorted ascending by 0-based page index."""
        bucket = self._data.get(normalize_pdf_path(pdf_path))
        if not bucket:
            return []
        return [dict(bucket[p]) for p in sorted(bucket.keys())]

    def has_bookmark(self, pdf_path: str, page: int) -> bool:
        """Return True if the given 0-based page is bookmarked for pdf_path."""
        bucket = self._data.get(normalize_pdf_path(pdf_path))
        return bool(bucket and int(page) in bucket)


def extract_pdf_page_text(doc: Any, page_idx: int) -> str:
    """Safely extract normalized text from a single 0-based page of a QPdfDocument."""
    if doc is None:
        return ""
    try:
        page_count = int(doc.pageCount())
        idx = int(page_idx)
    except Exception:
        return ""
    if idx < 0 or idx >= page_count:
        return ""
    get_all_text = getattr(doc, "getAllText", None)
    if not callable(get_all_text):
        return ""
    try:
        sel = get_all_text(idx)
        if sel is None:
            return ""
        raw_text = sel.text() if callable(getattr(sel, "text", None)) else getattr(sel, "text", sel)
        return " ".join(str(raw_text or "").split())
    except Exception:
        return ""


def search_pdf_text_pages(doc: Any, query: str) -> List[Tuple[int, str]]:
    """Case-insensitively search all pages of a QPdfDocument, returning [(page_idx, snippet), ...]."""
    q = str(query or "").strip()
    if doc is None or not q:
        return []
    try:
        page_count = int(doc.pageCount())
    except Exception:
        return []
    if page_count <= 0:
        return []

    q_lower = q.lower()
    matches: List[Tuple[int, str]] = []
    for page_idx in range(page_count):
        clean_text = extract_pdf_page_text(doc, page_idx)
        if not clean_text:
            continue
        pos = clean_text.lower().find(q_lower)
        if pos < 0:
            continue
        start = max(0, pos - 35)
        end = min(len(clean_text), pos + len(q) + 55)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(clean_text) else ""
        matches.append((page_idx, f"{prefix}{clean_text[start:end]}{suffix}"))
    return matches


def parse_page_range_expr(expr: str, page_count: int) -> List[int]:
    """Parse 1-based page ranges like '1-3, 5' into ordered, deduplicated 0-based indices."""
    total = int(page_count)
    if total <= 0:
        raise ValueError("Document has no pages.")
    raw = str(expr or "").strip()
    if not raw:
        raise ValueError("Enter a page range such as 1-3, 5.")

    indices: List[int] = []
    seen = set()
    for token in raw.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2:
                raise ValueError(f"Invalid range '{part}'.")
            try:
                start_1 = int(bounds[0].strip())
                end_1 = int(bounds[1].strip())
            except ValueError as exc:
                raise ValueError(f"Invalid page numbers in '{part}'.") from exc
            if start_1 < 1 or end_1 > total or start_1 > end_1:
                raise ValueError(f"Range '{part}' is out of bounds (1-{total}).")
            for p_1 in range(start_1, end_1 + 1):
                idx = p_1 - 1
                if idx not in seen:
                    seen.add(idx)
                    indices.append(idx)
        else:
            try:
                p_1 = int(part)
            except ValueError as exc:
                raise ValueError(f"Invalid page number '{part}'.") from exc
            if p_1 < 1 or p_1 > total:
                raise ValueError(f"Page {p_1} is out of bounds (1-{total}).")
            idx = p_1 - 1
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)

    if not indices:
        raise ValueError("No valid pages selected.")
    return indices


def _ensure_distinct_output_path(out_pdf_path: str, source_paths: Optional[Sequence[str]] = None) -> str:
    """Validate out_pdf_path is non-empty and does not overwrite any source/open PDF path."""
    target = str(out_pdf_path or "").strip()
    if not target:
        raise ValueError("Output PDF path must not be empty.")
    abs_target = os.path.abspath(target)
    norm_target = normalize_pdf_path(abs_target)
    for src_p in source_paths or ():
        if src_p and normalize_pdf_path(src_p) == norm_target:
            raise ValueError(f"Output PDF path cannot overwrite an open or input source PDF: '{abs_target}'.")
    return abs_target


def _render_pages_to_pdf_writer(
    sources: Sequence[Tuple[Any, Sequence[int]]],
    out_pdf_path: str,
    dpi: int = 150,
    source_paths: Optional[Sequence[str]] = None,
) -> int:
    """Atomically render selected pages from QPdfDocuments via sibling temp file and os.replace."""
    abs_target = _ensure_distinct_output_path(out_pdf_path, source_paths)

    render_queue: List[Tuple[Any, int]] = []
    for doc_obj, indices in sources:
        if doc_obj is None:
            continue
        try:
            count = int(doc_obj.pageCount())
        except Exception:
            continue
        for idx in indices:
            p = int(idx)
            if 0 <= p < count:
                render_queue.append((doc_obj, p))

    if not render_queue:
        return 0

    parent_dir = os.path.dirname(abs_target) or "."
    os.makedirs(parent_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".pdf_export_", suffix=".tmp.pdf", dir=parent_dir)
    os.close(fd)

    eff_dpi = max(72, min(600, int(dpi)))
    writer: Optional[QPdfWriter] = None
    painter: Optional[QPainter] = None
    exported = 0
    try:
        writer = QPdfWriter(tmp_path)
        writer.setResolution(eff_dpi)
        writer.setPageMargins(QMarginsF(0.0, 0.0, 0.0, 0.0))

        for doc_obj, page_idx in render_queue:
            pt = doc_obj.pagePointSize(page_idx)
            pw_pt = float(pt.width()) if pt.width() > 0 else 612.0
            ph_pt = float(pt.height()) if pt.height() > 0 else 792.0
            writer.setPageSize(QPageSize(QSizeF(pw_pt, ph_pt), QPageSize.Unit.Point))
            if painter is None:
                painter = QPainter(writer)
                if not painter.isActive():
                    raise RuntimeError(f"Could not open PDF writer for '{abs_target}'.")
            elif not writer.newPage():
                raise RuntimeError(f"Could not start new page in '{abs_target}'.")

            px_w = max(1, int(round(pw_pt * eff_dpi / 72.0)))
            px_h = max(1, int(round(ph_pt * eff_dpi / 72.0)))
            img = doc_obj.render(page_idx, QSize(px_w, px_h))
            vp = painter.viewport()
            painter.drawImage(QRectF(0.0, 0.0, float(vp.width()), float(vp.height())), img)
            exported += 1

        if painter is not None and painter.isActive():
            painter.end()
        painter = None
        del writer
        writer = None

        try:
            os.replace(tmp_path, abs_target)
        except OSError as exc:
            raise RuntimeError(
                f"Could not finalize PDF '{abs_target}' (file may be open or locked): {exc}"
            ) from exc
        return exported
    finally:
        if painter is not None and painter.isActive():
            painter.end()
        if writer is not None:
            del writer
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def export_pdf_page_subset(
    doc: Any,
    page_indices: Sequence[int],
    out_pdf_path: str,
    dpi: int = 150,
    source_path: Optional[str] = None,
) -> int:
    """Export a 0-based subset of pages from doc into a valid multi-page PDF via QPdfWriter."""
    if doc is None:
        return 0
    src_paths = [source_path] if source_path else None
    return _render_pages_to_pdf_writer([(doc, page_indices)], out_pdf_path, dpi=dpi, source_paths=src_paths)


def merge_pdfs_rendered(docs_or_paths: Sequence[Any], out_pdf_path: str, dpi: int = 150) -> int:
    """Combine multiple QPdfDocuments or PDF file paths into one rendered multi-page PDF."""
    opened_docs: List[QPdfDocument] = []
    sources: List[Tuple[Any, Sequence[int]]] = []
    input_paths: List[str] = []
    for item in docs_or_paths:
        if isinstance(item, (str, os.PathLike)):
            input_paths.append(str(item))

    # Reject overwrite against input paths before opening files
    _ensure_distinct_output_path(out_pdf_path, input_paths)

    try:
        for item in docs_or_paths:
            if isinstance(item, (str, os.PathLike)):
                path_str = str(item)
                temp_doc = QPdfDocument()
                err = temp_doc.load(path_str)
                if err != QPdfDocument.Error.None_:
                    temp_doc.close()
                    raise RuntimeError(f"Could not open PDF '{path_str}' for merging.")
                opened_docs.append(temp_doc)
                sources.append((temp_doc, list(range(temp_doc.pageCount()))))
            elif item is not None and hasattr(item, "pageCount"):
                sources.append((item, list(range(int(item.pageCount())))))
        return _render_pages_to_pdf_writer(sources, out_pdf_path, dpi=dpi, source_paths=input_paths)
    finally:
        for d in opened_docs:
            try:
                d.close()
            except Exception:
                pass

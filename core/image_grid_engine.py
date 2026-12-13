"""500x Image Grid Engine (500i desktop port).

Manages state persistence, responsive column/scroll-height geometry for 500
(default) bordered 30x30px copies, and aspect-fill cover crop math.
"""

from __future__ import annotations

from collections import OrderedDict
import math
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_COPY_COUNT = 500
DEFAULT_TILE_SIZE = 30
MAX_COPY_COUNT = 2000
MAX_RECENT_IMAGES = 15
MAX_CACHED_IMAGES = 16
MAX_PIXMAP_CACHE_KB = 32768


def build_image_pixmap_cache_key(owner_id: int, path: str, tile_size: int = 0) -> str:
    """Return a deterministic QPixmapCache key scoped to workspace instance, path, and tile size."""
    return f"imggrid:{owner_id}:{path}:{int(tile_size)}"


class ImagePixmapLruCache:
    """Bounded LRU store mapping cache key -> QPixmap / source image object."""

    def __init__(self, max_items: int = MAX_CACHED_IMAGES) -> None:
        self.max_items = max(2, int(max_items))
        self._store: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        val = self._store.get(key)
        if val is not None:
            self._store.move_to_end(key)
        return val

    def put(self, key: str, pixmap: Any) -> None:
        if key in self._store:
            self._store.move_to_end(key)
        self._store[key] = pixmap
        while len(self._store) > self.max_items:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


def compute_grid_geometry(
    viewport_width: int,
    copy_count: int,
    tile_size: int,
    gap: int = 5,
    padding: int = 10,
) -> Tuple[int, int, int]:
    """Return ``(columns, rows, total_content_height)`` for a responsive wrap grid."""
    cnt = max(0, int(copy_count))
    sz = max(12, int(tile_size))
    step = sz + gap
    avail_w = max(step, int(viewport_width) - 2 * padding)
    cols = max(1, (avail_w + gap) // step)
    if cnt == 0:
        return (cols, 0, padding * 2 + 120)
    rows = math.ceil(cnt / cols)
    total_h = padding * 2 + rows * step - gap
    return (cols, rows, max(120, total_h))


def compute_cover_crop_rect(src_w: int, src_h: int) -> Tuple[int, int, int, int]:
    """Compute center square crop rectangle ``(x, y, side, side)`` for object-fit: cover."""
    if src_w <= 0 or src_h <= 0:
        return (0, 0, 1, 1)
    side = min(src_w, src_h)
    x = (src_w - side) // 2
    y = (src_h - side) // 2
    return (x, y, side, side)


class ImageGridEngine:
    """Persistent state model for 500x Image Grid (500i)."""

    def __init__(self, state_dict: Optional[Dict[str, Any]] = None) -> None:
        self.last_image_path: str = ""
        self.copy_count: int = DEFAULT_COPY_COUNT
        self.tile_size: int = DEFAULT_TILE_SIZE
        self.show_border: bool = True
        self.recent_images: List[str] = []
        if state_dict:
            self.load_dict(state_dict)

    def load_dict(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        self.last_image_path = str(data.get("last_image_path") or "")
        try:
            self.copy_count = max(1, min(MAX_COPY_COUNT, int(data.get("copy_count") or DEFAULT_COPY_COUNT)))
        except Exception:
            self.copy_count = DEFAULT_COPY_COUNT
        try:
            self.tile_size = max(16, min(160, int(data.get("tile_size") or DEFAULT_TILE_SIZE)))
        except Exception:
            self.tile_size = DEFAULT_TILE_SIZE
        self.show_border = bool(data.get("show_border", True))
        self.recent_images = [str(p) for p in (data.get("recent_images") or []) if p][:MAX_RECENT_IMAGES]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "last_image_path": self.last_image_path,
            "copy_count": int(self.copy_count),
            "tile_size": int(self.tile_size),
            "show_border": bool(self.show_border),
            "recent_images": list(self.recent_images[:MAX_RECENT_IMAGES]),
        }

    def record_image_path(self, path: str) -> None:
        self.last_image_path = path
        cleaned = [p for p in self.recent_images if p != path]
        cleaned.insert(0, path)
        self.recent_images = cleaned[:MAX_RECENT_IMAGES]

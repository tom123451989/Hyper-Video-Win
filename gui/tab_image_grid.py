"""500x Image Grid Workspace View (500i desktop port).

Renders 500 (default, configurable 1..2000) bordered square cover-cropped copies
of an uploaded image at 60 FPS using a single cached QPixmap painted onto a
responsive ImageGridCanvas inside a QScrollArea.
"""

from __future__ import annotations

import json
import os
from typing import List, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPixmapCache
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.image_grid_engine import (
    DEFAULT_COPY_COUNT,
    DEFAULT_TILE_SIZE,
    ImageGridEngine,
    ImagePixmapLruCache,
    MAX_CACHED_IMAGES,
    MAX_COMPARISON_SOURCES,
    MAX_COPY_COUNT,
    MAX_PIXMAP_CACHE_KB,
    TILE_FILTER_PRESETS,
    apply_tile_filter_image,
    build_image_pixmap_cache_key,
    compute_cover_crop_rect,
    compute_grid_geometry,
    resolve_tile_source_index,
)
from gui.components import FluentCard
from gui.theme import is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets

SETTINGS_KEY = "imagegrid500_state"


def _paint_tile_grid(
    painter: QPainter,
    tile_pixmaps: Sequence[QPixmap],
    copy_count: int,
    cols: int,
    tile_px: int,
    gap: int,
    pad: int,
    show_border: bool,
    filter_mode: str,
    visible_top: Optional[int] = None,
    visible_bottom: Optional[int] = None,
) -> None:
    """Paint ``copy_count`` tiles evenly cycling across ``tile_pixmaps`` with optional border."""
    step = tile_px + gap
    num_sources = len(tile_pixmaps)
    rounded = filter_mode == "Rounded Card"
    radius = max(3, tile_px // 6)
    for i in range(copy_count):
        row = i // cols
        col = i % cols
        x = pad + col * step
        y = pad + row * step
        if visible_top is not None and y + tile_px < visible_top:
            continue
        if visible_bottom is not None and y > visible_bottom:
            continue
        pm = tile_pixmaps[resolve_tile_source_index(i, num_sources)]
        painter.drawPixmap(x, y, pm)
        if show_border:
            if rounded:
                painter.drawRoundedRect(x, y, tile_px - 1, tile_px - 1, radius, radius)
            else:
                painter.drawRect(x, y, tile_px - 1, tile_px - 1)


class ImageGridCanvas(QWidget):
    """High-speed canvas painting up to 2,000 copies of 1..4 cached filtered tile pixmaps."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._tile_pixmap: Optional[QPixmap] = None
        self._tile_pixmaps: List[QPixmap] = []
        self._copy_count: int = DEFAULT_COPY_COUNT
        self._tile_size: int = DEFAULT_TILE_SIZE
        self._show_border: bool = True
        self._filter_mode: str = "None"
        self._dark: bool = True
        self._gap: int = 5
        self._padding: int = 10

    @staticmethod
    def _prep_tile_pixmap(src_pixmap: QPixmap, tile_size: int, filter_mode: str) -> QPixmap:
        cx, cy, cs, _ = compute_cover_crop_rect(src_pixmap.width(), src_pixmap.height())
        cropped = src_pixmap.copy(cx, cy, cs, cs).scaled(
            tile_size, tile_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
        )
        if filter_mode and filter_mode != "None":
            filtered = apply_tile_filter_image(cropped, filter_mode)
            if isinstance(filtered, QPixmap) and not filtered.isNull():
                return filtered
        return cropped

    def configure(
        self,
        src_pixmap: Optional[QPixmap],
        copy_count: int,
        tile_size: int,
        show_border: bool,
        dark: bool,
        extra_pixmaps: Sequence[QPixmap] = (),
        filter_mode: str = "None",
        tile_pixmaps: Optional[Sequence[QPixmap]] = None,
    ) -> None:
        self._copy_count = copy_count
        self._tile_size = tile_size
        self._show_border = show_border
        self._filter_mode = str(filter_mode or "None")
        self._dark = dark
        baked: List[QPixmap] = []
        if tile_pixmaps is not None:
            baked = [pm for pm in tile_pixmaps if pm is not None and not pm.isNull()][:MAX_COMPARISON_SOURCES]
        else:
            candidates: List[QPixmap] = []
            if src_pixmap is not None and not src_pixmap.isNull():
                candidates.append(src_pixmap)
            for pm in extra_pixmaps:
                if pm is not None and not pm.isNull():
                    candidates.append(pm)
            for pm in candidates[:MAX_COMPARISON_SOURCES]:
                baked.append(self._prep_tile_pixmap(pm, tile_size, self._filter_mode))
        self._tile_pixmaps = baked
        self._tile_pixmap = baked[0] if baked else None
        self.recompute_height()
        self.update()

    def recompute_height(self) -> None:
        w = max(240, self.parentWidget().width() if self.parentWidget() else self.width())
        _, _, h = compute_grid_geometry(w, self._copy_count, self._tile_size, gap=self._gap, padding=self._padding)
        self.setMinimumHeight(h)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.recompute_height()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not self._tile_pixmaps:
            painter.setPen(QColor("#94a3b8" if self._dark else "#475569"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Upload an image above to generate 500 copies.")
            return

        w = max(200, self.width())
        cols, _, _ = compute_grid_geometry(w, self._copy_count, self._tile_size, gap=self._gap, padding=self._padding)
        border_col = QColor("#475569" if self._dark else "#333333")
        painter.setPen(QPen(border_col, 1))
        visible_rect = event.rect()
        _paint_tile_grid(
            painter,
            self._tile_pixmaps,
            self._copy_count,
            cols,
            self._tile_size,
            self._gap,
            self._padding,
            self._show_border,
            self._filter_mode,
            visible_top=visible_rect.top(),
            visible_bottom=visible_rect.bottom(),
        )


class ImageGridWorkspace(QWidget):
    """App #10: 500x Image Grid (500i)."""

    switch_app_requested = Signal(str)
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    global_db_requested = Signal()

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = ImageGridEngine()
        self.pixmap_cache = ImagePixmapLruCache(MAX_CACHED_IMAGES)
        self._qpixmap_cache_keys: set[str] = set()
        if QPixmapCache.cacheLimit() > MAX_PIXMAP_CACHE_KB:
            QPixmapCache.setCacheLimit(MAX_PIXMAP_CACHE_KB)
        self._src_pixmap: Optional[QPixmap] = None
        self._dark = True
        self._disposed = False
        self._build_ui()
        self.reload_from_db()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=lambda: self.switch_app_requested.emit("welcome"),
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        hdr_eye = QLabel("500I HIGH-SPEED RENDERER  •  SQLITE PERSISTENT")
        hdr_eye.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: #60CDFF;")
        hdr_title = QLabel("500x Image Grid Viewer")
        hdr_title.setStyleSheet("font-size: 22px; font-weight: 800;")
        lay.addWidget(hdr_eye)
        lay.addWidget(hdr_title)

        ctrl_card = FluentCard()
        cl = QHBoxLayout()
        cl.setSpacing(10)

        btn_open = QPushButton("Upload Image...")
        btn_open.setObjectName("PrimaryBtn")
        btn_open.clicked.connect(self._on_browse_image)
        cl.addWidget(btn_open)

        cl.addWidget(QLabel("Recent:"))
        self.combo_recent = QComboBox()
        self.combo_recent.setMinimumWidth(180)
        self.combo_recent.currentIndexChanged.connect(self._on_pick_recent)
        cl.addWidget(self.combo_recent, 1)

        cl.addWidget(QLabel("Copies:"))
        self.spin_copies = QSpinBox()
        self.spin_copies.setRange(1, MAX_COPY_COUNT)
        self.spin_copies.setValue(DEFAULT_COPY_COUNT)
        self.spin_copies.valueChanged.connect(self._on_settings_changed)
        cl.addWidget(self.spin_copies)

        cl.addWidget(QLabel("Tile px:"))
        self.spin_size = QSpinBox()
        self.spin_size.setRange(16, 160)
        self.spin_size.setValue(DEFAULT_TILE_SIZE)
        self.spin_size.valueChanged.connect(self._on_settings_changed)
        cl.addWidget(self.spin_size)

        self.chk_border = QCheckBox("1px Border")
        self.chk_border.setChecked(True)
        self.chk_border.toggled.connect(self._on_settings_changed)
        cl.addWidget(self.chk_border)

        self.btn_export_collage = QPushButton("🖼️ Export 4K Collage...")
        self.btn_export_collage.setToolTip("Render all tile copies into a crisp 4K PNG/JPG/WebP sprite sheet")
        self.btn_export_collage.clicked.connect(self._on_export_collage)
        cl.addWidget(self.btn_export_collage)

        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._on_clear)
        cl.addWidget(btn_clear)
        ctrl_card.add_layout(cl)

        # Row 2: Live Tile Filter Preset & Multi-Source Comparison Strip (up to 4 sources)
        r2 = QHBoxLayout()
        r2.setSpacing(10)
        r2.addWidget(QLabel("Tile Filter:"))
        self.combo_filter = QComboBox()
        for preset in TILE_FILTER_PRESETS:
            self.combo_filter.addItem(preset, preset)
        self.combo_filter.currentIndexChanged.connect(self._on_filter_changed)
        r2.addWidget(self.combo_filter)

        self.btn_add_compare = QPushButton("➕ Compare Images (0/4)")
        self.btn_add_compare.setToolTip("Mix up to 4 source images evenly across grid tiles")
        self.btn_add_compare.clicked.connect(self._on_add_comparison_images)
        r2.addWidget(self.btn_add_compare)

        self.btn_clear_compare = QPushButton("Clear Compare")
        self.btn_clear_compare.clicked.connect(self.clear_comparison_images)
        r2.addWidget(self.btn_clear_compare)

        self.lbl_compare = QLabel("Single source")
        self.lbl_compare.setStyleSheet("font-size: 11px; color: #94a3b8;")
        r2.addWidget(self.lbl_compare, 1)
        ctrl_card.add_layout(r2)

        lay.addWidget(ctrl_card)

        self.lbl_meta = QLabel("No image loaded.")
        self.lbl_meta.setStyleSheet("font-size: 12px; color: #94a3b8;")
        lay.addWidget(self.lbl_meta)

        view_card = FluentCard()
        vl = view_card._layout
        vl.setContentsMargins(8, 8, 8, 8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.canvas = ImageGridCanvas()
        self.scroll.setWidget(self.canvas)
        vl.addWidget(self.scroll)
        lay.addWidget(view_card, 1)

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def set_theme(self, theme_name: str) -> None:
        self._dark = is_dark_theme(theme_name)
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)
        self._repaint_canvas()

    def update_theme_ui(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def flush_to_db(self) -> None:
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))

    def flush_state_to_db(self) -> None:
        self.flush_to_db()

    def _clear_pixmap_caches(self) -> None:
        self.pixmap_cache.clear()
        for cache_key in list(self._qpixmap_cache_keys):
            QPixmapCache.remove(cache_key)
        self._qpixmap_cache_keys.clear()

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._src_pixmap = None
        self.canvas.configure(
            None,
            copy_count=self.engine.copy_count,
            tile_size=self.engine.tile_size,
            show_border=self.engine.show_border,
            dark=self._dark,
        )
        self._clear_pixmap_caches()

    def open_file(self, path: str) -> None:
        """Open an image file directly (used by Universal Drop routing without modal prompts)."""
        if path:
            self._load_image_file(path, persist=True, show_error_dialog=False)

    def reload_from_db(self) -> None:
        raw = self.db.get_setting(SETTINGS_KEY)
        if isinstance(raw, dict):
            self.engine.load_dict(raw)
        elif isinstance(raw, str) and raw.strip():
            try:
                self.engine.load_dict(json.loads(raw))
            except Exception:
                pass
        self.spin_copies.blockSignals(True)
        self.spin_copies.setValue(self.engine.copy_count)
        self.spin_copies.blockSignals(False)
        self.spin_size.blockSignals(True)
        self.spin_size.setValue(self.engine.tile_size)
        self.spin_size.blockSignals(False)
        self.chk_border.blockSignals(True)
        self.chk_border.setChecked(self.engine.show_border)
        self.chk_border.blockSignals(False)
        self.combo_filter.blockSignals(True)
        f_idx = self.combo_filter.findText(self.engine.filter_mode)
        self.combo_filter.setCurrentIndex(f_idx if f_idx >= 0 else 0)
        self.combo_filter.blockSignals(False)
        self._refresh_compare_status()
        self._refresh_recent_combo()
        if self.engine.last_image_path:
            self._load_image_file(self.engine.last_image_path, persist=False)
        else:
            self._src_pixmap = None
            self._repaint_canvas()

    def _refresh_recent_combo(self) -> None:
        self.combo_recent.blockSignals(True)
        self.combo_recent.clear()
        self.combo_recent.addItem("-- Recent Images --", "")
        for p in self.engine.recent_images:
            self.combo_recent.addItem(os.path.basename(p), p)
        self.combo_recent.blockSignals(False)

    def _on_browse_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Upload Image", "", "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp *.ico)"
        )
        if path:
            self._load_image_file(path, persist=True)

    def _on_pick_recent(self) -> None:
        p = str(self.combo_recent.currentData() or "")
        if p:
            self._load_image_file(p, persist=True)

    def _load_source_pixmap(self, path: str) -> Optional[QPixmap]:
        if not path or not os.path.isfile(path):
            return None
        raw_key = build_image_pixmap_cache_key(id(self), path, 0, "None")
        pm = self.pixmap_cache.get(raw_key)
        if pm is None:
            qpm = QPixmapCache.find(raw_key)
            if qpm is not None and not qpm.isNull():
                pm = qpm
        if pm is None:
            pm = QPixmap(path)
        if pm.isNull():
            return None
        self.pixmap_cache.put(raw_key, pm)
        QPixmapCache.insert(raw_key, pm)
        self._qpixmap_cache_keys.add(raw_key)
        return pm

    def _get_or_build_tile_pixmap(self, path: str, tile_size: int, filter_mode: str) -> Optional[QPixmap]:
        cache_key = build_image_pixmap_cache_key(id(self), path, tile_size, filter_mode)
        cached = self.pixmap_cache.get(cache_key)
        if cached is not None and not cached.isNull():
            return cached
        qpm = QPixmapCache.find(cache_key)
        if qpm is not None and not qpm.isNull():
            self.pixmap_cache.put(cache_key, qpm)
            return qpm
        src_pm = self._load_source_pixmap(path)
        if src_pm is None:
            return None
        baked = ImageGridCanvas._prep_tile_pixmap(src_pm, tile_size, filter_mode)
        self.pixmap_cache.put(cache_key, baked)
        QPixmapCache.insert(cache_key, baked)
        self._qpixmap_cache_keys.add(cache_key)
        return baked

    def _active_source_paths(self) -> List[str]:
        paths: List[str] = []
        for p in self.engine.comparison_paths:
            if p and os.path.isfile(p) and p not in paths:
                paths.append(p)
        if self.engine.last_image_path and os.path.isfile(self.engine.last_image_path):
            if not paths:
                paths.append(self.engine.last_image_path)
            elif self.engine.last_image_path not in paths and len(paths) < MAX_COMPARISON_SOURCES:
                paths.insert(0, self.engine.last_image_path)
        return paths[:MAX_COMPARISON_SOURCES]

    def _refresh_compare_status(self) -> None:
        cnt = len(self.engine.comparison_paths)
        self.btn_add_compare.setText(f"➕ Compare Images ({cnt}/{MAX_COMPARISON_SOURCES})")
        if cnt <= 1:
            self.lbl_compare.setText("Single source" if cnt == 0 else f"Compare: {os.path.basename(self.engine.comparison_paths[0])}")
        else:
            names = ", ".join(os.path.basename(p) for p in self.engine.comparison_paths)
            self.lbl_compare.setText(f"Strip ({cnt}): {names}")

    def set_comparison_paths(self, paths: Sequence[str]) -> None:
        """Set up to 4 comparison image paths evenly mixed across grid tiles."""
        clean: List[str] = []
        for p in paths or ():
            ps = str(p or "").strip()
            if ps and os.path.isfile(ps) and ps not in clean:
                clean.append(ps)
            if len(clean) >= MAX_COMPARISON_SOURCES:
                break
        self.engine.comparison_paths = clean
        if clean and not self.engine.last_image_path:
            self.engine.last_image_path = clean[0]
            self._src_pixmap = self._load_source_pixmap(clean[0])
        self._refresh_compare_status()
        self.flush_to_db()
        self._repaint_canvas()

    def add_comparison_image(self, path: str) -> None:
        """Append one image to the Multi-Source Comparison Strip (max 4)."""
        if not path or not os.path.isfile(path):
            return
        current = list(self.engine.comparison_paths)
        if not current and self.engine.last_image_path and os.path.isfile(self.engine.last_image_path):
            current.append(self.engine.last_image_path)
        if path not in current and len(current) < MAX_COMPARISON_SOURCES:
            current.append(path)
        self.set_comparison_paths(current)

    def clear_comparison_images(self) -> None:
        """Reset comparison strip back to single active source."""
        self.engine.comparison_paths = []
        self._refresh_compare_status()
        self.flush_to_db()
        self._repaint_canvas()

    def _on_add_comparison_images(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select up to 4 Comparison Images",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.gif *.bmp *.ico)",
        )
        if not paths:
            return
        merged = list(self.engine.comparison_paths)
        if not merged and self.engine.last_image_path and os.path.isfile(self.engine.last_image_path):
            merged.append(self.engine.last_image_path)
        for p in paths:
            if p and p not in merged and len(merged) < MAX_COMPARISON_SOURCES:
                merged.append(p)
        self.set_comparison_paths(merged)

    def _on_filter_changed(self) -> None:
        new_mode = str(self.combo_filter.currentText() or "None")
        if new_mode not in TILE_FILTER_PRESETS:
            new_mode = "None"
        self.engine.filter_mode = new_mode
        self._clear_pixmap_caches()
        if self.engine.last_image_path and os.path.isfile(self.engine.last_image_path):
            self._src_pixmap = self._load_source_pixmap(self.engine.last_image_path)
        self.flush_to_db()
        self._repaint_canvas()

    def _load_image_file(self, path: str, persist: bool, show_error_dialog: bool = True) -> None:
        if not os.path.isfile(path):
            self._src_pixmap = None
            self.lbl_meta.setText(f"Saved file not found: {path}")
            self._repaint_canvas()
            return
        pm = self._load_source_pixmap(path)
        if pm is None:
            self.lbl_meta.setText(f"Could not decode image: {os.path.basename(path)}")
            if show_error_dialog:
                QMessageBox.warning(self, "Invalid Image", f"Could not decode image:\n{path}")
            return
        self._src_pixmap = pm
        self.lbl_meta.setText(
            f"Loaded: {os.path.basename(path)} ({pm.width()}×{pm.height()}px) — showing {self.engine.copy_count} copies ({self.engine.tile_size}×{self.engine.tile_size}px)"
        )
        if persist:
            self.engine.record_image_path(path)
            self._refresh_recent_combo()
            self.flush_to_db()
        self._repaint_canvas()

    def _on_settings_changed(self) -> None:
        self.engine.copy_count = int(self.spin_copies.value())
        self.engine.tile_size = int(self.spin_size.value())
        self.engine.show_border = bool(self.chk_border.isChecked())
        self._repaint_canvas()
        if self._src_pixmap is not None:
            self.lbl_meta.setText(
                f"Loaded: {os.path.basename(self.engine.last_image_path)} ({self._src_pixmap.width()}×{self._src_pixmap.height()}px) "
                f"— showing {self.engine.copy_count} copies ({self.engine.tile_size}×{self.engine.tile_size}px)"
            )
        self.flush_to_db()

    def _on_clear(self) -> None:
        self.engine.last_image_path = ""
        self.engine.comparison_paths = []
        self._src_pixmap = None
        self._clear_pixmap_caches()
        self._refresh_compare_status()
        self.lbl_meta.setText("Cleared.")
        self._repaint_canvas()
        self.flush_to_db()

    def _repaint_canvas(self) -> None:
        paths = self._active_source_paths()
        baked: List[QPixmap] = []
        for p in paths:
            tile_pm = self._get_or_build_tile_pixmap(p, self.engine.tile_size, self.engine.filter_mode)
            if tile_pm is not None:
                baked.append(tile_pm)
        if not baked and self._src_pixmap is not None and not self._src_pixmap.isNull():
            baked.append(
                ImageGridCanvas._prep_tile_pixmap(self._src_pixmap, self.engine.tile_size, self.engine.filter_mode)
            )
        self.canvas.configure(
            self._src_pixmap,
            copy_count=self.engine.copy_count,
            tile_size=self.engine.tile_size,
            show_border=self.engine.show_border,
            dark=self._dark,
            filter_mode=self.engine.filter_mode,
            tile_pixmaps=baked,
        )

    def export_collage_image(self, output_path: str, target_width: int = 3840) -> str:
        """Render the current grid tiles to a high-res PNG/JPG/WebP collage image."""
        if self._src_pixmap is None or self._src_pixmap.isNull():
            raise ValueError("Load an image first before exporting a collage.")
        cols, _rows, _ = compute_grid_geometry(
            max(800, int(target_width)),
            self.engine.copy_count,
            self.engine.tile_size,
            gap=5,
            padding=16,
        )
        cols = max(1, cols)
        rows = max(1, (self.engine.copy_count + cols - 1) // cols)
        tile_px = max(32, int((target_width - 32 - (cols - 1) * 6) // cols))
        tile_px = min(256, max(tile_px, self.engine.tile_size))
        gap = 6
        pad = 16
        img_w = pad * 2 + cols * tile_px + max(0, cols - 1) * gap
        img_h = pad * 2 + rows * tile_px + max(0, rows - 1) * gap
        # Cap total surface area safely (< ~48MP) so Qt QImage allocation always succeeds cleanly
        while img_w * img_h > 48_000_000 and tile_px > 24:
            tile_px = max(24, int(tile_px * 0.8))
            img_w = pad * 2 + cols * tile_px + max(0, cols - 1) * gap
            img_h = pad * 2 + rows * tile_px + max(0, rows - 1) * gap

        paths = self._active_source_paths()
        baked_tiles: List[QPixmap] = []
        for p in paths:
            src_pm = self._load_source_pixmap(p)
            if src_pm is not None and not src_pm.isNull():
                baked_tiles.append(ImageGridCanvas._prep_tile_pixmap(src_pm, tile_px, self.engine.filter_mode))
        if not baked_tiles:
            baked_tiles.append(ImageGridCanvas._prep_tile_pixmap(self._src_pixmap, tile_px, self.engine.filter_mode))

        canvas = QImage(img_w, img_h, QImage.Format_ARGB32)
        canvas.fill(QColor("#0F1219" if self._dark else "#F8FAFC"))
        p = QPainter(canvas)
        if self.engine.show_border:
            p.setPen(QPen(QColor("#475569" if self._dark else "#333333"), 1))
        _paint_tile_grid(
            p,
            baked_tiles,
            self.engine.copy_count,
            cols,
            tile_px,
            gap,
            pad,
            self.engine.show_border,
            self.engine.filter_mode,
        )
        p.end()
        if not canvas.save(output_path):
            raise RuntimeError(f"Failed to save collage image to {output_path}")
        return output_path

    def _on_export_collage(self) -> None:
        if self._src_pixmap is None or self._src_pixmap.isNull():
            QMessageBox.information(self, "Export 4K Collage", "Please upload an image first.")
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export 4K Collage",
            "collage_500i_4k.png",
            "PNG Image (*.png);;JPEG Image (*.jpg);;WebP Image (*.webp)",
        )
        if not out_path:
            return
        try:
            saved = self.export_collage_image(out_path)
            self.lbl_meta.setText(f"Saved 4K collage: {os.path.basename(saved)}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

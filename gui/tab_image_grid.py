"""500x Image Grid Workspace View (500i desktop port).

Renders 500 (default, configurable 1..2000) bordered square cover-cropped copies
of an uploaded image at 60 FPS using a single cached QPixmap painted onto a
responsive ImageGridCanvas inside a QScrollArea.
"""

from __future__ import annotations

import json
import os
from typing import Optional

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
    MAX_COPY_COUNT,
    MAX_PIXMAP_CACHE_KB,
    build_image_pixmap_cache_key,
    compute_cover_crop_rect,
    compute_grid_geometry,
)
from gui.components import FluentCard
from gui.theme import is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets

SETTINGS_KEY = "imagegrid500_state"


class ImageGridCanvas(QWidget):
    """High-speed canvas painting up to 2,000 copies of a single cached tile pixmap."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._tile_pixmap: Optional[QPixmap] = None
        self._copy_count: int = DEFAULT_COPY_COUNT
        self._tile_size: int = DEFAULT_TILE_SIZE
        self._show_border: bool = True
        self._dark: bool = True
        self._gap: int = 5
        self._padding: int = 10

    def configure(
        self,
        src_pixmap: Optional[QPixmap],
        copy_count: int,
        tile_size: int,
        show_border: bool,
        dark: bool,
    ) -> None:
        self._copy_count = copy_count
        self._tile_size = tile_size
        self._show_border = show_border
        self._dark = dark
        if src_pixmap is not None and not src_pixmap.isNull():
            cx, cy, cs, _ = compute_cover_crop_rect(src_pixmap.width(), src_pixmap.height())
            cropped = src_pixmap.copy(cx, cy, cs, cs)
            self._tile_pixmap = cropped.scaled(tile_size, tile_size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        else:
            self._tile_pixmap = None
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
        if self._tile_pixmap is None:
            painter.setPen(QColor("#94a3b8" if self._dark else "#475569"))
            painter.drawText(self.rect(), Qt.AlignCenter, "Upload an image above to generate 500 copies.")
            return

        w = max(200, self.width())
        cols, _, _ = compute_grid_geometry(w, self._copy_count, self._tile_size, gap=self._gap, padding=self._padding)
        step = self._tile_size + self._gap
        border_col = QColor("#475569" if self._dark else "#333333")
        painter.setPen(QPen(border_col, 1))
        visible_rect = event.rect()

        for i in range(self._copy_count):
            row = i // cols
            col = i % cols
            x = self._padding + col * step
            y = self._padding + row * step
            if y + self._tile_size < visible_rect.top() or y > visible_rect.bottom():
                continue
            painter.drawPixmap(x, y, self._tile_pixmap)
            if self._show_border:
                painter.drawRect(x, y, self._tile_size - 1, self._tile_size - 1)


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

    def _load_image_file(self, path: str, persist: bool, show_error_dialog: bool = True) -> None:
        if not os.path.isfile(path):
            self._src_pixmap = None
            self.lbl_meta.setText(f"Saved file not found: {path}")
            self._repaint_canvas()
            return
        cache_key = build_image_pixmap_cache_key(id(self), path, 0)
        pm = self.pixmap_cache.get(cache_key)
        if pm is None:
            qpm = QPixmapCache.find(cache_key)
            if qpm is not None and not qpm.isNull():
                pm = qpm
        if pm is None:
            pm = QPixmap(path)
        if pm.isNull():
            self.lbl_meta.setText(f"Could not decode image: {os.path.basename(path)}")
            if show_error_dialog:
                QMessageBox.warning(self, "Invalid Image", f"Could not decode image:\n{path}")
            return
        self.pixmap_cache.put(cache_key, pm)
        QPixmapCache.insert(cache_key, pm)
        self._qpixmap_cache_keys.add(cache_key)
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
        self._src_pixmap = None
        self._clear_pixmap_caches()
        self.lbl_meta.setText("Cleared.")
        self._repaint_canvas()
        self.flush_to_db()

    def _repaint_canvas(self) -> None:
        self.canvas.configure(
            self._src_pixmap,
            copy_count=self.engine.copy_count,
            tile_size=self.engine.tile_size,
            show_border=self.engine.show_border,
            dark=self._dark,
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

        cx, cy, cs, _ = compute_cover_crop_rect(self._src_pixmap.width(), self._src_pixmap.height())
        cropped = self._src_pixmap.copy(cx, cy, cs, cs).scaled(tile_px, tile_px, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        canvas = QImage(img_w, img_h, QImage.Format_ARGB32)
        canvas.fill(QColor("#0F1219" if self._dark else "#F8FAFC"))
        p = QPainter(canvas)
        if self.engine.show_border:
            p.setPen(QPen(QColor("#475569" if self._dark else "#333333"), 1))
        step = tile_px + gap
        for i in range(self.engine.copy_count):
            r = i // cols
            c = i % cols
            x = pad + c * step
            y = pad + r * step
            p.drawPixmap(x, y, cropped)
            if self.engine.show_border:
                p.drawRect(x, y, tile_px - 1, tile_px - 1)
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

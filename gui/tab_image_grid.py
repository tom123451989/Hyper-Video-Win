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
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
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
    MAX_COPY_COUNT,
    compute_cover_crop_rect,
    compute_grid_geometry,
)
from gui.components import FluentCard, sync_theme_selector
from gui.theme import is_dark_theme
from gui.web_host import build_workspace_nav_rail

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
        self._src_pixmap: Optional[QPixmap] = None
        self._dark = True
        self._build_ui()
        self.reload_from_db()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.nav_rail, self._rail_refs = build_workspace_nav_rail(
            parent=self,
            title="500x Image Grid",
            subtitle="Fast Cached Tile Duplicator",
            active_pill_label="🖼️  500x Image Grid",
            on_home=lambda: self.switch_app_requested.emit("welcome"),
            on_about=self.about_requested.emit,
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
            extra_sidebar_note="Default: 500 bordered 30×30px tiles",
        )
        root.addWidget(self.nav_rail)

        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        hdr_eye = QLabel("500I HIGH-SPEED RENDERER  •  SQLITE PERSISTENT")
        hdr_eye.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: #60CDFF;")
        hdr_title = QLabel("500x Image Grid Viewer")
        hdr_title.setStyleSheet("font-size: 24px; font-weight: 800;")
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

        root.addWidget(main, 1)

    def toggle_nav_rail(self) -> None:
        self.nav_rail.toggle()

    def set_theme(self, theme_name: str) -> None:
        self._dark = is_dark_theme(theme_name)
        sync_theme_selector(self._rail_refs["combo_theme"], theme_name)
        btn_t = self._rail_refs.get("btn_theme_toggle")
        if isinstance(btn_t, QPushButton):
            btn_t.setText("🌙 Dark Mode" if theme_name == "light" else "☀️ Light Mode")
        self._repaint_canvas()

    def flush_to_db(self) -> None:
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))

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

    def _load_image_file(self, path: str, persist: bool) -> None:
        if not os.path.isfile(path):
            self._src_pixmap = None
            self.lbl_meta.setText(f"Saved file not found: {path}")
            self._repaint_canvas()
            return
        pm = QPixmap(path)
        if pm.isNull():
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
        self._src_pixmap = None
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

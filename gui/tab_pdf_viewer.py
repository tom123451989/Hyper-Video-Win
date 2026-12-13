"""PDF Thumbnail Viewer Workspace View (pdfviewer4 desktop port).

100% offline PDF thumbnail grid using PySide6.QtPdf.QPdfDocument with:
  - Eager first-5-page priority rendering + lazy incremental viewport pump
  - Bounded LRU pixmap cache (250 pages)
  - Presets from Ultra Compact (60px) to Large (280px)
  - Click-to-open High-Res Page Inspector modal
  - SQLite persistence (last_pdf_path, thumb_width, recent_pdfs)
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap, QPixmapCache
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.pdf_thumbs_engine import (
    EAGER_INITIAL_PAGES,
    MAX_LRU_THUMBNAILS,
    MAX_PIXMAP_CACHE_KB,
    THUMB_PRESETS,
    PdfThumbsEngine,
    ThumbnailLruCache,
    build_pdf_pixmap_cache_key,
    compute_thumb_size,
    plan_thumbnail_render_order,
)
from gui.components import FluentCard
from gui.theme import is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets

SETTINGS_KEY = "pdfviewer4_state"


class PdfPageTile(QFrame):
    """Lightweight PDF page tile holding thumbnail placeholder and page caption."""

    clicked = Signal(int)

    def __init__(self, page_idx: int, thumb_w: int, thumb_h: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.page_idx = page_idx
        self.thumb_w = thumb_w
        self.thumb_h = thumb_h
        self.setObjectName("Card")
        self.setCursor(Qt.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        self.lbl_img = QLabel("...")
        self.lbl_img.setFixedSize(thumb_w, thumb_h)
        self.lbl_img.setAlignment(Qt.AlignCenter)
        self.lbl_img.setStyleSheet("background: #ffffff; color: #64748b; border: 1px solid #cbd5e1;")
        lay.addWidget(self.lbl_img, 0, Qt.AlignCenter)

        self.lbl_page = QLabel(f"Page {page_idx + 1}")
        self.lbl_page.setAlignment(Qt.AlignCenter)
        self.lbl_page.setStyleSheet("font-size: 11px; color: #94a3b8;")
        lay.addWidget(self.lbl_page)

    def set_thumbnail(self, pm: Optional[QPixmap]) -> None:
        if pm is not None and not pm.isNull():
            self.lbl_img.setPixmap(pm)
            self.lbl_img.setText("")
        else:
            self.lbl_img.setPixmap(QPixmap())
            self.lbl_img.setText("...")

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.page_idx)
        super().mouseReleaseEvent(event)


class PdfPageInspectorDialog(QDialog):
    """High-resolution modal page viewer with Prev/Next navigation."""

    def __init__(self, doc: QPdfDocument, start_page: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.page_idx = max(0, min(doc.pageCount() - 1, start_page))
        self.setWindowTitle(f"PDF Page Inspector — Page {self.page_idx + 1} / {doc.pageCount()}")
        self.resize(840, 740)

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.btn_prev = QPushButton("← Previous")
        self.btn_prev.clicked.connect(self._prev)
        self.lbl_pos = QLabel()
        self.btn_next = QPushButton("Next →")
        self.btn_next.clicked.connect(self._next)
        top.addWidget(self.btn_prev)
        top.addStretch()
        top.addWidget(self.lbl_pos)
        top.addStretch()
        top.addWidget(self.btn_next)
        lay.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.lbl_view = QLabel()
        self.lbl_view.setAlignment(Qt.AlignCenter)
        self.scroll.setWidget(self.lbl_view)
        lay.addWidget(self.scroll, 1)
        self._render_current()

    def _prev(self) -> None:
        if self.page_idx > 0:
            self.page_idx -= 1
            self._render_current()

    def _next(self) -> None:
        if self.page_idx < self.doc.pageCount() - 1:
            self.page_idx += 1
            self._render_current()

    def _render_current(self) -> None:
        total = self.doc.pageCount()
        self.setWindowTitle(f"PDF Page Inspector — Page {self.page_idx + 1} / {total}")
        self.lbl_pos.setText(f"Page {self.page_idx + 1} of {total}")
        self.btn_prev.setEnabled(self.page_idx > 0)
        self.btn_next.setEnabled(self.page_idx < total - 1)
        pt = self.doc.pagePointSize(self.page_idx)
        w, h = compute_thumb_size(pt.width(), pt.height(), 780)
        img = self.doc.render(self.page_idx, QSize(w, h))
        self.lbl_view.setPixmap(QPixmap.fromImage(img))


class PdfViewerWorkspace(QWidget):
    """App #9: PDF Thumbnail Viewer (pdfviewer4)."""

    switch_app_requested = Signal(str)
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    global_db_requested = Signal()

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = PdfThumbsEngine()
        self.doc = QPdfDocument(self)
        self.cache = ThumbnailLruCache(MAX_LRU_THUMBNAILS)
        self._qpixmap_cache_keys: set[str] = set()
        if QPixmapCache.cacheLimit() > MAX_PIXMAP_CACHE_KB:
            QPixmapCache.setCacheLimit(MAX_PIXMAP_CACHE_KB)
        self._tiles: Dict[int, PdfPageTile] = {}
        self._render_queue: List[int] = []
        self._dark = True
        self._disposed = False

        self._pump_timer = QTimer(self)
        self._pump_timer.setInterval(12)
        self._pump_timer.timeout.connect(self._pump_next_thumbnail)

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

        hdr_eye = QLabel("PDFVIEWER4 OFFLINE ENGINE  •  SQLITE PERSISTENT")
        hdr_eye.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: #60CDFF;")
        hdr_title = QLabel("PDF Thumbnail Viewer")
        hdr_title.setStyleSheet("font-size: 22px; font-weight: 800;")
        lay.addWidget(hdr_eye)
        lay.addWidget(hdr_title)

        ctrl = FluentCard()
        cl = QHBoxLayout()
        cl.setSpacing(10)

        btn_open = QPushButton("Open PDF...")
        btn_open.setObjectName("PrimaryBtn")
        btn_open.clicked.connect(self._on_open_pdf)
        cl.addWidget(btn_open)

        cl.addWidget(QLabel("Recent:"))
        self.combo_recent = QComboBox()
        self.combo_recent.setMinimumWidth(200)
        self.combo_recent.currentIndexChanged.connect(self._on_pick_recent)
        cl.addWidget(self.combo_recent, 1)

        cl.addWidget(QLabel("Thumbnail Size:"))
        self.combo_size = QComboBox()
        for label, px in THUMB_PRESETS:
            self.combo_size.addItem(label, px)
        self.combo_size.currentIndexChanged.connect(self._on_size_changed)
        cl.addWidget(self.combo_size)

        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._on_clear)
        cl.addWidget(btn_clear)
        ctrl.add_layout(cl)
        lay.addWidget(ctrl)

        self.lbl_meta = QLabel("Select a PDF file to render thumbnails offline.")
        self.lbl_meta.setStyleSheet("font-size: 12px; color: #94a3b8;")
        lay.addWidget(self.lbl_meta)

        view_card = FluentCard()
        vl = view_card._layout
        vl.setContentsMargins(8, 8, 8, 8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.verticalScrollBar().valueChanged.connect(self._schedule_visible_pages)

        self.grid_host = QWidget()
        self.grid_layout = QGridLayout(self.grid_host)
        self.grid_layout.setContentsMargins(8, 8, 8, 8)
        self.grid_layout.setSpacing(10)
        self.scroll.setWidget(self.grid_host)
        vl.addWidget(self.scroll)
        lay.addWidget(view_card, 1)

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def set_theme(self, theme_name: str) -> None:
        self._dark = is_dark_theme(theme_name)
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)

    def update_theme_ui(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def flush_to_db(self) -> None:
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))

    def flush_state_to_db(self) -> None:
        self.flush_to_db()

    def _clear_pixmap_caches(self) -> None:
        self.cache.clear()
        for cache_key in list(self._qpixmap_cache_keys):
            QPixmapCache.remove(cache_key)
        self._qpixmap_cache_keys.clear()

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._pump_timer.stop()
        self._render_queue.clear()
        try:
            self.doc.close()
        except Exception:
            pass
        self._clear_pixmap_caches()
        self._clear_grid()

    def open_file(self, path: str) -> None:
        """Open a PDF file directly (used by Universal Drop routing without modal prompts)."""
        if path:
            self._load_pdf(path, persist=True, show_error_dialog=False)

    def reload_from_db(self) -> None:
        raw = self.db.get_setting(SETTINGS_KEY)
        if isinstance(raw, dict):
            self.engine.load_dict(raw)
        elif isinstance(raw, str) and raw.strip():
            try:
                self.engine.load_dict(json.loads(raw))
            except Exception:
                pass
        self.combo_size.blockSignals(True)
        idx = self.combo_size.findData(self.engine.thumb_width)
        self.combo_size.setCurrentIndex(idx if idx >= 0 else 1)
        self.combo_size.blockSignals(False)
        self._refresh_recent()
        if self.engine.last_pdf_path:
            self._load_pdf(self.engine.last_pdf_path, persist=False)
        else:
            self._clear_grid()

    def _refresh_recent(self) -> None:
        self.combo_recent.blockSignals(True)
        self.combo_recent.clear()
        self.combo_recent.addItem("-- Recent PDFs --", "")
        for p in self.engine.recent_pdfs:
            self.combo_recent.addItem(os.path.basename(p), p)
        self.combo_recent.blockSignals(False)

    def _on_open_pdf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF Files (*.pdf)")
        if path:
            self._load_pdf(path, persist=True)

    def _on_pick_recent(self) -> None:
        p = str(self.combo_recent.currentData() or "")
        if p:
            self._load_pdf(p, persist=True)

    def _on_size_changed(self) -> None:
        self.engine.thumb_width = int(self.combo_size.currentData() or 110)
        self.flush_to_db()
        if self.engine.last_pdf_path and os.path.isfile(self.engine.last_pdf_path):
            self._clear_pixmap_caches()
            self._rebuild_tiles()

    def _on_clear(self) -> None:
        self._pump_timer.stop()
        self.doc.close()
        self._clear_pixmap_caches()
        self.engine.last_pdf_path = ""
        self._clear_grid()
        self.lbl_meta.setText("Cleared.")
        self.flush_to_db()

    def _clear_grid(self) -> None:
        self._tiles.clear()
        self._render_queue.clear()
        while self.grid_layout.count():
            it = self.grid_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _load_pdf(self, path: str, persist: bool, show_error_dialog: bool = True) -> None:
        self._pump_timer.stop()
        self._clear_pixmap_caches()
        self._clear_grid()
        if not os.path.isfile(path):
            self.lbl_meta.setText(f"Saved PDF not found: {path}")
            return
        err = self.doc.load(path)
        if err != QPdfDocument.Error.None_:
            self.lbl_meta.setText(f"Could not open PDF: {os.path.basename(path)}")
            if show_error_dialog:
                QMessageBox.warning(self, "PDF Load Error", f"Could not open PDF:\n{path}")
            return
        if persist:
            self.engine.record_pdf_path(path)
            self._refresh_recent()
            self.flush_to_db()
        self.lbl_meta.setText(f"Loaded: {os.path.basename(path)} — {self.doc.pageCount()} pages (Click page to zoom)")
        self._rebuild_tiles()

    def _rebuild_tiles(self) -> None:
        self._clear_grid()
        total = self.doc.pageCount()
        if total <= 0:
            return
        cell_w = self.engine.thumb_width + 24
        avail = max(320, self.scroll.viewport().width() - 24)
        cols = max(1, avail // cell_w)

        for idx in range(total):
            pt = self.doc.pagePointSize(idx)
            tw, th = compute_thumb_size(pt.width(), pt.height(), self.engine.thumb_width)
            tile = PdfPageTile(idx, tw, th, parent=self.grid_host)
            tile.clicked.connect(self._open_page_inspector)
            cached = self.cache.get(idx)
            if cached is not None:
                tile.set_thumbnail(cached)
            self._tiles[idx] = tile
            self.grid_layout.addWidget(tile, idx // cols, idx % cols, Qt.AlignTop | Qt.AlignHCenter)

        # Render eager initial batch immediately, then lazy visible queue
        eager_limit = min(EAGER_INITIAL_PAGES, total)
        for idx in range(eager_limit):
            self._render_page_now(idx)
        self._schedule_visible_pages()

    def _visible_page_indices(self) -> List[int]:
        vp = self.scroll.viewport()
        top_y = self.scroll.verticalScrollBar().value() - 150
        bot_y = self.scroll.verticalScrollBar().value() + vp.height() + 150
        visible: List[int] = []
        for idx, tile in self._tiles.items():
            g = tile.geometry()
            if g.bottom() >= top_y and g.top() <= bot_y:
                visible.append(idx)
        return visible

    def _schedule_visible_pages(self) -> None:
        total = self.doc.pageCount()
        if total <= 0:
            return
        plan = plan_thumbnail_render_order(
            page_count=total,
            visible_indices=self._visible_page_indices(),
            already_cached=self.cache.keys(),
        )
        if plan:
            self._render_queue = plan
            if not self._pump_timer.isActive():
                self._pump_timer.start()

    def _render_page_now(self, page_idx: int) -> None:
        if self._disposed:
            return
        tile = self._tiles.get(page_idx)
        if tile is None:
            return
        cached = self.cache.get(page_idx)
        cache_key = build_pdf_pixmap_cache_key(id(self), self.engine.last_pdf_path, self.engine.thumb_width, page_idx)
        if cached is None:
            qpm = QPixmapCache.find(cache_key)
            if qpm is not None and not qpm.isNull():
                cached = qpm
                self.cache.put(page_idx, cached)
        if cached is not None:
            tile.set_thumbnail(cached)
            return
        pt = self.doc.pagePointSize(page_idx)
        tw, th = compute_thumb_size(pt.width(), pt.height(), self.engine.thumb_width)
        img = self.doc.render(page_idx, QSize(tw, th))
        pm = QPixmap.fromImage(img)
        self.cache.put(page_idx, pm)
        if not pm.isNull():
            QPixmapCache.insert(cache_key, pm)
            self._qpixmap_cache_keys.add(cache_key)
        tile.set_thumbnail(pm)

    def _pump_next_thumbnail(self) -> None:
        if self._disposed or not self._render_queue:
            self._pump_timer.stop()
            return
        idx = self._render_queue.pop(0)
        self._render_page_now(idx)

    def _open_page_inspector(self, page_idx: int) -> None:
        if self.doc.pageCount() <= 0:
            return
        dlg = PdfPageInspectorDialog(self.doc, page_idx, parent=self)
        dlg.exec()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.doc.pageCount() > 0:
            QTimer.singleShot(80, self._relayout_columns_only)

    def _relayout_columns_only(self) -> None:
        if self._disposed or not self._tiles:
            return
        cell_w = self.engine.thumb_width + 24
        avail = max(320, self.scroll.viewport().width() - 24)
        cols = max(1, avail // cell_w)
        while self.grid_layout.count():
            self.grid_layout.takeAt(0)
        for idx in sorted(self._tiles.keys()):
            self.grid_layout.addWidget(self._tiles[idx], idx // cols, idx % cols, Qt.AlignTop | Qt.AlignHCenter)
        self._schedule_visible_pages()

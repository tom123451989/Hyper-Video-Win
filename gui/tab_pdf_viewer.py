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
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QPixmapCache, QShortcut
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.pdf_thumbs_engine import (
    EAGER_INITIAL_PAGES,
    MAX_LRU_THUMBNAILS,
    MAX_PIXMAP_CACHE_KB,
    THUMB_PRESETS,
    PdfBookmarksStore,
    PdfThumbsEngine,
    ThumbnailLruCache,
    build_pdf_pixmap_cache_key,
    compute_thumb_size,
    export_pdf_page_subset,
    extract_pdf_page_text,
    merge_pdfs_rendered,
    normalize_pdf_path,
    parse_page_range_expr,
    plan_thumbnail_render_order,
    search_pdf_text_pages,
)
from gui.components import FluentCard, WorkerTaskRunner
from gui.theme import ThemeTokens, get_theme_tokens, is_dark_theme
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
        lay.addWidget(self.lbl_img, 0, Qt.AlignCenter)

        self.lbl_page = QLabel(f"Page {page_idx + 1}")
        self.lbl_page.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl_page)
        self._bookmarked = False
        self._is_active = False
        self._is_match = False
        self._tokens: ThemeTokens = get_theme_tokens("dark")
        self.apply_theme(self._tokens)

    def set_bookmarked(self, bookmarked: bool) -> None:
        self._bookmarked = bool(bookmarked)
        suffix = " 🔖" if self._bookmarked else ""
        self.lbl_page.setText(f"Page {self.page_idx + 1}{suffix}")

    def apply_theme(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self.lbl_img.setStyleSheet(
            f"background: #ffffff; color: {tokens.text_muted}; border: 1px solid {tokens.border_card};"
        )
        self.lbl_page.setStyleSheet(f"font-size: 11px; color: {tokens.text_muted};")
        self._apply_highlight_style()

    def _apply_highlight_style(self) -> None:
        if self._is_active:
            self.setStyleSheet(f"PdfPageTile {{ border: 2px solid {self._tokens.accent}; border-radius: 6px; }}")
        elif self._is_match:
            self.setStyleSheet(f"PdfPageTile {{ border: 2px solid {self._tokens.toast_warning}; border-radius: 6px; }}")
        else:
            self.setStyleSheet("")

    def set_highlight_state(self, is_active: bool = False, is_match: bool = False) -> None:
        self._is_active = bool(is_active)
        self._is_match = bool(is_match)
        self._apply_highlight_style()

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


def _set_dialog_busy(
    buttons: QDialogButtonBox,
    controls: List[QWidget],
    prog_bar: QProgressBar,
    status_label: QLabel,
    busy: bool,
    status_text: str = "",
) -> None:
    """Toggle busy progress state and disable controls cleanly during PDF worker execution."""
    ok_btn = buttons.button(QDialogButtonBox.Ok)
    if ok_btn is not None:
        ok_btn.setEnabled(not busy)
    for w in controls:
        w.setEnabled(not busy)
    prog_bar.setVisible(busy)
    status_label.setText(status_text if busy else "")


class PdfExportPagesDialog(QDialog):
    """Modal dialog for non-blocking page-range subset export via QPdfWriter."""

    def __init__(
        self,
        doc: QPdfDocument,
        default_range: str = "1",
        parent: Optional[QWidget] = None,
        source_pdf_path: str = "",
    ) -> None:
        super().__init__(parent)
        self.doc = doc
        self._page_count = max(0, int(doc.pageCount()))
        inferred_path = getattr(parent, "_current_pdf_path", "") or getattr(
            getattr(parent, "engine", None), "last_pdf_path", ""
        )
        self._source_pdf_path = str(source_pdf_path or inferred_path or "")
        self._runner = WorkerTaskRunner(self)
        self._closed = False
        self._is_running = False
        self.setWindowTitle("Export PDF Page Subset")
        self.resize(420, 220)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        total = max(1, self._page_count)
        self.edit_range = QLineEdit(default_range or f"1-{total}")
        self.edit_range.setPlaceholderText(f"e.g. 1-3, 5 (1..{total})")
        form.addRow(f"Page range (1-{total}):", self.edit_range)

        self.combo_dpi = QComboBox()
        for dpi in (100, 150, 200, 300):
            self.combo_dpi.addItem(f"{dpi} DPI", dpi)
        self.combo_dpi.setCurrentIndex(1)
        form.addRow("Render quality:", self.combo_dpi)
        lay.addLayout(form)

        self.lbl_status = QLabel("")
        self.prog_busy = QProgressBar()
        self.prog_busy.setRange(0, 0)
        self.prog_busy.setVisible(False)
        lay.addWidget(self.lbl_status)
        lay.addWidget(self.prog_busy)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Export PDF...")
        self.buttons.accepted.connect(self._on_accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.exported_path: str = ""
        self.exported_count: int = 0

    def reject(self) -> None:
        self._closed = True
        super().reject()

    def closeEvent(self, event) -> None:
        self._closed = True
        super().closeEvent(event)

    def _on_accept(self) -> None:
        if self._is_running:
            return
        try:
            indices = parse_page_range_expr(self.edit_range.text(), self._page_count)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Page Range", str(exc))
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Save Extracted PDF", "extracted_pages.pdf", "PDF Files (*.pdf)")
        if not out_path:
            return
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"
        src_path = self._source_pdf_path
        if src_path and normalize_pdf_path(out_path) == normalize_pdf_path(src_path):
            QMessageBox.warning(self, "Invalid Output Path", "Cannot overwrite the currently open source PDF.")
            return
        if not src_path or not os.path.isfile(src_path):
            QMessageBox.warning(self, "Export Failed", "Source PDF file is unavailable on disk.")
            return

        dpi = int(self.combo_dpi.currentData() or 150)
        self._is_running = True
        _set_dialog_busy(
            self.buttons,
            [self.edit_range, self.combo_dpi],
            self.prog_busy,
            self.lbl_status,
            True,
            "Exporting selected pages...",
        )

        def _worker_export() -> int:
            worker_doc = QPdfDocument()
            try:
                err = worker_doc.load(src_path)
                if err != QPdfDocument.Error.None_:
                    raise RuntimeError(f"Could not open source PDF '{src_path}'.")
                return export_pdf_page_subset(worker_doc, indices, out_path, dpi=dpi, source_path=src_path)
            finally:
                worker_doc.close()

        def _on_done(count: int) -> None:
            self._is_running = False
            if self._closed:
                return
            _set_dialog_busy(self.buttons, [self.edit_range, self.combo_dpi], self.prog_busy, self.lbl_status, False)
            self.exported_path = out_path
            self.exported_count = int(count)
            self.accept()

        def _on_err(msg: str) -> None:
            self._is_running = False
            if self._closed:
                return
            _set_dialog_busy(self.buttons, [self.edit_range, self.combo_dpi], self.prog_busy, self.lbl_status, False)
            QMessageBox.warning(self, "Export Failed", f"Could not export PDF:\n{msg}")

        self._runner.submit(_worker_export, on_result=_on_done, on_error=_on_err)


class PdfCombineDialog(QDialog):
    """Modal dialog for non-blocking multi-PDF combine via QPdfWriter."""

    def __init__(self, initial_pdf: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._runner = WorkerTaskRunner(self)
        self._closed = False
        self._is_running = False
        self.setWindowTitle("Combine PDFs")
        self.resize(500, 360)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Add PDF files in merge order:"))
        self.list_files = QListWidget()
        if initial_pdf and os.path.isfile(initial_pdf):
            self._add_path_item(initial_pdf)
        lay.addWidget(self.list_files, 1)

        row_btns = QHBoxLayout()
        btn_add = QPushButton("Add PDFs...")
        btn_add.clicked.connect(self._on_add_files)
        btn_up = QPushButton("Move Up")
        btn_up.clicked.connect(lambda: self._move_selected(-1))
        btn_down = QPushButton("Move Down")
        btn_down.clicked.connect(lambda: self._move_selected(1))
        btn_remove = QPushButton("Remove")
        btn_remove.clicked.connect(self._on_remove)
        self._controls: List[QWidget] = [self.list_files, btn_add, btn_up, btn_down, btn_remove]
        for b in (btn_add, btn_up, btn_down, btn_remove):
            row_btns.addWidget(b)
        lay.addLayout(row_btns)

        dpi_row = QHBoxLayout()
        dpi_row.addWidget(QLabel("Render quality:"))
        self.combo_dpi = QComboBox()
        for dpi in (100, 150, 200, 300):
            self.combo_dpi.addItem(f"{dpi} DPI", dpi)
        self.combo_dpi.setCurrentIndex(1)
        self._controls.append(self.combo_dpi)
        dpi_row.addWidget(self.combo_dpi)
        dpi_row.addStretch()
        lay.addLayout(dpi_row)

        self.lbl_status = QLabel("")
        self.prog_busy = QProgressBar()
        self.prog_busy.setRange(0, 0)
        self.prog_busy.setVisible(False)
        lay.addWidget(self.lbl_status)
        lay.addWidget(self.prog_busy)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Combine & Save...")
        self.buttons.accepted.connect(self._on_accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.merged_path: str = ""
        self.merged_pages: int = 0

    def reject(self) -> None:
        self._closed = True
        super().reject()

    def closeEvent(self, event) -> None:
        self._closed = True
        super().closeEvent(event)

    def _add_path_item(self, path: str) -> None:
        item = QListWidgetItem(f"{os.path.basename(path)}  —  {path}")
        item.setData(Qt.UserRole, path)
        self.list_files.addItem(item)

    def _on_add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Select PDFs to Combine", "", "PDF Files (*.pdf)")
        for p in paths:
            if p:
                self._add_path_item(p)

    def _move_selected(self, delta: int) -> None:
        row = self.list_files.currentRow()
        if row < 0:
            return
        target = row + delta
        if not (0 <= target < self.list_files.count()):
            return
        item = self.list_files.takeItem(row)
        self.list_files.insertItem(target, item)
        self.list_files.setCurrentRow(target)

    def _on_remove(self) -> None:
        row = self.list_files.currentRow()
        if row >= 0:
            self.list_files.takeItem(row)

    def _on_accept(self) -> None:
        if self._is_running:
            return
        paths = [str(self.list_files.item(i).data(Qt.UserRole) or "") for i in range(self.list_files.count())]
        paths = [p for p in paths if p]
        if len(paths) < 2:
            QMessageBox.warning(self, "Combine PDFs", "Select at least two PDF files to combine.")
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Save Combined PDF", "combined.pdf", "PDF Files (*.pdf)")
        if not out_path:
            return
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"
        norm_out = normalize_pdf_path(out_path)
        if any(normalize_pdf_path(p) == norm_out for p in paths):
            QMessageBox.warning(self, "Invalid Output Path", "Cannot overwrite one of the input PDF files.")
            return

        dpi = int(self.combo_dpi.currentData() or 150)
        self._is_running = True
        _set_dialog_busy(self.buttons, self._controls, self.prog_busy, self.lbl_status, True, "Combining PDFs...")

        def _on_done(count: int) -> None:
            self._is_running = False
            if self._closed:
                return
            _set_dialog_busy(self.buttons, self._controls, self.prog_busy, self.lbl_status, False)
            self.merged_path = out_path
            self.merged_pages = int(count)
            self.accept()

        def _on_err(msg: str) -> None:
            self._is_running = False
            if self._closed:
                return
            _set_dialog_busy(self.buttons, self._controls, self.prog_busy, self.lbl_status, False)
            QMessageBox.warning(self, "Combine Failed", f"Could not combine PDFs:\n{msg}")

        self._runner.submit(merge_pdfs_rendered, paths, out_path, dpi=dpi, on_result=_on_done, on_error=_on_err)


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
        self.bookmarks_store = PdfBookmarksStore(self.db)
        self.doc = QPdfDocument(self)
        self.cache = ThumbnailLruCache(MAX_LRU_THUMBNAILS)
        self._qpixmap_cache_keys: set[str] = set()
        if QPixmapCache.cacheLimit() > MAX_PIXMAP_CACHE_KB:
            QPixmapCache.setCacheLimit(MAX_PIXMAP_CACHE_KB)
        self._tiles: Dict[int, PdfPageTile] = {}
        self._render_queue: List[int] = []
        self._search_matches: List[Tuple[int, str]] = []
        self._search_match_idx: int = -1
        self._search_generation: int = 0
        self._current_page_idx: int = 0
        self._current_pdf_path: str = ""
        self._theme_name: str = "dark"
        self._dark = True
        self._disposed = False

        self._runner = WorkerTaskRunner(self)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self._execute_debounced_search)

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

        self.hdr_eye = QLabel("PDFVIEWER4 OFFLINE ENGINE  •  SQLITE PERSISTENT")
        hdr_title = QLabel("PDF Thumbnail Viewer")
        hdr_title.setStyleSheet("font-size: 22px; font-weight: 800;")
        lay.addWidget(self.hdr_eye)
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

        self.btn_toggle_bookmarks = QPushButton("🔖 Bookmarks & Notes")
        self.btn_toggle_bookmarks.setCheckable(True)
        self.btn_toggle_bookmarks.clicked.connect(self._toggle_bookmarks_panel)
        cl.addWidget(self.btn_toggle_bookmarks)

        self.btn_export_pages = QPushButton("✂️ Export Pages")
        self.btn_export_pages.clicked.connect(self._on_export_pages)
        cl.addWidget(self.btn_export_pages)

        self.btn_combine_pdfs = QPushButton("📑 Combine PDFs")
        self.btn_combine_pdfs.clicked.connect(self._on_combine_pdfs)
        cl.addWidget(self.btn_combine_pdfs)

        self.btn_dual_page = QPushButton("📖 Dual Page")
        self.btn_dual_page.setCheckable(True)
        self.btn_dual_page.setToolTip("Toggle side-by-side 2-page spread reading layout")
        self.btn_dual_page.toggled.connect(self._on_dual_page_toggled)
        cl.addWidget(self.btn_dual_page)

        self.btn_copy_page_text = QPushButton("📋 Copy Page Text")
        self.btn_copy_page_text.setToolTip("Copy all extracted text from the active PDF page to clipboard")
        self.btn_copy_page_text.clicked.connect(self.copy_current_page_text)
        cl.addWidget(self.btn_copy_page_text)

        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._on_clear)
        cl.addWidget(btn_clear)
        ctrl.add_layout(cl)
        lay.addWidget(ctrl)

        # Compact Ctrl+F full-text search bar
        self.search_bar = FluentCard()
        sl = QHBoxLayout()
        sl.setContentsMargins(6, 4, 6, 4)
        sl.setSpacing(8)
        sl.addWidget(QLabel("🔍 Find:"))
        self.edit_pdf_search = QLineEdit()
        self.edit_pdf_search.setPlaceholderText("Search text inside PDF (Ctrl+F)...")
        self.edit_pdf_search.textChanged.connect(self._on_search_text_changed)
        self.edit_pdf_search.returnPressed.connect(self._find_next)
        sl.addWidget(self.edit_pdf_search, 1)

        self.btn_find_prev = QPushButton("▲ Prev")
        self.btn_find_prev.clicked.connect(self._find_prev)
        sl.addWidget(self.btn_find_prev)

        self.btn_find_next = QPushButton("▼ Next")
        self.btn_find_next.clicked.connect(self._find_next)
        sl.addWidget(self.btn_find_next)

        self.lbl_find_count = QLabel("0 / 0")
        self.lbl_find_count.setMinimumWidth(52)
        self.lbl_find_count.setAlignment(Qt.AlignCenter)
        sl.addWidget(self.lbl_find_count)

        self.lbl_find_snippet = QLabel("")
        self.lbl_find_snippet.setMaximumWidth(280)
        sl.addWidget(self.lbl_find_snippet)

        self.search_bar.add_layout(sl)
        lay.addWidget(self.search_bar)

        self._shortcut_find = QShortcut(QKeySequence("Ctrl+F"), self)
        self._shortcut_find.setContext(Qt.WidgetWithChildrenShortcut)
        self._shortcut_find.activated.connect(self._focus_search_bar)

        self.lbl_meta = QLabel("Select a PDF file to render thumbnails offline.")
        lay.addWidget(self.lbl_meta)

        splitter = QSplitter(Qt.Horizontal)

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
        vl.addWidget(self.scroll, 1)

        self.page_jump_strip = QListWidget()
        self.page_jump_strip.setFlow(QListWidget.LeftToRight)
        self.page_jump_strip.setWrapping(False)
        self.page_jump_strip.setUniformItemSizes(True)
        self.page_jump_strip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.page_jump_strip.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.page_jump_strip.setFixedHeight(40)
        self.page_jump_strip.setToolTip("Quick page jump strip")
        self.page_jump_strip.itemClicked.connect(self._on_jump_strip_clicked)
        vl.addWidget(self.page_jump_strip)
        splitter.addWidget(view_card)

        # Collapsible Bookmarks & Notes side panel
        self.bookmarks_panel = FluentCard()
        self.bookmarks_panel.setMinimumWidth(260)
        self.bookmarks_panel.setMaximumWidth(340)
        bl = self.bookmarks_panel._layout
        bl.setContentsMargins(10, 10, 10, 10)
        bl.setSpacing(8)

        bm_hdr = QLabel("🔖 Bookmarks & Notes")
        bm_hdr.setStyleSheet("font-size: 13px; font-weight: 700;")
        bl.addWidget(bm_hdr)

        page_row = QHBoxLayout()
        page_row.addWidget(QLabel("Page:"))
        self.spin_bm_page = QSpinBox()
        self.spin_bm_page.setMinimum(1)
        self.spin_bm_page.setMaximum(1)
        self.spin_bm_page.valueChanged.connect(self._on_bm_page_spin_changed)
        page_row.addWidget(self.spin_bm_page, 1)
        bl.addLayout(page_row)

        self.edit_bm_note = QPlainTextEdit()
        self.edit_bm_note.setPlaceholderText("Add a short note for this page...")
        self.edit_bm_note.setMaximumHeight(72)
        bl.addWidget(self.edit_bm_note)

        bm_btns = QHBoxLayout()
        self.btn_bm_save = QPushButton("Save Bookmark")
        self.btn_bm_save.setObjectName("PrimaryBtn")
        self.btn_bm_save.clicked.connect(self._on_save_bookmark)
        self.btn_bm_remove = QPushButton("Remove")
        self.btn_bm_remove.clicked.connect(self._on_remove_bookmark)
        bm_btns.addWidget(self.btn_bm_save)
        bm_btns.addWidget(self.btn_bm_remove)
        bl.addLayout(bm_btns)

        bl.addWidget(QLabel("Saved Bookmarks (click to jump):"))
        self.list_bookmarks = QListWidget()
        self.list_bookmarks.itemClicked.connect(self._on_bookmark_item_clicked)
        bl.addWidget(self.list_bookmarks, 1)

        self.bookmarks_panel.setVisible(False)
        splitter.addWidget(self.bookmarks_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        lay.addWidget(splitter, 1)

        self.set_theme(self._theme_name)

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = str(theme_name or "dark")
        self._dark = is_dark_theme(self._theme_name)
        tokens = get_theme_tokens(self._theme_name)
        self.hdr_eye.setStyleSheet(
            f"font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: {tokens.accent};"
        )
        self.lbl_find_snippet.setStyleSheet(f"font-size: 11px; color: {tokens.text_muted};")
        self.lbl_meta.setStyleSheet(f"font-size: 12px; color: {tokens.text_muted};")
        for tile in self._tiles.values():
            tile.apply_theme(tokens)
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, self._theme_name)

    def update_theme_ui(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def flush_to_db(self) -> None:
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))
        if hasattr(self, "btn_dual_page"):
            self.db.set_setting("pdfviewer4_dual_page", "1" if self.btn_dual_page.isChecked() else "0")

    def flush_state_to_db(self) -> None:
        self.flush_to_db()

    def _clear_pixmap_caches(self) -> None:
        self.cache.clear()
        for cache_key in list(self._qpixmap_cache_keys):
            QPixmapCache.remove(cache_key)
        self._qpixmap_cache_keys.clear()

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._search_generation += 1
        self._search_timer.stop()
        self._pump_timer.stop()
        self._render_queue.clear()
        self._search_matches.clear()
        self._search_match_idx = -1
        self._current_pdf_path = ""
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
        self.bookmarks_store.load()
        self.combo_size.blockSignals(True)
        idx = self.combo_size.findData(self.engine.thumb_width)
        self.combo_size.setCurrentIndex(idx if idx >= 0 else 1)
        self.combo_size.blockSignals(False)
        if hasattr(self, "btn_dual_page"):
            dual = str(self.db.get_setting("pdfviewer4_dual_page", "0") or "0") == "1"
            self.btn_dual_page.blockSignals(True)
            self.btn_dual_page.setChecked(dual)
            self.btn_dual_page.blockSignals(False)
        self._refresh_recent()
        if self.engine.last_pdf_path:
            self._load_pdf(self.engine.last_pdf_path, persist=False)
        else:
            self._clear_grid()
            self._refresh_bookmarks_ui()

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
        if self._current_pdf_path and os.path.isfile(self._current_pdf_path):
            self._clear_pixmap_caches()
            self._rebuild_tiles()

    def _on_clear(self) -> None:
        self._search_generation += 1
        self._search_timer.stop()
        self._pump_timer.stop()
        try:
            self.doc.close()
        except Exception:
            pass
        self._clear_pixmap_caches()
        self._current_pdf_path = ""
        self.engine.last_pdf_path = ""
        self._current_page_idx = 0
        self._search_matches.clear()
        self._search_match_idx = -1
        self.edit_pdf_search.blockSignals(True)
        self.edit_pdf_search.clear()
        self.edit_pdf_search.blockSignals(False)
        self.lbl_find_count.setText("0 / 0")
        self.lbl_find_snippet.setText("")
        self.spin_bm_page.blockSignals(True)
        self.spin_bm_page.setMaximum(1)
        self.spin_bm_page.setValue(1)
        self.spin_bm_page.blockSignals(False)
        self._clear_grid()
        self._refresh_bookmarks_ui()
        self.lbl_meta.setText("Cleared.")
        self.flush_to_db()

    def _clear_grid(self) -> None:
        self._tiles.clear()
        self._render_queue.clear()
        if hasattr(self, "page_jump_strip"):
            self.page_jump_strip.clear()
        while self.grid_layout.count():
            it = self.grid_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _load_pdf(self, path: str, persist: bool, show_error_dialog: bool = True) -> None:
        self._search_generation += 1
        self._search_timer.stop()
        self._pump_timer.stop()
        try:
            self.doc.close()
        except Exception:
            pass
        self._clear_pixmap_caches()
        self._clear_grid()
        self._current_pdf_path = ""
        self._search_matches.clear()
        self._search_match_idx = -1
        self._current_page_idx = 0
        self.spin_bm_page.blockSignals(True)
        self.spin_bm_page.setMaximum(1)
        self.spin_bm_page.setValue(1)
        self.spin_bm_page.blockSignals(False)
        self.lbl_find_count.setText("0 / 0")
        self.lbl_find_snippet.setText("")
        if not os.path.isfile(path):
            self.lbl_meta.setText(f"Saved PDF not found: {path}")
            self._refresh_bookmarks_ui()
            return
        err = self.doc.load(path)
        if err != QPdfDocument.Error.None_:
            try:
                self.doc.close()
            except Exception:
                pass
            self.lbl_meta.setText(f"Could not open PDF: {os.path.basename(path)}")
            if show_error_dialog:
                QMessageBox.warning(self, "PDF Load Error", f"Could not open PDF:\n{path}")
            self._refresh_bookmarks_ui()
            return
        self._current_pdf_path = path
        if persist:
            self.engine.record_pdf_path(path)
            self._refresh_recent()
            self.flush_to_db()
        total = self.doc.pageCount()
        self.spin_bm_page.blockSignals(True)
        self.spin_bm_page.setMaximum(max(1, total))
        self.spin_bm_page.setValue(1)
        self.spin_bm_page.blockSignals(False)
        self.lbl_meta.setText(f"Loaded: {os.path.basename(path)} — {total} pages (Click page to zoom)")
        self._rebuild_tiles()
        self._refresh_bookmarks_ui()
        if self.edit_pdf_search.text().strip():
            self._on_search_text_changed(self.edit_pdf_search.text())

    def _on_dual_page_toggled(self, _checked: bool) -> None:
        self.flush_to_db()
        if self._current_pdf_path and os.path.isfile(self._current_pdf_path):
            self._clear_pixmap_caches()
            self._rebuild_tiles()

    def _rebuild_tiles(self) -> None:
        self._clear_grid()
        total = self.doc.pageCount()
        if total <= 0:
            return
        dual = hasattr(self, "btn_dual_page") and self.btn_dual_page.isChecked()
        avail = max(320, self.scroll.viewport().width() - 24)
        if dual:
            cols = 2
            render_w = max(180, min(520, (avail - 36) // 2))
        else:
            render_w = self.engine.thumb_width
            cell_w = render_w + 24
            cols = max(1, avail // cell_w)

        pdf_path = self._current_pdf_path
        tokens = get_theme_tokens(self._theme_name)
        if hasattr(self, "page_jump_strip"):
            self.page_jump_strip.blockSignals(True)
            self.page_jump_strip.clear()
        for idx in range(total):
            pt = self.doc.pagePointSize(idx)
            tw, th = compute_thumb_size(pt.width(), pt.height(), render_w)
            tile = PdfPageTile(idx, tw, th, parent=self.grid_host)
            tile.apply_theme(tokens)
            tile.clicked.connect(self._open_page_inspector)
            is_bm = bool(pdf_path and self.bookmarks_store.has_bookmark(pdf_path, idx))
            tile.set_bookmarked(is_bm)
            cached = self.cache.get(idx)
            if cached is not None:
                tile.set_thumbnail(cached)
            self._tiles[idx] = tile
            self.grid_layout.addWidget(tile, idx // cols, idx % cols, Qt.AlignTop | Qt.AlignHCenter)
            if hasattr(self, "page_jump_strip"):
                jp_item = QListWidgetItem(f"p.{idx + 1}{' 🔖' if is_bm else ''}")
                jp_item.setData(Qt.UserRole, idx)
                self.page_jump_strip.addItem(jp_item)
        if hasattr(self, "page_jump_strip"):
            if total > 0:
                self.page_jump_strip.setCurrentRow(max(0, min(total - 1, self._current_page_idx)))
            self.page_jump_strip.blockSignals(False)

        self._update_tile_highlights()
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
        cache_key = build_pdf_pixmap_cache_key(id(self), self._current_pdf_path, self.engine.thumb_width, page_idx)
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
        self._jump_to_page(page_idx)
        dlg = PdfPageInspectorDialog(self.doc, page_idx, parent=self)
        dlg.exec()

    # ------------------------------------------------------------------
    # Full-Text Search (Ctrl+F) — Debounced & Non-Blocking
    # ------------------------------------------------------------------
    def _focus_search_bar(self) -> None:
        self.search_bar.setVisible(True)
        self.edit_pdf_search.setFocus()
        self.edit_pdf_search.selectAll()

    def _on_search_text_changed(self, text: str) -> None:
        self._search_generation += 1
        self._search_timer.stop()
        query = str(text or "").strip()
        if not query or self.doc.pageCount() <= 0 or not self._current_pdf_path:
            self._search_matches = []
            self._search_match_idx = -1
            self.lbl_find_count.setText("0 / 0")
            self.lbl_find_snippet.setText("")
            self._update_tile_highlights()
            return
        self.lbl_find_snippet.setText("Searching...")
        self._search_timer.start()

    def _execute_debounced_search(self) -> None:
        if self._disposed:
            return
        gen = self._search_generation
        pdf_path = self._current_pdf_path
        query = self.edit_pdf_search.text().strip()
        if not query or not pdf_path or not os.path.isfile(pdf_path):
            return

        def _worker_search() -> List[Tuple[int, str]]:
            worker_doc = QPdfDocument()
            try:
                if worker_doc.load(pdf_path) != QPdfDocument.Error.None_:
                    return []
                return search_pdf_text_pages(worker_doc, query)
            finally:
                worker_doc.close()

        def _on_result(matches: List[Tuple[int, str]]) -> None:
            if self._disposed or gen != self._search_generation:
                return
            self._search_matches = list(matches or [])
            if not self._search_matches:
                self._search_match_idx = -1
                self.lbl_find_count.setText("0 / 0")
                self.lbl_find_snippet.setText("No matches")
                self._update_tile_highlights()
                return
            self._search_match_idx = 0
            self._apply_active_search_match()

        def _on_error(_err: str) -> None:
            if self._disposed or gen != self._search_generation:
                return
            self._search_matches = []
            self._search_match_idx = -1
            self.lbl_find_count.setText("0 / 0")
            self.lbl_find_snippet.setText("")
            self._update_tile_highlights()

        self._runner.submit(_worker_search, on_result=_on_result, on_error=_on_error)

    def _find_next(self) -> None:
        if not self._search_matches:
            return
        self._search_match_idx = (self._search_match_idx + 1) % len(self._search_matches)
        self._apply_active_search_match()

    def _find_prev(self) -> None:
        if not self._search_matches:
            return
        self._search_match_idx = (self._search_match_idx - 1) % len(self._search_matches)
        self._apply_active_search_match()

    def _apply_active_search_match(self) -> None:
        if not self._search_matches or not (0 <= self._search_match_idx < len(self._search_matches)):
            return
        page_idx, snippet = self._search_matches[self._search_match_idx]
        self.lbl_find_count.setText(f"{self._search_match_idx + 1} / {len(self._search_matches)}")
        self.lbl_find_snippet.setText(snippet)
        self._jump_to_page(page_idx)

    def _jump_to_page(self, page_idx: int) -> None:
        total = self.doc.pageCount()
        if total <= 0:
            return
        clamped = max(0, min(total - 1, int(page_idx)))
        self._current_page_idx = clamped
        self.spin_bm_page.blockSignals(True)
        self.spin_bm_page.setValue(clamped + 1)
        self.spin_bm_page.blockSignals(False)
        self._sync_bookmark_editor_for_page(clamped)
        self._update_tile_highlights()
        if hasattr(self, "page_jump_strip") and self.page_jump_strip.count() > clamped:
            self.page_jump_strip.blockSignals(True)
            self.page_jump_strip.setCurrentRow(clamped)
            item = self.page_jump_strip.item(clamped)
            if item is not None:
                self.page_jump_strip.scrollToItem(item)
            self.page_jump_strip.blockSignals(False)
        tile = self._tiles.get(clamped)
        if tile is not None:
            self.scroll.ensureWidgetVisible(tile, 20, 40)
            self._render_page_now(clamped)
            self._schedule_visible_pages()

    def _update_tile_highlights(self) -> None:
        match_pages = {p for p, _ in self._search_matches}
        for idx, tile in self._tiles.items():
            tile.set_highlight_state(
                is_active=(idx == self._current_page_idx and self.doc.pageCount() > 0),
                is_match=(idx in match_pages),
            )

    def _on_jump_strip_clicked(self, item: QListWidgetItem) -> None:
        if item is None:
            return
        page_idx = item.data(Qt.UserRole)
        if page_idx is not None:
            self._jump_to_page(int(page_idx))

    def copy_current_page_text(self) -> str:
        """Copy extracted text from the active PDF page to clipboard safely."""
        if self.doc.pageCount() <= 0:
            self.lbl_meta.setText("Open a PDF document before copying page text.")
            return ""
        page_idx = max(0, min(self.doc.pageCount() - 1, self._current_page_idx))
        text = extract_pdf_page_text(self.doc, page_idx)
        if not text:
            self.lbl_meta.setText(f"Page {page_idx + 1} has no extractable text.")
            return ""
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self.lbl_meta.setText(f"Copied {len(text)} chars from Page {page_idx + 1}.")
        return text

    # ------------------------------------------------------------------
    # Bookmarks & Notes Sidebar
    # ------------------------------------------------------------------
    def _toggle_bookmarks_panel(self) -> None:
        show = not self.bookmarks_panel.isVisible()
        self.bookmarks_panel.setVisible(show)
        self.btn_toggle_bookmarks.setChecked(show)

    def _on_bm_page_spin_changed(self, page_1based: int) -> None:
        if self.doc.pageCount() <= 0:
            return
        self._jump_to_page(page_1based - 1)

    def _sync_bookmark_editor_for_page(self, page_idx: int) -> None:
        pdf_path = self._current_pdf_path
        entry = self.bookmarks_store.get(pdf_path, page_idx) if pdf_path else None
        self.edit_bm_note.setPlainText(entry["note"] if entry else "")

    def _refresh_bookmarks_ui(self) -> None:
        self.list_bookmarks.clear()
        pdf_path = self._current_pdf_path
        entries = self.bookmarks_store.list_bookmarks(pdf_path) if pdf_path else []
        bm_pages = {b["page"] for b in entries}
        for b in entries:
            label = f"Page {b['page'] + 1}"
            if b["note"]:
                label += f" — {b['note']}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, b["page"])
            self.list_bookmarks.addItem(item)
        for idx, tile in self._tiles.items():
            tile.set_bookmarked(idx in bm_pages)
        if hasattr(self, "page_jump_strip"):
            for i in range(self.page_jump_strip.count()):
                it = self.page_jump_strip.item(i)
                if it is not None:
                    it.setText(f"p.{i + 1}{' 🔖' if i in bm_pages else ''}")
        self._sync_bookmark_editor_for_page(self._current_page_idx)

    def _rebuild_global_bookmark_index(self) -> None:
        try:
            self.db.rebuild_global_search_index()
        except Exception:
            pass

    def _on_save_bookmark(self) -> None:
        pdf_path = self._current_pdf_path
        if not pdf_path or self.doc.pageCount() <= 0:
            return
        page_idx = max(0, min(self.doc.pageCount() - 1, self.spin_bm_page.value() - 1))
        note = self.edit_bm_note.toPlainText().strip()
        self.bookmarks_store.add_or_update(pdf_path, page_idx, note)
        self._rebuild_global_bookmark_index()
        self._current_page_idx = page_idx
        self._refresh_bookmarks_ui()
        self._update_tile_highlights()

    def _on_remove_bookmark(self) -> None:
        pdf_path = self._current_pdf_path
        if not pdf_path or self.doc.pageCount() <= 0:
            return
        page_idx = max(0, min(self.doc.pageCount() - 1, self.spin_bm_page.value() - 1))
        self.bookmarks_store.remove(pdf_path, page_idx)
        self._rebuild_global_bookmark_index()
        self._refresh_bookmarks_ui()
        self._update_tile_highlights()

    def _on_bookmark_item_clicked(self, item: QListWidgetItem) -> None:
        if item is None:
            return
        page_idx = item.data(Qt.UserRole)
        if page_idx is not None:
            self._jump_to_page(int(page_idx))

    # ------------------------------------------------------------------
    # Extract Subset & Combine PDFs
    # ------------------------------------------------------------------
    def _on_export_pages(self) -> None:
        if self.doc.pageCount() <= 0:
            QMessageBox.information(self, "Export Pages", "Open a PDF document first.")
            return
        default_range = f"1-{self.doc.pageCount()}" if self.doc.pageCount() > 1 else "1"
        dlg = PdfExportPagesDialog(
            self.doc,
            default_range=default_range,
            parent=self,
            source_pdf_path=self._current_pdf_path,
        )
        if dlg.exec() == QDialog.Accepted and dlg.exported_path:
            self.lbl_meta.setText(
                f"Exported {dlg.exported_count} page(s) to {os.path.basename(dlg.exported_path)}"
            )

    def _on_combine_pdfs(self) -> None:
        dlg = PdfCombineDialog(initial_pdf=self._current_pdf_path, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.merged_path:
            self.lbl_meta.setText(
                f"Combined {dlg.merged_pages} page(s) into {os.path.basename(dlg.merged_path)}"
            )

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

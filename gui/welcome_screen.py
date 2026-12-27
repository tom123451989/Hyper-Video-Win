"""Aurora Studio Hub (Welcome Screen) for Hyper Set Tools v4.

Provides:
- Live search across all 11 workspaces and supported file extensions
- Category filter pills (`all`, `media`, `docs`, `grids`, `practice`)
- Continue Recent strip populated safely from SQLite (`refresh_recent_strip(db)`)
- Universal Drag-and-Drop Zone routing files/folders via `route_path_to_workspaces`
- Balanced card grid with zero awkward orphan holes across all filter states
- Global Database backup/import menu, Cloud Backup, Source Code, and About dialogs
"""

from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QCursor, QDesktopServices, QDragEnterEvent, QDropEvent, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.hardware import HardwareManager
from core.process_utils import open_path
from gui.components import (
    SPACING,
    StatusBadge,
    create_theme_selector,
    get_current_theme,
    sync_theme_selector,
)
from gui.icons import get_svg_icon, render_duotone_pixmap, render_svg_pixmap
from gui.theme import ACCENT_PRESETS, get_theme_tokens, is_dark_theme, normalize_hex_color
from gui.workspace_registry import (
    CATEGORY_LABELS,
    WORKSPACE_SPECS,
    WorkspaceSpec,
    get_workspace_spec,
    route_path_to_workspaces,
)

GITHUB_REPO_URL = "https://github.com/tom123451989/Hyper-Video-Win"

_CARD_TAGS: Dict[str, str] = {
    "hypervideo": "MULTI-ROUND SPEED & CONCAT",
    "mp4auto": "CUMULATIVE PREFIX MP4 MERGER",
    "renamer": "SAFE BULK FILE RENAMER",
    "textwriter": "ROLLING MARKDOWN NOTEBOOK",
    "mantrajaap": "SACRED JAAP & MALA COUNTER",
    "spreadsheet": "FORMULAS, MERGES & DB WORKBOOKS",
    "mc6": "HYPER-OPS, GOOGOL & TURBO",
    "vl1": "1 - 10,000 VIDEO GRID PLAYER",
    "pdfviewer4": "OFFLINE PDF THUMBNAIL GRID",
    "500i": "HIGH-SPEED DUPLICATED TILES",
    "loop100": "100x AUDIO LOOP PLAYER",
}

_CARD_KEYWORDS: Dict[str, str] = {
    "hypervideo": "video speedup concat ffmpeg gpu nvenc amf qsv audio batch queue preset",
    "mp4auto": "mp4 auto watch cumulative suffix merge retention folder",
    "renamer": "batch rename regex template undo conflict csv files",
    "textwriter": "notes markdown notebook html rolling purge find replace writer",
    "mantrajaap": "mantra jaap mala 108 sankalp deity streak practice",
    "spreadsheet": "hypersheets excel sheets calc formulas csv xlsx ods workbook",
    "mc6": "hyper mantra counter mc6 googolplex turbo tetration decation knuth",
    "vl1": "mp4 grid player 10000 youtube shorts video tiles",
    "pdfviewer4": "pdf thumbnails offline qtpdf viewer zoom",
    "500i": "image grid 500x 2000 tiles png jpg webp duplicated",
    "loop100": "audio looper 100x mp3 wav ogg flac batch volume",
}


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)


def find_source_code_dir() -> Optional[str]:
    """Locate bundled source directory (source/ inside install dir, macOS Resources, or local repo root)."""
    candidates = []
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    candidates.append(os.path.join(exe_dir, "source"))
    if sys.platform == "darwin":
        candidates.append(os.path.abspath(os.path.join(exe_dir, "..", "Resources", "source")))
    candidates.append(exe_dir)

    if sys.platform.startswith("linux"):
        candidates.append("/opt/HyperSetTools/source")
        candidates.append(os.path.expanduser("~/.local/share/HyperSetTools/source"))

    dev_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(dev_root, "source"))
    candidates.append(dev_root)

    for d in candidates:
        if (
            os.path.isfile(os.path.join(d, "main.py"))
            and os.path.isdir(os.path.join(d, "core"))
            and os.path.isdir(os.path.join(d, "gui"))
        ):
            return d
    return None


class SourceCodeDialog(QDialog):
    """Developer portal dialog for accessing bundled source code and dev setup."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Developer Source Code - Hyper Set Tools")
        self.resize(580, 320)
        self.source_dir = find_source_code_dir()
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setSpacing(10)

        lbl_title = QLabel("Source Code & Developer Access")
        lbl_title.setStyleSheet("font-size: 16px; font-weight: 700; background: transparent; border: none;")
        c_layout.addWidget(lbl_title)

        if self.source_dir:
            lbl_info = QLabel(
                "Full Python source code (all 11 Aurora Studio workspaces, core engines, "
                "tests, docs, PyInstaller spec, and Windows/Linux/macOS installers) is available locally at:\n\n"
                f"{self.source_dir}"
            )
        else:
            lbl_info = QLabel(
                "Local source folder was not found next to this executable.\n"
                "Run the Hyper Set Tools installer (with bundled source) or clone directly from GitHub."
            )
        lbl_info.setObjectName("CardSub")
        lbl_info.setWordWrap(True)
        lbl_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c_layout.addWidget(lbl_info)
        layout.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.btn_open_folder = QPushButton("Open Source Folder")
        self.btn_open_folder.setObjectName("PrimaryBtn")
        self.btn_open_folder.setCursor(Qt.PointingHandCursor)
        self.btn_open_folder.setEnabled(bool(self.source_dir))
        self.btn_open_folder.clicked.connect(self._open_source_folder)
        btn_row.addWidget(self.btn_open_folder)

        self.btn_run_setup = QPushButton("Run Dev Setup")
        self.btn_run_setup.setCursor(Qt.PointingHandCursor)
        self.btn_run_setup.setToolTip("Run the OS setup script to install Python, FFmpeg, PySide6, pytest, and psutil")
        self.btn_run_setup.clicked.connect(self._run_dev_setup)
        btn_row.addWidget(self.btn_run_setup)

        self.btn_github = QPushButton("GitHub Repository")
        self.btn_github.setCursor(Qt.PointingHandCursor)
        self.btn_github.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_REPO_URL)))
        btn_row.addWidget(self.btn_github)

        layout.addLayout(btn_row)

        close_row = QHBoxLayout()
        close_row.addStretch()
        btn_close = QPushButton("Close")
        btn_close.setMinimumWidth(90)
        btn_close.clicked.connect(self.accept)
        close_row.addWidget(btn_close)
        layout.addLayout(close_row)

    def _open_source_folder(self) -> None:
        if self.source_dir and os.path.isdir(self.source_dir):
            open_path(self.source_dir)

    def _run_dev_setup(self) -> None:
        if os.name == "nt":
            rel_scripts = ["setup_environment.bat"]
        elif sys.platform == "darwin":
            rel_scripts = ["install_macos.command", os.path.join("macos", "setup_macos.sh")]
        else:
            rel_scripts = ["install_linux.sh", os.path.join("linux", "setup_linux.sh")]

        exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        for root in [r for r in (self.source_dir, exe_dir) if r]:
            for rel in rel_scripts:
                candidate = os.path.join(root, rel)
                if os.path.isfile(candidate):
                    open_path(candidate)
                    return

        QMessageBox.information(
            self,
            "Setup Script Not Found",
            f"{rel_scripts[0]} was not found locally. You can download it from:\n{GITHUB_REPO_URL}",
        )


class ClickableAppCard(QFrame):
    """Elevated Aurora Studio card that highlights on hover and emits clicked signal."""

    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("WelcomeCard")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class UniversalDropZone(QFrame):
    """Drag-and-drop landing zone that routes local files/folders via `route_path_to_workspaces`."""

    file_routed = Signal(str, str)
    pin_to_shelf_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("DropZoneCard")
        self.setAcceptDrops(True)
        self.setProperty("dragOver", False)
        self._current_theme = get_current_theme()
        self._choice_buttons: List[QPushButton] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(12)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(28, 28)
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        self.lbl_icon.setStyleSheet("background: transparent; border: none;")
        row.addWidget(self.lbl_icon)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        self.lbl_title = QLabel("Universal Drop Zone — Drop any Media, PDF, Image, Markdown, Sheet, or Folder")
        self.lbl_title.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent; border: none;")
        text_col.addWidget(self.lbl_title)

        self._default_hint = (
            "Automatically detects .mp4/.mkv/.mp3/.pdf/.png/.md/.xlsx/.csv or folders and opens the matching studio workspace."
        )
        self.lbl_hint = QLabel(self._default_hint)
        self.lbl_hint.setObjectName("CardSub")
        self.lbl_hint.setWordWrap(True)
        self.lbl_hint.setStyleSheet("background: transparent; border: none;")
        text_col.addWidget(self.lbl_hint)

        row.addLayout(text_col, 1)

        self.btn_browse = QPushButton("Open File...")
        self.btn_browse.setObjectName("HeaderPillBtn")
        self.btn_browse.setCursor(Qt.PointingHandCursor)
        self.btn_browse.setFixedHeight(30)
        self.btn_browse.clicked.connect(self._browse_file)
        row.addWidget(self.btn_browse)

        self.btn_pin_shelf = QPushButton("Pin File...")
        self.btn_pin_shelf.setObjectName("HeaderPillBtn")
        self.btn_pin_shelf.setCursor(Qt.PointingHandCursor)
        self.btn_pin_shelf.setFixedHeight(30)
        self.btn_pin_shelf.setToolTip("Pin a local file directly to the shared Asset Shelf")
        self.btn_pin_shelf.clicked.connect(self._browse_pin_to_shelf)
        row.addWidget(self.btn_pin_shelf)

        self.btn_pin_folder = QPushButton("Pin Folder...")
        self.btn_pin_folder.setObjectName("HeaderPillBtn")
        self.btn_pin_folder.setCursor(Qt.PointingHandCursor)
        self.btn_pin_folder.setFixedHeight(30)
        self.btn_pin_folder.setToolTip("Pin a local folder directly to the shared Asset Shelf")
        self.btn_pin_folder.clicked.connect(self._browse_pin_folder_to_shelf)
        row.addWidget(self.btn_pin_folder)

        root.addLayout(row)

        self._choice_bar = QWidget(self)
        self._choice_bar.setStyleSheet("background: transparent;")
        self._choice_layout = QHBoxLayout(self._choice_bar)
        self._choice_layout.setContentsMargins(0, 2, 0, 0)
        self._choice_layout.setSpacing(6)
        self._choice_label = QLabel()
        self._choice_label.setObjectName("CardSub")
        self._choice_label.setStyleSheet("background: transparent; border: none;")
        self._choice_layout.addWidget(self._choice_label)
        self._choice_layout.addStretch(1)
        self._choice_bar.hide()
        root.addWidget(self._choice_bar)

        self.update_theme_ui(self._current_theme)

    def _clear_choices(self) -> None:
        for btn in self._choice_buttons:
            self._choice_layout.removeWidget(btn)
            btn.setParent(None)
            btn.deleteLater()
        self._choice_buttons.clear()
        self._choice_bar.hide()

    def _show_multi_choices(self, path: str, specs: List[WorkspaceSpec]) -> None:
        self._clear_choices()
        tokens = get_theme_tokens(self._current_theme)
        self._choice_label.setText(f"Open '{os.path.basename(path) or path}' in:")
        insert_idx = 1
        for spec in specs:
            btn = QPushButton(spec.short_title, self._choice_bar)
            btn.setObjectName("CategoryPill")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setIcon(get_svg_icon(spec.icon_name, tokens.accent, 14))
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda _=False, k=spec.key, p=path: self._select_routed(k, p))
            self._choice_layout.insertWidget(insert_idx, btn)
            self._choice_buttons.append(btn)
            insert_idx += 1
        self._choice_bar.show()

    def _select_routed(self, app_key: str, path: str) -> None:
        self._clear_choices()
        self.file_routed.emit(app_key, path)

    def route_local_path(self, path: str) -> bool:
        """Route a local file or directory to its matching workspace(s)."""
        matches = route_path_to_workspaces(path)
        if not matches:
            self._clear_choices()
            ext = os.path.splitext(path)[1] or "item"
            self.lbl_hint.setText(f"No workspace registered for '{ext}'. Try a video, audio, PDF, image, Markdown, or sheet file.")
            return False
        self.lbl_hint.setText(self._default_hint)
        if len(matches) == 1:
            self._clear_choices()
            self.file_routed.emit(matches[0].key, path)
            return True
        self._show_multi_choices(path, matches)
        return True

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open File in Aurora Studio",
            "",
            "All Supported (*.*)",
        )
        if path:
            self.route_local_path(path)

    def _browse_pin_to_shelf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Pin File to Shared Asset Shelf",
            "",
            "All Files (*.*)",
        )
        if path:
            self.pin_to_shelf_requested.emit(os.path.normpath(path))

    def _browse_pin_folder_to_shelf(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "Pin Folder to Shared Asset Shelf",
            "",
        )
        if path:
            self.pin_to_shelf_requested.emit(os.path.normpath(path))

    @staticmethod
    def _extract_local_paths(mime_data) -> List[str]:
        if mime_data is None or not mime_data.hasUrls():
            return []
        paths: List[str] = []
        for url in mime_data.urls():
            local = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
            if local:
                paths.append(os.path.normpath(local))
        return paths

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        paths = self._extract_local_paths(event.mimeData())
        if any(route_path_to_workspaces(p) for p in paths):
            self.setProperty("dragOver", True)
            _repolish(self)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.setProperty("dragOver", False)
        _repolish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.setProperty("dragOver", False)
        _repolish(self)
        paths = self._extract_local_paths(event.mimeData())
        routed_any = False
        for path in paths:
            if self.route_local_path(path):
                routed_any = True
                break
        if routed_any:
            event.acceptProposedAction()
        else:
            event.ignore()

    def update_theme_ui(self, theme_name: str) -> None:
        self._current_theme = theme_name or "dark"
        tokens = get_theme_tokens(self._current_theme)
        self.lbl_icon.setPixmap(render_svg_pixmap("folder", tokens.accent, 22))
        self.btn_browse.setIcon(get_svg_icon("folder", tokens.text_secondary, 14))
        self.btn_browse.setIconSize(QSize(14, 14))
        self.btn_pin_shelf.setIcon(get_svg_icon("shelf", tokens.accent, 14))
        self.btn_pin_shelf.setIconSize(QSize(14, 14))
        self.btn_pin_folder.setIcon(get_svg_icon("folder", tokens.accent, 14))
        self.btn_pin_folder.setIconSize(QSize(14, 14))


class WelcomeScreen(QWidget):
    """Aurora Studio Hub landing screen with search, category filters, recent strip, and drop routing."""

    app_selected = Signal(str)
    shortcut_requested = Signal(str)
    file_routed = Signal(str, str)
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    global_db_import_requested = Signal()
    global_db_export_db_requested = Signal()
    global_db_export_json_requested = Signal()
    global_db_open_dir_requested = Signal()
    cloud_backup_requested = Signal()
    workflows_requested = Signal()
    accent_selected = Signal(str)
    popout_requested = Signal(str)
    global_search_requested = Signal()
    scene_selected = Signal(dict)
    save_scene_requested = Signal()
    asset_pinned = Signal(str)

    def __init__(
        self,
        hardware_mgr: HardwareManager,
        db=None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self._db = db
        self._current_theme = get_current_theme()
        self._active_category = "all"
        self._search_query = ""
        self._cards: Dict[str, ClickableAppCard] = {}
        self._card_buttons: Dict[str, QPushButton] = {}
        self._card_icons: Dict[str, QLabel] = {}
        self._card_shortcut_buttons: Dict[str, QPushButton] = {}
        self._category_buttons: Dict[str, QPushButton] = {}
        self._accent_buttons: Dict[str, QPushButton] = {}
        self._recent_buttons: List[QPushButton] = []
        self._recent_row_widgets: List[QWidget] = []
        self._recent_pin_buttons: List[QPushButton] = []
        self._scene_buttons: List[QPushButton] = []
        self._mp4auto_watch_enabled = False
        self.badge_mp4auto_watch: Optional[StatusBadge] = None

        self._build_ui()
        self.update_theme_ui(self._current_theme)
        if db is not None:
            self.refresh_recent_strip(db)
            self.refresh_scenes_strip(db)
            self.refresh_watch_status_pill(db)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(SPACING["lg"], SPACING["md"], SPACING["lg"], SPACING["sm"])
        root.setSpacing(10)

        # 1. Hub Utility & DB / Cloud Backup Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self.lbl_hw = QLabel()
        self.lbl_hw.setObjectName("WorkerStatusPill")
        top_bar.addWidget(self.lbl_hw)
        self.refresh_hardware_badge()

        top_bar.addStretch()

        self.btn_global_db = QToolButton()
        self.btn_global_db.setText("Global DB ▾")
        self.btn_global_db.setObjectName("HeaderPillBtn")
        self.btn_global_db.setCursor(Qt.PointingHandCursor)
        self.btn_global_db.setPopupMode(QToolButton.InstantPopup)
        self.btn_global_db.setToolTip("Import or export the unified database for all 11 apps")
        db_menu = QMenu(self)
        db_menu.addAction("Import Global Database (.db / .json)...", self.global_db_import_requested.emit)
        db_menu.addAction("Export Global Database (.db)...", self.global_db_export_db_requested.emit)
        db_menu.addAction("Export Global Backup (.json)...", self.global_db_export_json_requested.emit)
        db_menu.addSeparator()
        db_menu.addAction("Cloud Backup & Retrieve (Drive / Dropbox)...", self.cloud_backup_requested.emit)
        db_menu.addSeparator()
        db_menu.addAction("Open Database Folder", self.global_db_open_dir_requested.emit)
        self.btn_global_db.setMenu(db_menu)
        top_bar.addWidget(self.btn_global_db)

        self.btn_cloud_backup = QPushButton("Cloud Backup")
        self.btn_cloud_backup.setObjectName("HeaderPillBtn")
        self.btn_cloud_backup.setCursor(Qt.PointingHandCursor)
        self.btn_cloud_backup.setToolTip("Upload or retrieve backups from Google Drive, Dropbox, OneDrive, iCloud, or WebDAV")
        self.btn_cloud_backup.clicked.connect(self.cloud_backup_requested.emit)
        top_bar.addWidget(self.btn_cloud_backup)

        self.btn_workflows = QPushButton("Workflows")
        self.btn_workflows.setObjectName("HeaderPillBtn")
        self.btn_workflows.setCursor(Qt.PointingHandCursor)
        self.btn_workflows.setToolTip("Create and run cross-app Visual Workflow Pipelines (SQLite Recipes)")
        self.btn_workflows.clicked.connect(self.workflows_requested.emit)
        top_bar.addWidget(self.btn_workflows)

        self.btn_source_code = QPushButton("Source Code")
        self.btn_source_code.setObjectName("HeaderPillBtn")
        self.btn_source_code.setCursor(Qt.PointingHandCursor)
        self.btn_source_code.setToolTip("Access bundled Python source code, tests & build scripts")
        self.btn_source_code.clicked.connect(self._open_source_dialog)
        top_bar.addWidget(self.btn_source_code)

        self.btn_about = QPushButton("About & Docs")
        self.btn_about.setObjectName("HeaderPillBtn")
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.clicked.connect(self.about_requested.emit)
        top_bar.addWidget(self.btn_about)

        self.combo_theme = create_theme_selector(self.theme_selected.emit, parent=self)
        self.combo_theme.setFixedHeight(28)
        top_bar.addWidget(self.combo_theme)

        self.btn_theme = QPushButton("Light Mode")
        self.btn_theme.setObjectName("HeaderPillBtn")
        self.btn_theme.setCursor(Qt.PointingHandCursor)
        self.btn_theme.clicked.connect(self.theme_toggle_requested.emit)
        top_bar.addWidget(self.btn_theme)

        root.addLayout(top_bar)

        # 2. Compact Aurora Studio Hero
        hero_box = QVBoxLayout()
        hero_box.setSpacing(4)

        badge_row = QHBoxLayout()
        badge_row.addStretch()
        icon_p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "icon.png")
        if hasattr(sys, "_MEIPASS"):
            icon_p = os.path.join(sys._MEIPASS, "resources", "icon.png")
        if os.path.exists(icon_p):
            lbl_hero_ico = QLabel()
            lbl_hero_ico.setPixmap(QPixmap(icon_p).scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            lbl_hero_ico.setStyleSheet("background: transparent; border: none;")
            badge_row.addWidget(lbl_hero_ico)
        lbl_badge = QLabel("v7.0.0  •  Prism Workspace OS 11-App Edition")
        lbl_badge.setObjectName("WelcomeVersionBadge")
        badge_row.addWidget(lbl_badge)
        badge_row.addStretch()
        hero_box.addLayout(badge_row)

        lbl_hero = QLabel("Prism Workspace Hub")
        lbl_hero.setObjectName("WelcomeHeroTitle")
        lbl_hero.setAlignment(Qt.AlignCenter)
        hero_box.addWidget(lbl_hero)

        self.lbl_sub = QLabel(
            "Search, filter by category, pop out apps to any monitor, or customize accents cleanly."
        )
        self.lbl_sub.setObjectName("WelcomeHeroSub")
        self.lbl_sub.setAlignment(Qt.AlignCenter)
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.lbl_sub.setMinimumHeight(22)
        hero_box.addWidget(self.lbl_sub)

        root.addLayout(hero_box)

        # 2b. Bento Hero Pulse Row (Quick Resume + Hardware & Accent Pulse)
        bento_hero = QHBoxLayout()
        bento_hero.setSpacing(10)

        self.hero_resume_card = QFrame(self)
        self.hero_resume_card.setObjectName("BentoHeroCard")
        res_lay = QVBoxLayout(self.hero_resume_card)
        res_lay.setContentsMargins(14, 10, 14, 10)
        res_lay.setSpacing(6)

        res_hdr = QHBoxLayout()
        self.lbl_resume_hdr = QLabel("🔥 Quick Resume & Recent Activity")
        self.lbl_resume_hdr.setObjectName("ChipTitle")
        self.lbl_resume_hdr.setStyleSheet("background: transparent; border: none;")
        res_hdr.addWidget(self.lbl_resume_hdr, 1)
        self.btn_global_search = QPushButton("Omni-Search (Ctrl+Shift+F)")
        self.btn_global_search.setObjectName("CategoryPill")
        self.btn_global_search.setCursor(Qt.PointingHandCursor)
        self.btn_global_search.clicked.connect(self.global_search_requested.emit)
        res_hdr.addWidget(self.btn_global_search)
        res_lay.addLayout(res_hdr)

        self.recent_strip = QFrame(self.hero_resume_card)
        self.recent_strip.setObjectName("Card")
        recent_lay = QHBoxLayout(self.recent_strip)
        recent_lay.setContentsMargins(8, 6, 8, 6)
        recent_lay.setSpacing(6)
        self.lbl_recent_title = QLabel("Recent:")
        self.lbl_recent_title.setObjectName("ChipTitle")
        self.lbl_recent_title.setStyleSheet("background: transparent; border: none;")
        recent_lay.addWidget(self.lbl_recent_title)
        self._recent_items_layout = QHBoxLayout()
        self._recent_items_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_items_layout.setSpacing(6)
        recent_lay.addLayout(self._recent_items_layout, 1)
        self.recent_strip.hide()
        res_lay.addWidget(self.recent_strip)

        self.lbl_resume_empty = QLabel("Launch any workspace below to build your instant resume trail.")
        self.lbl_resume_empty.setObjectName("CardSub")
        self.lbl_resume_empty.setStyleSheet("background: transparent; border: none;")
        res_lay.addWidget(self.lbl_resume_empty)
        bento_hero.addWidget(self.hero_resume_card, 3)

        self.hero_pulse_card = QFrame(self)
        self.hero_pulse_card.setObjectName("BentoHeroCard")
        pulse_lay = QVBoxLayout(self.hero_pulse_card)
        pulse_lay.setContentsMargins(14, 10, 14, 10)
        pulse_lay.setSpacing(6)

        pulse_hdr = QHBoxLayout()
        self.lbl_pulse_hdr = QLabel("💻 Hardware Pulse & Accent Studio")
        self.lbl_pulse_hdr.setObjectName("ChipTitle")
        self.lbl_pulse_hdr.setStyleSheet("background: transparent; border: none;")
        pulse_hdr.addWidget(self.lbl_pulse_hdr, 1)

        for hex_col, label in ACCENT_PRESETS:
            sw = QPushButton()
            sw.setObjectName("AccentSwatchBtn")
            sw.setFixedSize(16, 16)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(f"Accent: {label} ({hex_col})")
            sw.setStyleSheet(f"background-color: {hex_col}; border-radius: 7px;")
            sw.clicked.connect(lambda _=False, c=hex_col: self.accent_selected.emit(c))
            self._accent_buttons[hex_col] = sw
            pulse_hdr.addWidget(sw)
        pulse_lay.addLayout(pulse_hdr)

        self.lbl_pulse_stats = QLabel("Hardware ready • SQLite WAL active • Live Telemetry monitoring")
        self.lbl_pulse_stats.setObjectName("CardSub")
        self.lbl_pulse_stats.setStyleSheet("background: transparent; border: none;")
        self.lbl_pulse_stats.setWordWrap(True)
        pulse_lay.addWidget(self.lbl_pulse_stats)
        bento_hero.addWidget(self.hero_pulse_card, 2)

        root.addLayout(bento_hero)

        # 2c. Saved Spatial Workspace Scenes Strip (1-click multi-pane scene launch)
        self.scenes_strip = QFrame(self)
        self.scenes_strip.setObjectName("Card")
        scenes_lay = QHBoxLayout(self.scenes_strip)
        scenes_lay.setContentsMargins(10, 6, 10, 6)
        scenes_lay.setSpacing(6)
        self.lbl_scene_icon = QLabel()
        self.lbl_scene_icon.setFixedSize(16, 16)
        self.lbl_scene_icon.setStyleSheet("background: transparent; border: none;")
        scenes_lay.addWidget(self.lbl_scene_icon)
        lbl_scenes = QLabel("Scenes:")
        lbl_scenes.setObjectName("ChipTitle")
        lbl_scenes.setStyleSheet("background: transparent; border: none;")
        scenes_lay.addWidget(lbl_scenes)
        self._scenes_items_layout = QHBoxLayout()
        self._scenes_items_layout.setContentsMargins(0, 0, 0, 0)
        self._scenes_items_layout.setSpacing(6)
        scenes_lay.addLayout(self._scenes_items_layout)
        self.lbl_scenes_empty = QLabel("Arrange Split / Cockpit / Quad panes and save a scene for 1-click launch.")
        self.lbl_scenes_empty.setObjectName("CardSub")
        self.lbl_scenes_empty.setStyleSheet("background: transparent; border: none;")
        scenes_lay.addWidget(self.lbl_scenes_empty, 1)
        scenes_lay.addStretch(1)
        self.btn_save_scene = QPushButton("+ Save Scene")
        self.btn_save_scene.setObjectName("CategoryPill")
        self.btn_save_scene.setCursor(Qt.PointingHandCursor)
        self.btn_save_scene.setToolTip("Save the current spatial layout as a reusable Workspace Scene")
        self.btn_save_scene.clicked.connect(self.save_scene_requested.emit)
        scenes_lay.addWidget(self.btn_save_scene)
        root.addWidget(self.scenes_strip)

        # 3. Live Search + Category Filter Pills
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search workspaces, tools, or formats (e.g. HyperSheets, .pdf, mp4, mantra)...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(260)
        self.search_edit.textChanged.connect(self.set_search_query)
        filter_row.addWidget(self.search_edit, 1)

        for cat_key in ("all", "media", "docs", "grids", "practice"):
            btn = QPushButton(CATEGORY_LABELS.get(cat_key, cat_key.title()))
            btn.setObjectName("CategoryPill")
            btn.setCheckable(True)
            btn.setChecked(cat_key == "all")
            btn.setProperty("active", cat_key == "all")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=cat_key: self.set_category_filter(k))
            self._category_buttons[cat_key] = btn
            filter_row.addWidget(btn)

        root.addLayout(filter_row)

        # 5. Scrollable Balanced Card Grid + Universal Drop Zone
        self._cards_scroll = QScrollArea()
        self._cards_scroll.setObjectName("WelcomeScroll")
        self._cards_scroll.setWidgetResizable(True)
        self._cards_scroll.setFrameShape(QFrame.NoFrame)
        self._cards_scroll.viewport().setObjectName("WelcomeScrollHost")

        self._cards_host = QWidget()
        self._cards_host.setObjectName("WelcomeScrollHost")
        host_vbox = QVBoxLayout(self._cards_host)
        host_vbox.setContentsMargins(2, 2, 2, 6)
        host_vbox.setSpacing(12)

        self.cards_grid = QGridLayout()
        self.cards_grid.setSpacing(10)
        self.cards_grid.setContentsMargins(0, 0, 0, 0)
        for col in range(6):
            self.cards_grid.setColumnStretch(col, 1)

        self._create_all_cards()
        host_vbox.addLayout(self.cards_grid)

        self._lbl_empty_filter = QLabel("No workspaces match your current search or category filter.")
        self._lbl_empty_filter.setObjectName("CardSub")
        self._lbl_empty_filter.setAlignment(Qt.AlignCenter)
        self._lbl_empty_filter.hide()
        host_vbox.addWidget(self._lbl_empty_filter)

        # Universal Drag-and-Drop Zone
        self.drop_zone = UniversalDropZone(self._cards_host)
        self.drop_zone.file_routed.connect(self.file_routed.emit)
        self.drop_zone.pin_to_shelf_requested.connect(self.asset_pinned.emit)
        host_vbox.addWidget(self.drop_zone)
        host_vbox.addStretch(1)

        self._cards_scroll.setWidget(self._cards_host)
        root.addWidget(self._cards_scroll, 1)

        self._reflow_cards()

    def _create_all_cards(self) -> None:
        for spec in WORKSPACE_SPECS:
            card, btn, lbl_ico, btn_pin = self._make_app_card(spec)
            self._cards[spec.key] = card
            self._card_buttons[spec.key] = btn
            self._card_icons[spec.key] = lbl_ico
            self._card_shortcut_buttons[spec.key] = btn_pin
            setattr(self, f"card_{spec.key}", card)
            setattr(self, f"btn_open_{spec.key}", btn)
            setattr(self, f"btn_pin_{spec.key}", btn_pin)

    def _make_app_card(self, spec: WorkspaceSpec) -> Tuple[ClickableAppCard, QPushButton, QLabel, QPushButton]:
        card = ClickableAppCard(self._cards_host)
        card.setMinimumWidth(240)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        lbl_ico = QLabel()
        lbl_ico.setFixedSize(26, 26)
        lbl_ico.setAlignment(Qt.AlignCenter)
        lbl_ico.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(lbl_ico)

        lbl_tag = QLabel(_CARD_TAGS.get(spec.key, spec.category.upper()))
        lbl_tag.setObjectName("WelcomeCardTag")
        lbl_tag.setStyleSheet("background: transparent; border: none;")
        hdr.addWidget(lbl_tag, 1)

        if spec.key == "mp4auto":
            self.badge_mp4auto_watch = StatusBadge("queued", card)
            self.badge_mp4auto_watch.setFixedHeight(20)
            hdr.addWidget(self.badge_mp4auto_watch)

        btn_pin = QPushButton("")
        btn_pin.setObjectName("HeaderPillBtn")
        btn_pin.setFixedSize(26, 24)
        btn_pin.setCursor(Qt.PointingHandCursor)
        btn_pin.setToolTip(f"Pin Desktop Shortcut for {spec.title}")
        btn_pin.setIconSize(QSize(13, 13))
        btn_pin.setStyleSheet("padding: 0px;")
        btn_pin.clicked.connect(lambda _=False, k=spec.key: self.shortcut_requested.emit(k))
        hdr.addWidget(btn_pin)

        c_layout.addLayout(hdr)

        lbl_title = QLabel(spec.title)
        lbl_title.setObjectName("WelcomeCardTitle")
        lbl_title.setStyleSheet("background: transparent; border: none;")
        c_layout.addWidget(lbl_title)

        lbl_desc = QLabel(spec.subtitle)
        lbl_desc.setObjectName("WelcomeCardDesc")
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet("background: transparent; border: none;")
        c_layout.addWidget(lbl_desc, 1)

        c_layout.addSpacing(2)
        btn = QPushButton(f"Open {spec.short_title}  →")
        btn.setObjectName("PrimaryBtn")
        btn.setMinimumHeight(32)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda _=False, k=spec.key: self.app_selected.emit(k))
        c_layout.addWidget(btn)

        card.clicked.connect(lambda k=spec.key: self.app_selected.emit(k))
        return card, btn, lbl_ico, btn_pin

    def _matches_filter(self, spec: WorkspaceSpec) -> bool:
        if self._active_category != "all" and spec.category != self._active_category:
            return False
        q = self._search_query.strip().lower()
        if not q:
            return True
        hay = " ".join(
            [
                spec.key,
                spec.title,
                spec.short_title,
                spec.subtitle,
                spec.category,
                " ".join(spec.extensions),
                _CARD_TAGS.get(spec.key, ""),
                _CARD_KEYWORDS.get(spec.key, ""),
            ]
        ).lower()
        return all(tok in hay for tok in q.split())

    def _reflow_cards(self) -> None:
        while self.cards_grid.count() > 0:
            item = self.cards_grid.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().hide()

        visible: List[ClickableAppCard] = []
        for spec in WORKSPACE_SPECS:
            card = self._cards[spec.key]
            if self._matches_filter(spec):
                visible.append(card)

        n = len(visible)
        self._lbl_empty_filter.setVisible(n == 0)
        if n == 0:
            return

        # Balance rows on a 6-column grid so no filter state leaves an awkward orphan cell:
        # - Rows of 3 use col_span=2 each (0, 2, 4).
        # - Trailing 2 cards use col_span=3 each (0, 3).
        # - Trailing 4 cards (when n >= 4 and n % 3 == 1, e.g. 4 Massive Grids) render as 2x2 (col_span=3).
        # - Single card uses full width (col_span=6).
        if n == 1:
            self.cards_grid.addWidget(visible[0], 0, 0, 1, 6)
            visible[0].show()
            return

        two_up_tail = 4 if (n % 3 == 1 and n >= 4) else (2 if n % 3 == 2 else 0)
        three_up_count = n - two_up_tail
        row = 0
        idx = 0
        while idx < three_up_count:
            for c in range(3):
                card = visible[idx]
                self.cards_grid.addWidget(card, row, c * 2, 1, 2)
                card.show()
                idx += 1
            row += 1

        while idx < n:
            for c in range(2):
                if idx >= n:
                    break
                card = visible[idx]
                self.cards_grid.addWidget(card, row, c * 3, 1, 3)
                card.show()
                idx += 1
            row += 1

    def set_category_filter(self, category: str) -> None:
        cat = (category or "all").strip().lower()
        if cat not in self._category_buttons:
            cat = "all"
        self._active_category = cat
        for key, btn in self._category_buttons.items():
            active = key == cat
            btn.setChecked(active)
            btn.setProperty("active", active)
            _repolish(btn)
        self._reflow_cards()

    def set_search_query(self, query: str) -> None:
        clean = query or ""
        if self.search_edit.text() != clean:
            self.search_edit.blockSignals(True)
            self.search_edit.setText(clean)
            self.search_edit.blockSignals(False)
        self._search_query = clean
        self._reflow_cards()

    def visible_card_count(self) -> int:
        return sum(1 for spec in WORKSPACE_SPECS if self._matches_filter(spec))

    def recent_item_count(self) -> int:
        return len(self._recent_buttons)

    def scene_count(self) -> int:
        return len(self._scene_buttons)

    def refresh_scenes_strip(self, db=None) -> None:
        """Populate 1-click Workspace Scenes buttons from SQLite app_settings."""
        target_db = db or self._db
        for btn in self._scene_buttons:
            self._scenes_items_layout.removeWidget(btn)
            btn.setParent(None)
            btn.deleteLater()
        self._scene_buttons.clear()

        scenes = []
        if target_db is not None and hasattr(target_db, "list_workspace_scenes"):
            try:
                scenes = target_db.list_workspace_scenes()
            except Exception:
                scenes = []

        if not scenes:
            self.lbl_scenes_empty.show()
            return

        self.lbl_scenes_empty.hide()
        tokens = get_theme_tokens(self._current_theme)
        for scene in scenes[:6]:
            name = str(scene.get("name") or "Scene")
            mode = str(scene.get("layout_mode") or "single")
            keys = ", ".join(scene.get("keys") or [])
            btn = QPushButton(name, self.scenes_strip)
            btn.setObjectName("CategoryPill")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"Launch '{name}' ({mode}: {keys})")
            btn.setIcon(get_svg_icon("scene", tokens.accent, 13))
            btn.setIconSize(QSize(13, 13))
            btn.clicked.connect(lambda _=False, s=dict(scene): self.scene_selected.emit(s))
            self._scenes_items_layout.addWidget(btn)
            self._scene_buttons.append(btn)

    def refresh_hardware_badge(self) -> None:
        best = self.hardware_mgr.select_best_device()
        hw_text = f"{best.vendor}: {best.name}" if best.vendor != "CPU" else best.name
        self.lbl_hw.setText(hw_text)
        if hasattr(self, "lbl_pulse_stats"):
            self.lbl_pulse_stats.setText(f"Primary Engine: {hw_text} • SQLite WAL + Parallel Scheduler Ready")

    def refresh_hardware_pulse(self, summary: str) -> None:
        """Update the Bento Hero live telemetry summary line cleanly."""
        if hasattr(self, "lbl_pulse_stats") and summary:
            self.lbl_pulse_stats.setText(summary)

    def set_mp4auto_watch_status(self, enabled: bool) -> None:
        """Sync the Hub MP4Auto card Watch status pill with Watch Auto-Pilot state."""
        self._mp4auto_watch_enabled = bool(enabled)
        if self.badge_mp4auto_watch is None:
            return
        self.badge_mp4auto_watch.set_status("completed" if self._mp4auto_watch_enabled else "queued")
        self.badge_mp4auto_watch.setText("  WATCH: ON  " if self._mp4auto_watch_enabled else "  WATCH: OFF  ")
        self.badge_mp4auto_watch.setToolTip(
            "MP4Auto Watch Auto-Pilot is ON" if self._mp4auto_watch_enabled else "MP4Auto Watch Auto-Pilot is OFF"
        )

    def refresh_watch_status_pill(self, db=None) -> None:
        """Refresh the Hub MP4Auto Watch pill directly from SQLite settings."""
        target_db = db or self._db
        enabled = False
        if target_db is not None:
            try:
                enabled = str(target_db.get_setting("mp4auto_watch_enabled", "0") or "0") == "1"
            except Exception:
                enabled = False
        self.set_mp4auto_watch_status(enabled)

    def refresh_recent_strip(self, db=None) -> None:
        """Populate the Continue Recent strip from recent workbooks, video presets, and jobs."""
        target_db = db or self._db
        for w in self._recent_row_widgets:
            self._recent_items_layout.removeWidget(w)
            w.setParent(None)
            w.deleteLater()
        self._recent_row_widgets.clear()
        self._recent_buttons.clear()
        self._recent_pin_buttons.clear()

        if target_db is None:
            self.recent_strip.hide()
            return

        entries: List[Tuple[str, str, str]] = []
        try:
            from core.spreadsheet_engine import list_workbooks_from_db

            for wb in list_workbooks_from_db(target_db)[:3]:
                entries.append(("spreadsheet", f"Sheet: {wb.get('name', 'Workbook')}", ""))
        except Exception:
            pass

        try:
            for preset in target_db.list_video_presets()[:2]:
                entries.append(("hypervideo", f"Preset: {preset.get('name', 'Preset')}", ""))
        except Exception:
            pass

        try:
            for job in target_db.get_all_jobs()[:3]:
                job_path = str(job.get("final_file") or job.get("input_file") or "").strip()
                entries.append(("hypervideo", f"Job: {job.get('name', 'Video Job')}", job_path))
        except Exception:
            pass

        try:
            last_app = (target_db.get_setting("last_active_app", "") or "").strip()
            spec = get_workspace_spec(last_app)
            if spec is not None and not any(e[0] == spec.key for e in entries):
                entries.append((spec.key, f"Last: {spec.short_title}", ""))
        except Exception:
            pass

        if not entries:
            self.recent_strip.hide()
            if hasattr(self, "lbl_resume_empty"):
                self.lbl_resume_empty.show()
            return

        if hasattr(self, "lbl_resume_empty"):
            self.lbl_resume_empty.hide()
        tokens = get_theme_tokens(self._current_theme)
        for app_key, label, payload in entries[:6]:
            spec = get_workspace_spec(app_key)
            icon_name = spec.icon_name if spec else app_key
            btn = QPushButton(label, self.recent_strip)
            btn.setObjectName("CategoryPill")
            btn.setProperty("app_key", app_key)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setIcon(get_svg_icon(icon_name, tokens.accent, 14))
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda _=False, k=app_key, p=payload: self.file_routed.emit(k, p) if p else self.app_selected.emit(k))
            if payload and os.path.exists(payload):
                chip = QWidget(self.recent_strip)
                chip.setStyleSheet("background: transparent;")
                chip_lay = QHBoxLayout(chip)
                chip_lay.setContentsMargins(0, 0, 0, 0)
                chip_lay.setSpacing(2)
                chip_lay.addWidget(btn)
                pin_btn = QPushButton(chip)
                pin_btn.setObjectName("HeaderPillBtn")
                pin_btn.setFixedSize(22, 22)
                pin_btn.setCursor(Qt.PointingHandCursor)
                pin_btn.setToolTip(f"Pin to Asset Shelf: {payload}")
                pin_btn.setIcon(get_svg_icon("pin", tokens.text_secondary, 11))
                pin_btn.setIconSize(QSize(11, 11))
                pin_btn.setStyleSheet("padding: 0px;")
                pin_btn.clicked.connect(lambda _=False, p=os.path.normpath(payload): self.asset_pinned.emit(p))
                chip_lay.addWidget(pin_btn)
                self._recent_items_layout.addWidget(chip)
                self._recent_row_widgets.append(chip)
                self._recent_pin_buttons.append(pin_btn)
            else:
                self._recent_items_layout.addWidget(btn)
                self._recent_row_widgets.append(btn)
            self._recent_buttons.append(btn)

        self.recent_strip.show()

    def update_theme_ui(self, theme_name: str) -> None:
        self._current_theme = (theme_name or "dark").lower()
        tokens = get_theme_tokens(self._current_theme)
        dark = is_dark_theme(self._current_theme)

        if hasattr(self, "combo_theme"):
            sync_theme_selector(self.combo_theme, self._current_theme)
        self.btn_theme.setText("Light Mode" if dark else "Dark Mode")
        self.btn_theme.setIcon(get_svg_icon("sun" if dark else "moon", tokens.text_secondary, 14))
        self.btn_cloud_backup.setIcon(get_svg_icon("cloud", tokens.accent, 14))
        self.btn_workflows.setIcon(get_svg_icon("split", tokens.accent, 14))
        self.btn_about.setIcon(get_svg_icon("info", tokens.text_secondary, 14))
        self.btn_global_db.setIcon(get_svg_icon("folder", tokens.text_secondary, 14))
        for b in (self.btn_theme, self.btn_cloud_backup, self.btn_workflows, self.btn_about, self.btn_global_db):
            b.setIconSize(QSize(14, 14))

        for spec in WORKSPACE_SPECS:
            lbl_ico = self._card_icons.get(spec.key)
            if lbl_ico is not None:
                lbl_ico.setPixmap(render_duotone_pixmap(spec.icon_name, tokens.accent, tokens.accent, 26))
            btn_pin = self._card_shortcut_buttons.get(spec.key)
            if btn_pin is not None:
                btn_pin.setIcon(get_svg_icon("pin", tokens.text_secondary, 13))

        cur_accent = normalize_hex_color(tokens.accent)
        for hex_col, sw in self._accent_buttons.items():
            active = (hex_col.upper() == cur_accent)
            sw.setProperty("active", active)
            border = f"2px solid {tokens.text_primary}" if active else f"1.5px solid {tokens.border_card}"
            sw.setStyleSheet(f"background-color: {hex_col}; border-radius: 7px; border: {border};")

        self.drop_zone.update_theme_ui(self._current_theme)
        self.lbl_scene_icon.setPixmap(render_svg_pixmap("scene", tokens.accent, 14))
        self.btn_save_scene.setIcon(get_svg_icon("scene", tokens.text_secondary, 13))
        self.btn_save_scene.setIconSize(QSize(13, 13))
        for btn in self._scene_buttons:
            btn.setIcon(get_svg_icon("scene", tokens.accent, 13))

        for btn in self._recent_buttons:
            # Re-tint existing icon cleanly using current theme accent
            app_key = str(btn.property("app_key") or "").strip()
            if not app_key:
                txt = btn.text()
                app_key = "spreadsheet" if txt.startswith("Sheet:") else ("hypervideo" if txt.startswith(("Preset:", "Job:")) else "welcome")
            spec = get_workspace_spec(app_key)
            btn.setIcon(get_svg_icon(spec.icon_name if spec else app_key, tokens.accent, 14))
        for pin_btn in self._recent_pin_buttons:
            pin_btn.setIcon(get_svg_icon("pin", tokens.text_secondary, 11))
        self.set_mp4auto_watch_status(self._mp4auto_watch_enabled)

    def _open_source_dialog(self) -> None:
        dlg = SourceCodeDialog(parent=self)
        win = self.window()
        if win:
            dlg.setStyleSheet(win.styleSheet())
        dlg.exec()

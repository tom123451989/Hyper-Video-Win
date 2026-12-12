"""Welcome Screen for Hyper Set Tools Suite.
Presents the selectable workspaces: HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer, and Mantra Jaap.
"""

from __future__ import annotations
import os
import sys
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QFrame, QSizePolicy, QDialog, QMessageBox, QScrollArea, QToolButton, QMenu
)
from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QPixmap, QCursor, QDesktopServices

from core.hardware import HardwareManager
from core.process_utils import open_path
from gui.components import create_theme_selector, sync_theme_selector

GITHUB_REPO_URL = "https://github.com/tom123451989/Hyper-Video-Win"


def find_source_code_dir() -> Optional[str]:
    """Locate bundled source directory (source/ inside install dir, macOS Resources, or local repo root)."""
    candidates = []
    # 1. Next to installed executable or macOS .app Contents/Resources
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    candidates.append(os.path.join(exe_dir, "source"))
    if sys.platform == "darwin":
        candidates.append(os.path.abspath(os.path.join(exe_dir, "..", "Resources", "source")))
    candidates.append(exe_dir)

    # 2. Standard Linux install directory (/opt/HyperSetTools/source)
    if sys.platform.startswith("linux"):
        candidates.append("/opt/HyperSetTools/source")
        candidates.append(os.path.expanduser("~/.local/share/HyperSetTools/source"))

    # 3. Dev workspace root
    dev_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(dev_root, "source"))
    candidates.append(dev_root)

    for d in candidates:
        if os.path.isfile(os.path.join(d, "main.py")) and os.path.isdir(os.path.join(d, "core")) and os.path.isdir(os.path.join(d, "gui")):
            return d
    return None


class SourceCodeDialog(QDialog):
    """Developer portal dialog for accessing bundled source code and dev setup."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Developer Source Code — Hyper Set Tools")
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

        lbl_title = QLabel("💻 Source Code & Developer Access")
        lbl_title.setStyleSheet("font-size: 16px; font-weight: 700;")
        c_layout.addWidget(lbl_title)

        if self.source_dir:
            lbl_info = QLabel(
                f"Full Python source code (HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer, Mantra Jaap, "
                f"tests, docs, PyInstaller spec, and Windows/Linux/macOS installers) is available locally at:\n\n"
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

        self.btn_open_folder = QPushButton("📂 Open Source Folder")
        self.btn_open_folder.setObjectName("PrimaryBtn")
        self.btn_open_folder.setCursor(Qt.PointingHandCursor)
        self.btn_open_folder.setEnabled(bool(self.source_dir))
        self.btn_open_folder.clicked.connect(self._open_source_folder)
        btn_row.addWidget(self.btn_open_folder)

        self.btn_run_setup = QPushButton("🛠️ Run Dev Setup")
        self.btn_run_setup.setCursor(Qt.PointingHandCursor)
        self.btn_run_setup.setToolTip("Run the OS setup script to install Python, FFmpeg, PySide6, pytest, and psutil")
        self.btn_run_setup.clicked.connect(self._run_dev_setup)
        btn_row.addWidget(self.btn_run_setup)

        self.btn_github = QPushButton("🌐 GitHub Repository")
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
        search_roots = [r for r in (self.source_dir, exe_dir) if r]
        for root in search_roots:
            for rel in rel_scripts:
                candidate = os.path.join(root, rel)
                if os.path.isfile(candidate):
                    open_path(candidate)
                    return

        script_label = rel_scripts[0]
        QMessageBox.information(
            self,
            "Setup Script Not Found",
            f"{script_label} was not found locally. You can download it from:\n{GITHUB_REPO_URL}",
        )


class ClickableAppCard(QFrame):
    """Elevated Fluent card that highlights on hover and emits clicked signal."""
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


class WelcomeScreen(QWidget):
    """Startup landing screen allowing users to launch any workspace."""
    app_selected = Signal(str)
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    global_db_import_requested = Signal()
    global_db_export_db_requested = Signal()
    global_db_export_json_requested = Signal()
    global_db_open_dir_requested = Signal()
    cloud_backup_requested = Signal()

    def __init__(self, hardware_mgr: HardwareManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(12)

        # Portal utility toolbar (TopHeaderBar handles suite branding cleanly above)
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        best = self.hardware_mgr.select_best_device()
        hw_text = f"⚡ {best.vendor}: {best.name}" if best.vendor != "CPU" else f"💻 {best.name}"
        self.lbl_hw = QLabel(hw_text)
        self.lbl_hw.setStyleSheet("font-size: 12px; font-weight: 600; color: #0078D4; padding: 0 4px;")
        top_bar.addWidget(self.lbl_hw)

        top_bar.addStretch()

        self.btn_global_db = QToolButton()
        self.btn_global_db.setText("🗄️ Global DB ▾")
        self.btn_global_db.setObjectName("ThemeToggleBtn")
        self.btn_global_db.setCursor(Qt.PointingHandCursor)
        self.btn_global_db.setPopupMode(QToolButton.InstantPopup)
        self.btn_global_db.setToolTip("Import or export the unified database for all 11 apps")
        db_menu = QMenu(self)
        db_menu.addAction("📥 Import Global Database (.db / .json)...", self.global_db_import_requested.emit)
        db_menu.addAction("📤 Export Global Database (.db)...", self.global_db_export_db_requested.emit)
        db_menu.addAction("📄 Export Global Backup (.json)...", self.global_db_export_json_requested.emit)
        db_menu.addSeparator()
        db_menu.addAction("☁️ Cloud Backup & Retrieve (Drive / Dropbox)...", self.cloud_backup_requested.emit)
        db_menu.addSeparator()
        db_menu.addAction("📂 Open Database Folder", self.global_db_open_dir_requested.emit)
        self.btn_global_db.setMenu(db_menu)
        top_bar.addWidget(self.btn_global_db)

        self.btn_cloud_backup = QPushButton("☁️ Cloud Backup")
        self.btn_cloud_backup.setObjectName("ThemeToggleBtn")
        self.btn_cloud_backup.setCursor(Qt.PointingHandCursor)
        self.btn_cloud_backup.setToolTip("Upload or retrieve backups from Google Drive, Dropbox, OneDrive, iCloud, or WebDAV")
        self.btn_cloud_backup.clicked.connect(self.cloud_backup_requested.emit)
        top_bar.addWidget(self.btn_cloud_backup)

        self.btn_source_code = QPushButton("💻 Source Code")
        self.btn_source_code.setObjectName("ThemeToggleBtn")
        self.btn_source_code.setCursor(Qt.PointingHandCursor)
        self.btn_source_code.setToolTip("Access bundled Python source code, tests & build scripts for development")
        self.btn_source_code.clicked.connect(self._open_source_dialog)
        top_bar.addWidget(self.btn_source_code)

        self.btn_about = QPushButton("ℹ️ About & Docs")
        self.btn_about.setObjectName("ThemeToggleBtn")
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.clicked.connect(self.about_requested.emit)
        top_bar.addWidget(self.btn_about)

        self.combo_theme = create_theme_selector(self.theme_selected.emit)
        top_bar.addWidget(self.combo_theme)

        self.btn_theme = QPushButton("☀️ Light Mode")
        self.btn_theme.setObjectName("ThemeToggleBtn")
        self.btn_theme.setCursor(Qt.PointingHandCursor)
        self.btn_theme.clicked.connect(self.theme_toggle_requested.emit)
        top_bar.addWidget(self.btn_theme)

        root.addLayout(top_bar)

        # Hero Section (aligned with custom Windows 11 Installer Welcome aesthetics)
        hero_box = QVBoxLayout()
        hero_box.setSpacing(4)

        badge_row = QHBoxLayout()
        badge_row.addStretch()
        icon_p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "icon.png")
        if hasattr(sys, "_MEIPASS"):
            icon_p = os.path.join(sys._MEIPASS, "resources", "icon.png")
        if os.path.exists(icon_p):
            lbl_hero_ico = QLabel()
            lbl_hero_ico.setPixmap(QPixmap(icon_p).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            lbl_hero_ico.setStyleSheet("background: transparent; border: none;")
            badge_row.addWidget(lbl_hero_ico)
        lbl_badge = QLabel("v3.0.0  •  11-App Windows 11 Edition")
        lbl_badge.setObjectName("WelcomeVersionBadge")
        badge_row.addWidget(lbl_badge)
        badge_row.addStretch()
        hero_box.addLayout(badge_row)

        lbl_hero = QLabel("Choose Your Application Workspace")
        lbl_hero.setObjectName("WelcomeHeroTitle")
        lbl_hero.setAlignment(Qt.AlignCenter)
        lbl_hero.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        hero_box.addWidget(lbl_hero)

        self.lbl_sub = QLabel(
            "Select an application below based on your workflow. You can switch between tools anytime."
        )
        self.lbl_sub.setObjectName("WelcomeHeroSub")
        self.lbl_sub.setAlignment(Qt.AlignCenter)
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.lbl_sub.setMinimumHeight(28)
        self.lbl_sub.setContentsMargins(16, 0, 16, 2)
        hero_box.addWidget(self.lbl_sub)

        root.addLayout(hero_box)

        # Responsive 3 x 2 Grid of 6 Workspace Cards
        cards_scroll = QScrollArea()
        cards_scroll.setObjectName("WelcomeScroll")
        cards_scroll.setWidgetResizable(True)
        cards_scroll.setFrameShape(QFrame.NoFrame)
        cards_scroll.viewport().setObjectName("WelcomeScrollHost")
        cards_scroll.setStyleSheet(
            "QScrollArea#WelcomeScroll { background: transparent; border: none; } "
            "QWidget#WelcomeScrollHost { background: transparent; }"
        )

        cards_host = QWidget()
        cards_host.setObjectName("WelcomeScrollHost")
        cards_grid = QGridLayout(cards_host)
        cards_grid.setSpacing(10)
        cards_grid.setContentsMargins(6, 2, 6, 4)

        self.card_hypervideo, self.btn_open_hypervideo = self._make_app_card(
            tag="⚡  MULTI-ROUND SPEED & CONCAT",
            title="HyperVideo Win",
            desc=(
                "Recursive video speedup (0.001x–1T×), lossless join (-c copy), studio audio & "
                "multi-GPU batch queue (NVENC / AMF / QSV / CPU)."
            ),
            btn_text="Open HyperVideo Win  →",
            app_key="hypervideo",
        )
        cards_grid.addWidget(self.card_hypervideo, 0, 0)

        self.card_mp4auto, self.btn_open_mp4auto = self._make_app_card(
            tag="🎬  CUMULATIVE PREFIX MP4 MERGER",
            title="MP4Auto Processor",
            desc=(
                "Scans prefix clips, merges cumulative cycles (SSH1+SSH2→SSH3) to target duration "
                "& enforces auto-keep retention (1–1000)."
            ),
            btn_text="Open MP4Auto Processor  →",
            app_key="mp4auto",
        )
        cards_grid.addWidget(self.card_mp4auto, 0, 1)

        self.card_renamer, self.btn_open_renamer = self._make_app_card(
            tag="📝  SAFE BULK FILE RENAMER",
            title="HyperBatch Renamer",
            desc=(
                "Sequential & custom template batch renaming ({prefix}{number}{name}{ext}), conflict "
                "guard, two-phase swap undo & CSV export."
            ),
            btn_text="Open HyperBatch Renamer  →",
            app_key="renamer",
        )
        cards_grid.addWidget(self.card_renamer, 0, 2)

        self.card_textwriter, self.btn_open_textwriter = self._make_app_card(
            tag="✍️  ROLLING MARKDOWN NOTEBOOK",
            title="Text Writer",
            desc=(
                "Split-screen Markdown notebook with freeze-proof 2–100 page rolling auto-purge, "
                "Find/Replace, random line/word colors & HTML export."
            ),
            btn_text="Open Text Writer  →",
            app_key="textwriter",
        )
        cards_grid.addWidget(self.card_textwriter, 1, 0)

        self.card_mantrajaap, self.btn_open_mantrajaap = self._make_app_card(
            tag="ॐ  SACRED JAAP & MALA COUNTER",
            title="Mantra Jaap",
            desc=(
                "Daily jaap tracker with deity photo, isolated sessions, digital + physical 108-bead "
                "malas, Space + custom key mapping & Android JSON backups."
            ),
            btn_text="Open Mantra Jaap  →",
            app_key="mantrajaap",
        )
        cards_grid.addWidget(self.card_mantrajaap, 1, 1)

        self.card_spreadsheet, self.btn_open_spreadsheet = self._make_app_card(
            tag="📊  FORMULAS, MERGES & DB WORKBOOKS",
            title="HyperSheets Grid",
            desc=(
                "Desktop spreadsheet with formulas (=SUM/=IF/=COUNTIF), colors, borders, merges, "
                "Undo/Redo, SQLite workbooks & .xlsx/.csv/.json/PDF export."
            ),
            btn_text="Open HyperSheets Grid  →",
            app_key="spreadsheet",
        )
        cards_grid.addWidget(self.card_spreadsheet, 1, 2)

        self.card_mc6, self.btn_open_mc6 = self._make_app_card(
            tag="⚡  HYPER-OPS, GOOGOL & TURBO",
            title="Hyper Mantra Counter",
            desc=(
                "Arbitrary-exponent scientific counter, Knuth hyper-ops 1–10 (Decation), Googolplex "
                "Turbo + Boost, right-click lock, custom key, deity image & daily analytics."
            ),
            btn_text="Open Hyper Mantra Counter  →",
            app_key="mc6",
        )
        cards_grid.addWidget(self.card_mc6, 2, 0)

        self.card_vl1, self.btn_open_vl1 = self._make_app_card(
            tag="📺  1 – 10,000 VIDEO GRID PLAYER",
            title="MP4 Grid Player (1–10K)",
            desc=(
                "Play local videos or YouTube/Shorts/Direct URLs across 1–10,000 grid tiles with "
                "Play/Pause/Repeat/Mute All, timestamps & smart viewport decoder pool."
            ),
            btn_text="Open MP4 Grid Player  →",
            app_key="vl1",
        )
        cards_grid.addWidget(self.card_vl1, 2, 1)

        self.card_pdfviewer4, self.btn_open_pdfviewer4 = self._make_app_card(
            tag="📄  OFFLINE PDF THUMBNAIL GRID",
            title="PDF Thumbnail Viewer",
            desc=(
                "100% offline PDF thumbnail renderer with eager first-5 batch + lazy viewport scroll, "
                "60px–280px presets & high-res click-to-zoom inspector."
            ),
            btn_text="Open PDF Thumbnail Viewer  →",
            app_key="pdfviewer4",
        )
        cards_grid.addWidget(self.card_pdfviewer4, 2, 2)

        self.card_500i, self.btn_open_500i = self._make_app_card(
            tag="🖼️  HIGH-SPEED DUPLICATED TILES",
            title="500x Image Grid",
            desc=(
                "Instant 60 FPS GPU-cached canvas rendering 500 (up to 2,000) bordered square copies "
                "of any uploaded image with customizable tile size & DB history."
            ),
            btn_text="Open 500x Image Grid  →",
            app_key="500i",
        )
        cards_grid.addWidget(self.card_500i, 3, 0)

        self.card_loop100, self.btn_open_loop100 = self._make_app_card(
            tag="🎵  100x AUDIO LOOP PLAYER",
            title="100x Audio Looper",
            desc=(
                "Spawn 100 synchronized looping audio players with Master Volume, Loop, Play/Pause All "
                "& 10 batch-of-10 range controls (1–10 through 91–100)."
            ),
            btn_text="Open 100x Audio Looper  →",
            app_key="loop100",
        )
        cards_grid.addWidget(self.card_loop100, 3, 1)

        for col in range(3):
            cards_grid.setColumnStretch(col, 1)

        cards_scroll.setWidget(cards_host)
        root.addWidget(cards_scroll, 10)

        # Subtle footer note
        lbl_footer = QLabel(
            "Hyper Set Tools v3.0 • Developed by Chotu TPP • Press Ctrl+K anytime for Command Palette • All 11 workspaces share unified DB retention & 4 themes."
        )
        lbl_footer.setObjectName("WelcomeHeroSub")
        lbl_footer.setAlignment(Qt.AlignCenter)
        lbl_footer.setStyleSheet("font-size: 12px;")
        root.addWidget(lbl_footer)

    def _make_app_card(
        self, tag: str, title: str, desc: str, btn_text: str, app_key: str
    ) -> tuple[ClickableAppCard, QPushButton]:
        card = ClickableAppCard()
        card.setMinimumWidth(250)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(5)

        lbl_tag = QLabel(tag)
        lbl_tag.setObjectName("WelcomeCardTag")
        lbl_tag.setStyleSheet("background: transparent; border: none;")
        c_layout.addWidget(lbl_tag)

        lbl_title = QLabel(title)
        lbl_title.setObjectName("WelcomeCardTitle")
        lbl_title.setStyleSheet("background: transparent; border: none;")
        c_layout.addWidget(lbl_title)

        lbl_desc = QLabel(desc)
        lbl_desc.setObjectName("WelcomeCardDesc")
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet("background: transparent; border: none;")
        c_layout.addWidget(lbl_desc, 1)

        c_layout.addSpacing(4)
        btn = QPushButton(btn_text)
        btn.setObjectName("PrimaryBtn")
        btn.setMinimumHeight(34)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self.app_selected.emit(app_key))
        c_layout.addWidget(btn)

        card.clicked.connect(lambda: self.app_selected.emit(app_key))
        return card, btn

    def update_theme_ui(self, theme_name: str) -> None:
        key = (theme_name or "dark").lower()
        if hasattr(self, "combo_theme"):
            sync_theme_selector(self.combo_theme, key)
        if key in ("light", "neumorphism"):
            self.btn_theme.setText("🌙 Dark Mode")
        else:
            self.btn_theme.setText("☀️ Light Mode")

    def _open_source_dialog(self) -> None:
        dlg = SourceCodeDialog(parent=self)
        win = self.window()
        if win:
            dlg.setStyleSheet(win.styleSheet())
        dlg.exec()

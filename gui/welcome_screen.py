"""Welcome Screen for Hyper Video Win Suite.
Presents the two selectable workspaces: HyperVideo Win and MP4Auto Processor.
"""

from __future__ import annotations
import os
import sys
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QSizePolicy, QDialog, QMessageBox
)
from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QPixmap, QCursor, QDesktopServices

from core.hardware import HardwareManager
from core.process_utils import open_path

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
                f"Full Python source code (HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, tests, docs, "
                f"PyInstaller spec, and Windows/Linux/macOS installers) is available locally at:\n\n"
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
    """Startup landing screen allowing users to launch either workspace."""
    app_selected = Signal(str)  # 'hypervideo' or 'mp4auto'
    theme_toggle_requested = Signal()
    about_requested = Signal()

    def __init__(self, hardware_mgr: HardwareManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(36, 28, 36, 28)
        root.setSpacing(20)

        # Top header bar: branding + hardware summary + theme switcher
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "resources",
            "icon.png",
        )
        if hasattr(sys, "_MEIPASS"):
            icon_path = os.path.join(sys._MEIPASS, "resources", "icon.png")

        if os.path.exists(icon_path):
            lbl_icon = QLabel()
            pix = QPixmap(icon_path).scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl_icon.setPixmap(pix)
            top_bar.addWidget(lbl_icon)

        lbl_suite = QLabel("Hyper Set Tools • v2.0 Production • By Chotu TPP")
        lbl_suite.setStyleSheet("font-size: 14px; font-weight: 700;")
        top_bar.addWidget(lbl_suite)

        top_bar.addStretch()

        best = self.hardware_mgr.select_best_device()
        hw_text = f"⚡ {best.vendor}: {best.name}" if best.vendor != "CPU" else f"💻 {best.name}"
        self.lbl_hw = QLabel(hw_text)
        self.lbl_hw.setStyleSheet("font-size: 12px; font-weight: 600; color: #0078D4; padding: 0 8px;")
        top_bar.addWidget(self.lbl_hw)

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

        self.btn_theme = QPushButton("☀️ Light Mode")
        self.btn_theme.setObjectName("ThemeToggleBtn")
        self.btn_theme.setCursor(Qt.PointingHandCursor)
        self.btn_theme.clicked.connect(self.theme_toggle_requested.emit)
        top_bar.addWidget(self.btn_theme)

        root.addLayout(top_bar)

        root.addStretch(1)

        # Hero Section
        hero_box = QVBoxLayout()
        hero_box.setSpacing(10)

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
        self.lbl_sub.setContentsMargins(16, 2, 16, 6)
        hero_box.addWidget(self.lbl_sub)

        root.addLayout(hero_box)
        root.addSpacing(12)

        # Three Side-by-Side Workspace Cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(18)
        cards_row.setContentsMargins(12, 0, 12, 0)

        # --- Card 1: HyperVideo Win ---
        self.card_hypervideo = ClickableAppCard()
        self.card_hypervideo.setMinimumWidth(280)
        self.card_hypervideo.setMaximumWidth(400)
        c1_layout = QVBoxLayout(self.card_hypervideo)
        c1_layout.setSpacing(10)

        lbl_c1_tag = QLabel("⚡  MULTI-ROUND SPEED & CONCAT")
        lbl_c1_tag.setObjectName("WelcomeCardTag")
        lbl_c1_tag.setStyleSheet("background: transparent; border: none;")
        c1_layout.addWidget(lbl_c1_tag)

        lbl_c1_title = QLabel("HyperVideo Win")
        lbl_c1_title.setObjectName("WelcomeCardTitle")
        lbl_c1_title.setStyleSheet("background: transparent; border: none;")
        c1_layout.addWidget(lbl_c1_title)

        lbl_c1_desc = QLabel(
            "High-speed recursive video speedup, stream-copy joining, studio audio processing, "
            "and multi-GPU batch queue management.\n\n"
            "• Uncapped speedup factor (0.001x to 1T×), joins & full repeat rounds\n"
            "• Sub-second lossless join (-c copy) & multi-core audio filter chains\n"
            "• Batch queue with SQLite history, crash recovery & disk space forecasting\n"
            "• Load-balanced NVIDIA NVENC, AMD AMF, Intel QSV & CPU encoding"
        )
        lbl_c1_desc.setObjectName("WelcomeCardDesc")
        lbl_c1_desc.setWordWrap(True)
        lbl_c1_desc.setStyleSheet("background: transparent; border: none;")
        c1_layout.addWidget(lbl_c1_desc, 1)

        c1_layout.addSpacing(8)
        self.btn_open_hypervideo = QPushButton("Open HyperVideo Win  →")
        self.btn_open_hypervideo.setObjectName("PrimaryBtn")
        self.btn_open_hypervideo.setMinimumHeight(40)
        self.btn_open_hypervideo.setCursor(Qt.PointingHandCursor)
        self.btn_open_hypervideo.clicked.connect(lambda: self.app_selected.emit("hypervideo"))
        c1_layout.addWidget(self.btn_open_hypervideo)

        self.card_hypervideo.clicked.connect(lambda: self.app_selected.emit("hypervideo"))
        cards_row.addWidget(self.card_hypervideo)

        # --- Card 2: MP4Auto Processor ---
        self.card_mp4auto = ClickableAppCard()
        self.card_mp4auto.setMinimumWidth(280)
        self.card_mp4auto.setMaximumWidth(400)
        c2_layout = QVBoxLayout(self.card_mp4auto)
        c2_layout.setSpacing(10)

        lbl_c2_tag = QLabel("🎬  CUMULATIVE PREFIX MP4 MERGER")
        lbl_c2_tag.setObjectName("WelcomeCardTag")
        lbl_c2_tag.setStyleSheet("background: transparent; border: none;")
        c2_layout.addWidget(lbl_c2_tag)

        lbl_c2_title = QLabel("MP4Auto Processor")
        lbl_c2_title.setObjectName("WelcomeCardTitle")
        lbl_c2_title.setStyleSheet("background: transparent; border: none;")
        c2_layout.addWidget(lbl_c2_title)

        lbl_c2_desc = QLabel(
            "Automated folder scanner and cumulative cycle merger that combines numbered MP4 "
            "clips into an exact target duration with summed suffix naming.\n\n"
            "• Scan any local or synced Google Drive folder by filename prefix (e.g. SSH)\n"
            "• Cumulative cycles: merges originals + earlier outputs (SSH1+SSH2 → SSH3)\n"
            "• Auto-Keep Latest MP4s retention (1–1000) to prune older clips\n"
            "• Hardware GPU (NVENC/AMF/QSV) & all-core CPU encoding + True-Peak limiter"
        )
        lbl_c2_desc.setObjectName("WelcomeCardDesc")
        lbl_c2_desc.setWordWrap(True)
        lbl_c2_desc.setStyleSheet("background: transparent; border: none;")
        c2_layout.addWidget(lbl_c2_desc, 1)

        c2_layout.addSpacing(8)
        self.btn_open_mp4auto = QPushButton("Open MP4Auto Processor  →")
        self.btn_open_mp4auto.setObjectName("PrimaryBtn")
        self.btn_open_mp4auto.setMinimumHeight(40)
        self.btn_open_mp4auto.setCursor(Qt.PointingHandCursor)
        self.btn_open_mp4auto.clicked.connect(lambda: self.app_selected.emit("mp4auto"))
        c2_layout.addWidget(self.btn_open_mp4auto)

        self.card_mp4auto.clicked.connect(lambda: self.app_selected.emit("mp4auto"))
        cards_row.addWidget(self.card_mp4auto)

        # --- Card 3: HyperBatch Renamer ---
        self.card_renamer = ClickableAppCard()
        self.card_renamer.setMinimumWidth(280)
        self.card_renamer.setMaximumWidth(400)
        c3_layout = QVBoxLayout(self.card_renamer)
        c3_layout.setSpacing(10)

        lbl_c3_tag = QLabel("📝  SAFE BULK FILE RENAMER")
        lbl_c3_tag.setObjectName("WelcomeCardTag")
        lbl_c3_tag.setStyleSheet("background: transparent; border: none;")
        c3_layout.addWidget(lbl_c3_tag)

        lbl_c3_title = QLabel("HyperBatch Renamer")
        lbl_c3_title.setObjectName("WelcomeCardTitle")
        lbl_c3_title.setStyleSheet("background: transparent; border: none;")
        c3_layout.addWidget(lbl_c3_title)

        lbl_c3_desc = QLabel(
            "Safe batch file renaming utility with live table preview, conflict prevention, "
            "and instant multi-level undo support.\n\n"
            "• Sequential numbering (prefix, suffix, start, step, zero-padding 1–20)\n"
            "• Custom Templates ({prefix} {suffix} {number} {name} {ext}) & subfolder scan\n"
            "• Two-phase atomic renaming prevents collisions & handles swap cycles safely\n"
            "• Persistent Undo History across sessions & 1-click CSV preview export"
        )
        lbl_c3_desc.setObjectName("WelcomeCardDesc")
        lbl_c3_desc.setWordWrap(True)
        lbl_c3_desc.setStyleSheet("background: transparent; border: none;")
        c3_layout.addWidget(lbl_c3_desc, 1)

        c3_layout.addSpacing(8)
        self.btn_open_renamer = QPushButton("Open HyperBatch Renamer  →")
        self.btn_open_renamer.setObjectName("PrimaryBtn")
        self.btn_open_renamer.setMinimumHeight(40)
        self.btn_open_renamer.setCursor(Qt.PointingHandCursor)
        self.btn_open_renamer.clicked.connect(lambda: self.app_selected.emit("renamer"))
        c3_layout.addWidget(self.btn_open_renamer)

        self.card_renamer.clicked.connect(lambda: self.app_selected.emit("renamer"))
        cards_row.addWidget(self.card_renamer)

        root.addLayout(cards_row)
        root.addStretch(2)

        # Subtle footer note
        lbl_footer = QLabel(
            "Hyper Set Tools v2.0 • Developed by Chotu TPP • All 3 workspaces share unified database retention & Dark/Light themes."
        )
        lbl_footer.setObjectName("WelcomeHeroSub")
        lbl_footer.setAlignment(Qt.AlignCenter)
        lbl_footer.setStyleSheet("font-size: 12px;")
        root.addWidget(lbl_footer)

    def update_theme_ui(self, theme_name: str) -> None:
        if theme_name.lower() == "light":
            self.btn_theme.setText("🌙 Dark Mode")
        else:
            self.btn_theme.setText("☀️ Light Mode")

    def _open_source_dialog(self) -> None:
        dlg = SourceCodeDialog(parent=self)
        win = self.window()
        if win:
            dlg.setStyleSheet(win.styleSheet())
        dlg.exec()

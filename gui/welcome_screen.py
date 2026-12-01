"""Welcome Screen for Hyper Video Win Suite.
Presents the two selectable workspaces: HyperVideo Win and MP4Auto Processor.
"""

from __future__ import annotations
import os
import sys
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QSizePolicy, QSpacerItem
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap, QCursor

from core.hardware import HardwareManager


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
        hw_text = f"⚡ {best.vendor}: {best.name[:28]}" if best.vendor != "CPU" else f"💻 {best.name}"
        self.lbl_hw = QLabel(hw_text)
        self.lbl_hw.setStyleSheet("font-size: 12px; font-weight: 600; color: #0078D4; padding: 0 8px;")
        top_bar.addWidget(self.lbl_hw)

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
        hero_box.setSpacing(8)
        hero_box.setAlignment(Qt.AlignCenter)

        lbl_hero = QLabel("Choose Your Video Processing Workspace")
        lbl_hero.setObjectName("WelcomeHeroTitle")
        lbl_hero.setAlignment(Qt.AlignCenter)
        hero_box.addWidget(lbl_hero)

        lbl_sub = QLabel(
            "Select an application below based on your workflow. You can switch between tools anytime."
        )
        lbl_sub.setObjectName("WelcomeHeroSub")
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setWordWrap(True)
        hero_box.addWidget(lbl_sub)

        root.addLayout(hero_box)
        root.addSpacing(12)

        # Two Side-by-Side Workspace Cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(24)
        cards_row.setContentsMargins(20, 0, 20, 0)

        # --- Card 1: HyperVideo Win ---
        self.card_hypervideo = ClickableAppCard()
        self.card_hypervideo.setMinimumWidth(360)
        self.card_hypervideo.setMaximumWidth(540)
        c1_layout = QVBoxLayout(self.card_hypervideo)
        c1_layout.setSpacing(12)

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
        self.card_mp4auto.setMinimumWidth(360)
        self.card_mp4auto.setMaximumWidth(540)
        c2_layout = QVBoxLayout(self.card_mp4auto)
        c2_layout.setSpacing(12)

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
            "• Automatic speed calculation to hit target duration (sec, MM:SS, HH:MM:SS)\n"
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

        root.addLayout(cards_row)
        root.addStretch(2)

        # Subtle footer note
        lbl_footer = QLabel(
            "Hyper Set Tools v2.0 • Developed by Chotu TPP • Both workspaces share FFmpeg hardware acceleration & Dark/Light themes."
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

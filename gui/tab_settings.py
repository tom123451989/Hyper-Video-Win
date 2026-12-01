"""Settings & System Diagnostics tab for Hyper Video Win."""

from __future__ import annotations
import os
import sys
import shutil
import json
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QDoubleSpinBox, QLineEdit, QFileDialog, QFrame,
    QMessageBox, QScrollArea, QComboBox
)
from PySide6.QtCore import Qt, Signal

from core.database import JobDatabase
from core.process_utils import find_ffmpeg_binary, open_path
from gui.components import FluentCard

class TabSettings(QWidget):
    settings_saved = Signal()
    theme_changed = Signal(str)

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        scroll_layout = QVBoxLayout(content)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setSpacing(16)

        # 1. Processing & Concurrency Card
        card_concurrency = FluentCard("⚙️ Worker Concurrency & Safety Headroom", "Configure multi-queue execution and disk safeguards")

        conc_row = QHBoxLayout()
        lbl_conc = QLabel("Max Concurrent Jobs:")
        lbl_conc.setStyleSheet("font-weight: 600;")
        self.spin_concurrency = QSpinBox()
        self.spin_concurrency.setRange(1, 8)
        val_conc = int(self.db.get_setting("max_concurrent_jobs", "2") or "2")
        self.spin_concurrency.setValue(val_conc)
        conc_row.addWidget(lbl_conc)
        conc_row.addWidget(self.spin_concurrency)
        conc_row.addStretch()
        card_concurrency.add_layout(conc_row)

        margin_row = QHBoxLayout()
        lbl_margin = QLabel("Disk Safety Margin:")
        lbl_margin.setStyleSheet("font-weight: 600;")
        self.spin_margin = QDoubleSpinBox()
        self.spin_margin.setRange(0.5, 50.0)
        val_margin = float(self.db.get_setting("disk_safety_margin_gb", "2.0") or "2.0")
        self.spin_margin.setValue(val_margin)
        self.spin_margin.setSuffix(" GB")
        margin_row.addWidget(lbl_margin)
        margin_row.addWidget(self.spin_margin)
        margin_row.addStretch()
        card_concurrency.add_layout(margin_row)

        def_out_row = QHBoxLayout()
        lbl_def_out = QLabel("Default Output Folder:")
        lbl_def_out.setStyleSheet("font-weight: 600;")
        self.edit_def_output = QLineEdit(self.db.get_setting("default_output_dir", ""))
        self.edit_def_output.setPlaceholderText("Leave empty to always default to input video folder...")
        btn_browse_def_out = QPushButton("Browse...")
        btn_browse_def_out.clicked.connect(self._browse_def_output)
        def_out_row.addWidget(lbl_def_out)
        def_out_row.addWidget(self.edit_def_output, 1)
        def_out_row.addWidget(btn_browse_def_out)
        card_concurrency.add_layout(def_out_row)

        scroll_layout.addWidget(card_concurrency)

        # 2. Appearance & Theme Card
        card_theme = FluentCard("🎨 Appearance & Theme Palette", "Switch between Windows 11 Fluent Dark and Light modes")
        theme_row = QHBoxLayout()
        lbl_theme = QLabel("Theme Mode:")
        lbl_theme.setStyleSheet("font-weight: 600;")
        self.combo_theme = QComboBox()
        self.combo_theme.addItem("Dark Theme (Default)")
        self.combo_theme.addItem("Light Theme")

        current_saved_theme = (self.db.get_setting("theme", "dark") or "dark").lower()
        if current_saved_theme == "light":
            self.combo_theme.setCurrentIndex(1)
        else:
            self.combo_theme.setCurrentIndex(0)

        self.combo_theme.currentIndexChanged.connect(self._on_theme_combo_changed)

        theme_row.addWidget(lbl_theme)
        theme_row.addWidget(self.combo_theme)
        theme_row.addStretch()
        card_theme.add_layout(theme_row)
        scroll_layout.addWidget(card_theme)

        # 3. FFmpeg Binaries Card
        card_ffmpeg = FluentCard("🎬 FFmpeg & FFprobe Integration", "Verify or specify custom paths to transcoding binaries")

        ff_row = QHBoxLayout()
        self.edit_ffmpeg = QLineEdit(self.db.get_setting("ffmpeg_path", "") or find_ffmpeg_binary("ffmpeg"))
        btn_ff_browse = QPushButton("Browse...")
        btn_ff_browse.clicked.connect(self._browse_ffmpeg)
        ff_row.addWidget(QLabel("FFmpeg:"))
        ff_row.addWidget(self.edit_ffmpeg, 1)
        ff_row.addWidget(btn_ff_browse)
        card_ffmpeg.add_layout(ff_row)

        probe_row = QHBoxLayout()
        self.edit_probe = QLineEdit(self.db.get_setting("ffprobe_path", "") or find_ffmpeg_binary("ffprobe"))
        btn_pr_browse = QPushButton("Browse...")
        btn_pr_browse.clicked.connect(self._browse_ffprobe)
        probe_row.addWidget(QLabel("FFprobe:"))
        probe_row.addWidget(self.edit_probe, 1)
        probe_row.addWidget(btn_pr_browse)
        card_ffmpeg.add_layout(probe_row)

        scroll_layout.addWidget(card_ffmpeg)

        # 3. Database Maintenance Card
        card_db = FluentCard("🗄️ Database & Storage Maintenance", "SQLite job history database management")

        lbl_db_path = QLabel(f"Database File: {self.db.db_path}")
        lbl_db_path.setObjectName("CardSub")
        card_db.add_widget(lbl_db_path)

        db_btn_row = QHBoxLayout()
        btn_open_db = QPushButton("📂 Open DB Directory")
        btn_open_db.clicked.connect(self._open_db_dir)
        db_btn_row.addWidget(btn_open_db)

        btn_export_json = QPushButton("📥 Export History (JSON)")
        btn_export_json.clicked.connect(self._export_history_json)
        db_btn_row.addWidget(btn_export_json)

        btn_vacuum = QPushButton("🧹 Vacuum & Optimize DB")
        btn_vacuum.clicked.connect(self._vacuum_db)
        db_btn_row.addWidget(btn_vacuum)

        db_btn_row.addStretch()
        card_db.add_layout(db_btn_row)

        scroll_layout.addWidget(card_db)

        # 4. System Diagnostics Card
        card_diag = FluentCard("ℹ️ System Runtime Information", "Environment versions and system architecture")
        diag_lines = [
            f"• Suite: Hyper Set Tools v2.0 (by Chotu TPP)",
            f"• Python Runtime: {sys.version.split()[0]} ({sys.platform})",
            f"• Operating System: Windows 11 Fluent UI Shell",
            f"• Database Engine: SQLite 3 (WAL Mode Active)",
        ]
        lbl_diag = QLabel("\n".join(diag_lines))
        lbl_diag.setObjectName("CardSub")
        card_diag.add_widget(lbl_diag)
        scroll_layout.addWidget(card_diag)

        # Save settings button
        btn_save = QPushButton("💾 Save Preferences")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setFixedHeight(34)
        btn_save.clicked.connect(self._save_settings)
        scroll_layout.addWidget(btn_save)

        scroll.setWidget(content)
        layout.addWidget(scroll)

    def _browse_def_output(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Select Default Output Directory", self.edit_def_output.text().strip())
        if p:
            self.edit_def_output.setText(p)

    def _browse_ffmpeg(self) -> None:
        flt = "Executables (*.exe);;All Files (*.*)" if os.name == "nt" else "All Files (*)"
        p, _ = QFileDialog.getOpenFileName(self, "Locate ffmpeg binary", "", flt)
        if p:
            self.edit_ffmpeg.setText(p)

    def _browse_ffprobe(self) -> None:
        flt = "Executables (*.exe);;All Files (*.*)" if os.name == "nt" else "All Files (*)"
        p, _ = QFileDialog.getOpenFileName(self, "Locate ffprobe binary", "", flt)
        if p:
            self.edit_probe.setText(p)

    def _open_db_dir(self) -> None:
        dir_path = os.path.dirname(self.db.db_path)
        if os.path.exists(dir_path):
            open_path(dir_path)

    def _export_history_json(self) -> None:
        save_path, _ = QFileDialog.getSaveFileName(self, "Export Job History", "hyper_video_history.json", "JSON (*.json)")
        if save_path:
            jobs = self.db.get_all_jobs()
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(jobs, f, indent=2)
            QMessageBox.information(self, "Export Successful", f"Saved {len(jobs)} job records to:\n{save_path}")

    def _vacuum_db(self) -> None:
        try:
            conn = self.db.get_connection()
            conn.execute("VACUUM;")
            QMessageBox.information(self, "Optimized", "SQLite database vacuum completed successfully.")
        except Exception as e:
            QMessageBox.warning(self, "Optimization Failed", str(e))

    def _on_theme_combo_changed(self, index: int) -> None:
        theme = "light" if index == 1 else "dark"
        self.db.set_setting("theme", theme)
        self.theme_changed.emit(theme)

    def _save_settings(self) -> None:
        self.db.set_setting("max_concurrent_jobs", str(self.spin_concurrency.value()))
        self.db.set_setting("disk_safety_margin_gb", str(self.spin_margin.value()))
        self.db.set_setting("default_output_dir", self.edit_def_output.text().strip())
        self.db.set_setting("ffmpeg_path", self.edit_ffmpeg.text().strip())
        self.db.set_setting("ffprobe_path", self.edit_probe.text().strip())
        theme = "light" if self.combo_theme.currentIndex() == 1 else "dark"
        self.db.set_setting("theme", theme)
        self.theme_changed.emit(theme)
        QMessageBox.information(self, "Saved", "Preferences have been updated successfully.")
        self.settings_saved.emit()

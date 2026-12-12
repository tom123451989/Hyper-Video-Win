"""HyperBatch Renamer Workspace View for Hyper Set Tools.
Native Windows 11 Fluent UI implementation of safe bulk file renaming,
live preview, conflict detection, two-phase undo, and CSV export.
"""

from __future__ import annotations
import os
import sys
from datetime import datetime
from typing import Optional, List, Dict
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFileDialog, QSpinBox, QComboBox, QCheckBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QMessageBox, QSplitter, QScrollArea, QInputDialog
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap, QColor

from core.database import JobDatabase
from core.renamer_engine import RenamerEngine, RenamePreviewRow
from gui.components import (
    FluentCard, BannerAlert, CollapsibleNavRail, SPACING, get_current_theme,
    create_theme_selector, sync_theme_selector,
)
from gui.theme import is_dark_theme


class RenamerWorkspace(QWidget):
    """Complete Windows 11 Fluent Workspace for HyperBatch Renamer."""
    switch_home_requested = Signal()
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    _media_probe_ready = Signal()

    def __init__(self, db: Optional[JobDatabase] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.folder: str = ""
        self.files: List[str] = []
        self.preview_rows: List[RenamePreviewRow] = []
        self.history = RenamerEngine.load_history(self.db)
        self.presets: List[Dict] = RenamerEngine.load_presets(self.db)
        self._media_meta_cache: Dict[str, Dict[str, str]] = {}
        self._probing_media = False
        self._media_probe_ready.connect(self.refresh_preview)

        self._build_ui()
        self._load_saved_settings()
        self._update_mode_ui()
        self._update_history_badge()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Collapsible Left Navigation Rail
        self.nav_rail = CollapsibleNavRail(
            expanded_width=SPACING["rail_expanded"],
            collapsed_width=SPACING["rail_collapsed"],
            parent=self,
        )
        sidebar = self.nav_rail
        s_layout = QVBoxLayout(sidebar)
        s_layout.setContentsMargins(SPACING["sm"], SPACING["md"], SPACING["sm"], SPACING["md"])
        s_layout.setSpacing(SPACING["xs"])

        self.btn_home = QPushButton("🏠  Switch App / Home")
        self.btn_home.setObjectName("HomeSwitchBtn")
        self.btn_home.setCursor(Qt.PointingHandCursor)
        self.btn_home.setToolTip("Return to Welcome Screen to choose an application")
        self.btn_home.clicked.connect(self.switch_home_requested.emit)
        s_layout.addWidget(self.btn_home)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(12, 6, 12, 4)
        brand_row.setSpacing(10)

        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "resources",
            "icon.png",
        )
        if hasattr(sys, "_MEIPASS"):
            icon_path = os.path.join(sys._MEIPASS, "resources", "icon.png")

        if os.path.exists(icon_path):
            lbl_icon = QLabel()
            pix = QPixmap(icon_path).scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl_icon.setPixmap(pix)
            brand_row.addWidget(lbl_icon)

        lbl_brand = QLabel("HyperBatch")
        lbl_brand.setObjectName("SidebarTitle")
        brand_row.addWidget(lbl_brand, 1)
        s_layout.addLayout(brand_row)

        lbl_sub = QLabel("Safe Bulk Renamer & Undo")
        lbl_sub.setObjectName("SidebarSub")
        s_layout.addWidget(lbl_sub)

        btn_active_nav = QPushButton("📝  Rename & Preview")
        btn_active_nav.setObjectName("NavBtn")
        btn_active_nav.setCheckable(True)
        btn_active_nav.setChecked(True)
        s_layout.addWidget(btn_active_nav)

        s_layout.addStretch()

        self.lbl_undo_count = QLabel("↩️ Undo History: 0 batch(es)")
        self.lbl_undo_count.setStyleSheet("color: #60CDFF; font-size: 11px; padding: 4px 12px; font-weight: 600;")
        s_layout.addWidget(self.lbl_undo_count)

        self.btn_about = QPushButton("ℹ️  About & Docs")
        self.btn_about.setObjectName("ThemeToggleBtn")
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.clicked.connect(self.about_requested.emit)
        s_layout.addWidget(self.btn_about)

        self.combo_theme = create_theme_selector(self.theme_selected.emit)
        s_layout.addWidget(self.combo_theme)

        self.btn_theme_toggle = QPushButton("☀️ Light Mode")
        self.btn_theme_toggle.setObjectName("ThemeToggleBtn")
        self.btn_theme_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_theme_toggle.clicked.connect(self.theme_toggle_requested.emit)
        s_layout.addWidget(self.btn_theme_toggle)

        lbl_version = QLabel("v2.4 • Hyper Set Tools • By Chotu TPP")
        lbl_version.setStyleSheet("color: #666666; font-size: 10px; padding-left: 12px; padding-bottom: 4px; padding-top: 6px;")
        s_layout.addWidget(lbl_version)

        self.nav_rail.auto_register_widgets()
        root.addWidget(sidebar)

        # 2. Main Content Container
        right_container = QWidget()
        r_layout = QVBoxLayout(right_container)
        r_layout.setContentsMargins(20, 16, 20, 18)
        r_layout.setSpacing(12)

        self.banner_area = QVBoxLayout()
        self.banner_area.setSpacing(8)
        r_layout.addLayout(self.banner_area)

        # Top Source Folder / Files Card
        card_src = FluentCard(
            "📝 HyperBatch Renamer — Source Files & Folder",
            "Bulk rename files safely with live preview, collision detection, and two-phase undo."
        )
        src_row = QHBoxLayout()
        src_row.setSpacing(8)

        self.folder_edit = QLineEdit()
        self.folder_edit.setReadOnly(True)
        self.folder_edit.setPlaceholderText("No folder selected — click Choose Folder... or Add Files...")

        self.btn_choose_folder = QPushButton("📂 Choose Folder...")
        self.btn_choose_folder.setCursor(Qt.PointingHandCursor)
        self.btn_choose_folder.clicked.connect(self.choose_folder)

        self.btn_add_files = QPushButton("📄 Add Files...")
        self.btn_add_files.setCursor(Qt.PointingHandCursor)
        self.btn_add_files.clicked.connect(self.add_files)

        self.btn_clear = QPushButton("🗑️ Clear")
        self.btn_clear.setCursor(Qt.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_files)

        src_row.addWidget(self.folder_edit, 1)
        src_row.addWidget(self.btn_choose_folder)
        src_row.addWidget(self.btn_add_files)
        src_row.addWidget(self.btn_clear)
        card_src.add_layout(src_row)

        self.chk_subfolders = QCheckBox("Include subfolders when scanning folder")
        self.chk_subfolders.toggled.connect(self._on_subfolders_toggled)
        card_src.add_widget(self.chk_subfolders)

        r_layout.addWidget(card_src)

        # Split Workspace: Settings (Left) & Live Preview Table (Right)
        splitter = QSplitter(Qt.Horizontal)

        # Left Panel: Rename Settings
        card_settings = FluentCard("⚙️ Rename Settings", "Configure naming pattern & order")
        card_settings.setMinimumWidth(310)
        card_settings.setMaximumWidth(400)

        lbl_mode = QLabel("Naming Mode:")
        lbl_mode.setStyleSheet("font-weight: 600;")
        self.combo_mode = QComboBox()
        self.combo_mode.addItems(RenamerEngine.MODES)
        self.combo_mode.currentTextChanged.connect(self._update_mode_ui)
        card_settings.add_widget(lbl_mode)
        card_settings.add_widget(self.combo_mode)

        lbl_pref = QLabel("Prefix:")
        lbl_pref.setStyleSheet("font-weight: 600;")
        self.edit_prefix = QLineEdit("Updated_New_Basic_")
        self.edit_prefix.textChanged.connect(self.refresh_preview)
        card_settings.add_widget(lbl_pref)
        card_settings.add_widget(self.edit_prefix)

        lbl_suff = QLabel("Suffix:")
        lbl_suff.setStyleSheet("font-weight: 600;")
        self.edit_suffix = QLineEdit("")
        self.edit_suffix.textChanged.connect(self.refresh_preview)
        card_settings.add_widget(lbl_suff)
        card_settings.add_widget(self.edit_suffix)

        # Sequential options container
        self.seq_widget = QWidget()
        seq_l = QVBoxLayout(self.seq_widget)
        seq_l.setContentsMargins(0, 4, 0, 0)
        seq_l.setSpacing(6)

        num_row = QHBoxLayout()
        num_row.setSpacing(8)

        s_col = QVBoxLayout()
        s_col.addWidget(QLabel("Start Number:"))
        self.spin_start = QSpinBox()
        self.spin_start.setRange(-1000000, 1000000000)
        self.spin_start.setValue(1)
        self.spin_start.valueChanged.connect(self.refresh_preview)
        s_col.addWidget(self.spin_start)
        num_row.addLayout(s_col)

        st_col = QVBoxLayout()
        st_col.addWidget(QLabel("Step:"))
        self.spin_step = QSpinBox()
        self.spin_step.setRange(-1000000, 1000000)
        self.spin_step.setValue(1)
        self.spin_step.valueChanged.connect(self.refresh_preview)
        st_col.addWidget(self.spin_step)
        num_row.addLayout(st_col)

        dg_col = QVBoxLayout()
        dg_col.addWidget(QLabel("Digits:"))
        self.spin_digits = QSpinBox()
        self.spin_digits.setRange(1, 20)
        self.spin_digits.setValue(4)
        self.spin_digits.valueChanged.connect(self.refresh_preview)
        dg_col.addWidget(self.spin_digits)
        num_row.addLayout(dg_col)

        seq_l.addLayout(num_row)
        card_settings.add_widget(self.seq_widget)

        # Custom Template container
        self.template_widget = QWidget()
        tpl_l = QVBoxLayout(self.template_widget)
        tpl_l.setContentsMargins(0, 4, 0, 0)
        tpl_l.setSpacing(4)

        lbl_tpl = QLabel("Template:")
        lbl_tpl.setStyleSheet("font-weight: 600;")
        self.edit_template = QLineEdit("{prefix}{number}")
        self.edit_template.textChanged.connect(self.refresh_preview)
        lbl_tokens = QLabel("Tokens: {prefix} {suffix} {number} {name} {ext} {date} {parent} {duration_s} {resolution} {fps}")
        lbl_tokens.setObjectName("CardSub")
        lbl_tokens.setWordWrap(True)

        tpl_l.addWidget(lbl_tpl)
        tpl_l.addWidget(self.edit_template)
        tpl_l.addWidget(lbl_tokens)
        card_settings.add_widget(self.template_widget)

        # Regex & Case Transform
        lbl_rx = QLabel("Regex Find / Replace (Optional):")
        lbl_rx.setStyleSheet("font-weight: 600;")
        rx_row = QHBoxLayout()
        rx_row.setSpacing(6)
        self.edit_regex_find = QLineEdit("")
        self.edit_regex_find.setPlaceholderText(r"Regex find (e.g. (\d+)_(.+))")
        self.edit_regex_find.textChanged.connect(self.refresh_preview)
        self.edit_regex_replace = QLineEdit("")
        self.edit_regex_replace.setPlaceholderText(r"Replace (\2_\1)")
        self.edit_regex_replace.textChanged.connect(self.refresh_preview)
        rx_row.addWidget(self.edit_regex_find, 1)
        rx_row.addWidget(self.edit_regex_replace, 1)
        card_settings.add_widget(lbl_rx)
        card_settings.add_layout(rx_row)

        lbl_case = QLabel("Case Transform:")
        lbl_case.setStyleSheet("font-weight: 600;")
        self.combo_case = QComboBox()
        self.combo_case.addItems(RenamerEngine.CASE_MODES)
        self.combo_case.currentTextChanged.connect(self.refresh_preview)
        card_settings.add_widget(lbl_case)
        card_settings.add_widget(self.combo_case)

        lbl_sort = QLabel("Sort Files By:")
        lbl_sort.setStyleSheet("font-weight: 600;")
        self.combo_sort = QComboBox()
        self.combo_sort.addItems(RenamerEngine.SORT_MODES)
        self.combo_sort.currentTextChanged.connect(self.refresh_preview)
        card_settings.add_widget(lbl_sort)
        card_settings.add_widget(self.combo_sort)

        # Saved Presets Row
        pr_row = QHBoxLayout()
        self.combo_ren_presets = QComboBox()
        self.combo_ren_presets.currentIndexChanged.connect(self._on_preset_selected)
        btn_save_pr = QPushButton("💾 Save")
        btn_save_pr.clicked.connect(self._save_preset_dialog)
        btn_del_pr = QPushButton("🗑️")
        btn_del_pr.setFixedWidth(34)
        btn_del_pr.clicked.connect(self._delete_selected_preset)
        pr_row.addWidget(self.combo_ren_presets, 1)
        pr_row.addWidget(btn_save_pr)
        pr_row.addWidget(btn_del_pr)
        card_settings.add_layout(pr_row)
        self._refresh_presets_combo()

        # Action Buttons
        card_settings._layout.addSpacing(6)

        self.btn_preview = QPushButton("🔄  Generate Preview")
        self.btn_preview.setCursor(Qt.PointingHandCursor)
        self.btn_preview.clicked.connect(self.refresh_preview)
        card_settings.add_widget(self.btn_preview)

        self.btn_rename = QPushButton("✅  RENAME FILES")
        self.btn_rename.setObjectName("PrimaryBtn")
        self.btn_rename.setMinimumHeight(36)
        self.btn_rename.setCursor(Qt.PointingHandCursor)
        self.btn_rename.clicked.connect(self.apply_rename)
        card_settings.add_widget(self.btn_rename)

        self.btn_undo = QPushButton("↩️  Undo Last Rename")
        self.btn_undo.setCursor(Qt.PointingHandCursor)
        self.btn_undo.clicked.connect(self.undo_last)
        card_settings.add_widget(self.btn_undo)

        self.btn_export = QPushButton("📊  Export Preview CSV")
        self.btn_export.setCursor(Qt.PointingHandCursor)
        self.btn_export.clicked.connect(self.export_csv)
        card_settings.add_widget(self.btn_export)

        card_settings._layout.addStretch()
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.NoFrame)
        settings_scroll.setMinimumWidth(330)
        settings_scroll.setMaximumWidth(420)
        settings_scroll.setWidget(card_settings)
        splitter.addWidget(settings_scroll)

        # Right Panel: Preview Table Card
        card_preview = FluentCard("👀 Live Rename Preview", "Verify new filenames & conflict status before applying")
        self.table_preview = QTableWidget(0, 3)
        self.table_preview.setHorizontalHeaderLabels(["Current Filename", "New Filename", "Status"])
        self.table_preview.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_preview.setSelectionBehavior(QTableWidget.SelectRows)
        hdr = self.table_preview.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        card_preview.add_widget(self.table_preview, )

        self.lbl_status = QLabel("Select a folder or files to begin.")
        self.lbl_status.setObjectName("CardSub")
        card_preview.add_widget(self.lbl_status)

        splitter.addWidget(card_preview)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        r_layout.addWidget(splitter, 1)
        root.addWidget(right_container, 1)

    def _update_mode_ui(self) -> None:
        is_seq = (self.combo_mode.currentText() == "Sequential")
        self.seq_widget.setVisible(True)  # Number params apply to {number} in template too
        self.template_widget.setVisible(not is_seq)
        self.refresh_preview()

    def _update_history_badge(self) -> None:
        self.lbl_undo_count.setText(f"↩️ Undo History: {len(self.history)} batch(es)")
        self.btn_undo.setEnabled(len(self.history) > 0)

    def update_theme_ui(self, theme_name: str) -> None:
        key = (theme_name or "dark").lower()
        if hasattr(self, "combo_theme"):
            sync_theme_selector(self.combo_theme, key)
        is_light = key in ("light", "neumorphism")
        if hasattr(self, "nav_rail"):
            self.nav_rail.sync_theme_button(self.btn_theme_toggle, is_light)
        else:
            self.btn_theme_toggle.setText("🌙 Dark Mode" if is_light else "☀️ Light Mode")
        self.refresh_preview()

    def _load_saved_settings(self) -> None:
        if not self.db:
            return
        try:
            mode = self.db.get_setting("renamer_mode", "")
            if mode in RenamerEngine.MODES:
                self.combo_mode.setCurrentText(mode)
            pref = self.db.get_setting("renamer_prefix", "")
            if pref != "":
                self.edit_prefix.setText(pref)
            suff = self.db.get_setting("renamer_suffix", "")
            if suff != "":
                self.edit_suffix.setText(suff)
            start = self.db.get_setting("renamer_start", "")
            if start:
                self.spin_start.setValue(int(start))
            step = self.db.get_setting("renamer_step", "")
            if step:
                self.spin_step.setValue(int(step))
            digits = self.db.get_setting("renamer_digits", "")
            if digits:
                self.spin_digits.setValue(int(digits))
            tpl = self.db.get_setting("renamer_template", "")
            if tpl:
                self.edit_template.setText(tpl)
            sort = self.db.get_setting("renamer_sort", "")
            if sort in RenamerEngine.SORT_MODES:
                self.combo_sort.setCurrentText(sort)
            sub = self.db.get_setting("renamer_subfolders", "0")
            self.chk_subfolders.setChecked(sub == "1")
            rx_f = self.db.get_setting("renamer_regex_find", "")
            self.edit_regex_find.setText(rx_f)
            rx_r = self.db.get_setting("renamer_regex_replace", "")
            self.edit_regex_replace.setText(rx_r)
            c_mode = self.db.get_setting("renamer_case_mode", "Preserve")
            if c_mode in RenamerEngine.CASE_MODES:
                self.combo_case.setCurrentText(c_mode)
            self.presets = RenamerEngine.load_presets(self.db)
            self._refresh_presets_combo()
            folder = self.db.get_setting("renamer_folder", "")
            if folder and os.path.isdir(folder):
                self.folder = folder
                self.folder_edit.setText(folder)
                self.reload_folder()
        except Exception:
            pass

    def reload_from_db(self) -> None:
        self.history = RenamerEngine.load_history(self.db)
        self._update_history_badge()
        self._load_saved_settings()

    def _save_settings(self) -> None:
        if not self.db:
            return
        try:
            self.db.set_setting("renamer_folder", self.folder)
            self.db.set_setting("renamer_mode", self.combo_mode.currentText())
            self.db.set_setting("renamer_prefix", self.edit_prefix.text())
            self.db.set_setting("renamer_suffix", self.edit_suffix.text())
            self.db.set_setting("renamer_start", str(self.spin_start.value()))
            self.db.set_setting("renamer_step", str(self.spin_step.value()))
            self.db.set_setting("renamer_digits", str(self.spin_digits.value()))
            self.db.set_setting("renamer_template", self.edit_template.text())
            self.db.set_setting("renamer_sort", self.combo_sort.currentText())
            self.db.set_setting("renamer_subfolders", "1" if self.chk_subfolders.isChecked() else "0")
            self.db.set_setting("renamer_regex_find", self.edit_regex_find.text())
            self.db.set_setting("renamer_regex_replace", self.edit_regex_replace.text())
            self.db.set_setting("renamer_case_mode", self.combo_case.currentText())
        except Exception:
            pass

    def _refresh_presets_combo(self) -> None:
        self.combo_ren_presets.blockSignals(True)
        self.combo_ren_presets.clear()
        self.combo_ren_presets.addItem("-- Rename Presets --", -1)
        for idx, p in enumerate(self.presets):
            self.combo_ren_presets.addItem(str(p.get("name", f"Preset {idx + 1}")), idx)
        self.combo_ren_presets.blockSignals(False)

    def _on_preset_selected(self, combo_idx: int) -> None:
        pidx = self.combo_ren_presets.itemData(combo_idx)
        if pidx is None or int(pidx) < 0 or int(pidx) >= len(self.presets):
            return
        p = self.presets[int(pidx)]
        if p.get("mode") in RenamerEngine.MODES:
            self.combo_mode.setCurrentText(p["mode"])
        if "prefix" in p:
            self.edit_prefix.setText(str(p["prefix"]))
        if "suffix" in p:
            self.edit_suffix.setText(str(p["suffix"]))
        if "template" in p:
            self.edit_template.setText(str(p["template"]))
        if "regex_pattern" in p:
            self.edit_regex_find.setText(str(p["regex_pattern"]))
        if "regex_replace" in p:
            self.edit_regex_replace.setText(str(p["regex_replace"]))
        if p.get("case_mode") in RenamerEngine.CASE_MODES:
            self.combo_case.setCurrentText(p["case_mode"])
        self.refresh_preview()

    def _save_preset_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Rename Preset", "Preset name:")
        if not ok or not name.strip():
            return
        self.presets.append({
            "name": name.strip(),
            "mode": self.combo_mode.currentText(),
            "prefix": self.edit_prefix.text(),
            "suffix": self.edit_suffix.text(),
            "template": self.edit_template.text(),
            "regex_pattern": self.edit_regex_find.text(),
            "regex_replace": self.edit_regex_replace.text(),
            "case_mode": self.combo_case.currentText(),
        })
        RenamerEngine.save_presets(self.presets, self.db)
        self._refresh_presets_combo()

    def _delete_selected_preset(self) -> None:
        pidx = self.combo_ren_presets.currentData()
        if pidx is not None and 0 <= int(pidx) < len(self.presets):
            self.presets.pop(int(pidx))
            RenamerEngine.save_presets(self.presets, self.db)
            self._refresh_presets_combo()

    def _on_subfolders_toggled(self) -> None:
        self._save_settings()
        self.reload_folder()

    def choose_folder(self) -> None:
        start_dir = self.folder if (self.folder and os.path.isdir(self.folder)) else os.path.expanduser("~")
        path = QFileDialog.getExistingDirectory(self, "Choose folder containing files", start_dir)
        if path:
            self.folder = path
            self.folder_edit.setText(path)
            self._save_settings()
            self.reload_folder()

    def reload_folder(self) -> None:
        if not self.folder or not os.path.isdir(self.folder):
            return
        self.files = RenamerEngine.collect_files(self.folder, self.chk_subfolders.isChecked())
        self.refresh_preview()

    def add_files(self) -> None:
        selected, _ = QFileDialog.getOpenFileNames(self, "Select files to rename")
        if selected:
            self.files = list(dict.fromkeys(self.files + list(selected)))
            if not self.folder:
                self.folder = os.path.dirname(selected[0])
                self.folder_edit.setText(f"Selected files (base folder: {self.folder})")
            self.refresh_preview()

    def clear_files(self) -> None:
        self.files = []
        self.preview_rows = []
        self.table_preview.setRowCount(0)
        self.lbl_status.setText("File list cleared.")

    def refresh_preview(self) -> None:
        if not hasattr(self, "table_preview"):
            return
        self.table_preview.setRowCount(0)
        self.preview_rows = []
        if not self.files:
            self.lbl_status.setText("Select a folder or files to begin.")
            return

        tpl = self.edit_template.text()
        needs_media = any(tok in tpl for tok in ("{duration_s}", "{resolution}", "{fps}"))
        if needs_media and not self._probing_media:
            missing = [f for f in self.files if f not in self._media_meta_cache]
            if missing:
                import threading
                self._probing_media = True

                def _probe_bg():
                    try:
                        for fp in missing:
                            self._media_meta_cache[fp] = RenamerEngine.probe_media_tokens(fp)
                    finally:
                        self._probing_media = False
                        self._media_probe_ready.emit()

                threading.Thread(target=_probe_bg, daemon=True).start()

        try:
            self.preview_rows = RenamerEngine.build_preview(
                files=self.files,
                mode=self.combo_mode.currentText(),
                prefix=self.edit_prefix.text(),
                suffix=self.edit_suffix.text(),
                start_num=self.spin_start.value(),
                step_num=self.spin_step.value(),
                digits=self.spin_digits.value(),
                template=tpl,
                sort_mode=self.combo_sort.currentText(),
                regex_pattern=self.edit_regex_find.text(),
                regex_replace=self.edit_regex_replace.text(),
                case_mode=self.combo_case.currentText(),
                media_meta_by_path=self._media_meta_cache,
            )
            is_dark = is_dark_theme(get_current_theme())
            self.table_preview.setRowCount(len(self.preview_rows))

            planned = 0
            conflicts = 0
            for idx, row in enumerate(self.preview_rows):
                self.table_preview.setItem(idx, 0, QTableWidgetItem(row.old_name))
                self.table_preview.setItem(idx, 1, QTableWidgetItem(row.new_name))

                st_item = QTableWidgetItem(row.status)
                st_item.setTextAlignment(Qt.AlignCenter)
                if row.status == "CONFLICT":
                    conflicts += 1
                    st_item.setForeground(QColor("#FF6B6B" if is_dark else "#B71C1C"))
                elif row.status == "Ready":
                    planned += 1
                    st_item.setForeground(QColor("#6CCB5F" if is_dark else "#107C41"))
                else:
                    st_item.setForeground(QColor("#888888" if is_dark else "#666666"))
                self.table_preview.setItem(idx, 2, st_item)

            msg = f"{len(self.preview_rows)} file(s) • {planned} planned rename(s)"
            if conflicts:
                msg += f" • ⚠️ {conflicts} conflict(s)"
            self.lbl_status.setStyleSheet("")
            self.lbl_status.setText(msg)
        except Exception as exc:
            err_col = "#FF6B6B" if is_dark_theme(get_current_theme()) else "#D13438"
            self.lbl_status.setStyleSheet(f"color: {err_col}; font-weight: 700;")
            self.lbl_status.setText(f"Settings error: {exc}")

    def apply_rename(self) -> None:
        if not self.preview_rows:
            QMessageBox.information(self, "Nothing to rename", "Select files and generate a preview first.")
            return
        if any(r.status == "CONFLICT" for r in self.preview_rows):
            QMessageBox.critical(self, "Name Collision Detected", "One or more files have status CONFLICT. Adjust naming settings before renaming.")
            return

        plans = [(r.old_path, r.new_path) for r in self.preview_rows if r.status == "Ready"]
        if not plans:
            QMessageBox.information(self, "Nothing to rename", "All filenames are already as requested.")
            return

        preview_txt = "\n".join(
            f"{os.path.basename(a)}  →  {os.path.basename(b)}" for a, b in plans[:8]
        )
        if len(plans) > 8:
            preview_txt += f"\n…and {len(plans) - 8} more"

        reply = QMessageBox.question(
            self,
            "Confirm Bulk Rename",
            f"Rename {len(plans)} file(s)?\n\n{preview_txt}\n\nThis action can be undone from this app.",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        try:
            self._save_settings()
            completed = RenamerEngine.execute_rename(plans)
            record = {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "pairs": completed,
            }
            self.history.append(record)
            RenamerEngine.save_history(self.history, self.db)
            self._update_history_badge()

            mapping = dict(completed)
            self.files = [mapping.get(p, p) for p in self.files]
            self.refresh_preview()

            banner = BannerAlert(
                title="Bulk Rename Completed!",
                message=f"Successfully renamed {len(completed)} file(s). Click 'Undo Last Rename' anytime to restore original names.",
                level="info",
            )
            self.banner_area.addWidget(banner)
        except Exception as exc:
            QMessageBox.critical(self, "Rename Failed", str(exc))
            self.reload_folder()

    def undo_last(self) -> None:
        if not self.history:
            QMessageBox.information(self, "Undo", "No rename history is available.")
            return

        record = self.history[-1]
        pairs = record["pairs"]
        reply = QMessageBox.question(
            self,
            "Undo Last Rename",
            f"Restore original names for {len(pairs)} file(s)?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        try:
            RenamerEngine.execute_undo(pairs)
            self.history.pop()
            RenamerEngine.save_history(self.history, self.db)
            self._update_history_badge()

            rev_map = {new: old for old, new in pairs}
            self.files = [rev_map.get(p, p) for p in self.files]
            if self.folder and os.path.isdir(self.folder):
                self.reload_folder()
            else:
                self.refresh_preview()

            banner = BannerAlert(
                title="Undo Completed!",
                message=f"Restored original filenames for {len(pairs)} file(s).",
                level="info",
            )
            self.banner_area.addWidget(banner)
        except Exception as exc:
            QMessageBox.critical(self, "Undo Failed", str(exc))
            self.reload_folder()

    def export_csv(self) -> None:
        if not self.preview_rows:
            QMessageBox.information(self, "Export", "Generate a preview first.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save preview as CSV", "rename_preview.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            RenamerEngine.export_csv(self.preview_rows, path)
            QMessageBox.information(self, "Export Successful", f"Preview exported to:\n{path}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

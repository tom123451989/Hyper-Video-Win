"""HyperBatch Renamer Workspace View for Hyper Set Tools.
Native Windows 11 Fluent UI implementation of safe bulk file renaming,
live preview, conflict detection, two-phase undo, and CSV export.
"""

from __future__ import annotations
import json
import os
import re
from typing import Optional, List, Dict, Any
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFileDialog, QSpinBox, QComboBox, QCheckBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QMessageBox, QSplitter, QScrollArea, QInputDialog, QDialog,
    QListWidget, QListWidgetItem
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from core.database import JobDatabase
from core.renamer_engine import RenamerEngine, RenamePreviewRow
from gui.components import FluentCard, BannerAlert, get_current_theme
from gui.theme import is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets


class RollbackTimelineDialog(QDialog):
    """Multi-batch SQLite rollback timeline inspector for HyperBatch Renamer."""

    def __init__(self, workspace: "RenamerWorkspace", parent: Optional[QWidget] = None):
        super().__init__(parent or workspace)
        self._ws = workspace
        self.setWindowTitle("Multi-Batch Rollback Timeline")
        self.resize(740, 420)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)

        lbl = QLabel("Select any active batch below to atomically roll back only that batch's renames:")
        lbl.setObjectName("CardSub")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Timestamp", "Batch", "Files", "Status"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_rollback_sel = QPushButton("↩️ Rollback Selected Batch")
        self.btn_rollback_sel.setObjectName("PrimaryBtn")
        self.btn_rollback_sel.clicked.connect(self._on_rollback_selected)
        btn_row.addWidget(self.btn_rollback_sel)
        btn_row.addStretch()
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        self._row_ids: List[str] = []
        self.refresh_rows()

    def refresh_rows(self) -> None:
        self._ws.history = RenamerEngine.load_history(self._ws.db)
        items = list(reversed(self._ws.history))
        self._row_ids = []
        self.table.setRowCount(len(items))
        for r_idx, entry in enumerate(items):
            bid = str(entry.get("id") or entry.get("batch_id") or "")
            self._row_ids.append(bid)
            ts = str(entry.get("timestamp") or "")
            pairs = entry.get("pairs") or []
            label = str(entry.get("label") or f"Batch ({len(pairs)} file(s))")
            rolled = bool(entry.get("rolled_back"))
            status = f"Rolled back ({entry.get('rolled_back_at', '')})" if rolled else ("Active" if bid else "Legacy")

            self.table.setItem(r_idx, 0, QTableWidgetItem(ts))
            self.table.setItem(r_idx, 1, QTableWidgetItem(label))
            cnt_item = QTableWidgetItem(str(len(pairs)))
            cnt_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r_idx, 2, cnt_item)
            st_item = QTableWidgetItem(status)
            st_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r_idx, 3, st_item)

    def _on_rollback_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._row_ids):
            QMessageBox.information(self, "Rollback", "Select an active batch first.")
            return
        bid = self._row_ids[row]
        if not bid:
            QMessageBox.information(self, "Legacy Batch", "Use 'Undo Last Rename' for legacy batches without IDs.")
            return
        try:
            entry = RenamerEngine.undo_batch_by_id(bid, db=self._ws.db)
            self._ws.history = RenamerEngine.load_history(self._ws.db)
            self._ws._update_history_badge()
            rev_map = {new: old for old, new in entry.get("pairs", [])}
            self._ws.files = [rev_map.get(p, p) for p in self._ws.files]
            if self._ws.folder and os.path.isdir(self._ws.folder):
                self._ws.reload_folder()
            else:
                self._ws.refresh_preview()
            self.refresh_rows()
        except Exception as exc:
            QMessageBox.critical(self, "Rollback Failed", str(exc))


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
        self.rule_chain: List[Dict[str, Any]] = []
        self._media_meta_cache: Dict[str, Dict[str, str]] = {}
        self._probing_media = False
        self._probe_thread = None
        self._disposed = False
        self._media_probe_ready.connect(self.refresh_preview)

        self._build_ui()
        self._load_saved_settings()
        self._update_mode_ui()
        self._update_history_badge()

    def _build_ui(self) -> None:
        r_layout = QVBoxLayout(self)
        r_layout.setContentsMargins(20, 14, 20, 16)
        r_layout.setSpacing(10)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=self.switch_home_requested.emit,
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        # Compact single-row header strip (replaces 240px CollapsibleNavRail)
        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        hdr_row.setSpacing(10)
        lbl_brand = QLabel("📝 HyperBatch Renamer — Safe Bulk Renamer & Two-Phase Undo")
        lbl_brand.setStyleSheet("font-size: 14px; font-weight: 800;")
        hdr_row.addWidget(lbl_brand, 1)

        self.lbl_undo_count = QLabel("↩️ Undo History: 0 batch(es)")
        self.lbl_undo_count.setStyleSheet("color: #60CDFF; font-size: 11px; font-weight: 600;")
        hdr_row.addWidget(self.lbl_undo_count)
        self.btn_timeline = QPushButton("🕒 Rollback Timeline")
        self.btn_timeline.setCursor(Qt.PointingHandCursor)
        self.btn_timeline.clicked.connect(self._open_rollback_timeline)
        hdr_row.addWidget(self.btn_timeline)
        r_layout.addLayout(hdr_row)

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
        lbl_tokens = QLabel("Tokens: {prefix} {suffix} {number} {name} {ext} {date} {parent} {width} {height} {duration} {duration_s} {resolution} {fps}")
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
        self.lbl_regex_status = QLabel("Regex: inactive")
        self.lbl_regex_status.setObjectName("CardSub")
        card_settings.add_widget(lbl_rx)
        card_settings.add_layout(rx_row)
        card_settings.add_widget(self.lbl_regex_status)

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

        # Rule Preset Chaining Builder
        self.chk_use_chain = QCheckBox("🔗 Enable Rule Preset Chaining")
        self.chk_use_chain.toggled.connect(lambda _c: self.refresh_preview())
        card_settings.add_widget(self.chk_use_chain)

        self.list_rule_chain = QListWidget()
        self.list_rule_chain.setMaximumHeight(92)
        card_settings.add_widget(self.list_rule_chain)

        chain_btns = QHBoxLayout()
        chain_btns.setSpacing(4)
        self.btn_chain_add_current = QPushButton("+ Step")
        self.btn_chain_add_current.setToolTip("Append current naming/regex/case rule as a chain step")
        self.btn_chain_add_current.clicked.connect(self._add_current_rule_to_chain)
        self.btn_chain_up = QPushButton("↑")
        self.btn_chain_up.setFixedWidth(28)
        self.btn_chain_up.clicked.connect(lambda: self._move_chain_step(-1))
        self.btn_chain_down = QPushButton("↓")
        self.btn_chain_down.setFixedWidth(28)
        self.btn_chain_down.clicked.connect(lambda: self._move_chain_step(1))
        self.btn_chain_remove = QPushButton("✕")
        self.btn_chain_remove.setFixedWidth(28)
        self.btn_chain_remove.clicked.connect(self._remove_selected_chain_step)
        self.btn_chain_clear = QPushButton("Clear")
        self.btn_chain_clear.clicked.connect(self._clear_rule_chain)
        for b in (self.btn_chain_add_current, self.btn_chain_up, self.btn_chain_down, self.btn_chain_remove, self.btn_chain_clear):
            chain_btns.addWidget(b)
        card_settings.add_layout(chain_btns)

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

    def _update_mode_ui(self) -> None:
        is_seq = (self.combo_mode.currentText() == "Sequential")
        self.seq_widget.setVisible(True)  # Number params apply to {number} in template too
        self.template_widget.setVisible(not is_seq)
        self.refresh_preview()

    def _active_history_batches(self) -> List[Dict[str, Any]]:
        return [b for b in self.history if isinstance(b, dict) and not b.get("rolled_back")]

    def _update_history_badge(self) -> None:
        active_cnt = len(self._active_history_batches())
        self.lbl_undo_count.setText(f"↩️ Undo History: {active_cnt} batch(es)")
        self.btn_undo.setEnabled(active_cnt > 0)
        if hasattr(self, "btn_timeline"):
            self.btn_timeline.setText(f"🕒 Rollback Timeline ({len(self.history)})")

    def create_rollback_timeline_dialog(self) -> RollbackTimelineDialog:
        dlg = RollbackTimelineDialog(self, parent=self)
        win = self.window()
        if win is not None and win.styleSheet():
            dlg.setStyleSheet(win.styleSheet())
        return dlg

    def _open_rollback_timeline(self) -> None:
        dlg = self.create_rollback_timeline_dialog()
        dlg.exec()

    def set_rule_chain(self, chain: List[Dict[str, Any]], enabled: Optional[bool] = None) -> None:
        self.rule_chain = [dict(r) for r in chain if isinstance(r, dict)]
        if enabled is not None and hasattr(self, "chk_use_chain"):
            self.chk_use_chain.blockSignals(True)
            self.chk_use_chain.setChecked(bool(enabled))
            self.chk_use_chain.blockSignals(False)
        self._refresh_rule_chain_list()
        self.refresh_preview()

    def _refresh_rule_chain_list(self) -> None:
        if not hasattr(self, "list_rule_chain"):
            return
        self.list_rule_chain.clear()
        for idx, step in enumerate(self.rule_chain):
            desc = step.get("name") or step.get("template") or step.get("regex_pattern") or step.get("case_mode") or "Rule"
            if step.get("regex_pattern"):
                desc = f"rx:{step['regex_pattern']}→{step.get('regex_replace', '')}"
            elif step.get("case_mode") and step.get("case_mode") != "Preserve":
                desc = f"{desc} [{step['case_mode']}]"
            self.list_rule_chain.addItem(QListWidgetItem(f"{idx + 1}. {desc}"))

    def _add_current_rule_to_chain(self) -> None:
        self.rule_chain.append({
            "mode": self.combo_mode.currentText(),
            "prefix": self.edit_prefix.text(),
            "suffix": self.edit_suffix.text(),
            "start_num": self.spin_start.value(),
            "step_num": self.spin_step.value(),
            "digits": self.spin_digits.value(),
            "template": self.edit_template.text() or "{prefix}{name}{suffix}",
            "regex_pattern": self.edit_regex_find.text(),
            "regex_replace": self.edit_regex_replace.text(),
            "case_mode": self.combo_case.currentText(),
        })
        self._refresh_rule_chain_list()
        if self.chk_use_chain.isChecked():
            self.refresh_preview()

    def _move_chain_step(self, delta: int) -> None:
        row = self.list_rule_chain.currentRow()
        nxt = row + delta
        if 0 <= row < len(self.rule_chain) and 0 <= nxt < len(self.rule_chain):
            self.rule_chain[row], self.rule_chain[nxt] = self.rule_chain[nxt], self.rule_chain[row]
            self._refresh_rule_chain_list()
            self.list_rule_chain.setCurrentRow(nxt)
            if self.chk_use_chain.isChecked():
                self.refresh_preview()

    def _remove_selected_chain_step(self) -> None:
        row = self.list_rule_chain.currentRow()
        if 0 <= row < len(self.rule_chain):
            self.rule_chain.pop(row)
            self._refresh_rule_chain_list()
            if self.chk_use_chain.isChecked():
                self.refresh_preview()

    def _clear_rule_chain(self) -> None:
        self.rule_chain.clear()
        self._refresh_rule_chain_list()
        if self.chk_use_chain.isChecked():
            self.refresh_preview()

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def update_theme_ui(self, theme_name: str) -> None:
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)
        self.refresh_preview()

    def apply_theme(self, theme_name: str) -> None:
        self.update_theme_ui(theme_name)

    def flush_state_to_db(self) -> None:
        self._save_settings()

    def open_file(self, path: str) -> None:
        """Queue a dropped file or load a dropped directory cleanly without dialogs."""
        if not path:
            return
        if os.path.isdir(path):
            self.folder = path
            self.folder_edit.setText(path)
            self._save_settings()
            self.reload_folder()
        elif os.path.isfile(path):
            self.files = list(dict.fromkeys(self.files + [path]))
            if not self.folder:
                self.folder = os.path.dirname(path)
                self.folder_edit.setText(f"Selected files (base folder: {self.folder})")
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
            raw_chain = self.db.get_setting("renamer_rule_chain_json", "")
            if raw_chain:
                try:
                    parsed_chain = json.loads(raw_chain)
                    if isinstance(parsed_chain, list):
                        self.rule_chain = [c for c in parsed_chain if isinstance(c, dict)]
                except Exception:
                    pass
            if hasattr(self, "chk_use_chain"):
                self.chk_use_chain.blockSignals(True)
                self.chk_use_chain.setChecked(self.db.get_setting("renamer_use_chain", "0") == "1")
                self.chk_use_chain.blockSignals(False)
            self._refresh_rule_chain_list()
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
            self.db.set_setting("renamer_rule_chain_json", json.dumps(self.rule_chain, ensure_ascii=False))
            if hasattr(self, "chk_use_chain"):
                self.db.set_setting("renamer_use_chain", "1" if self.chk_use_chain.isChecked() else "0")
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
        if self._disposed or not hasattr(self, "table_preview"):
            return
        self.table_preview.setRowCount(0)
        self.preview_rows = []
        if not self.files:
            self.lbl_status.setText("Select a folder or files to begin.")
            return

        tpl = self.edit_template.text()
        needs_media = any(tok in tpl for tok in ("{duration_s}", "{duration}", "{resolution}", "{width}", "{height}", "{fps}"))
        if needs_media and not self._probing_media:
            missing = [f for f in self.files if f not in self._media_meta_cache]
            if missing:
                import threading
                self._probing_media = True

                def _probe_bg():
                    try:
                        for fp in missing:
                            if self._disposed:
                                return
                            self._media_meta_cache[fp] = (
                                RenamerEngine.probe_media_tokens(fp, db=self.db)
                                if self.db is not None
                                else RenamerEngine.probe_media_tokens(fp)
                            )
                    finally:
                        self._probing_media = False
                        if not self._disposed:
                            self._media_probe_ready.emit()

                th = threading.Thread(target=_probe_bg, daemon=True)
                self._probe_thread = th
                th.start()

        try:
            use_chain = hasattr(self, "chk_use_chain") and self.chk_use_chain.isChecked() and bool(self.rule_chain)
            if use_chain:
                self.preview_rows = RenamerEngine.apply_rule_chain(
                    files=self.files,
                    rule_chain=self.rule_chain,
                    sort_mode=self.combo_sort.currentText(),
                    media_meta_by_path=self._media_meta_cache,
                )
            else:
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
            rx_pat = self.edit_regex_find.text()
            compiled_rx = re.compile(rx_pat) if rx_pat else None
            rx_matches = 0
            for idx, row in enumerate(self.preview_rows):
                old_item = QTableWidgetItem(row.old_name)
                if compiled_rx is not None:
                    stem_txt, _ext = os.path.splitext(row.old_name)
                    if compiled_rx.search(stem_txt):
                        rx_matches += 1
                        old_item.setForeground(QColor("#38BDF8" if is_dark else "#0284C7"))
                self.table_preview.setItem(idx, 0, old_item)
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

            if hasattr(self, "lbl_regex_status"):
                if compiled_rx is not None:
                    self.lbl_regex_status.setStyleSheet("color: #38BDF8; font-weight: 600;" if rx_matches else "")
                    self.lbl_regex_status.setText(f"Regex matched {rx_matches}/{len(self.preview_rows)} filename(s)")
                else:
                    self.lbl_regex_status.setStyleSheet("")
                    self.lbl_regex_status.setText("Regex: inactive")

            msg = f"{len(self.preview_rows)} file(s) • {planned} planned rename(s)"
            if conflicts:
                msg += f" • ⚠️ {conflicts} conflict(s)"
            self.lbl_status.setStyleSheet("")
            self.lbl_status.setText(msg)
        except Exception as exc:
            err_col = "#FF6B6B" if is_dark_theme(get_current_theme()) else "#D13438"
            if hasattr(self, "lbl_regex_status") and self.edit_regex_find.text():
                self.lbl_regex_status.setStyleSheet(f"color: {err_col}; font-weight: 600;")
                self.lbl_regex_status.setText(f"Regex error: {exc}")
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
            record = RenamerEngine.build_batch_record(completed)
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
        active = self._active_history_batches()
        if not active:
            QMessageBox.information(self, "Undo", "No active rename history is available.")
            return

        record = active[-1]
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
            bid = str(record.get("id") or record.get("batch_id") or "")
            if bid:
                RenamerEngine.undo_batch_by_id(bid, db=self.db)
                self.history = RenamerEngine.load_history(self.db)
            else:
                RenamerEngine.execute_undo(pairs)
                self.history.remove(record)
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

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._media_meta_cache.clear()
        th = getattr(self, "_probe_thread", None)
        if th is not None and th.is_alive():
            try:
                th.join(timeout=1.5)
            except Exception:
                pass
        self._probe_thread = None

    def closeEvent(self, event) -> None:
        self.dispose_workspace()
        super().closeEvent(event)

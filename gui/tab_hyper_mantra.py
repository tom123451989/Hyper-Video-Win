"""Hyper Mantra Counter Workspace View (mc6 desktop port).

Native PySide6 workspace supporting arbitrary-exponent scientific notation,
Knuth hyper-operations 1..10, 16ms Turbo/Boost Blast, Right-Click Turbo<->Normal
lock toggle, 17 wall-clock Auto-Repeat intervals with restart catch-up,
custom key trigger binding, deity image upload, Light/Dark/Sattvic scoped themes,
in-app searchable & date-filtered Daily History dialog, and SQLite persistence.
"""

from __future__ import annotations

import base64
import csv
import json
import time
from typing import Any, Optional

from PySide6.QtCore import QBuffer, QByteArray, QDate, QEvent, QIODevice, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.hyper_mantra_engine import (
    INTERVAL_OPTIONS,
    MC6_MILESTONE_TIERS,
    OPERATIONS,
    TURBO_BOOST_OPTIONS,
    TURBO_SPEED_OPTIONS,
    HyperMantraEngine,
    big_from_number,
    big_mul,
    big_to_number,
    compute_rate_eta,
    compute_unlocked_milestones,
    export_mc6_snapshot_to_textwriter,
    parse_repetition_value,
    resolve_turbo_batch_sci,
    to_big,
)
from core.mantra_jaap_engine import (
    SETTING_KEY_MANTRA_STATE,
    aggregate_mc6_daily_counts,
    compute_practice_heatmap,
    load_state_from_db,
)
from gui.components import FluentCard
from gui.tab_mantra_jaap import MantraHeatmapDialog
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets

SETTINGS_KEY = "mc6_counter_state"


def _encode_image_data_url(path: str, max_px: int = 240) -> str:
    img = QImage(path)
    if img.isNull():
        return ""
    if img.width() > max_px or img.height() > max_px:
        img = img.scaled(max_px, max_px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    b64 = base64.b64encode(bytes(ba)).decode("ascii")
    return f"data:image/png;base64,{b64}" if b64 else ""


def _decode_data_url_pixmap(data_url: str) -> Optional[QPixmap]:
    if not data_url or "," not in data_url:
        return None
    try:
        raw_b64 = data_url.split(",", 1)[1]
        raw = base64.b64decode(raw_b64)
        pm = QPixmap()
        if pm.loadFromData(raw):
            return pm
    except Exception:
        pass
    return None


class _CustomKeyCaptureEdit(QLineEdit):
    """Click box then press any key to bind; Esc clears binding."""

    key_captured = Signal(str)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key_Tab:
            super().keyPressEvent(event)
            return
        event.accept()
        if key == Qt.Key_Escape:
            self.key_captured.emit("")
            return
        name = QKeySequence(key).toString()
        if key == Qt.Key_Space:
            name = "Space"
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            name = "Enter"
        elif event.text() and not event.text().isspace():
            name = event.text()
        if name:
            self.key_captured.emit(name)


class Mc6HistoryDialog(QDialog):
    """Searchable & date-filtered Daily History Analytics dialog (replaces history.html)."""

    def __init__(self, engine: HyperMantraEngine, on_deleted, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.engine = engine
        self.on_deleted = on_deleted
        self.setWindowTitle("Hyper Mantra Counter — Daily History & Analytics")
        self.resize(760, 520)
        self._build_ui()
        self._refresh_table()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText("Search mantras...")
        self.edit_search.textChanged.connect(self._refresh_table)
        top.addWidget(self.edit_search, 2)

        self.chk_from = QPushButton("Filter Dates: OFF")
        self.chk_from.setCheckable(True)
        self.chk_from.toggled.connect(self._on_filter_toggle)
        top.addWidget(self.chk_from)

        self.dt_from = QDateEdit(QDate.currentDate().addDays(-30))
        self.dt_from.setCalendarPopup(True)
        self.dt_from.setEnabled(False)
        self.dt_from.dateChanged.connect(self._refresh_table)
        top.addWidget(QLabel("From:"))
        top.addWidget(self.dt_from)

        self.dt_to = QDateEdit(QDate.currentDate())
        self.dt_to.setCalendarPopup(True)
        self.dt_to.setEnabled(False)
        self.dt_to.dateChanged.connect(self._refresh_table)
        top.addWidget(QLabel("To:"))
        top.addWidget(self.dt_to)
        root.addLayout(top)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Mantra", "Current Stored Count", "Date Range Sum", "Daily Breakdown"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        root.addWidget(self.table, 1)

        foot = QHBoxLayout()
        btn_csv = QPushButton("Export CSV...")
        btn_csv.clicked.connect(self._export_csv)
        foot.addWidget(btn_csv)

        btn_del = QPushButton("Delete Selected Mantra")
        btn_del.setObjectName("dangerBtn")
        btn_del.clicked.connect(self._delete_selected)
        foot.addWidget(btn_del)

        foot.addStretch()
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        root.addLayout(foot)

    def _on_filter_toggle(self, on: bool) -> None:
        self.chk_from.setText("Filter Dates: ON" if on else "Filter Dates: OFF")
        self.dt_from.setEnabled(on)
        self.dt_to.setEnabled(on)
        self._refresh_table()

    def _query_rows(self):
        fd = self.dt_from.date().toString("yyyy-MM-dd") if self.chk_from.isChecked() else ""
        td = self.dt_to.date().toString("yyyy-MM-dd") if self.chk_from.isChecked() else ""
        return self.engine.query_history(self.edit_search.text(), from_date=fd, to_date=td)

    def _refresh_table(self) -> None:
        rows = self._query_rows()
        self.table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            self.table.setItem(r_idx, 0, QTableWidgetItem(row["text"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(row["display_count"]))
            self.table.setItem(r_idx, 2, QTableWidgetItem(f"{row['range_total']:,.0f}"))
            days_summary = ", ".join(f"{d}: {v:,.0f}" for d, v in row["days"][-5:]) or "—"
            self.table.setItem(r_idx, 3, QTableWidgetItem(days_summary))

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Mantra History CSV", "mc6_history.csv", "CSV Files (*.csv)")
        if not path:
            return
        rows = self._query_rows()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Mantra", "Stored Count", "Date", "Daily Count"])
            for row in rows:
                if row["days"]:
                    for d, val in row["days"]:
                        writer.writerow([row["text"], row["display_count"], d, val])
                else:
                    writer.writerow([row["text"], row["display_count"], "", 0])
        QMessageBox.information(self, "Export Complete", f"Exported history to:\n{path}")

    def _delete_selected(self) -> None:
        sel = self.table.currentRow()
        if sel < 0:
            return
        item = self.table.item(sel, 0)
        if not item:
            return
        name = item.text()
        ans = QMessageBox.question(self, "Delete Mantra", f"Remove '{name}' from history?")
        if ans == QMessageBox.Yes:
            self.engine.delete_mantra(name)
            self.on_deleted()
            self._refresh_table()


class HyperMantraWorkspace(QWidget):
    """App #7: Hyper Mantra Counter (mc6)."""

    switch_app_requested = Signal(str)
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    global_db_requested = Signal()
    journal_logged = Signal()

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.engine = HyperMantraEngine()
        self._rate_samples: list[tuple[float, Any]] = []
        self._last_sample_ts: float = time.monotonic()
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(450)
        self._save_timer.timeout.connect(self.flush_to_db)

        self._turbo_active = False
        self._turbo_boost_active = False
        self._turbo_frames = 0
        self._turbo_started_at = 0.0
        self._key_started_turbo = False
        self._right_click_boost_lock = False
        self._auto_repeat_using_turbo = False
        self._repeat_lock_mode = "none"  # none | normal | turbo

        self._turbo_timer = QTimer(self)
        self._turbo_timer.setInterval(16)
        self._turbo_timer.timeout.connect(self._on_turbo_tick)

        self._hold_timer = QTimer(self)
        self._hold_timer.setInterval(16)
        self._hold_timer.timeout.connect(self._on_hold_tick)

        self._ar_timer = QTimer(self)
        self._ar_timer.setInterval(100)
        self._ar_timer.timeout.connect(self._on_ar_tick)
        self._disposed = False

        self._build_ui()
        self.reload_from_db()

        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.installEventFilter(self)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=lambda: self.switch_app_requested.emit("welcome"),
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.container = QWidget()
        self.container.setObjectName("Mc6ScopedContainer")
        c_lay = QVBoxLayout(self.container)
        c_lay.setContentsMargins(18, 16, 18, 20)
        c_lay.setSpacing(12)

        # Header + Mood Selector
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        lbl_eye = QLabel("MC6 HYPER-SCALE ENGINE  •  OFFLINE SQLITE PERSISTENCE")
        lbl_eye.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        lbl_eye.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: #60CDFF;")
        lbl_h1 = QLabel("Hyper Mantra Counter")
        lbl_h1.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        lbl_h1.setStyleSheet("font-size: 24px; font-weight: 800;")
        title_col.addWidget(lbl_eye)
        title_col.addWidget(lbl_h1)
        hdr.addLayout(title_col, 1)

        hdr.addWidget(QLabel("Card Mood:"))
        self.combo_mood = QComboBox()
        self.combo_mood.addItem("Follow Suite", "follow_suite")
        self.combo_mood.addItem("Light", "default")
        self.combo_mood.addItem("Dark", "dark")
        self.combo_mood.addItem("Sattvic", "sattvic")
        self.combo_mood.currentIndexChanged.connect(self._on_mood_changed)
        hdr.addWidget(self.combo_mood)
        c_lay.addLayout(hdr)

        # Row 1: Mantra Entry & History Card + Main Counter Card
        top_grid = QHBoxLayout()
        top_grid.setSpacing(12)

        # Left Card: Mantra + Deity Picture + History Selector
        card_entry = FluentCard("Mantra & Deity Picture")
        el = card_entry._layout

        m_row = QHBoxLayout()
        self.edit_mantra = QLineEdit()
        self.edit_mantra.setPlaceholderText("Enter Mantra (e.g. Om Namo Bhagavate)")
        self.edit_mantra.returnPressed.connect(self._on_set_mantra)
        m_row.addWidget(self.edit_mantra, 1)
        btn_set = QPushButton("Set Mantra")
        btn_set.setObjectName("PrimaryBtn")
        btn_set.clicked.connect(self._on_set_mantra)
        m_row.addWidget(btn_set)
        el.addLayout(m_row)

        img_row = QHBoxLayout()
        self.lbl_god_img = QLabel("No Deity Image")
        self.lbl_god_img.setFixedSize(96, 96)
        self.lbl_god_img.setAlignment(Qt.AlignCenter)
        self.lbl_god_img.setStyleSheet("border: 1px dashed #64748b; border-radius: 10px; font-size: 11px;")
        img_row.addWidget(self.lbl_god_img)

        img_btns = QVBoxLayout()
        btn_up_img = QPushButton("Upload God Picture...")
        btn_up_img.clicked.connect(self._on_upload_god_image)
        btn_rm_img = QPushButton("Remove God Picture")
        btn_rm_img.clicked.connect(self._on_remove_god_image)
        img_btns.addWidget(btn_up_img)
        img_btns.addWidget(btn_rm_img)
        img_btns.addStretch()
        img_row.addLayout(img_btns, 1)
        el.addLayout(img_row)

        hist_row = QHBoxLayout()
        self.combo_history = QComboBox()
        self.combo_history.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_history.setMinimumContentsLength(10)
        self.combo_history.addItem("-- Select Mantra --", "")
        hist_row.addWidget(self.combo_history, 1)
        btn_load_hist = QPushButton("Load Selected")
        btn_load_hist.clicked.connect(self._on_load_selected_mantra)
        hist_row.addWidget(btn_load_hist)
        el.addLayout(hist_row)

        self.edit_filter_quick = QLineEdit()
        self.edit_filter_quick.setPlaceholderText("Filter history dropdown...")
        self.edit_filter_quick.textChanged.connect(self._refresh_history_dropdown)
        el.addWidget(self.edit_filter_quick)
        top_grid.addWidget(card_entry, 1)

        # Right Card: Oversized Counter & Repeat Controls
        card_counter = FluentCard()
        cl = card_counter._layout
        cl.setSpacing(10)

        self.lbl_current_mantra = QLabel("No mantra set yet")
        self.lbl_current_mantra.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_current_mantra.setStyleSheet("font-size: 16px; font-weight: 700; color: #60CDFF;")
        self.lbl_current_mantra.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.lbl_current_mantra)

        self.lbl_count_display = QLabel("0")
        self.lbl_count_display.setAlignment(Qt.AlignCenter)
        self.lbl_count_display.setWordWrap(True)
        self.lbl_count_display.setStyleSheet("font-size: 40px; font-weight: 800;")
        cl.addWidget(self.lbl_count_display)

        self.lbl_perceived_display = QLabel("Counts Done: 0")
        self.lbl_perceived_display.setAlignment(Qt.AlignCenter)
        self.lbl_perceived_display.setWordWrap(True)
        self.lbl_perceived_display.setStyleSheet("font-size: 20px; font-weight: 700; color: #fb923c;")
        cl.addWidget(self.lbl_perceived_display)

        self.btn_repeat = QPushButton("Repeat")
        self.btn_repeat.setMinimumHeight(92)
        self.btn_repeat.setCursor(Qt.PointingHandCursor)
        self.btn_repeat.setContextMenuPolicy(Qt.CustomContextMenu)
        self.btn_repeat.pressed.connect(self._on_repeat_pressed)
        self.btn_repeat.released.connect(self._on_repeat_released)
        self.btn_repeat.customContextMenuRequested.connect(self._on_repeat_right_click)
        cl.addWidget(self.btn_repeat)

        lbl_rc = QLabel("Tip: Hold Enter / Custom Key / Repeat to blast • Right-click Repeat toggles Turbo ↔ Normal Auto-Repeat")
        lbl_rc.setAlignment(Qt.AlignCenter)
        lbl_rc.setWordWrap(True)
        lbl_rc.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lbl_rc.setStyleSheet("font-size: 11px; color: #94a3b8;")
        cl.addWidget(lbl_rc)

        act_row = QHBoxLayout()
        btn_reset = QPushButton("Reset Count")
        btn_reset.setObjectName("DangerBtn")
        btn_reset.clicked.connect(self._on_reset_count)
        btn_hist = QPushButton("Daily History & Analytics")
        btn_hist.clicked.connect(self._on_open_history)
        self.btn_heatmap = QPushButton("📅 Heatmap")
        self.btn_heatmap.setToolTip("View 365-day practice heatmap combining MC6 and Mantra Jaap")
        self.btn_heatmap.clicked.connect(self._on_open_heatmap)
        self.btn_log_journal = QPushButton("📓 Log to Journal")
        self.btn_log_journal.setToolTip("Export active MC6 snapshot & milestones into a Text Writer journal note")
        self.btn_log_journal.clicked.connect(self._on_log_to_journal)
        act_row.addWidget(btn_reset)
        act_row.addWidget(btn_hist)
        act_row.addWidget(self.btn_heatmap)
        act_row.addWidget(self.btn_log_journal)
        cl.addLayout(act_row)

        vault_frame = QFrame()
        vault_frame.setObjectName("NestedOptionsFrame")
        vf_lay = QVBoxLayout(vault_frame)
        vf_lay.setContentsMargins(10, 6, 10, 6)
        vf_lay.setSpacing(3)
        self.lbl_milestone_vault = QLabel("🏅 Milestones: None unlocked yet (Next: 108)")
        self.lbl_milestone_vault.setWordWrap(True)
        self.lbl_milestone_vault.setStyleSheet("font-size: 11.5px; font-weight: 700;")
        vf_lay.addWidget(self.lbl_milestone_vault)
        self.lbl_rate_eta = QLabel("⚡ Rate: 0/s • ETA to next tier: —")
        self.lbl_rate_eta.setObjectName("CardSub")
        self.lbl_rate_eta.setStyleSheet("font-size: 11px;")
        vf_lay.addWidget(self.lbl_rate_eta)
        cl.addWidget(vault_frame)
        self._celebrate_banner = QLabel("")
        self._celebrate_banner.setAlignment(Qt.AlignCenter)
        self._celebrate_banner.setVisible(False)
        self._celebrate_banner.setStyleSheet("font-size: 13px; font-weight: 800; color: #F59E0B; padding: 4px;")
        cl.addWidget(self._celebrate_banner)
        top_grid.addWidget(card_counter, 1)
        c_lay.addLayout(top_grid)

        # Row 2: Operations, Auto-Repeat, Turbo & Custom Key Binding
        card_ops = FluentCard("Operations, Auto-Repeat & Turbo Controls")
        ol = card_ops._layout

        grid_ops = QGridLayout()
        grid_ops.setSpacing(8)
        grid_ops.setColumnStretch(1, 1)
        grid_ops.setColumnStretch(3, 1)

        grid_ops.addWidget(QLabel("Repetitions / Press:"), 0, 0)
        self.edit_per_press = QLineEdit("1")
        self.edit_per_press.textChanged.connect(self._on_per_press_changed)
        grid_ops.addWidget(self.edit_per_press, 0, 1)

        grid_ops.addWidget(QLabel("Operation (1–10):"), 0, 2)
        self.combo_op = QComboBox()
        self.combo_op.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_op.setMinimumContentsLength(10)
        for op_id, op_name in OPERATIONS:
            self.combo_op.addItem(op_name, op_id)
        self.combo_op.currentIndexChanged.connect(self._on_operation_changed)
        grid_ops.addWidget(self.combo_op, 0, 3)

        grid_ops.addWidget(QLabel("Custom Number Label:"), 1, 0)
        self.edit_custom_num = QLineEdit()
        self.edit_custom_num.setPlaceholderText("e.g. 1000 or ABC123")
        self.edit_custom_num.textChanged.connect(self._on_custom_num_changed)
        grid_ops.addWidget(self.edit_custom_num, 1, 1)

        grid_ops.addWidget(QLabel("Repetition Interval:"), 1, 2)
        self.combo_interval = QComboBox()
        self.combo_interval.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_interval.setMinimumContentsLength(10)
        for val_s, lbl in INTERVAL_OPTIONS:
            self.combo_interval.addItem(lbl, val_s)
        self.combo_interval.currentIndexChanged.connect(self._on_interval_changed)
        grid_ops.addWidget(self.combo_interval, 1, 3)

        self.btn_auto_repeat = QPushButton("Start Auto Repeat")
        self.btn_auto_repeat.clicked.connect(self._on_toggle_auto_repeat)
        grid_ops.addWidget(self.btn_auto_repeat, 2, 0, 1, 2)

        self.btn_turbo = QPushButton("🚀 Turbo: OFF")
        self.btn_turbo.clicked.connect(self._on_toggle_turbo)
        grid_ops.addWidget(self.btn_turbo, 2, 2, 1, 2)

        grid_ops.addWidget(QLabel("Turbo Speed:"), 3, 0)
        self.combo_turbo_speed = QComboBox()
        self.combo_turbo_speed.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_turbo_speed.setMinimumContentsLength(10)
        for val_s, lbl in TURBO_SPEED_OPTIONS:
            self.combo_turbo_speed.addItem(lbl, val_s)
        self.combo_turbo_speed.currentIndexChanged.connect(self._on_turbo_speed_changed)
        grid_ops.addWidget(self.combo_turbo_speed, 3, 1)

        grid_ops.addWidget(QLabel("Boost (while holding):"), 3, 2)
        self.combo_turbo_boost = QComboBox()
        self.combo_turbo_boost.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_turbo_boost.setMinimumContentsLength(10)
        for val_s, lbl in TURBO_BOOST_OPTIONS:
            self.combo_turbo_boost.addItem(lbl, val_s)
        self.combo_turbo_boost.currentIndexChanged.connect(self._on_turbo_boost_changed)
        grid_ops.addWidget(self.combo_turbo_boost, 3, 3)

        grid_ops.addWidget(QLabel("Custom Trigger Key:"), 4, 0)
        key_wrap = QHBoxLayout()
        self.edit_custom_key = _CustomKeyCaptureEdit()
        self.edit_custom_key.setReadOnly(True)
        self.edit_custom_key.setPlaceholderText("Click, then press key")
        self.edit_custom_key.key_captured.connect(self._on_custom_key_captured)
        key_wrap.addWidget(self.edit_custom_key, 1)
        btn_clear_key = QPushButton("Clear Key")
        btn_clear_key.clicked.connect(lambda: self._on_custom_key_captured(""))
        key_wrap.addWidget(btn_clear_key)
        grid_ops.addLayout(key_wrap, 4, 1, 1, 3)

        ol.addLayout(grid_ops)

        self.lbl_turbo_info = QLabel("Hold Enter (or custom key) to blast the counter.")
        self.lbl_turbo_info.setStyleSheet("font-size: 12px; color: #94a3b8;")
        self.lbl_turbo_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_turbo_info.setWordWrap(True)
        ol.addWidget(self.lbl_turbo_info)

        c_lay.addWidget(card_ops)
        c_lay.addStretch()

        scroll.setWidget(self.container)
        root.addWidget(scroll, 1)

    # ------------------------------------------------------------------
    # Lifecycle, DB Persistence & Theme
    # ------------------------------------------------------------------
    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def set_theme(self, theme_name: str) -> None:
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)
        self._apply_local_mood()

    def update_theme_ui(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def flush_state_to_db(self) -> None:
        self._save_timer.stop()
        self.flush_to_db()

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._save_timer.stop()
        self._turbo_timer.stop()
        self._hold_timer.stop()
        self._ar_timer.stop()
        self._turbo_active = False
        self._turbo_boost_active = False
        app_inst = QApplication.instance()
        if app_inst is not None:
            try:
                app_inst.removeEventFilter(self)
            except Exception:
                pass

    def _apply_local_mood(self) -> None:
        mood = self.engine.local_theme
        if mood == "sattvic":
            self.container.setStyleSheet(
                "QWidget#Mc6ScopedContainer { background: #fff7e6; color: #5c3c00; } "
                "QWidget#Mc6ScopedContainer QLabel { color: #5c3c00; }"
            )
        elif mood == "default":
            self.container.setStyleSheet(
                "QWidget#Mc6ScopedContainer { background: #fdfaf6; color: #222222; } "
                "QWidget#Mc6ScopedContainer QLabel { color: #222222; }"
            )
        elif mood == "dark":
            self.container.setStyleSheet(
                "QWidget#Mc6ScopedContainer { background: #181a20; color: #f1f5f9; }"
            )
        else:
            self.container.setStyleSheet("")
        self._update_repeat_btn_style()

    def _update_repeat_btn_style(self) -> None:
        if self._repeat_lock_mode == "turbo":
            self.btn_repeat.setStyleSheet(
                "font-size: 32px; font-weight: 800; background: #16a34a; color: #ffffff; border-radius: 12px;"
            )
        elif self._repeat_lock_mode == "normal":
            self.btn_repeat.setStyleSheet(
                "font-size: 32px; font-weight: 800; background: #0284c7; color: #ffffff; border-radius: 12px;"
            )
        else:
            self.btn_repeat.setStyleSheet(
                "font-size: 32px; font-weight: 800; background: #ea580c; color: #ffffff; border-radius: 12px;"
            )

    def _schedule_save(self) -> None:
        self._save_timer.start()

    def flush_to_db(self) -> None:
        self.engine.sync_active_to_history()
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))

    def reload_from_db(self) -> None:
        self._stop_all_auto_repeat(flush=False)
        raw = self.db.get_setting(SETTINGS_KEY)
        if isinstance(raw, dict):
            self.engine.load_dict(raw)
        elif isinstance(raw, str) and raw.strip():
            try:
                self.engine.load_dict(json.loads(raw))
            except Exception:
                pass
        self._sync_ui_from_engine()
        if self.engine.auto_repeat_state:
            missed = self.engine.reconcile_auto_repeat(time.time() * 1000.0)
            self._ar_timer.start()
            self._auto_repeat_using_turbo = False
            self._repeat_lock_mode = "normal"
            self.btn_auto_repeat.setText("Stop Auto Repeat")
            self._update_repeat_btn_style()
            self._refresh_display()
            if missed > 0:
                self.lbl_turbo_info.setText(f"⚡ Caught up {missed:,} missed Auto-Repeat ticks.")

    def _sync_ui_from_engine(self) -> None:
        for widget, setter, val in (
            (self.edit_per_press, self.edit_per_press.setText, self.engine.per_press_value),
            (self.edit_custom_num, self.edit_custom_num.setText, self.engine.custom_number_value),
        ):
            widget.blockSignals(True)
            setter(val)
            widget.blockSignals(False)

        self._set_combo_by_data(self.combo_op, self.engine.operation_value)
        self._set_combo_by_data(self.combo_interval, self.engine.interval_ms)
        self._set_combo_by_data(self.combo_turbo_speed, self.engine.turbo_speed_value)
        self._set_combo_by_data(self.combo_turbo_boost, str(self.engine.turbo_boost_value))
        self._set_combo_by_data(self.combo_mood, self.engine.local_theme)

        self.edit_custom_key.setText(self.engine.custom_key)
        self._sync_turbo_btn_visual()
        self._refresh_history_dropdown()
        self._refresh_display()
        self._refresh_god_image()
        self._apply_local_mood()

    @staticmethod
    def _set_combo_by_data(combo: QComboBox, target: Any) -> None:
        combo.blockSignals(True)
        idx = combo.findData(target)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _refresh_history_dropdown(self) -> None:
        q = (self.edit_filter_quick.text() or "").strip().lower()
        self.combo_history.blockSignals(True)
        self.combo_history.clear()
        self.combo_history.addItem("-- Select Mantra --", "")
        for m in self.engine.mantras:
            name = str(m.get("text") or "")
            if q and q not in name.lower():
                continue
            self.combo_history.addItem(f"{name} ({m.get('count', 0)})", name)
        self.combo_history.blockSignals(False)

    def _record_rate_sample(self, delta_big: Any) -> None:
        now = time.monotonic()
        dt = max(0.016, min(2.0, now - self._last_sample_ts))
        self._last_sample_ts = now
        self._rate_samples.append((dt, delta_big))
        if len(self._rate_samples) > 30:
            self._rate_samples = self._rate_samples[-30:]

    def _refresh_display(self) -> None:
        if self.engine.active_mantra:
            self.lbl_current_mantra.setText(f'Current: "{self.engine.active_mantra}"')
        else:
            self.lbl_current_mantra.setText("Enter & Set a Mantra above to begin")
        self.lbl_count_display.setText(self.engine.display_count())
        self.lbl_perceived_display.setText(self.engine.display_perceived())

        entry = self.engine._find_mantra(self.engine.active_mantra) or {
            "count": self.engine.count,
            "hyperState": self.engine.hyper_state,
        }
        unlocked = compute_unlocked_milestones(entry)
        unlocked_keys = {m["key"] for m in unlocked}
        next_tier = next((t for t in MC6_MILESTONE_TIERS if t["key"] not in unlocked_keys), None)

        if hasattr(self, "lbl_milestone_vault"):
            if unlocked:
                badges = " • ".join(f"🏅 {m['label']}" for m in unlocked)
                next_txt = f"  |  Next: {next_tier['label']}" if next_tier else "  |  All Tiers Complete!"
                self.lbl_milestone_vault.setText(badges + next_txt)
            else:
                self.lbl_milestone_vault.setText("🏅 Milestones: None yet  |  Next: 108 (1 Mala)")

        if hasattr(self, "lbl_rate_eta"):
            rem_big = next_tier["threshold"] if next_tier else {"m": 0, "e": 0}
            if next_tier and not self.engine.hyper_state:
                cur_num = to_big(self.engine.count)
                c_val = big_to_number(cur_num)
                t_val = big_to_number(next_tier["threshold"])
                if c_val < t_val and t_val <= 1e15:
                    rem_big = max(0.0, t_val - c_val)
            eta_info = compute_rate_eta(self._rate_samples, rem_big)
            target_lbl = next_tier["label"] if next_tier else "Max Tier"
            self.lbl_rate_eta.setText(
                f"⚡ Rate: {eta_info['ops_per_sec_display']} • ETA ({target_lbl}): {eta_info['eta_display']}"
            )

    def _refresh_god_image(self) -> None:
        pm = _decode_data_url_pixmap(self.engine.get_active_god_image())
        if pm is not None:
            self.lbl_god_img.setPixmap(pm.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.lbl_god_img.setPixmap(QPixmap())
            self.lbl_god_img.setText("No Deity Image")

    # ------------------------------------------------------------------
    # Slots & Control Handlers
    # ------------------------------------------------------------------
    def _on_mood_changed(self) -> None:
        self.engine.local_theme = str(self.combo_mood.currentData() or "follow_suite")
        self._apply_local_mood()
        self._schedule_save()

    def _on_set_mantra(self) -> None:
        if self.engine.set_mantra(self.edit_mantra.text()):
            self._refresh_history_dropdown()
            self._refresh_display()
            self._refresh_god_image()
            self.flush_to_db()

    def _on_load_selected_mantra(self) -> None:
        target = str(self.combo_history.currentData() or "")
        if target and self.engine.load_mantra(target):
            self._set_combo_by_data(self.combo_op, self.engine.operation_value)
            self._refresh_display()
            self._refresh_god_image()
            self.flush_to_db()

    def _on_upload_god_image(self) -> None:
        if not self.engine.active_mantra:
            QMessageBox.information(self, "Set Mantra First", "Set or load a mantra before uploading its deity picture.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Deity Picture", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if not path:
            return
        url = _encode_image_data_url(path)
        if url:
            self.engine.set_god_image(url)
            self._refresh_god_image()
            self.flush_to_db()

    def _on_remove_god_image(self) -> None:
        self.engine.set_god_image("")
        self._refresh_god_image()
        self.flush_to_db()

    def _on_per_press_changed(self, text: str) -> None:
        self.engine.per_press_value = text.strip() or "1"
        self._schedule_save()

    def _on_operation_changed(self) -> None:
        self.engine.operation_value = int(self.combo_op.currentData() or 1)
        self.engine.hyper_state = None
        self.engine.count = {"m": 0, "e": 0}
        self._refresh_display()
        self.flush_to_db()

    def _on_custom_num_changed(self, text: str) -> None:
        self.engine.custom_number_value = text.strip()
        self._refresh_display()
        self._schedule_save()

    def _on_interval_changed(self) -> None:
        self.engine.interval_ms = str(self.combo_interval.currentData() or "1000")
        self._schedule_save()

    def _on_turbo_speed_changed(self) -> None:
        self.engine.turbo_speed_value = str(self.combo_turbo_speed.currentData() or "1000000000")
        self._schedule_save()

    def _on_turbo_boost_changed(self) -> None:
        self.engine.turbo_boost_value = int(self.combo_turbo_boost.currentData() or 10)
        self._schedule_save()

    def _on_custom_key_captured(self, key_name: str) -> None:
        self.engine.custom_key = key_name
        self.edit_custom_key.setText(key_name)
        self.flush_to_db()

    def _on_reset_count(self) -> None:
        self.engine.reset_count(now_ms=time.time() * 1000.0)
        self._refresh_display()
        self.flush_to_db()

    def _on_open_history(self) -> None:
        dlg = Mc6HistoryDialog(
            self.engine,
            on_deleted=lambda: (self._refresh_history_dropdown(), self._refresh_display(), self.flush_to_db()),
            parent=self,
        )
        dlg.exec()

    def _build_combined_heatmap_entries(self):
        self.engine.sync_active_to_history()
        mc6_daily = aggregate_mc6_daily_counts({"mantras": self.engine.mantras})
        mj_state = None
        if self.db is not None and self.db.get_setting(SETTING_KEY_MANTRA_STATE, ""):
            mj_state = load_state_from_db(self.db)
        return compute_practice_heatmap(mj_state, days=365, date_counts=mc6_daily)

    def _on_open_heatmap(self) -> None:
        has_mj = bool(self.db is not None and self.db.get_setting(SETTING_KEY_MANTRA_STATE, ""))
        entries = self._build_combined_heatmap_entries()
        sub = (
            "Combined daily tally across MC6 Hyper Mantra and Mantra Jaap."
            if has_mj
            else "Daily tally across MC6 Hyper Mantra mantras."
        )
        dlg = MantraHeatmapDialog(
            entries,
            title="365-Day MC6 Practice Heatmap",
            subtitle=sub,
            parent=self,
        )
        win = self.window()
        if win:
            dlg.setStyleSheet(win.styleSheet())
        dlg.exec()

    def _on_log_to_journal(self) -> None:
        if not self.engine.active_mantra:
            QMessageBox.information(self, "Set Mantra First", "Set or load a mantra before logging to Text Writer journal.")
            return
        res = export_mc6_snapshot_to_textwriter(self.db, self.engine)
        self.lbl_turbo_info.setText(f"📓 Logged snapshot to Text Writer tab '{res['title']}'.")
        self.journal_logged.emit()

    # ------------------------------------------------------------------
    # Repeat, Auto-Repeat, Turbo & Right-Click Lock State Machine
    # ------------------------------------------------------------------
    def _sync_turbo_btn_visual(self) -> None:
        if self.engine.turbo_enabled:
            self.btn_turbo.setText("🚀 Turbo: ON")
            self.btn_turbo.setStyleSheet("background: #16a34a; color: #ffffff; font-weight: 700;")
        else:
            self.btn_turbo.setText("🚀 Turbo: OFF")
            self.btn_turbo.setStyleSheet("")

    def _start_normal_auto_repeat(self) -> None:
        self._stop_normal_auto_repeat(flush=False)
        self.engine.auto_repeat_state = {
            "startedAt": time.time() * 1000.0,
            "intervalMs": float(self.engine.interval_ms or 1000),
            "op": int(self.engine.operation_value),
            "raw": str(self.engine.per_press_value or "1"),
            "applied": 0,
        }
        self._ar_timer.start()
        self._on_ar_tick()
        self._repeat_lock_mode = "normal"
        self.btn_auto_repeat.setText("Stop Auto Repeat")
        self._update_repeat_btn_style()
        self.flush_to_db()

    def _stop_normal_auto_repeat(self, flush: bool = True) -> None:
        self._ar_timer.stop()
        if self.engine.auto_repeat_state:
            self.engine.reconcile_auto_repeat(time.time() * 1000.0)
            self.engine.auto_repeat_state = None
        if self._repeat_lock_mode == "normal":
            self._repeat_lock_mode = "none"
            self._update_repeat_btn_style()
        self.btn_auto_repeat.setText("Start Auto Repeat")
        if flush:
            self.flush_to_db()

    def trigger_milestone_celebration(self, caption: str = "✨ Hyper Milestone Reached!") -> None:
        if hasattr(self, "_celebrate_banner"):
            self._celebrate_banner.setText(caption)
            self._celebrate_banner.setVisible(True)
            QTimer.singleShot(1400, lambda: self._celebrate_banner.setVisible(False) if hasattr(self, "_celebrate_banner") else None)

    def _on_ar_tick(self) -> None:
        missed = self.engine.reconcile_auto_repeat(time.time() * 1000.0)
        if missed > 0:
            reps = parse_repetition_value(self.engine.per_press_value or "1")["sci"]
            self._record_rate_sample(big_mul(reps, big_from_number(missed)))
            self._refresh_display()
            self._schedule_save()

    def _start_turbo(self) -> None:
        if self._turbo_active or not self.engine.active_mantra:
            return
        self._turbo_active = True
        self._turbo_frames = 0
        self._turbo_started_at = time.time()
        self._turbo_timer.start()

    def _stop_turbo(self) -> None:
        was_active = self._turbo_active
        self._turbo_active = False
        self._turbo_boost_active = False
        self._key_started_turbo = False
        self._turbo_timer.stop()
        if was_active:
            self.engine.credit_turbo_stop_daily(self._turbo_frames)
            elapsed = max(0.1, time.time() - self._turbo_started_at)
            self.lbl_turbo_info.setText(
                f"🚀 Turbo burst: {elapsed:.1f}s ({self._turbo_frames} ticks) — {self.engine.display_count()}"
            )
            self._refresh_history_dropdown()
            self._refresh_display()
            self.flush_to_db()

    def _on_turbo_tick(self) -> None:
        if not self._turbo_active:
            return
        self.engine.apply_turbo_tick(boosting=self._turbo_boost_active)
        self._turbo_frames += 1
        batch_sci = resolve_turbo_batch_sci(self.engine.turbo_speed_value)
        boost = max(1, int(self.engine.turbo_boost_value)) if self._turbo_boost_active else 1
        self._record_rate_sample(big_mul(batch_sci, big_from_number(boost)))
        self._refresh_display()
        if self._turbo_frames % 60 == 0:
            self._schedule_save()

    def _on_hold_tick(self) -> None:
        if self.engine.apply_single_repeat():
            self._record_rate_sample(parse_repetition_value(self.engine.per_press_value or "1")["sci"])
            self._refresh_display()
            self._schedule_save()

    def _stop_all_auto_repeat(self, flush: bool = True) -> None:
        self._hold_timer.stop()
        self._stop_normal_auto_repeat(flush=False)
        self._auto_repeat_using_turbo = False
        self._right_click_boost_lock = False
        self._repeat_lock_mode = "none"
        self._update_repeat_btn_style()
        self._stop_turbo()
        if flush:
            self.flush_to_db()

    def _on_toggle_auto_repeat(self) -> None:
        is_running = bool(self.engine.auto_repeat_state) or self._auto_repeat_using_turbo
        if is_running:
            self._stop_all_auto_repeat()
            return
        if not self.engine.active_mantra:
            self.lbl_turbo_info.setText("Set a mantra first.")
            return
        if self.engine.turbo_enabled:
            self._auto_repeat_using_turbo = True
            self._repeat_lock_mode = "turbo"
            self._start_turbo()
            self.btn_auto_repeat.setText("Stop Auto Repeat")
            self._update_repeat_btn_style()
            self.lbl_turbo_info.setText(
                f"🚀 Auto Repeat running in Turbo mode. Hold Enter/Repeat for {self.engine.turbo_boost_value:,}× boost."
            )
        else:
            self._start_normal_auto_repeat()

    def _on_toggle_turbo(self) -> None:
        self.engine.turbo_enabled = not self.engine.turbo_enabled
        self._sync_turbo_btn_visual()
        if self.engine.turbo_enabled:
            self.lbl_turbo_info.setText("Turbo ON — hold Repeat / Enter / Custom key to blast.")
        else:
            if self._auto_repeat_using_turbo:
                self._stop_all_auto_repeat()
            else:
                self._stop_turbo()
            self.lbl_turbo_info.setText("Turbo OFF — normal repeat speed active.")
        self.flush_to_db()

    def _on_repeat_pressed(self) -> None:
        if self._right_click_boost_lock:
            return
        if self.engine.turbo_enabled:
            if self._turbo_active:
                self._turbo_boost_active = True
                self.lbl_turbo_info.setText(f"🚀 BOOST ×{self.engine.turbo_boost_value:,} ACTIVE")
            else:
                self._start_turbo()
                self._key_started_turbo = True
        else:
            if self.engine.apply_single_repeat():
                self._record_rate_sample(parse_repetition_value(self.engine.per_press_value or "1")["sci"])
                self._refresh_display()
                self._refresh_history_dropdown()
                self._schedule_save()
            self._hold_timer.start()

    def _on_repeat_released(self) -> None:
        if self._right_click_boost_lock:
            return
        self._hold_timer.stop()
        if self._turbo_boost_active:
            self._turbo_boost_active = False
            if self._auto_repeat_using_turbo:
                self.lbl_turbo_info.setText(f"🚀 Auto Repeat running in Turbo mode.")
            return
        if self._auto_repeat_using_turbo:
            return
        if self._key_started_turbo:
            self._key_started_turbo = False
            self._stop_turbo()
        else:
            self.flush_to_db()

    def _on_repeat_right_click(self) -> None:
        """Exact mc6 3-way right-click toggle on Repeat button."""
        if self.engine.turbo_enabled and self._auto_repeat_using_turbo and self._turbo_active:
            self.engine.turbo_enabled = False
            self._auto_repeat_using_turbo = False
            self._right_click_boost_lock = False
            self._turbo_boost_active = False
            self._stop_turbo()
            self._sync_turbo_btn_visual()
            if self.engine.active_mantra:
                self._start_normal_auto_repeat()
                self.lbl_turbo_info.setText("🚀 Switched to NORMAL Auto-Repeat (Right-click for Turbo Boost Lock).")
            return

        if not self.engine.turbo_enabled and self.engine.auto_repeat_state:
            self._stop_normal_auto_repeat(flush=False)
        else:
            self._stop_all_auto_repeat(flush=False)

        self.engine.turbo_enabled = True
        self._sync_turbo_btn_visual()
        if self.engine.active_mantra:
            self._auto_repeat_using_turbo = True
            self._right_click_boost_lock = True
            self._repeat_lock_mode = "turbo"
            self._start_turbo()
            self._turbo_boost_active = True
            self.btn_auto_repeat.setText("Stop Auto Repeat")
            self._update_repeat_btn_style()
            self.lbl_turbo_info.setText(
                f"🚀 Turbo + BOOST ×{self.engine.turbo_boost_value:,} LOCKED (Right-click Repeat for Normal speed)."
            )
        else:
            self.lbl_turbo_info.setText("Turbo mode locked ON — set a mantra to start.")
        self.flush_to_db()

    def eventFilter(self, watched, event) -> bool:
        if self._disposed or not self.isVisible():
            return False
        etype = event.type()
        if etype in (QEvent.KeyPress, QEvent.KeyRelease):
            if event.isAutoRepeat():
                return False
            fw = QApplication.focusWidget()
            if isinstance(fw, _CustomKeyCaptureEdit):
                return False
            in_input = isinstance(fw, QLineEdit) or isinstance(fw, QComboBox)
            key = event.key()
            is_enter = key in (Qt.Key_Return, Qt.Key_Enter)
            is_custom = False
            ck = self.engine.custom_key
            if ck and ck != "Enter":
                name = "Space" if key == Qt.Key_Space else QKeySequence(key).toString()
                if name.lower() == ck.lower() or (event.text() and event.text().lower() == ck.lower()):
                    is_custom = True
            trigger = (is_enter and fw is not self.edit_mantra and not in_input) or (is_custom and not in_input)
            if trigger:
                if etype == QEvent.KeyPress:
                    self._on_repeat_pressed()
                else:
                    self._on_repeat_released()
                return True
        elif etype == QEvent.WindowDeactivate:
            if not self._auto_repeat_using_turbo and not self.engine.auto_repeat_state:
                self._hold_timer.stop()
                if self._turbo_active:
                    self._stop_turbo()
        return super().eventFilter(watched, event)

    def on_workspace_activated(self) -> None:
        if self.engine.auto_repeat_state:
            missed = self.engine.reconcile_auto_repeat(time.time() * 1000.0)
            self._refresh_display()
            if missed > 0:
                self.lbl_turbo_info.setText(f"⚡ Caught up {missed:,} missed ticks.")

    def on_workspace_deactivated(self) -> None:
        self._hold_timer.stop()
        if not self._auto_repeat_using_turbo and self._turbo_active:
            self._stop_turbo()
        self.flush_to_db()

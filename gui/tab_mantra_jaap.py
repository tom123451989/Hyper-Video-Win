"""Mantra Jaap Workspace View for Hyper Set Tools.

Native PySide6 4-theme implementation of the Android Mantra Jaap app:
deity picture upload/resize, editable scrollable mantra text, +1 digital
jaap counter + Spacebar shortcut + gentle sound chime, physical mala
addition (+1, +2, +5, +11, +16, +21, +108 or custom), unified digital +
physical tracking breakdown, multi-mantra & multi-session isolation,
smart undo (single tap or full physical mala), JSON backup import/export
100% compatible with Capacitor Android backups, and SQLite WAL persistence.
"""

from __future__ import annotations

import base64
import datetime
import math
import os
from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal, QTimer, QBuffer, QIODevice, QByteArray, QEvent, QObject, QRectF
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QPixmap, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
    QAbstractButton,
)

from core.database import JobDatabase
from core.mantra_jaap_engine import (
    DEFAULT_MALA_SIZE,
    SoundChimePlayer,
    active_mantra,
    active_session,
    add_physical_malas,
    build_sankalp_heatmap,
    clear_custom_shortcut,
    compute_heatmap_intensity,
    compute_highlighted_line,
    detect_acoustic_beat_peak,
    compute_mala_progress,
    compute_practice_heatmap,
    compute_streak_stats,
    compute_suite_summary,
    create_mantra,
    create_session,
    delete_mantra,
    delete_session,
    export_backup_json,
    format_history_label,
    get_custom_shortcut,
    increment_jaap,
    load_state_from_db,
    record_event,
    reset_active_session,
    save_state_to_db,
    set_ambient_sound,
    set_custom_shortcut,
    set_daily_target,
    set_highlight_every_n,
    set_reader_font_pt,
    set_reader_mode,
    switch_mantra,
    switch_session,
    undo_last_action,
    validate_and_import_backup,
)
from gui.components import (
    FluentCard,
    get_current_theme,
)
from gui.theme import get_theme_tokens, is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets


def _format_display_dt(iso_str: str) -> str:
    """Format an ISO UTC timestamp cleanly to local short display string."""
    if not iso_str:
        return ""
    try:
        cleaned = iso_str.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%b %d, %Y %I:%M %p")
    except Exception:
        return iso_str[:16]


def _encode_deity_image_data_uri(file_path: str) -> str:
    """Load, resize to <= 600px, and encode image cleanly as JPEG base64 data URI."""
    img = QImage(file_path)
    if img.isNull():
        raise ValueError("Selected image format could not be decoded.")
    max_dim = 600
    if max(img.width(), img.height()) > max_dim:
        img = img.scaled(max_dim, max_dim, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    ok = img.save(buf, "JPG", 75)
    buf.close()
    if not ok:
        raise ValueError("Could not compress deity image.")
    b64 = base64.b64encode(bytes(ba)).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _pixmap_from_data_uri(data_uri: str, size: int = 140) -> Optional[QPixmap]:
    """Decode base64 data URI into a cleanly rounded square thumbnail QPixmap."""
    if not data_uri or "base64," not in data_uri:
        return None
    try:
        payload = data_uri.split("base64,", 1)[1]
        raw = base64.b64decode(payload)
        src = QPixmap()
        if not src.loadFromData(raw):
            return None

        scaled = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        x_off = max(0, (scaled.width() - size) // 2)
        y_off = max(0, (scaled.height() - size) // 2)
        cropped = scaled.copy(x_off, y_off, size, size)

        rounded = QPixmap(size, size)
        rounded.fill(Qt.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, size, size, 20, 20)
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, cropped)
        painter.end()
        return rounded
    except Exception:
        return None


class PhysicalMalaDialog(QDialog):
    """Modal dialog for logging completed physical bead malas cleanly."""

    PRESETS = (1, 2, 5, 11, 16, 21, 108)

    def __init__(self, current_count: int, mala_size: int = DEFAULT_MALA_SIZE, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.current_count = max(0, int(current_count))
        self.mala_size = max(1, int(mala_size))
        self.selected_malas = 1
        self.setWindowTitle("Add Physical Mala")
        self.resize(460, 355)
        self._build_ui()
        self._update_preview()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        lbl_title = QLabel("📿 Add Physical Mala")
        lbl_title.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(lbl_title)

        lbl_desc = QLabel(
            f"Enter the number of malas completed with physical beads. Each mala adds {self.mala_size} jaap to your unified session total."
        )
        lbl_desc.setObjectName("CardSub")
        lbl_desc.setWordWrap(True)
        layout.addWidget(lbl_desc)

        # Stepper + Custom integer input
        step_row = QHBoxLayout()
        step_row.setSpacing(8)
        self.btn_minus = QPushButton("−")
        self.btn_minus.setFixedSize(44, 40)
        self.btn_minus.setCursor(Qt.PointingHandCursor)
        self.btn_minus.clicked.connect(lambda: self.spin_malas.setValue(max(1, self.spin_malas.value() - 1)))

        self.spin_malas = QSpinBox()
        self.spin_malas.setRange(1, 100000)
        self.spin_malas.setValue(1)
        self.spin_malas.setMinimumHeight(40)
        self.spin_malas.setAlignment(Qt.AlignCenter)
        self.spin_malas.setStyleSheet(
            "QSpinBox { font-size: 17px; font-weight: 700; } "
            "QSpinBox::up-button, QSpinBox::down-button { width: 0px; border: none; }"
        )
        self.spin_malas.valueChanged.connect(self._update_preview)

        self.btn_plus = QPushButton("＋")
        self.btn_plus.setFixedSize(44, 40)
        self.btn_plus.setCursor(Qt.PointingHandCursor)
        self.btn_plus.clicked.connect(lambda: self.spin_malas.setValue(min(100000, self.spin_malas.value() + 1)))

        step_row.addWidget(self.btn_minus)
        step_row.addWidget(self.spin_malas, 1)
        step_row.addWidget(self.btn_plus)
        layout.addLayout(step_row)

        # Quick preset chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self.chip_buttons: list[tuple[int, QPushButton]] = []
        for val in self.PRESETS:
            b = QPushButton(f"+{val}")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _, v=val: self.spin_malas.setValue(v))
            chips_row.addWidget(b)
            self.chip_buttons.append((val, b))
        layout.addLayout(chips_row)

        # Live calculation preview card
        preview_card = QFrame()
        preview_card.setObjectName("NestedOptionsFrame")
        preview_card.setMinimumHeight(74)
        p_layout = QVBoxLayout(preview_card)
        p_layout.setContentsMargins(14, 12, 14, 12)
        p_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Jaap to add:"), 1)
        accent = "#3AA0FF" if is_dark_theme(get_current_theme()) else "#005A9E"
        self.lbl_add_preview = QLabel("+108 jaap")
        self.lbl_add_preview.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {accent};")
        row1.addWidget(self.lbl_add_preview)
        p_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("New unified total:"), 1)
        self.lbl_total_preview = QLabel("108 jaap")
        self.lbl_total_preview.setStyleSheet("font-size: 13px; font-weight: 700;")
        row2.addWidget(self.lbl_total_preview)
        p_layout.addLayout(row2)
        layout.addWidget(preview_card)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_confirm = QPushButton("Add to Count")
        self.btn_confirm.setObjectName("PrimaryBtn")
        self.btn_confirm.setCursor(Qt.PointingHandCursor)
        self.btn_confirm.clicked.connect(self._on_confirm)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_confirm)
        layout.addLayout(btn_row)

    def _update_preview(self) -> None:
        val = self.spin_malas.value()
        to_add = val * self.mala_size
        new_tot = self.current_count + to_add
        self.lbl_add_preview.setText(f"+{to_add:,} jaap ({val} × {self.mala_size})")
        self.lbl_total_preview.setText(f"{new_tot:,} jaap")
        for chip_val, btn in self.chip_buttons:
            btn.setChecked(chip_val == val)

    def _on_confirm(self) -> None:
        self.selected_malas = self.spin_malas.value()
        self.accept()


class MantraHeatmapWidget(QWidget):
    """Interactive 52-week x 7-day GitHub-style QPainter practice intensity grid."""

    _DARK_COLORS = ("#1E293B", "#0E4429", "#006D32", "#26A641", "#39D353")
    _LIGHT_COLORS = ("#E2E8F0", "#9BE9A8", "#40C463", "#30A14E", "#216E39")

    def __init__(self, entries: Optional[List[Any]] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._entries: List[Tuple[str, int]] = []
        self._cell_rects: List[Tuple[QRectF, str, int]] = []
        self._max_count: int = 0
        self.setMouseTracking(True)
        self.setMinimumSize(360, 128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.set_data(entries or [])

    def set_data(self, entries: List[Any]) -> None:
        normalized: List[Tuple[str, int]] = []
        for item in entries:
            if isinstance(item, dict):
                normalized.append((str(item.get("date") or ""), max(0, int(item.get("count") or 0))))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                normalized.append((str(item[0]), max(0, int(item[1] or 0))))
        self._entries = normalized
        self._max_count = max((c for _, c in self._entries), default=0)
        self._cell_rects = []
        self.update()

    @staticmethod
    def _intensity_level(count: int, max_count: int) -> int:
        return compute_heatmap_intensity(count, max_count)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        tokens = get_theme_tokens(get_current_theme())
        dark = is_dark_theme(tokens.key)
        palette = self._DARK_COLORS if dark else self._LIGHT_COLORS
        border_empty = QColor("#2D3B52") if dark else QColor("#CBD5E1")
        label_color = QColor(tokens.text_muted)

        self._cell_rects = []
        if not self._entries:
            painter.setPen(label_color)
            painter.drawText(self.rect(), Qt.AlignCenter, "No practice data available.")
            painter.end()
            return

        try:
            start_date = datetime.date.fromisoformat(self._entries[0][0])
        except ValueError:
            start_date = datetime.date.today() - datetime.timedelta(days=len(self._entries) - 1)
        start_wd = start_date.weekday()
        num_cols = max(1, (start_wd + len(self._entries) - 1) // 7 + 1)

        left_pad = 34.0
        right_pad = 12.0
        top_pad = 22.0
        bottom_pad = 26.0
        gap = 3.0
        avail_w = max(120.0, self.width() - left_pad - right_pad)
        avail_h = max(70.0, self.height() - top_pad - bottom_pad)
        cell = max(6.0, min(14.0, (avail_w - gap * (num_cols - 1)) / num_cols, (avail_h - gap * 6) / 7.0))
        step = cell + gap

        font = QFont(self.font())
        font.setPointSize(8)
        painter.setFont(font)

        # Weekday labels (Mon, Wed, Fri)
        painter.setPen(label_color)
        for row_idx, day_lbl in ((0, "Mon"), (2, "Wed"), (4, "Fri")):
            y = top_pad + row_idx * step
            painter.drawText(QRectF(0, y, left_pad - 6, cell + 2), Qt.AlignRight | Qt.AlignVCenter, day_lbl)

        # Grid cells + Month headers
        last_month_x = -999.0
        prev_month = -1
        for i, (d_str, count) in enumerate(self._entries):
            col = (start_wd + i) // 7
            row = (start_wd + i) % 7
            x = left_pad + col * step
            y = top_pad + row * step

            cur_date = start_date + datetime.timedelta(days=i)
            if cur_date.month != prev_month:
                prev_month = cur_date.month
                if x - last_month_x >= 28.0:
                    painter.setPen(label_color)
                    painter.drawText(QRectF(x, 2, 36, 16), Qt.AlignLeft | Qt.AlignVCenter, cur_date.strftime("%b"))
                    last_month_x = x

            lvl = self._intensity_level(count, self._max_count)
            rect = QRectF(x, y, cell, cell)
            painter.setBrush(QColor(palette[lvl]))
            painter.setPen(border_empty if lvl == 0 else Qt.NoPen)
            painter.drawRoundedRect(rect, 2.5, 2.5)
            self._cell_rects.append((rect, d_str, count))

        # Bottom-right intensity legend
        legend_y = top_pad + 7 * step + 6.0
        legend_box = 10.0
        legend_w = 5 * (legend_box + 3.0) + 74.0
        lx = max(left_pad, left_pad + num_cols * step - legend_w)
        painter.setPen(label_color)
        painter.drawText(QRectF(lx, legend_y - 1, 30, 14), Qt.AlignLeft | Qt.AlignVCenter, "Less")
        cx = lx + 32.0
        for lvl, col_hex in enumerate(palette):
            r = QRectF(cx + lvl * (legend_box + 3.0), legend_y + 1, legend_box, legend_box)
            painter.setBrush(QColor(col_hex))
            painter.setPen(border_empty if lvl == 0 else Qt.NoPen)
            painter.drawRoundedRect(r, 2.0, 2.0)
        painter.setPen(label_color)
        painter.drawText(QRectF(cx + 5 * (legend_box + 3.0) + 2, legend_y - 1, 34, 14), Qt.AlignLeft | Qt.AlignVCenter, "More")
        painter.end()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        for rect, d_str, count in self._cell_rects:
            if rect.contains(pos):
                QToolTip.showText(event.globalPosition().toPoint(), f"{d_str}: {count:,} jaap", self)
                return
        QToolTip.hideText()
        super().mouseMoveEvent(event)


class MantraHeatmapDialog(QDialog):
    """365-Day Yearly Sankalp Practice Heatmap modal dialog."""

    def __init__(
        self,
        entries: List[Tuple[str, int]],
        title: str = "365-Day Practice Heatmap",
        subtitle: str = "Combined daily jaap activity over the past year.",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(860, 320)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)

        lbl_h = QLabel(f"📅 {title}")
        lbl_h.setStyleSheet("font-size: 18px; font-weight: 800;")
        lay.addWidget(lbl_h)

        lbl_sub = QLabel(subtitle)
        lbl_sub.setObjectName("CardSub")
        lbl_sub.setWordWrap(True)
        lay.addWidget(lbl_sub)

        total_count = sum(c for _, c in entries)
        active_days = sum(1 for _, c in entries if c > 0)
        best_date, best_count = max(entries, key=lambda item: item[1], default=("—", 0))
        best_txt = f"{best_count:,} ({best_date})" if best_count > 0 else "0"

        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        for cap, val in (
            ("365-DAY TOTAL", f"{total_count:,}"),
            ("ACTIVE DAYS", f"{active_days} / {len(entries)}"),
            ("BEST DAY", best_txt),
        ):
            _, chip = MantraJaapWorkspace._make_summary_chip(cap, val)
            stats_row.addWidget(chip, 1)
        lay.addLayout(stats_row)

        card = QFrame()
        card.setObjectName("NestedOptionsFrame")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(12, 10, 12, 10)
        self.heatmap = MantraHeatmapWidget(entries, parent=card)
        c_lay.addWidget(self.heatmap)
        lay.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_close = QPushButton("Close")
        btn_close.setObjectName("PrimaryBtn")
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)


class FloatingMantraMiniWindow(QWidget):
    """Compact always-on-top mini pill v2 synced live with MantraJaapWorkspace."""

    count_triggered = Signal()
    mute_toggled = Signal(bool)
    drone_toggled = Signal(bool)

    def __init__(self, parent_workspace: "MantraJaapWorkspace"):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setWindowTitle("Mantra Jaap Mini Pill")
        self.resize(272, 186)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)

        self.lbl_mini_title = QLabel("Mantra Jaap")
        self.lbl_mini_title.setAlignment(Qt.AlignCenter)
        self.lbl_mini_title.setStyleSheet("font-size: 12px; font-weight: 700;")
        lay.addWidget(self.lbl_mini_title)

        self.lbl_mini_count = QLabel("0")
        self.lbl_mini_count.setAlignment(Qt.AlignCenter)
        self.lbl_mini_count.setStyleSheet("font-size: 28px; font-weight: 800;")
        lay.addWidget(self.lbl_mini_count)

        self.lbl_mini_sankalp = QLabel("Today: 0")
        self.lbl_mini_sankalp.setAlignment(Qt.AlignCenter)
        self.lbl_mini_sankalp.setObjectName("CardSub")
        self.lbl_mini_sankalp.setStyleSheet("font-size: 11px; font-weight: 600;")
        lay.addWidget(self.lbl_mini_sankalp)

        self.mini_sankalp_bar = QProgressBar()
        self.mini_sankalp_bar.setRange(0, 100)
        self.mini_sankalp_bar.setValue(0)
        self.mini_sankalp_bar.setTextVisible(False)
        self.mini_sankalp_bar.setFixedHeight(5)
        lay.addWidget(self.mini_sankalp_bar)

        self.btn_mini_count = QPushButton("＋ COUNT (+1)")
        self.btn_mini_count.setObjectName("PrimaryBtn")
        self.btn_mini_count.setMinimumHeight(34)
        self.btn_mini_count.setCursor(Qt.PointingHandCursor)
        self.btn_mini_count.clicked.connect(self.count_triggered.emit)
        lay.addWidget(self.btn_mini_count)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self.btn_mini_mute = QPushButton("🔔 Sound")
        self.btn_mini_mute.setCheckable(True)
        self.btn_mini_mute.setCursor(Qt.PointingHandCursor)
        self.btn_mini_mute.toggled.connect(self.mute_toggled.emit)
        ctrl_row.addWidget(self.btn_mini_mute, 1)

        self.btn_mini_drone = QPushButton("🕉️ Drone")
        self.btn_mini_drone.setCheckable(True)
        self.btn_mini_drone.setCursor(Qt.PointingHandCursor)
        self.btn_mini_drone.toggled.connect(self.drone_toggled.emit)
        ctrl_row.addWidget(self.btn_mini_drone, 1)
        lay.addLayout(ctrl_row)

    def sync_display(
        self,
        title: str,
        count: int,
        malas: int,
        today_count: int = 0,
        daily_target: int = 0,
        drone_on: bool = False,
        muted: bool = False,
    ) -> None:
        self.lbl_mini_title.setText(f"{title} • {malas} malas")
        self.lbl_mini_count.setText(f"{count:,}")
        if daily_target > 0:
            pct = min(100, int(round((today_count / float(daily_target)) * 100.0)))
            self.lbl_mini_sankalp.setText(f"Sankalp: {today_count:,} / {daily_target:,} ({pct}%)")
            self.mini_sankalp_bar.setValue(pct)
        else:
            self.lbl_mini_sankalp.setText(f"Today: {today_count:,}")
            self.mini_sankalp_bar.setValue(0)
        self.btn_mini_mute.blockSignals(True)
        self.btn_mini_mute.setChecked(bool(muted))
        self.btn_mini_mute.setText("🔇 Muted" if muted else "🔔 Sound")
        self.btn_mini_mute.blockSignals(False)
        self.btn_mini_drone.blockSignals(True)
        self.btn_mini_drone.setChecked(bool(drone_on))
        self.btn_mini_drone.setText("🕉️ Drone: ON" if drone_on else "🕉️ Drone")
        self.btn_mini_drone.blockSignals(False)


MantraMiniPill = FloatingMantraMiniWindow


class _MilestoneCelebrationOverlay(QWidget):
    """60fps transparent golden lotus/petal celebration overlay when Sankalp reaches 100%."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._progress: float = 0.0
        self._caption: str = "🌸 Sankalp Complete!"
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def fire(self, caption: str = "🌸 Sankalp Complete!") -> None:
        self._caption = caption
        self._progress = 0.0
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._timer.start()

    def _tick(self) -> None:
        self._progress += 0.03
        if self._progress >= 1.0:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, _event) -> None:
        if not self.isVisible():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        alpha = max(0, min(255, int(235 * (1.0 - self._progress))))
        radius = 40.0 + self._progress * min(self.width(), self.height()) * 0.35
        for i in range(12):
            ang = (2.0 * math.pi * i) / 12.0 + self._progress * 1.4
            px = cx + math.cos(ang) * radius
            py = cy + math.sin(ang) * radius
            col = QColor("#F59E0B" if i % 2 == 0 else "#38BDF8")
            col.setAlpha(alpha)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QRectF(px - 6, py - 6, 12, 12))
        badge_col = QColor(15, 23, 42, min(220, alpha + 20))
        box = QRectF(cx - 150, cy - 28, 300, 56)
        p.setBrush(badge_col)
        p.drawRoundedRect(box, 14, 14)
        txt_col = QColor("#FDE68A")
        txt_col.setAlpha(min(255, alpha + 40))
        p.setPen(txt_col)
        p.setFont(QFont("Segoe UI", 14, QFont.Bold))
        p.drawText(box, Qt.AlignCenter, self._caption)
        p.end()



class MantraJaapWorkspace(QWidget):
    """Complete Windows 11 Fluent UI Workspace for Mantra Jaap."""

    switch_home_requested = Signal()
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()

    def __init__(self, db: Optional[JobDatabase] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.state = load_state_from_db(self.db)
        self.chime = SoundChimePlayer()
        self._is_loading_ui = False

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(120)
        self._save_timer.timeout.connect(self.save_now)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(2600)
        self._toast_timer.timeout.connect(self._clear_status_toast)

        self._accent_hex = "#60CDFF" if is_dark_theme(get_current_theme()) else "#005A9E"
        self._capturing_custom_key = False
        self._mini_window: Optional[FloatingMantraMiniWindow] = None
        self.chime.set_custom_chimes(
            self.state.get("customTapChimePath", ""),
            self.state.get("customMalaChimePath", ""),
        )
        self._build_ui()
        self.setFocusPolicy(Qt.ClickFocus)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.update_theme_ui(get_current_theme())
        self._refresh_all_ui()

    def _stop_capture_custom_key(self) -> None:
        self._capturing_custom_key = False
        if hasattr(self, "btn_map_key"):
            self.btn_map_key.setText("🎯 Map Key")
            self.btn_map_key.setObjectName("")
            self.btn_map_key.style().unpolish(self.btn_map_key)
            self.btn_map_key.style().polish(self.btn_map_key)

    def _start_capture_custom_key(self) -> None:
        if self._capturing_custom_key:
            self._stop_capture_custom_key()
            return
        self._capturing_custom_key = True
        self.btn_map_key.setText("Press Key... (Esc)")
        self.btn_map_key.setObjectName("PrimaryBtn")
        self.btn_map_key.style().unpolish(self.btn_map_key)
        self.btn_map_key.style().polish(self.btn_map_key)
        self.setFocus()
        self.show_toast("Press any keyboard key to map as +1 shortcut (Esc cancels)")

    def _on_clear_custom_key(self) -> None:
        self._stop_capture_custom_key()
        clear_custom_shortcut(self.state)
        self.save_now()
        self._refresh_shortcut_ui()
        self.show_toast("Custom key cleared — Spacebar active")

    @staticmethod
    def _format_qt_key_label(key_code: int, event_text: str = "") -> str:
        if key_code in (Qt.Key_Return, Qt.Key_Enter):
            return "Enter"
        if key_code == Qt.Key_Backspace:
            return "Backspace"
        if key_code == Qt.Key_Tab:
            return "Tab"
        seq = QKeySequence(key_code).toString(QKeySequence.NativeText).strip()
        if seq:
            return seq
        cleaned = (event_text or "").strip().upper()
        return cleaned if cleaned else f"Key {key_code}"

    def _is_custom_key_match(self, key_code: int) -> bool:
        custom_code, _ = get_custom_shortcut(self.state)
        if custom_code is None:
            return False
        if key_code == custom_code:
            return True
        if custom_code in (Qt.Key_Return, Qt.Key_Enter) and key_code in (Qt.Key_Return, Qt.Key_Enter):
            return True
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        win = self.window()
        mini = self._mini_window
        is_mini = bool(
            mini is not None
            and mini.isVisible()
            and isinstance(watched, QWidget)
            and (watched is mini or mini.isAncestorOf(watched))
        )
        is_main = bool(
            self.isVisible()
            and isinstance(watched, QWidget)
            and win is not None
            and (watched is win or win.isAncestorOf(watched))
        )
        if not is_main and not is_mini:
            if not self.isVisible() and self._capturing_custom_key:
                self._stop_capture_custom_key()
            return False

        if QApplication.activeModalWidget() is not None:
            return False

        if self._capturing_custom_key and is_main:
            if event.type() == QEvent.ShortcutOverride:
                event.accept()
                return True
            if event.type() == QEvent.KeyPress:
                k = int(event.key())
                if k in (
                    int(Qt.Key_Shift),
                    int(Qt.Key_Control),
                    int(Qt.Key_Alt),
                    int(Qt.Key_AltGr),
                    int(Qt.Key_Meta),
                    int(Qt.Key_unknown),
                ):
                    return True
                if k == int(Qt.Key_Escape):
                    self._stop_capture_custom_key()
                    self.show_toast("Key mapping cancelled")
                    return True
                if k == int(Qt.Key_Space):
                    self.show_toast("Space is always active for +1! Press another key (Esc cancels)")
                    return True
                label = self._format_qt_key_label(k, event.text())
                set_custom_shortcut(self.state, k, label)
                self.save_now()
                self._stop_capture_custom_key()
                self._refresh_shortcut_ui()
                self.show_toast(f"Mapped '{label}' + Space to count +1")
                return True

        if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
            mods = event.modifiers()
            if mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
                return False
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QSpinBox, QComboBox)):
                return False
            if isinstance(fw, (QPlainTextEdit, QTextEdit)) and not fw.isReadOnly():
                return False

            k = int(event.key())
            if self._is_custom_key_match(k):
                self._on_count_clicked()
                event.accept()
                return True
            if k == int(Qt.Key_Space) and not isinstance(fw, QAbstractButton):
                self._on_count_clicked()
                event.accept()
                return True

        return False

    def hideEvent(self, event) -> None:
        if self._capturing_custom_key:
            self._stop_capture_custom_key()
        super().hideEvent(event)

    def keyPressEvent(self, event) -> None:
        super().keyPressEvent(event)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=self._go_home,
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        # Scrollable Workspace Area (no 240px duplicate nav_rail)
        scroll = QScrollArea()
        scroll.setObjectName("MantraScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setObjectName("MantraScrollHost")
        scroll.setStyleSheet(
            "QScrollArea#MantraScroll { background: transparent; border: none; } "
            "QWidget#MantraScrollHost { background: transparent; }"
        )

        content_widget = QWidget()
        content_widget.setObjectName("MantraScrollHost")
        c_layout = QVBoxLayout(content_widget)
        c_layout.setContentsMargins(18, 16, 18, 20)
        c_layout.setSpacing(12)

        # Top Practice Bar + Status Toast
        top_hdr = QHBoxLayout()
        top_hdr.setSpacing(8)
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(2)
        self.lbl_eyebrow = QLabel("YOUR PERSONAL PRACTICE  •  SAVES AUTOMATICALLY")
        self.lbl_eyebrow.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_eyebrow.setStyleSheet(f"font-size: 10px; letter-spacing: 1.5px; font-weight: 700; color: {self._accent_hex};")
        lbl_main_title = QLabel("Mantra Jaap")
        lbl_main_title.setStyleSheet("font-size: 24px; font-weight: 800;")
        hdr_text.addWidget(self.lbl_eyebrow)
        hdr_text.addWidget(lbl_main_title)
        top_hdr.addLayout(hdr_text, 1)

        self.lbl_toast = QLabel("")
        self.lbl_toast.setStyleSheet(
            "font-size: 12px; font-weight: 600; color: #3AA0FF; padding: 6px 10px;"
        )
        self.lbl_toast.setVisible(False)
        top_hdr.addWidget(self.lbl_toast)

        self.lbl_sidebar_mala = QLabel("📿 0 malas • Space = +1")
        self.lbl_sidebar_mala.setStyleSheet("color: #60CDFF; font-size: 11px; padding: 4px 10px; font-weight: 600;")
        top_hdr.addWidget(self.lbl_sidebar_mala)

        self.btn_import_json = QPushButton("📥 Import JSON")
        self.btn_import_json.setFocusPolicy(Qt.NoFocus)
        self.btn_import_json.setCursor(Qt.PointingHandCursor)
        self.btn_import_json.setToolTip("Import Android Capacitor or Desktop JSON backup")
        self.btn_import_json.clicked.connect(self.import_backup)
        top_hdr.addWidget(self.btn_import_json)
        self.btn_sidebar_import = self.btn_import_json

        self.btn_export_json = QPushButton("📤 Export JSON")
        self.btn_export_json.setFocusPolicy(Qt.NoFocus)
        self.btn_export_json.setCursor(Qt.PointingHandCursor)
        self.btn_export_json.setToolTip("Export Android-compatible JSON backup")
        self.btn_export_json.clicked.connect(self.export_backup)
        top_hdr.addWidget(self.btn_export_json)
        self.btn_sidebar_export = self.btn_export_json

        self.btn_options = QPushButton("⚙️ Options")
        self.btn_options.setFocusPolicy(Qt.NoFocus)
        self.btn_options.setCursor(Qt.PointingHandCursor)
        self.btn_options.setToolTip("Delete current mantra/session or adjust mala size")
        self.btn_options.clicked.connect(self._open_manage_options)
        top_hdr.addWidget(self.btn_options)

        self.btn_toggle_mini = QPushButton("🪟 Mini")
        self.btn_toggle_mini.setFocusPolicy(Qt.NoFocus)
        self.btn_toggle_mini.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_mini.setToolTip("Open always-on-top compact floating Jaap counter window")
        self.btn_toggle_mini.clicked.connect(self.toggle_mini_window)
        top_hdr.addWidget(self.btn_toggle_mini)

        self.btn_custom_chime = QPushButton("🔔 Chime")
        self.btn_custom_chime.setFocusPolicy(Qt.NoFocus)
        self.btn_custom_chime.setCursor(Qt.PointingHandCursor)
        self.btn_custom_chime.setToolTip("Choose custom .wav audio files for tap & 108-mala completion chimes")
        self.btn_custom_chime.clicked.connect(self._configure_custom_chimes)
        top_hdr.addWidget(self.btn_custom_chime)

        self.btn_heatmap = QPushButton("📅 Heatmap")
        self.btn_heatmap.setFocusPolicy(Qt.NoFocus)
        self.btn_heatmap.setCursor(Qt.PointingHandCursor)
        self.btn_heatmap.setToolTip("View 365-day yearly Sankalp practice heatmap")
        self.btn_heatmap.clicked.connect(self._on_open_heatmap)
        top_hdr.addWidget(self.btn_heatmap)

        self.btn_reader_mode = QPushButton("📖 Read View")
        self.btn_reader_mode.setCheckable(True)
        self.btn_reader_mode.setFocusPolicy(Qt.NoFocus)
        self.btn_reader_mode.setCursor(Qt.PointingHandCursor)
        self.btn_reader_mode.setToolTip("Show complete Mantra text clearly on the left while tracking count on the right")
        self.btn_reader_mode.toggled.connect(self._on_reader_mode_toggled)
        top_hdr.addWidget(self.btn_reader_mode)

        c_layout.addLayout(top_hdr)

        # 2-Column Responsive Top Cards: Mantra Details (Left) & Live Counter (Right)
        self.top_split = QHBoxLayout()
        self.top_split.setSpacing(12)

        # ---- Left Card: Mantra Picker, Deity Picture, Name, Mantra Text ----
        self.card_mantra = FluentCard(
            "🪔 Mantra & Deity Picture",
            "Select, create, or edit mantras cleanly."
        )
        card_mantra = self.card_mantra
        card_mantra.setMinimumWidth(0)
        card_mantra.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        pick_row = QHBoxLayout()
        pick_row.setSpacing(8)
        self.combo_mantra = QComboBox()
        self.combo_mantra.setMinimumHeight(36)
        self.combo_mantra.currentIndexChanged.connect(self._on_mantra_selected)
        self.btn_new_mantra = QPushButton("＋ New Mantra")
        self.btn_new_mantra.setFocusPolicy(Qt.NoFocus)
        self.btn_new_mantra.setCursor(Qt.PointingHandCursor)
        self.btn_new_mantra.clicked.connect(self._on_new_mantra)
        pick_row.addWidget(self.combo_mantra, 1)
        pick_row.addWidget(self.btn_new_mantra)
        card_mantra.add_layout(pick_row)

        # Reader View Controls Bar (shown in full-height Read View)
        self.reader_bar = QFrame()
        self.reader_bar.setObjectName("NestedOptionsFrame")
        rb_lay = QHBoxLayout(self.reader_bar)
        rb_lay.setContentsMargins(10, 6, 10, 6)
        rb_lay.setSpacing(6)
        self.lbl_reader_title = QLabel("My first mantra")
        self.lbl_reader_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_reader_title.setWordWrap(True)
        self.lbl_reader_title.setStyleSheet(f"font-size: 14px; font-weight: 800; color: {self._accent_hex};")
        rb_lay.addWidget(self.lbl_reader_title, 1)

        self.btn_reader_font_down = QPushButton("A−")
        self.btn_reader_font_down.setFocusPolicy(Qt.NoFocus)
        self.btn_reader_font_down.setCursor(Qt.PointingHandCursor)
        self.btn_reader_font_down.setStyleSheet("padding: 3px 8px; font-weight: 700;")
        self.btn_reader_font_down.setToolTip("Decrease Mantra reading font size")
        self.btn_reader_font_down.clicked.connect(lambda: self._adjust_reader_font(-1))
        rb_lay.addWidget(self.btn_reader_font_down)

        self.lbl_reader_font = QLabel("15pt")
        self.lbl_reader_font.setStyleSheet("font-size: 11px; font-weight: 700;")
        rb_lay.addWidget(self.lbl_reader_font)

        self.btn_reader_font_up = QPushButton("A+")
        self.btn_reader_font_up.setFocusPolicy(Qt.NoFocus)
        self.btn_reader_font_up.setCursor(Qt.PointingHandCursor)
        self.btn_reader_font_up.setStyleSheet("padding: 3px 8px; font-weight: 700;")
        self.btn_reader_font_up.setToolTip("Increase Mantra reading font size")
        self.btn_reader_font_up.clicked.connect(lambda: self._adjust_reader_font(1))
        rb_lay.addWidget(self.btn_reader_font_up)

        self.combo_line_tracker = QComboBox()
        self.combo_line_tracker.setFocusPolicy(Qt.NoFocus)
        self.combo_line_tracker.setToolTip("Highlight current verse line every N jaap counts")
        for lbl, n_val in (
            ("Highlight: Off", 0),
            ("Highlight: Every 1", 1),
            ("Highlight: Every 2", 2),
            ("Highlight: Every 3", 3),
            ("Highlight: Every 5", 5),
            ("Highlight: Every 10", 10),
        ):
            self.combo_line_tracker.addItem(lbl, n_val)
        self.combo_line_tracker.currentIndexChanged.connect(self._on_line_tracker_changed)
        rb_lay.addWidget(self.combo_line_tracker)

        self.btn_exit_reader = QPushButton("✏️ Edit")
        self.btn_exit_reader.setFocusPolicy(Qt.NoFocus)
        self.btn_exit_reader.setCursor(Qt.PointingHandCursor)
        self.btn_exit_reader.setStyleSheet("padding: 3px 10px; font-weight: 600;")
        self.btn_exit_reader.setToolTip("Switch back to Edit Setup view (show deity picture & history)")
        self.btn_exit_reader.clicked.connect(lambda: self.btn_reader_mode.setChecked(False))
        rb_lay.addWidget(self.btn_exit_reader)
        self.reader_bar.setVisible(False)
        card_mantra.add_widget(self.reader_bar)

        # Deity Picture Top Center (collapses cleanly in Read View)
        self.deity_section = QWidget()
        deity_wrap = QVBoxLayout(self.deity_section)
        deity_wrap.setContentsMargins(0, 0, 0, 0)
        deity_wrap.setAlignment(Qt.AlignCenter)
        deity_wrap.setSpacing(6)
        self.btn_deity_image = QPushButton("＋\nUpload Deity\nPicture")
        self.btn_deity_image.setFixedSize(140, 140)
        self.btn_deity_image.setCursor(Qt.PointingHandCursor)
        self.btn_deity_image.setStyleSheet(
            "border: 2px dashed rgba(130, 160, 210, 0.45); border-radius: 22px; font-weight: 600; font-size: 12px;"
        )
        self.btn_deity_image.clicked.connect(self._on_deity_image_clicked)
        lbl_deity_hint = QLabel("Deity picture · top center · click to change")
        lbl_deity_hint.setObjectName("CardSub")
        lbl_deity_hint.setWordWrap(True)
        lbl_deity_hint.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lbl_deity_hint.setAlignment(Qt.AlignCenter)
        deity_wrap.addWidget(self.btn_deity_image, 0, Qt.AlignCenter)
        deity_wrap.addWidget(lbl_deity_hint)
        card_mantra.add_widget(self.deity_section)

        self.name_section = QWidget()
        ns_lay = QVBoxLayout(self.name_section)
        ns_lay.setContentsMargins(0, 0, 0, 0)
        ns_lay.setSpacing(4)
        lbl_name = QLabel("MANTRA / DEITY NAME")
        lbl_name.setObjectName("CardSub")
        lbl_name.setStyleSheet("font-size: 11px; font-weight: 700;")
        self.edit_mantra_name = QLineEdit()
        self.edit_mantra_name.setMaxLength(100)
        self.edit_mantra_name.setPlaceholderText("e.g. Shri Narasimha mantra")
        self.edit_mantra_name.textChanged.connect(self._on_mantra_name_changed)
        ns_lay.addWidget(lbl_name)
        ns_lay.addWidget(self.edit_mantra_name)
        card_mantra.add_widget(self.name_section)

        self.lbl_mantra_text_cap = QLabel("MANTRA TEXT")
        self.lbl_mantra_text_cap.setObjectName("CardSub")
        self.lbl_mantra_text_cap.setStyleSheet("font-size: 11px; font-weight: 700;")
        self.edit_mantra_text = QPlainTextEdit()
        self.edit_mantra_text.setPlaceholderText("Enter or paste your mantra here...")
        self.edit_mantra_text.setMinimumHeight(140)
        self.edit_mantra_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.edit_mantra_text.textChanged.connect(self._on_mantra_text_changed)
        card_mantra.add_widget(self.lbl_mantra_text_cap)
        card_mantra._layout.addWidget(self.edit_mantra_text, 1)

        self.top_split.addWidget(card_mantra, 1)

        # ---- Right Card: Session Picker + Unified Counter Panel ----
        card_counter = FluentCard(
            "📿 Live Jaap & Mala Counter",
            "Isolated sessions with Digital + Physical Bead counting."
        )
        card_counter.setMinimumWidth(0)
        card_counter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        sess_row = QHBoxLayout()
        sess_row.setSpacing(8)
        self.combo_session = QComboBox()
        self.combo_session.setMinimumHeight(36)
        self.combo_session.currentIndexChanged.connect(self._on_session_selected)
        self.btn_new_session = QPushButton("＋ Session")
        self.btn_new_session.setCursor(Qt.PointingHandCursor)
        self.btn_new_session.clicked.connect(self._on_new_session)
        sess_row.addWidget(self.combo_session, 1)
        sess_row.addWidget(self.btn_new_session)
        card_counter.add_layout(sess_row)

        # Counter Panel Frame
        counter_box = QFrame()
        counter_box.setObjectName("NestedOptionsFrame")
        cb_layout = QVBoxLayout(counter_box)
        cb_layout.setContentsMargins(12, 12, 12, 12)
        cb_layout.setSpacing(8)

        lbl_tot_cap = QLabel("SESSION TOTAL JAAP")
        lbl_tot_cap.setObjectName("CardSub")
        lbl_tot_cap.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        lbl_tot_cap.setAlignment(Qt.AlignCenter)
        lbl_tot_cap.setStyleSheet("font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        cb_layout.addWidget(lbl_tot_cap)

        self.lbl_count_display = QLabel("0")
        self.lbl_count_display.setAlignment(Qt.AlignCenter)
        self.lbl_count_display.setStyleSheet("font-size: 48px; font-weight: 800; padding: 2px 0;")
        cb_layout.addWidget(self.lbl_count_display)

        # Mala progress row & bar
        self.mala_info_widget = QWidget()
        mala_v = QVBoxLayout(self.mala_info_widget)
        mala_v.setContentsMargins(0, 0, 0, 0)
        mala_v.setSpacing(6)

        mala_hdr = QHBoxLayout()
        self.lbl_malas_done = QLabel("0 malas")
        self.lbl_malas_done.setObjectName("CardSub")
        self.lbl_malas_done.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_mala_bead = QLabel("0 / 108 beads")
        self.lbl_mala_bead.setObjectName("CardSub")
        self.lbl_mala_bead.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_mala_bead.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        mala_hdr.addWidget(self.lbl_malas_done, 1)
        mala_hdr.addWidget(self.lbl_mala_bead, 1)
        mala_v.addLayout(mala_hdr)

        self.mala_progress = QProgressBar()
        self.mala_progress.setRange(0, 108)
        self.mala_progress.setValue(0)
        self.mala_progress.setTextVisible(False)
        self.mala_progress.setFixedHeight(8)
        mala_v.addWidget(self.mala_progress)

        self.lbl_breakdown = QLabel("")
        self.lbl_breakdown.setAlignment(Qt.AlignCenter)
        self.lbl_breakdown.setStyleSheet("font-size: 12px; font-weight: 600; color: #3AA0FF;")
        self.lbl_breakdown.setVisible(False)
        mala_v.addWidget(self.lbl_breakdown)

        cb_layout.addWidget(self.mala_info_widget)

        # Big +1 Count Button
        self.btn_count = QPushButton("＋ COUNT JAAP (+1)")
        self.btn_count.setObjectName("PrimaryBtn")
        self.btn_count.setMinimumHeight(56)
        self.btn_count.setFocusPolicy(Qt.NoFocus)
        self.btn_count.setCursor(Qt.PointingHandCursor)
        self.btn_count.setStyleSheet("font-size: 15px; font-weight: 800; padding: 8px 12px;")
        self.btn_count.clicked.connect(self._on_count_clicked)
        cb_layout.addWidget(self.btn_count)

        # Physical Mala Button
        self.btn_add_physical_mala = QPushButton("📿 ＋ Physical Mala (108)")
        self.btn_add_physical_mala.setMinimumHeight(42)
        self.btn_add_physical_mala.setCursor(Qt.PointingHandCursor)
        self.btn_add_physical_mala.setStyleSheet("font-weight: 700; font-size: 13px; padding: 6px 12px;")
        self.btn_add_physical_mala.clicked.connect(self._on_add_physical_mala)
        cb_layout.addWidget(self.btn_add_physical_mala)

        # Undo + Reset Row
        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        self.btn_undo = QPushButton("↶ Undo")
        self.btn_undo.setMinimumHeight(38)
        self.btn_undo.setCursor(Qt.PointingHandCursor)
        self.btn_undo.clicked.connect(self._on_undo_clicked)

        self.btn_reset = QPushButton("Reset session")
        self.btn_reset.setObjectName("DangerBtn")
        self.btn_reset.setMinimumHeight(38)
        self.btn_reset.setCursor(Qt.PointingHandCursor)
        self.btn_reset.clicked.connect(self._on_reset_clicked)

        act_row.addWidget(self.btn_undo, 1)
        act_row.addWidget(self.btn_reset, 1)
        cb_layout.addLayout(act_row)

        # Toggles (Mala tracking & Desktop Sound Bell)
        self.chk_mala_enabled = QCheckBox("Track malas (108 jaap/mala)")
        self.chk_mala_enabled.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.chk_mala_enabled.toggled.connect(self._on_mala_toggled)
        cb_layout.addWidget(self.chk_mala_enabled)

        self.chk_sound_feedback = QCheckBox("Chime on tap && mala (Space = +1)")
        self.chk_sound_feedback.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.chk_sound_feedback.toggled.connect(self._on_sound_toggled)
        cb_layout.addWidget(self.chk_sound_feedback)

        amb_row = QHBoxLayout()
        amb_row.setSpacing(6)
        lbl_amb = QLabel("🔔 Ambient:")
        lbl_amb.setStyleSheet("font-weight: 600; font-size: 12px;")
        amb_row.addWidget(lbl_amb)
        self.combo_ambient = QComboBox()
        self.combo_ambient.setFocusPolicy(Qt.NoFocus)
        self.combo_ambient.setToolTip("Play subtle looping Temple Bowl or Tanpura Drone background sound")
        self.combo_ambient.addItem("Off", "")
        self.combo_ambient.addItem("Temple Bowl", "bowl")
        self.combo_ambient.addItem("Tanpura Drone", "tanpura")
        self.combo_ambient.currentIndexChanged.connect(self._on_ambient_changed)
        amb_row.addWidget(self.combo_ambient, 1)
        self.btn_ambient_drone = QPushButton("🕉️ Drone: OFF")
        self.btn_ambient_drone.setCheckable(True)
        self.btn_ambient_drone.setFocusPolicy(Qt.NoFocus)
        self.btn_ambient_drone.setCursor(Qt.PointingHandCursor)
        self.btn_ambient_drone.setToolTip("Toggle Ambient Tanpura Resonance Drone")
        self.btn_ambient_drone.toggled.connect(self._on_ambient_drone_toggled)
        amb_row.addWidget(self.btn_ambient_drone)
        cb_layout.addLayout(amb_row)

        # Dual Shortcut Mapper (Spacebar + any user-chosen Custom Key)
        key_row_frame = QFrame()
        key_row_frame.setObjectName("NestedOptionsFrame")
        kr_layout = QHBoxLayout(key_row_frame)
        kr_layout.setContentsMargins(10, 6, 10, 6)
        kr_layout.setSpacing(6)

        lbl_k = QLabel("⌨️ Key:")
        lbl_k.setStyleSheet("font-weight: 600; font-size: 12px;")
        kr_layout.addWidget(lbl_k)

        self.lbl_custom_key = QLabel("Space only")
        self.lbl_custom_key.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_custom_key.setStyleSheet(f"font-weight: 700; font-size: 12px; color: {self._accent_hex};")
        kr_layout.addWidget(self.lbl_custom_key, 1)

        self.btn_map_key = QPushButton("🎯 Map")
        self.btn_map_key.setFocusPolicy(Qt.NoFocus)
        self.btn_map_key.setCursor(Qt.PointingHandCursor)
        self.btn_map_key.setStyleSheet("padding: 4px 8px;")
        self.btn_map_key.setToolTip("Click then press any keyboard key to count +1 alongside Spacebar")
        self.btn_map_key.clicked.connect(self._start_capture_custom_key)
        kr_layout.addWidget(self.btn_map_key)

        self.btn_clear_key = QPushButton("Reset")
        self.btn_clear_key.setFocusPolicy(Qt.NoFocus)
        self.btn_clear_key.setCursor(Qt.PointingHandCursor)
        self.btn_clear_key.setStyleSheet("padding: 4px 8px;")
        self.btn_clear_key.setToolTip("Reset back to Spacebar only")
        self.btn_clear_key.clicked.connect(self._on_clear_custom_key)
        kr_layout.addWidget(self.btn_clear_key)
        cb_layout.addWidget(key_row_frame)

        # Daily Sankalp Target & Streak Bar
        sankalp_frame = QFrame()
        sankalp_frame.setObjectName("NestedOptionsFrame")
        sk_layout = QVBoxLayout(sankalp_frame)
        sk_layout.setContentsMargins(10, 6, 10, 6)
        sk_layout.setSpacing(4)

        sk_top = QHBoxLayout()
        sk_top.setSpacing(6)
        sk_top.addWidget(QLabel("🎯 Sankalp:"))
        self.spin_daily_target = QSpinBox()
        self.spin_daily_target.setRange(0, 100000)
        self.spin_daily_target.setSingleStep(108)
        self.spin_daily_target.setSpecialValueText("Off")
        self.spin_daily_target.valueChanged.connect(self._on_daily_target_changed)
        sk_top.addWidget(self.spin_daily_target)

        self.lbl_sankalp_status = QLabel("Today: 0 • Streak: 0d")
        self.lbl_sankalp_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.lbl_sankalp_status.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {self._accent_hex};")
        sk_top.addWidget(self.lbl_sankalp_status, 1)
        sk_layout.addLayout(sk_top)

        self.sankalp_progress = QProgressBar()
        self.sankalp_progress.setRange(0, 100)
        self.sankalp_progress.setValue(0)
        self.sankalp_progress.setTextVisible(False)
        self.sankalp_progress.setFixedHeight(6)
        sk_layout.addWidget(self.sankalp_progress)
        cb_layout.addWidget(sankalp_frame)

        # Optional Acoustic Beat Detection button (safe under offscreen / missing mic)
        beat_row = QHBoxLayout()
        beat_row.setSpacing(8)
        self.btn_voice_beat = QPushButton("🎙️ Acoustic Beat Trigger: OFF")
        self.btn_voice_beat.setCheckable(True)
        self.btn_voice_beat.setToolTip("Optional offline microphone RMS beat trigger (no audio saved or sent online)")
        self.btn_voice_beat.toggled.connect(self._toggle_voice_beat)
        beat_row.addWidget(self.btn_voice_beat)
        self.lbl_voice_rms = QLabel("")
        self.lbl_voice_rms.setObjectName("CardSub")
        beat_row.addWidget(self.lbl_voice_rms, 1)
        cb_layout.addLayout(beat_row)

        self._sankalp_prev_met: bool = False
        self._celebration_overlay: Optional[_MilestoneCelebrationOverlay] = None
        self._audio_source = None
        self._audio_io = None
        self._last_beat_ms: float = -1e9

        card_counter.add_widget(counter_box)
        card_mantra.sub_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        card_counter.sub_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.card_counter = card_counter
        self.top_split.addWidget(card_counter, 1)
        c_layout.addLayout(self.top_split, 1)

        # 3. Bottom Card: Practice Summary, Recent Top-2 History & JSON Backup
        self.card_history = FluentCard(
            "📜 Jaap History & Android-Compatible Backup",
            "Showing the latest 2 entries for this mantra (full history & images preserved in SQLite & JSON backups)."
        )
        card_history = self.card_history
        hdr_btns = QHBoxLayout()
        hdr_btns.setSpacing(8)

        # 3 Summary Chips
        self.lbl_sum_mantras, chip_m = self._make_summary_chip("MANTRAS", "1")
        self.lbl_sum_sessions, chip_s = self._make_summary_chip("SESSIONS", "1")
        self.lbl_sum_totals, chip_t = self._make_summary_chip("CURRENT TOTALS", "0")
        hdr_btns.addWidget(chip_m, 1)
        hdr_btns.addWidget(chip_s, 1)
        hdr_btns.addWidget(chip_t, 1)

        backup_col = QVBoxLayout()
        backup_col.setSpacing(6)
        self.btn_import = QPushButton("📥 Import Backup (.json)")
        self.btn_import.setCursor(Qt.PointingHandCursor)
        self.btn_import.clicked.connect(self.import_backup)
        self.btn_export = QPushButton("📤 Export Backup (.json)")
        self.btn_export.setCursor(Qt.PointingHandCursor)
        self.btn_export.clicked.connect(self.export_backup)
        backup_col.addWidget(self.btn_import)
        backup_col.addWidget(self.btn_export)
        hdr_btns.addLayout(backup_col)
        card_history.add_layout(hdr_btns)

        lbl_hm_cap = QLabel("📊 84-Day Sankalp Resonance Heatmap")
        lbl_hm_cap.setObjectName("CardSub")
        lbl_hm_cap.setStyleSheet("font-size: 11px; font-weight: 700;")
        card_history.add_widget(lbl_hm_cap)
        self.sankalp_heatmap_widget = MantraHeatmapWidget([], parent=card_history)
        card_history.add_widget(self.sankalp_heatmap_widget)

        self.history_rows_container = QVBoxLayout()
        self.history_rows_container.setSpacing(6)
        card_history.add_layout(self.history_rows_container)

        c_layout.addWidget(card_history)
        scroll.setWidget(content_widget)
        root.addWidget(scroll, 1)

    @staticmethod
    def _make_summary_chip(title: str, init_val: str) -> tuple[QLabel, QFrame]:
        chip = QFrame()
        chip.setObjectName("TelemetryChip")
        lay = QVBoxLayout(chip)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        t_lbl = QLabel(title)
        t_lbl.setObjectName("ChipTitle")
        t_lbl.setAlignment(Qt.AlignCenter)
        v_lbl = QLabel(init_val)
        v_lbl.setObjectName("ChipValue")
        v_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(t_lbl)
        lay.addWidget(v_lbl)
        return v_lbl, chip

    def show_toast(self, message: str) -> None:
        self.lbl_toast.setText(f"✨ {message}")
        self.lbl_toast.setVisible(True)
        self._toast_timer.start()

    def _clear_status_toast(self) -> None:
        self.lbl_toast.setVisible(False)

    def schedule_save(self) -> None:
        self._save_timer.start()

    def save_now(self) -> None:
        self._save_timer.stop()
        save_state_to_db(self.db, self.state)

    def _go_home(self) -> None:
        self.save_now()
        self.switch_home_requested.emit()

    def reload_from_db(self) -> None:
        self._save_timer.stop()
        self._stop_capture_custom_key()
        self.chime.stop_ambient()
        self.state = load_state_from_db(self.db)
        self.chime.set_custom_chimes(
            self.state.get("customTapChimePath", ""),
            self.state.get("customMalaChimePath", ""),
        )
        self._refresh_all_ui()

    def flush_state_to_db(self) -> None:
        self.save_now()

    def on_workspace_activated(self) -> None:
        amb = str(self.state.get("ambientSound") or "")
        if amb in ("bowl", "tanpura"):
            self.chime.start_ambient(amb)

    def on_workspace_deactivated(self) -> None:
        self.chime.stop_ambient()
        self.save_now()

    def dispose_workspace(self) -> None:
        self._toast_timer.stop()
        self.shutdown()

    def shutdown(self) -> None:
        self._toast_timer.stop()
        self._save_timer.stop()
        self._stop_capture_custom_key()
        self.chime.stop_ambient()
        if self._mini_window is not None:
            try:
                self._mini_window.close()
            except Exception:
                pass
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        self.save_now()

    def toggle_mini_window(self) -> None:
        if self._mini_window is None:
            self._mini_window = FloatingMantraMiniWindow(self)
            self._mini_window.count_triggered.connect(self._on_count_clicked)
            self._mini_window.mute_toggled.connect(self._on_mini_mute_toggled)
            self._mini_window.drone_toggled.connect(self._on_mini_drone_toggled)
        if self._mini_window.isVisible():
            self._mini_window.hide()
        else:
            self._sync_mini_window_now()
            self._mini_window.setStyleSheet(self.window().styleSheet() if self.window() else "")
            self._mini_window.show()
            self._mini_window.raise_()

    def _sync_mini_window_now(self) -> None:
        if self._mini_window is None:
            return
        m = active_mantra(self.state)
        prog = compute_mala_progress(m)
        sk = compute_streak_stats(m)
        self._mini_window.sync_display(
            m.get("name") or "Mantra Jaap",
            prog["count"],
            prog["completed_malas"],
            today_count=int(sk.get("todayCount") or 0),
            daily_target=int(sk.get("dailyTarget") or 0),
            drone_on=self.chime.is_ambient_playing(),
            muted=not bool(m.get("vibrationEnabled", True)),
        )

    def _on_mini_mute_toggled(self, muted: bool) -> None:
        m = active_mantra(self.state)
        m["vibrationEnabled"] = not bool(muted)
        if hasattr(self, "chk_sound_feedback"):
            self.chk_sound_feedback.blockSignals(True)
            self.chk_sound_feedback.setChecked(not bool(muted))
            self.chk_sound_feedback.blockSignals(False)
        self.save_now()
        self._sync_mini_window_now()

    def _on_mini_drone_toggled(self, enabled: bool) -> None:
        self._on_ambient_drone_toggled(enabled)

    def _on_daily_target_changed(self, value: int) -> None:
        if self._is_loading_ui:
            return
        set_daily_target(self.state, int(value))
        self.schedule_save()
        self._refresh_counter_and_history_dom()

    def _configure_custom_chimes(self) -> None:
        tap_cur = self.state.get("customTapChimePath", "")
        mala_cur = self.state.get("customMalaChimePath", "")
        choice, ok = QInputDialog.getItem(
            self,
            "Custom Chime Audio",
            "Choose chime setting:",
            ["1 — Pick Custom Tap Chime (.wav)...", "2 — Pick Custom 108-Mala Chime (.wav)...", "3 — Reset to Built-in Synth Chimes"],
            0,
            False,
        )
        if not ok or not choice:
            return
        if choice.startswith("1"):
            p, _ = QFileDialog.getOpenFileName(self, "Select Tap Chime WAV", tap_cur, "Wave Audio (*.wav);;All Files (*.*)")
            if p:
                self.state["customTapChimePath"] = p
        elif choice.startswith("2"):
            p, _ = QFileDialog.getOpenFileName(self, "Select Mala Completion Bell WAV", mala_cur, "Wave Audio (*.wav);;All Files (*.*)")
            if p:
                self.state["customMalaChimePath"] = p
        else:
            self.state["customTapChimePath"] = ""
            self.state["customMalaChimePath"] = ""
        self.chime.set_custom_chimes(
            self.state.get("customTapChimePath", ""),
            self.state.get("customMalaChimePath", ""),
        )
        self.save_now()
        self.show_toast("Chime audio preferences updated")

    def _refresh_shortcut_ui(self) -> None:
        kc, kl = get_custom_shortcut(self.state)
        if kc is not None and kl:
            self.lbl_custom_key.setText(f"Space + {kl}")
            self.btn_clear_key.setEnabled(True)
            shortcut_desc = f"Space / {kl}"
        else:
            self.lbl_custom_key.setText("Space only (None mapped)")
            self.btn_clear_key.setEnabled(False)
            shortcut_desc = "Space"
        self.chk_sound_feedback.setText(f"Sound chime ({shortcut_desc} = +1)")
        m = active_mantra(self.state)
        done = compute_mala_progress(m)["completed_malas"]
        self.lbl_sidebar_mala.setText(f"📿 {done} malas • {shortcut_desc} = +1")

    def _refresh_all_ui(self) -> None:
        self._is_loading_ui = True
        try:
            m = active_mantra(self.state)
            # Populate mantra selector
            self.combo_mantra.clear()
            for item in self.state["mantras"]:
                self.combo_mantra.addItem(item.get("name") or "Untitled mantra", item["id"])
            m_idx = next((i for i, it in enumerate(self.state["mantras"]) if it["id"] == m["id"]), 0)
            self.combo_mantra.setCurrentIndex(m_idx)

            # Deity image
            img_uri = m.get("image") or ""
            pix = _pixmap_from_data_uri(img_uri, 136) if img_uri else None
            if pix is not None:
                self.btn_deity_image.setIcon(pix)
                self.btn_deity_image.setIconSize(pix.size())
                self.btn_deity_image.setText("")
                self.btn_deity_image.setStyleSheet("border: 2px solid #3AA0FF; border-radius: 22px; padding: 0px;")
            else:
                self.btn_deity_image.setIcon(QPixmap())
                self.btn_deity_image.setText("＋\nUpload Deity\nPicture")
                self.btn_deity_image.setStyleSheet(
                    "border: 2px dashed rgba(130, 160, 210, 0.45); border-radius: 22px; font-weight: 600; font-size: 12px;"
                )

            # Mantra Name & Text
            if self.edit_mantra_name.text() != (m.get("name") or ""):
                self.edit_mantra_name.setText(m.get("name") or "")
            if self.edit_mantra_text.toPlainText() != (m.get("text") or ""):
                self.edit_mantra_text.setPlainText(m.get("text") or "")

            # Sessions combo
            self.combo_session.clear()
            for sess in m["sessions"]:
                self.combo_session.addItem(sess.get("name") or "Untitled session", sess["id"])
            s_idx = next((i for i, s in enumerate(m["sessions"]) if s["id"] == m.get("activeSessionId")), 0)
            self.combo_session.setCurrentIndex(s_idx)

            # Toggles & Mala size labels
            mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
            self.chk_mala_enabled.setChecked(m.get("malaEnabled", True))
            self.chk_mala_enabled.setText(f"Track malas ({mala_size}/mala)")
            self.btn_add_physical_mala.setText(f"📿 ＋ Physical Mala ({mala_size})")
            self.chk_sound_feedback.setChecked(m.get("vibrationEnabled", True))
            self.spin_daily_target.setValue(int(m.get("dailyTarget") or 0))
            hl_val = int(self.state.get("highlightEveryN", 1))
            hl_idx = self.combo_line_tracker.findData(hl_val)
            if hl_idx < 0:
                hl_idx = self.combo_line_tracker.findData(1)
            self.combo_line_tracker.setCurrentIndex(max(0, hl_idx))
            amb_val = str(self.state.get("ambientSound") or "")
            amb_idx = self.combo_ambient.findData(amb_val)
            self.combo_ambient.setCurrentIndex(max(0, amb_idx))
            self._refresh_shortcut_ui()
            self._apply_reader_mode_ui()

            self._refresh_counter_and_history_dom()
        finally:
            self._is_loading_ui = False

    def _refresh_counter_and_history_dom(self) -> None:
        m = active_mantra(self.state)
        prog = compute_mala_progress(m)

        self.lbl_count_display.setText(f"{prog['count']:,}")
        self.btn_undo.setEnabled(prog["count"] > 0)

        sk = compute_streak_stats(m)
        tgt = sk["dailyTarget"]
        if tgt > 0:
            pct_sk = min(100, int(round((sk["todayCount"] / tgt) * 100.0)))
            self.sankalp_progress.setValue(pct_sk)
            status_mark = "✅ Met" if sk["targetMet"] else f"{pct_sk}%"
            self.lbl_sankalp_status.setText(
                f"Today: {sk['todayCount']:,} / {tgt:,} ({status_mark}) • Streak: {sk['streakDays']}d"
            )
            if sk["targetMet"] and not getattr(self, "_sankalp_prev_met", False) and not getattr(self, "_is_loading_ui", False):
                self._sankalp_prev_met = True
                self.trigger_milestone_celebration("🎯 Sankalp Complete!")
            elif not sk["targetMet"]:
                self._sankalp_prev_met = False
        else:
            self._sankalp_prev_met = False
            self.sankalp_progress.setValue(0)
            self.lbl_sankalp_status.setText(f"Today: {sk['todayCount']:,} • Streak: {sk['streakDays']}d")

        if self._mini_window is not None and self._mini_window.isVisible():
            self._sync_mini_window_now()
        if hasattr(self, "sankalp_heatmap_widget"):
            self.sankalp_heatmap_widget.set_data(build_sankalp_heatmap(self.state, days=84))
        self._sync_ambient_controls()

        self.mala_info_widget.setVisible(bool(prog["mala_enabled"]))
        done = prog["completed_malas"]
        self.lbl_malas_done.setText(f"{done} {'mala' if done == 1 else 'malas'}")
        self.lbl_mala_bead.setText(f"{prog['current_in_mala']} / {prog['mala_size']} beads")
        self.mala_progress.setRange(0, prog["mala_size"])
        self.mala_progress.setValue(prog["current_in_mala"])
        kc, kl = get_custom_shortcut(self.state)
        shortcut_desc = f"Space / {kl}" if (kc is not None and kl) else "Space"
        self.lbl_sidebar_mala.setText(f"📿 {done} malas • {shortcut_desc} = +1")

        if prog["physical_count"] > 0:
            pm = prog["physical_malas"]
            self.lbl_breakdown.setText(
                f"App: {prog['digital_count']:,}  ·  Physical: {prog['physical_count']:,} ({pm} {'mala' if pm == 1 else 'malas'})"
            )
            self.lbl_breakdown.setVisible(True)
        else:
            self.lbl_breakdown.setVisible(False)

        # Summary chips
        summary = compute_suite_summary(self.state)
        self.lbl_sum_mantras.setText(str(summary["mantras"]))
        self.lbl_sum_sessions.setText(str(summary["sessions"]))
        self.lbl_sum_totals.setText(f"{summary['totals']:,}")
        self._update_reader_line_highlight()

        # History rows (latest 2 visible cleanly matching Android behavior)
        while self.history_rows_container.count():
            child = self.history_rows_container.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        entries = (m.get("history") or [])[:2]
        if not entries:
            empty_lbl = QLabel("Your jaap activity will appear here.")
            empty_lbl.setObjectName("CardSub")
            empty_lbl.setAlignment(Qt.AlignCenter)
            self.history_rows_container.addWidget(empty_lbl)
        else:
            for item in entries:
                row_frame = QFrame()
                row_frame.setObjectName("NestedOptionsFrame")
                rl = QHBoxLayout(row_frame)
                rl.setContentsMargins(12, 8, 12, 8)
                rl.setSpacing(10)

                dot = QLabel("●")
                gold_dot = "#E0B065" if self._accent_hex == "#60CDFF" else "#9A6700"
                dot_col = self._accent_hex if item.get("type") == "physical_mala" else gold_dot
                dot.setStyleSheet(f"color: {dot_col}; font-size: 12px;")
                rl.addWidget(dot)

                copy_col = QVBoxLayout()
                copy_col.setSpacing(1)
                lbl_act = QLabel(format_history_label(item))
                lbl_act.setStyleSheet("font-weight: 600; font-size: 12.5px;")
                lbl_dt = QLabel(_format_display_dt(item.get("at", "")))
                lbl_dt.setObjectName("CardSub")
                lbl_dt.setStyleSheet("font-size: 11px;")
                copy_col.addWidget(lbl_act)
                copy_col.addWidget(lbl_dt)
                rl.addLayout(copy_col, 1)

                cnt_lbl = QLabel(f"{int(item.get('count') or 0):,}")
                cnt_lbl.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {self._accent_hex};")
                rl.addWidget(cnt_lbl)
                self.history_rows_container.addWidget(row_frame)

    def _apply_reader_mode_ui(self) -> None:
        reader = bool(self.state.get("readerMode", False))
        font_pt = max(12, min(28, int(self.state.get("readerFontPt") or 15)))
        m = active_mantra(self.state)
        m_name = m.get("name") or "Untitled mantra"

        if self.btn_reader_mode.isChecked() != reader:
            self.btn_reader_mode.blockSignals(True)
            self.btn_reader_mode.setChecked(reader)
            self.btn_reader_mode.blockSignals(False)

        self.btn_reader_mode.setText("📖 Exit Read View" if reader else "📖 Read View")
        self.btn_reader_mode.setObjectName("PrimaryBtn" if reader else "")
        self.btn_reader_mode.style().unpolish(self.btn_reader_mode)
        self.btn_reader_mode.style().polish(self.btn_reader_mode)

        self.deity_section.setVisible(not reader)
        self.name_section.setVisible(not reader)
        self.lbl_mantra_text_cap.setVisible(not reader)
        self.btn_new_mantra.setVisible(not reader)
        self.card_history.setVisible(not reader)
        self.reader_bar.setVisible(reader)

        self.edit_mantra_text.setReadOnly(reader)
        if reader:
            self.card_mantra.title_label.setText(f"📖 {m_name}")
            self.card_mantra.sub_label.setText(
                "Full Mantra Reading View · Read completely on the left and count on the right (Spacebar stays active)."
            )
            self.lbl_reader_title.setText(m_name)
            self.lbl_reader_title.setStyleSheet(f"font-size: 15px; font-weight: 800; color: {self._accent_hex};")
            self.lbl_reader_font.setText(f"{font_pt}pt")
            self.edit_mantra_text.setStyleSheet(f"font-size: {font_pt}pt; padding: 10px 12px;")
            self.top_split.setStretch(0, 6)
            self.top_split.setStretch(1, 5)
        else:
            self.card_mantra.title_label.setText("🪔 Mantra & Deity Picture")
            self.card_mantra.sub_label.setText("Select, create, or edit mantras cleanly.")
            self.edit_mantra_text.setStyleSheet("")
            self.top_split.setStretch(0, 1)
            self.top_split.setStretch(1, 1)
        self._update_reader_line_highlight()

    def _update_reader_line_highlight(self) -> None:
        if not bool(self.state.get("readerMode", False)):
            self.edit_mantra_text.setExtraSelections([])
            return
        every_n = int(self.state.get("highlightEveryN", 1))
        m = active_mantra(self.state)
        block_idx = compute_highlighted_line(
            self.edit_mantra_text.toPlainText(),
            int(m.get("count") or 0),
            every_n,
        )
        if block_idx is None:
            self.edit_mantra_text.setExtraSelections([])
            return
        block = self.edit_mantra_text.document().findBlockByNumber(block_idx)
        if not block.isValid():
            self.edit_mantra_text.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        cursor = QTextCursor(block)
        sel.cursor = cursor
        sel.format.setProperty(QTextFormat.FullWidthSelection, True)
        dark = is_dark_theme(get_current_theme())
        sel.format.setBackground(QColor(56, 189, 248, 56) if dark else QColor(0, 103, 184, 38))
        self.edit_mantra_text.setExtraSelections([sel])
        if self.edit_mantra_text.isReadOnly():
            self.edit_mantra_text.setTextCursor(cursor)
            self.edit_mantra_text.ensureCursorVisible()

    def _on_line_tracker_changed(self) -> None:
        if self._is_loading_ui:
            return
        val = self.combo_line_tracker.currentData()
        set_highlight_every_n(self.state, 1 if val is None else int(val))
        self.save_now()
        self._update_reader_line_highlight()
        if self.state.get("readerMode"):
            self.setFocus()

    def _sync_ambient_controls(self) -> None:
        playing = self.chime.is_ambient_playing()
        if hasattr(self, "btn_ambient_drone"):
            self.btn_ambient_drone.blockSignals(True)
            self.btn_ambient_drone.setChecked(playing)
            self.btn_ambient_drone.setText("🕉️ Drone: ON" if playing else "🕉️ Drone: OFF")
            self.btn_ambient_drone.blockSignals(False)

    def _on_ambient_drone_toggled(self, enabled: bool) -> None:
        if self._is_loading_ui:
            return
        if enabled:
            kind = str(self.combo_ambient.currentData() or "") or "tanpura"
            kind = set_ambient_sound(self.state, kind)
            idx = self.combo_ambient.findData(kind)
            if idx >= 0 and self.combo_ambient.currentIndex() != idx:
                self.combo_ambient.blockSignals(True)
                self.combo_ambient.setCurrentIndex(idx)
                self.combo_ambient.blockSignals(False)
            self.chime.start_ambient(kind)
            self.show_toast("Ambient Drone started")
        else:
            set_ambient_sound(self.state, "")
            self.combo_ambient.blockSignals(True)
            self.combo_ambient.setCurrentIndex(0)
            self.combo_ambient.blockSignals(False)
            self.chime.stop_ambient()
            self.show_toast("Ambient sound stopped")
        self.save_now()
        self._sync_ambient_controls()
        if self._mini_window is not None and self._mini_window.isVisible():
            self._sync_mini_window_now()

    def _on_ambient_changed(self) -> None:
        if self._is_loading_ui:
            return
        kind = set_ambient_sound(self.state, str(self.combo_ambient.currentData() or ""))
        self.save_now()
        if kind:
            if self.chime.start_ambient(kind):
                label = "Temple Bowl" if kind == "bowl" else "Tanpura Drone"
                self.show_toast(f"Ambient {label} started")
        else:
            self.chime.stop_ambient()
            self.show_toast("Ambient sound stopped")
        self._sync_ambient_controls()
        if self._mini_window is not None and self._mini_window.isVisible():
            self._sync_mini_window_now()

    def _on_open_heatmap(self) -> None:
        entries = compute_practice_heatmap(self.state, days=365)
        dlg = MantraHeatmapDialog(
            entries,
            title="365-Day Mantra Jaap Heatmap",
            subtitle="Combined daily Sankalp activity across all Mantra Jaap mantras.",
            parent=self,
        )
        win = self.window()
        if win:
            dlg.setStyleSheet(win.styleSheet())
        dlg.exec()

    def _on_reader_mode_toggled(self, checked: bool) -> None:
        if self._is_loading_ui:
            return
        set_reader_mode(self.state, checked)
        self.save_now()
        self._apply_reader_mode_ui()
        if checked:
            self.setFocus()
            self.show_toast("Full Mantra Read View enabled — Spacebar counts +1 on the right")
        else:
            self.show_toast("Switched back to Mantra Edit Setup view")

    def _adjust_reader_font(self, delta: int) -> None:
        cur = int(self.state.get("readerFontPt") or 15)
        new_pt = set_reader_font_pt(self.state, cur + int(delta))
        self.save_now()
        self._apply_reader_mode_ui()
        self.setFocus()

    def _on_mantra_selected(self, idx: int) -> None:
        if self._is_loading_ui or idx < 0:
            return
        mid = self.combo_mantra.itemData(idx)
        if not mid:
            return
        switch_mantra(self.state, mid)
        self.save_now()
        self._refresh_all_ui()
        if self.state.get("readerMode"):
            self.setFocus()

    def _on_new_mantra(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "New Mantra",
            "Give this mantra a name (you can type or paste the mantra text next):",
        )
        if not ok:
            return
        clean = name.strip()
        if not clean:
            self.show_toast("Please enter a mantra name.")
            return
        create_mantra(self.state, clean)
        self.save_now()
        self._refresh_all_ui()
        self.show_toast("Mantra created")

    def _on_mantra_name_changed(self, text: str) -> None:
        if self._is_loading_ui:
            return
        m = active_mantra(self.state)
        m["name"] = text
        idx = self.combo_mantra.currentIndex()
        if idx >= 0:
            self.combo_mantra.setItemText(idx, text or "Untitled mantra")
        self.schedule_save()

    def _on_mantra_text_changed(self) -> None:
        if self._is_loading_ui:
            return
        m = active_mantra(self.state)
        m["text"] = self.edit_mantra_text.toPlainText()
        self.schedule_save()

    def _on_session_selected(self, idx: int) -> None:
        if self._is_loading_ui or idx < 0:
            return
        sid = self.combo_session.itemData(idx)
        if not sid:
            return
        m = active_mantra(self.state)
        switch_session(m, sid)
        self.save_now()
        self._refresh_all_ui()

    def _on_new_session(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "New Jaap Session",
            "Create a separate session for this mantra (its counter starts at zero):",
        )
        if not ok:
            return
        clean = name.strip()
        if not clean:
            self.show_toast("Please enter a session name.")
            return
        m = active_mantra(self.state)
        create_session(m, clean)
        self.save_now()
        self._refresh_all_ui()
        self.show_toast("Session created")

    def _play_feedback(self, kind: str) -> None:
        m = active_mantra(self.state)
        if m.get("vibrationEnabled", True):
            self.chime.play(kind)

    def _on_count_clicked(self) -> None:
        m = active_mantra(self.state)
        new_count, mala_completed = increment_jaap(m)
        self.schedule_save()
        self._refresh_counter_and_history_dom()
        if mala_completed:
            self._play_feedback("mala_complete")
            mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
            self.show_toast(f"Mala completed! {new_count // mala_size} mala(s) ({new_count:,} jaap)")
        else:
            self._play_feedback("count")

    def _on_add_physical_mala(self) -> None:
        m = active_mantra(self.state)
        mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
        dlg = PhysicalMalaDialog(m.get("count", 0), mala_size=mala_size, parent=self)
        win = self.window()
        if win:
            dlg.setStyleSheet(win.styleSheet())
        if dlg.exec() == QDialog.Accepted:
            added, _ = add_physical_malas(m, dlg.selected_malas)
            self.save_now()
            self._refresh_counter_and_history_dom()
            self._play_feedback("success")
            n = dlg.selected_malas
            self.show_toast(f"Added {n} physical mala{'s' if n > 1 else ''} (+{added:,} jaap)!")

    def _on_undo_clicked(self) -> None:
        m = active_mantra(self.state)
        ok, msg = undo_last_action(m)
        if not ok:
            return
        self.save_now()
        self._refresh_counter_and_history_dom()
        self._play_feedback("undo")
        self.show_toast(msg)

    def _on_reset_clicked(self) -> None:
        m = active_mantra(self.state)
        ans = QMessageBox.question(
            self,
            "Reset Session",
            "Reset this session count to zero?\nHistory entries will be preserved.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        reset_active_session(m)
        self.save_now()
        self._refresh_counter_and_history_dom()
        self.show_toast("Session reset")

    def _on_mala_toggled(self, checked: bool) -> None:
        if self._is_loading_ui:
            return
        m = active_mantra(self.state)
        m["malaEnabled"] = bool(checked)
        self.save_now()
        self._refresh_counter_and_history_dom()

    def _on_sound_toggled(self, checked: bool) -> None:
        if self._is_loading_ui:
            return
        m = active_mantra(self.state)
        m["vibrationEnabled"] = bool(checked)
        self.save_now()
        if checked:
            self._play_feedback("count")
            self.show_toast("Sound chime feedback enabled")
        else:
            self.show_toast("Sound chime feedback disabled")
        if self._mini_window is not None and self._mini_window.isVisible():
            self._sync_mini_window_now()

    def _on_deity_image_clicked(self) -> None:
        m = active_mantra(self.state)
        if m.get("image"):
            box = QMessageBox(self)
            box.setWindowTitle("Deity Picture")
            box.setText("Change or remove the current deity picture?")
            btn_change = box.addButton("Change Picture...", QMessageBox.AcceptRole)
            btn_remove = box.addButton("Remove Picture", QMessageBox.DestructiveRole)
            box.addButton("Cancel", QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_remove:
                m["image"] = ""
                record_event(m, "image")
                self.save_now()
                self._refresh_all_ui()
                self.show_toast("Deity picture removed")
                return
            if clicked != btn_change:
                return

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Deity Picture",
            "",
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not path:
            return
        if os.path.getsize(path) > 10 * 1024 * 1024:
            self.show_toast("Please choose an image under 10 MB.")
            return
        try:
            m["image"] = _encode_deity_image_data_uri(path)
            record_event(m, "image")
            self.save_now()
            self._refresh_all_ui()
            self.show_toast("Deity picture saved")
        except Exception as exc:
            QMessageBox.warning(self, "Image Error", f"Could not load image:\n{exc}")

    def _open_manage_options(self) -> None:
        m = active_mantra(self.state)
        s = active_session(m)
        items = [
            f"1 — Delete current mantra ({m.get('name', 'Untitled')})",
            f"2 — Delete current session ({s.get('name', 'Session')})",
            f"3 — Change beads per mala (currently {m.get('malaSize', DEFAULT_MALA_SIZE)})",
        ]
        choice, ok = QInputDialog.getItem(
            self,
            "Mantra Jaap Options",
            "Choose an action:",
            items,
            0,
            False,
        )
        if not ok or not choice:
            return

        if choice.startswith("1"):
            if len(self.state["mantras"]) <= 1:
                self.show_toast("Cannot delete the only mantra.")
                return
            ans = QMessageBox.question(
                self,
                "Delete Mantra",
                f"Delete mantra \"{m.get('name')}\" and all its sessions?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans == QMessageBox.Yes:
                success, msg = delete_mantra(self.state, m["id"])
                if success:
                    self.save_now()
                    self._refresh_all_ui()
                self.show_toast(msg)
        elif choice.startswith("2"):
            if len(m["sessions"]) <= 1:
                self.show_toast("Cannot delete the only session.")
                return
            ans = QMessageBox.question(
                self,
                "Delete Session",
                f"Delete session \"{s.get('name')}\"?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans == QMessageBox.Yes:
                success, msg = delete_session(m, s["id"])
                if success:
                    self.save_now()
                    self._refresh_all_ui()
                self.show_toast(msg)
        elif choice.startswith("3"):
            new_sz, ok_sz = QInputDialog.getInt(
                self,
                "Mala Bead Size",
                "Number of beads per mala:",
                int(m.get("malaSize") or DEFAULT_MALA_SIZE),
                1,
                10000,
                1,
            )
            if ok_sz:
                m["malaSize"] = new_sz
                self.save_now()
                self._refresh_all_ui()
                self.show_toast(f"Mala size set to {new_sz} beads")

    def export_backup(self) -> None:
        self.save_now()
        date_str = datetime.date.today().isoformat()
        default_name = f"MantraJaap_Backup_{date_str}.json"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Mantra Jaap Backup (Android & Windows Compatible)",
            default_name,
            "JSON Backup (*.json)",
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(export_backup_json(self.state))
            self.show_toast(f"Backup exported: {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Could not export backup:\n{exc}")

    def import_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Mantra Jaap Backup (.json)",
            "",
            "JSON Backup (*.json);;All Files (*.*)",
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                imported = validate_and_import_backup(f.read())
            ans = QMessageBox.question(
                self,
                "Restore Backup",
                f"Restore {len(imported['mantras'])} mantra(s) from \"{os.path.basename(path)}\"?\n\n"
                "This will replace your current Mantra Jaap data.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
            kc, kl = get_custom_shortcut(self.state)
            if kc and not imported.get("customKeyCode"):
                set_custom_shortcut(imported, kc, kl)
            set_reader_mode(imported, bool(self.state.get("readerMode", False)))
            set_reader_font_pt(imported, int(self.state.get("readerFontPt") or 15))
            set_highlight_every_n(imported, int(self.state.get("highlightEveryN", 1)))
            set_ambient_sound(imported, str(self.state.get("ambientSound") or ""))
            self.state = imported
            self.save_now()
            self._refresh_all_ui()
            self.show_toast("Backup restored successfully!")
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def trigger_milestone_celebration(self, caption: str = "🌸 Sankalp Complete!") -> None:
        """Launch a 60fps QPainter golden lotus & petal celebration overlay briefly."""
        if getattr(self, "_celebration_overlay", None) is None:
            self._celebration_overlay = _MilestoneCelebrationOverlay(self)
        self._celebration_overlay.fire(caption)

    def _toggle_voice_beat(self, enabled: bool) -> None:
        if not enabled:
            self._stop_voice_beat()
            self.btn_voice_beat.setText("🎙️ Acoustic Beat Trigger: OFF")
            if hasattr(self, "lbl_voice_rms"):
                self.lbl_voice_rms.setText("")
            return
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self.btn_voice_beat.setChecked(False)
            self.show_toast("Acoustic trigger paused under offscreen mode")
            return
        try:
            from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
            dev = QMediaDevices.defaultAudioInput()
            if dev.isNull():
                raise RuntimeError("No default microphone found")
            fmt = QAudioFormat()
            fmt.setSampleRate(16000)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.Int16)
            src = QAudioSource(dev, fmt, self)
            io = src.start()
            if io is None:
                raise RuntimeError("Could not open audio stream")
            io.readyRead.connect(self._on_voice_pcm_ready)
            self._audio_source = src
            self._audio_io = io
            self.btn_voice_beat.setText("🎙️ Acoustic Beat Trigger: ON")
        except Exception as exc:
            self._stop_voice_beat()
            self.btn_voice_beat.setChecked(False)
            self.btn_voice_beat.setText("🎙️ Acoustic Beat Trigger: OFF")
            self.show_toast(f"Mic unavailable: {exc}")

    def _on_voice_pcm_ready(self) -> None:
        io = getattr(self, "_audio_io", None)
        if io is None:
            return
        raw = bytes(io.readAll())
        import time as _time
        now_ms = _time.monotonic() * 1000.0
        hit, rms, new_last = detect_acoustic_beat_peak(raw, sample_width=2, now_ms=now_ms, last_beat_ms=self._last_beat_ms)
        self._last_beat_ms = new_last
        if hasattr(self, "lbl_voice_rms"):
            self.lbl_voice_rms.setText(f"RMS {rms:.2f}")
        if hit:
            self._on_count_clicked()

    def _stop_voice_beat(self) -> None:
        if getattr(self, "_audio_source", None) is not None:
            try:
                self._audio_source.stop()
            except Exception:
                pass
            self._audio_source = None
        self._audio_io = None

    def apply_theme(self, theme_name: str) -> None:
        self.update_theme_ui(theme_name)

    def update_theme_ui(self, theme_name: str) -> None:
        key = (theme_name or "dark").lower()
        dark = is_dark_theme(key)
        self._accent_hex = "#60CDFF" if dark else "#005A9E"

        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, key)

        if hasattr(self, "lbl_sidebar_mala"):
            self.lbl_sidebar_mala.setStyleSheet(
                f"color: {self._accent_hex}; font-size: 11px; padding: 4px 12px; font-weight: 600;"
            )
        if hasattr(self, "lbl_eyebrow"):
            self.lbl_eyebrow.setStyleSheet(
                f"font-size: 10px; letter-spacing: 1.5px; font-weight: 700; color: {self._accent_hex};"
            )
        if hasattr(self, "lbl_toast"):
            self.lbl_toast.setStyleSheet(
                f"font-size: 12px; font-weight: 600; color: {self._accent_hex}; padding: 6px 12px;"
            )
        if hasattr(self, "lbl_breakdown"):
            self.lbl_breakdown.setStyleSheet(
                f"font-size: 12px; font-weight: 600; color: {self._accent_hex};"
            )
        if hasattr(self, "lbl_custom_key"):
            self.lbl_custom_key.setStyleSheet(
                f"font-weight: 700; font-size: 12px; color: {self._accent_hex};"
            )
        if hasattr(self, "lbl_sankalp_status"):
            self.lbl_sankalp_status.setStyleSheet(
                f"font-size: 12px; font-weight: 700; color: {self._accent_hex};"
            )
        if hasattr(self, "lbl_reader_title"):
            self.lbl_reader_title.setStyleSheet(
                f"font-size: 15px; font-weight: 800; color: {self._accent_hex};"
            )
        if self._mini_window is not None:
            self._mini_window.setStyleSheet(self.window().styleSheet() if self.window() else "")
        if hasattr(self, "history_rows_container"):
            self._refresh_all_ui()

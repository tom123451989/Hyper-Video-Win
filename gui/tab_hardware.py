"""Multi-GPU & Real-Time Hardware Telemetry dashboard for Hyper Video Win."""

from __future__ import annotations
from collections import deque
from typing import Any, Deque, Dict, Optional, Sequence, Tuple
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QSizePolicy,
    QCheckBox, QSlider, QSpinBox
)
from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen

from core.hardware import HardwareManager, HardwareTelemetry, GPUDevice
from core.database import JobDatabase
from gui.components import FluentCard, MetricGauge, StatusBadge, WorkerTaskRunner, SPACING, get_current_theme
from gui.theme import get_theme_tokens


class TelemetrySparklineWidget(QWidget):
    """Crisp QPainter dual-series rolling 5-minute history graph of CPU/GPU/HDD % & °C."""

    MAX_SAMPLES = 150  # 150 samples * 2s poll interval = 5 minutes
    TEMP_MIN_C = 20.0
    TEMP_MAX_C = 105.0

    def __init__(self, max_samples: int = MAX_SAMPLES, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._max_samples = max(10, int(max_samples))
        self._cpu_pct: Deque[float] = deque(maxlen=self._max_samples)
        self._gpu_pct: Deque[float] = deque(maxlen=self._max_samples)
        self._hdd_pct: Deque[float] = deque(maxlen=self._max_samples)
        self._cpu_temp: Deque[Optional[float]] = deque(maxlen=self._max_samples)
        self._gpu_temp: Deque[Optional[float]] = deque(maxlen=self._max_samples)
        self._hdd_temp: Deque[Optional[float]] = deque(maxlen=self._max_samples)
        self._theme: str = get_current_theme()

        self.setMinimumHeight(148)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    @property
    def sample_count(self) -> int:
        return len(self._cpu_pct)

    def clear(self) -> None:
        for buf in (
            self._cpu_pct,
            self._gpu_pct,
            self._hdd_pct,
            self._cpu_temp,
            self._gpu_temp,
            self._hdd_temp,
        ):
            buf.clear()
        self.update()

    def apply_theme(self, theme: str) -> None:
        self._theme = (theme or "dark").lower()
        self.update()

    def update_theme_ui(self, theme: str) -> None:
        self.apply_theme(theme)

    def append_sample(self, telem: HardwareTelemetry) -> None:
        """Append one telemetry snapshot into the bounded 5-minute rolling window."""
        cpu_u = max(0.0, min(100.0, float(getattr(telem, "cpu_util", 0.0) or 0.0)))
        hdd_u = max(0.0, min(100.0, float(getattr(telem, "hdd_util", 0.0) or 0.0)))
        cpu_t = HardwareManager._valid_temp(getattr(telem, "cpu_temp_c", None))
        hdd_t = HardwareManager._valid_temp(getattr(telem, "hdd_temp_c", None))

        gpu_u = 0.0
        gpu_t: Optional[float] = None
        gpus = getattr(telem, "gpu_devices", None) or ()
        if gpus:
            g0 = gpus[0] if isinstance(gpus[0], dict) else {}
            gpu_u = max(0.0, min(100.0, float(g0.get("gpu_util", 0.0) or 0.0)))
            gpu_t = HardwareManager._valid_temp(g0.get("temp_c"))

        self._cpu_pct.append(cpu_u)
        self._gpu_pct.append(gpu_u)
        self._hdd_pct.append(hdd_u)
        self._cpu_temp.append(cpu_t)
        self._gpu_temp.append(gpu_t)
        self._hdd_temp.append(hdd_t)
        self.update()

    def _x_for_index(self, idx: int, count: int, plot: QRectF) -> float:
        if count <= 1:
            return plot.right()
        span = max(1, self._max_samples - 1)
        offset = self._max_samples - count + idx
        return plot.left() + (offset / span) * plot.width()

    def _draw_pct_series(
        self,
        painter: QPainter,
        values: Sequence[float],
        plot: QRectF,
        color: QColor,
        fill_alpha: int = 0,
    ) -> None:
        count = len(values)
        if count == 0:
            return
        pts = [
            QPointF(
                self._x_for_index(i, count, plot),
                plot.bottom() - (max(0.0, min(100.0, v)) / 100.0) * plot.height(),
            )
            for i, v in enumerate(values)
        ]
        if len(pts) == 1:
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(pts[0], 2.5, 2.5)
            return

        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)

        if fill_alpha > 0:
            fill_path = QPainterPath(path)
            fill_path.lineTo(pts[-1].x(), plot.bottom())
            fill_path.lineTo(pts[0].x(), plot.bottom())
            fill_path.closeSubpath()
            fill_color = QColor(color)
            fill_color.setAlpha(fill_alpha)
            painter.fillPath(fill_path, fill_color)

        pen = QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)

    def _draw_temp_series(
        self,
        painter: QPainter,
        values: Sequence[Optional[float]],
        plot: QRectF,
        color: QColor,
    ) -> None:
        count = len(values)
        if count == 0:
            return
        temp_span = max(1.0, self.TEMP_MAX_C - self.TEMP_MIN_C)
        pen = QPen(color, 1.5, Qt.DashLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        segment: list[QPointF] = []
        for i, raw_t in enumerate(values):
            if raw_t is None:
                if len(segment) >= 2:
                    path = QPainterPath(segment[0])
                    for pt in segment[1:]:
                        path.lineTo(pt)
                    painter.drawPath(path)
                segment.clear()
                continue
            norm = max(0.0, min(1.0, (raw_t - self.TEMP_MIN_C) / temp_span))
            segment.append(
                QPointF(
                    self._x_for_index(i, count, plot),
                    plot.bottom() - norm * plot.height(),
                )
            )
        if len(segment) >= 2:
            path = QPainterPath(segment[0])
            for pt in segment[1:]:
                path.lineTo(pt)
            painter.drawPath(path)
        elif len(segment) == 1:
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(segment[0], 2.2, 2.2)

    def paintEvent(self, event) -> None:
        tokens = get_theme_tokens(get_current_theme() or self._theme)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            outer = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)

            bg_color = QColor(tokens.surface_alt_bg)
            border_color = QColor(tokens.border_card)
            painter.setPen(QPen(border_color, 1.0))
            painter.setBrush(bg_color)
            painter.drawRoundedRect(outer, 8.0, 8.0)

            # Header legend row
            legend_rect = QRectF(outer.left() + 12.0, outer.top() + 6.0, outer.width() - 24.0, 18.0)
            font_small = QFont(painter.font())
            font_small.setPointSize(8)
            painter.setFont(font_small)

            muted_color = QColor(tokens.text_muted)
            painter.setPen(muted_color)
            painter.drawText(
                legend_rect,
                Qt.AlignLeft | Qt.AlignVCenter,
                f"5-Min Window ({self.sample_count}/{self._max_samples} samples)",
            )

            # Series legend items (right-aligned)
            series_colors: Tuple[Tuple[str, QColor, bool], ...] = (
                ("CPU%", QColor("#38BDF8"), False),
                ("GPU%", QColor("#A78BFA"), False),
                ("HDD%", QColor("#34D399"), False),
                ("CPU°C", QColor("#FB923C"), True),
                ("GPU°C", QColor("#F87171"), True),
                ("HDD°C", QColor("#FBBF24"), True),
            )
            cursor_x = legend_rect.right()
            fm = painter.fontMetrics()
            for label, col, dashed in reversed(series_colors):
                text_w = fm.horizontalAdvance(label)
                cursor_x -= text_w
                painter.setPen(QColor(tokens.text_secondary))
                painter.drawText(
                    QRectF(cursor_x, legend_rect.top(), text_w + 2, legend_rect.height()),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    label,
                )
                cursor_x -= 16.0
                mid_y = legend_rect.center().y()
                painter.setPen(QPen(col, 2.0, Qt.DashLine if dashed else Qt.SolidLine))
                painter.drawLine(QPointF(cursor_x, mid_y), QPointF(cursor_x + 12.0, mid_y))
                cursor_x -= 10.0

            # Plot rectangle
            plot = QRectF(
                outer.left() + 36.0,
                outer.top() + 28.0,
                max(40.0, outer.width() - 78.0),
                max(36.0, outer.height() - 48.0),
            )

            grid_color = QColor(tokens.border_subtle)
            grid_color.setAlpha(150)
            for frac, pct_lbl, temp_lbl in (
                (0.0, "100%", "105°"),
                (0.5, "50%", "62°"),
                (1.0, "0%", "20°"),
            ):
                y = plot.top() + frac * plot.height()
                painter.setPen(QPen(grid_color, 1.0, Qt.DotLine))
                painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
                painter.setPen(muted_color)
                painter.drawText(
                    QRectF(outer.left() + 4.0, y - 7.0, 28.0, 14.0),
                    Qt.AlignRight | Qt.AlignVCenter,
                    pct_lbl,
                )
                painter.drawText(
                    QRectF(plot.right() + 4.0, y - 7.0, 34.0, 14.0),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    temp_lbl,
                )

            # Bottom time axis markers
            axis_y = plot.bottom() + 2.0
            painter.setPen(muted_color)
            painter.drawText(QRectF(plot.left(), axis_y, 40.0, 14.0), Qt.AlignLeft | Qt.AlignVCenter, "-5m")
            painter.drawText(QRectF(plot.center().x() - 25.0, axis_y, 50.0, 14.0), Qt.AlignCenter, "-2.5m")
            painter.drawText(QRectF(plot.right() - 36.0, axis_y, 36.0, 14.0), Qt.AlignRight | Qt.AlignVCenter, "Now")

            if self.sample_count == 0:
                painter.setPen(muted_color)
                painter.drawText(plot, Qt.AlignCenter, "Collecting 5-minute rolling telemetry...")
                return

            self._draw_pct_series(painter, self._cpu_pct, plot, QColor("#38BDF8"), fill_alpha=28)
            self._draw_pct_series(painter, self._gpu_pct, plot, QColor("#A78BFA"))
            self._draw_pct_series(painter, self._hdd_pct, plot, QColor("#34D399"))

            self._draw_temp_series(painter, self._cpu_temp, plot, QColor("#FB923C"))
            self._draw_temp_series(painter, self._gpu_temp, plot, QColor("#F87171"))
            self._draw_temp_series(painter, self._hdd_temp, plot, QColor("#FBBF24"))
        finally:
            painter.end()

class TabHardware(QWidget):
    refresh_requested = Signal()
    thermal_guard_changed = Signal(bool, int)

    def __init__(
        self,
        hardware_mgr: HardwareManager,
        db: JobDatabase,
        parent: Optional[QWidget] = None
    ):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self.db = db
        self._worker_runner: Optional[WorkerTaskRunner] = None
        self._last_policy_status: Dict[str, Any] = {"enabled": False, "throttled": False}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING["md"], SPACING["md"], SPACING["md"], SPACING["md"])
        layout.setSpacing(SPACING["md"])

        # 1. Telemetry Gauges Card
        card_gauges = FluentCard(
            "🎛️ Real-Time Hardware Telemetry",
            "Live utilization & temperatures for CPU, RAM, HDD/SSD storage, and GPU compute/encoder",
        )

        gauges_grid = QGridLayout()
        gauges_grid.setSpacing(12)

        self.gauge_cpu = MetricGauge("Host CPU", "%")
        self.gauge_ram = MetricGauge("System RAM", "GB")
        self.gauge_hdd = MetricGauge("Storage (HDD)", "%")
        self.gauge_gpu = MetricGauge("GPU 3D Engine", "%")
        self.gauge_enc = MetricGauge("GPU Encoder", "%")
        self.gauge_vram = MetricGauge("GPU VRAM", "MB")

        gauges_grid.addWidget(self.gauge_cpu, 0, 0)
        gauges_grid.addWidget(self.gauge_ram, 0, 1)
        gauges_grid.addWidget(self.gauge_hdd, 0, 2)
        gauges_grid.addWidget(self.gauge_gpu, 1, 0)
        gauges_grid.addWidget(self.gauge_enc, 1, 1)
        gauges_grid.addWidget(self.gauge_vram, 1, 2)
        for col in range(3):
            gauges_grid.setColumnStretch(col, 1)

        card_gauges.add_layout(gauges_grid)
        layout.addWidget(card_gauges)

        # 1b. Rolling 5-Minute Sparklines Card
        card_sparklines = FluentCard(
            "📈 5-Minute Rolling Telemetry History",
            "Dual-axis live utilization (%) and temperature (°C) trend across the last 150 polls",
        )
        self.sparkline_widget = TelemetrySparklineWidget()
        card_sparklines.add_widget(self.sparkline_widget)
        layout.addWidget(card_sparklines)

        # 1c. Thermal Guard Policy Card (hysteresis-protected auto-pause)
        card_thermal = FluentCard(
            "🛡️ Thermal Guard Policy",
            "Auto-pause active encodes at threshold with 5°C cooldown hysteresis",
        )
        thermal_row = QHBoxLayout()
        thermal_row.setSpacing(SPACING["sm"])

        self.chk_thermal_guard = QCheckBox("Enable Thermal Guard")
        self.chk_thermal_guard.toggled.connect(self._on_thermal_guard_toggled)
        thermal_row.addWidget(self.chk_thermal_guard)

        thermal_row.addSpacing(SPACING["sm"])
        lbl_pause = QLabel("Pause at:")
        thermal_row.addWidget(lbl_pause)

        self.slider_thermal_pause = QSlider(Qt.Horizontal)
        self.slider_thermal_pause.setRange(65, 105)
        self.slider_thermal_pause.setMinimumWidth(120)
        self.slider_thermal_pause.valueChanged.connect(self._on_thermal_slider_changed)
        thermal_row.addWidget(self.slider_thermal_pause, 1)

        self.spin_thermal_pause = QSpinBox()
        self.spin_thermal_pause.setRange(65, 105)
        self.spin_thermal_pause.setSuffix(" °C")
        self.spin_thermal_pause.valueChanged.connect(self._on_thermal_spin_changed)
        thermal_row.addWidget(self.spin_thermal_pause)

        self.lbl_thermal_resume = QLabel("Resume at ≤ 80 °C (5°C hysteresis)")
        self.lbl_thermal_resume.setObjectName("CardSub")
        thermal_row.addWidget(self.lbl_thermal_resume)

        self.badge_thermal_policy = StatusBadge("queued")
        self.badge_thermal_policy.setMinimumWidth(92)
        thermal_row.addWidget(self.badge_thermal_policy)

        card_thermal.add_layout(thermal_row)
        layout.addWidget(card_thermal)

        # 2. Detected Compute Devices Card
        card_devices = FluentCard("🖥️ Detected Acceleration Devices", "Hardware encoders and multi-GPU scheduling targets")

        top_act_row = QHBoxLayout()
        top_act_row.addStretch()

        self.btn_rescan = QPushButton("🔄 Re-Scan Hardware & Test Encoders")
        self.btn_rescan.clicked.connect(self._on_rescan_clicked)
        top_act_row.addWidget(self.btn_rescan)
        card_devices.add_layout(top_act_row)

        self.table_devs = QTableWidget()
        self.table_devs.setColumnCount(6)
        self.table_devs.setHorizontalHeaderLabels([
            "Device ID", "Name", "Vendor", "Supported Encoders", "Preferred", "Active Jobs"
        ])
        self.table_devs.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_devs.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table_devs.setMinimumHeight(220)
        card_devices.add_widget(self.table_devs)

        layout.addWidget(card_devices, 1)

        self._load_thermal_guard_from_db()
        self.refresh_devices_table()

    @staticmethod
    def _parse_bool_setting(raw: Optional[str], default: bool = False) -> bool:
        if raw is None:
            return default
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    def _load_thermal_guard_from_db(self) -> None:
        enabled = self._parse_bool_setting(self.db.get_setting("thermal_guard_enabled", "0"), False)
        raw_temp = (
            self.db.get_setting("thermal_pause_temp_c", None)
            or self.db.get_setting("thermal_guard_temp_c", None)
            or "85"
        )
        try:
            temp_val = int(float(raw_temp))
        except (TypeError, ValueError):
            temp_val = 85
        temp_val = max(65, min(105, temp_val))

        self.chk_thermal_guard.blockSignals(True)
        self.slider_thermal_pause.blockSignals(True)
        self.spin_thermal_pause.blockSignals(True)
        self.chk_thermal_guard.setChecked(enabled)
        self.slider_thermal_pause.setValue(temp_val)
        self.spin_thermal_pause.setValue(temp_val)
        self.chk_thermal_guard.blockSignals(False)
        self.slider_thermal_pause.blockSignals(False)
        self.spin_thermal_pause.blockSignals(False)

        self._update_resume_readout(temp_val)
        self._refresh_policy_badge_for_enabled(enabled)

    def _refresh_policy_badge_for_enabled(self, enabled: bool) -> None:
        if not enabled:
            self.update_thermal_policy_status({"enabled": False, "throttled": False})
        else:
            self.update_thermal_policy_status({**self._last_policy_status, "enabled": True})

    def reload_thermal_guard_from_db(self) -> None:
        """Reload Thermal Guard controls from SQLite without emitting redundant saves."""
        self._load_thermal_guard_from_db()

    def _update_resume_readout(self, pause_temp_c: int) -> None:
        resume_c = pause_temp_c - 5
        self.lbl_thermal_resume.setText(f"Resume at ≤ {resume_c} °C (5°C hysteresis)")

    def _persist_thermal_guard(self, enabled: bool, pause_temp_c: int) -> None:
        clamped = max(65, min(105, int(pause_temp_c)))
        self.db.set_setting("thermal_guard_enabled", "1" if enabled else "0")
        self.db.set_setting("thermal_pause_temp_c", str(clamped))
        self.db.set_setting("thermal_guard_temp_c", str(clamped))
        self._update_resume_readout(clamped)
        self._refresh_policy_badge_for_enabled(enabled)
        self.thermal_guard_changed.emit(bool(enabled), clamped)

    def _on_thermal_guard_toggled(self, checked: bool) -> None:
        self._persist_thermal_guard(bool(checked), self.spin_thermal_pause.value())

    def _on_thermal_slider_changed(self, value: int) -> None:
        self.spin_thermal_pause.blockSignals(True)
        self.spin_thermal_pause.setValue(value)
        self.spin_thermal_pause.blockSignals(False)
        self._persist_thermal_guard(self.chk_thermal_guard.isChecked(), value)

    def _on_thermal_spin_changed(self, value: int) -> None:
        self.slider_thermal_pause.blockSignals(True)
        self.slider_thermal_pause.setValue(value)
        self.slider_thermal_pause.blockSignals(False)
        self._persist_thermal_guard(self.chk_thermal_guard.isChecked(), value)

    def update_thermal_policy_status(self, policy: Dict[str, Any]) -> None:
        """Update the live Thermal Guard badge and tooltip from scheduler policy output."""
        enabled = bool(policy.get("enabled", self.chk_thermal_guard.isChecked()))
        throttled = bool(policy.get("throttled", policy.get("paused", False)))
        self._last_policy_status = dict(policy)
        self._last_policy_status["enabled"] = enabled
        self._last_policy_status["throttled"] = throttled
        temp_c = policy.get("temp_c")
        src = str(policy.get("source") or "").strip()
        reason = str(policy.get("reason") or "").strip()

        if not enabled:
            self.badge_thermal_policy.set_status("queued")
            self.badge_thermal_policy.setText("OFF")
        elif throttled:
            self.badge_thermal_policy.set_status("paused")
            self.badge_thermal_policy.setText("THROTTLED")
        else:
            self.badge_thermal_policy.set_status("completed")
            self.badge_thermal_policy.setText("NORMAL")

        if reason:
            self.badge_thermal_policy.setToolTip(reason)
        elif temp_c is not None and src:
            self.badge_thermal_policy.setToolTip(f"{src}: {float(temp_c):.1f}°C")
        else:
            self.badge_thermal_policy.setToolTip("Thermal Guard policy status")

    @staticmethod
    def _fmt_temp(temp_c) -> str:
        if temp_c is not None and float(temp_c) > 0.0:
            return f"{float(temp_c):.0f}°C"
        return "--°C"

    def update_telemetry(self, telem: HardwareTelemetry) -> None:
        """Update live gauge values and temperatures from telemetry poll."""
        cpu_t = self._fmt_temp(getattr(telem, "cpu_temp_c", None))
        ram_t = self._fmt_temp(getattr(telem, "ram_temp_c", None))
        hdd_u = float(getattr(telem, "hdd_util", 0.0) or 0.0)
        hdd_used = float(getattr(telem, "hdd_used_gb", 0.0) or 0.0)
        hdd_tot = float(getattr(telem, "hdd_total_gb", 0.0) or 0.0)
        hdd_t = self._fmt_temp(getattr(telem, "hdd_temp_c", None))

        self.gauge_cpu.set_value(telem.cpu_util, 100.0, f"Load: {telem.cpu_util:.1f}% | {cpu_t}")
        ram_gb = telem.ram_used_mb / 1024.0
        total_ram_gb = telem.ram_total_mb / 1024.0
        self.gauge_ram.set_value(ram_gb, max(0.1, total_ram_gb), f"{telem.ram_percent:.0f}% of {total_ram_gb:.1f} GB | {ram_t}")
        self.gauge_hdd.set_value(hdd_u, 100.0, f"Busy: {hdd_u:.0f}% | {hdd_used:.0f}/{hdd_tot:.0f} GB | {hdd_t}")

        # GPU metrics
        if telem.gpu_devices:
            first_gpu = telem.gpu_devices[0]
            enc = first_gpu.get("enc_util", 0.0)
            gpu_3d = first_gpu.get("gpu_util", 0.0)
            vram_used = first_gpu.get("vram_used_mb", 0.0)
            vram_tot = first_gpu.get("vram_total_mb", 1.0)
            temp = first_gpu.get("temp_c", 0.0)

            temp_str = self._fmt_temp(temp)
            vendor = first_gpu.get("vendor", "")
            enc_label = "AMF Activity" if vendor == "AMD" else ("QSV Activity" if vendor == "Intel" else "Encoder Activity")
            self.gauge_enc.set_value(enc, 100.0, f"{enc_label} | {temp_str}")
            self.gauge_gpu.set_value(gpu_3d, 100.0, f"Compute: {gpu_3d:.0f}% | {temp_str}")
            self.gauge_vram.set_value(vram_used, max(1.0, vram_tot), f"{vram_used:.0f} / {vram_tot:.0f} MB")
        else:
            self.gauge_enc.set_value(0.0, 100.0, "Inactive | --°C")
            self.gauge_gpu.set_value(0.0, 100.0, "Inactive | --°C")
            self.gauge_vram.set_value(0.0, 1.0, "N/A")

        self.sparkline_widget.append_sample(telem)

    def refresh_devices_table(self) -> None:
        devs = self.hardware_mgr.devices
        self.table_devs.setRowCount(len(devs))

        for row, d in enumerate(devs):
            self.table_devs.setItem(row, 0, QTableWidgetItem(f"Device {d.index}"))
            self.table_devs.setItem(row, 1, QTableWidgetItem(d.name))

            badge_vendor = StatusBadge(d.vendor.lower())
            self.table_devs.setCellWidget(row, 2, badge_vendor)

            codecs_str = ", ".join(d.supported_codecs) if d.supported_codecs else "None"
            self.table_devs.setItem(row, 3, QTableWidgetItem(codecs_str))
            self.table_devs.setItem(row, 4, QTableWidgetItem(d.preferred_codec))
            self.table_devs.setItem(row, 5, QTableWidgetItem(str(d.active_jobs)))

    def set_worker_runner(self, runner: WorkerTaskRunner) -> None:
        self._worker_runner = runner

    def _on_rescan_clicked(self) -> None:
        if self._worker_runner is None:
            self.hardware_mgr.refresh_devices()
            self.refresh_devices_table()
            self.refresh_requested.emit()
            return
        self.btn_rescan.setEnabled(False)
        self.btn_rescan.setText("Scanning devices...")

        def _done(_res) -> None:
            self.btn_rescan.setEnabled(True)
            self.btn_rescan.setText("🔄 Re-Scan Hardware & Test Encoders")
            self.refresh_devices_table()
            self.refresh_requested.emit()

        def _err(_msg: str) -> None:
            self.btn_rescan.setEnabled(True)
            self.btn_rescan.setText("🔄 Re-Scan Hardware & Test Encoders")

        self._worker_runner.submit(self.hardware_mgr.refresh_devices, on_result=_done, on_error=_err)

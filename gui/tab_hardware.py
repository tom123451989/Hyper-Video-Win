"""Multi-GPU & Real-Time Hardware Telemetry dashboard for Hyper Video Win."""

from __future__ import annotations
from typing import Optional, List
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame
)
from PySide6.QtCore import Qt, Signal

from core.hardware import HardwareManager, HardwareTelemetry, GPUDevice
from core.database import JobDatabase
from gui.components import FluentCard, MetricGauge, StatusBadge, WorkerTaskRunner, SPACING

class TabHardware(QWidget):
    refresh_requested = Signal()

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

        self.refresh_devices_table()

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

"""System Tray Controller and Floating Telemetry / Jaap HUD for Hyper Set Tools v6."""

from __future__ import annotations

import os
import sys
from typing import Optional

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QIcon, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from core.hardware import HardwareTelemetry


def _resolve_default_tray_icon() -> QIcon:
    """Locate bundled application icon across dev and PyInstaller frozen layouts."""
    bases = []
    if hasattr(sys, "_MEIPASS"):
        bases.append(sys._MEIPASS)
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        bases.extend([exe_dir, os.path.join(exe_dir, "_internal")])
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bases.append(repo_root)

    for base in bases:
        for rel in (
            os.path.join("resources", "icon.png"),
            os.path.join("_internal", "resources", "icon.png"),
            os.path.join("resources", "icon.ico"),
            os.path.join("_internal", "resources", "icon.ico"),
        ):
            cand = os.path.join(base, rel)
            if os.path.isfile(cand):
                icon = QIcon(cand)
                if not icon.isNull():
                    return icon
    app = QApplication.instance()
    if app is not None and not app.windowIcon().isNull():
        return app.windowIcon()
    return QIcon()


class FloatingTelemetryHUD(QWidget):
    """Compact frameless always-on-top translucent dark HUD card with live telemetry & +1 Jaap."""

    jaap_increment_requested = Signal()
    restore_hub_requested = Signal()
    closed_by_user = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(
            parent,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("Hyper Set Tools • Live HUD")
        self.setFixedWidth(364)
        self._drag_offset: Optional[QPoint] = None
        self._positioned: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.card = QFrame(self)
        self.card.setObjectName("FloatingHudCard")
        self.card.setStyleSheet(
            """
            QFrame#FloatingHudCard {
                background-color: rgba(14, 19, 31, 232);
                border: 1px solid rgba(56, 189, 248, 120);
                border-radius: 12px;
            }
            QLabel {
                background: transparent;
                border: none;
                color: #F1F5F9;
            }
            QPushButton#HudPrimaryBtn {
                background-color: #0284C7;
                color: #FFFFFF;
                border: 1px solid #38BDF8;
                border-radius: 6px;
                padding: 5px 10px;
                font-weight: 700;
                font-size: 12px;
            }
            QPushButton#HudPrimaryBtn:hover {
                background-color: #0EA5E9;
            }
            QPushButton#HudSecondaryBtn {
                background-color: rgba(30, 41, 59, 220);
                color: #E2E8F0;
                border: 1px solid #475569;
                border-radius: 6px;
                padding: 5px 10px;
                font-weight: 600;
                font-size: 12px;
            }
            QPushButton#HudSecondaryBtn:hover {
                background-color: rgba(51, 65, 85, 235);
                border-color: #38BDF8;
            }
            QPushButton#HudCloseBtn {
                background: transparent;
                color: #94A3B8;
                border: none;
                font-weight: 700;
                font-size: 13px;
                padding: 0px;
            }
            QPushButton#HudCloseBtn:hover {
                color: #F87171;
            }
            """
        )
        root.addWidget(self.card)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        # Header row
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QLabel("⚡ Hyper Studio HUD")
        self.lbl_title.setStyleSheet("font-size: 12px; font-weight: 700; color: #38BDF8;")
        hdr.addWidget(self.lbl_title)

        self.lbl_status = QLabel("Ready")
        self.lbl_status.setStyleSheet("font-size: 11px; font-weight: 600; color: #94A3B8;")
        hdr.addWidget(self.lbl_status, 1)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("HudCloseBtn")
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setToolTip("Hide Floating HUD")
        self.btn_close.clicked.connect(self._on_close_clicked)
        hdr.addWidget(self.btn_close)
        lay.addLayout(hdr)

        # Live CPU / RAM / GPU / HDD pill
        self.lbl_telemetry = QLabel("CPU --% --°C  •  RAM --% --°C\nGPU --% --°C  •  HDD --% --°C")
        self.lbl_telemetry.setStyleSheet(
            "font-size: 11px; font-weight: 600; color: #E2E8F0; "
            "background-color: rgba(15, 23, 42, 180); "
            "border: 1px solid rgba(51, 65, 85, 160); "
            "border-radius: 7px; padding: 6px 8px;"
        )
        lay.addWidget(self.lbl_telemetry)

        # Mantra Jaap status + quick action buttons
        act_row = QHBoxLayout()
        act_row.setSpacing(8)

        self.lbl_jaap = QLabel("Jaap: --")
        self.lbl_jaap.setStyleSheet("font-size: 11px; font-weight: 600; color: #CBD5E1;")
        act_row.addWidget(self.lbl_jaap, 1)

        self.btn_jaap = QPushButton("📿 +1 Jaap")
        self.btn_jaap.setObjectName("HudPrimaryBtn")
        self.btn_jaap.setCursor(Qt.PointingHandCursor)
        self.btn_jaap.setToolTip("Increment active Mantra Jaap counter (+1)")
        self.btn_jaap.clicked.connect(self.jaap_increment_requested.emit)
        act_row.addWidget(self.btn_jaap)

        self.btn_restore = QPushButton("🏠 Restore Hub")
        self.btn_restore.setObjectName("HudSecondaryBtn")
        self.btn_restore.setCursor(Qt.PointingHandCursor)
        self.btn_restore.setToolTip("Restore Aurora Studio Hub window")
        self.btn_restore.clicked.connect(self.restore_hub_requested.emit)
        act_row.addWidget(self.btn_restore)
        lay.addLayout(act_row)

        self.adjustSize()

    @staticmethod
    def _fmt_temp(temp_c: object) -> str:
        if temp_c is not None:
            try:
                val = float(temp_c)
                if val > 0.0:
                    return f"{val:.0f}°C"
            except (TypeError, ValueError):
                pass
        return "--°C"

    def update_telemetry(
        self,
        telem: Optional[HardwareTelemetry],
        thermal_paused: bool = False,
        active_jobs: int = 0,
    ) -> None:
        """Refresh the compact telemetry pill and thermal/queue badge."""
        if telem is not None:
            cpu_u = float(getattr(telem, "cpu_util", 0.0) or 0.0)
            cpu_t = self._fmt_temp(getattr(telem, "cpu_temp_c", None))
            ram_p = float(getattr(telem, "ram_percent", 0.0) or 0.0)
            ram_t = self._fmt_temp(getattr(telem, "ram_temp_c", None))
            hdd_u = float(getattr(telem, "hdd_util", 0.0) or 0.0)
            hdd_t = self._fmt_temp(getattr(telem, "hdd_temp_c", None))

            gpu_u = 0.0
            gpu_t = "--°C"
            gpus = getattr(telem, "gpu_devices", None) or ()
            if gpus and isinstance(gpus[0], dict):
                gpu_u = float(gpus[0].get("gpu_util", 0.0) or 0.0)
                gpu_t = self._fmt_temp(gpus[0].get("temp_c"))

            self.lbl_telemetry.setText(
                f"CPU {cpu_u:.0f}% {cpu_t}  •  RAM {ram_p:.0f}% {ram_t}\n"
                f"GPU {gpu_u:.0f}% {gpu_t}  •  HDD {hdd_u:.0f}% {hdd_t}"
            )

        if thermal_paused:
            self.lbl_status.setText("🔥 Thermal Guard")
            self.lbl_status.setStyleSheet("font-size: 11px; font-weight: 700; color: #FBBF24;")
        elif active_jobs > 0:
            self.lbl_status.setText(f"⚡ {active_jobs} Active")
            self.lbl_status.setStyleSheet("font-size: 11px; font-weight: 700; color: #34D399;")
        else:
            self.lbl_status.setText("Ready")
            self.lbl_status.setStyleSheet("font-size: 11px; font-weight: 600; color: #94A3B8;")

    def update_jaap_count(self, mantra_name: str, count: int) -> None:
        short = (mantra_name or "Jaap").strip()
        if len(short) > 16:
            short = short[:15] + "…"
        self.lbl_jaap.setText(f"{short}: {int(count):,}")

    def position_near_corner(self) -> None:
        """Position the HUD cleanly in the bottom-right corner on first open."""
        if self._positioned:
            return
        screen = QApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            self.adjustSize()
            x = geom.right() - self.width() - 18
            y = geom.bottom() - self.height() - 18
            self.move(max(geom.left(), x), max(geom.top(), y))
        self._positioned = True

    def _on_close_clicked(self) -> None:
        self.hide()
        self.closed_by_user.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class StudioTrayController(QObject):
    """Graceful wrapper over QSystemTrayIcon (safe no-op when tray is unavailable on CI)."""

    show_window_requested = Signal()
    toggle_hud_requested = Signal()
    jaap_increment_requested = Signal()
    pause_resume_queue_requested = Signal()
    quit_app_requested = Signal()

    def __init__(
        self,
        parent: Optional[QObject] = None,
        icon: Optional[QIcon] = None,
        tooltip: str = "Hyper Set Tools v7.0 — Prism Workspace OS",
        auto_show: bool = True,
    ):
        super().__init__(parent)
        self._icon = icon if (icon is not None and not icon.isNull()) else _resolve_default_tray_icon()
        self._tooltip = tooltip

        # Build menu & actions unconditionally so headless tests and shortcuts work even without OS tray
        self.menu = QMenu()
        self.act_show = QAction("🏠 Show Window", self.menu)
        self.act_show.triggered.connect(self.show_window_requested.emit)
        self.menu.addAction(self.act_show)

        self.act_toggle_hud = QAction("⚡ Toggle Floating HUD", self.menu)
        self.act_toggle_hud.triggered.connect(self.toggle_hud_requested.emit)
        self.menu.addAction(self.act_toggle_hud)

        self.act_jaap = QAction("📿 Quick +1 Mantra Jaap", self.menu)
        self.act_jaap.triggered.connect(self.jaap_increment_requested.emit)
        self.menu.addAction(self.act_jaap)

        self.act_pause_resume = QAction("⏸ Pause Queue", self.menu)
        self.act_pause_resume.triggered.connect(self.pause_resume_queue_requested.emit)
        self.menu.addAction(self.act_pause_resume)

        self.menu.addSeparator()

        self.act_quit = QAction("✕ Quit App", self.menu)
        self.act_quit.triggered.connect(self.quit_app_requested.emit)
        self.menu.addAction(self.act_quit)

        self.tray_icon: Optional[QSystemTrayIcon] = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            tray = QSystemTrayIcon(self._icon, self)
            tray.setToolTip(self._tooltip)
            tray.setContextMenu(self.menu)
            tray.activated.connect(self._on_tray_activated)
            self.tray_icon = tray
            if auto_show:
                tray.show()

    @property
    def tray_available(self) -> bool:
        return self.tray_icon is not None

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window_requested.emit()

    def show(self) -> None:
        if self.tray_icon is not None:
            self.tray_icon.show()

    def hide(self) -> None:
        if self.tray_icon is not None:
            self.tray_icon.hide()

    def set_tooltip(self, tooltip: str) -> None:
        self._tooltip = tooltip
        if self.tray_icon is not None:
            self.tray_icon.setToolTip(tooltip)

    def set_icon(self, icon: QIcon) -> None:
        if icon is not None and not icon.isNull():
            self._icon = icon
            if self.tray_icon is not None:
                self.tray_icon.setIcon(icon)

    def show_message(
        self,
        title: str,
        message: str,
        icon: QSystemTrayIcon.MessageIcon = QSystemTrayIcon.Information,
        msecs: int = 3500,
    ) -> None:
        if self.tray_icon is not None and self.tray_icon.isVisible():
            self.tray_icon.showMessage(title, message, icon, msecs)

    def set_queue_paused(self, paused: bool) -> None:
        self.act_pause_resume.setText("▶ Resume Queue" if paused else "⏸ Pause Queue")

    def set_hud_visible(self, visible: bool) -> None:
        self.act_toggle_hud.setText("⚡ Hide Floating HUD" if visible else "⚡ Show Floating HUD")

    def cleanup(self) -> None:
        if self.tray_icon is not None:
            try:
                self.tray_icon.hide()
                self.tray_icon.deleteLater()
            except Exception:
                pass
            self.tray_icon = None
        if getattr(self, "menu", None) is not None:
            try:
                self.menu.close()
                self.menu.deleteLater()
            except Exception:
                pass

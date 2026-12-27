"""Windows 11 Frameless Fluent Custom Setup Front-End for Hyper Set Tools v7.0.0 (Prism Workspace OS).

Native Single-Pass Architecture:
  - Step 1: Hero Welcome screen (Icon, Version, Install CTA, Customize options drawer)
  - Step 2: Real-Time Byte & File Progress screen streaming HyperSetTools_Payload.zip
            directly to the target folder (0-100%, zero nested payload EXE popups)
  - Step 3: Completion screen with animated QPainter checkmark + Launch App CTA
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import zipfile
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from win_integration import (
        APP_EXE_NAME,
        APP_NAME,
        APP_VERSION,
        clean_previous_install_files,
        default_install_dir,
        delete_user_database,
        register_installed_app,
        stop_running_app,
    )
except ImportError:
    from installer_app.win_integration import (
        APP_EXE_NAME,
        APP_NAME,
        APP_VERSION,
        clean_previous_install_files,
        default_install_dir,
        delete_user_database,
        register_installed_app,
        stop_running_app,
    )

APP_SUBTITLE = "Prism Workspace OS • 11-in-1 Desktop Video, Mantra, Markdown, PDF, Grid & Spreadsheet Suite"
SETUP_APP_USER_MODEL_ID = "HyperSetTools.Installer.Windows11.Setup"


def _set_installer_app_id() -> None:
    """Bind a dedicated Windows AppUserModelID so the installer never falls back to a generic taskbar icon."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(SETUP_APP_USER_MODEL_ID)
        except Exception:
            pass


def _load_installer_icon() -> QIcon:
    """Build a multi-resolution QIcon from bundled PNG/ICO without depending on qico imageformat plugin."""
    icon = QIcon()
    png_p = _res_path(os.path.join("resources", "icon.png"))
    if os.path.exists(png_p):
        pm = QPixmap(png_p)
        if not pm.isNull():
            for sz in (16, 24, 32, 48, 64, 128, 256):
                icon.addPixmap(pm.scaled(sz, sz, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            icon.addFile(png_p)
    ico_p = _res_path(os.path.join("resources", "icon.ico"))
    if os.path.exists(ico_p):
        icon.addFile(ico_p)
    return icon


def _res_path(rel_path: str) -> str:
    if hasattr(sys, "_MEIPASS"):
        p = os.path.join(sys._MEIPASS, rel_path)
        if os.path.exists(p):
            return p
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, rel_path)


def _default_install_dir() -> str:
    return default_install_dir()


def extract_payload_zip(
    zip_path: str,
    target_dir: str,
    progress_cb: Optional[Callable[[int, int, int, int, str], None]] = None,
) -> int:
    """Stream-extract *zip_path* into *target_dir*, reporting exact byte & file counts."""
    os.makedirs(target_dir, exist_ok=True)
    target_real = os.path.realpath(target_dir)

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        total_files = len(infos)
        total_bytes = max(1, sum(max(0, info.file_size) for info in infos))
        bytes_written = 0
        done_files = 0
        buf_size = 256 * 1024

        for info in zf.infolist():
            rel = info.filename.replace("\\", "/").lstrip("/")
            if not rel:
                continue
            dest = os.path.realpath(os.path.join(target_real, rel))
            if dest != target_real and not dest.startswith(target_real + os.sep):
                raise RuntimeError(f"Unsafe archive entry path: {info.filename}")

            if info.is_dir():
                os.makedirs(dest, exist_ok=True)
                continue

            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as dst:
                while True:
                    chunk = src.read(buf_size)
                    if not chunk:
                        break
                    dst.write(chunk)
                    bytes_written += len(chunk)
                    if progress_cb is not None:
                        progress_cb(bytes_written, total_bytes, done_files, total_files, rel)

            done_files += 1
            if progress_cb is not None:
                progress_cb(bytes_written, total_bytes, done_files, total_files, rel)

    return total_bytes


class AnimatedCheckmark(QWidget):
    """Smooth QPainter circular stroke + checkmark badge animation."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(88, 88)
        self._progress = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(600)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_step)

    def _on_step(self, val) -> None:
        self._progress = float(val)
        self.update()

    def play(self) -> None:
        self._anim.stop()
        self._anim.start()

    def set_done_immediate(self) -> None:
        self._progress = 1.0
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(8, 8, 72, 72)

        # Glow fill
        p.setBrush(QColor(16, 185, 129, int(35 * self._progress)))
        p.setPen(QPen(QColor("#10b981"), 3.5, Qt.SolidLine, Qt.RoundCap))
        span = int(-360 * 16 * min(1.0, self._progress * 1.35))
        p.drawArc(rect, 90 * 16, span)

        if self._progress > 0.35:
            t = min(1.0, (self._progress - 0.35) / 0.65)
            path = QPainterPath()
            p1 = (28.0, 46.0)
            p2 = (39.0, 57.0)
            p3 = (61.0, 33.0)
            path.moveTo(*p1)
            if t < 0.45:
                st = t / 0.45
                path.lineTo(p1[0] + (p2[0] - p1[0]) * st, p1[1] + (p2[1] - p1[1]) * st)
            else:
                path.lineTo(*p2)
                st = (t - 0.45) / 0.55
                path.lineTo(p2[0] + (p3[0] - p2[0]) * st, p2[1] + (p3[1] - p2[1]) * st)
            p.setPen(QPen(QColor("#34d399"), 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)


class CustomSetupWindow(QWidget):
    """Frameless Windows 11 rounded dark Fluent installer wizard."""

    _install_finished = Signal(int, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle(f"{APP_NAME} Setup v{APP_VERSION}")
        self._app_icon = _load_installer_icon()
        if not self._app_icon.isNull():
            self.setWindowIcon(self._app_icon)
        self._win32_hicons: list[int] = []
        self._win32_icon_applied = False
        self.resize(620, 490)
        self._drag_pos: Optional[QPoint] = None

        self._expected_bytes = self._load_expected_bytes()
        self._installing = False
        self._target_dir = _default_install_dir()
        self._progress_lock = threading.Lock()
        self._progress_state = {
            "pct": 0,
            "stage": "Preparing installer...",
            "detail": "",
        }
        self._install_finished.connect(self._on_backend_done)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(50)
        self._poll_timer.timeout.connect(self._update_progress_telemetry)

        self._build_ui()

    def _load_expected_bytes(self) -> int:
        meta = _res_path(os.path.join("build", "payload_meta.json"))
        if os.path.exists(meta):
            try:
                with open(meta, "r", encoding="utf-8") as f:
                    return max(10_000_000, int(json.load(f).get("expected_bytes", 350_000_000)))
            except Exception:
                pass
        return 350_000_000

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        self.shell = QFrame()
        self.shell.setObjectName("InstallerShell")
        self.shell.setStyleSheet(
            """
            QFrame#InstallerShell {
                background-color: #0e131f;
                border: 1px solid #28344b;
                border-radius: 14px;
            }
            QLabel { color: #f1f5f9; font-family: "Segoe UI Variable", "Segoe UI", sans-serif; }
            QLabel#Muted { color: #94a3b8; font-size: 12px; }
            QLabel#Badge {
                background: rgba(56, 189, 248, 0.14);
                color: #38bdf8;
                border: 1px solid rgba(56, 189, 248, 0.42);
                border-radius: 10px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton {
                background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
                border-radius: 7px; padding: 6px 14px; font-size: 12px; font-weight: 600;
            }
            QPushButton:hover { background: #293548; border-color: #475569; }
            QPushButton#CaptionBtn, QPushButton#CaptionClose {
                background: transparent; border: none; color: #94a3b8;
                border-radius: 14px; font-size: 13px; padding: 0; min-width: 28px; min-height: 28px;
            }
            QPushButton#CaptionBtn:hover { background: #1e293b; color: #ffffff; }
            QPushButton#CaptionClose:hover { background: #dc2626; color: #ffffff; }
            QPushButton#PrimaryCTA {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078d4, stop:1 #0ea5e9);
                color: #ffffff; border: none; border-radius: 10px;
                padding: 12px 32px; font-size: 14px; font-weight: 700;
            }
            QPushButton#PrimaryCTA:hover { background: #0284c7; }
            QPushButton#LinkBtn {
                background: transparent; border: none; color: #38bdf8;
                font-size: 12px; font-weight: 600;
            }
            QPushButton#LinkBtn:hover { text-decoration: underline; }
            QFrame#Drawer {
                background: #161d2e; border: 1px solid #28344b; border-radius: 10px;
            }
            QLineEdit {
                background: #0b101b; color: #e2e8f0; border: 1px solid #334155;
                border-radius: 7px; padding: 6px 10px; font-size: 12px;
            }
            QCheckBox { color: #cbd5e1; font-size: 12px; }
            QProgressBar {
                background: #1a2234; border: 1px solid #2b3750; border-radius: 6px;
                height: 10px; text-align: center;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0078d4, stop:1 #38bdf8);
                border-radius: 5px;
            }
            """
        )

        shadow = QGraphicsDropShadowEffect(self.shell)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 140))
        self.shell.setGraphicsEffect(shadow)

        s_lay = QVBoxLayout(self.shell)
        s_lay.setContentsMargins(18, 12, 18, 18)
        s_lay.setSpacing(10)

        # Frameless Title Bar
        title_bar = QHBoxLayout()
        title_bar.setSpacing(8)
        icon_mini = QLabel()
        ico_png = _res_path(os.path.join("resources", "icon.png"))
        if os.path.exists(ico_png):
            pm_mini = QPixmap(ico_png)
            if not pm_mini.isNull():
                icon_mini.setPixmap(pm_mini.scaled(18, 18, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        title_bar.addWidget(icon_mini)
        lbl_tb = QLabel(f"{APP_NAME} Installer")
        lbl_tb.setStyleSheet("font-size: 12px; font-weight: 600; color: #94a3b8;")
        title_bar.addWidget(lbl_tb)
        title_bar.addStretch()

        btn_min = QPushButton("—")
        btn_min.setObjectName("CaptionBtn")
        btn_min.clicked.connect(self.showMinimized)
        title_bar.addWidget(btn_min)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("CaptionClose")
        self.btn_close.clicked.connect(self._on_close_clicked)
        title_bar.addWidget(self.btn_close)
        s_lay.addLayout(title_bar)

        self.stack = QStackedWidget()
        s_lay.addWidget(self.stack, 1)

        # --- Step 1: Hero Welcome ---
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        l1.setContentsMargins(20, 8, 20, 8)
        l1.setSpacing(10)
        l1.addStretch(1)

        lbl_icon = QLabel()
        lbl_icon.setAlignment(Qt.AlignCenter)
        icon_p = _res_path(os.path.join("resources", "icon.png"))
        if os.path.exists(icon_p):
            lbl_icon.setPixmap(QPixmap(icon_p).scaled(86, 86, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        l1.addWidget(lbl_icon)

        lbl_h1 = QLabel(APP_NAME)
        lbl_h1.setAlignment(Qt.AlignCenter)
        lbl_h1.setStyleSheet("font-size: 26px; font-weight: 800;")
        l1.addWidget(lbl_h1)

        badge_row = QHBoxLayout()
        badge_row.addStretch()
        lbl_ver = QLabel(f"v{APP_VERSION}  •  Prism Workspace OS Edition")
        lbl_ver.setObjectName("Badge")
        badge_row.addWidget(lbl_ver)
        badge_row.addStretch()
        l1.addLayout(badge_row)

        lbl_sub = QLabel(APP_SUBTITLE)
        lbl_sub.setObjectName("Muted")
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setWordWrap(True)
        l1.addWidget(lbl_sub)

        l1.addSpacing(8)
        cta_row = QHBoxLayout()
        cta_row.addStretch()
        self.btn_install = QPushButton("Install Now")
        self.btn_install.setObjectName("PrimaryCTA")
        self.btn_install.setCursor(Qt.PointingHandCursor)
        self.btn_install.clicked.connect(self.start_install)
        cta_row.addWidget(self.btn_install)
        cta_row.addStretch()
        l1.addLayout(cta_row)

        self.btn_customize = QPushButton("Customize installation options ▾")
        self.btn_customize.setObjectName("LinkBtn")
        self.btn_customize.setCursor(Qt.PointingHandCursor)
        self.btn_customize.clicked.connect(self._toggle_customize)
        l1.addWidget(self.btn_customize, 0, Qt.AlignCenter)

        self.drawer = QFrame()
        self.drawer.setObjectName("Drawer")
        self.drawer.setVisible(False)
        dl = QVBoxLayout(self.drawer)
        dl.setContentsMargins(12, 10, 12, 10)
        dl.setSpacing(6)

        dir_row = QHBoxLayout()
        self.edit_dir = QLineEdit(self._target_dir)
        dir_row.addWidget(QLabel("Folder:"))
        dir_row.addWidget(self.edit_dir, 1)
        btn_dir = QPushButton("Browse...")
        btn_dir.clicked.connect(self._browse_dir)
        dir_row.addWidget(btn_dir)
        dl.addLayout(dir_row)

        opt_row = QHBoxLayout()
        self.chk_desktop = QCheckBox("Desktop Shortcut")
        self.chk_desktop.setChecked(True)
        self.chk_startmenu = QCheckBox("Start Menu Shortcut")
        self.chk_startmenu.setChecked(True)
        self.chk_path = QCheckBox("Add to PATH")
        self.chk_path.setChecked(True)
        opt_row.addWidget(self.chk_desktop)
        opt_row.addWidget(self.chk_startmenu)
        opt_row.addWidget(self.chk_path)
        dl.addLayout(opt_row)

        self.chk_app_shortcuts = QCheckBox("Create Start Menu quick-launch shortcuts for all 11 apps")
        self.chk_app_shortcuts.setChecked(True)
        dl.addWidget(self.chk_app_shortcuts)

        self.chk_keep_db = QCheckBox("Keep existing hyper_video.db data across all 11 apps (Recommended)")
        self.chk_keep_db.setChecked(True)
        dl.addWidget(self.chk_keep_db)
        l1.addWidget(self.drawer)
        l1.addStretch(1)
        self.stack.addWidget(p1)

        # --- Step 2: Animated Progress ---
        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        l2.setContentsMargins(36, 20, 36, 20)
        l2.setSpacing(14)
        l2.addStretch()

        self.lbl_pct = QLabel("0%")
        self.lbl_pct.setAlignment(Qt.AlignCenter)
        self.lbl_pct.setStyleSheet("font-size: 36px; font-weight: 800; color: #38bdf8;")
        l2.addWidget(self.lbl_pct)

        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 100)
        self.prog_bar.setValue(0)
        self.prog_bar.setTextVisible(False)
        l2.addWidget(self.prog_bar)

        self.lbl_stage = QLabel("Preparing installer...")
        self.lbl_stage.setAlignment(Qt.AlignCenter)
        self.lbl_stage.setStyleSheet("font-size: 14px; font-weight: 600;")
        l2.addWidget(self.lbl_stage)

        self.lbl_dest_info = QLabel("")
        self.lbl_dest_info.setObjectName("Muted")
        self.lbl_dest_info.setAlignment(Qt.AlignCenter)
        self.lbl_dest_info.setWordWrap(True)
        l2.addWidget(self.lbl_dest_info)
        l2.addStretch()
        self.stack.addWidget(p2)

        # --- Step 3: Completion ---
        p3 = QWidget()
        l3 = QVBoxLayout(p3)
        l3.setContentsMargins(28, 18, 28, 18)
        l3.setSpacing(12)
        l3.addStretch()

        self.check_anim = AnimatedCheckmark()
        l3.addWidget(self.check_anim, 0, Qt.AlignCenter)

        lbl_done = QLabel(f"{APP_NAME} Ready!")
        lbl_done.setAlignment(Qt.AlignCenter)
        lbl_done.setStyleSheet("font-size: 24px; font-weight: 800;")
        l3.addWidget(lbl_done)

        self.lbl_done_sub = QLabel("")
        self.lbl_done_sub.setObjectName("Muted")
        self.lbl_done_sub.setAlignment(Qt.AlignCenter)
        self.lbl_done_sub.setWordWrap(True)
        l3.addWidget(self.lbl_done_sub)

        btn_launch_row = QHBoxLayout()
        btn_launch_row.addStretch()
        self.btn_launch = QPushButton("Launch App")
        self.btn_launch.setObjectName("PrimaryCTA")
        self.btn_launch.setCursor(Qt.PointingHandCursor)
        self.btn_launch.clicked.connect(self._launch_installed_app)
        btn_launch_row.addWidget(self.btn_launch)
        btn_launch_row.addStretch()
        l3.addLayout(btn_launch_row)

        btn_exit = QPushButton("Close Setup")
        btn_exit.setObjectName("LinkBtn")
        btn_exit.clicked.connect(self.close)
        l3.addWidget(btn_exit, 0, Qt.AlignCenter)
        l3.addStretch()
        self.stack.addWidget(p3)

        outer.addWidget(self.shell)

    # Frameless drag support
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and event.position().y() <= 48:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, _event) -> None:
        self._drag_pos = None

    def _on_close_clicked(self) -> None:
        if self._installing:
            return
        self.close()

    def _toggle_customize(self) -> None:
        vis = not self.drawer.isVisible()
        self.drawer.setVisible(vis)
        self.btn_customize.setText("Hide customization options ▴" if vis else "Customize installation options ▾")

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose Installation Folder", self.edit_dir.text())
        if d:
            self.edit_dir.setText(os.path.join(d, APP_NAME) if os.path.basename(d) != APP_NAME else d)

    def _set_progress_state(self, pct: int, stage: str, detail: str = "") -> None:
        with self._progress_lock:
            self._progress_state["pct"] = max(0, min(100, int(pct)))
            self._progress_state["stage"] = stage
            self._progress_state["detail"] = detail

    def start_install(self) -> None:
        self._target_dir = self.edit_dir.text().strip() or _default_install_dir()
        payload_zip = _res_path(os.path.join("build", "HyperSetTools_Payload.zip"))
        if not os.path.exists(payload_zip):
            QMessageBox.critical(
                self,
                "Installer Payload Missing",
                f"Expected application payload not found:\n{payload_zip}\nPlease rebuild via build_release.py.",
            )
            return

        self._installing = True
        self.btn_close.setEnabled(False)
        self.lbl_dest_info.setText(f"Destination: {self._target_dir}")
        self._set_progress_state(0, "Preparing installation directory...", f"Destination: {self._target_dir}")
        self.prog_bar.setValue(0)
        self.lbl_pct.setText("0%")
        self.lbl_stage.setText("Preparing installation directory...")
        self.stack.setCurrentIndex(1)
        self._poll_timer.start()

        target_dir = self._target_dir
        opt_desktop = self.chk_desktop.isChecked()
        opt_startmenu = self.chk_startmenu.isChecked()
        opt_path = self.chk_path.isChecked()
        opt_app_shortcuts = self.chk_app_shortcuts.isChecked()
        opt_keep_db = self.chk_keep_db.isChecked()

        def _worker() -> None:
            try:
                self._set_progress_state(1, "Closing any running instances...", f"Destination: {target_dir}")
                stop_running_app()

                self._set_progress_state(2, "Cleaning previous application files...", f"Destination: {target_dir}")
                clean_previous_install_files(target_dir)

                if not opt_keep_db:
                    self._set_progress_state(3, "Resetting user database (Fresh Start)...", f"Destination: {target_dir}")
                    delete_user_database()

                self._set_progress_state(4, "Starting archive extraction...", f"Destination: {target_dir}")

                def _on_extract_progress(
                    written: int, total: int, done_files: int, total_files: int, rel_name: str
                ) -> None:
                    frac = min(1.0, max(0.0, written / float(max(1, total))))
                    pct = 4 + int(round(frac * 86))
                    mb_done = written / (1024 * 1024)
                    mb_tot = total / (1024 * 1024)
                    fname = os.path.basename(rel_name)
                    self._set_progress_state(
                        min(90, pct),
                        f"Extracting files ({done_files:,} / {total_files:,}) — {mb_done:.1f} / {mb_tot:.1f} MB",
                        f"Installing: {fname}",
                    )

                extracted_bytes = extract_payload_zip(payload_zip, target_dir, progress_cb=_on_extract_progress)

                self._set_progress_state(
                    92,
                    "Creating Start Menu & Desktop shortcuts (AppUserModelID)...",
                    f"Destination: {target_dir}",
                )
                register_installed_app(
                    target_dir,
                    total_bytes=extracted_bytes,
                    desktop=opt_desktop,
                    startmenu=opt_startmenu,
                    add_path=opt_path,
                    app_shortcuts=opt_app_shortcuts,
                )

                self._set_progress_state(98, "Finalizing Windows Installed Apps registration...", f"Destination: {target_dir}")
                self._install_finished.emit(0, "")
            except Exception as exc:
                self._install_finished.emit(-1, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _update_progress_telemetry(self) -> None:
        with self._progress_lock:
            pct = self._progress_state["pct"]
            stage = self._progress_state["stage"]
            detail = self._progress_state["detail"]
        self.prog_bar.setValue(pct)
        self.lbl_pct.setText(f"{pct}%")
        self.lbl_stage.setText(stage)
        if detail:
            self.lbl_dest_info.setText(detail)

    def _on_backend_done(self, exit_code: int, err_txt: str) -> None:
        self._poll_timer.stop()
        self._installing = False
        self.btn_close.setEnabled(True)
        if exit_code != 0:
            self.stack.setCurrentIndex(0)
            QMessageBox.critical(
                self,
                "Installation Failed",
                f"Setup engine exited with code {exit_code}.\n{err_txt}",
            )
            return

        self.prog_bar.setValue(100)
        self.lbl_pct.setText("100%")
        self.lbl_stage.setText("Completed!")
        self.lbl_done_sub.setText(
            f"Installed cleanly to:\n{self._target_dir}\n\nRegistered in Windows Installed Apps with native uninstaller & taskbar grouping."
        )
        self.stack.setCurrentIndex(2)
        self.check_anim.play()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_native_win32_icons()

    def _apply_native_win32_icons(self) -> None:
        """Send WM_SETICON directly to the frameless HWND so Windows 11 taskbar always renders our icon."""
        if self._win32_icon_applied or sys.platform != "win32":
            return
        if (os.environ.get("QT_QPA_PLATFORM") or "").strip().lower() == "offscreen":
            return
        ico_p = _res_path(os.path.join("resources", "icon.ico"))
        if not os.path.exists(ico_p):
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = int(self.winId())
            if not hwnd:
                return
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            h_big = user32.LoadImageW(None, ico_p, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
            h_small = user32.LoadImageW(None, ico_p, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
            if h_big:
                self._win32_hicons.append(int(h_big))
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
            if h_small:
                self._win32_hicons.append(int(h_small))
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
            self._win32_icon_applied = True
        except Exception:
            pass

    def _launch_installed_app(self) -> None:
        exe_path = os.path.join(self._target_dir, APP_EXE_NAME)
        if os.path.isfile(exe_path):
            subprocess.Popen([exe_path], cwd=self._target_dir)
        self.close()


def main() -> None:
    _set_installer_app_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(f"{APP_NAME} Installer")
    app.setOrganizationName("Chotu TPP")
    app_icon = _load_installer_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)
    win = CustomSetupWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

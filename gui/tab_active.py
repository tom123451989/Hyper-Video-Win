"""Active Processing Monitor tab for Hyper Video Win."""

from __future__ import annotations
import os
import time
from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QPlainTextEdit, QFrame, QMessageBox
)
from PySide6.QtCore import Qt, Signal

from core.database import JobDatabase
from core.ffmpeg_engine import JobProgress
from core.process_utils import open_path
from gui.components import FluentCard, StatusBadge, format_number_human

class TabActive(QWidget):
    pause_clicked = Signal(str)
    resume_clicked = Signal(str)
    cancel_clicked = Signal(str)
    new_job_clicked = Signal()
    retry_clicked = Signal(str)

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.active_job_id: Optional[str] = None
        self._start_time: Optional[float] = None
        self._current_final_file: Optional[str] = None

        layout = QVBoxLayout(self)
        main_margins = (20, 20, 20, 20)
        layout.setContentsMargins(*main_margins)
        layout.setSpacing(16)

        # 1. Main Active Job Card
        self.card_active = FluentCard("🎬 Active Video Processing", "Live transcoding telemetry and progress")

        # Job Name & Status Header
        hdr_layout = QHBoxLayout()
        self.lbl_job_name = QLabel("No active job currently running")
        self.lbl_job_name.setObjectName("ActiveJobTitle")
        hdr_layout.addWidget(self.lbl_job_name, 1)

        self.badge_status = StatusBadge("idle")
        hdr_layout.addWidget(self.badge_status)
        self.card_active.add_layout(hdr_layout)

        # Round status banner
        self.lbl_round_info = QLabel("Rounds: 0/0 | Multiplier: 0x")
        self.lbl_round_info.setObjectName("ActiveRoundInfo")
        self.card_active.add_widget(self.lbl_round_info)

        # Progress bar
        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 100)
        self.prog_bar.setValue(0)
        self.prog_bar.setFixedHeight(20)
        self.prog_bar.setFormat("%p%")
        self.card_active.add_widget(self.prog_bar)

        # Telemetry metrics row
        chips_layout = QHBoxLayout()
        chips_layout.setSpacing(10)

        def make_chip(title: str, default: str) -> tuple[QFrame, QLabel]:
            fr = QFrame()
            fr.setObjectName("TelemetryChip")
            vb = QVBoxLayout(fr)
            vb.setContentsMargins(4, 4, 4, 4)
            vb.setSpacing(2)
            t = QLabel(title.upper())
            t.setObjectName("ChipTitle")
            v = QLabel(default)
            v.setObjectName("ChipValue")
            vb.addWidget(t)
            vb.addWidget(v)
            return fr, v

        c_speed, self.lbl_speed = make_chip("Speed", "--")
        c_fps, self.lbl_fps = make_chip("Encoder FPS", "--")
        c_eta, self.lbl_eta = make_chip("ETA", "--:--")
        c_elapsed, self.lbl_elapsed = make_chip("Elapsed", "--:--")

        chips_layout.addWidget(c_speed)
        chips_layout.addWidget(c_fps)
        chips_layout.addWidget(c_eta)
        chips_layout.addWidget(c_elapsed)
        self.card_active.add_layout(chips_layout)

        # Controls row
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_pause = QPushButton("⏸️ Pause Process")
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        btn_layout.addWidget(self.btn_pause)

        self.btn_cancel = QPushButton("⏹️ Cancel Process")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.clicked.connect(self._on_cancel_clicked)
        btn_layout.addWidget(self.btn_cancel)

        self.btn_open_video = QPushButton("🎬 Open Output Video")
        self.btn_open_video.setObjectName("PrimaryBtn")
        self.btn_open_video.clicked.connect(self._on_open_video_clicked)
        self.btn_open_video.setVisible(False)
        btn_layout.addWidget(self.btn_open_video)

        self.btn_open_folder = QPushButton("📂 Open Folder")
        self.btn_open_folder.clicked.connect(self._on_open_folder_clicked)
        self.btn_open_folder.setVisible(False)
        btn_layout.addWidget(self.btn_open_folder)

        self.btn_retry = QPushButton("🔄 Retry Job")
        self.btn_retry.clicked.connect(self._on_retry_clicked)
        self.btn_retry.setVisible(False)
        btn_layout.addWidget(self.btn_retry)

        self.btn_new_job = QPushButton("➕ Start New Job")
        self.btn_new_job.clicked.connect(lambda: self.new_job_clicked.emit())
        self.btn_new_job.setVisible(False)
        btn_layout.addWidget(self.btn_new_job)

        self.card_active.add_layout(btn_layout)
        layout.addWidget(self.card_active)

        # 2. Execution Log Card
        card_log = FluentCard("📜 Real-Time Transcoding Log", "Live stdout/stderr stream from FFmpeg")
        self.txt_log = QPlainTextEdit()
        self.txt_log.setObjectName("LogView")
        self.txt_log.setReadOnly(True)
        self.txt_log.setLineWrapMode(QPlainTextEdit.NoWrap)
        card_log.add_widget(self.txt_log)
        layout.addWidget(card_log, 1)

        self._update_action_buttons("idle")

    def _update_action_buttons(self, status: str, final_file: Optional[str] = None) -> None:
        """Dynamically toggle control buttons so Pause/Cancel are hidden when completed or stopped."""
        status = (status or "").lower()
        if final_file:
            self._current_final_file = final_file
        elif not self._current_final_file and self.active_job_id:
            j = self.db.get_job(self.active_job_id)
            if j:
                self._current_final_file = j.get("final_file")

        if status in ("running", "speeding_up", "joining"):
            self.btn_pause.setVisible(True)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("⏸️ Pause Process")
            self.btn_cancel.setVisible(True)
            self.btn_cancel.setEnabled(True)
            self.btn_open_video.setVisible(False)
            self.btn_open_folder.setVisible(False)
            self.btn_retry.setVisible(False)
            self.btn_new_job.setVisible(False)

        elif status == "paused":
            self.btn_pause.setVisible(True)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("▶️ Resume Process")
            self.btn_cancel.setVisible(True)
            self.btn_cancel.setEnabled(True)
            self.btn_open_video.setVisible(False)
            self.btn_open_folder.setVisible(False)
            self.btn_retry.setVisible(False)
            self.btn_new_job.setVisible(False)

        elif status == "queued":
            self.btn_pause.setVisible(True)
            self.btn_pause.setEnabled(True)
            self.btn_pause.setText("⏸️ Pause Process")
            self.btn_cancel.setVisible(True)
            self.btn_cancel.setEnabled(True)
            self.btn_open_video.setVisible(False)
            self.btn_open_folder.setVisible(False)
            self.btn_retry.setVisible(False)
            self.btn_new_job.setVisible(False)

        elif status == "completed":
            self.btn_pause.setVisible(False)
            self.btn_cancel.setVisible(False)
            has_file = bool(self._current_final_file and os.path.isfile(self._current_final_file))
            self.btn_open_video.setVisible(True)
            self.btn_open_video.setEnabled(has_file)
            self.btn_open_folder.setVisible(True)
            self.btn_open_folder.setEnabled(bool(self._current_final_file))
            self.btn_new_job.setVisible(True)
            self.btn_retry.setVisible(False)

        elif status in ("failed", "cancelled"):
            self.btn_pause.setVisible(False)
            self.btn_cancel.setVisible(False)
            self.btn_open_video.setVisible(False)
            self.btn_open_folder.setVisible(False)
            self.btn_retry.setVisible(True)
            self.btn_new_job.setVisible(True)

        else:  # idle
            self.btn_pause.setVisible(False)
            self.btn_cancel.setVisible(False)
            self.btn_open_video.setVisible(False)
            self.btn_open_folder.setVisible(False)
            self.btn_retry.setVisible(False)
            self.btn_new_job.setVisible(True)

    def set_active_job(self, job_id: str) -> None:
        self.active_job_id = job_id
        self._start_time = time.time()
        job = self.db.get_job(job_id)
        if job:
            self.lbl_job_name.setText(job["name"])
            self.badge_status.set_status(job["status"])
            self._current_final_file = job.get("final_file")

            status = job["status"].lower()
            if status == "completed":
                self.lbl_round_info.setText("✅ All Processing Completed & Output Verified!")
                self.prog_bar.setValue(100)
                self.lbl_speed.setText("Done")
                self.lbl_fps.setText("0.0")
                self.lbl_eta.setText("00:00")
            elif status in ("failed", "cancelled"):
                self.lbl_round_info.setText(f"❌ Process {status.upper()}: {job.get('error_message') or ''}")
                self.prog_bar.setValue(int(job.get("progress", 0)))
                self.lbl_speed.setText("--")
                self.lbl_fps.setText("--")
                self.lbl_eta.setText("--:--")
            else:
                eff_text = format_number_human(job.get("effective_repeats", 0))
                self.lbl_round_info.setText(
                    f"Round {job['current_round']}/{job['total_rounds']} | "
                    f"Effective: {eff_text} copies"
                )
                self.prog_bar.setValue(int(job["progress"]))
                self.lbl_speed.setText("--")
                self.lbl_fps.setText("--")
                self.lbl_eta.setText("--:--")

            self.lbl_elapsed.setText("00:00")
            self.txt_log.clear()
            self._update_action_buttons(job["status"], job.get("final_file"))

    def update_progress(self, prog: JobProgress) -> None:
        if prog.job_id != self.active_job_id:
            self.active_job_id = prog.job_id

        if not self._start_time:
            self._start_time = time.time()

        self.badge_status.set_status("running")
        self._update_action_buttons("running")

        speed_str = (prog.speed or "").strip()
        if not speed_str or speed_str == "N/A":
            speed_str = "1.0x"
        self.lbl_speed.setText(speed_str)

        fps_val = prog.fps if prog.fps is not None else 0.0
        self.lbl_fps.setText(f"{fps_val:.1f}")

        # Format ETA
        if prog.eta_sec > 0:
            m, s = divmod(int(prog.eta_sec), 60)
            h, m = divmod(m, 60)
            self.lbl_eta.setText(f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}")
        else:
            self.lbl_eta.setText("--:--")

        # Elapsed
        el = max(0, int(time.time() - self._start_time))
        m, s = divmod(el, 60)
        h, m = divmod(m, 60)
        self.lbl_elapsed.setText(f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}")

        job = self.db.get_job(prog.job_id)
        if job:
            self.lbl_job_name.setText(job["name"])
            self.lbl_round_info.setText(
                f"Round {prog.round_idx}/{job['total_rounds']} - {prog.step.upper()} "
                f"({prog.current_time_sec:.1f}s / {prog.target_duration_sec:.1f}s)"
            )
            self.prog_bar.setValue(int(job["progress"]))

    def append_log(self, job_id: str, line: str) -> None:
        if not self.active_job_id or self.active_job_id == job_id:
            self.txt_log.appendPlainText(line)
            # Auto-scroll to bottom
            sb = self.txt_log.verticalScrollBar()
            sb.setValue(sb.maximum())

    def set_job_completed(self, job_id: str, final_file: str) -> None:
        if self.active_job_id == job_id:
            self.badge_status.set_status("completed")
            self.prog_bar.setValue(100)
            self.lbl_round_info.setText("✅ All Processing Completed & Output Verified!")
            self.lbl_speed.setText("Done")
            self.lbl_fps.setText("0.0")
            self.lbl_eta.setText("00:00")
            if self._start_time:
                el = max(0, int(time.time() - self._start_time))
                m, s = divmod(el, 60)
                h, m = divmod(m, 60)
                dur = f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
                self.lbl_elapsed.setText(f"{dur} (Final)")

            self.txt_log.appendPlainText(f"\n✅ SUCCESS: Job completed! Output: {final_file}\n")
            self._update_action_buttons("completed", final_file)

    def set_job_failed(self, job_id: str, error_msg: str) -> None:
        if self.active_job_id == job_id:
            self.badge_status.set_status("failed")
            self.lbl_round_info.setText(f"❌ Failed: {error_msg[:80]}")
            self.lbl_speed.setText("--")
            self.lbl_fps.setText("--")
            self.lbl_eta.setText("--:--")
            self.txt_log.appendPlainText(f"\n❌ ERROR: Job failed! {error_msg}\n")
            self._update_action_buttons("failed")

    def _on_pause_clicked(self) -> None:
        if self.active_job_id:
            if self.btn_pause.text().startswith("⏸️"):
                self.pause_clicked.emit(self.active_job_id)
                self.btn_pause.setText("▶️ Resume Process")
                self.badge_status.set_status("paused")
            else:
                self.resume_clicked.emit(self.active_job_id)
                self.btn_pause.setText("⏸️ Pause Process")
                self.badge_status.set_status("running")

    def _on_cancel_clicked(self) -> None:
        if self.active_job_id:
            self.cancel_clicked.emit(self.active_job_id)
            self.badge_status.set_status("cancelled")
            self._update_action_buttons("cancelled")

    def _on_open_video_clicked(self) -> None:
        if self._current_final_file and os.path.isfile(self._current_final_file):
            open_path(self._current_final_file)
        else:
            QMessageBox.information(self, "Open Video", "Output video file not found.")

    def _on_open_folder_clicked(self) -> None:
        if self._current_final_file:
            d = os.path.dirname(self._current_final_file)
            if os.path.isdir(d):
                open_path(d)
                return
        QMessageBox.information(self, "Open Folder", "Output folder not found.")

    def _on_retry_clicked(self) -> None:
        if self.active_job_id:
            self.retry_clicked.emit(self.active_job_id)

"""Per-video and per-round history and analytics view for Hyper Video Win."""

from __future__ import annotations
import os
import subprocess
from typing import Optional, List
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter,
    QScrollArea, QFrame, QMessageBox, QLineEdit
)
from PySide6.QtCore import Qt, Signal

from core.database import JobDatabase
from core.process_utils import open_path
from gui.components import FluentCard, StatusBadge, format_number_human

class TabHistory(QWidget):
    rerun_requested = Signal(dict)
    job_deleted = Signal(str)
    history_cleared = Signal()

    def __init__(self, db: JobDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.selected_job_id: Optional[str] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        # Splitter: Left = Job List, Right = Round Breakdown & Details
        splitter = QSplitter(Qt.Horizontal)

        # Left Panel: Jobs Table
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        card_jobs = FluentCard("📜 Execution History", "Past video processing runs")

        # Search bar
        search_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter by job name or status...")
        self.search_edit.textChanged.connect(self._filter_jobs)
        search_row.addWidget(self.search_edit)

        btn_refresh = QPushButton("🔄 Refresh")
        btn_refresh.clicked.connect(self.refresh_history)
        search_row.addWidget(btn_refresh)

        btn_clear = QPushButton("🗑️ Clear All History")
        btn_clear.setObjectName("TableActionBtnDanger")
        btn_clear.setToolTip("Delete all past job history records")
        btn_clear.clicked.connect(self._clear_all_history)
        search_row.addWidget(btn_clear)
        card_jobs.add_layout(search_row)

        self.table_jobs = QTableWidget()
        self.table_jobs.setColumnCount(4)
        self.table_jobs.setHorizontalHeaderLabels(["Name", "Status", "Date", "Duration"])
        self.table_jobs.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_jobs.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_jobs.itemSelectionChanged.connect(self._on_job_selected)
        card_jobs.add_widget(self.table_jobs)

        left_layout.addWidget(card_jobs)
        splitter.addWidget(left_widget)

        # Right Panel: Detailed Round Inspector
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        self.right_content = QWidget()
        self.right_layout = QVBoxLayout(self.right_content)
        self.right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_layout.setSpacing(12)

        self._build_details_panel()
        right_scroll.setWidget(self.right_content)
        splitter.addWidget(right_scroll)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)

        self.refresh_history()

    def _build_details_panel(self) -> None:
        self.card_details = FluentCard("🔍 Job Summary & Parameters", "Select a job on the left to inspect metrics")

        self.lbl_det_title = QLabel("Select a job")
        self.lbl_det_title.setObjectName("HistoryJobTitle")
        self.card_details.add_widget(self.lbl_det_title)

        self.lbl_det_meta = QLabel("No details loaded.")
        self.lbl_det_meta.setObjectName("HistoryJobMeta")
        self.card_details.add_widget(self.lbl_det_meta)

        # Actions row
        act_row = QHBoxLayout()
        self.btn_open_video = QPushButton("▶️ Play Output Video")
        self.btn_open_video.setEnabled(False)
        self.btn_open_video.clicked.connect(self._open_output_video)
        act_row.addWidget(self.btn_open_video)

        self.btn_open_dir = QPushButton("📁 Open Folder")
        self.btn_open_dir.setEnabled(False)
        self.btn_open_dir.clicked.connect(self._open_output_folder)
        act_row.addWidget(self.btn_open_dir)

        self.btn_delete = QPushButton("🗑️ Delete")
        self.btn_delete.setEnabled(False)
        self.btn_delete.setObjectName("DangerBtn")
        self.btn_delete.clicked.connect(self._delete_selected_job)
        act_row.addWidget(self.btn_delete)

        self.card_details.add_layout(act_row)
        self.right_layout.addWidget(self.card_details)

        # Per-round breakdown card
        self.card_rounds = FluentCard("🔁 Per-Round Breakdown", "Sequential progress checkpoints and file verification")
        self.table_rounds = QTableWidget()
        self.table_rounds.setColumnCount(5)
        self.table_rounds.setHorizontalHeaderLabels([
            "Round", "Status", "Speedup Size", "Joined Size", "Duration"
        ])
        self.table_rounds.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_rounds.setMinimumHeight(180)
        self.card_rounds.add_widget(self.table_rounds)

        self.right_layout.addWidget(self.card_rounds)

    def refresh_history(self) -> None:
        jobs = self.db.get_all_jobs()
        self._all_jobs = jobs
        self._filter_jobs(self.search_edit.text())

    def _filter_jobs(self, query: str) -> None:
        if not hasattr(self, "_all_jobs"):
            return
        query = query.strip().lower()
        filtered = [
            j for j in self._all_jobs
            if not query or query in j["name"].lower() or query in j["status"].lower()
        ]

        self.table_jobs.setRowCount(len(filtered))
        for row, j in enumerate(filtered):
            self.table_jobs.setItem(row, 0, QTableWidgetItem(j["name"]))

            badge = StatusBadge(j["status"])
            self.table_jobs.setCellWidget(row, 1, badge)

            created_date = j["created_at"].split("T")[0] if "T" in j["created_at"] else j["created_at"]
            self.table_jobs.setItem(row, 2, QTableWidgetItem(created_date))

            dur_str = f"{j['duration_out']:.1f}s" if j["duration_out"] > 0 else f"{j['duration_in']:.1f}s"
            self.table_jobs.setItem(row, 3, QTableWidgetItem(dur_str))
            # Store ID in hidden item data
            self.table_jobs.item(row, 0).setData(Qt.UserRole, j["id"])

    def _on_job_selected(self) -> None:
        selected_items = self.table_jobs.selectedItems()
        if not selected_items:
            return
        row = selected_items[0].row()
        item = self.table_jobs.item(row, 0)
        if not item:
            return
        job_id = item.data(Qt.UserRole)
        self.load_job_details(job_id)

    def load_job_details(self, job_id: str) -> None:
        self.selected_job_id = job_id
        job = self.db.get_job(job_id)
        if not job:
            return

        self.lbl_det_title.setText(f"🎥 {job['name']}")
        in_mb = job["size_in"] / (1024 * 1024)
        out_mb = job["size_out"] / (1024 * 1024)
        eff_mult = format_number_human(job["effective_repeats"])

        meta_lines = [
            f"• Effective Repetition: {eff_mult} copies ({job['join_times']} joins × {job['full_repeats']} rounds)",
            f"• Speed Factor: {job['speed_factor']:.1f}x | Codec: {job['codec']} | GPU: {job['assigned_gpu']}",
            f"• Audio: {'Yes (Boost: ' + str(int(job['audio_boost_percent'])) + '%)' if job['include_audio'] else 'No (Muted)'}",
            f"• Input Size: {in_mb:.1f} MB ({job['duration_in']:.1f}s) -> Final Size: {out_mb:.1f} MB ({job['duration_out']:.1f}s)",
            f"• Output File: {job['final_file']}",
        ]
        if job.get("error_message"):
            meta_lines.append(f"• ❌ Error: {job['error_message']}")

        self.lbl_det_meta.setText("\n".join(meta_lines))

        # Enable action buttons if output file exists
        has_file = os.path.isfile(job["final_file"])
        self.btn_open_video.setEnabled(has_file)
        self.btn_open_dir.setEnabled(bool(job["output_dir"] and os.path.exists(job["output_dir"])))
        self.btn_delete.setEnabled(True)

        # Populate rounds table
        rounds = self.db.get_rounds_for_job(job_id)
        self.table_rounds.setRowCount(len(rounds))
        for r_idx, r in enumerate(rounds):
            self.table_rounds.setItem(r_idx, 0, QTableWidgetItem(f"Round {r['round_idx']}"))

            badge = StatusBadge(r["status"])
            self.table_rounds.setCellWidget(r_idx, 1, badge)

            sp_mb = r["speedup_size"] / (1024 * 1024)
            self.table_rounds.setItem(r_idx, 2, QTableWidgetItem(f"{sp_mb:.2f} MB" if sp_mb > 0 else "--"))

            jn_mb = r["joined_size"] / (1024 * 1024)
            self.table_rounds.setItem(r_idx, 3, QTableWidgetItem(f"{jn_mb:.2f} MB" if jn_mb > 0 else "--"))

            self.table_rounds.setItem(r_idx, 4, QTableWidgetItem(f"{r['joined_duration']:.2f}s" if r['joined_duration'] > 0 else "--"))

    def _open_output_video(self) -> None:
        if self.selected_job_id:
            job = self.db.get_job(self.selected_job_id)
            if job and os.path.isfile(job["final_file"]):
                open_path(job["final_file"])

    def _open_output_folder(self) -> None:
        if self.selected_job_id:
            job = self.db.get_job(self.selected_job_id)
            if job and os.path.exists(job["output_dir"]):
                open_path(job["output_dir"])

    def _delete_selected_job(self) -> None:
        if not self.selected_job_id:
            return
        ans = QMessageBox.question(
            self,
            "Confirm Delete",
            "Are you sure you want to delete this job history record?",
            QMessageBox.Yes | QMessageBox.No
        )
        if ans == QMessageBox.Yes:
            jid = self.selected_job_id
            self.db.delete_job(jid)
            self.selected_job_id = None
            self.refresh_history()
            self.job_deleted.emit(jid)

    def _clear_all_history(self) -> None:
        jobs = self.db.get_all_jobs()
        if not jobs:
            QMessageBox.information(self, "Clear History", "There are no history records to clear.")
            return

        ans = QMessageBox.question(
            self,
            "Clear All History",
            "Are you sure you want to delete all job execution history?\nThis action cannot be undone.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if ans == QMessageBox.Yes:
            self.db.clear_all_history()
            self.selected_job_id = None
            self.refresh_history()
            self.lbl_det_title.setText("Select a job")
            self.lbl_det_meta.setText("No details loaded.")
            self.btn_open_video.setEnabled(False)
            self.btn_open_dir.setEnabled(False)
            self.btn_delete.setEnabled(False)
            self.table_rounds.setRowCount(0)
            self.history_cleared.emit()

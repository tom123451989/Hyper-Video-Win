"""Visual Workflow Pipelines Dialog for Hyper Set Tools v5.0.0.

Lets users create, edit, reorder, persist, and run multi-step local
automations across HyperVideo Win, MP4Auto, HyperBatch Renamer, Cloud Backup,
and Toast Notifications off the GUI thread via WorkerTaskRunner.
"""

from __future__ import annotations

import json
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.workflow_pipeline import (
    STEP_KINDS,
    StepHandler,
    WorkflowPipeline,
    WorkflowRunReport,
    WorkflowRunner,
    WorkflowStep,
    WorkflowStore,
)
from gui.components import FluentCard, SPACING, WorkerTaskRunner


_STEP_LABELS: Dict[str, str] = {
    "hypervideo_queue": "HyperVideo Win — Enqueue / Process Video Job",
    "mp4auto_run": "MP4Auto — Run Folder Cumulative Batch",
    "renamer_preset": "HyperBatch Renamer — Apply Named Preset",
    "cloud_backup": "Cloud Backup — Upload & Prune Global Snapshot",
    "toast_notify": "Desktop Notification — Show Toast Alert",
}

_DEFAULT_PARAMS: Dict[str, Dict[str, Any]] = {
    "hypervideo_queue": {"preset_name": ""},
    "mp4auto_run": {"folder": "", "prefix": "SSH", "cycles": 1},
    "renamer_preset": {"preset_name": "", "folder": ""},
    "cloud_backup": {"format": "db", "keep_last_n": 10},
    "toast_notify": {"title": "Workflow Complete", "message": "Automation finished."},
}


class WorkflowPipelinesDialog(QDialog):
    """Fluent modal editor & runner for saved cross-app WorkflowPipelines."""

    def __init__(
        self,
        db: JobDatabase,
        handlers: Dict[str, StepHandler],
        worker_runner: Optional[WorkerTaskRunner] = None,
        on_log: Optional[Callable[[str], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.store = WorkflowStore(db)
        self.handlers = dict(handlers)
        self.worker_runner = worker_runner or WorkerTaskRunner(self)
        self.on_log = on_log
        self._pipelines: List[WorkflowPipeline] = self.store.load_pipelines()
        self._running = False
        self._cancel_event: Optional[threading.Event] = None
        self._closed = False

        self.setWindowTitle("Visual Workflow Pipelines — Cross-App Automation")
        self.resize(860, 620)
        self.setMinimumSize(720, 520)

        self._build_ui()
        self._refresh_pipeline_list()

    def closeEvent(self, event) -> None:
        self._closed = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().closeEvent(event)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(SPACING["md"], SPACING["md"], SPACING["md"], SPACING["sm"])
        root.setSpacing(SPACING["sm"])

        hdr = FluentCard(
            "⚡ Visual Workflow Pipelines (SQLite Recipes)",
            "Build reusable multi-step automations linking MP4Auto, Renamer Presets, Cloud Backup, and Alerts.",
        )
        root.addWidget(hdr)

        body = QHBoxLayout()
        body.setSpacing(SPACING["sm"])

        # Left column: Saved Pipelines
        left_card = FluentCard("Saved Recipes", "")
        self.list_pipelines = QListWidget()
        self.list_pipelines.currentRowChanged.connect(self._on_pipeline_selected)
        left_card._layout.addWidget(self.list_pipelines, 1)

        p_btns = QHBoxLayout()
        self.btn_new_pipeline = QPushButton("＋ New")
        self.btn_new_pipeline.clicked.connect(self._on_new_pipeline)
        self.btn_delete_pipeline = QPushButton("Delete")
        self.btn_delete_pipeline.setObjectName("DangerBtn")
        self.btn_delete_pipeline.clicked.connect(self._on_delete_pipeline)
        p_btns.addWidget(self.btn_new_pipeline)
        p_btns.addWidget(self.btn_delete_pipeline)
        left_card.add_layout(p_btns)
        body.addWidget(left_card, 2)

        # Right column: Steps Editor & Log
        right_card = FluentCard("Pipeline Steps & Parameters", "")

        meta_row = QHBoxLayout()
        meta_row.addWidget(QLabel("Name:"))
        self.edit_pipeline_name = QLineEdit()
        self.edit_pipeline_name.editingFinished.connect(self._save_current_metadata)
        meta_row.addWidget(self.edit_pipeline_name, 1)
        self.btn_save_pipeline = QPushButton("💾 Save")
        self.btn_save_pipeline.clicked.connect(self._save_current_metadata)
        meta_row.addWidget(self.btn_save_pipeline)
        right_card.add_layout(meta_row)

        add_row = QHBoxLayout()
        self.combo_step_kind = QComboBox()
        for kind in STEP_KINDS:
            self.combo_step_kind.addItem(_STEP_LABELS.get(kind, kind), kind)
        add_row.addWidget(self.combo_step_kind, 1)
        self.btn_add_step = QPushButton("＋ Add Step")
        self.btn_add_step.clicked.connect(self._on_add_step)
        add_row.addWidget(self.btn_add_step)
        right_card.add_layout(add_row)

        self.list_steps = QListWidget()
        self.list_steps.currentRowChanged.connect(self._on_step_selected)
        right_card._layout.addWidget(self.list_steps, 2)

        step_ctrl = QHBoxLayout()
        self.chk_step_enabled = QCheckBox("Enabled")
        self.chk_step_enabled.setChecked(True)
        self.chk_step_enabled.toggled.connect(self._on_step_edited)
        step_ctrl.addWidget(self.chk_step_enabled)
        self.btn_step_up = QPushButton("↑ Up")
        self.btn_step_up.clicked.connect(lambda: self._move_step(-1))
        self.btn_step_down = QPushButton("↓ Down")
        self.btn_step_down.clicked.connect(lambda: self._move_step(1))
        self.btn_remove_step = QPushButton("Remove Step")
        self.btn_remove_step.clicked.connect(self._on_remove_step)
        step_ctrl.addWidget(self.btn_step_up)
        step_ctrl.addWidget(self.btn_step_down)
        step_ctrl.addWidget(self.btn_remove_step)
        right_card.add_layout(step_ctrl)

        self.edit_step_params = QPlainTextEdit()
        self.edit_step_params.setMaximumHeight(90)
        self.edit_step_params.setPlaceholderText('Step JSON parameters (e.g. {"format": "db", "keep_last_n": 10})')
        right_card.add_widget(self.edit_step_params)

        self.btn_apply_params = QPushButton("Apply Step Params")
        self.btn_apply_params.clicked.connect(self._on_apply_step_params)
        right_card._layout.addWidget(self.btn_apply_params, 0, Qt.AlignRight)

        self.txt_run_log = QPlainTextEdit()
        self.txt_run_log.setReadOnly(True)
        self.txt_run_log.setMaximumHeight(110)
        self.txt_run_log.setPlaceholderText("Execution log...")
        right_card.add_widget(self.txt_run_log)

        body.addWidget(right_card, 3)
        root.addLayout(body, 1)

        foot = QHBoxLayout()
        self.lbl_run_status = QLabel("Ready.")
        self.lbl_run_status.setObjectName("CardSub")
        foot.addWidget(self.lbl_run_status, 1)

        self.btn_run_pipeline = QPushButton("▶ Run Pipeline Now")
        self.btn_run_pipeline.setObjectName("PrimaryBtn")
        self.btn_run_pipeline.setCursor(Qt.PointingHandCursor)
        self.btn_run_pipeline.clicked.connect(self._on_run_clicked)
        foot.addWidget(self.btn_run_pipeline)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

    def _current_pipeline(self) -> Optional[WorkflowPipeline]:
        row = self.list_pipelines.currentRow()
        if 0 <= row < len(self._pipelines):
            return self._pipelines[row]
        return None

    def _refresh_pipeline_list(self, select_idx: int = 0) -> None:
        self.list_pipelines.blockSignals(True)
        self.list_pipelines.clear()
        for p in self._pipelines:
            self.list_pipelines.addItem(f"{p.name} ({len(p.steps)} steps)")
        if self._pipelines:
            idx = max(0, min(len(self._pipelines) - 1, select_idx))
            self.list_pipelines.setCurrentRow(idx)
        self.list_pipelines.blockSignals(False)
        self._on_pipeline_selected(self.list_pipelines.currentRow())

    def _on_pipeline_selected(self, row: int) -> None:
        p = self._pipelines[row] if 0 <= row < len(self._pipelines) else None
        self.edit_pipeline_name.setText(p.name if p else "")
        self.list_steps.blockSignals(True)
        self.list_steps.clear()
        if p is not None:
            for idx, st in enumerate(p.steps, start=1):
                mark = "✓" if st.enabled else "○"
                self.list_steps.addItem(f"{idx}. [{mark}] {st.display_label()}")
        if p is not None and p.steps:
            self.list_steps.setCurrentRow(0)
        self.list_steps.blockSignals(False)
        self._on_step_selected(self.list_steps.currentRow())

    def _on_step_selected(self, row: int) -> None:
        p = self._current_pipeline()
        if p is None or not (0 <= row < len(p.steps)):
            self.edit_step_params.clear()
            return
        st = p.steps[row]
        self.chk_step_enabled.blockSignals(True)
        self.chk_step_enabled.setChecked(st.enabled)
        self.chk_step_enabled.blockSignals(False)
        self.edit_step_params.setPlainText(json.dumps(st.params, indent=2, ensure_ascii=False))

    def _on_new_pipeline(self) -> None:
        name, ok = QInputDialog.getText(self, "New Workflow Pipeline", "Pipeline name:")
        if not ok or not name.strip():
            return
        wf = WorkflowPipeline(
            id=f"wf_{uuid.uuid4().hex[:8]}",
            name=name.strip(),
            steps=[WorkflowStep(kind="toast_notify", label="Notify", params=dict(_DEFAULT_PARAMS["toast_notify"]))],
        )
        self._pipelines.insert(0, wf)
        self.store.save_pipelines(self._pipelines)
        self._refresh_pipeline_list(0)

    def _on_delete_pipeline(self) -> None:
        p = self._current_pipeline()
        if p is None:
            return
        self.store.delete_pipeline(p.id)
        self._pipelines = self.store.load_pipelines()
        self._refresh_pipeline_list(0)

    def _save_current_metadata(self) -> None:
        p = self._current_pipeline()
        if p is None:
            return
        nm = self.edit_pipeline_name.text().strip()
        if nm:
            p.name = nm
        self.store.upsert_pipeline(p)
        cur = self.list_pipelines.currentRow()
        if 0 <= cur < self.list_pipelines.count():
            self.list_pipelines.item(cur).setText(f"{p.name} ({len(p.steps)} steps)")

    def _on_add_step(self) -> None:
        p = self._current_pipeline()
        if p is None:
            return
        kind = str(self.combo_step_kind.currentData() or "toast_notify")
        st = WorkflowStep(kind=kind, params=dict(_DEFAULT_PARAMS.get(kind, {})))
        p.steps.append(st)
        self.store.upsert_pipeline(p)
        self._on_pipeline_selected(self.list_pipelines.currentRow())
        self.list_steps.setCurrentRow(len(p.steps) - 1)
        self._save_current_metadata()

    def _on_remove_step(self) -> None:
        p = self._current_pipeline()
        row = self.list_steps.currentRow()
        if p is None or not (0 <= row < len(p.steps)):
            return
        p.steps.pop(row)
        self.store.upsert_pipeline(p)
        self._on_pipeline_selected(self.list_pipelines.currentRow())
        self._save_current_metadata()

    def _move_step(self, delta: int) -> None:
        p = self._current_pipeline()
        row = self.list_steps.currentRow()
        if p is None or not (0 <= row < len(p.steps)):
            return
        nxt = row + delta
        if not (0 <= nxt < len(p.steps)):
            return
        p.steps[row], p.steps[nxt] = p.steps[nxt], p.steps[row]
        self.store.upsert_pipeline(p)
        self._on_pipeline_selected(self.list_pipelines.currentRow())
        self.list_steps.setCurrentRow(nxt)

    def _on_step_edited(self, enabled: bool) -> None:
        p = self._current_pipeline()
        row = self.list_steps.currentRow()
        if p is None or not (0 <= row < len(p.steps)):
            return
        p.steps[row].enabled = bool(enabled)
        self.store.upsert_pipeline(p)
        self._on_pipeline_selected(self.list_pipelines.currentRow())
        self.list_steps.setCurrentRow(row)

    def _on_apply_step_params(self) -> None:
        p = self._current_pipeline()
        row = self.list_steps.currentRow()
        if p is None or not (0 <= row < len(p.steps)):
            return
        raw = self.edit_step_params.toPlainText().strip() or "{}"
        try:
            parsed = json.loads(raw)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid JSON", f"Step parameters must be valid JSON:\n{exc}")
            return
        if not isinstance(parsed, dict):
            QMessageBox.warning(self, "Invalid JSON", "Step parameters must be a JSON object ({...}).")
            return
        p.steps[row].params = parsed
        self.store.upsert_pipeline(p)
        self.lbl_run_status.setText("Saved step parameters.")

    def _on_run_clicked(self) -> None:
        if self._running:
            return
        p = self._current_pipeline()
        if p is None:
            return
        self._save_current_metadata()
        self._running = True
        self._cancel_event = threading.Event()
        self.btn_run_pipeline.setEnabled(False)
        self.txt_run_log.clear()
        self.lbl_run_status.setText(f"Running '{p.name}'...")

        logs: List[str] = []

        def _worker() -> WorkflowRunReport:
            def _collect(line: str) -> None:
                logs.append(line)
                if self.on_log is not None:
                    self.on_log(line)

            return WorkflowRunner.run_pipeline(
                p,
                handlers=self.handlers,
                on_log=_collect,
                cancel_event=self._cancel_event,
            )

        def _done(report: WorkflowRunReport) -> None:
            if self._closed:
                return
            self._running = False
            self.btn_run_pipeline.setEnabled(True)
            self.txt_run_log.setPlainText("\n".join(logs))
            if report.success:
                self.lbl_run_status.setText(
                    f"Completed '{report.pipeline_name}' ({report.steps_completed}/{report.total_steps} steps)."
                )
            else:
                self.lbl_run_status.setText(f"Failed: {report.error_message}")

        def _err(msg: str) -> None:
            if self._closed:
                return
            self._running = False
            self.btn_run_pipeline.setEnabled(True)
            self.lbl_run_status.setText(f"Workflow error: {msg}")

        self.worker_runner.submit(_worker, on_result=_done, on_error=_err)

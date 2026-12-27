"""Visual Workflow Pipelines Dialog for Hyper Set Tools v7.0.0.

Lets users create, edit, reorder, persist, and run multi-step local
automations across HyperVideo Win, MP4Auto, HyperBatch Renamer, Cloud Backup,
and Toast Notifications off the GUI thread via WorkerTaskRunner.
"""

from __future__ import annotations

import json
import threading
import uuid
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.workflow_pipeline import (
    DEFAULT_WATCH_EXTENSIONS,
    STEP_KINDS,
    WORKFLOW_TOKENS,
    StepHandler,
    WorkflowPipeline,
    WorkflowRunReport,
    WorkflowRunner,
    WorkflowStep,
    WorkflowStore,
    validate_pipeline,
)
from gui.components import FluentCard, SPACING, WorkerTaskRunner


_STEP_LABELS: Dict[str, str] = {
    "hypervideo_queue": "HyperVideo Win — Enqueue / Process Video Job",
    "mp4auto_run": "MP4Auto — Run Folder Cumulative Batch",
    "renamer_preset": "HyperBatch Renamer — Apply Named Preset",
    "cloud_backup": "Cloud Backup — Upload & Prune Global Snapshot",
    "toast_notify": "Desktop Notification — Show Toast Alert",
    "textwriter_append": "Text Writer — Append Note / Log Line",
    "spreadsheet_append_row": "HyperSheets — Append Row to Workbook",
    "loop100_scene": "100x Audio Looper — Load Scene",
}

_DEFAULT_PARAMS: Dict[str, Dict[str, Any]] = {
    "hypervideo_queue": {"preset_name": "", "input_file": "{last_output}"},
    "mp4auto_run": {"folder": "", "prefix": "SSH", "cycles": 1},
    "renamer_preset": {"preset_name": "", "folder": "{last_folder}"},
    "cloud_backup": {"format": "db", "keep_last_n": 10},
    "toast_notify": {"title": "Workflow Complete", "message": "Finished: {last_output}"},
    "textwriter_append": {"tab_title": "Workflow Log", "text": "[{date}] {last_output} (jobs={job_count})"},
    "spreadsheet_append_row": {
        "workbook_name": "Workflow Log",
        "sheet_name": "Sheet1",
        "values": ["{date}", "{last_output}", "{last_folder}", "{job_count}"],
    },
    "loop100_scene": {
        "audio_path": "{last_output}",
        "player_count": 100,
        "volume_pct": 100,
        "loop_enabled": True,
    },
}


class WorkflowPipelinesDialog(QDialog):
    """Fluent modal editor & runner for saved cross-app WorkflowPipelines."""

    _log_line_received = Signal(str)

    def __init__(
        self,
        db: JobDatabase,
        handlers: Dict[str, StepHandler],
        worker_runner: Optional[WorkerTaskRunner] = None,
        on_log: Optional[Callable[[str], None]] = None,
        context_provider: Optional[Callable[[], Dict[str, Any]]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.store = WorkflowStore(db)
        self.handlers = dict(handlers)
        self.worker_runner = worker_runner or WorkerTaskRunner(self)
        self.on_log = on_log
        self.context_provider = context_provider
        self._pipelines: List[WorkflowPipeline] = self.store.load_pipelines()
        self._running = False
        self._cancel_event: Optional[threading.Event] = None
        self._closed = False
        self._token_buttons: Dict[str, QPushButton] = {}
        self._log_line_received.connect(self._append_live_log)

        self.setWindowTitle("Visual Workflow Pipelines — Cross-App Automation")
        self.resize(920, 680)
        self.setMinimumSize(760, 560)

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

        watch_row = QHBoxLayout()
        watch_row.setSpacing(SPACING["xs"])
        self.chk_watch_enabled = QCheckBox("Watch Folder")
        self.chk_watch_enabled.toggled.connect(self._save_current_metadata)
        watch_row.addWidget(self.chk_watch_enabled)
        self.edit_watch_folder = QLineEdit()
        self.edit_watch_folder.setPlaceholderText("Watch folder path...")
        self.edit_watch_folder.editingFinished.connect(self._save_current_metadata)
        watch_row.addWidget(self.edit_watch_folder, 2)
        self.btn_browse_watch = QPushButton("Browse...")
        self.btn_browse_watch.clicked.connect(self._on_browse_watch_folder)
        watch_row.addWidget(self.btn_browse_watch)
        self.edit_watch_exts = QLineEdit()
        self.edit_watch_exts.setPlaceholderText(",".join(DEFAULT_WATCH_EXTENSIONS))
        self.edit_watch_exts.setMaximumWidth(150)
        self.edit_watch_exts.editingFinished.connect(self._save_current_metadata)
        watch_row.addWidget(self.edit_watch_exts, 1)
        right_card.add_layout(watch_row)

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

        tok_row = QHBoxLayout()
        tok_row.setSpacing(SPACING["xs"])
        tok_lbl = QLabel("Tokens:")
        tok_lbl.setObjectName("CardSub")
        tok_row.addWidget(tok_lbl)
        self._token_buttons.clear()
        for tok in WORKFLOW_TOKENS:
            chip = QPushButton(tok)
            chip.setCursor(Qt.PointingHandCursor)
            chip.setToolTip(f"Insert {tok} into step JSON parameters")
            chip.clicked.connect(lambda _=False, t=tok: self._insert_token(t))
            self._token_buttons[tok] = chip
            tok_row.addWidget(chip)
        tok_row.addStretch(1)
        right_card.add_layout(tok_row)

        self.edit_step_params = QPlainTextEdit()
        self.edit_step_params.setMaximumHeight(96)
        self.edit_step_params.setPlaceholderText('Step JSON parameters (e.g. {"format": "db", "keep_last_n": 10})')
        right_card.add_widget(self.edit_step_params)

        param_btn_row = QHBoxLayout()
        param_btn_row.addStretch(1)
        self.btn_apply_params = QPushButton("Apply Step Params")
        self.btn_apply_params.clicked.connect(self._on_apply_step_params)
        param_btn_row.addWidget(self.btn_apply_params)
        right_card.add_layout(param_btn_row)

        self.txt_run_log = QPlainTextEdit()
        self.txt_run_log.setReadOnly(True)
        self.txt_run_log.setMaximumHeight(120)
        self.txt_run_log.setPlaceholderText("Live step-by-step execution & Dry-Run log...")
        right_card.add_widget(self.txt_run_log)

        body.addWidget(right_card, 3)
        root.addLayout(body, 1)

        foot = QHBoxLayout()
        self.lbl_run_status = QLabel("Ready.")
        self.lbl_run_status.setObjectName("CardSub")
        foot.addWidget(self.lbl_run_status, 1)

        self.btn_validate_pipeline = QPushButton("✓ Dry-Run Validate")
        self.btn_validate_pipeline.setCursor(Qt.PointingHandCursor)
        self.btn_validate_pipeline.clicked.connect(self._on_validate_clicked)
        foot.addWidget(self.btn_validate_pipeline)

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
        self.chk_watch_enabled.blockSignals(True)
        self.chk_watch_enabled.setChecked(bool(p.watch_enabled) if p else False)
        self.chk_watch_enabled.blockSignals(False)
        self.edit_watch_folder.setText(p.watch_folder if p else "")
        self.edit_watch_exts.setText(
            ",".join(p.watch_config().normalized_extensions()) if p else ",".join(DEFAULT_WATCH_EXTENSIONS)
        )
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

    def _insert_token(self, token: str) -> None:
        cursor = self.edit_step_params.textCursor()
        cursor.insertText(token)
        self.edit_step_params.setFocus()

    def _on_browse_watch_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Watch Folder for Workflow Trigger",
            self.edit_watch_folder.text().strip(),
        )
        if folder:
            self.edit_watch_folder.setText(folder)
            self._save_current_metadata()

    def _save_current_metadata(self) -> None:
        p = self._current_pipeline()
        if p is None:
            return
        nm = self.edit_pipeline_name.text().strip()
        if nm:
            p.name = nm
        p.watch_enabled = bool(self.chk_watch_enabled.isChecked())
        p.watch_folder = self.edit_watch_folder.text().strip()
        raw_exts = self.edit_watch_exts.text().strip()
        p.watch_extensions = [e.strip() for e in raw_exts.replace(";", ",").split(",") if e.strip()] if raw_exts else list(DEFAULT_WATCH_EXTENSIONS)
        self.store.upsert_pipeline(p)
        cur = self.list_pipelines.currentRow()
        if 0 <= cur < self.list_pipelines.count():
            self.list_pipelines.item(cur).setText(f"{p.name} ({len(p.steps)} steps)")

    def validate_current_pipeline(self) -> Dict[str, Any]:
        """Run non-destructive Dry-Run validation on the active pipeline and log diagnostics."""
        p = self._current_pipeline()
        if p is None:
            res = {"valid": False, "errors": ["No pipeline selected."], "warnings": [], "step_count": 0, "tokens_used": []}
        else:
            self._save_current_metadata()
            res = validate_pipeline(p, known_handlers=self.handlers.keys())
        lines = [f"[Dry-Run] {'VALID' if res['valid'] else 'INVALID'} ({res['step_count']} enabled step(s))"]
        if res["tokens_used"]:
            lines.append(f"  Tokens: {', '.join(res['tokens_used'])}")
        for err in res["errors"]:
            lines.append(f"  [ERROR] {err}")
        for warn in res["warnings"]:
            lines.append(f"  [WARN] {warn}")
        self.txt_run_log.setPlainText("\n".join(lines))
        self.lbl_run_status.setText(
            f"Dry-Run OK ({len(res['warnings'])} warning(s))."
            if res["valid"]
            else f"Dry-Run failed: {res['errors'][0]}"
        )
        return res

    def _on_validate_clicked(self) -> None:
        self.validate_current_pipeline()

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

    def _append_live_log(self, line: str) -> None:
        if self._closed:
            return
        self.txt_run_log.appendPlainText(line)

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

        init_ctx: Dict[str, Any] = {}
        if self.context_provider is not None:
            try:
                init_ctx = dict(self.context_provider() or {})
            except Exception:
                init_ctx = {}

        logs: List[str] = []

        def _worker() -> WorkflowRunReport:
            def _collect(line: str) -> None:
                logs.append(line)
                if not self._closed:
                    self._log_line_received.emit(line)
                if self.on_log is not None:
                    self.on_log(line)

            return WorkflowRunner.run_pipeline(
                p,
                handlers=self.handlers,
                on_log=_collect,
                cancel_event=self._cancel_event,
                initial_context=init_ctx,
            )

        def _done(report: WorkflowRunReport) -> None:
            if self._closed:
                return
            self._running = False
            self.btn_run_pipeline.setEnabled(True)
            if logs and not self.txt_run_log.toPlainText().strip():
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

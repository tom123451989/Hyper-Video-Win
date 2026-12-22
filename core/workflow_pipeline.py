"""SQLite-persisted Visual Workflow Pipeline Engine for Hyper Set Tools v6.0.0.

Allows chaining actions across HyperVideo Win, MP4Auto Processor, HyperBatch
Renamer, Cloud Backup, and Desktop Notifications into reusable JSON recipes
stored inside `hyper_video.db` (`workflow_pipelines_json`).
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.database import JobDatabase

WORKFLOWS_SETTING_KEY = "workflow_pipelines_json"

STEP_KINDS: tuple[str, ...] = (
    "hypervideo_queue",
    "mp4auto_run",
    "renamer_preset",
    "cloud_backup",
    "toast_notify",
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


@dataclass
class WorkflowStep:
    """Single sequential step in a cross-app automation pipeline."""

    kind: str
    label: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def normalized_kind(self) -> str:
        k = (self.kind or "").strip().lower()
        return k if k in STEP_KINDS else "toast_notify"

    def display_label(self) -> str:
        if self.label.strip():
            return self.label.strip()
        titles = {
            "hypervideo_queue": "HyperVideo Queue Job",
            "mp4auto_run": "MP4Auto Folder Batch",
            "renamer_preset": "HyperBatch Renamer Preset",
            "cloud_backup": "Cloud Backup Snapshot",
            "toast_notify": "Desktop Notification",
        }
        return titles.get(self.normalized_kind(), self.normalized_kind())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.normalized_kind(),
            "label": self.label,
            "params": dict(self.params) if isinstance(self.params, dict) else {},
            "enabled": bool(self.enabled),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowStep":
        raw_params = data.get("params")
        return cls(
            kind=str(data.get("kind") or "toast_notify"),
            label=str(data.get("label") or ""),
            params=dict(raw_params) if isinstance(raw_params, dict) else {},
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class WorkflowPipeline:
    """Named sequence of cross-app workflow steps."""

    id: str
    name: str
    description: str = ""
    steps: List[WorkflowStep] = field(default_factory=list)
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id or str(uuid.uuid4())[:8],
            "name": self.name or "Untitled Workflow",
            "description": self.description or "",
            "steps": [s.to_dict() for s in self.steps],
            "updated_at": self.updated_at or _utc_now_iso(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowPipeline":
        raw_steps = data.get("steps") or []
        steps = [
            WorkflowStep.from_dict(s)
            for s in raw_steps
            if isinstance(s, dict)
        ]
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:8]),
            name=str(data.get("name") or "Untitled Workflow").strip() or "Untitled Workflow",
            description=str(data.get("description") or ""),
            steps=steps,
            updated_at=str(data.get("updated_at") or _utc_now_iso()),
        )


@dataclass
class WorkflowRunReport:
    """Structured outcome from executing a WorkflowPipeline."""

    pipeline_id: str
    pipeline_name: str
    success: bool
    steps_completed: int
    total_steps: int
    step_results: List[Dict[str, Any]] = field(default_factory=list)
    error_message: str = ""


class WorkflowStore:
    """Manages loading, saving, and editing workflow recipes in JobDatabase."""

    def __init__(self, db: JobDatabase) -> None:
        self.db = db

    @staticmethod
    def starter_pipelines() -> List[WorkflowPipeline]:
        return [
            WorkflowPipeline(
                id="wf_daily_archive",
                name="MP4Auto -> Cloud Backup & Notify",
                description="Run cumulative MP4Auto folder processing, snapshot global DB to Cloud Backup, and raise toast alert.",
                steps=[
                    WorkflowStep(
                        kind="mp4auto_run",
                        label="Merge New Clips (MP4Auto)",
                        params={"cycles": 1},
                    ),
                    WorkflowStep(
                        kind="cloud_backup",
                        label="Upload Global Backup (.db)",
                        params={"format": "db", "keep_last_n": 10},
                    ),
                    WorkflowStep(
                        kind="toast_notify",
                        label="Notify Completion",
                        params={"title": "Workflow Complete", "message": "MP4Auto + Cloud Backup finished cleanly."},
                    ),
                ],
                updated_at=_utc_now_iso(),
            ),
            WorkflowPipeline(
                id="wf_backup_only",
                name="Quick Verified Cloud Backup",
                description="Flush all 11 apps to SQLite and upload a verified backup snapshot.",
                steps=[
                    WorkflowStep(
                        kind="cloud_backup",
                        label="Snapshot Global DB to Cloud",
                        params={"format": "db", "keep_last_n": 10},
                    ),
                    WorkflowStep(
                        kind="toast_notify",
                        label="Backup Toast",
                        params={"title": "Backup Complete", "message": "All 11 workspaces backed up cleanly."},
                    ),
                ],
                updated_at=_utc_now_iso(),
            ),
        ]

    def load_pipelines(self) -> List[WorkflowPipeline]:
        raw = self.db.get_setting(WORKFLOWS_SETTING_KEY, "")
        if isinstance(raw, list):
            return [WorkflowPipeline.from_dict(p) for p in raw if isinstance(p, dict)]
        if not raw or not str(raw).strip():
            starters = self.starter_pipelines()
            self.save_pipelines(starters)
            return starters
        try:
            parsed = json.loads(str(raw))
        except Exception:
            parsed = []
        if not isinstance(parsed, list):
            parsed = []
        return [WorkflowPipeline.from_dict(p) for p in parsed if isinstance(p, dict)]

    def save_pipelines(self, pipelines: List[WorkflowPipeline]) -> None:
        payload = [p.to_dict() for p in pipelines]
        self.db.set_setting(WORKFLOWS_SETTING_KEY, json.dumps(payload, ensure_ascii=False))

    def get_pipeline(self, pipeline_id: str) -> Optional[WorkflowPipeline]:
        for p in self.load_pipelines():
            if p.id == pipeline_id:
                return p
        return None

    def upsert_pipeline(self, pipeline: WorkflowPipeline) -> WorkflowPipeline:
        pipeline.updated_at = _utc_now_iso()
        items = self.load_pipelines()
        updated = False
        for i, existing in enumerate(items):
            if existing.id == pipeline.id:
                items[i] = pipeline
                updated = True
                break
        if not updated:
            items.insert(0, pipeline)
        self.save_pipelines(items)
        return pipeline

    def delete_pipeline(self, pipeline_id: str) -> bool:
        items = self.load_pipelines()
        filtered = [p for p in items if p.id != pipeline_id]
        if len(filtered) == len(items):
            return False
        self.save_pipelines(filtered)
        return True


StepHandler = Callable[[WorkflowStep, Callable[[str], None]], Dict[str, Any]]


class WorkflowRunner:
    """Executes enabled steps of a WorkflowPipeline sequentially off the GUI thread."""

    @staticmethod
    def run_pipeline(
        pipeline: WorkflowPipeline,
        handlers: Dict[str, StepHandler],
        on_log: Optional[Callable[[str], None]] = None,
        on_step_progress: Optional[Callable[[int, int, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> WorkflowRunReport:
        active_steps = [s for s in pipeline.steps if s.enabled]
        total = len(active_steps)
        results: List[Dict[str, Any]] = []

        def emit_log(msg: str) -> None:
            if on_log is not None:
                on_log(msg)

        if total == 0:
            return WorkflowRunReport(
                pipeline_id=pipeline.id,
                pipeline_name=pipeline.name,
                success=False,
                steps_completed=0,
                total_steps=0,
                error_message="Pipeline has no enabled steps.",
            )

        emit_log(f"[Workflow] Starting '{pipeline.name}' ({total} step(s))")
        completed = 0
        for idx, step in enumerate(active_steps, start=1):
            if cancel_event is not None and cancel_event.is_set():
                return WorkflowRunReport(
                    pipeline_id=pipeline.id,
                    pipeline_name=pipeline.name,
                    success=False,
                    steps_completed=completed,
                    total_steps=total,
                    step_results=results,
                    error_message="Pipeline execution cancelled.",
                )

            kind = step.normalized_kind()
            label = step.display_label()
            if on_step_progress is not None:
                on_step_progress(idx, total, label)
            emit_log(f"[Step {idx}/{total}] {label} ({kind})")

            handler = handlers.get(kind)
            if handler is None:
                err = f"No handler registered for step kind '{kind}'"
                emit_log(f"[ERROR] {err}")
                return WorkflowRunReport(
                    pipeline_id=pipeline.id,
                    pipeline_name=pipeline.name,
                    success=False,
                    steps_completed=completed,
                    total_steps=total,
                    step_results=results,
                    error_message=err,
                )

            try:
                res = handler(step, emit_log) or {}
                results.append({"step": idx, "kind": kind, "label": label, "result": res})
                completed += 1
            except Exception as exc:
                err = f"Step {idx} ({label}) failed: {exc}"
                emit_log(f"[ERROR] {err}")
                return WorkflowRunReport(
                    pipeline_id=pipeline.id,
                    pipeline_name=pipeline.name,
                    success=False,
                    steps_completed=completed,
                    total_steps=total,
                    step_results=results,
                    error_message=err,
                )

        emit_log(f"[Workflow] Completed '{pipeline.name}' ({completed}/{total})")
        return WorkflowRunReport(
            pipeline_id=pipeline.id,
            pipeline_name=pipeline.name,
            success=True,
            steps_completed=completed,
            total_steps=total,
            step_results=results,
        )

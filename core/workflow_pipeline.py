"""SQLite-persisted Visual Workflow Pipeline Engine for Hyper Set Tools v7.0.0.

Allows chaining actions across HyperVideo Win, MP4Auto Processor, HyperBatch
Renamer, Cloud Backup, Text Writer, HyperSheets Grid, 100x Audio Looper, and
Desktop Notifications into reusable JSON recipes stored inside `hyper_video.db`
(`workflow_pipelines_json`).
"""

from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from core.database import JobDatabase

WORKFLOWS_SETTING_KEY = "workflow_pipelines_json"

STEP_KINDS: tuple[str, ...] = (
    "hypervideo_queue",
    "mp4auto_run",
    "renamer_preset",
    "cloud_backup",
    "toast_notify",
    "textwriter_append",
    "spreadsheet_append_row",
    "loop100_scene",
)

WORKFLOW_TOKENS: tuple[str, ...] = (
    "{last_output}",
    "{last_folder}",
    "{date}",
    "{job_count}",
)

DEFAULT_WATCH_EXTENSIONS: tuple[str, ...] = (".mp4", ".mkv", ".mov", ".mp3", ".wav")

_TOKEN_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_OUTPUT_KEYS: tuple[str, ...] = (
    "output",
    "last_output",
    "output_path",
    "output_file",
    "renamed_to",
    "copied_to",
    "uploaded",
    "final_file",
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _normalize_extensions(raw_exts: Any) -> List[str]:
    if isinstance(raw_exts, str):
        items = [part.strip() for part in raw_exts.replace(";", ",").split(",")]
    elif isinstance(raw_exts, (list, tuple, set)):
        items = [str(part or "").strip() for part in raw_exts]
    else:
        items = list(DEFAULT_WATCH_EXTENSIONS)
    out: List[str] = []
    for item in items:
        ext = item.lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = f".{ext}"
        if ext not in out:
            out.append(ext)
    return out


def substitute_tokens(value: Any, context: Dict[str, str]) -> Any:
    """Recursively replace known workflow context tokens inside step params without mutating originals."""
    if isinstance(value, str):
        result = value
        for key, repl in context.items():
            result = result.replace("{" + key + "}", str(repl))
        return result
    if isinstance(value, list):
        return [substitute_tokens(item, context) for item in value]
    if isinstance(value, tuple):
        return [substitute_tokens(item, context) for item in value]
    if isinstance(value, dict):
        return {k: substitute_tokens(v, context) for k, v in value.items()}
    return value


def _collect_tokens(value: Any) -> Set[str]:
    found: Set[str] = set()
    if isinstance(value, str):
        for match in _TOKEN_RE.findall(value):
            found.add("{" + match + "}")
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.update(_collect_tokens(item))
    elif isinstance(value, dict):
        for v in value.values():
            found.update(_collect_tokens(v))
    return found


def _extract_step_output(result: Dict[str, Any]) -> str:
    for key in _OUTPUT_KEYS:
        val = result.get(key)
        if val is not None:
            text = str(val).strip()
            if text:
                return text
    return ""


@dataclass
class WatchFolderConfig:
    """Configuration for lightweight folder-drop triggers attached to a workflow."""

    enabled: bool = False
    folder: str = ""
    extensions: List[str] = field(default_factory=lambda: list(DEFAULT_WATCH_EXTENSIONS))

    def normalized_extensions(self) -> List[str]:
        return _normalize_extensions(self.extensions)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "folder": str(self.folder or "").strip(),
            "extensions": self.normalized_extensions(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WatchFolderConfig":
        return cls(
            enabled=bool(data.get("enabled", False)),
            folder=str(data.get("folder") or "").strip(),
            extensions=_normalize_extensions(data.get("extensions")),
        )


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
            "textwriter_append": "Text Writer Append Note",
            "spreadsheet_append_row": "HyperSheets Append Row",
            "loop100_scene": "100x Audio Looper Scene",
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
    """Named sequence of cross-app workflow steps with optional watch-folder trigger."""

    id: str
    name: str
    description: str = ""
    steps: List[WorkflowStep] = field(default_factory=list)
    updated_at: str = ""
    watch_enabled: bool = False
    watch_folder: str = ""
    watch_extensions: List[str] = field(default_factory=lambda: list(DEFAULT_WATCH_EXTENSIONS))

    def watch_config(self) -> WatchFolderConfig:
        return WatchFolderConfig(
            enabled=bool(self.watch_enabled),
            folder=str(self.watch_folder or "").strip(),
            extensions=_normalize_extensions(self.watch_extensions),
        )

    def to_dict(self) -> Dict[str, Any]:
        wcfg = self.watch_config()
        return {
            "id": self.id or str(uuid.uuid4())[:8],
            "name": self.name or "Untitled Workflow",
            "description": self.description or "",
            "steps": [s.to_dict() for s in self.steps],
            "updated_at": self.updated_at or _utc_now_iso(),
            "watch_enabled": wcfg.enabled,
            "watch_folder": wcfg.folder,
            "watch_extensions": wcfg.normalized_extensions(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowPipeline":
        raw_steps = data.get("steps") or []
        steps = [
            WorkflowStep.from_dict(s)
            for s in raw_steps
            if isinstance(s, dict)
        ]
        nested_watch = data.get("watch") if isinstance(data.get("watch"), dict) else {}
        watch_enabled = bool(data.get("watch_enabled", nested_watch.get("enabled", False)))
        watch_folder = str(data.get("watch_folder", nested_watch.get("folder", "")) or "").strip()
        raw_exts = data.get("watch_extensions", nested_watch.get("extensions"))
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:8]),
            name=str(data.get("name") or "Untitled Workflow").strip() or "Untitled Workflow",
            description=str(data.get("description") or ""),
            steps=steps,
            updated_at=str(data.get("updated_at") or _utc_now_iso()),
            watch_enabled=watch_enabled,
            watch_folder=watch_folder,
            watch_extensions=_normalize_extensions(raw_exts) if raw_exts is not None else list(DEFAULT_WATCH_EXTENSIONS),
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
    context: Dict[str, str] = field(default_factory=dict)


def validate_pipeline(
    pipeline: WorkflowPipeline,
    known_handlers: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Perform non-destructive Dry-Run validation of steps, handlers, tokens, and watch config."""
    errors: List[str] = []
    warnings: List[str] = []
    tokens_used: Set[str] = set()
    handler_set = set(known_handlers) if known_handlers is not None else None

    if not (pipeline.name or "").strip():
        warnings.append("Pipeline name is empty.")

    active_steps = [s for s in pipeline.steps if s.enabled]
    if not active_steps:
        errors.append("Pipeline has no enabled steps.")

    known_token_set = set(WORKFLOW_TOKENS)
    for idx, step in enumerate(active_steps, start=1):
        raw_kind = (step.kind or "").strip().lower()
        label = step.display_label()
        if raw_kind not in STEP_KINDS:
            errors.append(f"Step {idx} ({label}): unsupported step kind '{step.kind}'.")
            continue
        if handler_set is not None and raw_kind not in handler_set:
            errors.append(f"Step {idx} ({label}): no handler registered for '{raw_kind}'.")

        params = step.params if isinstance(step.params, dict) else {}
        step_tokens = _collect_tokens(params)
        for tok in sorted(step_tokens):
            if tok in known_token_set:
                tokens_used.add(tok)
                if idx == 1 and tok in ("{last_output}", "{last_folder}"):
                    warnings.append(f"Step 1 ({label}): references {tok} before any prior step produces output.")
            else:
                warnings.append(f"Step {idx} ({label}): unknown token {tok}.")

        if raw_kind == "mp4auto_run":
            folder = str(params.get("folder") or "").strip()
            if not folder:
                warnings.append(f"Step {idx} ({label}): 'folder' is empty (falls back to saved MP4Auto folder).")
            elif "{last_folder}" not in folder and "{last_output}" not in folder and not os.path.isdir(folder):
                warnings.append(f"Step {idx} ({label}): folder does not exist: {folder}")
        elif raw_kind == "renamer_preset":
            folder = str(params.get("folder") or "").strip()
            if not folder:
                warnings.append(f"Step {idx} ({label}): 'folder' is empty (falls back to saved Renamer folder).")
            elif "{last_folder}" not in folder and "{last_output}" not in folder and not os.path.isdir(folder):
                warnings.append(f"Step {idx} ({label}): folder does not exist: {folder}")
        elif raw_kind == "hypervideo_queue":
            inp = str(params.get("input_file") or "").strip()
            if not inp:
                warnings.append(f"Step {idx} ({label}): 'input_file' is empty.")
            elif "{" not in inp and not os.path.isfile(inp):
                warnings.append(f"Step {idx} ({label}): input file does not exist: {inp}")
        elif raw_kind == "textwriter_append":
            text = str(params.get("text") if params.get("text") is not None else params.get("content") or "").strip()
            if not text:
                errors.append(f"Step {idx} ({label}): 'text' parameter is required.")
        elif raw_kind == "spreadsheet_append_row":
            raw_vals = params.get("values") if "values" in params else params.get("row")
            has_vals = (isinstance(raw_vals, (list, tuple)) and len(raw_vals) > 0) or (
                isinstance(raw_vals, str) and bool(raw_vals.strip())
            )
            if not has_vals:
                errors.append(f"Step {idx} ({label}): non-empty 'values' list is required.")
        elif raw_kind == "loop100_scene":
            if "player_count" in params:
                try:
                    pc = int(params["player_count"])
                    if not (1 <= pc <= 200):
                        errors.append(f"Step {idx} ({label}): 'player_count' must be between 1 and 200.")
                except (TypeError, ValueError):
                    errors.append(f"Step {idx} ({label}): 'player_count' must be an integer.")
            if "volume_pct" in params:
                try:
                    vol = int(params["volume_pct"])
                    if not (0 <= vol <= 100):
                        errors.append(f"Step {idx} ({label}): 'volume_pct' must be between 0 and 100.")
                except (TypeError, ValueError):
                    errors.append(f"Step {idx} ({label}): 'volume_pct' must be an integer.")

    if pipeline.watch_enabled:
        wcfg = pipeline.watch_config()
        if not wcfg.folder:
            errors.append("Watch Folder is enabled, but watch folder path is empty.")
        elif not os.path.isdir(wcfg.folder):
            warnings.append(f"Watch folder does not exist yet: {wcfg.folder}")
        if not wcfg.normalized_extensions():
            warnings.append("Watch Folder has no extensions configured.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "step_count": len(active_steps),
        "tokens_used": sorted(tokens_used),
    }


class WorkflowWatchPoller:
    """Non-blocking watch-folder trigger poller requiring file size/mtime stability across polls."""

    def __init__(
        self,
        min_stable_polls: int = 2,
        stable_age_sec: float = 0.0,
        max_seen: int = 4096,
    ) -> None:
        self.min_stable_polls = max(1, int(min_stable_polls))
        self.stable_age_sec = max(0.0, float(stable_age_sec or 0.0))
        self.max_seen = max(16, int(max_seen))
        self._pending: Dict[Tuple[str, str], Tuple[int, int, int]] = {}
        self._seen: Dict[Tuple[str, str], Tuple[int, int]] = {}

    def poll(self, pipelines: Sequence[WorkflowPipeline]) -> List[Dict[str, Any]]:
        """Scan enabled watch folders once and return newly stabilized unseen files."""
        triggered: List[Dict[str, Any]] = []
        active_keys: Set[Tuple[str, str]] = set()
        active_watch_pipeline_ids: Set[str] = {p.id for p in pipelines if p.watch_enabled}
        now_wall = time.time()

        for pipeline in pipelines:
            if not pipeline.watch_enabled:
                continue
            wcfg = pipeline.watch_config()
            folder = wcfg.folder
            if not folder or not os.path.isdir(folder):
                continue
            exts = set(wcfg.normalized_extensions())
            if not exts:
                continue

            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        try:
                            if not entry.is_file():
                                continue
                            ext = os.path.splitext(entry.name)[1].lower()
                            if ext not in exts:
                                continue
                            stat = entry.stat()
                            sig = (int(stat.st_size), int(stat.st_mtime_ns))
                        except OSError:
                            continue

                        if sig[0] <= 0:
                            continue
                        norm_path = os.path.normcase(os.path.abspath(entry.path))
                        key = (pipeline.id, norm_path)
                        active_keys.add(key)

                        if self._seen.get(key) == sig:
                            # Refresh insertion order so active watched files stay warm under LRU cap
                            self._seen[key] = self._seen.pop(key)
                            continue

                        prev = self._pending.get(key)
                        if prev is not None and prev[0] == sig[0] and prev[1] == sig[1]:
                            streak = prev[2] + 1
                        else:
                            streak = 1

                        age_ok = (
                            self.stable_age_sec <= 0.0
                            or (now_wall - (sig[1] / 1_000_000_000.0)) >= self.stable_age_sec
                        )
                        if streak >= self.min_stable_polls and age_ok:
                            self._pending.pop(key, None)
                            self._seen[key] = sig
                            triggered.append(
                                {
                                    "pipeline_id": pipeline.id,
                                    "pipeline_name": pipeline.name,
                                    "file_path": entry.path,
                                    "folder": folder,
                                }
                            )
                        else:
                            self._pending[key] = (sig[0], sig[1], streak)
            except OSError:
                continue

        # Drop pending entries for removed files or disabled pipelines to keep state bounded
        for stale_key in [k for k in self._pending if k not in active_keys]:
            self._pending.pop(stale_key, None)
        # Prune _seen entries for disabled/deleted pipelines or deleted files, and enforce LRU cap
        for seen_key in list(self._seen.keys()):
            pid, norm_path = seen_key
            if pid not in active_watch_pipeline_ids:
                self._seen.pop(seen_key, None)
            elif seen_key not in active_keys and not os.path.exists(norm_path):
                self._seen.pop(seen_key, None)
        while len(self._seen) > self.max_seen:
            self._seen.pop(next(iter(self._seen)), None)
        return triggered


def evaluate_watch_triggers(
    pipelines: Sequence[WorkflowPipeline],
    poller: Optional[WorkflowWatchPoller] = None,
) -> List[Dict[str, Any]]:
    """Run one lightweight watch-folder trigger evaluation pass across ``pipelines``."""
    active_poller = poller if poller is not None else WorkflowWatchPoller(min_stable_polls=2)
    return active_poller.poll(pipelines)


def append_textwriter_note(
    db: JobDatabase,
    text: str,
    tab_title: str = "Workflow Log",
    separator: str = "\n",
) -> Dict[str, Any]:
    """Append ``text`` cleanly to an unlocked Text Writer tab persisted in ``textwriter_notes_json``."""
    clean_text = str(text or "")
    title = str(tab_title or "Workflow Log").strip() or "Workflow Log"
    raw = db.get_setting("textwriter_notes_json", "") or ""
    tabs: List[Dict[str, Any]] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                tabs = [dict(t) for t in parsed if isinstance(t, dict)]
        except Exception:
            tabs = []

    target_idx: Optional[int] = None
    for idx, tab in enumerate(tabs):
        if str(tab.get("title") or "").strip().lower() == title.lower():
            target_idx = idx
            break

    if target_idx is not None:
        tab = tabs[target_idx]
        existing_content = str(tab.get("content") or "")
        if bool(tab.get("locked")) or existing_content.startswith("HSTVAULT1:"):
            raise ValueError(f"Cannot append to locked Text Writer vault note '{title}'.")
        tab["content"] = f"{existing_content}{separator}{clean_text}" if existing_content else clean_text
    else:
        tab = {
            "id": str(uuid.uuid4()),
            "title": title,
            "content": clean_text,
            "pages": 3,
            "color_mode": "plain",
            "color_seed": 1,
        }
        tabs.append(tab)
        target_idx = len(tabs) - 1

    db.set_setting("textwriter_notes_json", json.dumps(tabs, ensure_ascii=False))
    try:
        active_idx = int(db.get_setting("textwriter_active_tab", "0") or "0")
    except ValueError:
        active_idx = 0
    if active_idx == target_idx:
        db.set_setting("textwriter_draft", str(tab.get("content") or ""))
    return {"tab_id": tab.get("id", ""), "tab_title": title, "chars_appended": len(clean_text)}


def append_spreadsheet_row(
    db: JobDatabase,
    values: Any,
    workbook_name: str = "Workflow Log",
    workbook_id: str = "",
    sheet_name: str = "",
) -> Dict[str, Any]:
    """Append one row of values to a HyperSheets workbook persisted in SQLite ``spreadsheets``."""
    from core.spreadsheet_engine import (
        active_sheet,
        add_sheet,
        create_starter_workbook,
        format_cell_ref,
        list_workbooks_from_db,
        load_workbook_from_db,
        normalize_cell,
        parse_cell_ref,
        save_workbook_to_db,
    )

    if isinstance(values, str):
        row_vals = [part.strip() for part in values.split(",")]
    elif isinstance(values, (list, tuple)):
        row_vals = [str("" if v is None else v) for v in values]
    else:
        raise ValueError("spreadsheet_append_row requires a list of values.")

    if not row_vals:
        raise ValueError("spreadsheet_append_row requires at least one cell value.")

    target_name = str(workbook_name or "Workflow Log").strip() or "Workflow Log"
    wb_id = str(workbook_id or "").strip()
    existing_wb_id = ""
    if wb_id:
        for meta in list_workbooks_from_db(db):
            if meta.get("id") == wb_id:
                existing_wb_id = wb_id
                break
    if not existing_wb_id:
        for meta in list_workbooks_from_db(db):
            if str(meta.get("name") or "").strip().lower() == target_name.lower():
                existing_wb_id = str(meta.get("id") or "")
                break

    if existing_wb_id:
        wb = load_workbook_from_db(db, existing_wb_id, set_active=False)
    else:
        wb = create_starter_workbook(target_name)

    target_sheet_name = str(sheet_name or "").strip()
    sheet: Optional[Dict[str, Any]] = None
    if target_sheet_name:
        for sh in wb.get("sheets") or []:
            if str(sh.get("name") or "").strip().lower() == target_sheet_name.lower():
                sheet = sh
                break
        if sheet is None:
            sheet = add_sheet(wb, target_sheet_name)
    else:
        sheet = active_sheet(wb)

    cells = sheet.setdefault("cells", {})
    max_row = -1
    for ref in cells.keys():
        parsed = parse_cell_ref(ref)
        if parsed is not None:
            max_row = max(max_row, parsed[0])
    next_row = max_row + 1

    for col_idx, val in enumerate(row_vals):
        nc = normalize_cell({"raw": val})
        if nc:
            cells[format_cell_ref(next_row, col_idx)] = nc

    sheet["rowCount"] = max(int(sheet.get("rowCount", 100)), next_row + 1)
    sheet["colCount"] = max(int(sheet.get("colCount", 26)), len(row_vals))
    save_workbook_to_db(db, wb, set_active=False)
    return {
        "workbook_id": wb["id"],
        "workbook_name": wb["name"],
        "sheet_name": sheet["name"],
        "row_index": next_row + 1,
        "columns_written": len(row_vals),
    }


def apply_loop100_scene(
    db: JobDatabase,
    audio_path: str = "",
    player_count: Optional[int] = None,
    volume_pct: Optional[int] = None,
    loop_enabled: Optional[bool] = None,
) -> Dict[str, Any]:
    """Persist a 100x Audio Looper scene update inside SQLite ``loop100_state``."""
    from core.loop100_engine import Loop100Engine

    raw = db.get_setting("loop100_state", "") or ""
    state: Dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                state = parsed
        except Exception:
            state = {}

    eng = Loop100Engine(state)
    clean_audio = str(audio_path or "").strip()
    if clean_audio:
        eng.record_audio_path(clean_audio)
    if player_count is not None:
        eng.player_count = max(1, min(200, int(player_count)))
    if volume_pct is not None:
        eng.volume_pct = max(0, min(100, int(volume_pct)))
    if loop_enabled is not None:
        eng.loop_enabled = bool(loop_enabled)

    db.set_setting("loop100_state", json.dumps(eng.to_dict(), ensure_ascii=False))
    return {
        "audio_path": eng.last_audio_path,
        "player_count": eng.player_count,
        "volume_pct": eng.volume_pct,
        "loop_enabled": eng.loop_enabled,
    }


def build_default_db_handlers(db: JobDatabase) -> Dict[str, "StepHandler"]:
    """Build reusable SQLite-backed handlers for Text Writer, HyperSheets, Loop100, and Toast."""

    def _handle_textwriter_append(step: WorkflowStep, emit_log: Callable[[str], None]) -> Dict[str, Any]:
        raw_text = step.params.get("text") if step.params.get("text") is not None else step.params.get("content", "")
        text = str(raw_text or "")
        if not text:
            raise ValueError("textwriter_append requires non-empty 'text'.")
        res = append_textwriter_note(
            db,
            text=text,
            tab_title=str(step.params.get("tab_title") or "Workflow Log"),
            separator=str(step.params.get("separator") if step.params.get("separator") is not None else "\n"),
        )
        emit_log(f"Text Writer appended {res['chars_appended']} chars to '{res['tab_title']}'")
        return res

    def _handle_spreadsheet_append_row(step: WorkflowStep, emit_log: Callable[[str], None]) -> Dict[str, Any]:
        vals = step.params.get("values") if "values" in step.params else step.params.get("row")
        res = append_spreadsheet_row(
            db,
            values=vals,
            workbook_name=str(step.params.get("workbook_name") or "Workflow Log"),
            workbook_id=str(step.params.get("workbook_id") or ""),
            sheet_name=str(step.params.get("sheet_name") or ""),
        )
        emit_log(
            f"HyperSheets appended row {res['row_index']} to '{res['workbook_name']}' ({res['sheet_name']})"
        )
        return res

    def _handle_loop100_scene(step: WorkflowStep, emit_log: Callable[[str], None]) -> Dict[str, Any]:
        res = apply_loop100_scene(
            db,
            audio_path=str(step.params.get("audio_path") or ""),
            player_count=step.params.get("player_count"),
            volume_pct=step.params.get("volume_pct"),
            loop_enabled=step.params.get("loop_enabled"),
        )
        emit_log(
            f"100x Audio Looper scene updated ({res['player_count']} players, vol {res['volume_pct']}%)"
        )
        return res

    def _handle_toast(step: WorkflowStep, emit_log: Callable[[str], None]) -> Dict[str, Any]:
        title = str(step.params.get("title") or "Workflow Step")
        msg = str(step.params.get("message") or "Step completed.")
        emit_log(f"{title}: {msg}")
        return {"notified": True, "title": title, "message": msg}

    return {
        "textwriter_append": _handle_textwriter_append,
        "spreadsheet_append_row": _handle_spreadsheet_append_row,
        "loop100_scene": _handle_loop100_scene,
        "toast_notify": _handle_toast,
    }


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
        initial_context: Optional[Dict[str, Any]] = None,
    ) -> WorkflowRunReport:
        active_steps = [s for s in pipeline.steps if s.enabled]
        total = len(active_steps)
        results: List[Dict[str, Any]] = []

        # Always construct a fresh per-run token context (never leak stale {last_output})
        seed = initial_context if isinstance(initial_context, dict) else {}
        context: Dict[str, str] = {
            "last_output": str(seed.get("last_output") or ""),
            "last_folder": str(seed.get("last_folder") or ""),
            "date": str(seed.get("date") or datetime.date.today().isoformat()),
            "job_count": str(seed.get("job_count") if seed.get("job_count") is not None else 0),
        }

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
                context=dict(context),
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
                    context=dict(context),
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
                    context=dict(context),
                )

            resolved_step = WorkflowStep(
                kind=step.kind,
                label=step.label,
                params=substitute_tokens(step.params if isinstance(step.params, dict) else {}, context),
                enabled=step.enabled,
            )

            try:
                res = handler(resolved_step, emit_log) or {}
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
                    context=dict(context),
                )

            if isinstance(res, dict) and (res.get("ok") is False or str(res.get("error") or "").strip()):
                err_detail = str(res.get("error") or "Step reported failure.").strip()
                err = f"Step {idx} ({label}) failed: {err_detail}"
                emit_log(f"[ERROR] {err}")
                return WorkflowRunReport(
                    pipeline_id=pipeline.id,
                    pipeline_name=pipeline.name,
                    success=False,
                    steps_completed=completed,
                    total_steps=total,
                    step_results=results,
                    error_message=err,
                    context=dict(context),
                )

            if isinstance(res, dict):
                out_val = _extract_step_output(res)
                if out_val:
                    context["last_output"] = out_val
                    explicit_folder = str(res.get("folder") or res.get("last_folder") or "").strip()
                    if explicit_folder:
                        context["last_folder"] = explicit_folder
                    elif os.path.isdir(out_val):
                        context["last_folder"] = out_val
                    elif os.sep in out_val or "/" in out_val:
                        context["last_folder"] = os.path.dirname(out_val)
                if res.get("job_count") is not None:
                    context["job_count"] = str(res["job_count"])

            results.append({"step": idx, "kind": kind, "label": label, "result": res})
            completed += 1

        emit_log(f"[Workflow] Completed '{pipeline.name}' ({completed}/{total})")
        return WorkflowRunReport(
            pipeline_id=pipeline.id,
            pipeline_name=pipeline.name,
            success=True,
            steps_completed=completed,
            total_steps=total,
            step_results=results,
            context=dict(context),
        )

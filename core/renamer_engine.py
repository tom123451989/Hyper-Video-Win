"""HyperBatch Renamer backend engine for Hyper Set Tools.
Safe bulk file renaming with live preview, conflict detection,
two-phase atomic rename (handling swap cycles), undo history, and CSV export.
"""

from __future__ import annotations
import os
import sys
import re
import csv
import uuid
import json
from datetime import datetime
from typing import List, Tuple, Dict, Any, Optional
from dataclasses import dataclass

from core.database import JobDatabase
from core.process_utils import find_ffmpeg_binary, run_silent

LEGACY_HISTORY_FILE = os.path.join(
    os.path.expanduser("~"), ".hyperbatch_renamer_history.json"
)


@dataclass
class RenamePreviewRow:
    old_path: str
    new_path: str
    old_name: str
    new_name: str
    status: str  # "Ready", "UNCHANGED", "CONFLICT"


class RenamerEngine:
    """Core bulk file renaming engine with collision detection and two-phase undo."""

    SORT_MODES = [
        "Name (A-Z)",
        "Name (Z-A)",
        "Modified (oldest)",
        "Modified (newest)",
    ]

    MODES = ["Sequential", "Custom Template"]

    CASE_MODES = [
        "Preserve",
        "lower",
        "UPPER",
        "Title Case",
        "snake_case",
        "Normalize Spaces",
    ]

    @staticmethod
    def apply_case_transform(text: str, case_mode: str = "Preserve") -> str:
        mode = (case_mode or "Preserve").strip()
        if mode == "lower":
            return text.lower()
        if mode == "UPPER":
            return text.upper()
        if mode == "Title Case":
            collapsed = re.sub(r"\s+", " ", text).strip()
            return re.sub(r"[A-Za-z0-9]+", lambda m: m.group(0).capitalize(), collapsed) if collapsed else ""
        if mode == "snake_case":
            s = re.sub(r"[^A-Za-z0-9_]+", "_", text)
            s = re.sub(r"_+", "_", s).strip("_").lower()
            return s
        if mode == "Normalize Spaces":
            return re.sub(r"\s+", " ", text).strip()
        return text

    @staticmethod
    def _tokens_from_probe_payload(obj: Dict[str, Any]) -> Dict[str, str]:
        dur = float(obj.get("format", {}).get("duration") or 0.0)
        vs = next((s for s in obj.get("streams", []) if s.get("codec_type") == "video"), None)
        w = int(vs.get("width", 0)) if vs else 0
        h = int(vs.get("height", 0)) if vs else 0
        res_str = f"{w}x{h}" if vs else "0x0"
        fps_str = "0fps"
        if vs and vs.get("r_frame_rate"):
            parts = str(vs["r_frame_rate"]).split("/")
            if len(parts) == 2 and float(parts[1]) > 0:
                fps_str = f"{round(float(parts[0]) / float(parts[1]))}fps"
            elif parts[0].isdigit():
                fps_str = f"{parts[0]}fps"
        dur_s = f"{int(round(dur))}s"
        return {
            "duration_s": dur_s,
            "duration": dur_s,
            "width": str(w),
            "height": str(h),
            "resolution": res_str,
            "fps": fps_str,
        }

    @staticmethod
    def probe_media_tokens(
        path: str,
        ffprobe_bin: Optional[str] = None,
        db: Optional[JobDatabase] = None,
    ) -> Dict[str, str]:
        """Extract {duration_s}, {duration}, {width}, {height}, {resolution}, {fps} cleanly via ffprobe (sharing SQLite media_probe_cache)."""
        defaults = {"duration_s": "0s", "duration": "0s", "width": "0", "height": "0", "resolution": "0x0", "fps": "0fps"}
        if not path or not os.path.isfile(path):
            return defaults
        cached: Optional[Dict[str, Any]] = None
        st = None
        if db is not None:
            try:
                st = os.stat(path)
                cached = db.get_cached_media_probe(path, st.st_size, st.st_mtime_ns)
                if isinstance(cached, dict):
                    tok = cached.get("renamer_tokens")
                    if isinstance(tok, dict) and {"duration_s", "resolution", "fps"}.issubset(tok):
                        res_val = str(tok["resolution"])
                        rw, _, rh = res_val.partition("x")
                        dur_val = str(tok["duration_s"])
                        return {
                            "duration_s": dur_val,
                            "duration": str(tok.get("duration", dur_val)),
                            "width": str(tok.get("width", rw if rw.isdigit() else "0")),
                            "height": str(tok.get("height", rh if rh.isdigit() else "0")),
                            "resolution": res_val,
                            "fps": str(tok["fps"]),
                        }
                    if "streams" in cached or "format" in cached:
                        return RenamerEngine._tokens_from_probe_payload(cached)
            except Exception:
                cached = None

        probe = ffprobe_bin or find_ffmpeg_binary("ffprobe")
        if not probe:
            return defaults
        try:
            res = run_silent(
                [probe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate", "-of", "json", path],
                timeout=8.0,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return defaults
            obj = json.loads(res.stdout)
            tokens = RenamerEngine._tokens_from_probe_payload(obj)
            if db is not None:
                try:
                    if st is None:
                        st = os.stat(path)
                    payload = dict(cached) if isinstance(cached, dict) else {}
                    payload["renamer_tokens"] = tokens
                    db.put_cached_media_probe(path, st.st_size, st.st_mtime_ns, payload)
                except Exception:
                    pass
            return tokens
        except Exception:
            return defaults

    @staticmethod
    def collect_files(folder: str, include_subfolders: bool = False) -> List[str]:
        """Collect all files from folder (optionally recursive)."""
        if not folder or not os.path.isdir(folder):
            return []
        collected: List[str] = []
        if include_subfolders:
            for base, _dirs, names in os.walk(folder):
                for name in names:
                    fp = os.path.join(base, name)
                    if os.path.isfile(fp):
                        collected.append(fp)
        else:
            for name in os.listdir(folder):
                fp = os.path.join(folder, name)
                if os.path.isfile(fp):
                    collected.append(fp)
        return collected

    @staticmethod
    def sort_files(files: List[str], sort_mode: str = "Name (A-Z)") -> List[str]:
        """Filter existing files and sort by chosen ordering mode."""
        paths = [p for p in files if os.path.isfile(p)]
        if sort_mode == "Name (Z-A)":
            paths.sort(key=lambda p: os.path.basename(p).casefold(), reverse=True)
        elif sort_mode == "Modified (oldest)":
            paths.sort(key=os.path.getmtime)
        elif sort_mode == "Modified (newest)":
            paths.sort(key=os.path.getmtime, reverse=True)
        else:
            paths.sort(key=lambda p: os.path.basename(p).casefold())
        return paths

    @staticmethod
    def make_new_name(
        path: str,
        index: int,
        mode: str = "Sequential",
        prefix: str = "",
        suffix: str = "",
        start_num: int = 1,
        step_num: int = 1,
        digits: int = 4,
        template: str = "{prefix}{number}",
        regex_pattern: str = "",
        regex_replace: str = "",
        case_mode: str = "Preserve",
        media_meta: Optional[Dict[str, str]] = None,
        date_source_path: Optional[str] = None,
    ) -> str:
        """Compute target filename (including original extension) for a file at `index`."""
        old = os.path.basename(path)
        stem, ext = os.path.splitext(old)

        if step_num == 0 or digits < 1 or digits > 20:
            raise ValueError(
                "Step must be nonzero and padding digits must be between 1 and 20."
            )

        if regex_pattern:
            try:
                rx = re.compile(regex_pattern)
                stem = rx.sub(regex_replace or "", stem)
            except re.error as exc:
                raise ValueError(f"Invalid regex pattern: {exc}") from exc

        number = str(start_num + index * step_num).zfill(digits)
        try:
            mtime_str = datetime.fromtimestamp(os.path.getmtime(date_source_path or path)).strftime("%Y-%m-%d")
        except OSError:
            mtime_str = datetime.now().strftime("%Y-%m-%d")
        parent_name = os.path.basename(os.path.dirname(os.path.abspath(path)))
        meta = media_meta or {}

        if mode == "Sequential":
            new_stem = f"{prefix}{number}{suffix}"
        else:
            res_str = meta.get("resolution", "0x0")
            rw, _, rh = res_str.partition("x")
            dur_val = meta.get("duration_s", "0s")
            new_stem = template.format(
                prefix=prefix,
                suffix=suffix,
                number=number,
                name=stem,
                ext=ext.lstrip("."),
                date=mtime_str,
                parent=parent_name,
                duration_s=dur_val,
                duration=meta.get("duration", dur_val),
                width=meta.get("width", rw if rw.isdigit() else "0"),
                height=meta.get("height", rh if rh.isdigit() else "0"),
                resolution=res_str,
                fps=meta.get("fps", "0fps"),
            )
        new_stem = RenamerEngine.apply_case_transform(new_stem, case_mode)
        return new_stem + ext

    @classmethod
    def _build_preview_rows_from_pairs(cls, pairs: List[Tuple[str, str]]) -> List[RenamePreviewRow]:
        """Evaluate duplicate/external collisions and build RenamePreviewRow list."""
        use_icase = sys.platform in ("win32", "darwin")

        def _ckey(p: str) -> str:
            ap = os.path.abspath(p)
            return ap.lower() if use_icase else os.path.normcase(ap)

        norm_targets = [_ckey(new_p) for _, new_p in pairs]
        counts: Dict[str, int] = {}
        for t in norm_targets:
            counts[t] = counts.get(t, 0) + 1

        source_paths = [a for a, _ in pairs]
        rows: List[RenamePreviewRow] = []

        for old_path, new_path in pairs:
            dup_target = counts.get(_ckey(new_path), 0) > 1
            exists_outside = cls._target_conflicts_with_outside(new_path, source_paths)
            if exists_outside or dup_target:
                status = "CONFLICT"
            elif os.path.abspath(old_path) == os.path.abspath(new_path):
                status = "UNCHANGED"
            else:
                status = "Ready"

            rows.append(
                RenamePreviewRow(
                    old_path=old_path,
                    new_path=new_path,
                    old_name=os.path.basename(old_path),
                    new_name=os.path.basename(new_path),
                    status=status,
                )
            )
        return rows

    @classmethod
    def build_preview(
        cls,
        files: List[str],
        mode: str = "Sequential",
        prefix: str = "",
        suffix: str = "",
        start_num: int = 1,
        step_num: int = 1,
        digits: int = 4,
        template: str = "{prefix}{number}",
        sort_mode: str = "Name (A-Z)",
        regex_pattern: str = "",
        regex_replace: str = "",
        case_mode: str = "Preserve",
        media_meta_by_path: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> List[RenamePreviewRow]:
        """Build full rename preview rows and mark collisions/unchanged entries."""
        paths = cls.sort_files(files, sort_mode)
        pairs: List[Tuple[str, str]] = []

        if regex_pattern:
            try:
                re.compile(regex_pattern)
            except re.error as exc:
                raise ValueError(f"Invalid regex pattern: {exc}") from exc

        meta_map = media_meta_by_path or {}
        for i, path in enumerate(paths):
            new_name = cls.make_new_name(
                path=path,
                index=i,
                mode=mode,
                prefix=prefix,
                suffix=suffix,
                start_num=start_num,
                step_num=step_num,
                digits=digits,
                template=template,
                regex_pattern=regex_pattern,
                regex_replace=regex_replace,
                case_mode=case_mode,
                media_meta=meta_map.get(path),
            )
            target = os.path.join(os.path.dirname(path), new_name)
            pairs.append((path, target))

        return cls._build_preview_rows_from_pairs(pairs)

    @classmethod
    def apply_rule_chain(
        cls,
        files: List[str],
        rule_chain: List[Dict[str, Any]],
        sort_mode: str = "Name (A-Z)",
        media_meta_by_path: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> List[RenamePreviewRow]:
        """Stack sequential preset/rule steps cleanly and return final preview rows."""
        paths = cls.sort_files(files, sort_mode)
        if not paths:
            return []
        if not rule_chain:
            return cls._build_preview_rows_from_pairs([(p, p) for p in paths])

        meta_map = media_meta_by_path or {}
        current_virtual = list(paths)

        for rule in rule_chain:
            if not isinstance(rule, dict):
                continue
            mode = str(rule.get("mode") or "Custom Template")
            prefix = str(rule.get("prefix") or "")
            suffix = str(rule.get("suffix") or "")
            start_num = int(rule.get("start_num", 1))
            step_num = int(rule.get("step_num", 1))
            digits = int(rule.get("digits", 4))
            template = str(rule.get("template") or "{prefix}{name}{suffix}")
            regex_pattern = str(rule.get("regex_pattern") or "")
            regex_replace = str(rule.get("regex_replace") or "")
            case_mode = str(rule.get("case_mode") or "Preserve")

            next_virtual: List[str] = []
            for i, vpath in enumerate(current_virtual):
                new_name = cls.make_new_name(
                    path=vpath,
                    index=i,
                    mode=mode,
                    prefix=prefix,
                    suffix=suffix,
                    start_num=start_num,
                    step_num=step_num,
                    digits=digits,
                    template=template,
                    regex_pattern=regex_pattern,
                    regex_replace=regex_replace,
                    case_mode=case_mode,
                    media_meta=meta_map.get(paths[i]),
                    date_source_path=paths[i],
                )
                next_virtual.append(os.path.join(os.path.dirname(paths[i]), new_name))
            current_virtual = next_virtual

        return cls._build_preview_rows_from_pairs(list(zip(paths, current_virtual)))

    @staticmethod
    def _target_conflicts_with_outside(new_path: str, source_paths: List[str]) -> bool:
        """Return True if `new_path` exists on disk and is not one of `source_paths` (supports Windows & macOS APFS)."""
        if not os.path.exists(new_path):
            return False
        abs_new = os.path.abspath(new_path)
        norm_new = os.path.normcase(abs_new)
        icase_os = sys.platform in ("win32", "darwin")
        for src in source_paths:
            abs_src = os.path.abspath(src)
            if os.path.normcase(abs_src) == norm_new:
                return False
            if icase_os and abs_src.lower() == abs_new.lower():
                return False
            try:
                if os.path.samefile(new_path, src):
                    return False
            except OSError:
                pass
        return True

    @staticmethod
    def execute_rename(plans: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
        """
        Execute two-phase atomic rename (via temporary UUID names) to safely support
        swaps/cycles (e.g. A->B and B->A) with automatic rollback on failure.
        Returns list of completed (old_path, new_path) pairs.
        """
        filtered = [
            (a, b) for a, b in plans if os.path.abspath(a) != os.path.abspath(b)
        ]
        if not filtered:
            return []

        use_icase = sys.platform in ("win32", "darwin")
        source_paths = [a for a, _ in filtered]
        target_keys = [
            os.path.abspath(b).lower() if use_icase else os.path.normcase(os.path.abspath(b))
            for _, b in filtered
        ]
        if len(set(target_keys)) != len(target_keys):
            raise ValueError(
                "Two or more files would have the same new name. Adjust the naming pattern."
            )

        for _old, new in filtered:
            if RenamerEngine._target_conflicts_with_outside(new, source_paths):
                raise FileExistsError(f"Target already exists:\n{new}")

        temps: List[Tuple[str, str, str]] = []
        try:
            for old, new in filtered:
                temp = os.path.join(
                    os.path.dirname(old), f".hyperbatch_tmp_{uuid.uuid4().hex}"
                )
                os.rename(old, temp)
                temps.append((temp, new, old))

            completed: List[Tuple[str, str]] = []
            for temp, new, old in temps:
                os.rename(temp, new)
                completed.append((old, new))
            return completed
        except Exception as exc:
            for temp, new, old in reversed(temps):
                try:
                    if os.path.exists(temp):
                        os.rename(temp, old)
                    elif os.path.exists(new) and not os.path.exists(old):
                        os.rename(new, old)
                except OSError:
                    pass
            raise RuntimeError(f"Rename failed (recovery attempted): {exc}") from exc

    @staticmethod
    def execute_undo(pairs: List[Tuple[str, str]]) -> None:
        """
        Reverse a previously recorded rename batch using two-phase temporary renames.
        """
        current_paths = {os.path.normcase(new) for _old, new in pairs}
        for old, new in pairs:
            if os.path.exists(old) and os.path.normcase(old) not in current_paths:
                raise FileExistsError(
                    f"Original path now exists outside this batch:\n{old}"
                )
            if not os.path.exists(new):
                raise FileNotFoundError(f"Renamed file not found:\n{new}")

        reverse_plans = [(new, old) for old, new in pairs]
        temps: List[Tuple[str, str, str]] = []
        try:
            for current, original in reverse_plans:
                temp = os.path.join(
                    os.path.dirname(current), f".hyperbatch_undo_{uuid.uuid4().hex}"
                )
                os.rename(current, temp)
                temps.append((temp, original, current))

            for temp, original, _current in temps:
                os.rename(temp, original)
        except Exception as exc:
            for temp, original, current in reversed(temps):
                try:
                    if os.path.exists(temp):
                        os.rename(temp, current)
                    elif os.path.exists(original) and not os.path.exists(current):
                        os.rename(original, current)
                except OSError:
                    pass
            raise RuntimeError(f"Undo failed (recovery attempted): {exc}") from exc

    @staticmethod
    def export_csv(rows: List[RenamePreviewRow], csv_path: str) -> None:
        """Export preview rows to UTF-8 BOM CSV compatible with Excel."""
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Current Path", "New Path"])
            for row in rows:
                writer.writerow([row.old_path, row.new_path])

    @staticmethod
    def load_history(db: Optional[JobDatabase] = None) -> List[Dict[str, Any]]:
        """Load undo history from unified JobDatabase (migrating legacy JSON if present)."""
        if db is not None:
            raw = db.get_setting("renamer_history_json", "")
            if raw:
                try:
                    data = json.loads(raw)
                    if isinstance(data, list):
                        return data
                except json.JSONDecodeError:
                    pass
            # Migrate legacy JSON once if exists
            if os.path.isfile(LEGACY_HISTORY_FILE):
                try:
                    with open(LEGACY_HISTORY_FILE, "r", encoding="utf-8") as f:
                        legacy = json.load(f)
                    if isinstance(legacy, list) and legacy:
                        db.set_setting("renamer_history_json", json.dumps(legacy))
                        return legacy
                except (OSError, json.JSONDecodeError):
                    pass
            return []

        if os.path.isfile(LEGACY_HISTORY_FILE):
            try:
                with open(LEGACY_HISTORY_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, list) else []
            except (OSError, json.JSONDecodeError):
                return []
        return []

    @staticmethod
    def save_history(
        history: List[Dict[str, Any]], db: Optional[JobDatabase] = None
    ) -> None:
        """Persist undo history to unified JobDatabase."""
        if db is not None:
            db.set_setting("renamer_history_json", json.dumps(history))
        else:
            with open(LEGACY_HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2)

    @staticmethod
    def build_batch_record(
        pairs: List[Tuple[str, str]],
        label: str = "",
    ) -> Dict[str, Any]:
        """Create a timeline-ready batch record with unique ID and rollback status."""
        return {
            "id": uuid.uuid4().hex[:12],
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "label": label or f"Batch ({len(pairs)} file(s))",
            "pairs": [[a, b] for a, b in pairs],
            "rolled_back": False,
            "rolled_back_at": "",
        }

    @classmethod
    def execute_batch(
        cls,
        plans: List[Tuple[str, str]],
        db: Optional[JobDatabase] = None,
        label: str = "",
    ) -> Dict[str, Any]:
        """Execute an atomic batch rename and append a timeline record to DB/history."""
        completed = cls.execute_rename(plans)
        record = cls.build_batch_record(completed, label=label)
        history = cls.load_history(db=db)
        history.append(record)
        cls.save_history(history, db=db)
        return record

    @classmethod
    def undo_batch_by_id(
        cls,
        batch_id: str,
        db: Optional[JobDatabase] = None,
    ) -> Dict[str, Any]:
        """Roll back a specific batch by ID via two-phase swap and update timeline status in DB."""
        history = cls.load_history(db=db)
        target_idx = -1
        for idx, item in enumerate(history):
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or item.get("batch_id") or "")
            if item_id and item_id == str(batch_id):
                target_idx = idx
                break
        if target_idx < 0:
            raise KeyError(f"Rename batch not found: {batch_id}")

        entry = dict(history[target_idx])
        if entry.get("rolled_back"):
            raise ValueError(f"Rename batch '{batch_id}' has already been rolled back.")

        raw_pairs = entry.get("pairs") or []
        pairs: List[Tuple[str, str]] = [
            (str(p[0]), str(p[1]))
            for p in raw_pairs
            if isinstance(p, (list, tuple)) and len(p) == 2
        ]
        if pairs:
            cls.execute_undo(pairs)

        entry["rolled_back"] = True
        entry["rolled_back_at"] = datetime.now().isoformat(timespec="seconds")
        history[target_idx] = entry
        cls.save_history(history, db=db)
        return entry

    @staticmethod
    def load_presets(db: Optional[JobDatabase] = None) -> List[Dict[str, Any]]:
        if db is None:
            return []
        raw = db.get_setting("renamer_presets_json", "")
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            return [p for p in parsed if isinstance(p, dict)] if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []

    @staticmethod
    def save_presets(presets: List[Dict[str, Any]], db: Optional[JobDatabase] = None) -> None:
        if db is not None:
            db.set_setting("renamer_presets_json", json.dumps(presets, ensure_ascii=False))

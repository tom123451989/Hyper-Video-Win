"""HyperBatch Renamer backend engine for Hyper Set Tools.
Safe bulk file renaming with live preview, conflict detection,
two-phase atomic rename (handling swap cycles), undo history, and CSV export.
"""

from __future__ import annotations
import os
import csv
import uuid
import json
from datetime import datetime
from typing import List, Tuple, Dict, Any, Optional
from dataclasses import dataclass

from core.database import JobDatabase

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
    ) -> str:
        """Compute target filename (including original extension) for a file at `index`."""
        old = os.path.basename(path)
        stem, ext = os.path.splitext(old)

        if step_num == 0 or digits < 1 or digits > 20:
            raise ValueError(
                "Step must be nonzero and padding digits must be between 1 and 20."
            )

        number = str(start_num + index * step_num).zfill(digits)

        if mode == "Sequential":
            new_stem = f"{prefix}{number}{suffix}"
        else:
            new_stem = template.format(
                prefix=prefix,
                suffix=suffix,
                number=number,
                name=stem,
                ext=ext.lstrip("."),
            )
        return new_stem + ext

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
    ) -> List[RenamePreviewRow]:
        """Build full rename preview rows and mark collisions/unchanged entries."""
        paths = cls.sort_files(files, sort_mode)
        pairs: List[Tuple[str, str]] = []
        targets: List[str] = []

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
            )
            target = os.path.join(os.path.dirname(path), new_name)
            targets.append(target)
            pairs.append((path, target))

        # Check duplicate target names
        norm_targets = [os.path.normcase(t) for t in targets]
        counts: Dict[str, int] = {}
        for t in norm_targets:
            counts[t] = counts.get(t, 0) + 1

        source_set = {os.path.normcase(a) for a, _ in pairs}
        rows: List[RenamePreviewRow] = []

        for old_path, new_path in pairs:
            norm_new = os.path.normcase(new_path)
            norm_old = os.path.normcase(old_path)
            dup_target = counts.get(norm_new, 0) > 1
            exists_outside = os.path.exists(new_path) and norm_new not in source_set
            # If target exists in source_set as a DIFFERENT file that isn't moving, flag only if external/duplicate
            if exists_outside or dup_target:
                status = "CONFLICT"
            elif norm_old == norm_new:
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

    @staticmethod
    def execute_rename(plans: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
        """
        Execute two-phase atomic rename (via temporary UUID names) to safely support
        swaps/cycles (e.g. A->B and B->A) with automatic rollback on failure.
        Returns list of completed (old_path, new_path) pairs.
        """
        filtered = [
            (a, b) for a, b in plans if os.path.normcase(a) != os.path.normcase(b)
        ]
        if not filtered:
            return []

        source_set = {os.path.normcase(a) for a, _ in filtered}
        target_norms = [os.path.normcase(b) for _, b in filtered]
        if len(set(target_norms)) != len(target_norms):
            raise ValueError(
                "Two or more files would have the same new name. Adjust the naming pattern."
            )

        for _old, new in filtered:
            if os.path.exists(new) and os.path.normcase(new) not in source_set:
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

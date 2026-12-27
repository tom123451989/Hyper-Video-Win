"""HyperSheets Grid Core Engine — Spreadsheet Data Model, Formula Evaluator,
Row/Col Structural Transforms, Undo/Redo, SQLite WAL Persistence & .xlsx/.csv/.json/.html I/O.
"""

from __future__ import annotations

import copy
import csv
import datetime
import fnmatch
import html
import json
import math
import os
import re
import statistics
import uuid
from typing import Any, Dict, List, Optional, Tuple


SETTING_KEY_ACTIVE_WORKBOOK = "hypersheets_active_workbook_id"
DEFAULT_ROWS = 100
DEFAULT_COLS = 26
MAX_UNDO_STEPS = 100
HYPER_SHEET_SCHEMA_VERSION = 1

CELL_STYLE_DEFAULTS: Dict[str, Any] = {
    "bold": False,
    "italic": False,
    "underline": False,
    "strike": False,
    "fontFamily": "Segoe UI",
    "fontSize": 10,
    "fg": "",
    "bg": "",
    "hAlign": "auto",  # auto | left | center | right
    "vAlign": "middle",  # top | middle | bottom
    "wrap": False,
    "numFmt": "auto",  # auto | text | number | integer | currency_inr | currency_usd | percent | date
    "decimals": None,
    "borderTop": "",
    "borderBottom": "",
    "borderLeft": "",
    "borderRight": "",
    "borderColor": "#444444",
}

_CELL_REF_RE = re.compile(r"^(\$?)([A-Z]{1,3})(\$?)([1-9][0-9]{0,6})$", re.IGNORECASE)
_IN_FORMULA_REF_RE = re.compile(
    r"(?:'[^']+'|[A-Za-z0-9_]+)?!(\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})"
    r"|(\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})"
)


def uid() -> str:
    return str(uuid.uuid4())


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def col_index_to_label(col_idx: int) -> str:
    """Convert 0-based column index to Excel column letters (0->A, 25->Z, 26->AA)."""
    if col_idx < 0:
        raise ValueError("Column index must be non-negative.")
    n = col_idx + 1
    chars: List[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def col_label_to_index(label: str) -> int:
    """Convert Excel column letters (A, AA, XFD) to 0-based index."""
    cleaned = (label or "").strip().upper()
    if not cleaned or not cleaned.isalpha():
        raise ValueError(f"Invalid column label: {label!r}")
    res = 0
    for ch in cleaned:
        res = res * 26 + (ord(ch) - 64)
    return res - 1


def format_cell_ref(row: int, col: int) -> str:
    return f"{col_index_to_label(col)}{row + 1}"


def parse_cell_ref(ref: str) -> Optional[Tuple[int, int]]:
    """Parse 'B12' or '$B$12' into 0-based (row, col), or None if invalid."""
    if not ref:
        return None
    m = _CELL_REF_RE.match(ref.strip())
    if not m:
        return None
    try:
        col = col_label_to_index(m.group(2))
        row = int(m.group(4)) - 1
    except ValueError:
        return None
    if row < 0 or col < 0 or row >= 1048576 or col >= 16384:
        return None
    return row, col


def parse_range_ref(range_str: str) -> Optional[Tuple[int, int, int, int]]:
    """Parse 'A1:C10' or single ref 'B2' into ordered (top, left, bottom, right)."""
    if not range_str:
        return None
    parts = [p.strip() for p in range_str.split(":")]
    if len(parts) == 1:
        rc = parse_cell_ref(parts[0])
        if not rc:
            return None
        return rc[0], rc[1], rc[0], rc[1]
    if len(parts) == 2:
        p1 = parse_cell_ref(parts[0])
        p2 = parse_cell_ref(parts[1])
        if not p1 or not p2:
            return None
        return min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1])
    return None


def clean_hex_color(color_val: Any) -> str:
    """Normalize '#RGB' / 'RRGGBB' / 'AARRGGBB' to uppercase '#RRGGBB', or ''."""
    if not color_val:
        return ""
    s = str(color_val).strip().lstrip("#").upper()
    if len(s) == 8:
        # ARGB from openpyxl: skip transparent alpha 00
        if s[:2] == "00":
            return ""
        s = s[2:]
    elif len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6 or any(c not in "0123456789ABCDEF" for c in s):
        return ""
    return f"#{s}"


def normalize_cell(cell_data: Any) -> Dict[str, Any]:
    """Return compact normalized cell dict containing only non-default attributes."""
    if not isinstance(cell_data, dict):
        raw = "" if cell_data is None else str(cell_data)
        return {"raw": raw} if raw != "" else {}

    out: Dict[str, Any] = {}
    raw = cell_data.get("raw")
    if raw is not None and str(raw) != "":
        out["raw"] = str(raw)

    for k, default in CELL_STYLE_DEFAULTS.items():
        if k not in cell_data:
            continue
        val = cell_data[k]
        if k in ("fg", "bg", "borderColor"):
            val = clean_hex_color(val)
            if k == "borderColor" and not val:
                val = default
        elif k == "fontSize":
            try:
                val = max(6, min(72, int(val)))
            except (TypeError, ValueError):
                val = default
        elif k in ("bold", "italic", "underline", "strike", "wrap"):
            val = bool(val)
        elif k == "decimals":
            if val is not None and val != "":
                try:
                    val = max(0, min(8, int(val)))
                except (TypeError, ValueError):
                    val = None
            else:
                val = None
        if val != default and val is not None and val != "":
            out[k] = val
    return out


def create_empty_sheet(name: str = "Sheet1", rows: int = DEFAULT_ROWS, cols: int = DEFAULT_COLS) -> Dict[str, Any]:
    return {
        "id": uid(),
        "name": str(name or "Sheet1")[:48],
        "rowCount": max(10, int(rows)),
        "colCount": max(5, int(cols)),
        "cells": {},
        "merges": [],
        "colWidths": {},
        "rowHeights": {},
        "freezeRows": 0,
        "freezeCols": 0,
        "showGridlines": True,
        "zoom": 100,
    }


def normalize_sheet(sheet: Any, fallback_name: str = "Sheet1") -> Dict[str, Any]:
    if not isinstance(sheet, dict):
        return create_empty_sheet(fallback_name)

    rc = max(10, min(50000, int(sheet.get("rowCount") or DEFAULT_ROWS)))
    cc = max(5, min(256, int(sheet.get("colCount") or DEFAULT_COLS)))

    clean_cells: Dict[str, Dict[str, Any]] = {}
    raw_cells = sheet.get("cells") or {}
    if isinstance(raw_cells, dict):
        for ref, cdata in raw_cells.items():
            parsed = parse_cell_ref(str(ref))
            if not parsed:
                continue
            r, c = parsed
            rc = max(rc, r + 1)
            cc = max(cc, c + 1)
            nc = normalize_cell(cdata)
            if nc:
                clean_cells[format_cell_ref(r, c)] = nc

    clean_merges: List[List[int]] = []
    seen_anchors = set()
    for m in sheet.get("merges") or []:
        if isinstance(m, (list, tuple)) and len(m) == 4:
            r, c, rs, cs = int(m[0]), int(m[1]), int(m[2]), int(m[3])
            if r >= 0 and c >= 0 and (rs > 1 or cs > 1) and rs >= 1 and cs >= 1:
                if (r, c) not in seen_anchors:
                    seen_anchors.add((r, c))
                    clean_merges.append([r, c, rs, cs])
                    rc = max(rc, r + rs)
                    cc = max(cc, c + cs)

    col_widths: Dict[str, int] = {}
    for k, v in (sheet.get("colWidths") or {}).items():
        try:
            ci = int(k)
            w = max(28, min(900, int(v)))
            if ci >= 0:
                col_widths[str(ci)] = w
        except (TypeError, ValueError):
            pass

    row_heights: Dict[str, int] = {}
    for k, v in (sheet.get("rowHeights") or {}).items():
        try:
            ri = int(k)
            h = max(18, min(400, int(v)))
            if ri >= 0:
                row_heights[str(ri)] = h
        except (TypeError, ValueError):
            pass

    return {
        "id": str(sheet.get("id") or uid()),
        "name": str(sheet.get("name") or fallback_name).strip()[:48] or fallback_name,
        "rowCount": rc,
        "colCount": cc,
        "cells": clean_cells,
        "merges": clean_merges,
        "colWidths": col_widths,
        "rowHeights": row_heights,
        "freezeRows": max(0, min(20, int(sheet.get("freezeRows") or 0))),
        "freezeCols": max(0, min(10, int(sheet.get("freezeCols") or 0))),
        "showGridlines": sheet.get("showGridlines") is not False,
        "zoom": max(50, min(200, int(sheet.get("zoom") or 100))),
        "condRules": [dict(r) for r in (sheet.get("condRules") or []) if isinstance(r, dict)],
        "validations": {
            str(k): [str(v) for v in vals if str(v) != ""]
            for k, vals in (sheet.get("validations") or {}).items()
            if isinstance(vals, list)
        } if isinstance(sheet.get("validations"), dict) else {},
    }


def create_starter_workbook(name: str = "Untitled Spreadsheet") -> Dict[str, Any]:
    ts = now_iso()
    s1 = create_empty_sheet("Sheet1")
    return {
        "schemaVersion": HYPER_SHEET_SCHEMA_VERSION,
        "id": uid(),
        "name": str(name or "Untitled Spreadsheet"),
        "createdAt": ts,
        "updatedAt": ts,
        "activeSheetId": s1["id"],
        "sheets": [s1],
        "named_ranges": {},
    }


def create_sample_reference_workbook(name: str = "Team Group Directory (Sample)") -> Dict[str, Any]:
    """Create a rich sample workbook demonstrating grouped merges, colors, borders & live formulas."""
    ts = now_iso()
    s1 = create_empty_sheet("Sheet1", rows=60, cols=16)

    def put(ref: str, raw: str, **style: Any) -> None:
        cell = {"raw": raw}
        cell.update(style)
        nc = normalize_cell(cell)
        if nc:
            s1["cells"][ref] = nc

    hdr_style = {
        "bold": True,
        "bg": "#B6D7A8",
        "fg": "#111111",
        "borderTop": "thin",
        "borderBottom": "thin",
        "borderLeft": "thin",
        "borderRight": "thin",
        "borderColor": "#222222",
    }
    put("A2", "Person / Member", hAlign="left", **hdr_style)
    put("B2", "Group", hAlign="center", **hdr_style)
    put("C2", "Count", hAlign="center", **hdr_style)

    groups = [
        ("Bytedance", "#FFF2CC", "#111111", ["Himanshu", "Gangesh", "Ritwika"]),
        ("Magic Bricks", "#FCE5CD", "#111111", ["Nikhil", "Nikhil Team ATL"]),
        ("Ienergizer", "#E06666", "#111111", ["Jhaanvi", "Ankit", "Nisha Team Lead", "Dimple", "IE Ops Lead"]),
        ("Digitech", "#6D9EEB", "#111111", ["Ankit Pandey", "Digitech Admin"]),
        ("Avantive Solutions", "#EAD1DC", "#111111", ["Piyush", "Bhupinder", "Rahul Sharma", "Pradeep Shore", "Ashish Chopra", "Garima"]),
        ("Brave Hearts / SCC", "#FF7F00", "#111111", ["Brave Hearts SCC", "Ops Team", "Guard Team"]),
        ("MGI Gharaunda", "#D9D9D9", "#111111", ["901-802 Residents", "Maintenance Lead"]),
    ]

    row_idx = 2  # 0-based row 2 == Excel row 3
    for grp_name, bg_hex, fg_hex, members in groups:
        start_r = row_idx
        for member in members:
            ref_a = format_cell_ref(row_idx, 0)
            ref_b = format_cell_ref(row_idx, 1)
            ref_c = format_cell_ref(row_idx, 2)
            put(
                ref_a,
                member,
                hAlign="left",
                borderTop="thin",
                borderBottom="thin",
                borderLeft="thin",
                borderRight="thin",
                borderColor="#444444",
            )
            put(
                ref_b,
                grp_name if row_idx == start_r else "",
                bold=True,
                bg=bg_hex,
                fg=fg_hex,
                hAlign="center",
                vAlign="middle",
                wrap=True,
                borderTop="thin",
                borderBottom="thin",
                borderLeft="thin",
                borderRight="thin",
                borderColor="#333333",
            )
            put(
                ref_c,
                "1",
                hAlign="center",
                numFmt="integer",
                borderTop="thin",
                borderBottom="thin",
                borderLeft="thin",
                borderRight="thin",
                borderColor="#444444",
            )
            row_idx += 1
        if len(members) > 1:
            s1["merges"].append([start_r, 1, len(members), 1])

    # Summary row with real live formula
    tot_ref_lbl = format_cell_ref(row_idx, 0)
    tot_ref_grp = format_cell_ref(row_idx, 1)
    tot_ref_sum = format_cell_ref(row_idx, 2)
    put(tot_ref_lbl, "Total Listed Entries", bold=True, bg="#D9EAD3", fg="#111111", borderTop="medium", borderBottom="medium", borderLeft="thin", borderRight="thin")
    put(tot_ref_grp, f"=COUNTA(A3:A{row_idx})", bold=True, bg="#D9EAD3", fg="#111111", hAlign="center", borderTop="medium", borderBottom="medium", borderLeft="thin", borderRight="thin")
    put(tot_ref_sum, f"=SUM(C3:C{row_idx})", bold=True, bg="#D9EAD3", fg="#111111", hAlign="center", numFmt="integer", borderTop="medium", borderBottom="medium", borderLeft="thin", borderRight="thin")

    # Side Note block like Google Sheets reference
    put("E5", "Note *", bold=True, bg="#B7B7B7", fg="#111111", hAlign="center", borderTop="thin", borderBottom="thin", borderLeft="thin", borderRight="thin")
    put("F5", "All entries auto-saved in Hyper Set Tools SQLite DB", hAlign="left", borderTop="thin", borderBottom="thin", borderLeft="thin", borderRight="thin")
    s1["merges"].append([4, 5, 1, 3])  # F5:H5 merged note banner

    s1["colWidths"] = {"0": 260, "1": 190, "2": 85, "4": 90, "5": 150, "6": 120, "7": 120}

    return {
        "schemaVersion": HYPER_SHEET_SCHEMA_VERSION,
        "id": uid(),
        "name": name,
        "createdAt": ts,
        "updatedAt": ts,
        "activeSheetId": s1["id"],
        "sheets": [s1],
        "named_ranges": {},
    }


_NAMED_RANGE_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def normalize_named_ranges(raw_nr: Any) -> Dict[str, str]:
    """Normalize workbook named_ranges mapping `{UPPER_NAME: range_ref}` safely."""
    out: Dict[str, str] = {}
    if not isinstance(raw_nr, dict):
        return out
    for k, v in raw_nr.items():
        name_clean = str(k or "").strip().upper()
        ref_clean = str(v or "").strip()
        if (
            name_clean
            and ref_clean
            and name_clean not in ("TRUE", "FALSE")
            and _NAMED_RANGE_RE.match(name_clean)
            and parse_cell_ref(name_clean) is None
        ):
            out[name_clean] = ref_clean
    return out


def normalize_workbook(parsed: Any) -> Dict[str, Any]:
    if not isinstance(parsed, dict):
        return create_starter_workbook()
    ts = now_iso()
    raw_sheets = parsed.get("sheets")
    sheets: List[Dict[str, Any]] = []
    if isinstance(raw_sheets, list):
        for idx, sh in enumerate(raw_sheets):
            sheets.append(normalize_sheet(sh, f"Sheet{idx + 1}"))
    if not sheets:
        sheets = [create_empty_sheet("Sheet1")]

    # Guarantee unique sheet names
    used_names = set()
    for sh in sheets:
        base = sh["name"]
        cand = base
        counter = 2
        while cand.lower() in used_names:
            cand = f"{base[:42]} ({counter})"
            counter += 1
        sh["name"] = cand
        used_names.add(cand.lower())

    active_sid = parsed.get("activeSheetId")
    if not active_sid or not any(sh["id"] == active_sid for sh in sheets):
        active_sid = sheets[0]["id"]

    raw_nr = parsed.get("named_ranges")
    if not isinstance(raw_nr, dict):
        raw_nr = parsed.get("namedRanges")

    return {
        "schemaVersion": HYPER_SHEET_SCHEMA_VERSION,
        "id": str(parsed.get("id") or uid()),
        "name": str(parsed.get("name") or "Untitled Spreadsheet").strip()[:120] or "Untitled Spreadsheet",
        "createdAt": str(parsed.get("createdAt") or ts),
        "updatedAt": str(parsed.get("updatedAt") or ts),
        "activeSheetId": active_sid,
        "sheets": sheets,
        "named_ranges": normalize_named_ranges(raw_nr),
    }


# ---------------------------------------------------------------------------
# Sheet & Workbook Management Helpers
# ---------------------------------------------------------------------------

def active_sheet(workbook: Dict[str, Any]) -> Dict[str, Any]:
    sheets = workbook.get("sheets") or []
    sid = workbook.get("activeSheetId")
    for sh in sheets:
        if sh["id"] == sid:
            return sh
    if not sheets:
        sh = create_empty_sheet("Sheet1")
        workbook["sheets"] = [sh]
        workbook["activeSheetId"] = sh["id"]
        return sh
    workbook["activeSheetId"] = sheets[0]["id"]
    return sheets[0]


def add_sheet(workbook: Dict[str, Any], name: Optional[str] = None) -> Dict[str, Any]:
    existing = {sh["name"].lower() for sh in workbook["sheets"]}
    if not name:
        n = len(workbook["sheets"]) + 1
        while f"sheet{n}" in existing:
            n += 1
        name = f"Sheet{n}"
    else:
        base = str(name).strip()[:48] or "Sheet"
        cand = base
        k = 2
        while cand.lower() in existing:
            cand = f"{base[:42]} ({k})"
            k += 1
        name = cand
    sh = create_empty_sheet(name)
    workbook["sheets"].append(sh)
    workbook["activeSheetId"] = sh["id"]
    workbook["updatedAt"] = now_iso()
    return sh


def duplicate_sheet(workbook: Dict[str, Any], sheet_id: str) -> Dict[str, Any]:
    src = next((sh for sh in workbook["sheets"] if sh["id"] == sheet_id), active_sheet(workbook))
    dup = copy.deepcopy(src)
    dup["id"] = uid()
    existing = {sh["name"].lower() for sh in workbook["sheets"]}
    base = f"{src['name'][:36]} Copy"
    cand = base
    k = 2
    while cand.lower() in existing:
        cand = f"{base[:34]} ({k})"
        k += 1
    dup["name"] = cand
    workbook["sheets"].append(dup)
    workbook["activeSheetId"] = dup["id"]
    workbook["updatedAt"] = now_iso()
    return dup


def rename_sheet(workbook: Dict[str, Any], sheet_id: str, new_name: str) -> str:
    cleaned = str(new_name or "").strip()[:48]
    if not cleaned:
        raise ValueError("Sheet name cannot be empty.")
    for sh in workbook["sheets"]:
        if sh["id"] != sheet_id and sh["name"].lower() == cleaned.lower():
            raise ValueError(f"A sheet named \"{cleaned}\" already exists.")
    for sh in workbook["sheets"]:
        if sh["id"] == sheet_id:
            sh["name"] = cleaned
            workbook["updatedAt"] = now_iso()
            return cleaned
    raise ValueError("Sheet not found.")


def delete_sheet(workbook: Dict[str, Any], sheet_id: str) -> None:
    if len(workbook["sheets"]) <= 1:
        raise ValueError("A workbook must keep at least one sheet.")
    workbook["sheets"] = [sh for sh in workbook["sheets"] if sh["id"] != sheet_id]
    if workbook.get("activeSheetId") == sheet_id:
        workbook["activeSheetId"] = workbook["sheets"][0]["id"]
    workbook["updatedAt"] = now_iso()


# ---------------------------------------------------------------------------
# Merge Helpers & Structural Row/Col Shifting (with Formula Reference Update)
# ---------------------------------------------------------------------------

def unmerge_overlapping(sheet: Dict[str, Any], top: int, left: int, bottom: int, right: int) -> None:
    kept: List[List[int]] = []
    for r, c, rs, cs in sheet.get("merges", []):
        r2, c2 = r + rs - 1, c + cs - 1
        overlaps = not (r2 < top or r > bottom or c2 < left or c > right)
        if not overlaps:
            kept.append([r, c, rs, cs])
    sheet["merges"] = kept


def merge_range(sheet: Dict[str, Any], top: int, left: int, bottom: int, right: int) -> bool:
    """Merge top..bottom x left..right, preserving top-left value if non-empty (or first non-empty)."""
    t, b = min(top, bottom), max(top, bottom)
    l, r = min(left, right), max(left, right)
    if t == b and l == r:
        return False
    unmerge_overlapping(sheet, t, l, b, r)

    # Preserve top-left raw value if set; otherwise adopt first non-empty cell value cleanly
    tl_ref = format_cell_ref(t, l)
    cells = sheet.setdefault("cells", {})
    tl_cell = copy.deepcopy(cells.get(tl_ref, {}))
    if not tl_cell.get("raw"):
        for ri in range(t, b + 1):
            found = False
            for ci in range(l, r + 1):
                c_obj = cells.get(format_cell_ref(ri, ci))
                if c_obj and c_obj.get("raw"):
                    tl_cell["raw"] = c_obj["raw"]
                    found = True
                    break
            if found:
                break

    for ri in range(t, b + 1):
        for ci in range(l, r + 1):
            ref = format_cell_ref(ri, ci)
            if ref != tl_ref and ref in cells:
                c_copy = dict(cells[ref])
                c_copy.pop("raw", None)
                if c_copy:
                    cells[ref] = c_copy
                else:
                    del cells[ref]
    nc = normalize_cell(tl_cell)
    if nc:
        cells[tl_ref] = nc
    sheet.setdefault("merges", []).append([t, l, b - t + 1, r - l + 1])
    sheet["rowCount"] = max(sheet.get("rowCount", DEFAULT_ROWS), b + 1)
    sheet["colCount"] = max(sheet.get("colCount", DEFAULT_COLS), r + 1)
    return True


def _shift_single_ref_token(token: str, axis: str, at_index: int, delta: int, respect_abs: bool = False) -> str:
    m = _CELL_REF_RE.match(token)
    if not m:
        return token
    col_abs, col_str, row_abs, row_str = m.group(1), m.group(2), m.group(3), m.group(4)
    col_idx = col_label_to_index(col_str)
    row_idx = int(row_str) - 1
    if axis == "row" and not (respect_abs and row_abs == "$"):
        if delta < 0 and row_idx == at_index:
            return "#REF!"
        if row_idx >= at_index:
            row_idx = max(0, row_idx + delta)
    elif axis == "col" and not (respect_abs and col_abs == "$"):
        if delta < 0 and col_idx == at_index:
            return "#REF!"
        if col_idx >= at_index:
            col_idx = max(0, col_idx + delta)
    return f"{col_abs}{col_index_to_label(col_idx)}{row_abs}{row_idx + 1}"


def shift_formula_refs(formula: str, axis: str, at_index: int, delta: int, respect_abs: bool = False) -> str:
    """Adjust cell references inside formulas when inserting/deleting rows/cols or filling."""
    if not formula or not formula.startswith("="):
        return formula

    def _repl(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            # Sheet-qualified reference: keep sheet! refs untouched when editing current sheet
            return match.group(0)
        return _shift_single_ref_token(match.group(2), axis, at_index, delta, respect_abs=respect_abs)

    # Skip quoted string literals cleanly by splitting on quotes
    parts = formula.split('"')
    for i in range(0, len(parts), 2):
        parts[i] = _IN_FORMULA_REF_RE.sub(_repl, parts[i])
    return '"'.join(parts)


def insert_row(sheet: Dict[str, Any], at_row: int) -> None:
    cells = sheet.get("cells", {})
    new_cells: Dict[str, Dict[str, Any]] = {}
    for ref, cdata in cells.items():
        rc = parse_cell_ref(ref)
        if not rc:
            continue
        r, c = rc
        nr = r + 1 if r >= at_row else r
        copy_c = copy.deepcopy(cdata)
        if copy_c.get("raw", "").startswith("="):
            copy_c["raw"] = shift_formula_refs(copy_c["raw"], "row", at_row, +1)
        new_cells[format_cell_ref(nr, c)] = copy_c
    sheet["cells"] = new_cells

    new_merges: List[List[int]] = []
    for r, c, rs, cs in sheet.get("merges", []):
        r_end = r + rs - 1
        if r >= at_row:
            new_merges.append([r + 1, c, rs, cs])
        elif r < at_row <= r_end:
            new_merges.append([r, c, rs + 1, cs])
        else:
            new_merges.append([r, c, rs, cs])
    sheet["merges"] = new_merges

    new_rh: Dict[str, int] = {}
    for k, v in (sheet.get("rowHeights") or {}).items():
        ri = int(k)
        new_rh[str(ri + 1 if ri >= at_row else ri)] = v
    sheet["rowHeights"] = new_rh
    sheet["rowCount"] = int(sheet.get("rowCount", DEFAULT_ROWS)) + 1


def delete_row(sheet: Dict[str, Any], del_row: int) -> None:
    if int(sheet.get("rowCount", DEFAULT_ROWS)) <= 10:
        min_keep = 1
    else:
        min_keep = int(sheet.get("rowCount", DEFAULT_ROWS)) - 1
    cells = sheet.get("cells", {})
    new_cells: Dict[str, Dict[str, Any]] = {}
    for ref, cdata in cells.items():
        rc = parse_cell_ref(ref)
        if not rc:
            continue
        r, c = rc
        if r == del_row:
            continue
        nr = r - 1 if r > del_row else r
        copy_c = copy.deepcopy(cdata)
        if copy_c.get("raw", "").startswith("="):
            copy_c["raw"] = shift_formula_refs(copy_c["raw"], "row", del_row, -1)
        new_cells[format_cell_ref(nr, c)] = copy_c
    sheet["cells"] = new_cells

    new_merges: List[List[int]] = []
    for r, c, rs, cs in sheet.get("merges", []):
        r_end = r + rs - 1
        if r > del_row:
            new_merges.append([r - 1, c, rs, cs])
        elif r <= del_row <= r_end:
            if rs - 1 > 1 or cs > 1:
                if rs > 1:
                    new_merges.append([r, c, rs - 1, cs])
        else:
            new_merges.append([r, c, rs, cs])
    sheet["merges"] = new_merges

    new_rh: Dict[str, int] = {}
    for k, v in (sheet.get("rowHeights") or {}).items():
        ri = int(k)
        if ri < del_row:
            new_rh[str(ri)] = v
        elif ri > del_row:
            new_rh[str(ri - 1)] = v
    sheet["rowHeights"] = new_rh
    sheet["rowCount"] = max(10, min_keep)


def insert_col(sheet: Dict[str, Any], at_col: int) -> None:
    cells = sheet.get("cells", {})
    new_cells: Dict[str, Dict[str, Any]] = {}
    for ref, cdata in cells.items():
        rc = parse_cell_ref(ref)
        if not rc:
            continue
        r, c = rc
        nc = c + 1 if c >= at_col else c
        copy_c = copy.deepcopy(cdata)
        if copy_c.get("raw", "").startswith("="):
            copy_c["raw"] = shift_formula_refs(copy_c["raw"], "col", at_col, +1)
        new_cells[format_cell_ref(r, nc)] = copy_c
    sheet["cells"] = new_cells

    new_merges: List[List[int]] = []
    for r, c, rs, cs in sheet.get("merges", []):
        c_end = c + cs - 1
        if c >= at_col:
            new_merges.append([r, c + 1, rs, cs])
        elif c < at_col <= c_end:
            new_merges.append([r, c, rs, cs + 1])
        else:
            new_merges.append([r, c, rs, cs])
    sheet["merges"] = new_merges

    new_cw: Dict[str, int] = {}
    for k, v in (sheet.get("colWidths") or {}).items():
        ci = int(k)
        new_cw[str(ci + 1 if ci >= at_col else ci)] = v
    sheet["colWidths"] = new_cw
    sheet["colCount"] = int(sheet.get("colCount", DEFAULT_COLS)) + 1


def delete_col(sheet: Dict[str, Any], del_col: int) -> None:
    new_count = max(5, int(sheet.get("colCount", DEFAULT_COLS)) - 1)
    cells = sheet.get("cells", {})
    new_cells: Dict[str, Dict[str, Any]] = {}
    for ref, cdata in cells.items():
        rc = parse_cell_ref(ref)
        if not rc:
            continue
        r, c = rc
        if c == del_col:
            continue
        nc = c - 1 if c > del_col else c
        copy_c = copy.deepcopy(cdata)
        if copy_c.get("raw", "").startswith("="):
            copy_c["raw"] = shift_formula_refs(copy_c["raw"], "col", del_col, -1)
        new_cells[format_cell_ref(r, nc)] = copy_c
    sheet["cells"] = new_cells

    new_merges: List[List[int]] = []
    for r, c, rs, cs in sheet.get("merges", []):
        c_end = c + cs - 1
        if c > del_col:
            new_merges.append([r, c - 1, rs, cs])
        elif c <= del_col <= c_end:
            if cs - 1 > 1 or rs > 1:
                if cs > 1:
                    new_merges.append([r, c, rs, cs - 1])
        else:
            new_merges.append([r, c, rs, cs])
    sheet["merges"] = new_merges

    new_cw: Dict[str, int] = {}
    for k, v in (sheet.get("colWidths") or {}).items():
        ci = int(k)
        if ci < del_col:
            new_cw[str(ci)] = v
        elif ci > del_col:
            new_cw[str(ci - 1)] = v
    sheet["colWidths"] = new_cw
    sheet["colCount"] = new_count


# ---------------------------------------------------------------------------
# Formula Engine & Number Formatting
# ---------------------------------------------------------------------------

class FormulaEvalError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _try_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, (bool, dict, list, tuple)):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    s = str(val).strip()
    if not s:
        return None
    # Strip common currency/comma separators cleanly
    cleaned = s.replace(",", "")
    if cleaned.endswith("%"):
        try:
            return float(cleaned[:-1]) / 100.0
        except ValueError:
            return None
    if cleaned[:1] in ("$", "₹", "€", "£"):
        cleaned = cleaned[1:].strip()
    try:
        n = float(cleaned)
        return n if math.isfinite(n) else None
    except ValueError:
        return None


def _coerce_num(val: Any) -> float:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    n = _try_float(val)
    if n is None:
        raise FormulaEvalError("#VALUE!")
    return n


def _is_truthy(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0.0
    s = str(val or "").strip().upper()
    if s in ("", "FALSE", "0", "NO"):
        return False
    return True


def format_display_value(val: Any, num_fmt: str = "auto", decimals: Optional[int] = None) -> str:
    if isinstance(val, dict) and val.get("__sparkline__"):
        vals = val.get("values") or []
        mode = str(val.get("mode") or "line")
        if not vals:
            return f"SPARKLINE({mode}: 0 pts)"
        return f"SPARKLINE({mode}: {len(vals)} pts, {vals[0]:g}..{vals[-1]:g})"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if val is None or val == "":
        return ""
    if isinstance(val, str):
        if val.startswith("#") and val.endswith("!"):
            return val
        if num_fmt == "text":
            return val
        n = _try_float(val)
        if n is None or (num_fmt == "auto" and decimals is None):
            return val
    else:
        n = float(val)

    dec = decimals
    if num_fmt == "text":
        return str(val)
    if num_fmt == "integer":
        return f"{int(round(n)):,}"
    if num_fmt == "percent":
        d = 1 if dec is None else dec
        return f"{n * 100.0:.{d}f}%"
    if num_fmt == "currency_inr":
        d = 2 if dec is None else dec
        sign = "-" if n < 0 else ""
        return f"{sign}₹{abs(n):,.{d}f}"
    if num_fmt == "currency_usd":
        d = 2 if dec is None else dec
        sign = "-" if n < 0 else ""
        return f"{sign}${abs(n):,.{d}f}"
    if num_fmt == "number" or dec is not None:
        d = 2 if dec is None else dec
        return f"{n:,.{d}f}"
    # auto float formatting cleanly strips trailing .0
    if abs(n - round(n)) < 1e-11 and abs(n) < 1e15:
        return str(int(round(n)))
    return f"{n:.10g}"


class _Token:
    def __init__(self, kind: str, value: str):
        self.kind = kind
        self.value = value


def _tokenize_formula(expr: str) -> List[_Token]:
    tokens: List[_Token] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch == '"':
            j = i + 1
            chars: List[str] = []
            while j < n:
                if expr[j] == '"':
                    if j + 1 < n and expr[j + 1] == '"':
                        chars.append('"')
                        j += 2
                        continue
                    break
                chars.append(expr[j])
                j += 1
            tokens.append(_Token("STR", "".join(chars)))
            i = j + 1
            continue
        if ch == "'":
            # Quoted sheet name e.g. 'My Sheet'!A1
            j = i + 1
            while j < n and expr[j] != "'":
                j += 1
            sheet_name = expr[i + 1 : j]
            j += 1
            if j < n and expr[j] == "!":
                j += 1
                k = j
                while k < n and (expr[k].isalnum() or expr[k] in ("$", ":")):
                    k += 1
                ref_part = expr[j:k]
                tokens.append(_Token("SHEETREF", f"{sheet_name}!{ref_part}"))
                i = k
                continue
            tokens.append(_Token("STR", sheet_name))
            i = j
            continue
        if expr[i : i + 2] in ("<=", ">=", "<>", "!="):
            tokens.append(_Token("OP", expr[i : i + 2]))
            i += 2
            continue
        if ch in "+-*/^&=<>":
            tokens.append(_Token("OP", ch))
            i += 1
            continue
        if ch in ("(", ")", ",", ";", ":"):
            tokens.append(_Token(ch, ch))
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and expr[i + 1].isdigit()):
            j = i
            while j < n and (expr[j].isdigit() or expr[j] == "."):
                j += 1
            if j < n and expr[j] in ("e", "E"):
                j += 1
                if j < n and expr[j] in ("+", "-"):
                    j += 1
                while j < n and expr[j].isdigit():
                    j += 1
            tokens.append(_Token("NUM", expr[i:j]))
            i = j
            continue
        if ch.isalpha() or ch in ("$", "_"):
            j = i
            while j < n and (expr[j].isalnum() or expr[j] in ("$", "_")):
                j += 1
            if j < n and expr[j] == "!":
                sheet_name = expr[i:j]
                j += 1
                k = j
                while k < n and (expr[k].isalnum() or expr[k] == "$"):
                    k += 1
                tokens.append(_Token("SHEETREF", f"{sheet_name}!{expr[j:k]}"))
                i = k
                continue
            ident = expr[i:j]
            tokens.append(_Token("IDENT", ident))
            i = j
            continue
        if ch == "#":
            j = i + 1
            while j < n and (expr[j].isalnum() or expr[j] in ("!", "/", "?")):
                j += 1
            tokens.append(_Token("ERR", expr[i:j]))
            i = j
            continue
        raise FormulaEvalError("#VALUE!")
    tokens.append(_Token("EOF", ""))
    return tokens


class _FormulaEvaluator:
    def __init__(self, workbook: Dict[str, Any]):
        self.workbook = workbook
        self.sheet_by_id: Dict[str, Dict[str, Any]] = {sh["id"]: sh for sh in workbook.get("sheets", [])}
        self.sheet_by_name: Dict[str, Dict[str, Any]] = {
            sh["name"].strip().lower(): sh for sh in workbook.get("sheets", [])
        }
        raw_nr = workbook.get("named_ranges")
        if not isinstance(raw_nr, dict):
            raw_nr = workbook.get("namedRanges")
        self.named_ranges: Dict[str, str] = {}
        if isinstance(raw_nr, dict):
            for k, v in raw_nr.items():
                nk = str(k or "").strip().upper()
                nv = str(v or "").strip()
                if nk and nv:
                    self.named_ranges[nk] = nv
        self.cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.visiting: set[Tuple[str, str]] = set()

    def eval_sheet_all(self, sheet_id: str) -> Dict[str, Dict[str, Any]]:
        sh = self.sheet_by_id.get(sheet_id)
        if not sh:
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for ref in list(sh.get("cells", {}).keys()):
            out[ref] = self.eval_cell(sheet_id, ref)
        return out

    def eval_cell(self, sheet_id: str, ref: str) -> Dict[str, Any]:
        key = (sheet_id, ref)
        if key in self.cache:
            return self.cache[key]
        if key in self.visiting:
            return {"raw": "", "value": "#CYCLE!", "display": "#CYCLE!", "numeric": None, "error": "#CYCLE!"}

        sh = self.sheet_by_id.get(sheet_id)
        if not sh:
            return {"raw": "", "value": "#REF!", "display": "#REF!", "numeric": None, "error": "#REF!"}

        cell = sh.get("cells", {}).get(ref, {})
        raw = str(cell.get("raw") or "")
        num_fmt = cell.get("numFmt", "auto")
        dec = cell.get("decimals", None)

        if not raw.startswith("="):
            val: Any = raw
            num = _try_float(raw) if num_fmt != "text" else None
            if num is not None and num_fmt != "text":
                val = num
            elif raw.upper() == "TRUE" and num_fmt != "text":
                val = True
            elif raw.upper() == "FALSE" and num_fmt != "text":
                val = False
            res = {
                "raw": raw,
                "value": val,
                "display": format_display_value(val, num_fmt, dec),
                "numeric": num,
                "error": None,
            }
            self.cache[key] = res
            return res

        self.visiting.add(key)
        try:
            tokens = _tokenize_formula(raw[1:])
            parser = _FormulaParser(tokens, self, sheet_id)
            val = parser.parse()
            if isinstance(val, str) and val.startswith("#") and val.endswith("!"):
                raise FormulaEvalError(val)
            num = _try_float(val)
            res: Dict[str, Any] = {
                "raw": raw,
                "value": val,
                "display": format_display_value(val, num_fmt, dec),
                "numeric": num,
                "error": None,
            }
            if isinstance(val, dict) and val.get("__sparkline__"):
                res["sparkline"] = val
        except FormulaEvalError as err:
            res = {
                "raw": raw,
                "value": err.code,
                "display": err.code,
                "numeric": None,
                "error": err.code,
            }
        except ZeroDivisionError:
            res = {
                "raw": raw,
                "value": "#DIV/0!",
                "display": "#DIV/0!",
                "numeric": None,
                "error": "#DIV/0!",
            }
        except Exception:
            res = {
                "raw": raw,
                "value": "#VALUE!",
                "display": "#VALUE!",
                "numeric": None,
                "error": "#VALUE!",
            }
        finally:
            self.visiting.discard(key)

        self.cache[key] = res
        return res

    def _resolve_range_bounds(
        self, sheet_id: str, start_tok: str, end_tok: Optional[str] = None
    ) -> Tuple[str, int, int, int, int, bool]:
        """Resolve `(sheet_id, start_tok, end_tok)` into `(target_sid, top, left, bottom, right, is_single)`."""
        target_sid = sheet_id
        s1 = start_tok.strip()
        if "!" in s1:
            sname, s1 = s1.split("!", 1)
            sname_clean = sname.strip()
            if len(sname_clean) >= 2 and sname_clean.startswith("'") and sname_clean.endswith("'"):
                sname_clean = sname_clean[1:-1]
            sh = self.sheet_by_name.get(sname_clean.lower())
            if not sh:
                raise FormulaEvalError("#REF!")
            target_sid = sh["id"]
        s2 = end_tok.split("!", 1)[-1].strip() if (end_tok and "!" in end_tok) else (end_tok.strip() if end_tok else None)
        if not s2 and ":" in s1:
            s1, s2 = [p.strip() for p in s1.split(":", 1)]

        p1 = parse_cell_ref(s1)
        if not p1:
            raise FormulaEvalError("#REF!")
        if not s2:
            return target_sid, p1[0], p1[1], p1[0], p1[1], True
        p2 = parse_cell_ref(s2)
        if not p2:
            raise FormulaEvalError("#REF!")
        return (
            target_sid,
            min(p1[0], p2[0]),
            min(p1[1], p2[1]),
            max(p1[0], p2[0]),
            max(p1[1], p2[1]),
            False,
        )

    def _eval_cell_value_or_raise(self, sheet_id: str, ref: str) -> Any:
        ev = self.eval_cell(sheet_id, ref)
        if ev.get("error"):
            raise FormulaEvalError(ev["error"])
        return ev["value"]

    def resolve_range_values(self, sheet_id: str, start_tok: str, end_tok: Optional[str] = None) -> List[Any]:
        target_sid, top, left, bottom, right, is_single = self._resolve_range_bounds(sheet_id, start_tok, end_tok)
        if is_single:
            return [self._eval_cell_value_or_raise(target_sid, format_cell_ref(top, left))]
        cells = self.sheet_by_id[target_sid].get("cells", {})
        vals: List[Any] = []
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                ref = format_cell_ref(r, c)
                vals.append(self._eval_cell_value_or_raise(target_sid, ref) if ref in cells else "")
        return vals

    def resolve_range_matrix(self, sheet_id: str, start_tok: str, end_tok: Optional[str] = None) -> List[List[Any]]:
        target_sid, top, left, bottom, right, is_single = self._resolve_range_bounds(sheet_id, start_tok, end_tok)
        if is_single:
            return [[self._eval_cell_value_or_raise(target_sid, format_cell_ref(top, left))]]
        cells = self.sheet_by_id[target_sid].get("cells", {})
        matrix: List[List[Any]] = []
        for r in range(top, bottom + 1):
            row_vals: List[Any] = []
            for c in range(left, right + 1):
                ref = format_cell_ref(r, c)
                row_vals.append(self._eval_cell_value_or_raise(target_sid, ref) if ref in cells else "")
            matrix.append(row_vals)
        return matrix


class _FormulaParser:
    def __init__(self, tokens: List[_Token], evaluator: _FormulaEvaluator, sheet_id: str):
        self.tokens = tokens
        self.pos = 0
        self.ev = evaluator
        self.sheet_id = sheet_id

    def peek(self, offset: int = 0) -> _Token:
        idx = self.pos + offset
        return self.tokens[idx] if 0 <= idx < len(self.tokens) else self.tokens[-1]

    def consume(self) -> _Token:
        t = self.peek()
        self.pos += 1
        return t

    def parse(self) -> Any:
        if self.peek().kind == "EOF":
            return ""
        val = self._parse_cmp()
        if self.peek().kind != "EOF":
            raise FormulaEvalError("#VALUE!")
        return val

    def _parse_cmp(self) -> Any:
        left = self._parse_concat()
        while self.peek().kind == "OP" and self.peek().value in ("=", "<>", "!=", "<", "<=", ">", ">="):
            op = self.consume().value
            right = self._parse_concat()
            left = self._compare_vals(left, right, op)
        return left

    @staticmethod
    def _compare_vals(left: Any, right: Any, op: str) -> bool:
        ln = _try_float(left)
        rn = _try_float(right)
        a: Any = ln if (ln is not None and rn is not None) else str(left or "").lower()
        b: Any = rn if (ln is not None and rn is not None) else str(right or "").lower()
        if op == "=":
            return a == b
        if op in ("<>", "!="):
            return a != b
        if op == "<":
            return a < b
        if op == "<=":
            return a <= b
        if op == ">":
            return a > b
        if op == ">=":
            return a >= b
        return False

    def _parse_concat(self) -> Any:
        left = self._parse_add()
        while self.peek().kind == "OP" and self.peek().value == "&":
            self.consume()
            right = self._parse_add()
            left = f"{'' if left is None else left}{'' if right is None else right}"
        return left

    def _parse_add(self) -> Any:
        left = self._parse_mul()
        while self.peek().kind == "OP" and self.peek().value in ("+", "-"):
            op = self.consume().value
            right = self._parse_mul()
            a, b = _coerce_num(left), _coerce_num(right)
            left = a + b if op == "+" else a - b
        return left

    def _parse_mul(self) -> Any:
        left = self._parse_power()
        while self.peek().kind == "OP" and self.peek().value in ("*", "/"):
            op = self.consume().value
            right = self._parse_power()
            a, b = _coerce_num(left), _coerce_num(right)
            if op == "*":
                left = a * b
            else:
                if abs(b) < 1e-18:
                    raise FormulaEvalError("#DIV/0!")
                left = a / b
        return left

    def _parse_power(self) -> Any:
        left = self._parse_unary()
        if self.peek().kind == "OP" and self.peek().value == "^":
            self.consume()
            right = self._parse_power()
            return math.pow(_coerce_num(left), _coerce_num(right))
        return left

    def _parse_unary(self) -> Any:
        if self.peek().kind == "OP" and self.peek().value in ("+", "-"):
            op = self.consume().value
            val = self._parse_unary()
            n = _coerce_num(val)
            return -n if op == "-" else n
        return self._parse_primary()

    def _parse_primary(self) -> Any:
        tok = self.peek()
        if tok.kind == "NUM":
            self.consume()
            return float(tok.value)
        if tok.kind == "STR":
            self.consume()
            return tok.value
        if tok.kind == "ERR":
            self.consume()
            raise FormulaEvalError(tok.value)
        if tok.kind == "(":
            self.consume()
            val = self._parse_cmp()
            if self.peek().kind != ")":
                raise FormulaEvalError("#VALUE!")
            self.consume()
            return val
        if tok.kind == "SHEETREF":
            self.consume()
            if self.peek().kind == ":" and self.peek(1).kind in ("IDENT", "SHEETREF"):
                self.consume()
                end_tok = self.consume().value
                vals = self.ev.resolve_range_values(self.sheet_id, tok.value, end_tok)
                return vals[0] if vals else ""
            vals = self.ev.resolve_range_values(self.sheet_id, tok.value, None)
            return vals[0] if vals else ""
        if tok.kind == "IDENT":
            ident = self.consume().value
            up = ident.upper()
            if self.peek().kind == "(":
                return self._parse_function_call(up)
            if up == "TRUE":
                return True
            if up == "FALSE":
                return False
            # Cell ref or range used outside fn
            if parse_cell_ref(ident):
                if self.peek().kind == ":" and self.peek(1).kind == "IDENT":
                    self.consume()
                    end_tok = self.consume().value
                    vals = self.ev.resolve_range_values(self.sheet_id, ident, end_tok)
                    return vals[0] if vals else ""
                vals = self.ev.resolve_range_values(self.sheet_id, ident, None)
                return vals[0] if vals else ""
            if up in self.ev.named_ranges:
                vals = self.ev.resolve_range_values(self.sheet_id, self.ev.named_ranges[up], None)
                return vals[0] if vals else ""
            raise FormulaEvalError("#NAME?")
        raise FormulaEvalError("#VALUE!")

    def _resolve_named_range_token(self, tok: _Token) -> Optional[str]:
        if tok.kind != "IDENT":
            return None
        up = tok.value.upper()
        if up in ("TRUE", "FALSE") or parse_cell_ref(tok.value) is not None:
            return None
        return self.ev.named_ranges.get(up)

    def _collect_arg_flat(self) -> Tuple[List[Any], Optional[Any]]:
        """Parse one function argument: returns (flat_range_items_if_range_else_single, scalar_or_None)."""
        t0 = self.peek()
        if t0.kind in ("IDENT", "SHEETREF") and self.peek(1).kind == ":" and self.peek(2).kind in ("IDENT", "SHEETREF"):
            start_ref = self.consume().value
            self.consume()  # :
            end_ref = self.consume().value
            if self.peek().kind in (",", ";", ")"):
                vals = self.ev.resolve_range_values(self.sheet_id, start_ref, end_ref)
                return vals, None
            raise FormulaEvalError("#VALUE!")
        if t0.kind == "SHEETREF" and ":" in t0.value and self.peek(1).kind in (",", ";", ")"):
            ref = self.consume().value
            vals = self.ev.resolve_range_values(self.sheet_id, ref, None)
            return vals, None
        nr_ref = self._resolve_named_range_token(t0)
        if nr_ref is not None and self.peek(1).kind in (",", ";", ")"):
            self.consume()
            vals = self.ev.resolve_range_values(self.sheet_id, nr_ref, None)
            return vals, None
        val = self._parse_cmp()
        return [val], val

    def _parse_range_matrix_arg(self) -> List[List[Any]]:
        """Parse a cell/sheet range or named range argument into a 2D matrix."""
        t0 = self.peek()
        if t0.kind in ("IDENT", "SHEETREF") and self.peek(1).kind == ":" and self.peek(2).kind in ("IDENT", "SHEETREF"):
            s_ref = self.consume().value
            self.consume()
            e_ref = self.consume().value
            return self.ev.resolve_range_matrix(self.sheet_id, s_ref, e_ref)
        if t0.kind in ("IDENT", "SHEETREF"):
            nr_ref = self._resolve_named_range_token(t0)
            if nr_ref is not None:
                self.consume()
                return self.ev.resolve_range_matrix(self.sheet_id, nr_ref, None)
            s_ref = self.consume().value
            return self.ev.resolve_range_matrix(self.sheet_id, s_ref, None)
        raise FormulaEvalError("#REF!")

    @staticmethod
    def _flatten_1d_matrix(matrix: List[List[Any]]) -> List[Any]:
        """Flatten a 1D vertical or horizontal matrix; raise #VALUE! for empty or 2D ranges."""
        if not matrix:
            raise FormulaEvalError("#VALUE!")
        rows = len(matrix)
        cols = len(matrix[0])
        if rows > 1 and cols > 1:
            raise FormulaEvalError("#VALUE!")
        if rows == 1:
            return list(matrix[0])
        return [r[0] for r in matrix]

    def _parse_raw_args(self) -> List[List[Any]]:
        self.consume()  # (
        args: List[List[Any]] = []
        if self.peek().kind == ")":
            self.consume()
            return args
        while True:
            items, _ = self._collect_arg_flat()
            args.append(items)
            if self.peek().kind in (",", ";"):
                self.consume()
                continue
            if self.peek().kind == ")":
                self.consume()
                break
            raise FormulaEvalError("#VALUE!")
        return args

    def _parse_function_call(self, fn: str) -> Any:
        # Short-circuit IF / IFS / IFERROR safely before evaluating untaken branches
        if fn in ("IF", "IFS", "IFERROR"):
            self.consume()  # (
            if self.peek().kind == ")":
                raise FormulaEvalError("#VALUE!")
            if fn == "IF":
                cond = self._parse_cmp()
                if self.peek().kind not in (",", ";"):
                    raise FormulaEvalError("#VALUE!")
                self.consume()
                # Read remaining raw arg token slices by paren depth
                true_branch = self._skip_or_eval_arg(eval_it=_is_truthy(cond))
                if self.peek().kind in (",", ";"):
                    self.consume()
                    false_branch = self._skip_or_eval_arg(eval_it=not _is_truthy(cond))
                else:
                    false_branch = False
                if self.peek().kind != ")":
                    raise FormulaEvalError("#VALUE!")
                self.consume()
                return true_branch if _is_truthy(cond) else false_branch
            if fn == "IFS":
                matched = False
                result: Any = None
                pair_count = 0
                while True:
                    if matched:
                        self._skip_or_eval_arg(eval_it=False)
                        cond_val: Any = False
                    else:
                        cond_val = self._parse_cmp()
                    if self.peek().kind not in (",", ";"):
                        raise FormulaEvalError("#VALUE!")
                    self.consume()
                    take_this = (not matched) and _is_truthy(cond_val)
                    branch_val = self._skip_or_eval_arg(eval_it=take_this)
                    if take_this:
                        matched = True
                        result = branch_val
                    pair_count += 1
                    if self.peek().kind in (",", ";"):
                        self.consume()
                        if self.peek().kind == ")":
                            raise FormulaEvalError("#VALUE!")
                        continue
                    if self.peek().kind == ")":
                        self.consume()
                        break
                    raise FormulaEvalError("#VALUE!")
                if pair_count < 1:
                    raise FormulaEvalError("#VALUE!")
                if not matched:
                    raise FormulaEvalError("#N/A")
                return result
            else:  # IFERROR(val, fallback)
                try:
                    v = self._parse_cmp()
                    err = isinstance(v, str) and v.startswith("#") and v.endswith("!")
                except FormulaEvalError:
                    v = None
                    err = True
                if self.peek().kind not in (",", ";"):
                    raise FormulaEvalError("#VALUE!")
                self.consume()
                fb = self._skip_or_eval_arg(eval_it=err)
                if self.peek().kind != ")":
                    raise FormulaEvalError("#VALUE!")
                self.consume()
                return fb if err else v

        if fn == "VLOOKUP":
            self.consume()  # (
            lookup_val = self._parse_cmp()
            if self.peek().kind not in (",", ";"):
                raise FormulaEvalError("#VALUE!")
            self.consume()
            matrix = self._parse_range_matrix_arg()
            if self.peek().kind not in (",", ";"):
                raise FormulaEvalError("#VALUE!")
            self.consume()
            col_idx = int(_coerce_num(self._parse_cmp()))
            approx = True
            if self.peek().kind in (",", ";"):
                self.consume()
                approx = _is_truthy(self._parse_cmp())
            if self.peek().kind != ")":
                raise FormulaEvalError("#VALUE!")
            self.consume()
            if not matrix:
                raise FormulaEvalError("#N/A")
            if col_idx < 1 or col_idx > len(matrix[0]):
                raise FormulaEvalError("#REF!")
            l_num = _try_float(lookup_val)
            l_str = ("" if lookup_val is None else str(lookup_val)).strip().lower()
            best_row = None
            for row_vals in matrix:
                first_v = row_vals[0] if row_vals else ""
                f_num = _try_float(first_v)
                if l_num is not None and f_num is not None:
                    if abs(f_num - l_num) < 1e-12:
                        return row_vals[col_idx - 1]
                    if approx and f_num <= l_num:
                        best_row = row_vals
                elif l_num is None and f_num is None:
                    f_str = ("" if first_v is None else str(first_v)).strip().lower()
                    if f_str == "" and approx:
                        continue
                    if f_str == l_str:
                        return row_vals[col_idx - 1]
                    if approx and f_str <= l_str:
                        best_row = row_vals
            if approx and best_row is not None:
                return best_row[col_idx - 1]
            raise FormulaEvalError("#N/A")

        if fn == "XLOOKUP":
            self.consume()  # (
            lookup_val = self._parse_cmp()
            if self.peek().kind not in (",", ";"):
                raise FormulaEvalError("#VALUE!")
            self.consume()
            lookup_vec = self._flatten_1d_matrix(self._parse_range_matrix_arg())
            if self.peek().kind not in (",", ";"):
                raise FormulaEvalError("#VALUE!")
            self.consume()
            return_vec = self._flatten_1d_matrix(self._parse_range_matrix_arg())
            if len(lookup_vec) != len(return_vec):
                raise FormulaEvalError("#VALUE!")

            has_if_not_found = False
            if_not_found: Any = None
            match_mode = 0
            search_mode = 1
            if self.peek().kind in (",", ";"):
                self.consume()
                if self.peek().kind not in (",", ";", ")"):
                    if_not_found = self._parse_cmp()
                    has_if_not_found = True
            if self.peek().kind in (",", ";"):
                self.consume()
                if self.peek().kind not in (",", ";", ")"):
                    match_mode = int(_coerce_num(self._parse_cmp()))
            if self.peek().kind in (",", ";"):
                self.consume()
                if self.peek().kind != ")":
                    search_mode = int(_coerce_num(self._parse_cmp()))
            if self.peek().kind != ")":
                raise FormulaEvalError("#VALUE!")
            self.consume()

            if match_mode not in (0, -1, 1, 2) or search_mode not in (1, -1):
                raise FormulaEvalError("#VALUE!")

            matched_idx = _xlookup_find_index(lookup_val, lookup_vec, match_mode, search_mode)
            if matched_idx is not None:
                return return_vec[matched_idx]
            if has_if_not_found:
                return if_not_found
            raise FormulaEvalError("#N/A")

        args = self._parse_raw_args()
        flat: List[Any] = [x for sub in args for x in sub]

        def nums_only() -> List[float]:
            out: List[float] = []
            for x in flat:
                if isinstance(x, (int, float)) and not isinstance(x, bool):
                    out.append(float(x))
            return out

        if fn == "SUM":
            return sum(nums_only())
        if fn == "SPARKLINE":
            if not args:
                raise FormulaEvalError("#VALUE!")
            mode = "line"
            series_args = args
            if (
                len(args) >= 2
                and len(args[-1]) == 1
                and isinstance(args[-1][0], str)
                and args[-1][0].strip().lower() in ("line", "bar")
            ):
                mode = args[-1][0].strip().lower()
                series_args = args[:-1]
            series_vals: List[float] = []
            for sub in series_args:
                for x in sub:
                    if isinstance(x, (int, float)) and not isinstance(x, bool):
                        series_vals.append(float(x))
                    elif isinstance(x, str):
                        n = _try_float(x)
                        if n is not None:
                            series_vals.append(n)
            return {"__sparkline__": True, "values": series_vals, "mode": mode}
        if fn in ("AVERAGE", "AVG"):
            ns = nums_only()
            if not ns:
                raise FormulaEvalError("#DIV/0!")
            return sum(ns) / len(ns)
        if fn == "COUNT":
            return float(len(nums_only()))
        if fn == "COUNTA":
            return float(sum(1 for x in flat if x is not None and str(x) != ""))
        if fn == "COUNTBLANK":
            return float(sum(1 for x in flat if x is None or str(x) == ""))
        if fn == "MIN":
            ns = nums_only()
            return min(ns) if ns else 0.0
        if fn == "MAX":
            ns = nums_only()
            return max(ns) if ns else 0.0
        if fn == "MEDIAN":
            ns = nums_only()
            if not ns:
                raise FormulaEvalError("#NUM!")
            return float(statistics.median(ns))
        if fn == "PRODUCT":
            ns = nums_only()
            return math.prod(ns) if ns else 0.0
        if fn == "COUNTIF":
            if len(args) < 2:
                raise FormulaEvalError("#VALUE!")
            crit = args[1][0]
            return float(sum(1 for v in args[0] if _matches_criterion(v, crit)))
        if fn == "SUMIF":
            if len(args) < 2:
                raise FormulaEvalError("#VALUE!")
            crit = args[1][0]
            sum_range = args[2] if len(args) >= 3 else args[0]
            total = 0.0
            for idx, v in enumerate(args[0]):
                if _matches_criterion(v, crit) and idx < len(sum_range):
                    n = _try_float(sum_range[idx])
                    if n is not None:
                        total += n
            return total
        if fn == "AVERAGEIF":
            if len(args) < 2:
                raise FormulaEvalError("#VALUE!")
            crit = args[1][0]
            avg_range = args[2] if len(args) >= 3 else args[0]
            matched: List[float] = []
            for idx, v in enumerate(args[0]):
                if _matches_criterion(v, crit) and idx < len(avg_range):
                    n = _try_float(avg_range[idx])
                    if n is not None:
                        matched.append(n)
            if not matched:
                raise FormulaEvalError("#DIV/0!")
            return sum(matched) / len(matched)
        if fn == "ABS":
            return abs(_coerce_num(flat[0]))
        if fn == "ROUND":
            val = _coerce_num(args[0][0])
            digits = int(_coerce_num(args[1][0])) if len(args) > 1 else 0
            return round(val, digits)
        if fn == "ROUNDUP":
            val = _coerce_num(args[0][0])
            digits = int(_coerce_num(args[1][0])) if len(args) > 1 else 0
            factor = 10.0 ** digits
            return (math.ceil(val * factor) / factor) if val >= 0 else -(math.ceil(-val * factor) / factor)
        if fn == "ROUNDDOWN":
            val = _coerce_num(args[0][0])
            digits = int(_coerce_num(args[1][0])) if len(args) > 1 else 0
            factor = 10.0 ** digits
            return math.trunc(val * factor) / factor
        if fn == "INT":
            return float(math.floor(_coerce_num(args[0][0])))
        if fn == "MOD":
            d = _coerce_num(args[1][0])
            if abs(d) < 1e-18:
                raise FormulaEvalError("#DIV/0!")
            return _coerce_num(args[0][0]) % d
        if fn == "SQRT":
            n = _coerce_num(args[0][0])
            if n < 0:
                raise FormulaEvalError("#NUM!")
            return math.sqrt(n)
        if fn == "POWER":
            return math.pow(_coerce_num(args[0][0]), _coerce_num(args[1][0]))
        if fn == "PI":
            return math.pi
        if fn == "AND":
            return all(_is_truthy(x) for x in flat if x != "")
        if fn == "OR":
            return any(_is_truthy(x) for x in flat if x != "")
        if fn == "NOT":
            return not _is_truthy(flat[0])
        if fn == "ISBLANK":
            return args[0][0] is None or str(args[0][0]) == ""
        if fn == "ISNUMBER":
            return isinstance(args[0][0], (int, float)) and not isinstance(args[0][0], bool)
        if fn in ("CONCAT", "CONCATENATE"):
            return "".join("" if x is None else str(format_display_value(x) if isinstance(x, (bool, float)) else x) for x in flat)
        if fn == "TEXTJOIN":
            if len(args) < 3 or not args[0] or not args[1]:
                raise FormulaEvalError("#VALUE!")
            raw_delim = args[0][0]
            delim = "" if raw_delim is None else str(format_display_value(raw_delim) if isinstance(raw_delim, (bool, float)) else raw_delim)
            ignore_empty = _is_truthy(args[1][0])
            items = [x for sub in args[2:] for x in sub]
            strs = [str(format_display_value(x) if isinstance(x, (bool, float)) else ("" if x is None else x)) for x in items]
            if ignore_empty:
                strs = [s for s in strs if s != ""]
            return delim.join(strs)
        if fn == "LEN":
            return float(len(str(args[0][0] or "")))
        if fn == "LOWER":
            return str(args[0][0] or "").lower()
        if fn == "UPPER":
            return str(args[0][0] or "").upper()
        if fn == "PROPER":
            return str(args[0][0] or "").title()
        if fn == "TRIM":
            return " ".join(str(args[0][0] or "").split())
        if fn == "LEFT":
            cnt = int(_coerce_num(args[1][0])) if len(args) > 1 else 1
            return str(args[0][0] or "")[: max(0, cnt)]
        if fn == "RIGHT":
            cnt = int(_coerce_num(args[1][0])) if len(args) > 1 else 1
            s = str(args[0][0] or "")
            return s[len(s) - max(0, cnt) :]
        if fn == "MID":
            s = str(args[0][0] or "")
            start = max(1, int(_coerce_num(args[1][0])))
            cnt = max(0, int(_coerce_num(args[2][0])))
            return s[start - 1 : start - 1 + cnt]
        if fn == "TODAY":
            return datetime.date.today().isoformat()
        if fn == "NOW":
            return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        if fn == "YEAR":
            return float(_parse_date(args[0][0]).year)
        if fn == "MONTH":
            return float(_parse_date(args[0][0]).month)
        if fn == "DAY":
            return float(_parse_date(args[0][0]).day)

        raise FormulaEvalError("#NAME?")

    def _skip_or_eval_arg(self, eval_it: bool) -> Any:
        if eval_it:
            return self._parse_cmp()
        depth = 0
        while True:
            t = self.peek()
            if t.kind == "EOF":
                raise FormulaEvalError("#VALUE!")
            if t.kind == "(":
                depth += 1
            elif t.kind == ")":
                if depth == 0:
                    return None
                depth -= 1
            elif t.kind in (",", ";") and depth == 0:
                return None
            self.consume()


def _wildcard_match(val: Any, pattern: Any) -> bool:
    """Case-insensitive Excel wildcard match supporting `*`, `?`, and `~*`/`~?`/`~~`."""
    vs = "" if val is None else str(format_display_value(val) if isinstance(val, (bool, float)) else val)
    ps = "" if pattern is None else str(format_display_value(pattern) if isinstance(pattern, (bool, float)) else pattern)
    regex_parts: List[str] = ["^"]
    i = 0
    while i < len(ps):
        ch = ps[i]
        if ch == "~" and i + 1 < len(ps) and ps[i + 1] in ("*", "?", "~"):
            regex_parts.append(re.escape(ps[i + 1]))
            i += 2
            continue
        if ch == "*":
            regex_parts.append(".*")
        elif ch == "?":
            regex_parts.append(".")
        else:
            regex_parts.append(re.escape(ch))
        i += 1
    regex_parts.append("$")
    return re.match("".join(regex_parts), vs, re.IGNORECASE | re.DOTALL) is not None


def _xlookup_find_index(
    lookup_val: Any,
    lookup_vec: List[Any],
    match_mode: int = 0,
    search_mode: int = 1,
) -> Optional[int]:
    """Return matched index in `lookup_vec` for `XLOOKUP`, or None if no match."""
    indices = range(len(lookup_vec)) if search_mode == 1 else range(len(lookup_vec) - 1, -1, -1)
    l_num = _try_float(lookup_val)
    l_str = ("" if lookup_val is None else str(lookup_val)).strip().lower()

    if match_mode == 2:
        for i in indices:
            if _wildcard_match(lookup_vec[i], lookup_val):
                return i
        return None

    # Exact match pass (for match_mode 0, -1, 1)
    for i in indices:
        cand = lookup_vec[i]
        c_num = _try_float(cand)
        if l_num is not None and c_num is not None:
            if abs(c_num - l_num) < 1e-12:
                return i
        elif isinstance(lookup_val, bool) and isinstance(cand, bool):
            if cand == lookup_val:
                return i
        elif l_num is None and c_num is None and not isinstance(lookup_val, bool) and not isinstance(cand, bool):
            c_str = ("" if cand is None else str(cand)).strip().lower()
            if c_str == l_str:
                return i

    if match_mode == 0:
        return None

    # Approximate match pass: -1 (next smaller) or 1 (next larger)
    best_idx: Optional[int] = None
    best_val: Any = None
    for i in indices:
        cand = lookup_vec[i]
        if cand is None or cand == "":
            continue
        c_num = _try_float(cand)
        if l_num is not None:
            if c_num is None:
                continue
            if match_mode == -1 and c_num < l_num:
                if best_idx is None or c_num > best_val:
                    best_idx, best_val = i, c_num
            elif match_mode == 1 and c_num > l_num:
                if best_idx is None or c_num < best_val:
                    best_idx, best_val = i, c_num
        else:
            if c_num is not None:
                continue
            c_str = str(cand).strip().lower()
            if match_mode == -1 and c_str < l_str:
                if best_idx is None or c_str > best_val:
                    best_idx, best_val = i, c_str
            elif match_mode == 1 and c_str > l_str:
                if best_idx is None or c_str < best_val:
                    best_idx, best_val = i, c_str
    return best_idx


def _parse_date(val: Any) -> datetime.date:
    s = str(val or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return datetime.datetime.strptime(s[:10], fmt).date()
        except ValueError:
            pass
    try:
        return datetime.date.fromisoformat(s[:10])
    except ValueError:
        raise FormulaEvalError("#VALUE!")


def _matches_criterion(val: Any, crit: Any) -> bool:
    cs = str(crit or "").strip()
    for op in ("<=", ">=", "<>", "!=", "<", ">", "="):
        if cs.startswith(op):
            target = cs[len(op) :].strip()
            ln, rn = _try_float(val), _try_float(target)
            a: Any = ln if (ln is not None and rn is not None) else str(val or "").lower()
            b: Any = rn if (ln is not None and rn is not None) else target.lower()
            if op == "=":
                return a == b
            if op in ("<>", "!="):
                return a != b
            if op == "<":
                return a < b
            if op == "<=":
                return a <= b
            if op == ">":
                return a > b
            if op == ">=":
                return a >= b
    vn, cn = _try_float(val), _try_float(cs)
    if vn is not None and cn is not None:
        return abs(vn - cn) < 1e-12
    vs = str(val or "")
    if "*" in cs or "?" in cs:
        return fnmatch.fnmatch(vs.lower(), cs.lower())
    return vs.strip().lower() == cs.lower()


def evaluate_sheet(workbook: Dict[str, Any], sheet_id: str) -> Dict[str, Dict[str, Any]]:
    ev = _FormulaEvaluator(workbook)
    return ev.eval_sheet_all(sheet_id)


def compute_selection_stats(
    evaluated_map: Dict[str, Dict[str, Any]], selected_refs: List[str]
) -> Dict[str, Any]:
    count_non_empty = 0
    nums: List[float] = []
    for ref in selected_refs:
        ev = evaluated_map.get(ref)
        if not ev:
            continue
        disp = ev.get("display", "")
        if disp != "":
            count_non_empty += 1
        num = ev.get("numeric")
        if num is not None:
            nums.append(float(num))
    return {
        "selectedCells": len(selected_refs),
        "nonEmptyCount": count_non_empty,
        "numericCount": len(nums),
        "sum": sum(nums) if nums else 0.0,
        "avg": (sum(nums) / len(nums)) if nums else 0.0,
        "min": min(nums) if nums else 0.0,
        "max": max(nums) if nums else 0.0,
    }


# ---------------------------------------------------------------------------
# Sort, Find, TSV Clipboard
# ---------------------------------------------------------------------------

def sort_sheet_rows(
    sheet: Dict[str, Any],
    top: int,
    left: int,
    bottom: int,
    right: int,
    sort_col: int,
    ascending: bool = True,
    evaluated_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> None:
    """Sort rows in [top..bottom] across [left..right] by sort_col cleanly."""
    if bottom <= top:
        return
    unmerge_overlapping(sheet, top, left, bottom, right)
    cells = sheet.setdefault("cells", {})

    def _sort_key(row_idx: int) -> Tuple[int, Any]:
        ref = format_cell_ref(row_idx, sort_col)
        ev = (evaluated_map or {}).get(ref)
        raw = str(cells.get(ref, {}).get("raw") or "")
        disp = ev.get("display") if ev else raw
        num = ev.get("numeric") if ev else _try_float(raw)
        if disp == "" and raw == "":
            return (2 if ascending else -1, "")
        if num is not None:
            return (0, float(num))
        return (1, str(disp).lower())

    row_indices = list(range(top, bottom + 1))
    ordered = sorted(row_indices, key=_sort_key, reverse=not ascending)
    if ordered == row_indices:
        return

    snapshot: List[Dict[int, Dict[str, Any]]] = []
    for r in row_indices:
        row_map: Dict[int, Dict[str, Any]] = {}
        for c in range(left, right + 1):
            ref = format_cell_ref(r, c)
            if ref in cells:
                row_map[c] = copy.deepcopy(cells[ref])
        snapshot.append(row_map)

    idx_pos = {old_r: i for i, old_r in enumerate(row_indices)}
    for dest_offset, old_r in enumerate(ordered):
        dest_r = top + dest_offset
        src_map = snapshot[idx_pos[old_r]]
        for c in range(left, right + 1):
            dest_ref = format_cell_ref(dest_r, c)
            if c in src_map:
                cells[dest_ref] = src_map[c]
            elif dest_ref in cells:
                del cells[dest_ref]


def find_matching_cells(
    sheet: Dict[str, Any],
    evaluated_map: Dict[str, Dict[str, Any]],
    query: str,
    match_case: bool = False,
) -> List[Tuple[int, int]]:
    q = (query or "").strip()
    if not q:
        return []
    q_cmp = q if match_case else q.lower()
    hits: List[Tuple[int, int]] = []
    for ref, cdata in sheet.get("cells", {}).items():
        rc = parse_cell_ref(ref)
        if not rc:
            continue
        raw = str(cdata.get("raw") or "")
        disp = str(evaluated_map.get(ref, {}).get("display") or "")
        hay_raw = raw if match_case else raw.lower()
        hay_disp = disp if match_case else disp.lower()
        if q_cmp in hay_raw or q_cmp in hay_disp:
            hits.append(rc)
    hits.sort()
    return hits


def range_to_tsv(
    sheet: Dict[str, Any],
    evaluated_map: Dict[str, Dict[str, Any]],
    top: int,
    left: int,
    bottom: int,
    right: int,
) -> str:
    rows_out: List[str] = []
    for r in range(top, bottom + 1):
        cols_out: List[str] = []
        for c in range(left, right + 1):
            ref = format_cell_ref(r, c)
            ev = evaluated_map.get(ref)
            val = ev.get("display", "") if ev else str(sheet.get("cells", {}).get(ref, {}).get("raw") or "")
            cols_out.append(str(val).replace("\t", " ").replace("\r\n", " ").replace("\n", " "))
        rows_out.append("\t".join(cols_out))
    return "\n".join(rows_out)


def parse_tsv_text(text: str) -> List[List[str]]:
    if not text:
        return []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    return [line.split("\t") for line in lines]


# ---------------------------------------------------------------------------
# SQLite WAL Workbook Persistence
# ---------------------------------------------------------------------------

def _ensure_table(db: Any) -> None:
    if db is None:
        return
    with db._lock:
        conn = db.get_connection()
        with conn:
            conn.execute("""
            CREATE TABLE IF NOT EXISTS spreadsheets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_spreadsheets_updated ON spreadsheets(updated_at DESC);")


def list_workbooks_from_db(db: Any) -> List[Dict[str, str]]:
    if db is None:
        return []
    _ensure_table(db)
    with db._lock:
        conn = db.get_connection()
        cur = conn.execute("SELECT id, name, created_at, updated_at FROM spreadsheets ORDER BY updated_at DESC;")
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "createdAt": r["created_at"],
                "updatedAt": r["updated_at"],
            }
            for r in cur.fetchall()
        ]


def save_workbook_to_db(db: Any, workbook: Dict[str, Any], set_active: bool = True) -> None:
    if db is None or not workbook:
        return
    _ensure_table(db)
    wb = normalize_workbook(workbook)
    wb["updatedAt"] = now_iso()
    payload = json.dumps(wb, ensure_ascii=False)
    with db._lock:
        conn = db.get_connection()
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO spreadsheets (id, name, data_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?);
                """,
                (wb["id"], wb["name"], payload, wb["createdAt"], wb["updatedAt"]),
            )
    if set_active:
        db.set_setting(SETTING_KEY_ACTIVE_WORKBOOK, wb["id"])


def load_workbook_from_db(db: Any, wb_id: Optional[str] = None, set_active: bool = True) -> Dict[str, Any]:
    if db is None:
        return create_starter_workbook()
    _ensure_table(db)
    target_id = wb_id or (db.get_setting(SETTING_KEY_ACTIVE_WORKBOOK, "") or "").strip()
    with db._lock:
        conn = db.get_connection()
        row = None
        if target_id:
            row = conn.execute("SELECT data_json FROM spreadsheets WHERE id = ?;", (target_id,)).fetchone()
        if row is None:
            row = conn.execute("SELECT id, data_json FROM spreadsheets ORDER BY updated_at DESC LIMIT 1;").fetchone()
    if row is not None:
        try:
            wb = normalize_workbook(json.loads(row["data_json"]))
            if set_active:
                db.set_setting(SETTING_KEY_ACTIVE_WORKBOOK, wb["id"])
            return wb
        except Exception:
            pass
    wb = create_starter_workbook()
    save_workbook_to_db(db, wb, set_active=set_active)
    return wb


def delete_workbook_from_db(db: Any, wb_id: str) -> Dict[str, Any]:
    if db is None:
        return create_starter_workbook()
    _ensure_table(db)
    with db._lock:
        conn = db.get_connection()
        with conn:
            conn.execute("DELETE FROM spreadsheets WHERE id = ?;", (wb_id,))
    return load_workbook_from_db(db, None)


def duplicate_workbook_in_db(db: Any, wb: Dict[str, Any]) -> Dict[str, Any]:
    dup = copy.deepcopy(normalize_workbook(wb))
    dup["id"] = uid()
    ts = now_iso()
    dup["createdAt"] = ts
    dup["updatedAt"] = ts
    dup["name"] = f"{dup['name']} (Copy)"
    save_workbook_to_db(db, dup, set_active=True)
    return dup


# ---------------------------------------------------------------------------
# Import / Export: .xlsx (openpyxl), .csv / .tsv, .json, .html
# ---------------------------------------------------------------------------

def _xlsx_color_hex(color_obj: Any) -> str:
    if color_obj is None:
        return ""
    if getattr(color_obj, "type", None) == "rgb" and getattr(color_obj, "rgb", None):
        return clean_hex_color(color_obj.rgb)
    return ""


def import_xlsx_to_workbook(file_path: str) -> Dict[str, Any]:
    import openpyxl

    wb_xl = openpyxl.load_workbook(file_path, data_only=False)
    ts = now_iso()
    sheets: List[Dict[str, Any]] = []
    for ws in wb_xl.worksheets:
        max_r = max(DEFAULT_ROWS, ws.max_row or DEFAULT_ROWS)
        max_c = max(DEFAULT_COLS, ws.max_column or DEFAULT_COLS)
        sh = create_empty_sheet(ws.title, rows=max_r, cols=max_c)

        for r in range(1, (ws.max_row or 0) + 1):
            for c in range(1, (ws.max_column or 0) + 1):
                cell = ws.cell(row=r, column=c)
                cdict: Dict[str, Any] = {}
                if cell.value is not None:
                    if isinstance(cell.value, datetime.datetime):
                        cdict["raw"] = cell.value.strftime("%Y-%m-%d %H:%M")
                    elif isinstance(cell.value, datetime.date):
                        cdict["raw"] = cell.value.isoformat()
                    else:
                        cdict["raw"] = str(cell.value)

                if cell.font:
                    if cell.font.bold:
                        cdict["bold"] = True
                    if cell.font.italic:
                        cdict["italic"] = True
                    if cell.font.underline:
                        cdict["underline"] = True
                    if cell.font.strike:
                        cdict["strike"] = True
                    if cell.font.name:
                        cdict["fontFamily"] = str(cell.font.name)
                    if cell.font.size:
                        cdict["fontSize"] = int(round(cell.font.size))
                    fg = _xlsx_color_hex(cell.font.color)
                    if fg:
                        cdict["fg"] = fg

                if cell.fill and getattr(cell.fill, "fill_type", None) == "solid":
                    bg = _xlsx_color_hex(cell.fill.fgColor)
                    if bg:
                        cdict["bg"] = bg

                if cell.alignment:
                    if cell.alignment.horizontal in ("left", "center", "right"):
                        cdict["hAlign"] = cell.alignment.horizontal
                    if cell.alignment.vertical in ("top", "center", "bottom"):
                        cdict["vAlign"] = "middle" if cell.alignment.vertical == "center" else cell.alignment.vertical
                    if cell.alignment.wrap_text:
                        cdict["wrap"] = True

                if cell.border:
                    bcol = ""
                    for side_name, key in (("top", "borderTop"), ("bottom", "borderBottom"), ("left", "borderLeft"), ("right", "borderRight")):
                        side = getattr(cell.border, side_name, None)
                        if side and side.style:
                            cdict[key] = str(side.style)
                            if not bcol:
                                bcol = _xlsx_color_hex(side.color)
                    if bcol:
                        cdict["borderColor"] = bcol

                nc = normalize_cell(cdict)
                if nc:
                    sh["cells"][format_cell_ref(r - 1, c - 1)] = nc

        for rng in ws.merged_cells.ranges:
            r0, c0 = rng.min_row - 1, rng.min_col - 1
            rs = rng.max_row - rng.min_row + 1
            cs = rng.max_col - rng.min_col + 1
            if rs > 1 or cs > 1:
                sh["merges"].append([r0, c0, rs, cs])

        for col_letter, dim in ws.column_dimensions.items():
            if dim.width:
                try:
                    ci = col_label_to_index(col_letter)
                    sh["colWidths"][str(ci)] = max(36, min(900, int(round(dim.width * 8.2))))
                except ValueError:
                    pass

        for ri, dim in ws.row_dimensions.items():
            if dim.height:
                sh["rowHeights"][str(ri - 1)] = max(18, min(400, int(round(dim.height * 1.35))))

        if ws.freeze_panes:
            rc = parse_cell_ref(str(ws.freeze_panes))
            if rc:
                sh["freezeRows"], sh["freezeCols"] = rc[0], rc[1]

        sheets.append(sh)

    base_name = os.path.splitext(os.path.basename(file_path))[0] or "Imported Workbook"
    return normalize_workbook({
        "id": uid(),
        "name": base_name,
        "createdAt": ts,
        "updatedAt": ts,
        "activeSheetId": sheets[0]["id"] if sheets else "",
        "sheets": sheets,
    })


def export_workbook_to_xlsx(workbook: Dict[str, Any], file_path: str) -> None:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = normalize_workbook(workbook)
    xl = openpyxl.Workbook()
    xl.remove(xl.active)

    for sh in wb["sheets"]:
        ws = xl.create_sheet(title=sh["name"][:31] or "Sheet")
        ev_map = evaluate_sheet(wb, sh["id"])

        for ref, cdata in sh.get("cells", {}).items():
            rc = parse_cell_ref(ref)
            if not rc:
                continue
            r, c = rc
            cell = ws.cell(row=r + 1, column=c + 1)
            raw = str(cdata.get("raw") or "")
            if raw.startswith("="):
                cell.value = raw
            elif raw != "":
                n = _try_float(raw) if cdata.get("numFmt", "auto") != "text" else None
                cell.value = n if n is not None else raw

            fg = clean_hex_color(cdata.get("fg"))
            cell.font = Font(
                name=cdata.get("fontFamily", "Segoe UI"),
                size=int(cdata.get("fontSize") or 10),
                bold=bool(cdata.get("bold", False)),
                italic=bool(cdata.get("italic", False)),
                underline="single" if cdata.get("underline", False) else None,
                strike=bool(cdata.get("strike", False)),
                color=("FF" + fg[1:]) if fg else None,
            )

            bg = clean_hex_color(cdata.get("bg"))
            if bg:
                cell.fill = PatternFill(start_color="FF" + bg[1:], end_color="FF" + bg[1:], fill_type="solid")

            ha = cdata.get("hAlign", "auto")
            va = cdata.get("vAlign", "middle")
            cell.alignment = Alignment(
                horizontal=ha if ha in ("left", "center", "right") else "general",
                vertical="center" if va == "middle" else (va if va in ("top", "bottom") else "center"),
                wrap_text=bool(cdata.get("wrap", False)),
            )

            bcol = clean_hex_color(cdata.get("borderColor") or "#444444") or "#444444"
            sides = {}
            for sk, ck in (("top", "borderTop"), ("bottom", "borderBottom"), ("left", "borderLeft"), ("right", "borderRight")):
                st = cdata.get(ck)
                if st:
                    sides[sk] = Side(style=st if st in ("thin", "medium", "thick", "dashed", "dotted", "double") else "thin", color="FF" + bcol[1:])
            if sides:
                cell.border = Border(**sides)

        for r0, c0, rs, cs in sh.get("merges", []):
            ws.merge_cells(start_row=r0 + 1, start_column=c0 + 1, end_row=r0 + rs, end_column=c0 + cs)

        for ci_str, px in (sh.get("colWidths") or {}).items():
            ws.column_dimensions[col_index_to_label(int(ci_str))].width = round(int(px) / 8.2, 2)
        for ri_str, px in (sh.get("rowHeights") or {}).items():
            ws.row_dimensions[int(ri_str) + 1].height = round(int(px) / 1.35, 2)

        fr, fc = int(sh.get("freezeRows") or 0), int(sh.get("freezeCols") or 0)
        if fr > 0 or fc > 0:
            ws.freeze_panes = format_cell_ref(fr, fc)

        ws.views.sheetView[0].showGridLines = bool(sh.get("showGridlines", True))

    xl.save(file_path)


def export_sheet_to_csv(
    sheet: Dict[str, Any], evaluated_map: Dict[str, Dict[str, Any]], file_path: str, delimiter: str = ","
) -> None:
    max_r, max_c = 0, 0
    for ref in sheet.get("cells", {}):
        rc = parse_cell_ref(ref)
        if rc:
            max_r = max(max_r, rc[0])
            max_c = max(max_c, rc[1])
    with open(file_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=delimiter)
        for r in range(max_r + 1):
            row_vals: List[str] = []
            for c in range(max_c + 1):
                ref = format_cell_ref(r, c)
                ev = evaluated_map.get(ref)
                row_vals.append(str(ev.get("display", "") if ev else sheet.get("cells", {}).get(ref, {}).get("raw", "")))
            writer.writerow(row_vals)


def import_csv_to_workbook(file_path: str, delimiter: Optional[str] = None) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        if delimiter is None:
            delimiter = "\t" if (file_path.lower().endswith(".tsv") or sample.count("\t") > sample.count(",")) else ","
        rows = list(csv.reader(f, delimiter=delimiter))

    max_r = max(DEFAULT_ROWS, len(rows) + 5)
    max_c = max(DEFAULT_COLS, max((len(r) for r in rows), default=0) + 2)
    sh = create_empty_sheet("Sheet1", rows=max_r, cols=max_c)
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            if val != "":
                sh["cells"][format_cell_ref(r_idx, c_idx)] = {"raw": val}

    ts = now_iso()
    base = os.path.splitext(os.path.basename(file_path))[0] or "Imported CSV"
    return {
        "schemaVersion": HYPER_SHEET_SCHEMA_VERSION,
        "id": uid(),
        "name": base,
        "createdAt": ts,
        "updatedAt": ts,
        "activeSheetId": sh["id"],
        "sheets": [sh],
        "named_ranges": {},
    }


def export_workbook_to_json(workbook: Dict[str, Any]) -> str:
    return json.dumps(normalize_workbook(workbook), indent=2, ensure_ascii=False)


def import_json_to_workbook(raw_json: str) -> Dict[str, Any]:
    parsed = json.loads(raw_json)
    return normalize_workbook(parsed)


def render_sheet_to_html(
    workbook: Dict[str, Any],
    sheet_id: str,
    evaluated_map: Dict[str, Dict[str, Any]],
    title: Optional[str] = None,
) -> str:
    """Render sheet with colors, borders, alignments, and cell merges to clean HTML for Export/PDF."""
    sh = next((s for s in workbook["sheets"] if s["id"] == sheet_id), active_sheet(workbook))
    cells = sh.get("cells", {})
    merges = sh.get("merges", [])

    max_r, max_c = 1, 1
    for ref in cells:
        rc = parse_cell_ref(ref)
        if rc:
            max_r = max(max_r, rc[0] + 1)
            max_c = max(max_c, rc[1] + 1)
    for r0, c0, rs, cs in merges:
        max_r = max(max_r, r0 + rs)
        max_c = max(max_c, c0 + cs)

    merge_anchor: Dict[Tuple[int, int], Tuple[int, int]] = {}
    covered: set[Tuple[int, int]] = set()
    for r0, c0, rs, cs in merges:
        merge_anchor[(r0, c0)] = (rs, cs)
        for rr in range(r0, r0 + rs):
            for cc in range(c0, c0 + cs):
                if (rr, cc) != (r0, c0):
                    covered.add((rr, cc))

    body_rows: List[str] = []
    for r in range(max_r):
        tds: List[str] = []
        for c in range(max_c):
            if (r, c) in covered:
                continue
            ref = format_cell_ref(r, c)
            cdata = cells.get(ref, {})
            disp = evaluated_map.get(ref, {}).get("display", str(cdata.get("raw") or ""))
            styles: List[str] = ["padding:5px 8px;"]
            if cdata.get("bold"):
                styles.append("font-weight:700;")
            if cdata.get("italic"):
                styles.append("font-style:italic;")
            decos = []
            if cdata.get("underline"):
                decos.append("underline")
            if cdata.get("strike"):
                decos.append("line-through")
            if decos:
                styles.append(f"text-decoration:{' '.join(decos)};")
            if cdata.get("fontFamily"):
                styles.append(f"font-family:'{html.escape(cdata['fontFamily'])}',sans-serif;")
            if cdata.get("fontSize"):
                styles.append(f"font-size:{int(cdata['fontSize'])}pt;")
            bg = clean_hex_color(cdata.get("bg"))
            fg = clean_hex_color(cdata.get("fg"))
            if bg:
                styles.append(f"background:{bg};")
                if not fg:
                    fg = "#111111"
            if fg:
                styles.append(f"color:{fg};")
            ha = cdata.get("hAlign", "auto")
            if ha in ("left", "center", "right"):
                styles.append(f"text-align:{ha};")
            va = cdata.get("vAlign", "middle")
            styles.append(f"vertical-align:{va};")
            bcol = clean_hex_color(cdata.get("borderColor") or "#888888") or "#888888"
            for prop, ck in (("border-top", "borderTop"), ("border-bottom", "borderBottom"), ("border-left", "borderLeft"), ("border-right", "borderRight")):
                if cdata.get(ck):
                    w = "2px" if cdata[ck] in ("medium", "thick") else "1px"
                    styles.append(f"{prop}:{w} solid {bcol};")

            span_attr = ""
            if (r, c) in merge_anchor:
                rs, cs = merge_anchor[(r, c)]
                if rs > 1:
                    span_attr += f' rowspan="{rs}"'
                if cs > 1:
                    span_attr += f' colspan="{cs}"'
            tds.append(f'<td{span_attr} style="{"".join(styles)}">{html.escape(disp)}</td>')
        body_rows.append("<tr>" + "".join(tds) + "</tr>")

    doc_title = html.escape(title or f"{workbook['name']} — {sh['name']}")
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{doc_title}</title>"
        "<style>"
        "body{font-family:'Segoe UI',sans-serif;margin:20px;color:#111;background:#fff;}"
        "h2{margin:0 0 12px;font-size:16px;}"
        "table{border-collapse:collapse;font-size:10pt;}"
        "td{border:1px solid #d9d9d9;min-width:50px;}"
        "</style></head><body>"
        f"<h2>{doc_title}</h2><table>{''.join(body_rows)}</table></body></html>"
    )


# ---------------------------------------------------------------------------
# v2.4.0 Enhancements: Auto-Fill, Conditional Formatting, Validation & Charts
# ---------------------------------------------------------------------------


def compute_autofill_values(
    source_cells: List[Dict[str, Any]],
    count: int,
    axis: str = "row",
) -> List[str]:
    """Generate `count` smart autofill cell raw strings from 1+ contiguous source seed cells."""
    if count <= 0 or not source_cells:
        return []

    raws = [str((c or {}).get("raw") or "") for c in source_cells]
    last_raw = raws[-1]

    # 1. Formulas shift dynamically respecting $ absolute anchors
    if any(r.startswith("=") for r in raws):
        out: List[str] = []
        n = len(raws)
        for i in range(count):
            src_idx = i % n
            src_r = raws[src_idx]
            step_delta = (len(raws) - src_idx) + i
            if src_r.startswith("="):
                out.append(shift_formula_refs(src_r, axis, 0, step_delta, respect_abs=True))
            else:
                out.append(src_r)
        return out

    # 2. Arithmetic progression across 2+ pure numeric cells
    nums = [_try_float(r) for r in raws]
    if len(nums) >= 2 and all(n is not None for n in nums):
        step = float(nums[-1]) - float(nums[-2])  # type: ignore[operator]
        base = float(nums[-1])  # type: ignore[arg-type]
        out = []
        for i in range(1, count + 1):
            val = base + step * i
            if abs(val - round(val)) < 1e-9:
                out.append(str(int(round(val))))
            else:
                out.append(f"{val:.6g}")
        return out

    # 3. Single or multiple ISO dates (YYYY-MM-DD) increment daily
    if len(raws) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", last_raw.strip()):
        try:
            d0 = datetime.date.fromisoformat(last_raw.strip())
            return [(d0 + datetime.timedelta(days=i)).isoformat() for i in range(1, count + 1)]
        except ValueError:
            pass

    # 4. Trailing integer pattern (e.g., "Task 1", "Q1") increments sequentially,
    # while bare numbers like "-5" or "5" repeat rather than incrementing as "-6".
    m = re.match(r"^(.*?)(\d+)$", last_raw)
    if len(raws) == 1 and m and _try_float(last_raw.strip()) is None:
        prefix, num_s = m.group(1), m.group(2)
        width = len(num_s)
        start_val = int(num_s)
        return [f"{prefix}{str(start_val + i).zfill(width)}" for i in range(1, count + 1)]

    # 5. Repeat pattern cyclically
    return [raws[i % len(raws)] for i in range(count)]


def _range_contains_cell(range_str: str, row: int, col: int) -> bool:
    if not range_str:
        return False
    for part in str(range_str).split(","):
        p = part.strip()
        if not p:
            continue
        parsed = parse_range_ref(p)
        if parsed:
            t, l, b, r = parsed
            if t <= row <= b and l <= col <= r:
                return True
    return False


def evaluate_conditional_rules(
    rules: List[Dict[str, Any]],
    cell_eval: Dict[str, Any],
    row: int,
    col: int,
) -> Dict[str, str]:
    """Evaluate dynamic conditional formatting overlay without mutating underlying cell data."""
    if not rules:
        return {}
    disp = str((cell_eval or {}).get("display") or "")
    num = (cell_eval or {}).get("numeric")
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        if not _range_contains_cell(str(rule.get("range") or ""), row, col):
            continue
        op = str(rule.get("op") or "").strip().lower()
        target = str(rule.get("value") or "").strip()
        t_num = _try_float(target)
        matched = False
        if op == "color_scale" and num is not None:
            lo = _try_float(rule.get("min_val"))
            hi = _try_float(rule.get("max_val"))
            if lo is None:
                lo = 0.0
            if hi is None or hi <= lo:
                hi = lo + 100.0
            t = max(0.0, min(1.0, (float(num) - lo) / (hi - lo)))
            # Smooth emerald (#22C55E) -> amber (#F59E0B) -> coral (#EF4444) or vice versa
            if t <= 0.5:
                f = t * 2.0
                r_c = int(round(34 + (245 - 34) * f))
                g_c = int(round(197 + (158 - 197) * f))
                b_c = int(round(94 + (11 - 94) * f))
            else:
                f = (t - 0.5) * 2.0
                r_c = int(round(245 + (239 - 245) * f))
                g_c = int(round(158 + (68 - 158) * f))
                b_c = int(round(11 + (68 - 11) * f))
            return {"bg": f"#{r_c:02X}{g_c:02X}{b_c:02X}", "fg": "#111827"}
        if op == "not_empty":
            matched = disp.strip() != ""
        elif op == "contains":
            matched = bool(target) and target.lower() in disp.lower()
        elif op in (">", "<", ">=", "<=", "==", "!="):
            if num is not None and t_num is not None:
                if op == ">":
                    matched = num > t_num
                elif op == "<":
                    matched = num < t_num
                elif op == ">=":
                    matched = num >= t_num
                elif op == "<=":
                    matched = num <= t_num
                elif op == "==":
                    matched = abs(num - t_num) < 1e-12
                elif op == "!=":
                    matched = abs(num - t_num) >= 1e-12
            else:
                a_s, b_s = disp.strip().lower(), target.lower()
                if op == "==":
                    matched = a_s == b_s
                elif op == "!=":
                    matched = a_s != b_s
        if matched:
            out: Dict[str, str] = {}
            bg = clean_hex_color(rule.get("bg"))
            fg = clean_hex_color(rule.get("fg"))
            if bg:
                out["bg"] = bg
            if fg:
                out["fg"] = fg
            if out:
                return out
    return {}


def get_validation_choices(sheet: Dict[str, Any], row: int, col: int) -> List[str]:
    """Return dropdown validation choices configured for `(row, col)` if present."""
    vals = sheet.get("validations")
    if not isinstance(vals, dict):
        return []
    for rng_key, choices in vals.items():
        if isinstance(choices, list) and _range_contains_cell(str(rng_key), row, col):
            return [str(c) for c in choices if str(c) != ""]
    return []


def extract_chart_series(
    sheet: Dict[str, Any],
    evaluated: Dict[str, Dict[str, Any]],
    top: int,
    left: int,
    bottom: int,
    right: int,
) -> Dict[str, Any]:
    """Extract clean category labels & numeric data series from a selected rectangular block."""
    t, b = min(top, bottom), max(top, bottom)
    l, r = min(left, right), max(left, right)
    if b == t:
        return {"labels": [], "series": []}

    # Treat first row as header if >=1 string header sits above numeric columns
    has_header = False
    for ci in range(l, r + 1):
        ev0 = evaluated.get(format_cell_ref(t, ci), {})
        if ev0.get("display") and ev0.get("numeric") is None:
            has_header = True
            break

    data_start = t + 1 if has_header and b > t else t
    labels: List[str] = []
    use_first_col_labels = (r - l >= 1) and (
        evaluated.get(format_cell_ref(data_start, l), {}).get("numeric") is None
    )

    series_cols = list(range(l + 1 if use_first_col_labels else l, r + 1))
    series_map: Dict[int, List[float]] = {c: [] for c in series_cols}

    for ri in range(data_start, b + 1):
        lbl = ""
        if use_first_col_labels:
            lbl = str(evaluated.get(format_cell_ref(ri, l), {}).get("display") or f"Row {ri + 1}")
        else:
            lbl = f"Row {ri + 1}"
        labels.append(lbl)
        for ci in series_cols:
            num = evaluated.get(format_cell_ref(ri, ci), {}).get("numeric")
            series_map[ci].append(float(num) if num is not None else 0.0)

    series: List[Tuple[str, List[float]]] = []
    for ci in series_cols:
        name = (
            str(evaluated.get(format_cell_ref(t, ci), {}).get("display") or "")
            if has_header
            else f"Col {col_index_to_label(ci)}"
        ) or f"Col {col_index_to_label(ci)}"
        series.append((name, series_map[ci]))

    return {"labels": labels, "series": series}


def evaluate_sparkline_series(
    sheet: Dict[str, Any],
    expr: str,
    workbook: Optional[Dict[str, Any]] = None,
) -> Tuple[List[float], str]:
    """Evaluate a `=SPARKLINE(range_ref[, "bar"|"line"])` expression to `(values, mode)`."""
    raw_expr = str(expr or "").strip()
    if not raw_expr:
        return [], "line"

    if workbook is not None:
        wb = workbook
        sid = str((sheet or {}).get("id") or active_sheet(wb)["id"])
    elif isinstance(sheet, dict) and "sheets" in sheet:
        wb = sheet
        sid = active_sheet(wb)["id"]
    else:
        sid = str((sheet or {}).get("id") or "tmp_spark_sheet")
        sh_copy = dict(sheet or {})
        sh_copy["id"] = sid
        wb = {
            "sheets": [sh_copy],
            "activeSheetId": sid,
            "named_ranges": (sheet or {}).get("named_ranges", {}),
        }

    body = raw_expr[1:].strip() if raw_expr.startswith("=") else raw_expr
    if not body.upper().startswith("SPARKLINE("):
        body = f"SPARKLINE({body})"

    try:
        ev = _FormulaEvaluator(wb)
        tokens = _tokenize_formula(body)
        parser = _FormulaParser(tokens, ev, sid)
        res = parser.parse()
        if isinstance(res, dict) and res.get("__sparkline__"):
            vals = [float(v) for v in (res.get("values") or [])]
            mode = str(res.get("mode") or "line").lower()
            return vals, (mode if mode in ("line", "bar") else "line")
    except Exception:
        pass
    return [], "line"


def _agg_pivot_values(agg_norm: str, nums: List[float], count: int) -> Any:
    """Compute a single pivot aggregation value from numeric samples and item count."""
    if agg_norm == "COUNT":
        return count
    if not nums:
        return 0.0
    if agg_norm == "SUM":
        return sum(nums)
    if agg_norm == "AVG":
        return sum(nums) / len(nums)
    if agg_norm == "MIN":
        return min(nums)
    if agg_norm == "MAX":
        return max(nums)
    return float(statistics.median(nums))


def build_pivot_summary(
    rows: List[List[Any]],
    group_col: int,
    val_col: int,
    agg: str = "SUM",
    include_total: bool = False,
) -> List[List[Any]]:
    """Aggregate 2D table rows (`rows[0]` header + data rows) into sorted `[group, agg_val]` summary."""
    agg_norm = (agg or "SUM").strip().upper()
    if agg_norm == "AVERAGE":
        agg_norm = "AVG"
    if agg_norm not in ("SUM", "AVG", "COUNT", "MIN", "MAX", "MEDIAN"):
        raise ValueError(f"Unsupported pivot aggregation: {agg!r}")

    if not rows:
        return []

    hdr_row = rows[0]
    g_hdr = (
        str(hdr_row[group_col]).strip()
        if 0 <= group_col < len(hdr_row) and str(hdr_row[group_col] or "").strip()
        else f"Col {col_index_to_label(max(0, group_col))}"
    )
    v_hdr = (
        str(hdr_row[val_col]).strip()
        if 0 <= val_col < len(hdr_row) and str(hdr_row[val_col] or "").strip()
        else f"Col {col_index_to_label(max(0, val_col))}"
    )
    out: List[List[Any]] = [[g_hdr, f"{agg_norm}({v_hdr})"]]

    groups_nums: Dict[str, List[float]] = {}
    groups_counts: Dict[str, int] = {}
    all_nums: List[float] = []
    total_count = 0
    for row in rows[1:]:
        raw_g = row[group_col] if 0 <= group_col < len(row) else ""
        g_key = "" if raw_g is None else str(raw_g).strip()
        if not g_key:
            continue
        groups_counts.setdefault(g_key, 0)
        groups_nums.setdefault(g_key, [])
        raw_v = row[val_col] if 0 <= val_col < len(row) else None
        if raw_v is not None and str(raw_v).strip() != "":
            groups_counts[g_key] += 1
            total_count += 1
        num = _try_float(raw_v)
        if num is not None:
            groups_nums[g_key].append(num)
            all_nums.append(num)

    for g_key in sorted(groups_counts.keys(), key=lambda s: s.lower()):
        out.append([g_key, _agg_pivot_values(agg_norm, groups_nums[g_key], groups_counts[g_key])])

    if include_total and len(out) > 1:
        out.append(["Grand Total", _agg_pivot_values(agg_norm, all_nums, total_count)])

    return out


compute_pivot_summary = build_pivot_summary


_MD_SEPARATOR_RE = re.compile(r"^\|?[\s:]*-{2,}[\s:]*(?:\|[\s:]*-{2,}[\s:]*)*\|?$")


def parse_table_text(text: str, delimiter: Optional[str] = None) -> List[List[str]]:
    """Parse CSV, TSV, or Markdown/pipe table text into a clean 2D list of string cells."""
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln for ln in raw.split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return []

    non_empty = [ln for ln in lines if ln.strip()]
    mode = delimiter
    if mode is None:
        pipe_lines = sum(1 for ln in non_empty if "|" in ln)
        if pipe_lines >= max(1, len(non_empty) // 2) and (
            non_empty[0].lstrip().startswith("|")
            or any(_MD_SEPARATOR_RE.match(ln.strip()) for ln in non_empty)
            or non_empty[0].count("|") >= 1
        ):
            mode = "|"
        else:
            sample = "\n".join(non_empty[:10])
            if sample.count("\t") > sample.count(","):
                mode = "\t"
            elif sample.count(";") > sample.count(",") and "," not in sample:
                mode = ";"
            else:
                mode = ","

    if mode == "|":
        rows: List[List[str]] = []
        for ln in non_empty:
            s = ln.strip()
            if _MD_SEPARATOR_RE.match(s):
                continue
            if s.startswith("|"):
                s = s[1:]
            if s.endswith("|"):
                s = s[:-1]
            rows.append([cell.strip() for cell in s.split("|")])
        return rows

    return [list(r) for r in csv.reader(lines, delimiter=mode)]


def extract_sheet_rows(
    sheet: Dict[str, Any],
    evaluated: Optional[Dict[str, Dict[str, Any]]] = None,
    box: Optional[Tuple[int, int, int, int]] = None,
) -> List[List[Any]]:
    """Extract a dense 2D matrix from a sheet range (or populated bounding box if `box` is None)."""
    cells = sheet.get("cells", {})
    if not cells:
        return []
    if box is not None:
        top, left, bottom, right = box
    else:
        coords = [parse_cell_ref(ref) for ref in cells]
        valid = [rc for rc in coords if rc is not None]
        if not valid:
            return []
        top = min(r for r, _ in valid)
        bottom = max(r for r, _ in valid)
        left = min(c for _, c in valid)
        right = max(c for _, c in valid)

    rows: List[List[Any]] = []
    for r in range(top, bottom + 1):
        row_vals: List[Any] = []
        for c in range(left, right + 1):
            ref = format_cell_ref(r, c)
            if evaluated and ref in evaluated:
                val = evaluated[ref].get("value", "")
            else:
                val = cells.get(ref, {}).get("raw", "")
            row_vals.append(val)
        rows.append(row_vals)
    return rows


def write_rows_to_sheet(
    sheet: Dict[str, Any],
    rows: List[List[Any]],
    start_row: int = 0,
    start_col: int = 0,
    style_header: bool = False,
) -> None:
    """Write a 2D list of rows into `sheet` starting at `(start_row, start_col)`."""
    if not rows:
        return
    max_cols = max((len(r) for r in rows), default=0)
    sheet["rowCount"] = max(int(sheet.get("rowCount") or DEFAULT_ROWS), start_row + len(rows) + 5)
    sheet["colCount"] = max(int(sheet.get("colCount") or DEFAULT_COLS), start_col + max_cols + 2)
    cells = sheet.setdefault("cells", {})
    for r_off, row in enumerate(rows):
        for c_off, val in enumerate(row):
            if val is None or val == "":
                continue
            if isinstance(val, float) and abs(val - round(val)) < 1e-11 and abs(val) < 1e15:
                raw_str = str(int(round(val)))
            else:
                raw_str = str(val)
            cell_dict: Dict[str, Any] = {"raw": raw_str}
            if style_header and r_off == 0:
                cell_dict["bold"] = True
                cell_dict["bg"] = "#D9EAD3"
                cell_dict["fg"] = "#111111"
            nc = normalize_cell(cell_dict)
            if nc:
                cells[format_cell_ref(start_row + r_off, start_col + c_off)] = nc


def next_pivot_sheet_name(workbook: Dict[str, Any]) -> str:
    """Return the next available `Pivot_N` sheet tab name in `workbook`."""
    existing = {sh.get("name", "").strip().lower() for sh in workbook.get("sheets", [])}
    idx = 1
    while f"pivot_{idx}" in existing:
        idx += 1
    return f"Pivot_{idx}"

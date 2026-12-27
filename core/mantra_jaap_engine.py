"""Mantra Jaap Core Engine — Digital & Physical Mala Counter, Sessions, History & JSON Backup.

Full schema and behavior parity with the Android Capacitor Mantra Jaap app
(`mantra-jaap-v1` backup format), backed by unified SQLite WAL storage inside
Hyper Set Tools (`hyper_video.db`).
"""

from __future__ import annotations

import array
import copy
import datetime
import io
import json
import math
import os
import struct
import tempfile
import threading
import uuid
import wave
from typing import Any, Dict, List, Optional, Tuple


SETTING_KEY_MANTRA_STATE = "mantra_jaap_state"
DEFAULT_MALA_SIZE = 108
MAX_HISTORY_ITEMS = 2000


def uid() -> str:
    """Return a globally unique identifier string."""
    return str(uuid.uuid4())


def now_iso() -> str:
    """Return UTC ISO-8601 timestamp matching JavaScript Date.toISOString()."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def create_starter_state() -> Dict[str, Any]:
    """Build initial default Mantra Jaap state for first-time users."""
    ts = now_iso()
    first_session_id = uid()
    return {
        "activeId": "starter",
        "customKeyCode": None,
        "customKeyLabel": "",
        "readerMode": False,
        "readerFontPt": 15,
        "highlightEveryN": 1,
        "ambientSound": "",
        "mantras": [
            {
                "id": "starter",
                "name": "My first mantra",
                "text": "Om Namo Bhagavate Vasudevaya",
                "image": "",
                "count": 0,
                "physicalCount": 0,
                "physicalMalas": 0,
                "malaSize": DEFAULT_MALA_SIZE,
                "malaEnabled": True,
                "vibrationEnabled": True,
                "createdAt": ts,
                "updatedAt": ts,
                "sessions": [
                    {
                        "id": first_session_id,
                        "name": "Session 1",
                        "count": 0,
                        "physicalCount": 0,
                        "physicalMalas": 0,
                        "createdAt": ts,
                        "updatedAt": ts,
                    }
                ],
                "activeSessionId": first_session_id,
                "history": [],
            }
        ],
    }


def _non_neg_int(val: Any, default: int = 0) -> int:
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return default


def normalize_mantra(m: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a mantra record and sync active session counters cleanly."""
    ts = now_iso()
    if not m.get("id"):
        m["id"] = uid()
    m["name"] = str(m.get("name") if m.get("name") is not None else "Untitled mantra")
    m["text"] = str(m.get("text") if m.get("text") is not None else "")
    m["image"] = str(m.get("image") or "")

    try:
        ms = int(m.get("malaSize") or DEFAULT_MALA_SIZE)
    except (TypeError, ValueError):
        ms = DEFAULT_MALA_SIZE
    m["malaSize"] = ms if ms > 0 else DEFAULT_MALA_SIZE

    m["malaEnabled"] = m.get("malaEnabled") is not False
    m["vibrationEnabled"] = m.get("vibrationEnabled") is not False
    m["count"] = _non_neg_int(m.get("count"), 0)
    m["physicalCount"] = _non_neg_int(m.get("physicalCount"), 0)
    m["physicalMalas"] = _non_neg_int(m.get("physicalMalas"), 0)
    m["dailyTarget"] = _non_neg_int(m.get("dailyTarget"), 0)
    raw_dc = m.get("dailyCounts")
    clean_dc: Dict[str, int] = {}
    if isinstance(raw_dc, dict):
        for dk, dv in raw_dc.items():
            if isinstance(dk, str) and len(dk) == 10:
                clean_dc[dk] = _non_neg_int(dv, 0)
    m["dailyCounts"] = clean_dc
    m.setdefault("createdAt", ts)
    m.setdefault("updatedAt", ts)

    sessions = m.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        sessions = [
            {
                "id": uid(),
                "name": "Session 1",
                "count": m["count"],
                "physicalCount": m["physicalCount"],
                "physicalMalas": m["physicalMalas"],
                "createdAt": ts,
                "updatedAt": ts,
            }
        ]
        m["sessions"] = sessions

    for s in sessions:
        if not isinstance(s, dict):
            continue
        if not s.get("id"):
            s["id"] = uid()
        s["name"] = str(s.get("name") if s.get("name") is not None else "Untitled session")
        s["count"] = _non_neg_int(s.get("count"), 0)
        s["physicalCount"] = _non_neg_int(s.get("physicalCount"), 0)
        s["physicalMalas"] = _non_neg_int(s.get("physicalMalas"), 0)
        s.setdefault("createdAt", ts)
        s.setdefault("updatedAt", ts)

    history = m.get("history")
    if not isinstance(history, list):
        m["history"] = []
    elif len(history) > MAX_HISTORY_ITEMS:
        m["history"] = history[:MAX_HISTORY_ITEMS]

    active_sid = m.get("activeSessionId")
    if not active_sid or not any(s.get("id") == active_sid for s in sessions):
        m["activeSessionId"] = sessions[0]["id"]

    cur = next((s for s in sessions if s.get("id") == m["activeSessionId"]), sessions[0])
    m["count"] = cur["count"]
    m["physicalCount"] = cur["physicalCount"]
    m["physicalMalas"] = cur["physicalMalas"]
    return m


def normalize_state(parsed: Any) -> Dict[str, Any]:
    """Validate and normalize top-level Mantra Jaap state dict."""
    if not isinstance(parsed, dict):
        return create_starter_state()
    mantras = parsed.get("mantras")
    if not isinstance(mantras, list) or not mantras:
        return create_starter_state()

    cleaned: List[Dict[str, Any]] = []
    for item in mantras:
        if isinstance(item, dict):
            cleaned.append(normalize_mantra(item))
    if not cleaned:
        return create_starter_state()

    parsed["mantras"] = cleaned
    active_id = parsed.get("activeId")
    if not any(m["id"] == active_id for m in cleaned):
        parsed["activeId"] = cleaned[0]["id"]

    kc = parsed.get("customKeyCode")
    kl = str(parsed.get("customKeyLabel") or "").strip()[:24]
    try:
        kc_int = int(kc) if kc is not None else None
    except (TypeError, ValueError):
        kc_int = None
    if kc_int is not None and kc_int > 0 and kc_int != 32:
        parsed["customKeyCode"] = kc_int
        parsed["customKeyLabel"] = kl or f"Key {kc_int}"
    else:
        parsed["customKeyCode"] = None
        parsed["customKeyLabel"] = ""
    parsed["customTapChimePath"] = str(parsed.get("customTapChimePath") or "").strip()
    parsed["customMalaChimePath"] = str(parsed.get("customMalaChimePath") or "").strip()
    parsed["readerMode"] = bool(parsed.get("readerMode", False))
    try:
        r_font = int(parsed.get("readerFontPt") or 15)
    except (TypeError, ValueError):
        r_font = 15
    parsed["readerFontPt"] = max(12, min(28, r_font))
    raw_hl = parsed.get("highlightEveryN", 1)
    try:
        hl = int(raw_hl) if raw_hl is not None else 1
    except (TypeError, ValueError):
        hl = 1
    parsed["highlightEveryN"] = max(0, min(108, hl))
    amb = str(parsed.get("ambientSound") or "").strip().lower()
    parsed["ambientSound"] = amb if amb in ("", "bowl", "tanpura") else ""
    return parsed


def set_highlight_every_n(state: Dict[str, Any], every_n: int) -> int:
    """Persist Read View line-tracker step interval (0 = off, 1..108 = every N counts)."""
    try:
        val = int(every_n)
    except (TypeError, ValueError):
        val = 1
    val = max(0, min(108, val))
    state["highlightEveryN"] = val
    return val


def set_ambient_sound(state: Dict[str, Any], kind: str) -> str:
    """Persist selected ambient drone sound ('', 'bowl', or 'tanpura')."""
    amb = str(kind or "").strip().lower()
    if amb not in ("", "bowl", "tanpura"):
        amb = ""
    state["ambientSound"] = amb
    return amb


def compute_highlighted_line(text: str, count: int, every_n: int) -> Optional[int]:
    """Return 0-based document line index to highlight for Read View line tracking."""
    try:
        n = int(every_n)
    except (TypeError, ValueError):
        n = 0
    if n <= 0 or not text:
        return None
    nonempty_indices = [idx for idx, line in enumerate(text.splitlines()) if line.strip()]
    if not nonempty_indices:
        return None
    step = (max(0, int(count or 0)) // n) % len(nonempty_indices)
    return nonempty_indices[step]


def set_reader_mode(state: Dict[str, Any], enabled: bool) -> bool:
    """Enable or disable full-height Mantra Reader Mode on the left pane."""
    val = bool(enabled)
    state["readerMode"] = val
    return val


def set_reader_font_pt(state: Dict[str, Any], font_pt: int) -> int:
    """Clamp and persist Reader Mode font size in points (12-28pt)."""
    try:
        pt = int(font_pt)
    except (TypeError, ValueError):
        pt = 15
    pt = max(12, min(28, pt))
    state["readerFontPt"] = pt
    return pt


def set_custom_shortcut(state: Dict[str, Any], key_code: Optional[int], key_label: str = "") -> Tuple[Optional[int], str]:
    """Set or clear optional custom keyboard shortcut (+1 alongside Spacebar)."""
    try:
        kc = int(key_code) if key_code is not None else None
    except (TypeError, ValueError):
        kc = None
    if kc is None or kc <= 0 or kc == 32:
        clear_custom_shortcut(state)
        return None, ""
    label = str(key_label or "").strip()[:24] or f"Key {kc}"
    state["customKeyCode"] = kc
    state["customKeyLabel"] = label
    return kc, label


def clear_custom_shortcut(state: Dict[str, Any]) -> None:
    """Reset Mantra Jaap shortcut back to default Spacebar only."""
    state["customKeyCode"] = None
    state["customKeyLabel"] = ""


def get_custom_shortcut(state: Dict[str, Any]) -> Tuple[Optional[int], str]:
    """Return active (key_code, key_label) tuple or (None, '') if unset."""
    kc = state.get("customKeyCode")
    kl = str(state.get("customKeyLabel") or "").strip()
    try:
        kc_int = int(kc) if kc is not None else None
    except (TypeError, ValueError):
        kc_int = None
    if kc_int is not None and kc_int > 0 and kc_int != 32:
        return kc_int, kl or f"Key {kc_int}"
    return None, ""


def load_state_from_db(db: Any) -> Dict[str, Any]:
    """Load persistent Mantra Jaap state from unified SQLite app_settings."""
    if db is None:
        return create_starter_state()
    raw = db.get_setting(SETTING_KEY_MANTRA_STATE, "")
    if not raw:
        return create_starter_state()
    try:
        parsed = json.loads(raw)
        return normalize_state(parsed)
    except Exception:
        return create_starter_state()


def save_state_to_db(db: Any, state: Dict[str, Any]) -> None:
    """Persist Mantra Jaap state atomically to unified SQLite app_settings."""
    if db is None:
        return
    db.set_setting(SETTING_KEY_MANTRA_STATE, json.dumps(state, ensure_ascii=False))


def active_mantra(state: Dict[str, Any]) -> Dict[str, Any]:
    """Return currently selected mantra dict."""
    aid = state.get("activeId")
    for m in state["mantras"]:
        if m.get("id") == aid:
            return m
    return state["mantras"][0]


def active_session(m: Dict[str, Any]) -> Dict[str, Any]:
    """Return currently active session dict within mantra m."""
    sid = m.get("activeSessionId")
    for s in m["sessions"]:
        if s.get("id") == sid:
            return s
    return m["sessions"][0]


def sync_session_count(m: Dict[str, Any]) -> None:
    """Sync mantra top-level counters into its active session object."""
    ts = now_iso()
    s = active_session(m)
    s["count"] = _non_neg_int(m.get("count"), 0)
    s["physicalCount"] = _non_neg_int(m.get("physicalCount"), 0)
    s["physicalMalas"] = _non_neg_int(m.get("physicalMalas"), 0)
    s["updatedAt"] = ts
    m["updatedAt"] = ts


def record_event(m: Dict[str, Any], event_type: str, delta: int = 0, detail: str = "") -> None:
    """Prepend a jaap activity event, capping retained history at MAX_HISTORY_ITEMS."""
    hist = m.setdefault("history", [])
    hist.insert(
        0,
        {
            "id": uid(),
            "at": now_iso(),
            "type": event_type,
            "delta": delta,
            "count": m.get("count", 0),
            "sessionId": m.get("activeSessionId"),
            "detail": detail,
        },
    )
    if len(hist) > MAX_HISTORY_ITEMS:
        del hist[MAX_HISTORY_ITEMS:]


def _bump_daily_count(m: Dict[str, Any], delta: int, date_obj: Optional[datetime.date] = None) -> None:
    d_key = (date_obj or datetime.date.today()).isoformat()
    dc = m.setdefault("dailyCounts", {})
    cur = _non_neg_int(dc.get(d_key), 0)
    dc[d_key] = max(0, cur + int(delta))


def set_daily_target(state: Dict[str, Any], target: int) -> None:
    m = active_mantra(state)
    m["dailyTarget"] = _non_neg_int(target, 0)


def compute_streak_stats(
    m: Dict[str, Any],
    today_date: Optional[datetime.date] = None,
) -> Dict[str, Any]:
    """Compute today's jaap count, target completion flag, and consecutive qualifying streak days."""
    today = today_date or datetime.date.today()
    dc = m.get("dailyCounts") if isinstance(m.get("dailyCounts"), dict) else {}
    target = _non_neg_int(m.get("dailyTarget"), 0)
    today_count = _non_neg_int(dc.get(today.isoformat()), 0)
    target_met = bool(target > 0 and today_count >= target)

    threshold = target if target > 0 else 1
    streak = 0
    cursor = today if today_count >= threshold else (today - datetime.timedelta(days=1))
    while _non_neg_int(dc.get(cursor.isoformat()), 0) >= threshold:
        streak += 1
        cursor -= datetime.timedelta(days=1)

    return {
        "todayCount": today_count,
        "dailyTarget": target,
        "targetMet": target_met,
        "streakDays": streak,
    }


def increment_jaap(m: Dict[str, Any]) -> Tuple[int, bool]:
    """Increment active mantra/session jaap by +1. Returns (new_count, mala_completed)."""
    m["count"] = _non_neg_int(m.get("count"), 0) + 1
    _bump_daily_count(m, 1)
    sync_session_count(m)
    record_event(m, "count", 1)
    mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
    completed_now = bool(m.get("malaEnabled", True) and (m["count"] % mala_size == 0))
    return m["count"], completed_now


def add_physical_malas(m: Dict[str, Any], num_malas: int) -> Tuple[int, int]:
    """Add completed physical malas (`num_malas * malaSize`) to unified count."""
    n = int(num_malas)
    if n <= 0:
        raise ValueError("Number of malas must be at least 1.")
    mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
    jaap_to_add = n * mala_size
    m["count"] = _non_neg_int(m.get("count"), 0) + jaap_to_add
    m["physicalCount"] = _non_neg_int(m.get("physicalCount"), 0) + jaap_to_add
    m["physicalMalas"] = _non_neg_int(m.get("physicalMalas"), 0) + n
    _bump_daily_count(m, jaap_to_add)
    sync_session_count(m)
    detail = f"{n} physical mala{'s' if n > 1 else ''}"
    record_event(m, "physical_mala", jaap_to_add, detail)
    return jaap_to_add, m["count"]


def undo_last_action(m: Dict[str, Any]) -> Tuple[bool, str]:
    """Undo latest single +1 count OR latest full physical mala entry cleanly."""
    cur_count = _non_neg_int(m.get("count"), 0)
    if cur_count <= 0:
        return False, "Nothing to undo."

    mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
    hist = m.get("history") or []
    last_action = hist[0] if hist else None

    if last_action and last_action.get("type") == "physical_mala":
        delta = min(cur_count, _non_neg_int(last_action.get("delta"), 0))
        malas = round(delta / mala_size) if mala_size > 0 else 0
        m["count"] = max(0, cur_count - delta)
        m["physicalCount"] = max(0, _non_neg_int(m.get("physicalCount"), 0) - delta)
        m["physicalMalas"] = max(0, _non_neg_int(m.get("physicalMalas"), 0) - malas)
        _bump_daily_count(m, -delta)
        sync_session_count(m)
        record_event(m, "undo", -delta, f"Undid {malas} physical mala(s)")
        return True, f"Undid physical mala (-{delta:,} jaap)"

    m["count"] = max(0, cur_count - 1)
    _bump_daily_count(m, -1)
    sync_session_count(m)
    record_event(m, "undo", -1)
    return True, "Last count undone"


def reset_active_session(m: Dict[str, Any]) -> None:
    """Reset active session counters to zero while preserving historical logs."""
    m["count"] = 0
    m["physicalCount"] = 0
    m["physicalMalas"] = 0
    sync_session_count(m)
    record_event(m, "reset", 0)


def create_mantra(state: Dict[str, Any], name: str, text: str = "") -> Dict[str, Any]:
    """Create and select a new mantra workspace entry."""
    ts = now_iso()
    sid = uid()
    new_m = {
        "id": uid(),
        "name": name.strip() or "Untitled mantra",
        "text": text,
        "image": "",
        "count": 0,
        "physicalCount": 0,
        "physicalMalas": 0,
        "malaSize": DEFAULT_MALA_SIZE,
        "malaEnabled": True,
        "vibrationEnabled": True,
        "createdAt": ts,
        "updatedAt": ts,
        "sessions": [
            {
                "id": sid,
                "name": "Session 1",
                "count": 0,
                "physicalCount": 0,
                "physicalMalas": 0,
                "createdAt": ts,
                "updatedAt": ts,
            }
        ],
        "activeSessionId": sid,
        "history": [],
    }
    record_event(new_m, "created")
    state["mantras"].append(new_m)
    state["activeId"] = new_m["id"]
    return new_m


def switch_mantra(state: Dict[str, Any], mantra_id: str) -> Dict[str, Any]:
    """Switch active mantra cleanly."""
    if any(m.get("id") == mantra_id for m in state["mantras"]):
        state["activeId"] = mantra_id
    return active_mantra(state)


def create_session(m: Dict[str, Any], name: str) -> Dict[str, Any]:
    """Save current session counts cleanly, then create and activate a new session."""
    sync_session_count(m)
    ts = now_iso()
    session = {
        "id": uid(),
        "name": name.strip() or "New Session",
        "count": 0,
        "physicalCount": 0,
        "physicalMalas": 0,
        "createdAt": ts,
        "updatedAt": ts,
    }
    m["sessions"].append(session)
    m["activeSessionId"] = session["id"]
    m["count"] = 0
    m["physicalCount"] = 0
    m["physicalMalas"] = 0
    record_event(m, "session", 0, session["name"])
    return session


def switch_session(m: Dict[str, Any], session_id: str) -> Dict[str, Any]:
    """Save previous session counts and load target session counters."""
    sync_session_count(m)
    m["activeSessionId"] = session_id
    cur = active_session(m)
    m["activeSessionId"] = cur["id"]
    m["count"] = cur.get("count", 0)
    m["physicalCount"] = cur.get("physicalCount", 0)
    m["physicalMalas"] = cur.get("physicalMalas", 0)
    return cur


def delete_mantra(state: Dict[str, Any], mantra_id: str) -> Tuple[bool, str]:
    """Delete a mantra if at least one other mantra remains."""
    if len(state["mantras"]) <= 1:
        return False, "Cannot delete the only mantra."
    idx = next((i for i, item in enumerate(state["mantras"]) if item.get("id") == mantra_id), -1)
    if idx == -1:
        return False, "Mantra not found."
    state["mantras"].pop(idx)
    if state.get("activeId") == mantra_id:
        state["activeId"] = state["mantras"][0]["id"]
    return True, "Mantra deleted"


def delete_session(m: Dict[str, Any], session_id: str) -> Tuple[bool, str]:
    """Delete a session from mantra m if at least one session remains."""
    if len(m["sessions"]) <= 1:
        return False, "Cannot delete the only session."
    idx = next((i for i, item in enumerate(m["sessions"]) if item.get("id") == session_id), -1)
    if idx == -1:
        return False, "Session not found."
    m["sessions"].pop(idx)
    if m.get("activeSessionId") == session_id:
        m["activeSessionId"] = m["sessions"][0]["id"]
    cur = active_session(m)
    m["count"] = cur.get("count", 0)
    m["physicalCount"] = cur.get("physicalCount", 0)
    m["physicalMalas"] = cur.get("physicalMalas", 0)
    return True, "Session deleted"


def compute_mala_progress(m: Dict[str, Any]) -> Dict[str, Any]:
    """Return breakdown and progress values for UI counter display."""
    mala_size = max(1, int(m.get("malaSize") or DEFAULT_MALA_SIZE))
    count = _non_neg_int(m.get("count"), 0)
    physical_count = _non_neg_int(m.get("physicalCount"), 0)
    physical_malas = _non_neg_int(m.get("physicalMalas"), 0)
    digital_count = max(0, count - physical_count)
    completed = count // mala_size
    current = count % mala_size
    pct = min(100.0, max(0.0, (current / float(mala_size)) * 100.0))
    return {
        "count": count,
        "completed_malas": completed,
        "current_in_mala": current,
        "mala_size": mala_size,
        "percent": pct,
        "digital_count": digital_count,
        "physical_count": physical_count,
        "physical_malas": physical_malas,
        "mala_enabled": m.get("malaEnabled", True),
    }


def _safe_count_int(val: Any) -> int:
    try:
        f = float(val)
        if not math.isfinite(f):
            return 0
        return max(0, int(round(f)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _accumulate_daily_counts(totals: Dict[str, int], dc: Any) -> None:
    if not isinstance(dc, dict):
        return
    for dk, dv in dc.items():
        if isinstance(dk, str) and len(dk) == 10:
            totals[dk] = totals.get(dk, 0) + _safe_count_int(dv)


def _accumulate_mantra_list(totals: Dict[str, int], mantras: Any) -> None:
    if not isinstance(mantras, list):
        return
    for item in mantras:
        if isinstance(item, dict):
            _accumulate_daily_counts(totals, item.get("dailyCounts"))


def aggregate_mc6_daily_counts(mc6_state: Any) -> Dict[str, int]:
    """Extract and sum YYYY-MM-DD dailyCounts across all mantras in an MC6 state dict/JSON."""
    if isinstance(mc6_state, str) and mc6_state.strip():
        try:
            mc6_state = json.loads(mc6_state)
        except Exception:
            return {}
    if not isinstance(mc6_state, dict):
        return {}
    totals: Dict[str, int] = {}
    _accumulate_mantra_list(totals, mc6_state.get("mantras"))
    return totals


def compute_heatmap_intensity(count: int, max_count: int) -> int:
    """Map a daily count against max_count into discrete 0..4 heatmap intensity buckets."""
    if count <= 0 or max_count <= 0:
        return 0
    if max_count <= 10_000:
        ratio = count / float(max_count)
    else:
        ratio = math.log1p(count) / max(1e-9, math.log1p(max_count))
    if ratio >= 0.75:
        return 4
    if ratio >= 0.50:
        return 3
    if ratio >= 0.25:
        return 2
    return 1


def compute_practice_heatmap(
    state: Any,
    days: int = 365,
    today_date: Optional[datetime.date] = None,
    date_counts: Optional[Dict[str, Any]] = None,
    active_only: bool = False,
) -> List[Tuple[str, int]]:
    """Aggregate dailyCounts across mantras (and optional extra date_counts) for the trailing N days."""
    span = max(1, int(days or 365))
    if isinstance(today_date, str):
        try:
            today = datetime.date.fromisoformat(today_date)
        except ValueError:
            today = datetime.date.today()
    else:
        today = today_date or datetime.date.today()

    totals: Dict[str, int] = {}
    if isinstance(state, dict):
        if active_only:
            _accumulate_daily_counts(totals, active_mantra(state).get("dailyCounts"))
        else:
            _accumulate_mantra_list(totals, state.get("mantras"))
    _accumulate_daily_counts(totals, date_counts)

    start = today - datetime.timedelta(days=span - 1)
    return [
        ((d := (start + datetime.timedelta(days=offset)).isoformat()), totals.get(d, 0))
        for offset in range(span)
    ]


def build_sankalp_heatmap(
    state: Any,
    days: int = 84,
    active_only: bool = False,
    today_date: Optional[datetime.date] = None,
    date_counts: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Aggregate daily counts into structured day buckets with date, count, and intensity (0..4)."""
    pairs = compute_practice_heatmap(
        state,
        days=days,
        today_date=today_date,
        date_counts=date_counts,
        active_only=active_only,
    )
    max_count = max((c for _, c in pairs), default=0)
    return [
        {
            "date": d_str,
            "count": cnt,
            "intensity": compute_heatmap_intensity(cnt, max_count),
        }
        for d_str, cnt in pairs
    ]


def synthesize_tanpura_drone_wav(
    base_hz: float = 130.81,
    duration_sec: float = 4.0,
    sample_rate: int = 22050,
) -> bytes:
    """Synthesize seamless loopable RIFF PCM WAV bytes for a harmonic Tanpura resonance drone."""
    sr = max(8000, int(sample_rate))
    dur = max(0.5, float(duration_sec))
    base = max(40.0, float(base_hz))
    n_samples = max(1, int(round(sr * dur)))
    actual_dur = n_samples / float(sr)
    two_pi = 2.0 * math.pi

    def _loop_freq(hz: float) -> float:
        cycles = max(1, round(hz * actual_dur))
        return cycles / actual_dur

    def _lfo_freq(hz: float) -> float:
        cycles = max(1, round(hz * actual_dur))
        return cycles / actual_dur

    strings = (
        (_loop_freq(base), 0.40, _lfo_freq(0.25), 0.0),
        (_loop_freq(base * 1.5), 0.28, _lfo_freq(0.25), 1.57),
        (_loop_freq(base * 2.0), 0.20, _lfo_freq(0.50), 3.14),
        (_loop_freq(base * 3.0), 0.08, _lfo_freq(0.50), 4.71),
        (_loop_freq(base * 4.0), 0.04, _lfo_freq(0.25), 0.80),
    )
    volume = 0.16
    samples = array.array("h", [0] * n_samples)
    for i in range(n_samples):
        t = i / float(sr)
        val = 0.0
        for freq, weight, lfo_hz, phase in strings:
            swell = 0.68 + 0.32 * math.cos(two_pi * lfo_hz * t + phase)
            val += math.sin(two_pi * freq * t) * weight * swell
        samples[i] = max(-32767, min(32767, int(val * volume * 32767)))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


def compute_suite_summary(state: Dict[str, Any]) -> Dict[str, int]:
    """Return aggregate count statistics across all stored mantras."""
    mantras = state.get("mantras", [])
    return {
        "mantras": len(mantras),
        "sessions": sum(len(item.get("sessions", [])) for item in mantras),
        "totals": sum(_non_neg_int(item.get("count"), 0) for item in mantras),
    }


def format_history_label(item: Dict[str, Any]) -> str:
    """Format a human-readable history entry label."""
    t = item.get("type", "")
    delta = int(item.get("delta") or 0)
    detail = str(item.get("detail") or "")
    if t == "count":
        return f"Jaap +{delta}"
    if t == "physical_mala":
        return f"Physical mala +{delta:,} ({detail})"
    if t == "undo":
        return f"Undid: {detail}" if detail else "Undid one jaap"
    if t == "reset":
        return "Session reset"
    if t == "session":
        return f"Session created: {detail}"
    if t == "created":
        return "Mantra created"
    if t == "image":
        return "Deity picture updated"
    return detail or t


def export_backup_json(state: Dict[str, Any]) -> str:
    """Serialize Mantra Jaap state cleanly to JSON matching Android backup format."""
    return json.dumps(state, indent=2, ensure_ascii=False)


def validate_and_import_backup(json_text: str) -> Dict[str, Any]:
    """Validate an Android or Windows JSON backup string and normalize records."""
    imported = json.loads(json_text)
    if not isinstance(imported, dict) or not isinstance(imported.get("mantras"), list) or not imported["mantras"]:
        raise ValueError("Invalid backup file. Missing mantras list.")
    for mantra in imported["mantras"]:
        if not isinstance(mantra, dict) or not mantra.get("id") or not isinstance(mantra.get("sessions"), list):
            raise ValueError("Backup file contains invalid mantra records.")
    return normalize_state(copy.deepcopy(imported))


class SoundChimePlayer:
    """Non-blocking soft chime audio generator for desktop tap & mala completion feedback."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._initialized = False
        self._tap_wav: Optional[str] = None
        self._mala_wav: Optional[str] = None
        self._custom_tap_wav: str = ""
        self._custom_mala_wav: str = ""
        self._ambient_wav_paths: Dict[str, str] = {}
        self._ambient_kind: str = ""
        self._ambient_playing: bool = False
        self._ambient_effect: Any = None

    def set_custom_chimes(self, tap_path: str = "", mala_path: str = "") -> None:
        t = (tap_path or "").strip()
        m = (mala_path or "").strip()
        self._custom_tap_wav = t if (t and os.path.isfile(t)) else ""
        self._custom_mala_wav = m if (m and os.path.isfile(m)) else ""

    @staticmethod
    def _write_tone_wav(path: str, freqs_weights: List[Tuple[float, float]], duration_sec: float, volume: float) -> None:
        sample_rate = 22050
        n_samples = int(sample_rate * duration_sec)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = bytearray()
            for i in range(n_samples):
                t = i / sample_rate
                env = math.exp(-t * (28.0 if duration_sec < 0.1 else 7.5))
                if i < 120:
                    env *= i / 120.0
                val = 0.0
                for freq, weight in freqs_weights:
                    val += math.sin(2.0 * math.pi * freq * t) * weight
                sample = max(-1.0, min(1.0, val * env * volume))
                frames.extend(struct.pack("<h", int(sample * 32767)))
            wf.writeframes(bytes(frames))

    def _ensure_waves(self) -> None:
        if self._initialized:
            return
        with self._lock:
            if self._initialized:
                return
            try:
                chime_dir = os.path.join(tempfile.gettempdir(), "HyperSetTools_Chimes")
                os.makedirs(chime_dir, exist_ok=True)
                tap_path = os.path.join(chime_dir, "tap_chime.wav")
                mala_path = os.path.join(chime_dir, "mala_bell.wav")
                if not os.path.isfile(tap_path):
                    self._write_tone_wav(tap_path, [(528.0, 0.75), (792.0, 0.25)], 0.06, 0.22)
                if not os.path.isfile(mala_path):
                    self._write_tone_wav(mala_path, [(528.0, 0.55), (792.0, 0.30), (1056.0, 0.15)], 0.38, 0.36)
                self._tap_wav = tap_path
                self._mala_wav = mala_path
            except Exception:
                self._tap_wav = None
                self._mala_wav = None
            finally:
                self._initialized = True

    def play(self, kind: str = "count") -> None:
        """Play subtle asynchronous Windows wave chime without blocking UI."""
        if os.name != "nt":
            return
        try:
            import winsound
            self._ensure_waves()
            is_mala = kind in ("mala_complete", "success")
            custom = self._custom_mala_wav if is_mala else self._custom_tap_wav
            wav = custom if (custom and os.path.isfile(custom)) else (self._mala_wav if is_mala else self._tap_wav)
            if wav and os.path.isfile(wav):
                winsound.PlaySound(wav, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass

    @staticmethod
    def _write_ambient_wav(path: str, kind: str, duration_sec: float = 4.0) -> None:
        """Synthesize a seamless click-free looping ambient drone (.wav) in pure stdlib Python."""
        if kind != "bowl":
            wav_bytes = synthesize_tanpura_drone_wav(duration_sec=duration_sec)
            with open(path, "wb") as wf_out:
                wf_out.write(wav_bytes)
            return

        sample_rate = 22050
        n_samples = int(sample_rate * duration_sec)
        samples = array.array("h", [0] * n_samples)
        two_pi = 2.0 * math.pi
        # Warm temple singing bowl: integer multiples of 0.25 Hz ensure exact phase wrap at 4.0s
        partials = ((216.0, 0.46), (216.5, 0.14), (432.0, 0.24), (648.0, 0.11), (864.0, 0.05))
        volume = 0.16
        for i in range(n_samples):
            t = i / sample_rate
            breath = 0.80 + 0.20 * math.sin(two_pi * 0.5 * t)
            val = sum(math.sin(two_pi * freq * t) * w for freq, w in partials) * breath * volume
            samples[i] = max(-32767, min(32767, int(val * 32767)))
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(samples.tobytes())

    def _ensure_ambient_wave(self, kind: str) -> Optional[str]:
        norm = str(kind or "").strip().lower()
        if norm not in ("bowl", "tanpura"):
            return None
        cached = self._ambient_wav_paths.get(norm)
        if cached and os.path.isfile(cached):
            return cached
        with self._lock:
            cached = self._ambient_wav_paths.get(norm)
            if cached and os.path.isfile(cached):
                return cached
            try:
                chime_dir = os.path.join(tempfile.gettempdir(), "HyperSetTools_Chimes")
                os.makedirs(chime_dir, exist_ok=True)
                wav_path = os.path.join(chime_dir, f"ambient_{norm}.wav")
                if not os.path.isfile(wav_path):
                    self._write_ambient_wav(wav_path, norm)
                self._ambient_wav_paths[norm] = wav_path
                return wav_path
            except Exception:
                return None

    def _stop_qt_ambient_loop(self) -> None:
        effect = self._ambient_effect
        self._ambient_effect = None
        if effect is not None:
            try:
                effect.stop()
                effect.deleteLater()
            except Exception:
                pass

    def _start_qt_ambient_loop(self, wav_path: str) -> None:
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            from PySide6.QtCore import QCoreApplication, QUrl
            from PySide6.QtMultimedia import QMediaDevices, QSoundEffect
        except Exception:
            return
        app = QCoreApplication.instance()
        if app is None:
            return
        try:
            if not QMediaDevices.audioOutputs():
                return
            effect = QSoundEffect(app)
            effect.setSource(QUrl.fromLocalFile(wav_path))
            effect.setLoopCount(QSoundEffect.Infinite)
            effect.setVolume(0.32)
            effect.play()
            self._ambient_effect = effect
        except Exception:
            self._ambient_effect = None

    def start_ambient(self, kind: str) -> bool:
        """Synthesize/cache and start looping subtle ambient drone ('bowl' or 'tanpura')."""
        norm = str(kind or "").strip().lower()
        if norm not in ("bowl", "tanpura"):
            self.stop_ambient()
            return False
        wav_path = self._ensure_ambient_wave(norm)
        if not wav_path or not os.path.isfile(wav_path):
            self.stop_ambient()
            return False
        self._stop_qt_ambient_loop()
        self._ambient_kind = norm
        self._ambient_playing = True
        self._start_qt_ambient_loop(wav_path)
        return True

    def stop_ambient(self) -> None:
        """Stop any currently playing ambient sound cleanly."""
        self._stop_qt_ambient_loop()
        self._ambient_playing = False
        self._ambient_kind = ""

    def toggle_ambient(self, kind: str, enabled: Optional[bool] = None) -> bool:
        """Enable, disable, or toggle an ambient drone sound."""
        norm = str(kind or "").strip().lower()
        if enabled is None:
            enabled = not (self._ambient_playing and self._ambient_kind == norm)
        if enabled:
            return self.start_ambient(norm)
        self.stop_ambient()
        return False

    def is_ambient_playing(self) -> bool:
        return bool(self._ambient_playing and self._ambient_kind)

    def ambient_kind(self) -> str:
        return self._ambient_kind if self._ambient_playing else ""


def detect_acoustic_beat_peak(
    pcm_samples: bytes,
    sample_width: int = 2,
    threshold: float = 0.22,
    now_ms: float = 0.0,
    last_beat_ms: float = -1e9,
    cooldown_ms: float = 280.0,
) -> Tuple[bool, float, float]:
    """Compute normalized RMS amplitude [0..1] from mono PCM bytes and trigger beat with debounce."""
    if not pcm_samples or sample_width not in (1, 2):
        return False, 0.0, last_beat_ms
    if sample_width == 2:
        n = len(pcm_samples) // 2
        if n <= 0:
            return False, 0.0, last_beat_ms
        samples = struct.unpack(f"<{n}h", pcm_samples[: n * 2])
        sq_sum = sum((s / 32768.0) ** 2 for s in samples)
    else:
        n = len(pcm_samples)
        if n <= 0:
            return False, 0.0, last_beat_ms
        sq_sum = sum(((b - 128) / 128.0) ** 2 for b in pcm_samples)
    rms = math.sqrt(sq_sum / float(n))
    if rms >= float(threshold) and (float(now_ms) - float(last_beat_ms)) >= float(cooldown_ms):
        return True, round(rms, 4), float(now_ms)
    return False, round(rms, 4), last_beat_ms


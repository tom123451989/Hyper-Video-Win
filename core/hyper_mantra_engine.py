"""Hyper-Scale Mantra Repetition Engine (mc6 desktop port).

Implements exact arbitrary-exponent scientific notation arithmetic ``{m, e}``,
Knuth up-arrow hyper-operations 1..10 (Standard Add through Decation),
Turbo presets up to Googol / Googolplex, hold Boost factors up to 1 Crore x,
17 wall-clock Auto-Repeat intervals with catch-up reconciliation, daily counts,
and smart-merge rank comparisons for SQLite Global DB Sync.
"""

from __future__ import annotations

import datetime
import json
import math
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple, Union

MAX_SAFE_EXP = 9007199254740991
MAX_ABSORB_EXP = 100000
CATCHUP_CAP = 1_000_000
_MAX_MANT_DIGITS = 80

OPERATIONS: List[Tuple[int, str]] = [
    (1, "Standard (Add)"),
    (2, "Multiply (×)"),
    (3, "Exponentiation (^)"),
    (4, "Tetration (↑↑)"),
    (5, "Pentation (↑↑↑)"),
    (6, "Hexation (↑↑↑↑)"),
    (7, "Heptation (↑↑↑↑↑)"),
    (8, "Octation (↑↑↑↑↑↑)"),
    (9, "Nonation (↑↑↑↑↑↑↑)"),
    (10, "Decation (↑↑↑↑↑↑↑↑)"),
]

INTERVAL_OPTIONS: List[Tuple[str, str]] = [
    ("1000", "1 sec"),
    ("500", "0.5 sec"),
    ("100", "0.1 sec"),
    ("50", "0.05 sec"),
    ("25", "0.025 sec"),
    ("13", "0.0125 sec"),
    ("6", "0.00625 sec"),
    ("3", "0.003125 sec"),
    ("1", "0.001 sec"),
    ("0.5", "0.0005 sec"),
    ("0.25", "0.00025 sec"),
    ("0.125", "0.000125 sec"),
    ("0.0625", "0.0000625 sec"),
    ("0.03125", "0.00003125 sec"),
    ("0.015625", "0.000015625 sec"),
    ("0.0078125", "0.0000078125 sec"),
    ("0.00390625", "0.00000390625 sec"),
]

TURBO_SPEED_OPTIONS: List[Tuple[str, str]] = [
    ("50000", "Normal (50K/tick)"),
    ("500000", "Fast (500K/tick)"),
    ("5000000", "Extreme (5M/tick)"),
    ("50000000", "Ludicrous (50M/tick)"),
    ("1000000000", "Insane (1B/tick)"),
    ("1000000000000", "Godmode (1T/tick)"),
    ("googol", "Googol (1e100/tick)"),
    ("googolplex", "Googolplex (10^10^100/tick)"),
]

TURBO_BOOST_OPTIONS: List[Tuple[str, str]] = [
    ("1", "1× (no boost)"),
    ("5", "5×"),
    ("10", "10×"),
    ("100", "100×"),
    ("1000", "1000×"),
    ("10000", "10,000×"),
    ("100000", "1 Lakh× (1,00,000)"),
    ("10000000", "1 Crore× (1,00,00,000)"),
]

_NUM_RE = re.compile(r"^([+-]?)(\d+\.?\d*|\.\d+)(?:[eE]([+-]?\d+(?:\.\d+)?))?$")
_POWER10_DISPLAY_RE = re.compile(
    r"^([+-]?\d+(?:\.\d+)?(?:e\+\d+)?)\s*[×xX]\s*10\^(-?)(?:10\^(\d+)|([0-9.eE+-]+))$"
)

BigSci = Dict[str, Union[int, float]]
IterVal = Union[int, BigSci]


def big_zero() -> BigSci:
    return {"m": 0, "e": 0}


def big_normalize(x: BigSci) -> BigSci:
    m = int(x["m"])
    e = x["e"]
    if m == 0:
        return {"m": 0, "e": 0}
    if abs(e) > MAX_SAFE_EXP:
        # Keep mantissa bounded so serialization & multiplications stay O(1)
        neg = m < 0
        ms = str(abs(m))
        if len(ms) > _MAX_MANT_DIGITS:
            ms = ms[:_MAX_MANT_DIGITS]
            m = -int(ms) if neg else int(ms)
        return {"m": m, "e": float(e)}

    e_int = int(e)
    while m % 10 == 0:
        m //= 10
        e_int += 1

    # Cap mantissa length cleanly for arbitrary powers without altering leading digits
    neg = m < 0
    abs_m = -m if neg else m
    if abs_m.bit_length() > 270:
        s = str(abs_m)
        if len(s) > _MAX_MANT_DIGITS:
            shift = len(s) - _MAX_MANT_DIGITS
            trimmed = s[:_MAX_MANT_DIGITS].rstrip("0") or "0"
            shift += (len(s[:_MAX_MANT_DIGITS]) - len(trimmed))
            m = -int(trimmed) if neg else int(trimmed)
            e_int += shift
    return {"m": m, "e": e_int}


def big_from_string(raw: Any) -> Optional[BigSci]:
    if raw is None:
        return None
    txt = str(raw).strip()
    if not txt:
        return None

    m_pow10 = _POWER10_DISPLAY_RE.match(txt)
    if m_pow10:
        mant_raw = big_from_string(m_pow10.group(1))
        if not mant_raw:
            return None
        sign_e = -1 if m_pow10.group(2) == "-" else 1
        if m_pow10.group(3):
            exp_val = sign_e * (10.0 ** int(m_pow10.group(3)))
        else:
            exp_val = sign_e * float(m_pow10.group(4))
        return big_normalize({"m": mant_raw["m"], "e": float(mant_raw["e"]) + exp_val})

    s = re.sub(r"\s+", "", txt)
    if not s:
        return None
    s = s.replace("^", "e")
    m = _NUM_RE.match(s)
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    mant_str = m.group(2)
    exp_raw = m.group(3)
    exp: Union[int, float] = 0
    if exp_raw:
        try:
            f_exp = float(exp_raw)
            if not math.isfinite(f_exp):
                return None
            exp = int(f_exp) if abs(f_exp) <= MAX_SAFE_EXP and "." not in exp_raw else f_exp
        except ValueError:
            return None

    dot = mant_str.find(".")
    if dot >= 0:
        frac_len = len(mant_str) - dot - 1
        exp = (float(exp) if isinstance(exp, float) else exp) - frac_len
        mant_str = mant_str[:dot] + mant_str[dot + 1 :]
    mant_str = mant_str.lstrip("0") or "0"
    if len(mant_str) > _MAX_MANT_DIGITS and abs(exp) <= MAX_SAFE_EXP:
        extra = len(mant_str) - _MAX_MANT_DIGITS
        mant_str = mant_str[:_MAX_MANT_DIGITS]
        exp = exp + extra
    return big_normalize({"m": int(mant_str) * sign, "e": exp})


def big_from_number(n: Union[int, float]) -> Optional[BigSci]:
    try:
        if isinstance(n, float) and not math.isfinite(n):
            return None
    except TypeError:
        return None
    if isinstance(n, int):
        return big_normalize({"m": n, "e": 0})
    return big_from_string(repr(n))


def to_big(x: Any) -> BigSci:
    if x is None:
        return big_zero()
    if isinstance(x, dict) and "m" in x and "e" in x:
        try:
            m_val = int(x["m"])
            e_raw = x["e"]
            e_val: Union[int, float] = (
                float(e_raw)
                if (isinstance(e_raw, float) or abs(float(e_raw)) > MAX_SAFE_EXP)
                else int(e_raw)
            )
            return big_normalize({"m": m_val, "e": e_val})
        except Exception:
            return big_zero()
    if isinstance(x, (int, float)):
        return big_from_number(x) or big_zero()
    return big_from_string(str(x)) or big_zero()


def big_mul(a: Any, b: Any) -> BigSci:
    ba = to_big(a)
    bb = to_big(b)
    if ba["m"] == 0 or bb["m"] == 0:
        return big_zero()
    a_huge = abs(ba["e"]) > MAX_SAFE_EXP
    b_huge = abs(bb["e"]) > MAX_SAFE_EXP

    if a_huge or b_huge:
        if a_huge and b_huge:
            new_e = float(ba["e"]) + float(bb["e"])
            if math.isfinite(new_e):
                return big_normalize({"m": int(ba["m"]) * int(bb["m"]), "e": new_e})
            return big_normalize({"m": int(ba["m"]) * int(bb["m"]), "e": ba["e"]})
        huge = ba if a_huge else bb
        small = bb if a_huge else ba
        if small["e"] >= 0 and small["e"] < MAX_ABSORB_EXP:
            absorbed = int(small["m"]) * (10 ** int(round(small["e"])))
            return big_normalize({"m": int(huge["m"]) * absorbed, "e": huge["e"]})
        return big_normalize({"m": int(huge["m"]) * int(small["m"]), "e": huge["e"]})

    return big_normalize({"m": int(ba["m"]) * int(bb["m"]), "e": int(ba["e"]) + int(bb["e"])})


def big_add(a: Any, b: Any) -> BigSci:
    ba = to_big(a)
    bb = to_big(b)
    if ba["m"] == 0:
        return {"m": int(bb["m"]), "e": bb["e"]}
    if bb["m"] == 0:
        return {"m": int(ba["m"]), "e": ba["e"]}

    e = min(ba["e"], bb["e"])
    diff_a = ba["e"] - e
    diff_b = bb["e"] - e
    if diff_a > 30:
        return {"m": int(ba["m"]), "e": ba["e"]}
    if diff_b > 30:
        return {"m": int(bb["m"]), "e": bb["e"]}
    am = int(ba["m"]) * (10 ** int(diff_a))
    bm = int(bb["m"]) * (10 ** int(diff_b))
    return big_normalize({"m": am + bm, "e": int(e) if abs(e) <= MAX_SAFE_EXP else float(e)})


def big_is_zero(a: Any) -> bool:
    return to_big(a)["m"] == 0


def big_to_number(a: Any) -> float:
    ba = to_big(a)
    if ba["m"] == 0:
        return 0.0
    if abs(ba["e"]) > 308:
        return math.inf if ba["m"] > 0 else -math.inf
    try:
        return float(ba["m"]) * (10.0 ** float(ba["e"]))
    except OverflowError:
        return math.inf if ba["m"] > 0 else -math.inf


def _js_exp2(val: float) -> str:
    """Format float to match JS Number.toExponential(2) style (e.g. 1.23e+50)."""
    s = f"{val:.2e}"
    mant, exp_part = s.split("e")
    sign = exp_part[0]
    digits = exp_part[1:].lstrip("0") or "0"
    return f"{mant}e{sign}{digits}"


def big_to_display(a: Any) -> str:
    ba = to_big(a)
    if ba["m"] == 0:
        return "0"
    neg = ba["m"] < 0
    mant_str = str(abs(int(ba["m"])))
    digits = len(mant_str)
    exp = ba["e"]
    sci_exp = digits - 1 + exp

    if abs(exp) > MAX_SAFE_EXP:
        if digits <= 15:
            mant_disp = mant_str
        else:
            mant_disp = f"{mant_str[0]}.{mant_str[1:15]}e+{digits - 1}"
        log10 = math.log10(abs(float(exp)))
        if abs(log10 - round(log10)) < 1e-9:
            exp_disp = f"10^{int(round(log10))}"
        else:
            exp_disp = _js_exp2(abs(float(exp)))
        return f"{'-' if neg else ''}{mant_disp} × 10^{'-' if exp < 0 else ''}{exp_disp}"

    flat_len = (digits - int(sci_exp) + 1) if sci_exp < 0 else (int(sci_exp) + 1)
    if -5 <= sci_exp < 15 and flat_len <= 13:
        point_pos = digits + int(exp)
        if point_pos >= digits:
            return f"{'-' if neg else ''}{mant_str}{'0' * int(exp)}"
        if point_pos > 0:
            return f"{'-' if neg else ''}{mant_str[:point_pos]}.{mant_str[point_pos:]}"
        return f"{'-' if neg else ''}0.{'0' * (-point_pos)}{mant_str}"

    max_mant_digits = 15
    if digits == 1:
        mant_disp = mant_str
    elif digits <= max_mant_digits:
        mant_disp = f"{mant_str[0]}.{mant_str[1:]}"
    else:
        mant_disp = f"{mant_str[0]}.{mant_str[1:max_mant_digits]}"

    if abs(sci_exp) < 1e6:
        return f"{'-' if neg else ''}{mant_disp}e{'+' if sci_exp >= 0 else ''}{int(sci_exp)}"

    log10 = math.log10(abs(float(sci_exp)))
    if abs(log10 - round(log10)) < 1e-9:
        exp_disp = f"10^{int(round(log10))}"
    else:
        exp_disp = _js_exp2(abs(float(sci_exp)))
    return f"{'-' if neg else ''}{mant_disp}×10^{'-' if sci_exp < 0 else ''}{exp_disp}"


def big_to_storage(a: Any) -> Union[int, float, str]:
    s = big_to_display(a)
    try:
        if "×" not in s and "e" not in s:
            val = float(s)
            if val.is_integer() and abs(val) < 9007199254740992:
                return int(val)
            if math.isfinite(val) and abs(val) < 9007199254740992:
                return val
    except ValueError:
        pass
    return s


def big_pow(base: Any, exp: int) -> BigSci:
    if exp <= 0:
        return {"m": 1, "e": 0}
    if exp > 100000:
        exp = 100000
    result: BigSci = {"m": 1, "e": 0}
    b = to_big(base)
    e = int(exp)
    while e > 0:
        if e & 1:
            result = big_mul(result, b)
        b = big_mul(b, b)
        e >>= 1
    return result


def parse_number_expression(raw: Any) -> Optional[BigSci]:
    s = "" if raw is None else str(raw).strip()
    if not s:
        return None
    if "^" in s:
        parts = s.split("^")
        if len(parts) != 2:
            return None
        base = big_from_string(parts[0].strip())
        exp_big = big_from_string(parts[1].strip())
        if not base or not exp_big:
            return None
        if exp_big["e"] < 0:
            return None
        exp_num = big_to_number(exp_big)
        if not math.isfinite(exp_num) or exp_num < 0:
            return None
        if math.floor(exp_num) != exp_num or exp_num > 100000:
            return None
        return big_pow(base, int(exp_num))
    return big_from_string(s)


def parse_repetition_value(raw: Any) -> Dict[str, Any]:
    s = "" if raw is None else str(raw).strip()
    if not s:
        return {"sci": {"m": 1, "e": 0}, "num": 1.0, "scientific": False}
    stripped = re.sub(r"\s+", "", s)
    looks_sci = ("^" in stripped) or bool(re.search(r"[eE][+-]?\d+", stripped))
    v = parse_number_expression(s)
    if not v:
        return {"sci": {"m": 1, "e": 0}, "num": 1.0, "scientific": False}
    num = big_to_number(v)
    if not (num >= 1):
        v = {"m": 1, "e": 0}
        num = 1.0
    scientific = looks_sci or (math.isfinite(num) and abs(num) >= 1e15)
    return {"sci": v, "num": num, "scientific": scientific}


def iter_as_sci(it: Any) -> BigSci:
    if it is None:
        return {"m": 0, "e": 0}
    if isinstance(it, dict) and "m" in it and "e" in it:
        return to_big(it)
    if isinstance(it, dict) and "type" in it:
        return iter_as_sci(iter_from_json(it))
    if isinstance(it, (int, float)):
        return big_from_number(it) or {"m": 0, "e": 0}
    return big_from_string(str(it)) or {"m": 0, "e": 0}


def iter_display(it: Any) -> str:
    if isinstance(it, int):
        return str(it)
    return big_to_display(iter_as_sci(it))


def iter_add(it: Any, amount_sci: Any) -> IterVal:
    a = iter_as_sci(it)
    b = to_big(amount_sci)
    a_huge = abs(a["e"]) > MAX_SAFE_EXP
    b_huge = abs(b["e"]) > MAX_SAFE_EXP
    if a_huge and not b_huge:
        if 0 <= b["e"] < MAX_ABSORB_EXP:
            b_mant = int(b["m"]) * (10 ** int(round(b["e"])))
            result: BigSci = big_normalize({"m": int(a["m"]) + b_mant, "e": a["e"]})
        else:
            result = big_add(a, b)
    elif b_huge and not a_huge:
        result = b
    elif a_huge and b_huge:
        exp_diff = abs(float(a["e"]) - float(b["e"]))
        exp_scale = max(abs(float(a["e"])), 1.0)
        if exp_diff / exp_scale < 1e-6:
            result = big_normalize({"m": int(a["m"]) + int(b["m"]), "e": a["e"]})
        else:
            result = a if abs(float(a["e"])) >= abs(float(b["e"])) else b
    else:
        result = big_add(a, b)

    if isinstance(it, int) and 0 <= result["e"] < 15:
        try:
            n = int(result["m"]) * (10 ** int(result["e"]))
            if abs(n) < 10**15:
                return n
        except Exception:
            pass
    return result


def iter_to_json(it: Any) -> Dict[str, Any]:
    if isinstance(it, int):
        return {"type": "num", "val": it}
    if isinstance(it, dict) and "m" in it and "e" in it:
        e_val = it["e"]
        return {
            "type": "sci",
            "m": str(int(it["m"])),
            "e": float(e_val) if abs(e_val) > MAX_SAFE_EXP else int(e_val),
        }
    return {"type": "num", "val": 0}


def iter_from_json(data: Any) -> IterVal:
    if not isinstance(data, dict):
        return 0
    if data.get("type") == "num":
        try:
            return int(data.get("val", 0))
        except Exception:
            return 0
    if data.get("type") == "sci":
        try:
            m = int(data.get("m", "0"))
            e_raw = data.get("e", 0)
            e: Union[int, float] = (
                float(e_raw)
                if (isinstance(e_raw, float) or abs(float(e_raw)) > MAX_SAFE_EXP)
                else int(e_raw)
            )
            return big_normalize({"m": m, "e": e})
        except Exception:
            return 0
    return 0


def sanitize_hyper_state(state: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(state, dict):
        return None
    return {
        "base": str(state.get("base", "1")),
        "op": int(state.get("op", 3)),
        "iter": iter_to_json(state.get("iter", 0)),
    }


def restore_hyper_state(data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(data, dict):
        return None
    return {
        "base": str(data.get("base", "1")),
        "op": max(3, min(10, int(data.get("op", 3)))),
        "iter": iter_from_json(data.get("iter")),
    }


def format_hyper(state: Optional[Dict[str, Any]]) -> str:
    if not state:
        return ""
    op = int(state.get("op", 3))
    base = str(state.get("base", "1"))
    iter_str = iter_display(state.get("iter", 0))
    if op <= 3:
        return f"{base} ^ {iter_str}"
    return f"{base} {'↑' * (op - 2)} {iter_str}"


def parse_stored_hyper_text(stored: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(stored, str) or ("↑" not in stored and "^" not in stored):
        return None
    parts = stored.split(" ")
    if len(parts) != 3:
        return None
    base, sym, iter_raw = parts
    op = 3 if sym == "^" else (len(sym) + 2 if set(sym) == {"↑"} else 0)
    if op < 3 or op > 10:
        return None
    if any(ch in iter_raw for ch in ("e", "E", "×")):
        iter_val: IterVal = big_from_string(iter_raw) or 0
    else:
        try:
            iter_val = int(iter_raw)
        except ValueError:
            iter_val = big_from_string(iter_raw) or 0
    return {"base": base, "op": op, "iter": iter_val}


def resolve_turbo_batch_sci(value: str) -> BigSci:
    if value == "googolplex":
        return {"m": 1, "e": 1e100}
    if value == "googol":
        return {"m": 1, "e": 100}
    parsed = big_from_string(value)
    return parsed if parsed and parsed["m"] > 0 else {"m": 1, "e": 9}


def sci_rank(a: Any) -> Tuple[int, float, float]:
    """Comparable monotone rank tuple for arbitrary BigSci values."""
    ba = to_big(a)
    m = int(ba["m"])
    if m == 0:
        return (0, 0.0, 0.0)
    sign = 1 if m > 0 else -1
    ms = str(abs(m))
    sci_exp = float(len(ms) - 1) + float(ba["e"])
    lead = float(ms[0] + ("." + ms[1:12] if len(ms) > 1 else ""))
    return (sign, sci_exp * sign, lead * sign)


def mantra_entry_rank(entry: Dict[str, Any]) -> Tuple[Any, ...]:
    """Deterministic rank for Global DB Merge across hyper-ops and flat counts."""
    if not isinstance(entry, dict):
        return (0, 0, (0, 0.0, 0.0), "")
    hs = entry.get("hyperState")
    if not hs and isinstance(entry.get("count"), str):
        parsed_hs = parse_stored_hyper_text(entry.get("count"))
        if parsed_hs:
            hs = sanitize_hyper_state(parsed_hs)
    if isinstance(hs, dict):
        restored = restore_hyper_state(hs)
        if restored:
            it_sci = iter_as_sci(restored["iter"])
            return (1, int(restored["op"]), sci_rank(it_sci), str(restored["base"]))
    cnt = to_big(entry.get("count", 0))
    return (0, 0, sci_rank(cnt), "")


def merge_mc6_counter_states(local_raw: Optional[str], incoming_raw: Optional[str]) -> Optional[str]:
    """Smart-merge two JSON mc6_counter_state payloads preserving higher counts & daily maxes."""
    if not local_raw:
        return incoming_raw
    if not incoming_raw:
        return local_raw
    try:
        loc = json.loads(local_raw)
        inc = json.loads(incoming_raw)
        if not isinstance(loc, dict) or not isinstance(inc, dict):
            return local_raw
    except Exception:
        return local_raw

    merged_by_text: Dict[str, Dict[str, Any]] = {}
    for src in (loc.get("mantras") or [], inc.get("mantras") or []):
        if not isinstance(src, list):
            continue
        for item in src:
            if not isinstance(item, dict):
                continue
            txt = str(item.get("text") or "").strip()
            if not txt:
                continue
            existing = merged_by_text.get(txt)
            if not existing:
                merged_by_text[txt] = dict(item)
                continue
            best = dict(item if mantra_entry_rank(item) > mantra_entry_rank(existing) else existing)
            dc: Dict[str, float] = {}
            for dsrc in (existing.get("dailyCounts") or {}, item.get("dailyCounts") or {}):
                if isinstance(dsrc, dict):
                    for k, v in dsrc.items():
                        try:
                            val = float(v or 0)
                        except (TypeError, ValueError):
                            val = 0.0
                        if math.isfinite(val):
                            dc[str(k)] = max(dc.get(str(k), 0.0), val)
            best["dailyCounts"] = dc
            if not best.get("godImageDataUrl"):
                best["godImageDataUrl"] = existing.get("godImageDataUrl") or item.get("godImageDataUrl") or ""
            merged_by_text[txt] = best

    out = dict(loc)
    out["mantras"] = list(merged_by_text.values())
    if not out.get("activeMantra") and inc.get("activeMantra"):
        out["activeMantra"] = inc.get("activeMantra")
        out["activeCount"] = inc.get("activeCount", "0")
        out["hyperState"] = inc.get("hyperState")
    elif out.get("activeMantra") and out["activeMantra"] in merged_by_text:
        m_act = merged_by_text[out["activeMantra"]]
        out["activeCount"] = m_act.get("count", out.get("activeCount", "0"))
        if m_act.get("hyperState"):
            out["hyperState"] = m_act["hyperState"]
    for pref_key in (
        "customNumberValue",
        "perPressValue",
        "operationValue",
        "intervalMs",
        "turboSpeedValue",
        "turboBoostValue",
        "customKey",
    ):
        if not out.get(pref_key) and inc.get(pref_key):
            out[pref_key] = inc.get(pref_key)
    return json.dumps(out, ensure_ascii=False)


class HyperMantraEngine:
    """Stateful session controller for the Hyper Mantra Counter (mc6) workspace."""

    def __init__(self, state_dict: Optional[Dict[str, Any]] = None) -> None:
        self.active_mantra: str = ""
        self.count: BigSci = big_zero()
        self.hyper_state: Optional[Dict[str, Any]] = None
        self.mantras: List[Dict[str, Any]] = []
        self.custom_number_value: str = ""
        self.per_press_value: str = "1"
        self.operation_value: int = 1
        self.interval_ms: str = "1000"
        self.turbo_speed_value: str = "1000000000"
        self.turbo_boost_value: int = 10
        self.turbo_enabled: bool = False
        self.custom_key: str = ""
        self.local_theme: str = "follow_suite"
        self.auto_repeat_state: Optional[Dict[str, Any]] = None
        if state_dict:
            self.load_dict(state_dict)

    def _find_mantra(self, text: str) -> Optional[Dict[str, Any]]:
        for m in self.mantras:
            if m.get("text") == text:
                return m
        return None

    def load_dict(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        self.active_mantra = str(data.get("activeMantra") or "")
        self.mantras = [dict(m) for m in (data.get("mantras") or []) if isinstance(m, dict) and m.get("text")]
        self.hyper_state = restore_hyper_state(data.get("hyperState"))
        if self.hyper_state:
            self.count = big_zero()
        else:
            self.count = to_big(data.get("activeCount", 0))
        self.custom_number_value = str(data.get("customNumberValue") or "")
        self.per_press_value = str(data.get("perPressValue") or "1")
        try:
            self.operation_value = max(1, min(10, int(data.get("operationValue") or 1)))
        except Exception:
            self.operation_value = 1
        self.interval_ms = str(data.get("intervalMs") or "1000")
        self.turbo_speed_value = str(data.get("turboSpeedValue") or "1000000000")
        try:
            self.turbo_boost_value = max(1, int(data.get("turboBoostValue") or 10))
        except Exception:
            self.turbo_boost_value = 10
        self.turbo_enabled = bool(data.get("turboEnabled", False))
        self.custom_key = str(data.get("customKey") or "")
        self.local_theme = str(data.get("localTheme") or "follow_suite")
        ar = data.get("autoRepeatState")
        self.auto_repeat_state = dict(ar) if isinstance(ar, dict) and ar.get("startedAt") else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "activeMantra": self.active_mantra,
            "activeCount": format_hyper(self.hyper_state) if self.hyper_state else big_to_storage(self.count),
            "hyperState": sanitize_hyper_state(self.hyper_state),
            "mantras": [dict(m) for m in self.mantras],
            "customNumberValue": self.custom_number_value,
            "perPressValue": self.per_press_value,
            "operationValue": str(self.operation_value),
            "intervalMs": str(self.interval_ms),
            "turboSpeedValue": str(self.turbo_speed_value),
            "turboBoostValue": str(self.turbo_boost_value),
            "turboEnabled": bool(self.turbo_enabled),
            "customKey": self.custom_key,
            "localTheme": self.local_theme,
            "autoRepeatState": dict(self.auto_repeat_state) if self.auto_repeat_state else None,
        }

    def set_mantra(self, text: str) -> bool:
        clean = str(text or "").strip()
        if not clean:
            return False
        self.active_mantra = clean
        self.count = big_zero()
        self.hyper_state = None
        if not self._find_mantra(clean):
            self.mantras.append(
                {
                    "text": clean,
                    "count": 0,
                    "hyperState": None,
                    "dailyCounts": {},
                    "godImageDataUrl": "",
                }
            )
        self.sync_active_to_history()
        return True

    def load_mantra(self, text: str) -> bool:
        entry = self._find_mantra(text)
        if not entry:
            return False
        self.active_mantra = text
        hs = restore_hyper_state(entry.get("hyperState"))
        if not hs and isinstance(entry.get("count"), str):
            hs = parse_stored_hyper_text(entry.get("count"))
        if hs:
            self.hyper_state = hs
            self.count = big_zero()
            self.operation_value = hs["op"]
        else:
            self.hyper_state = None
            self.count = to_big(entry.get("count", 0))
        return True

    def delete_mantra(self, text: str) -> None:
        self.mantras = [m for m in self.mantras if m.get("text") != text]
        if self.active_mantra == text:
            if self.mantras:
                self.load_mantra(self.mantras[0]["text"])
            else:
                self.active_mantra = ""
                self.count = big_zero()
                self.hyper_state = None

    def set_god_image(self, data_url: str, target_mantra: Optional[str] = None) -> None:
        target = target_mantra or self.active_mantra
        entry = self._find_mantra(target)
        if entry:
            entry["godImageDataUrl"] = data_url or ""

    def get_active_god_image(self) -> str:
        entry = self._find_mantra(self.active_mantra)
        return str(entry.get("godImageDataUrl") or "") if entry else ""

    def sync_active_to_history(self) -> None:
        if not self.active_mantra:
            return
        entry = self._find_mantra(self.active_mantra)
        if not entry:
            entry = {
                "text": self.active_mantra,
                "count": 0,
                "hyperState": None,
                "dailyCounts": {},
                "godImageDataUrl": "",
            }
            self.mantras.append(entry)
        entry["hyperState"] = sanitize_hyper_state(self.hyper_state)
        entry["count"] = format_hyper(self.hyper_state) if self.hyper_state else big_to_storage(self.count)

    def add_daily_count(self, amount: float, date_str: Optional[str] = None) -> None:
        if not self.active_mantra:
            return
        amt = float(amount or 1.0)
        if not math.isfinite(amt) or abs(amt) > 1e15:
            amt = 1e15
        today = date_str or datetime.date.today().isoformat()
        entry = self._find_mantra(self.active_mantra)
        if not entry:
            return
        dc = entry.setdefault("dailyCounts", {})
        dc[today] = float(dc.get(today, 0.0) or 0.0) + amt

    def apply_single_repeat(self, date_str: Optional[str] = None) -> bool:
        if not self.active_mantra:
            return False
        op = int(self.operation_value)
        raw = str(self.per_press_value or "1")
        parsed = parse_repetition_value(raw)
        reps = parsed["sci"]

        if op >= 3:
            if not self.hyper_state or self.hyper_state.get("base") != raw or self.hyper_state.get("op") != op:
                self.hyper_state = {"base": raw, "op": op, "iter": 1}
            else:
                self.hyper_state["iter"] = iter_add(self.hyper_state["iter"], {"m": 1, "e": 0})
            self.count = big_zero()
        elif op == 2:
            self.hyper_state = None
            self.count = big_mul(self.count, reps)
        else:
            self.hyper_state = None
            self.count = big_add(self.count, reps)

        self.sync_active_to_history()
        daily_amt = float(parsed["num"]) if math.isfinite(float(parsed["num"])) else 1.0
        self.add_daily_count(min(daily_amt, 1e15), date_str=date_str)
        return True

    def apply_turbo_tick(self, boosting: bool = False) -> None:
        if not self.active_mantra:
            return
        op = int(self.operation_value)
        raw = str(self.per_press_value or "1")
        parsed = parse_repetition_value(raw)
        reps = parsed["sci"]
        batch_sci = resolve_turbo_batch_sci(self.turbo_speed_value)
        boost_factor = max(1, int(self.turbo_boost_value)) if boosting else 1

        if op >= 3:
            if not self.hyper_state or self.hyper_state.get("base") != raw or self.hyper_state.get("op") != op:
                self.hyper_state = {"base": raw, "op": op, "iter": 0}
            eff = big_mul(batch_sci, big_from_number(boost_factor)) if boost_factor > 1 else batch_sci
            self.hyper_state["iter"] = iter_add(self.hyper_state["iter"], eff)
            self.count = big_zero()
        elif op == 2:
            self.hyper_state = None
            exp = min(100 * boost_factor, 100000)
            mult = big_pow(reps, exp)
            self.count = big_mul(self.count, mult)
        else:
            self.hyper_state = None
            eff_batch = big_mul(batch_sci, big_from_number(boost_factor)) if boost_factor > 1 else batch_sci
            addend = big_mul(reps, eff_batch)
            self.count = big_add(self.count, addend)

    def credit_turbo_stop_daily(self, frames: int, date_str: Optional[str] = None) -> None:
        if not self.active_mantra or frames <= 0:
            return
        batch_sci = resolve_turbo_batch_sci(self.turbo_speed_value)
        batch_num = big_to_number(batch_sci)
        if not math.isfinite(batch_num) or batch_num > 1e10:
            batch_num = 1e10
        inc = min(float(frames) * batch_num, 1e15)
        self.add_daily_count(inc, date_str=date_str)
        self.sync_active_to_history()

    def apply_batch_ticks(self, n_ticks: int, op: int, raw: str) -> None:
        if n_ticks <= 0:
            return
        parsed = parse_repetition_value(raw)
        reps = parsed["sci"]
        if op >= 3:
            if not self.hyper_state or self.hyper_state.get("base") != raw or self.hyper_state.get("op") != op:
                self.hyper_state = {"base": raw, "op": op, "iter": 0}
            self.hyper_state["iter"] = iter_add(self.hyper_state["iter"], big_from_number(n_ticks))
            self.count = big_zero()
        elif op == 2:
            self.hyper_state = None
            exp = min(int(n_ticks), 100000)
            self.count = big_mul(self.count, big_pow(reps, exp))
        else:
            self.hyper_state = None
            total_add = big_mul(reps, big_from_number(n_ticks))
            self.count = big_add(self.count, total_add)
        self.sync_active_to_history()

    def reconcile_auto_repeat(self, now_ms: float) -> int:
        """Apply missed wall-clock Auto-Repeat ticks capped at CATCHUP_CAP."""
        ar = self.auto_repeat_state
        if not ar:
            return 0
        try:
            started = float(ar.get("startedAt", 0))
            interval = max(0.001, float(ar.get("intervalMs", 1000)))
            applied = int(ar.get("applied", 0))
            op = int(ar.get("op", self.operation_value))
            raw = str(ar.get("raw", self.per_press_value or "1"))
        except Exception:
            return 0
        expected = int(max(0.0, now_ms - started) // interval)
        missed = expected - applied
        if missed <= 0:
            return 0
        actual = min(missed, CATCHUP_CAP)
        self.apply_batch_ticks(actual, op=op, raw=raw)
        ar["applied"] = expected
        return actual

    def reset_count(self, now_ms: Optional[float] = None) -> None:
        self.count = big_zero()
        self.hyper_state = None
        if self.auto_repeat_state and now_ms is not None:
            self.auto_repeat_state["startedAt"] = now_ms
            self.auto_repeat_state["applied"] = 0
        self.sync_active_to_history()

    def display_count(self) -> str:
        if self.hyper_state:
            return format_hyper(self.hyper_state)
        return big_to_display(self.count)

    def display_perceived(self) -> str:
        base = self.display_count()
        cn = self.custom_number_value.strip()
        return f"Counts Done: {base} × {cn}" if cn else f"Counts Done: {base}"

    def query_history(
        self,
        search_text: str = "",
        from_date: str = "",
        to_date: str = "",
    ) -> List[Dict[str, Any]]:
        """Filter mantras and dailyCounts by substring and YYYY-MM-DD bounds."""
        q = (search_text or "").strip().lower()
        rows: List[Dict[str, Any]] = []
        for m in self.mantras:
            name = str(m.get("text") or "")
            if q and q not in name.lower():
                continue
            dc = m.get("dailyCounts") or {}
            filtered_days: List[Tuple[str, float]] = []
            for d, val in sorted(dc.items()):
                if from_date and d < from_date:
                    continue
                if to_date and d > to_date:
                    continue
                try:
                    filtered_days.append((d, float(val or 0.0)))
                except (TypeError, ValueError):
                    pass
            if (from_date or to_date) and not filtered_days:
                continue
            range_total = sum(v for _, v in filtered_days)
            hs = restore_hyper_state(m.get("hyperState"))
            if not hs and isinstance(m.get("count"), str):
                hs = parse_stored_hyper_text(m.get("count"))
            display_total = format_hyper(hs) if hs else big_to_display(to_big(m.get("count", 0)))
            rows.append(
                {
                    "text": name,
                    "display_count": display_total,
                    "range_total": range_total,
                    "days": filtered_days,
                }
            )
        return rows


MC6_MILESTONE_TIERS: List[Dict[str, Any]] = [
    {"id": "mala_108", "key": "108", "label": "108 (1 Mala)", "threshold": {"m": 108, "e": 0}},
    {"id": "sahasra_1k", "key": "1000", "label": "1,000 (Sahasra)", "threshold": {"m": 1, "e": 3}},
    {"id": "laksh_100k", "key": "100000", "label": "1,00,000 (Laksh)", "threshold": {"m": 1, "e": 5}},
    {"id": "crore_10m", "key": "10000000", "label": "1,00,00,000 (Crore)", "threshold": {"m": 1, "e": 7}},
    {"id": "googol", "key": "googol", "label": "Googol (10^100)", "threshold": {"m": 1, "e": 100}},
]


def _entry_effective_sci_rank(entry: Any) -> Tuple[int, float, float]:
    """Compute comparable monotone rank tuple for flat BigSci or hyperState mantra entries."""
    if not isinstance(entry, dict):
        return sci_rank(to_big(entry))
    raw_hs = entry.get("hyperState")
    hs: Optional[Dict[str, Any]] = None
    if isinstance(raw_hs, dict):
        raw_iter = raw_hs.get("iter")
        if isinstance(raw_iter, (int, float)) or (isinstance(raw_iter, dict) and "m" in raw_iter):
            hs = {
                "base": str(raw_hs.get("base", "1")),
                "op": max(3, min(10, int(raw_hs.get("op", 3)))),
                "iter": raw_iter,
            }
        else:
            hs = restore_hyper_state(raw_hs)
    if not hs and isinstance(entry.get("count"), str):
        hs = parse_stored_hyper_text(entry.get("count"))
    if hs:
        op = int(hs.get("op") or 1)
        base_sci = parse_number_expression(hs.get("base")) or to_big(1)
        it_sci = iter_as_sci(hs.get("iter"))
        it_rank = sci_rank(it_sci)
        if it_rank[0] <= 0:
            return (0, 0.0, 0.0)
        if it_rank == (1, 0.0, 1.0):
            return sci_rank(base_sci)
        base_num = big_to_number(base_sci)
        it_num = big_to_number(it_sci)
        if base_num <= 1.0:
            return sci_rank(base_sci)
        if op == 3:
            if not math.isfinite(it_num) or it_num > 10_000:
                log10_v = it_num * math.log10(max(1.000001, base_num)) if math.isfinite(it_num) else 1e100
                return (1, log10_v, 1.0)
            return sci_rank(big_pow(base_sci, int(it_num)))
        if op == 4:
            if math.isfinite(it_num) and it_num == 2:
                if base_num <= 1000:
                    return sci_rank(big_pow(base_sci, int(base_num)))
                return (1, base_num * math.log10(base_num), 1.0)
            if math.isfinite(it_num) and base_num == 2.0 and it_num == 3:
                return sci_rank(to_big(16))
            if math.isfinite(it_num) and base_num == 2.0 and it_num == 4:
                return sci_rank(to_big(65536))
            if math.isfinite(it_num) and base_num == 3.0 and it_num == 3:
                return sci_rank(big_pow(to_big(3), 27))
            return (1, 1e100, 1.0)
        if math.isfinite(it_num) and op == 5 and base_num == 2.0 and it_num == 3:
            return sci_rank(to_big(65536))
        return (1, 1e100, 1.0)
    return sci_rank(to_big(entry.get("count", 0)))


def compute_unlocked_milestones(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return unlocked MC6 milestone tiers (108 up to Googol 10^100) for a mantra entry."""
    rank = _entry_effective_sci_rank(entry)
    unlocked: List[Dict[str, Any]] = []
    for tier in MC6_MILESTONE_TIERS:
        if rank >= sci_rank(tier["threshold"]):
            item = dict(tier)
            item["unlocked"] = True
            unlocked.append(item)
    return unlocked


def _format_eta_duration(seconds: float) -> str:
    if seconds <= 0:
        return "0s"
    if seconds < 60:
        return f"{seconds:.1f}s" if seconds < 10 else f"{int(round(seconds))}s"
    mins, secs = divmod(int(round(seconds)), 60)
    if mins < 60:
        return f"{mins}m {secs}s"
    hours, mins = divmod(mins, 60)
    if hours < 24:
        return f"{hours}h {mins:02d}m"
    days, hours = divmod(hours, 24)
    if days < 36500:
        return f"{days}d {hours}h"
    return f"{days / 365.25:.1e}y"


def compute_rate_eta(
    recent_deltas: List[Any],
    remaining_big: Any,
) -> Dict[str, Any]:
    """Compute live ops/sec and ETA to target from (dt_sec, delta) samples & BigSci remaining."""
    total_dt = 0.0
    total_delta = big_zero()
    for sample in recent_deltas or []:
        if isinstance(sample, dict):
            dt_raw, d_raw = sample.get("dt", 0.0), sample.get("delta", 0)
        elif isinstance(sample, (tuple, list)) and len(sample) >= 2:
            dt_raw, d_raw = sample[0], sample[1]
        else:
            continue
        try:
            dt_val = float(dt_raw or 0.0)
        except (TypeError, ValueError):
            dt_val = 0.0
        if not math.isfinite(dt_val) or dt_val <= 0.0:
            continue
        d_sci = to_big(d_raw)
        if d_sci["m"] <= 0:
            continue
        total_dt += dt_val
        total_delta = big_add(total_delta, d_sci)

    if total_dt <= 0.0 or big_is_zero(total_delta):
        return {
            "ops_per_sec": 0.0,
            "ops_per_sec_sci": big_zero(),
            "ops_per_sec_display": "0/s",
            "eta_seconds": None,
            "eta_display": "—",
        }

    inv_dt = big_from_number(1.0 / total_dt) or {"m": 1, "e": 0}
    rate_sci = big_mul(total_delta, inv_dt)
    ops_num = big_to_number(rate_sci)
    rate_disp = f"{big_to_display(rate_sci)}/s"

    rem_sci = to_big(remaining_big)
    if rem_sci["m"] <= 0:
        return {
            "ops_per_sec": ops_num,
            "ops_per_sec_sci": rate_sci,
            "ops_per_sec_display": rate_disp,
            "eta_seconds": 0.0,
            "eta_display": "0s",
        }

    _, rem_log10, rem_lead = sci_rank(rem_sci)
    _, rate_log10, rate_lead = sci_rank(rate_sci)
    log10_eta = (rem_log10 + math.log10(max(1.0, rem_lead))) - (rate_log10 + math.log10(max(1.0, rate_lead)))
    if log10_eta > 15.0:
        return {
            "ops_per_sec": ops_num,
            "ops_per_sec_sci": rate_sci,
            "ops_per_sec_display": rate_disp,
            "eta_seconds": None,
            "eta_display": f"~1e+{int(round(log10_eta))}s",
        }
    eta_sec = max(0.0, 10.0 ** log10_eta)
    return {
        "ops_per_sec": ops_num,
        "ops_per_sec_sci": rate_sci,
        "ops_per_sec_display": rate_disp,
        "eta_seconds": eta_sec,
        "eta_display": _format_eta_duration(eta_sec),
    }


def export_mc6_snapshot_to_textwriter(
    db: Any,
    engine_or_entry: Any,
    note_title: str = "MC6 Practice Journal",
) -> Dict[str, Any]:
    """Append an active MC6 mantra & milestone snapshot into Text Writer (`textwriter_notes_json`)."""
    if db is None:
        raise ValueError("Database is required to export MC6 journal snapshot.")

    if isinstance(engine_or_entry, HyperMantraEngine):
        engine_or_entry.sync_active_to_history()
        mantra_name = engine_or_entry.active_mantra or "Untitled Mantra"
        entry = engine_or_entry._find_mantra(engine_or_entry.active_mantra) or {
            "text": mantra_name,
            "count": format_hyper(engine_or_entry.hyper_state)
            if engine_or_entry.hyper_state
            else big_to_storage(engine_or_entry.count),
            "hyperState": sanitize_hyper_state(engine_or_entry.hyper_state),
            "dailyCounts": {},
        }
        display_cnt = engine_or_entry.display_count()
        perceived = engine_or_entry.display_perceived()
    elif isinstance(engine_or_entry, dict):
        entry = dict(engine_or_entry)
        mantra_name = str(entry.get("text") or "Untitled Mantra")
        hs = restore_hyper_state(entry.get("hyperState"))
        display_cnt = format_hyper(hs) if hs else big_to_display(to_big(entry.get("count", 0)))
        perceived = f"Counts Done: {display_cnt}"
    else:
        raise TypeError("Expected HyperMantraEngine or mantra entry dict.")

    unlocked = compute_unlocked_milestones(entry)
    tier_text = ", ".join(m["label"] for m in unlocked) if unlocked else "None yet"
    today_iso = datetime.date.today().isoformat()
    today_total = float((entry.get("dailyCounts") or {}).get(today_iso, 0.0) or 0.0)
    ts_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    try:
        cnt_num = float(display_cnt)
        pretty_cnt = f"{int(cnt_num):,}" if cnt_num.is_integer() and abs(cnt_num) < 1e15 else display_cnt
    except Exception:
        pretty_cnt = display_cnt

    snapshot = (
        f"## 🕉️ {mantra_name} — {ts_str}\n"
        f"- **Count:** {pretty_cnt} ({perceived})\n"
        f"- **Today ({today_iso}):** {int(round(today_total)):,}\n"
        f"- **Unlocked Milestones:** {tier_text}\n"
    )

    notes: List[Dict[str, Any]] = []
    raw_notes = db.get_setting("textwriter_notes_json", "")
    if raw_notes:
        try:
            parsed = json.loads(raw_notes)
            if isinstance(parsed, list):
                notes = [dict(n) for n in parsed if isinstance(n, dict)]
        except Exception:
            notes = []
    if not notes:
        legacy = db.get_setting("textwriter_draft", "")
        if legacy:
            notes.append({"id": uuid.uuid4().hex[:10], "title": "Note 1", "content": legacy, "is_locked": False})

    target_idx = -1
    for i, tab in enumerate(notes):
        if str(tab.get("title") or "") == note_title and not bool(tab.get("is_locked")):
            target_idx = i
            break

    if target_idx >= 0:
        existing = str(notes[target_idx].get("content") or "").rstrip()
        notes[target_idx]["content"] = (existing + "\n\n" + snapshot) if existing else snapshot
    else:
        notes.append(
            {
                "id": uuid.uuid4().hex[:10],
                "title": note_title,
                "content": f"# {note_title}\n\n{snapshot}",
                "is_locked": False,
            }
        )
        target_idx = len(notes) - 1

    db.set_setting("textwriter_notes_json", json.dumps(notes, ensure_ascii=False))
    return {"title": note_title, "tab_index": target_idx, "snapshot": snapshot}

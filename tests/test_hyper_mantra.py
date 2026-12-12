"""Unit and GUI tests for Hyper Mantra Counter (mc6) and SQLite smart merge."""

from __future__ import annotations

import json
import os
import urllib.parse

import pytest
from PySide6.QtWidgets import QApplication

from core.database import JobDatabase
from core.hyper_mantra_engine import (
    CATCHUP_CAP,
    HyperMantraEngine,
    big_add,
    big_from_string,
    big_mul,
    big_pow,
    big_to_display,
    format_hyper,
    merge_mc6_counter_states,
    parse_repetition_value,
    resolve_turbo_batch_sci,
)
from gui.tab_hyper_mantra import HyperMantraWorkspace


def _app():
    return QApplication.instance() or QApplication([])


def test_mc6_bignum_hyper_ops_and_googolplex():
    a = big_from_string("125")
    b = big_from_string("875")
    assert big_to_display(big_add(a, b)) == "1000"
    assert big_to_display(big_mul(a, "1e20")) == "1.25e+22"

    # Large power & Googolplex
    p = big_pow({"m": 2, "e": 0}, 1000)
    assert "e+" in big_to_display(p)
    g = resolve_turbo_batch_sci("googol")
    gp = resolve_turbo_batch_sci("googolplex")
    assert "e+100" in big_to_display(g)
    assert "10^10^100" in big_to_display(gp)

    # Repetition parser supports base^exp
    rep = parse_repetition_value("10^6")
    assert rep["num"] == 1_000_000.0
    assert format_hyper({"base": "3", "op": 4, "iter": 5}) == "3 ↑↑ 5"
    assert format_hyper({"base": "2", "op": 10, "iter": 1}) == "2 ↑↑↑↑↑↑↑↑ 1"


def test_mc6_engine_ops_turbo_catchup_and_history():
    eng = HyperMantraEngine()
    assert eng.set_mantra("Om")
    eng.operation_value = 4  # Tetration
    eng.per_press_value = "3"
    eng.apply_single_repeat(date_str="2026-12-11")
    assert eng.display_count() == "3 ↑↑ 1"

    # Turbo + boost
    eng.turbo_speed_value = "googolplex"
    eng.turbo_boost_value = 10
    eng.apply_turbo_tick(boosting=True)
    assert "10^10^100" in eng.display_count()
    eng.credit_turbo_stop_daily(frames=5, date_str="2026-12-11")

    # Wall-clock catch-up caps cleanly at CATCHUP_CAP
    eng.operation_value = 1
    eng.per_press_value = "2"
    eng.hyper_state = None
    eng.count = {"m": 0, "e": 0}
    eng.auto_repeat_state = {"startedAt": 0.0, "intervalMs": 1.0, "op": 1, "raw": "2", "applied": 0}
    missed = eng.reconcile_auto_repeat(now_ms=float(CATCHUP_CAP * 2))
    assert missed == CATCHUP_CAP
    assert big_to_display(eng.count) == str(CATCHUP_CAP * 2)

    # History search + date filtering
    rows = eng.query_history(search_text="om", from_date="2026-12-01", to_date="2026-12-31")
    assert len(rows) == 1
    assert rows[0]["range_total"] > 0
    assert eng.query_history(search_text="missing") == []


def test_mc6_sqlite_smart_merge(tmp_path):
    db1 = JobDatabase(str(tmp_path / "main.db"))
    db2 = JobDatabase(str(tmp_path / "incoming.db"))

    e1 = HyperMantraEngine()
    e1.set_mantra("Om")
    e1.apply_single_repeat(date_str="2026-12-10")
    e1.mantras[0]["dailyCounts"]["2026-12-10"] = 10

    e2 = HyperMantraEngine()
    e2.set_mantra("Om")
    e2.operation_value = 4
    e2.apply_single_repeat(date_str="2026-12-10")
    e2.mantras[0]["dailyCounts"]["2026-12-10"] = 250
    e2.set_mantra("Shivoham")
    e2.apply_single_repeat(date_str="2026-12-11")

    db1.set_setting("mc6_counter_state", json.dumps(e1.to_dict()))
    db2.set_setting("mc6_counter_state", json.dumps(e2.to_dict()))

    backup_p = str(tmp_path / "inc_export.db")
    db2.export_global_db(backup_p)
    db1.import_global_database(backup_p, merge_mode="merge", create_safety_backup=True)

    merged_raw = json.loads(db1.get_setting("mc6_counter_state"))
    assert isinstance(merged_raw, dict)
    by_name = {m["text"]: m for m in merged_raw["mantras"]}
    assert set(by_name.keys()) == {"Om", "Shivoham"}
    # Tetration ranked higher than op=1 flat count 1, and daily max=250 won
    assert "↑↑" in str(by_name["Om"]["count"])
    assert by_name["Om"]["dailyCounts"]["2026-12-10"] == 250.0
    db1.close()
    db2.close()


def test_mc6_workspace_gui_lock_and_persistence(tmp_path):
    _app()
    db = JobDatabase(str(tmp_path / "gui_mc6.db"))
    ws = HyperMantraWorkspace(db)
    ws.edit_mantra.setText("Gayatri")
    ws._on_set_mantra()
    assert ws.engine.active_mantra == "Gayatri"

    ws._on_repeat_pressed()
    ws._on_repeat_released()
    assert ws.lbl_count_display.text() == "1"

    # Right-click Repeat transitions: Idle -> Locked Turbo -> Normal -> Turbo
    ws._on_repeat_right_click()
    assert ws._repeat_lock_mode == "turbo"
    ws._on_repeat_right_click()
    assert ws._repeat_lock_mode == "normal"

    ws._on_custom_key_captured("F8")
    assert ws.edit_custom_key.text() == "F8"
    ws.flush_to_db()

    ws2 = HyperMantraWorkspace(db)
    assert ws2.engine.active_mantra == "Gayatri"
    assert ws2.engine.custom_key == "F8"
    ws._stop_all_auto_repeat(flush=False)
    ws2._stop_all_auto_repeat(flush=False)
    db.close()

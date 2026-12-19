"""Automated unit & PySide6 GUI tests for Mantra Jaap workspace & engine."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.database import JobDatabase
from core.mantra_jaap_engine import (
    active_mantra,
    active_session,
    add_physical_malas,
    compute_mala_progress,
    compute_suite_summary,
    create_mantra,
    create_session,
    create_starter_state,
    delete_mantra,
    delete_session,
    export_backup_json,
    increment_jaap,
    load_state_from_db,
    reset_active_session,
    save_state_to_db,
    switch_mantra,
    switch_session,
    undo_last_action,
    validate_and_import_backup,
)
from gui.main_window import MainWindow
from gui.tab_mantra_jaap import PhysicalMalaDialog, _encode_deity_image_data_uri, _pixmap_from_data_uri


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_mantra_engine_counting_malas_undo_and_isolation():
    state = create_starter_state()
    assert len(state["mantras"]) == 1
    assert active_mantra(state)["name"] == "My first mantra"

    # Add second mantra & switch
    m2 = create_mantra(state, "Gayatri Mantra", "Om Bhur Bhuvah Svah")
    assert len(state["mantras"]) == 2
    assert active_mantra(state)["id"] == m2["id"]

    # Digital taps through 108 mala boundary + undo at boundary
    completed_events = 0
    for _ in range(108):
        _, done_now = increment_jaap(m2)
        if done_now:
            completed_events += 1
    assert completed_events == 1
    assert m2["count"] == 108

    ok, msg = undo_last_action(m2)
    assert ok is True
    assert m2["count"] == 107
    prog = compute_mala_progress(m2)
    assert prog["completed_malas"] == 0
    assert prog["current_in_mala"] == 107

    # High count scaling (10,000)
    for _ in range(107, 10000):
        increment_jaap(m2)
    prog_10k = compute_mala_progress(m2)
    assert prog_10k["completed_malas"] == 92
    assert prog_10k["current_in_mala"] == 64

    # Session isolation
    s2 = create_session(m2, "Evening Practice")
    assert m2["count"] == 0
    assert m2["sessions"][0]["count"] == 10000

    # Physical mala entry + unified digital & physical tracking
    for _ in range(5):
        increment_jaap(m2)
    added, new_tot = add_physical_malas(m2, 2)
    assert added == 216
    assert new_tot == 221
    prog_u = compute_mala_progress(m2)
    assert prog_u["digital_count"] == 5
    assert prog_u["physical_count"] == 216
    assert prog_u["physical_malas"] == 2
    assert prog_u["completed_malas"] == 2
    assert prog_u["current_in_mala"] == 5

    # Smart undo reverts entire physical mala
    ok, undo_msg = undo_last_action(m2)
    assert ok is True and "physical mala" in undo_msg
    assert m2["count"] == 5
    assert m2["physicalCount"] == 0
    assert m2["physicalMalas"] == 0

    # Switch back to Session 1 and confirm isolation
    switch_session(m2, m2["sessions"][0]["id"])
    assert m2["count"] == 10000

    # Reset preserves history while zeroing counts (respecting 2000-entry retention cap)
    reset_active_session(m2)
    assert m2["count"] == 0
    assert m2["history"][0]["type"] == "reset"
    assert len(m2["history"]) == 2000

    # Delete guards
    ok_del_s, _ = delete_session(m2, s2["id"])
    assert ok_del_s is True
    ok_del_only_s, _ = delete_session(m2, m2["activeSessionId"])
    assert ok_del_only_s is False

    switch_mantra(state, "starter")
    ok_del_m, _ = delete_mantra(state, m2["id"])
    assert ok_del_m is True
    ok_del_only_m, _ = delete_mantra(state, "starter")
    assert ok_del_only_m is False


def test_sqlite_persistence_and_android_backup_compatibility(tmp_path):
    db_file = str(tmp_path / "mantra_persist.db")
    db1 = JobDatabase(db_file)
    st = load_state_from_db(db1)
    m = active_mantra(st)
    m["text"] = "Om Namo Narayanaya"
    add_physical_malas(m, 3)
    increment_jaap(m)
    save_state_to_db(db1, st)
    db1.close()

    # Reopen from disk to prove SQLite persistence
    db2 = JobDatabase(db_file)
    reloaded = load_state_from_db(db2)
    rm = active_mantra(reloaded)
    assert rm["text"] == "Om Namo Narayanaya"
    assert rm["count"] == 325
    assert rm["physicalCount"] == 324
    assert rm["physicalMalas"] == 3
    db2.close()

    # Validate importing a backup exported from Android Capacitor app schema
    android_sample = {
        "activeId": "droid-1",
        "mantras": [
            {
                "id": "droid-1",
                "name": "Shri Narasimha Mantra",
                "text": "Ugram Veeram Maha Vishnum",
                "image": "",
                "count": 500,
                "physicalCount": 432,
                "physicalMalas": 4,
                "malaSize": 108,
                "malaEnabled": True,
                "vibrationEnabled": True,
                "sessions": [
                    {
                        "id": "s-droid",
                        "name": "Morning",
                        "count": 500,
                        "physicalCount": 432,
                        "physicalMalas": 4,
                    }
                ],
                "activeSessionId": "s-droid",
                "history": [],
            }
        ],
    }
    imported = validate_and_import_backup(json.dumps(android_sample))
    assert imported["activeId"] == "droid-1"
    summary = compute_suite_summary(imported)
    assert summary["totals"] == 500
    exported_str = export_backup_json(imported)
    assert '"physicalMalas": 4' in exported_str


def test_deity_image_resize_encode_and_decode(qapp, tmp_path):
    img_path = tmp_path / "large_deity.png"
    img = QImage(1200, 900, QImage.Format_RGB32)
    img.fill(Qt.darkYellow)
    assert img.save(str(img_path), "PNG")

    uri = _encode_deity_image_data_uri(str(img_path))
    assert uri.startswith("data:image/jpeg;base64,")
    pix = _pixmap_from_data_uri(uri, 136)
    assert pix is not None and not pix.isNull()
    assert pix.width() == 136 and pix.height() == 136


def test_mantra_jaap_gui_and_welcome_integration(qapp, tmp_path):
    db_path = str(tmp_path / "gui_mantra.db")
    win = MainWindow(db_path=db_path)

    # Launch from Welcome Screen 5th card
    assert win.welcome_screen.btn_open_mantrajaap is not None
    win.welcome_screen.btn_open_mantrajaap.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "mantrajaap"

    mj = win.mantra_workspace
    mj.btn_count.click()
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "1"

    # Real Qt Key_Space when typing inside mantra text inserts a space without incrementing count
    from PySide6.QtTest import QTest
    win.show()
    win.activateWindow()
    qapp.processEvents()

    mj.edit_mantra_text.clear()
    mj.edit_mantra_text.setFocus()
    qapp.processEvents()
    QTest.keyClick(mj.edit_mantra_text, Qt.Key_A)
    QTest.keyClick(mj.edit_mantra_text, Qt.Key_Space)
    QTest.keyClick(mj.edit_mantra_text, Qt.Key_B)
    qapp.processEvents()
    assert mj.edit_mantra_text.toPlainText() == "a b"
    assert mj.lbl_count_display.text() == "1"

    # Pressing Spacebar when focus is on workspace (not text editor) increments +1
    mj.setFocus()
    qapp.processEvents()
    QTest.keyClick(mj, Qt.Key_Space)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "2"

    # PhysicalMalaDialog live calculation check
    dlg = PhysicalMalaDialog(current_count=2, mala_size=108)
    dlg.spin_malas.setValue(11)
    qapp.processEvents()
    assert "+1,188 jaap" in dlg.lbl_add_preview.text()
    assert "1,190 jaap" in dlg.lbl_total_preview.text()
    dlg.close()

    # Undo + Themes check
    mj.btn_undo.click()
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "1"

    for theme_name in ("dark", "light", "liquid_glass", "neumorphism"):
        win.set_theme(theme_name)
        qapp.processEvents()

    # Switch back home & shutdown cleanly
    mj.btn_home.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "welcome"

    win.close()

    # Verify DB persisted count == 1 after close
    win2 = MainWindow(db_path=db_path)
    assert win2.mantra_workspace.lbl_count_display.text() == "1"
    win2.close()


def test_custom_key_mapping_dual_shortcut_and_persistence(qapp, tmp_path):
    from PySide6.QtTest import QTest

    db_path = str(tmp_path / "mantra_custom_key.db")
    win = MainWindow(db_path=db_path)
    win.show()
    win.activateWindow()
    win.switch_app("mantra")
    qapp.processEvents()

    mj = win.mantra_workspace
    assert mj.btn_clear_key.isEnabled() is False

    # 1. Start key capture and cancel via Escape
    mj.btn_map_key.click()
    qapp.processEvents()
    assert mj._capturing_custom_key is True
    QTest.keyClick(mj, Qt.Key_Escape)
    qapp.processEvents()
    assert mj._capturing_custom_key is False
    assert mj.lbl_count_display.text() == "0"

    # 2. Capture custom key 'J'
    mj.btn_map_key.click()
    qapp.processEvents()
    QTest.keyClick(mj, Qt.Key_J)
    qapp.processEvents()
    assert mj._capturing_custom_key is False
    assert "J" in mj.lbl_custom_key.text()
    assert mj.btn_clear_key.isEnabled() is True

    # 3. Dual shortcut: BOTH 'J' and 'Space' add +1 each (never double-fire)
    mj.setFocus()
    qapp.processEvents()
    QTest.keyClick(mj, Qt.Key_J)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "1"

    QTest.keyClick(mj, Qt.Key_Space)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "2"

    # Clicking +1 button then pressing 'J' still works cleanly (focus doesn't block custom key)
    mj.btn_count.click()
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "3"
    QTest.keyClick(mj, Qt.Key_J)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "4"

    # 4. Pressing 'J' inside Mantra Name / Mantra Text does NOT increment counter
    mj.edit_mantra_name.setFocus()
    qapp.processEvents()
    QTest.keyClick(mj.edit_mantra_name, Qt.Key_J)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "4"
    assert mj.edit_mantra_name.text().endswith("j")

    # 5. Switching to another workspace prevents Mantra Jaap shortcut from firing
    win.switch_app("spreadsheet")
    qapp.processEvents()
    assert win.tab_host.active_key() == "spreadsheet"
    QTest.keyClick(win.spreadsheet_workspace.table, Qt.Key_J)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "4"

    win.close()

    # 6. Verify customKeyCode & customKeyLabel survive DB close/reopen
    win2 = MainWindow(db_path=db_path)
    win2.show()
    win2.activateWindow()
    win2.switch_app("mantra")
    qapp.processEvents()
    mj2 = win2.mantra_workspace
    assert "J" in mj2.lbl_custom_key.text()
    mj2.setFocus()
    qapp.processEvents()
    QTest.keyClick(mj2, Qt.Key_J)
    qapp.processEvents()
    assert mj2.lbl_count_display.text() == "5"

    # 7. Clear custom key -> 'J' stops counting while Space still counts
    mj2.btn_clear_key.click()
    qapp.processEvents()
    assert mj2.btn_clear_key.isEnabled() is False
    QTest.keyClick(mj2, Qt.Key_J)
    qapp.processEvents()
    assert mj2.lbl_count_display.text() == "5"
    QTest.keyClick(mj2, Qt.Key_Space)
    qapp.processEvents()
    assert mj2.lbl_count_display.text() == "6"
    win2.close()


def test_mantra_sankalp_streak_custom_chime_and_mini_window(qapp, tmp_path):
    import datetime
    from core.mantra_jaap_engine import (
        SoundChimePlayer,
        compute_streak_stats,
        set_daily_target,
        validate_and_import_backup,
        active_mantra,
        increment_jaap,
        undo_last_action,
        add_physical_malas,
        create_starter_state,
    )

    state = create_starter_state()
    m = active_mantra(state)
    set_daily_target(state, 108)
    today = datetime.date.today()
    yest = (today - datetime.timedelta(days=1)).isoformat()
    day_before = (today - datetime.timedelta(days=2)).isoformat()
    m["dailyCounts"] = {day_before: 108, yest: 216}

    for _ in range(107):
        increment_jaap(m)
    st1 = compute_streak_stats(m, today_date=today)
    assert st1["todayCount"] == 107
    assert st1["targetMet"] is False
    assert st1["streakDays"] == 2  # yesterday + day_before qualified!

    # 108th meets today's target -> streak becomes 3!
    increment_jaap(m)
    st2 = compute_streak_stats(m, today_date=today)
    assert st2["todayCount"] == 108
    assert st2["targetMet"] is True
    assert st2["streakDays"] == 3

    # Undo decrements todayCount back to 107 cleanly
    undo_last_action(m)
    st3 = compute_streak_stats(m, today_date=today)
    assert st3["todayCount"] == 107

    # Physical mala adds 108 to todayCount
    add_physical_malas(m, 1)
    assert compute_streak_stats(m, today_date=today)["todayCount"] == 215

    # SoundChimePlayer custom chime path support (falls back cleanly if file removed)
    chime = SoundChimePlayer()
    wav_ok = tmp_path / "custom.wav"
    SoundChimePlayer._write_tone_wav(str(wav_ok), [(440.0, 1.0)], 0.05, 0.2)
    chime.set_custom_chimes(tap_path=str(wav_ok), mala_path=str(tmp_path / "missing.wav"))
    assert chime._custom_tap_wav == str(wav_ok)
    assert chime._custom_mala_wav == ""

    # GUI test: sankalp spinbox & floating mini counter sync
    db_path = str(tmp_path / "mantra_sankalp.db")
    win = MainWindow(db_path=db_path)
    win.show()
    win.switch_app("mantra")
    qapp.processEvents()
    mj = win.mantra_workspace
    mj.spin_daily_target.setValue(108)
    qapp.processEvents()
    assert "108" in mj.lbl_sankalp_status.text()

    mj.toggle_mini_window()
    qapp.processEvents()
    assert mj._mini_window is not None and mj._mini_window.isVisible()
    mj._mini_window.btn_mini_count.click()
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "1"
    assert mj._mini_window.lbl_mini_count.text() == "1"

    # Custom mapped shortcut inside FloatingMantraMiniWindow increments cleanly + theme sync applies
    from PySide6.QtTest import QTest
    mj.btn_map_key.click()
    qapp.processEvents()
    QTest.keyClick(mj, Qt.Key_M)
    qapp.processEvents()
    win.switch_app("spreadsheet")  # Simulate main Mantra tab inactive while Floating Mini stays visible
    mj._mini_window.show()
    mj._mini_window.activateWindow()
    qapp.processEvents()
    QTest.keyClick(mj._mini_window, Qt.Key_M)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "2"
    assert mj._mini_window.lbl_mini_count.text() == "2"

    win.set_theme("light")
    assert mj._mini_window.styleSheet() == win.styleSheet()
    win.close()


def test_mantra_reader_mode_full_left_text_and_counting(qapp, tmp_path):
    from PySide6.QtTest import QTest

    db_path = str(tmp_path / "mantra_reader.db")
    win = MainWindow(db_path=db_path)
    win.resize(1280, 760)
    win.show()
    win.activateWindow()
    win.switch_app("mantra")
    qapp.processEvents()

    mj = win.mantra_workspace
    long_text = "\n".join([f"Verse {i}: Om Namo Narayanaya" for i in range(1, 25)])
    mj.edit_mantra_text.setPlainText(long_text)
    qapp.processEvents()

    # Default is Edit Setup mode
    assert mj.btn_reader_mode.isChecked() is False
    assert mj.deity_section.isVisible() is True
    assert mj.name_section.isVisible() is True
    assert mj.card_history.isVisible() is True
    assert mj.edit_mantra_text.isReadOnly() is False
    edit_height = mj.edit_mantra_text.height()

    # Switch to Read View: left card collapses setup clutter & history so text expands cleanly
    mj.btn_reader_mode.click()
    qapp.processEvents()
    assert mj.btn_reader_mode.isChecked() is True
    assert mj.deity_section.isVisible() is False
    assert mj.name_section.isVisible() is False
    assert mj.card_history.isVisible() is False
    assert mj.reader_bar.isVisible() is True
    assert mj.edit_mantra_text.isReadOnly() is True
    assert mj.edit_mantra_text.height() > edit_height

    # Adjust font size and verify clamping + label update
    mj.btn_reader_font_up.click()
    mj.btn_reader_font_up.click()
    qapp.processEvents()
    assert mj.state["readerFontPt"] == 17
    assert mj.lbl_reader_font.text() == "17pt"

    # Pressing Space while Read-Only text box has focus STILL counts +1 on the right
    mj.edit_mantra_text.setFocus()
    qapp.processEvents()
    QTest.keyClick(mj.edit_mantra_text, Qt.Key_Space)
    qapp.processEvents()
    assert mj.lbl_count_display.text() == "1"
    assert mj.edit_mantra_text.toPlainText() == long_text

    win.close()

    # Re-open from DB and confirm Reader Mode + Font Pt + Count persisted
    win2 = MainWindow(db_path=db_path)
    win2.show()
    win2.switch_app("mantra")
    qapp.processEvents()
    mj2 = win2.mantra_workspace
    assert mj2.btn_reader_mode.isChecked() is True
    assert mj2.deity_section.isVisible() is False
    assert mj2.state["readerFontPt"] == 17
    assert mj2.lbl_count_display.text() == "1"

    # Switch back to Edit View via reader bar Edit button
    mj2.btn_exit_reader.click()
    qapp.processEvents()
    assert mj2.btn_reader_mode.isChecked() is False
    assert mj2.deity_section.isVisible() is True
    assert mj2.card_history.isVisible() is True
    assert mj2.edit_mantra_text.isReadOnly() is False
    win2.close()

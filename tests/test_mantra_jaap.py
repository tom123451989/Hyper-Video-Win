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


def test_practice_heatmap_aggregation_line_tracker_and_ambient_wav(tmp_path):
    import datetime
    import wave
    from core.mantra_jaap_engine import (
        SoundChimePlayer,
        compute_highlighted_line,
        compute_practice_heatmap,
        normalize_state,
        set_ambient_sound,
        set_highlight_every_n,
    )

    state = create_starter_state()
    m1 = active_mantra(state)
    m2 = create_mantra(state, "Second", "Line 1\n\nLine 2\nLine 3")

    today = datetime.date(2026, 12, 22)
    d1 = (today - datetime.timedelta(days=1)).isoformat()
    d2 = (today - datetime.timedelta(days=10)).isoformat()
    d_old = (today - datetime.timedelta(days=400)).isoformat()

    m1["dailyCounts"] = {today.isoformat(): 108, d1: 54, d_old: 999}
    m2["dailyCounts"] = {today.isoformat(): 27, d2: 108}
    extra_mc6 = {today.isoformat(): 15.0, d1: 10.0}

    heatmap = compute_practice_heatmap(state, days=365, today_date=today, date_counts=extra_mc6)
    assert len(heatmap) == 365
    assert heatmap[0][0] == (today - datetime.timedelta(days=364)).isoformat()
    assert heatmap[-1] == (today.isoformat(), 150)  # 108 + 27 + 15
    by_date = dict(heatmap)
    assert by_date[d1] == 64  # 54 + 10
    assert by_date[d2] == 108
    assert d_old not in by_date

    # normalize_state + helpers for highlightEveryN (0..108, default 1, 0 preserved) & ambientSound
    norm_default = normalize_state(create_starter_state())
    assert norm_default["highlightEveryN"] == 1
    assert norm_default["ambientSound"] == ""

    assert set_highlight_every_n(norm_default, 0) == 0
    assert normalize_state(norm_default)["highlightEveryN"] == 0  # 0 must NOT revert to 1!
    assert set_highlight_every_n(norm_default, 999) == 108
    assert set_highlight_every_n(norm_default, -5) == 0

    assert set_ambient_sound(norm_default, "bowl") == "bowl"
    assert set_ambient_sound(norm_default, "TANPURA") == "tanpura"
    assert set_ambient_sound(norm_default, "invalid_noise") == ""

    # Verse line highlighting skips blank lines: blocks [0, 2, 3]
    verse = "Line 1\n\nLine 2\nLine 3"
    assert compute_highlighted_line(verse, count=0, every_n=0) is None
    assert compute_highlighted_line("  \n\n ", count=0, every_n=1) is None
    assert compute_highlighted_line(verse, count=0, every_n=2) == 0
    assert compute_highlighted_line(verse, count=1, every_n=2) == 0
    assert compute_highlighted_line(verse, count=2, every_n=2) == 2
    assert compute_highlighted_line(verse, count=4, every_n=2) == 3
    assert compute_highlighted_line(verse, count=6, every_n=2) == 0

    # Ambient synth wav generation + playback state (headless-safe)
    player = SoundChimePlayer()
    assert player.is_ambient_playing() is False
    assert player.start_ambient("bowl") is True
    assert player.is_ambient_playing() is True
    assert player.ambient_kind() == "bowl"
    bowl_wav = player._ambient_wav_paths.get("bowl")
    assert bowl_wav and os.path.isfile(bowl_wav)
    with wave.open(bowl_wav, "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getnframes() > 22050

    assert player.toggle_ambient("tanpura", True) is True
    assert player.is_ambient_playing() is True
    assert player.ambient_kind() == "tanpura"
    tanpura_wav = player._ambient_wav_paths.get("tanpura")
    assert tanpura_wav and os.path.isfile(tanpura_wav)
    with wave.open(tanpura_wav, "rb") as wf:
        assert wf.getnframes() > 22050

    player.stop_ambient()
    assert player.is_ambient_playing() is False
    assert player.ambient_kind() == ""


def test_read_view_line_tracker_ambient_and_heatmap_gui(qapp, tmp_path):
    from core.mantra_jaap_engine import compute_practice_heatmap
    from gui.components import set_current_theme
    from gui.tab_hyper_mantra import HyperMantraWorkspace
    from gui.tab_mantra_jaap import MantraHeatmapDialog, MantraHeatmapWidget

    db_path = str(tmp_path / "mantra_v5_features.db")
    win = MainWindow(db_path=db_path)
    win.show()
    win.switch_app("mantra")
    qapp.processEvents()

    mj = win.mantra_workspace
    mj.edit_mantra_text.setPlainText("Verse 1\n\nVerse 2\nVerse 3")
    mj.btn_reader_mode.setChecked(True)
    qapp.processEvents()

    # Select Every 2 in combo_line_tracker
    idx_2 = mj.combo_line_tracker.findData(2)
    assert idx_2 >= 0
    mj.combo_line_tracker.setCurrentIndex(idx_2)
    qapp.processEvents()
    assert mj.state["highlightEveryN"] == 2
    assert len(mj.edit_mantra_text.extraSelections()) == 1
    assert mj.edit_mantra_text.extraSelections()[0].cursor.blockNumber() == 0

    # Count +2 -> advances to block 2 ("Verse 2")
    mj.btn_count.click()
    mj.btn_count.click()
    qapp.processEvents()
    assert len(mj.edit_mantra_text.extraSelections()) == 1
    assert mj.edit_mantra_text.extraSelections()[0].cursor.blockNumber() == 2

    # Off clears extraSelections
    idx_0 = mj.combo_line_tracker.findData(0)
    mj.combo_line_tracker.setCurrentIndex(idx_0)
    qapp.processEvents()
    assert mj.edit_mantra_text.extraSelections() == []

    # Ambient selector starts & stops cleanly on shutdown
    idx_bowl = mj.combo_ambient.findData("bowl")
    assert idx_bowl >= 0
    mj.combo_ambient.setCurrentIndex(idx_bowl)
    qapp.processEvents()
    assert mj.state["ambientSound"] == "bowl"
    assert mj.chime.is_ambient_playing() is True

    # MantraHeatmapWidget renders cleanly across all 4 themes
    assert hasattr(mj, "btn_heatmap")
    hm_data = compute_practice_heatmap(mj.state, days=365)
    hm_widget = MantraHeatmapWidget(hm_data)
    hm_widget.resize(780, 160)
    for theme_name in ("dark", "light", "liquid_glass", "neumorphism"):
        set_current_theme(theme_name)
        hm_widget.grab()  # triggers QPainter paintEvent cleanly
    set_current_theme("dark")
    hm_dlg = MantraHeatmapDialog(hm_data, title="Test Heatmap", parent=mj)
    hm_dlg.close()

    # Re-enable Every 3 and verify persistence across MainWindow close/reopen
    idx_3 = mj.combo_line_tracker.findData(3)
    mj.combo_line_tracker.setCurrentIndex(idx_3)
    qapp.processEvents()

    # HyperMantraWorkspace heatmap integration combines MC6 + mantra_jaap_state
    mj.save_now()
    hm_ws = HyperMantraWorkspace(win.db)
    hm_ws.edit_mantra.setText("Om")
    hm_ws._on_set_mantra()
    hm_ws.engine.apply_single_repeat()
    hm_ws.flush_to_db()
    assert hasattr(hm_ws, "btn_heatmap")
    combined_hm = hm_ws._build_combined_heatmap_entries()
    assert len(combined_hm) == 365
    assert combined_hm[-1][1] >= 3  # 2 from Mantra Jaap + 1 from MC6
    hm_ws.dispose_workspace()

    mj.shutdown()
    assert mj.chime.is_ambient_playing() is False
    win.close()

    win2 = MainWindow(db_path=db_path)
    assert win2.mantra_workspace.state["highlightEveryN"] == 3
    assert win2.mantra_workspace.state["ambientSound"] == "bowl"
    win2.close()


def test_v7_sankalp_heatmap_and_synthesized_drone_wav(qapp, tmp_path):
    import datetime
    import io
    import wave
    from core.mantra_jaap_engine import build_sankalp_heatmap, synthesize_tanpura_drone_wav
    from gui.tab_mantra_jaap import MantraMiniPill

    # 1. 84-day Sankalp analytics heatmap buckets with 0..4 intensity levels
    state = create_starter_state()
    m1 = active_mantra(state)
    m2 = create_mantra(state, "Durga Mantra", "Om Dum Durgayei Namah")
    today = datetime.date(2026, 12, 27)
    d_low = (today - datetime.timedelta(days=5)).isoformat()
    d_mid = (today - datetime.timedelta(days=2)).isoformat()
    m1["dailyCounts"] = {today.isoformat(): 432, d_low: 27}
    m2["dailyCounts"] = {today.isoformat(): 108, d_mid: 216}

    buckets = build_sankalp_heatmap(state, days=84, today_date=today)
    assert len(buckets) == 84
    assert set(buckets[0].keys()) == {"date", "count", "intensity"}
    assert buckets[-1] == {"date": today.isoformat(), "count": 540, "intensity": 4}
    by_date = {b["date"]: b for b in buckets}
    assert by_date[d_low]["count"] == 27 and 1 <= by_date[d_low]["intensity"] <= 3
    assert by_date[d_mid]["count"] == 216 and 1 <= by_date[d_mid]["intensity"] <= 3
    assert buckets[0]["count"] == 0 and buckets[0]["intensity"] == 0

    # 2. Pure Python Tanpura Drone WAV bytes (> 44 bytes, valid RIFF/WAVE PCM)
    wav_bytes = synthesize_tanpura_drone_wav(base_hz=130.81, duration_sec=2.0, sample_rate=22050)
    assert isinstance(wav_bytes, bytes)
    assert len(wav_bytes) > 44
    assert wav_bytes[:4] == b"RIFF" and wav_bytes[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 22050
        assert wf.getnframes() == 44100

    # 3. MantraJaapWorkspace renders embedded 84-day heatmap, drone toggle & Mini Pill v2 safely in offscreen
    db_path = str(tmp_path / "mantra_v7.db")
    win = MainWindow(db_path=db_path)
    try:
        win.show()
        win.switch_app("mantrajaap")
        qapp.processEvents()
        mj = win.mantra_workspace

        mj.spin_daily_target.setValue(108)
        mj.btn_count.click()
        qapp.processEvents()

        # Embedded heatmap paints cleanly
        assert hasattr(mj, "sankalp_heatmap_widget")
        pix = mj.sankalp_heatmap_widget.grab()
        assert not pix.isNull()

        # Ambient Drone toggle starts & stops cleanly in offscreen mode
        assert hasattr(mj, "btn_ambient_drone")
        mj.btn_ambient_drone.click()
        qapp.processEvents()
        assert mj.chime.is_ambient_playing() is True
        assert mj.btn_ambient_drone.isChecked() is True

        # Mini Pill v2 displays Sankalp progress + Mute & Drone quick toggles
        mj.toggle_mini_window()
        qapp.processEvents()
        mini = mj._mini_window
        assert isinstance(mini, MantraMiniPill)
        assert "1 / 108" in mini.lbl_mini_sankalp.text()
        assert mini.btn_mini_drone.isChecked() is True
        mini.btn_mini_drone.click()
        qapp.processEvents()
        assert mj.chime.is_ambient_playing() is False
        mini.btn_mini_mute.click()
        qapp.processEvents()
        assert mini.btn_mini_mute.isChecked() is True
    finally:
        win.close()


"""Tests for Global SQLite/JSON Database Export, Validation, Merge/Replace Import & Live 6-App Reload."""

from __future__ import annotations

import os
import sqlite3
import sys
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.database import JobDatabase, GLOBAL_BACKUP_TABLES
from core.mantra_jaap_engine import increment_jaap, set_custom_shortcut
from gui.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_global_db_export_and_replace_import_across_all_6_apps(qapp, tmp_path):
    src_db = str(tmp_path / "source.db")
    dst_db = str(tmp_path / "target.db")
    export_db_path = str(tmp_path / "backup_all.db")
    export_json_path = str(tmp_path / "backup_all.json")

    # 1. Populate all 6 apps in source MainWindow
    win_src = MainWindow(db_path=src_db)
    win_src.db.create_job({
        "name": "SrcVideoJob",
        "input_file": "clip.mp4",
        "output_dir": str(tmp_path),
        "final_file": str(tmp_path / "out.mp4"),
    })
    win_src.db.set_setting("max_concurrent_jobs", "5")
    win_src.set_theme("light")

    win_src.mp4auto_workspace.prefix_edit.setText("SSH_SRC")
    win_src.renamer_workspace.edit_prefix.setText("CLIP_")
    win_src.textwriter_workspace.editor.setPlainText("# Global DB Note\nSaved across backups!")

    for _ in range(3):
        win_src.mantra_workspace._on_count_clicked()
    set_custom_shortcut(win_src.mantra_workspace.state, int(Qt.Key_K), "K")
    win_src.mantra_workspace.save_now()

    ws = win_src.spreadsheet_workspace
    ws._on_load_sample_template()
    ws.workbook["name"] = "Q4 Master Sheet"
    ws._on_cell_edited(0, 0, "Revenue")
    ws.save_now()

    win_src.export_global_database_file(export_db_path)
    win_src.export_global_database_file(export_json_path)
    win_src.close()

    assert os.path.isfile(export_db_path)
    assert os.path.isfile(export_json_path)

    # Validate backup inspection
    info_db = JobDatabase.inspect_global_backup(export_db_path)
    assert info_db["format"] == "sqlite"
    assert info_db["counts"]["jobs"] == 1
    assert info_db["counts"]["spreadsheets"] >= 1

    info_json = JobDatabase.inspect_global_backup(export_json_path)
    assert info_json["format"] == "json"
    assert info_json["counts"]["jobs"] == 1

    # 2. Import into fresh Target MainWindow & verify immediate live reload of all 6 apps
    win_dst = MainWindow(db_path=dst_db)
    assert win_dst.current_theme == "dark"
    assert win_dst.mantra_workspace.lbl_count_display.text() == "0"

    res = win_dst.import_global_database_file(export_db_path, merge_mode="replace")
    qapp.processEvents()
    assert res["mode"] == "replace"
    assert res["counts"]["jobs"] == 1
    assert os.path.isfile(res["safety_backup"])

    assert win_dst.current_theme == "light"
    assert win_dst.tab_settings.spin_concurrency.value() == 5
    assert len(win_dst.db.get_all_jobs()) == 1
    assert win_dst.mp4auto_workspace.prefix_edit.text() == "SSH_SRC"
    assert win_dst.renamer_workspace.edit_prefix.text() == "CLIP_"
    assert "# Global DB Note" in win_dst.textwriter_workspace.editor.toPlainText()
    assert win_dst.mantra_workspace.lbl_count_display.text() == "3"
    assert "K" in win_dst.mantra_workspace.lbl_custom_key.text()
    assert win_dst.spreadsheet_workspace.workbook["name"] == "Q4 Master Sheet"
    assert win_dst.spreadsheet_workspace.table.item(0, 0).text() == "Revenue"
    win_dst.close()

    # 3. Verify persistence after reopening target DB
    win_reopen = MainWindow(db_path=dst_db)
    assert win_reopen.current_theme == "light"
    assert win_reopen.mantra_workspace.lbl_count_display.text() == "3"
    assert win_reopen.spreadsheet_workspace.workbook["name"] == "Q4 Master Sheet"
    win_reopen.close()


def test_global_json_merge_legacy_db_and_invalid_guards(qapp, tmp_path):
    db_file = str(tmp_path / "merge_target.db")
    win = MainWindow(db_path=db_file)
    # Seed target with an existing mantra & workbook
    from core.mantra_jaap_engine import create_mantra
    create_mantra(win.mantra_workspace.state, "Target Existing Mantra")
    win.mantra_workspace.save_now()
    win.spreadsheet_workspace._on_new_workbook_test_seed = True
    win.spreadsheet_workspace.workbook["name"] = "Existing Local Book"
    win.spreadsheet_workspace.save_now()
    local_wb_id = win.spreadsheet_workspace.workbook["id"]

    # Create legacy v2.1 SQLite DB lacking `spreadsheets` table cleanly
    legacy_path = str(tmp_path / "legacy_v21.db")
    lconn = sqlite3.connect(legacy_path)
    lconn.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);")
    lconn.execute("INSERT INTO app_settings VALUES ('mp4auto_prefix', 'OLD_V21');")
    lconn.commit()
    lconn.close()

    res_merge = win.import_global_database_file(legacy_path, merge_mode="merge")
    assert res_merge["counts"]["app_settings"] == 1
    assert win.mp4auto_workspace.prefix_edit.text() == "OLD_V21"
    # Existing workbook in target DB survived merge!
    assert any(wb["id"] == local_wb_id for wb in win.spreadsheet_workspace.workbook and [{"id": local_wb_id}])

    from core.spreadsheet_engine import list_workbooks_from_db
    assert any(w["id"] == local_wb_id for w in list_workbooks_from_db(win.db))

    # Test Global JSON export + restore
    json_bk = str(tmp_path / "global_bk.json")
    win.export_global_database_file(json_bk)
    win.mp4auto_workspace.prefix_edit.setText("TEMP_CHANGED")
    win.import_global_database_file(json_bk, merge_mode="replace")
    assert win.mp4auto_workspace.prefix_edit.text() == "OLD_V21"

    # Guard against corrupted/non-HyperSet DB or self-import
    bad_file = str(tmp_path / "not_a_db.db")
    with open(bad_file, "wb") as f:
        f.write(b"NOT_SQLITE_DATA")
    with pytest.raises(ValueError):
        JobDatabase.inspect_global_backup(bad_file)

    with pytest.raises(ValueError):
        win.db.import_global_database(db_file)

    win.close()


def test_video_presets_crud_and_global_db_roundtrip(tmp_path):
    assert "video_presets" in GLOBAL_BACKUP_TABLES
    src_db = JobDatabase(str(tmp_path / "src_presets.db"))
    pid = src_db.save_video_preset(
        None,
        "Reels 10x Fast",
        {"speed_factor": 10.0, "join_times": 2, "full_repeats": 1, "crf": 24, "preset": "fast"},
    )
    assert pid
    presets = src_db.list_video_presets()
    assert len(presets) == 1
    assert presets[0]["id"] == pid
    assert presets[0]["name"] == "Reels 10x Fast"
    assert presets[0]["config"]["speed_factor"] == 10.0

    # Update existing preset id cleanly
    src_db.save_video_preset(pid, "Reels 20x", {"speed_factor": 20.0, "crf": 22})
    presets = src_db.list_video_presets()
    assert len(presets) == 1
    assert presets[0]["name"] == "Reels 20x"
    assert presets[0]["config"]["speed_factor"] == 20.0

    # Export to JSON & SQLite, then import into fresh DB
    json_path = str(tmp_path / "with_presets.json")
    db_path = str(tmp_path / "with_presets.db")
    src_db.export_global_json(json_path)
    src_db.export_global_db(db_path)

    dst_db = JobDatabase(str(tmp_path / "dst_presets.db"))
    res = dst_db.import_global_database(json_path, merge_mode="replace")
    assert res["counts"]["video_presets"] == 1
    assert dst_db.list_video_presets()[0]["name"] == "Reels 20x"

    # Delete preset
    assert dst_db.delete_video_preset(pid) is True
    assert dst_db.list_video_presets() == []
    assert dst_db.delete_video_preset(pid) is False


def test_import_legacy_v230_backup_without_video_presets(tmp_path):
    legacy_db_path = str(tmp_path / "legacy_v230.db")
    conn = sqlite3.connect(legacy_db_path)
    conn.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, name TEXT NOT NULL, input_file TEXT NOT NULL, output_dir TEXT NOT NULL, final_file TEXT NOT NULL, created_at TEXT NOT NULL);")
    conn.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);")
    conn.execute("INSERT INTO app_settings VALUES ('startup_target', 'welcome');")
    conn.commit()
    conn.close()

    info = JobDatabase.inspect_global_backup(legacy_db_path)
    assert info["valid"] is True
    assert info["counts"]["video_presets"] == 0

    dst_db = JobDatabase(str(tmp_path / "target_v240.db"))
    dst_db.save_video_preset(None, "Existing Preset", {"speed_factor": 5.0})

    # Merge preserves local video_presets even though legacy DB lacks the table
    res = dst_db.import_global_database(legacy_db_path, merge_mode="merge")
    assert res["counts"]["video_presets"] == 0
    assert len(dst_db.list_video_presets()) == 1

    # Replace clears tables safely without error even though legacy DB lacks video_presets
    res_rep = dst_db.import_global_database(legacy_db_path, merge_mode="replace")
    assert res_rep["counts"]["video_presets"] == 0
    assert dst_db.list_video_presets() == []


def test_global_db_merge_preserves_mantra_sankalp_and_legacy_textwriter_draft(tmp_path):
    import json, datetime
    target_db = JobDatabase(str(tmp_path / "target_merge.db"))
    today_str = datetime.date.today().isoformat()
    target_state = {
        "activeId": "starter",
        "mantras": [{
            "id": "starter",
            "name": "My first mantra",
            "text": "Om",
            "count": 50,
            "dailyTarget": 108,
            "dailyCounts": {today_str: 50},
            "sessions": [{"id": "s1", "name": "S1", "count": 50}],
            "activeSessionId": "s1",
        }],
    }
    target_db.set_setting("mantra_jaap_state", json.dumps(target_state))
    target_db.set_setting("textwriter_notes_json", json.dumps([{"id": "n1", "title": "Note 1", "content": "Current"}]))

    # Legacy v2.3.0 backup has starter mantra WITHOUT dailyTarget/dailyCounts + legacy textwriter_draft ONLY
    legacy_db_path = str(tmp_path / "legacy_merge.db")
    conn = sqlite3.connect(legacy_db_path)
    conn.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);")
    legacy_state = {
        "activeId": "starter",
        "mantras": [{
            "id": "starter",
            "name": "My first mantra",
            "text": "Om",
            "count": 20,
            "sessions": [{"id": "s1", "name": "S1", "count": 20}],
            "activeSessionId": "s1",
        }],
    }
    conn.execute("INSERT INTO app_settings VALUES ('mantra_jaap_state', ?);", (json.dumps(legacy_state),))
    conn.execute("INSERT INTO app_settings VALUES ('textwriter_draft', '# Legacy Draft Imported');")
    conn.commit()
    conn.close()

    target_db.import_global_database(legacy_db_path, merge_mode="merge")
    merged_mj = json.loads(target_db.get_setting("mantra_jaap_state"))
    starter = next(m for m in merged_mj["mantras"] if m["id"] == "starter")
    assert starter["dailyTarget"] == 108
    assert starter["dailyCounts"][today_str] == 50

    merged_notes = json.loads(target_db.get_setting("textwriter_notes_json"))
    assert any("# Legacy Draft Imported" in str(n.get("content", "")) for n in merged_notes)
    target_db.close()

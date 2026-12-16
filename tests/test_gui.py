import os
import sys
import tempfile
import pytest
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtCore import Qt

from core.database import JobDatabase
from gui.main_window import MainWindow

# Ensure offscreen platform for headless test execution
os.environ["QT_QPA_PLATFORM"] = "offscreen"

@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app

def test_main_window_init(qapp):
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "gui_test.db")

    win = MainWindow(db_path=db_path)
    assert win is not None
    assert win.windowTitle() == "Hyper Set Tools - Production Edition"

    # Test tab count
    assert win.stack.count() == 5

    # Test tab navigation
    win._navigate_to(1)
    assert win.stack.currentIndex() == 1
    win._navigate_to(2)
    assert win.stack.currentIndex() == 2
    win._navigate_to(0)
    assert win.stack.currentIndex() == 0

    # Test effective multiplier calculation
    win.tab_queue.spin_join.setValue(5)
    win.tab_queue.spin_repeats.setValue(3)
    assert "125" in win.tab_queue.lbl_effective.text()

    # Test telemetry update
    win._poll_telemetry()
    metrics = win.db.get_recent_metrics(limit=5)
    assert len(metrics) > 0

    # Test crash recovery check banner trigger
    jid = win.db.create_job({"name": "Interrupted_Test", "input_file": "dummy.mp4"})
    win.db.update_job(jid, status="paused")
    win._check_crash_recovery()
    assert win.banner_area.count() > 0

    win.db.close()
    win.close()

def test_scheduler_bridge_and_progress(qapp):
    import time
    import threading
    from core.ffmpeg_engine import JobProgress

    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "bridge_test.db")

    win = MainWindow(db_path=db_path)
    jid = win.db.create_job({"name": "Test_Progress_Video", "input_file": "test.mp4"})

    win.tab_active.set_active_job(jid)
    assert win.tab_active.lbl_speed.text() == "--"
    assert win.tab_active.lbl_fps.text() == "--"
    assert win.tab_active.lbl_eta.text() == "--:--"

    # Emit progress from a separate background thread (simulating worker thread)
    def worker_emit():
        win.scheduler.on_job_started(jid)
        time.sleep(0.02)
        prog = JobProgress(
            job_id=jid,
            round_idx=1,
            step="speedup",
            percent=42.5,
            fps=120.0,
            speed="12.5x",
            eta_sec=15.0,
            current_time_sec=10.0,
            target_duration_sec=25.0
        )
        win.scheduler.on_job_progress(prog)
        win.scheduler.on_log(jid, "Transcoding chunk 1 with AMD AMF")

    t = threading.Thread(target=worker_emit)
    t.start()
    t.join(timeout=2.0)

    # Process Qt event queue
    qapp.processEvents()

    # Verify that the signal bridge correctly updated the UI in the main thread!
    assert win.tab_active.lbl_speed.text() == "12.5x"
    assert win.tab_active.lbl_fps.text() == "120.0"
    assert win.tab_active.lbl_eta.text() == "00:15"
    assert "Transcoding chunk 1 with AMD AMF" in win.tab_active.txt_log.toPlainText()
    assert win.tab_active.badge_status.text().strip() == "RUNNING"

    win.db.close()
    win.close()

def test_theme_switching(qapp):
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "theme_test.db")

    win = MainWindow(db_path=db_path)
    assert win.current_theme == "dark"
    assert "☀️ Light Mode" in win.btn_theme_toggle.text()

    # Switch to light mode
    win.set_theme("light")
    assert win.current_theme == "light"
    assert win.db.get_setting("theme") == "light"
    assert "🌙 Dark Mode" in win.btn_theme_toggle.text()
    assert "#F3F3F3" in win.styleSheet()

    # Switch to Liquid Glass mode (check compiled QSS, painted elevation without QGraphicsDropShadowEffect & selector sync)
    idx_glass = win.welcome_screen.combo_theme.findData("liquid_glass")
    assert idx_glass >= 0
    win.welcome_screen.combo_theme.setCurrentIndex(idx_glass)
    qapp.processEvents()
    assert win.current_theme == "liquid_glass"
    assert win.db.get_setting("theme") == "liquid_glass"
    assert "rgba(255, 255, 255" in win.styleSheet()
    assert "#StudioTopBar" in win.styleSheet()
    assert len(win.styleSheet()) < 18000
    assert win.welcome_screen.card_hypervideo.graphicsEffect() is None
    assert win.header_bar.combo_theme.currentData() == "liquid_glass"
    assert win.mp4auto_workspace.combo_theme.currentData() == "liquid_glass"
    assert win.renamer_workspace.combo_theme.currentData() == "liquid_glass"
    assert win.textwriter_workspace.combo_theme.currentData() == "liquid_glass"

    # Switch to Neumorphism mode (check soft clay palette, painted elevation & selector sync)
    idx_neu = win.textwriter_workspace.combo_theme.findData("neumorphism")
    assert idx_neu >= 0
    win.textwriter_workspace.combo_theme.setCurrentIndex(idx_neu)
    qapp.processEvents()
    assert win.current_theme == "neumorphism"
    assert win.db.get_setting("theme") == "neumorphism"
    assert "#E3E8F0" in win.styleSheet()
    assert win.welcome_screen.card_textwriter.graphicsEffect() is None
    assert win.header_bar.combo_theme.currentData() == "neumorphism"
    assert win.tab_settings.combo_theme.currentData() == "neumorphism"

    # Toggle back to dark mode (painted elevation stays effect-free)
    win._toggle_theme()
    assert win.current_theme == "dark"
    assert win.db.get_setting("theme") == "dark"
    assert "☀️ Light Mode" in win.btn_theme_toggle.text()
    assert "#0E131F" in win.styleSheet()
    assert win.welcome_screen.card_hypervideo.graphicsEffect() is None

    win.db.close()
    win.close()

def test_button_lifecycle_and_actions(qapp):
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "lifecycle_test.db")
    dummy_out = os.path.join(temp_dir, "output.mp4")
    with open(dummy_out, "wb") as f:
        f.write(b"dummy video data")

    win = MainWindow(db_path=db_path)
    win.show()
    win._navigate_to(1)  # View Active tab
    qapp.processEvents()

    active = win.tab_active

    # 1. Idle state
    assert active.btn_pause.isHidden()
    assert active.btn_cancel.isHidden()
    assert active.btn_open_video.isHidden()
    assert active.btn_retry.isHidden()
    assert not active.btn_new_job.isHidden()

    # 2. Running state
    jid = win.db.create_job({"name": "Test_Job_Lifecycle", "input_file": "input.mp4", "status": "running"})
    active.set_active_job(jid)
    assert not active.btn_pause.isHidden()
    assert not active.btn_cancel.isHidden()
    assert active.btn_pause.isEnabled()
    assert active.btn_cancel.isEnabled()
    assert "Pause" in active.btn_pause.text()
    assert active.btn_open_video.isHidden()
    assert active.btn_retry.isHidden()

    # 3. Paused state
    win.db.update_job(jid, status="paused")
    active.set_active_job(jid)
    active._update_action_buttons("paused")
    assert not active.btn_pause.isHidden()
    assert "Resume" in active.btn_pause.text()
    assert not active.btn_cancel.isHidden()

    # 4. Completed state
    active.set_job_completed(jid, dummy_out)
    assert active.btn_pause.isHidden()
    assert active.btn_cancel.isHidden()
    assert not active.btn_open_video.isHidden()
    assert active.btn_open_video.isEnabled()
    assert not active.btn_open_folder.isHidden()
    assert not active.btn_new_job.isHidden()
    assert active.btn_retry.isHidden()

    # 5. Failed state
    win.db.update_job(jid, status="failed", error_message="Encoder crashed")
    active.set_job_failed(jid, "Encoder crashed")
    assert active.btn_pause.isHidden()
    assert active.btn_cancel.isHidden()
    assert active.btn_open_video.isHidden()
    assert not active.btn_retry.isHidden()
    assert not active.btn_new_job.isHidden()

    # 6. Test New Job Clicked navigation
    active.btn_new_job.click()
    qapp.processEvents()
    assert win.stack.currentIndex() == 0  # Navigates to Queue tab

    # 7. Test Queue tab table action buttons for completed / failed
    win.tab_queue.refresh_queue()
    assert win.tab_queue.table.rowCount() == 1
    actions_widget = win.tab_queue.table.cellWidget(0, 6)
    assert actions_widget is not None
    # For failed job, it should have clearly labeled retry and delete buttons
    btns = actions_widget.findChildren(QPushButton)
    assert len(btns) == 2
    assert "Retry" in btns[0].text()
    assert "Delete" in btns[1].text()
    assert "Retry" in btns[0].toolTip()
    assert "Delete" in btns[1].toolTip()

    # Click retry
    retried_jobs = []
    win.tab_queue.retry_requested.connect(retried_jobs.append)
    btns[0].click()
    qapp.processEvents()
    assert jid in retried_jobs

    # Click delete
    deleted_jobs = []
    win.tab_queue.delete_requested.connect(deleted_jobs.append)
    btns[1].click()
    qapp.processEvents()
    assert jid in deleted_jobs

    # Create completed job and test queue buttons for completed job (Open, Folder, Remove)
    jid_c = win.db.create_job({"name": "Completed_Job", "input_file": "input.mp4", "status": "completed", "final_file": dummy_out})
    win.tab_queue.refresh_queue()
    actions_widget_c = win.tab_queue.table.cellWidget(0, 6)
    btns_c = actions_widget_c.findChildren(QPushButton)
    assert len(btns_c) == 3
    assert "Open" in btns_c[0].text()
    assert "Folder" in btns_c[1].text()
    assert "Remove" in btns_c[2].text()
    assert "Open" in btns_c[0].toolTip()
    assert "folder" in btns_c[1].toolTip().lower()
    assert "Remove" in btns_c[2].toolTip()

    # 8. Test failed banner dismiss using clean round cross button
    win._handle_job_fail(jid_c, "Sample transcoding failure")
    fail_banner = win.banner_area.itemAt(win.banner_area.count() - 1).widget()
    assert fail_banner is not None
    assert not hasattr(fail_banner, "btn_action")
    assert fail_banner.btn_close is not None
    fail_banner.btn_close.click()
    qapp.processEvents()

    # 9. Test Clear All History in TabHistory
    win.tab_history.refresh_history()
    assert win.tab_history.table_jobs.rowCount() >= 1
    win.db.clear_all_history()
    win.tab_history.refresh_history()
    assert win.tab_history.table_jobs.rowCount() == 0

    # 10. Test Clear Finished Jobs in TabQueue
    win.tab_queue._clear_finished_jobs()
    assert win.tab_queue.table.rowCount() == 0

    win.db.close()
    win.close()

def test_uncapped_limits_and_scientific_notation(qapp):
    from gui.components import format_number_human
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "limits_test.db")
    win = MainWindow(db_path=db_path)

    # 1. Verify uncapped spinbox limits
    assert win.tab_queue.spin_repeats.maximum() >= 2_000_000_000
    assert win.tab_queue.spin_join.maximum() >= 2_000_000_000
    assert win.tab_queue.spin_speed.maximum() >= 1_000_000_000_000.0
    assert win.tab_queue.spin_boost.maximum() >= 2_000_000_000
    assert win.tab_queue.spin_crf.maximum() >= 63

    # 2. Verify large value handling in UI without overflow
    win.tab_queue.spin_join.setValue(100)
    win.tab_queue.spin_repeats.setValue(50)
    qapp.processEvents()
    text = win.tab_queue.lbl_effective.text()
    assert "10^100" in text

    # Extreme value: 1000^500 = 10^1500
    win.tab_queue.spin_join.setValue(1000)
    win.tab_queue.spin_repeats.setValue(500)
    qapp.processEvents()
    text_extreme = win.tab_queue.lbl_effective.text()
    assert "10^1500" in text_extreme

    # 3. Verify format_number_human function directly
    assert format_number_human(500) == "500"
    assert format_number_human(1_000_000) == "1.000 × 10^6"
    assert "10^100" in format_number_human(10**100)
    assert format_number_human(float("inf")) == "∞"

    # 4. Verify DB job creation with extreme repeats does not raise OverflowError
    jid = win.db.create_job({
        "name": "Extreme_Repeats_Job",
        "input_file": "sample.mp4",
        "join_times": 1000,
        "full_repeats": 500
    })
    job = win.db.get_job(jid)
    assert job is not None
    assert job["join_times"] == 1000
    assert job["full_repeats"] == 500

    win.db.close()
    win.close()


def test_welcome_screen_and_mp4auto_switcher(qapp):
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "welcome_test.db")
    win = MainWindow(db_path=db_path)

    # 1. Verify Welcome Hub is displayed by default on launch
    assert win.tab_host.active_key() == "welcome"
    assert win.welcome_screen is not None
    assert win.mp4auto_workspace is not None

    # 2. Click "Open HyperVideo Win" CTA -> switches to HyperVideo Win tab
    win.welcome_screen.btn_open_hypervideo.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "hypervideo"

    # 3. Click Hub button in StudioTopBar -> returns to Welcome Hub
    win.header_bar.btn_hub.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "welcome"

    # 4. Click "Open MP4Auto Processor" CTA -> switches to MP4Auto workspace
    win.welcome_screen.btn_open_mp4auto.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "mp4auto"

    # 5. Verify theme sync across Welcome Screen and MP4Auto workspace
    win.mp4auto_workspace.btn_theme_toggle.click()
    qapp.processEvents()
    assert win.current_theme == "light"
    assert "Dark Mode" in win.mp4auto_workspace.btn_theme_toggle.text()
    assert "Dark Mode" in win.welcome_screen.btn_theme.text()

    # 6. Click compat home proxy from MP4Auto workspace -> returns to Welcome Hub
    win.mp4auto_workspace.btn_home.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "welcome"

    # 7. Verify MP4Auto spinboxes & max latest MP4 retention controls
    assert win.mp4auto_workspace.spin_cycles.maximum() >= 2_000_000_000
    assert win.mp4auto_workspace.spin_audio_boost.maximum() >= 1_000_000_000.0
    assert win.mp4auto_workspace.spin_crf.maximum() >= 63

    assert win.mp4auto_workspace.spin_max_keep.minimum() == 1
    assert win.mp4auto_workspace.spin_max_keep.maximum() == 1000
    assert win.mp4auto_workspace.spin_max_keep.value() == 100
    assert not win.mp4auto_workspace.chk_max_keep.isChecked()
    assert not win.mp4auto_workspace.spin_max_keep.isEnabled()
    win.mp4auto_workspace.chk_max_keep.setChecked(True)
    assert win.mp4auto_workspace.spin_max_keep.isEnabled()

    # 8. Verify About buttons & AboutDialog across StudioTopBar + Source Code option + Welcome layout
    from gui.about_dialog import AboutDialog, get_resource_file
    from gui.welcome_screen import SourceCodeDialog, find_source_code_dir
    assert win.welcome_screen.btn_about is not None
    assert win.welcome_screen.btn_source_code is not None
    assert win.header_bar.btn_about is not None
    assert win.dock is not None

    win.show()
    qapp.processEvents()
    assert win.welcome_screen.lbl_sub.height() >= 20
    assert find_source_code_dir() is not None
    src_dlg = SourceCodeDialog(parent=win)
    assert src_dlg.btn_open_folder.isEnabled()
    src_dlg.close()

    dlg = AboutDialog(win.hardware_mgr, active_app="MP4Auto Processor", parent=win)
    assert "Hyper Set Tools" in dlg.windowTitle()
    assert os.path.isfile(get_resource_file(os.path.join("docs", "USER_GUIDE.html")))
    assert "Chotu TPP" in dlg._build_system_details_html()
    dlg.close()

    # 9. Verify MP4Auto user settings persist in unified hyper_video.db across restarts
    win.mp4auto_workspace.folder_edit.setText(temp_dir)
    win.mp4auto_workspace.prefix_edit.setText("VID")
    win.mp4auto_workspace.target_edit.setText("01:15")
    win.mp4auto_workspace.spin_max_keep.setValue(250)
    win.mp4auto_workspace._save_settings()
    win.db.close()
    win.close()

    win2 = MainWindow(db_path=db_path)
    assert win2.mp4auto_workspace.folder_edit.text() == temp_dir
    assert win2.mp4auto_workspace.prefix_edit.text() == "VID"
    assert win2.mp4auto_workspace.target_edit.text() == "01:15"
    assert win2.mp4auto_workspace.chk_max_keep.isChecked()
    assert win2.mp4auto_workspace.spin_max_keep.value() == 250

    # 10. Verify HyperBatch Renamer card & workspace integration + persistence
    assert win2.renamer_workspace is not None
    assert win2.header_bar.btn_about is not None
    win2.welcome_screen.btn_open_renamer.click()
    qapp.processEvents()
    assert win2.tab_host.active_key() == "renamer"

    ren_dir = tempfile.mkdtemp()
    for name in ("z.txt", "a.txt"):
        with open(os.path.join(ren_dir, name), "w") as f:
            f.write(name)
    win2.renamer_workspace.folder = ren_dir
    win2.renamer_workspace.folder_edit.setText(ren_dir)
    win2.renamer_workspace.edit_prefix.setText("HB_")
    win2.renamer_workspace.reload_folder()
    assert win2.renamer_workspace.table_preview.rowCount() == 2
    assert win2.renamer_workspace.table_preview.item(0, 1).text() == "HB_0001.txt"

    win2.renamer_workspace.btn_home.click()
    qapp.processEvents()
    assert win2.tab_host.active_key() == "welcome"

    win2.renamer_workspace._save_settings()
    win2.db.close()
    win2.close()

    win3 = MainWindow(db_path=db_path)
    assert win3.renamer_workspace.edit_prefix.text() == "HB_"
    assert win3.renamer_workspace.folder == ren_dir
    win3.db.close()
    win3.close()


def test_startup_target_preference_and_command_palette(qapp, tmp_path):
    from gui.about_dialog import compare_release_versions
    assert compare_release_versions("2.4.0", "v2.5.0") is True
    assert compare_release_versions("2.4.0", "v2.4.0") is False

    db_path = str(tmp_path / "shell_prefs.db")
    win = MainWindow(db_path=db_path)
    assert win.tab_host.active_key() == "welcome"

    # Switch to Text Writer -> updates last_active_app
    win.switch_app("textwriter")
    assert win.db.get_setting("last_active_app", "") == "textwriter"

    # Command palette filtering and invocation
    dlg = win.build_command_palette()
    dlg.search_edit.setText("HyperSheets")
    qapp.processEvents()
    assert dlg.list_actions.count() >= 1
    dlg.trigger_selected()
    qapp.processEvents()
    assert win.tab_host.active_key() == "spreadsheet"

    # Persist startup_target = "last" -> reopening opens last active app (spreadsheet)
    win.tab_settings.combo_startup.setCurrentIndex(
        win.tab_settings.combo_startup.findData("last")
    )
    win.tab_settings._save_settings(silent=True)
    win.db.close()
    win.close()

    win2 = MainWindow(db_path=db_path)
    assert win2.tab_host.active_key() == "spreadsheet"
    assert win2.tab_settings.combo_startup.currentData() == "last"

    # Explicit pin startup_target = "mantrajaap" + live reload check
    win2.db.set_setting("startup_target", "mantrajaap")
    win2.tab_settings.reload_from_db()
    assert win2.tab_settings.combo_startup.currentData() == "mantrajaap"
    win2.db.close()
    win2.close()

    win3 = MainWindow(db_path=db_path)
    assert win3.tab_host.active_key() == "mantrajaap"
    win3.db.close()
    win3.close()


def test_hypervideo_presets_batch_queue_and_completion_action(qapp, tmp_path):
    db_path = str(tmp_path / "hv_presets.db")
    win = MainWindow(db_path=db_path)
    tq = win.tab_queue

    # 1. Save encoding preset & apply after modifying spinboxes
    tq.spin_speed.setValue(42.5)
    tq.spin_join.setValue(3)
    tq.spin_repeats.setValue(4)
    tq.spin_crf.setValue(19)
    tq.combo_preset.setCurrentText("slow")
    pid = tq.save_current_preset("Cinema 42x")
    assert pid
    assert tq.combo_presets.count() >= 2

    tq.spin_speed.setValue(1.0)
    tq.spin_crf.setValue(35)
    assert tq.apply_preset_by_id(pid) is True
    assert tq.spin_speed.value() == 42.5
    assert tq.spin_join.value() == 3
    assert tq.spin_repeats.value() == 4
    assert tq.spin_crf.value() == 19
    assert tq.combo_preset.currentText() == "slow"

    # 2. Multi-file batch queue enqueue
    f1 = tmp_path / "a.mp4"
    f2 = tmp_path / "b.mp4"
    f1.write_bytes(b"fake1")
    f2.write_bytes(b"fake2")
    tq.set_selected_input_files([str(f1), str(f2)])
    assert len(tq.get_selected_input_files()) == 2
    tq._create_job_clicked(start_now=False)
    jobs = win.db.get_all_jobs()
    assert len(jobs) == 2

    # 3. Post-queue action persistence across reload_from_db
    idx_open = tq.combo_post_action.findData("open_folder")
    assert idx_open >= 0
    tq.combo_post_action.setCurrentIndex(idx_open)
    assert win.db.get_setting("post_queue_action") == "open_folder"

    win.db.set_setting("post_queue_action", "notify")
    tq.reload_from_db()
    assert tq.combo_post_action.currentData() == "notify"

    win.db.close()
    win.close()


def test_threaded_update_check_signal_completes_cleanly(qapp, tmp_path, monkeypatch):
    import time
    from gui import about_dialog

    monkeypatch.setattr(
        about_dialog,
        "check_latest_github_release",
        lambda *a, **k: {"ok": True, "current": "2.4.0", "latest": "v2.4.0", "has_update": False, "url": "", "error": ""},
    )
    handled = []
    db_path = str(tmp_path / "upd_sig.db")
    win = MainWindow(db_path=db_path)
    ts = win.tab_settings
    monkeypatch.setattr(ts, "_handle_update_result", lambda r: (handled.append(r), ts.btn_check_updates.setEnabled(True)))
    ts._check_updates()
    deadline = time.monotonic() + 2.0
    while not handled and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert len(handled) == 1
    assert ts.btn_check_updates.isEnabled() is True
    win.close()


def test_fluent_shell_rail_collapse_header_and_worker_runner(qapp, tmp_path):
    import threading
    import time
    from gui.components import SPACING

    # 1. DESIGN.md exists with core tokens
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    design_doc = os.path.join(root_dir, "DESIGN.md")
    assert os.path.isfile(design_doc)
    txt = open(design_doc, encoding="utf-8").read()
    assert "Segoe UI Variable" in txt and "8px" in txt

    win = MainWindow(db_path=str(tmp_path / "shell_design.db"))
    win.show()
    qapp.processEvents()

    # 2. StudioTopBar (44px) & StudioAppDock (52px <-> 220px) + WorkspaceTabHost
    assert win.header_bar.height() == SPACING["studio_topbar_height"] == 44
    assert win.tab_host.active_key() == "welcome"
    assert win.header_bar.open_tab_keys() == []

    win.switch_app("hypervideo")
    qapp.processEvents()
    assert win.tab_host.active_key() == "hypervideo"
    assert "hypervideo" in win.header_bar.open_tab_keys()
    assert "HyperVideo Win" in win.lbl_status_context.text()

    # 3. StudioAppDock toggles 52px <-> 220px and stays synced with theme
    assert win.dock.is_collapsed is True
    assert win.dock.width() == SPACING["studio_dock_collapsed"] == 52
    win.dock.set_collapsed(False, animate=False)
    qapp.processEvents()
    assert win.dock.is_collapsed is False
    assert win.dock.width() == SPACING["studio_dock_expanded"] == 220

    win.header_bar.btn_theme_quick.click()
    qapp.processEvents()
    assert win.current_theme == "light"
    assert "Dark Mode" in win.btn_theme_toggle.text()
    win.dock.set_collapsed(True, animate=False)
    qapp.processEvents()
    assert win.dock.width() == SPACING["studio_dock_collapsed"] == 52

    # Sibling workspace has no duplicate nav_rail and supports Split View via tab_host
    win.switch_app("spreadsheet")
    qapp.processEvents()
    assert win.tab_host.active_key() == "spreadsheet"
    assert getattr(win.spreadsheet_workspace, "nav_rail", None) is None
    assert "HyperSheets" in win.lbl_status_context.text()
    assert win.toggle_split_view() is True
    assert win.tab_host.is_split_active() is True
    assert win.toggle_split_view() is False
    assert win.tab_host.is_split_active() is False

    # 4. WorkerTaskRunner executes off-thread without blocking GUI thread
    ui_tid = threading.get_ident()
    results = []

    def _heavy_fn():
        time.sleep(0.05)
        return threading.get_ident()

    win.worker_runner.submit(_heavy_fn, on_result=lambda tid: results.append(tid))
    qapp.processEvents()
    assert win.header_bar.btn_jobs_badge.property("busy") is True

    deadline = time.monotonic() + 2.0
    while not results and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)

    assert len(results) == 1
    assert results[0] != ui_tid
    qapp.processEvents()
    assert win.header_bar.btn_jobs_badge.text() == "0 Tasks"

    # 5. Deep debug invariants: lazy mounting, lazy WebEngine, silent telemetry
    win.switch_app("welcome")
    qapp.processEvents()
    assert win.header_bar.btn_about.isVisible() is True
    assert win.welcome_screen.btn_about.isVisible() is True
    assert not win.tab_host.is_mounted("vl1")
    assert not win.tab_host.is_mounted("loop100")

    win._poll_telemetry_async()
    qapp.processEvents()
    assert win.worker_runner.active_count == 0
    assert win.header_bar.btn_jobs_badge.text() == "0 Tasks"

    for k in ("mc6", "vl1", "pdfviewer4", "500i", "loop100"):
        win.switch_app(k)
        qapp.processEvents()
        assert win.tab_host.active_key() == k
        assert win.header_bar.btn_about.isVisible() is True
        win.dock.toggle_collapsed(animate=False)
        qapp.processEvents()
        win.dock.toggle_collapsed(animate=False)
    assert win.vl1_workspace.viewport.web_view is None
    assert win.loop100_workspace.viewport.web_view is None
    win.close()


def test_telemetry_pill_and_hardware_hdd_temp_display(qapp, tmp_path):
    from core.hardware import HardwareTelemetry

    win = MainWindow(db_path=str(tmp_path / "telem_pill.db"))
    win.switch_app("hypervideo")
    qapp.processEvents()

    snap = HardwareTelemetry(
        timestamp=12345.0,
        cpu_util=24.0,
        cpu_temp_c=52.3,
        ram_used_mb=6144.0,
        ram_total_mb=8192.0,
        ram_percent=75.0,
        ram_temp_c=41.0,
        hdd_util=18.0,
        hdd_used_gb=140.0,
        hdd_total_gb=256.0,
        hdd_temp_c=37.0,
        gpu_devices=[
            {
                "device_id": "0",
                "device_name": "Test Radeon GPU",
                "vendor": "AMD",
                "gpu_util": 31.0,
                "enc_util": 62.0,
                "dec_util": 5.0,
                "vram_used_mb": 512.0,
                "vram_total_mb": 2048.0,
                "temp_c": 49.0,
            }
        ],
    )
    win._apply_telemetry_snapshot(snap)
    pill = win.header_bar.lbl_telemetry.text()
    assert pill == "CPU 24% 52°C • RAM 75% 41°C • GPU 31% 49°C • HDD 18% 37°C"
    assert "HDD/SSD" in win.header_bar.lbl_telemetry.toolTip()
    assert "52°C" in win.tab_hardware.gauge_cpu.lbl_sub.text()
    assert "41°C" in win.tab_hardware.gauge_ram.lbl_sub.text()
    assert "37°C" in win.tab_hardware.gauge_hdd.lbl_sub.text()
    assert "49°C" in win.tab_hardware.gauge_gpu.lbl_sub.text()

    # Unavailable temps display cleanly as --°C instead of 0°C
    snap_na = HardwareTelemetry(
        timestamp=12346.0,
        cpu_util=10.0,
        cpu_temp_c=None,
        ram_used_mb=4096.0,
        ram_total_mb=8192.0,
        ram_percent=50.0,
        ram_temp_c=None,
        hdd_util=3.0,
        hdd_used_gb=100.0,
        hdd_total_gb=256.0,
        hdd_temp_c=None,
        gpu_devices=[{"device_id": "0", "device_name": "GPU", "vendor": "CPU", "gpu_util": 10.0, "temp_c": 0.0}],
    )
    win._apply_telemetry_snapshot(snap_na)
    assert win.header_bar.lbl_telemetry.text() == "CPU 10% --°C • RAM 50% --°C • GPU 10% --°C • HDD 3% --°C"
    win.close()

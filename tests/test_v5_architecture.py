"""Tests for Hyper Set Tools v5.0 (Aurora Prism icons, per-app .ico badges, --app CLI & shortcuts)."""

from __future__ import annotations

import os
import sys
import zipfile
from unittest.mock import patch

import pytest
from PIL import Image


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_aurora_prism_master_icon_generation(tmp_path):
    import create_icon

    result = create_icon.create_app_icon(output_dir=str(tmp_path))
    assert isinstance(result, dict)
    png_path = result["png"]
    ico_path = result["ico"]
    assert os.path.isfile(png_path)
    assert os.path.isfile(ico_path)

    with Image.open(png_path) as im:
        assert im.size == (512, 512)
        assert im.mode == "RGBA"
        # Corners outside rounded squircle are transparent; center prism/chevron is opaque
        assert im.getpixel((2, 2))[3] == 0
        assert im.getpixel((256, 256))[3] > 200

    with Image.open(ico_path) as ico:
        sizes = set(ico.info.get("sizes") or ())
        expected = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
        assert expected.issubset(sizes), f"Missing ICO sizes: {expected - sizes}"


def test_workspace_ico_badges_generation(tmp_path, monkeypatch):
    import create_icon
    from gui.workspace_registry import WORKSPACE_SPECS

    badges_dir = tmp_path / "app_icons"
    badges = create_icon.create_workspace_ico_badges(output_dir=str(badges_dir))
    expected_keys = {spec.key for spec in WORKSPACE_SPECS}
    assert set(badges.keys()) == expected_keys
    assert len(badges) == 11

    expected_sizes = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
    for key, ico_path in badges.items():
        assert os.path.isfile(ico_path), f"Missing .ico for {key}"
        png_path = os.path.join(str(badges_dir), f"{key}.png")
        assert os.path.isfile(png_path), f"Missing .png for {key}"
        with Image.open(png_path) as im:
            assert im.size == (256, 256)
            assert im.mode == "RGBA"
        with Image.open(ico_path) as ico:
            sizes = set(ico.info.get("sizes") or ())
            assert expected_sizes.issubset(sizes), f"{key} missing sizes: {expected_sizes - sizes}"

    # Verify Pillow fallback also produces valid badges when QtSvg is absent
    fallback_dir = tmp_path / "app_icons_fallback"
    monkeypatch.setattr(create_icon, "_HAS_QTSVG", False, raising=False)
    fb_badges = create_icon.create_workspace_ico_badges(output_dir=str(fallback_dir))
    assert set(fb_badges.keys()) == expected_keys
    assert os.path.isfile(fb_badges["hypervideo"])


def test_main_parse_launch_args_and_apply_app_and_open_path(qapp, tmp_path, monkeypatch):
    import create_icon
    import main as app_main
    from gui.main_window import MainWindow

    parsed = app_main.parse_launch_args(["--app", "mantrajaap"])
    assert parsed.app_key == "mantrajaap"
    assert parsed.open_path is None

    parsed2 = app_main.parse_launch_args(["--db", "custom.db", "--app", "textwriter", "notes.md"])
    assert parsed2.db == "custom.db"
    assert parsed2.app_key == "textwriter"
    assert parsed2.open_path == "notes.md"

    parsed3 = app_main.parse_launch_args(["sample.pdf"])
    assert parsed3.app_key is None
    assert parsed3.open_path == "sample.pdf"

    # Generate real app icon badge in tmp_path so --app updates window icon cleanly
    badges_dir = tmp_path / "resources" / "app_icons"
    create_icon.create_workspace_ico_badges(output_dir=str(badges_dir))
    monkeypatch.setattr(
        app_main,
        "get_resource_path",
        lambda rel: str(tmp_path / rel),
    )

    win = MainWindow(db_path=str(tmp_path / "cli_launch.db"))
    try:
        # 1. --app mantrajaap mounts and activates Mantra Jaap + updates icon
        app_main.apply_launch_options(win, app_main.parse_launch_args(["--app", "mantrajaap"]))
        assert win.tab_host.active_key() == "mantrajaap"
        assert not win.windowIcon().isNull()

        # 2. Unknown --app key falls back cleanly to Welcome Hub + shows warning toast without crashing
        app_main.apply_launch_options(win, app_main.parse_launch_args(["--app", "nonexistent_app_xyz"]))
        assert win.tab_host.active_key() == "welcome"
        assert win.toast_overlay.active_toast_count() >= 1

        # 3. Positional open_path routes file into matching workspace
        md_file = tmp_path / "cli_note.md"
        md_file.write_text("# CLI Note\nHello v5", encoding="utf-8")
        app_main.apply_launch_options(win, app_main.parse_launch_args([str(md_file)]))
        assert win.tab_host.active_key() == "textwriter"
    finally:
        win.close()


def test_win_integration_shortcut_arguments_and_app_shortcuts(tmp_path, monkeypatch):
    import installer_app.win_integration as wi

    # Prepare mock installed dir with exe + app icon
    target_dir = tmp_path / "HyperSetTools"
    (target_dir / "resources" / "app_icons").mkdir(parents=True)
    exe_file = target_dir / wi.APP_EXE_NAME
    exe_file.write_bytes(b"MZ")
    (target_dir / "resources" / "icon.ico").write_bytes(b"ICO")
    mantra_ico = target_dir / "resources" / "app_icons" / "mantrajaap.ico"
    mantra_ico.write_bytes(b"ICO")

    recorded = []

    def _fake_create_shortcut(
        lnk_path,
        target_path,
        working_dir=None,
        icon_path=None,
        description="",
        app_user_model_id=None,
        arguments="",
    ):
        recorded.append(
            {
                "lnk_path": lnk_path,
                "target_path": target_path,
                "working_dir": working_dir,
                "icon_path": icon_path,
                "description": description,
                "app_user_model_id": app_user_model_id,
                "arguments": arguments,
            }
        )
        os.makedirs(os.path.dirname(lnk_path), exist_ok=True)
        with open(lnk_path, "wb") as f:
            f.write(b"LNK")

    desktop_dir = tmp_path / "Desktop"
    sm_base = tmp_path / "StartMenu" / wi.APP_NAME
    monkeypatch.setattr(wi, "_desktop_dir", lambda: str(desktop_dir))
    monkeypatch.setattr(wi, "start_menu_dir", lambda: str(sm_base))
    monkeypatch.setattr(wi, "create_windows_shortcut", _fake_create_shortcut)

    # Desktop shortcut
    d_lnk = wi.create_app_shortcut(str(target_dir), "mantrajaap", "Mantra Jaap", location="desktop")
    assert d_lnk == str(desktop_dir / "Mantra Jaap.lnk")
    assert recorded[-1]["target_path"] == str(exe_file)
    assert recorded[-1]["arguments"] == "--app mantrajaap"
    assert recorded[-1]["icon_path"] == str(mantra_ico)

    # Start Menu Apps shortcut
    s_lnk = wi.create_app_shortcut(str(target_dir), "mantrajaap", "Mantra Jaap", location="startmenu")
    assert s_lnk == str(sm_base / "Apps" / "Mantra Jaap.lnk")
    assert os.path.isfile(s_lnk)

    # register_installed_app with app_shortcuts=True creates all 11 Start Menu Apps shortcuts
    recorded.clear()
    with patch.object(wi, "update_user_path"), patch.object(wi, "cleanup_stale_hklm_uninstall_entries"):
        if wi.winreg is not None:
            monkeypatch.setattr(wi, "winreg", None)
        wi.register_installed_app(
            str(target_dir),
            total_bytes=10_000_000,
            desktop=False,
            startmenu=True,
            add_path=False,
            app_shortcuts=True,
        )
    apps_lnks = [r for r in recorded if f"{os.sep}Apps{os.sep}" in r["lnk_path"]]
    assert len(apps_lnks) == 11
    assert any(r["arguments"] == "--app loop100" for r in apps_lnks)

    # unregister_installed_app cleans Start Menu Apps shortcuts cleanly
    with patch.object(wi, "stop_running_app"), patch.object(wi, "update_user_path"):
        wi.unregister_installed_app(str(target_dir), delete_db=False, silent=True)
    assert not os.path.exists(sm_base / "Apps")

    # On Windows, verify real COM IShellLinkW::SetArguments creates a .lnk containing '--app mantrajaap'
    if os.name == "nt":
        import create_icon

        create_icon.create_workspace_ico_badges(output_dir=str(target_dir / "resources" / "app_icons"))
        real_lnk = str(tmp_path / "RealTest" / "Mantra.lnk")
        # Restore real create_windows_shortcut for real COM check
        monkeypatch.undo()
        wi.create_windows_shortcut(
            real_lnk,
            str(exe_file),
            working_dir=str(target_dir),
            icon_path=str(mantra_ico),
            description="Mantra Jaap",
            app_user_model_id=wi.APP_USER_MODEL_ID,
            arguments="--app mantrajaap",
        )
        assert os.path.isfile(real_lnk)
        raw = open(real_lnk, "rb").read()
        assert b"--app mantrajaap" in raw or "--app mantrajaap".encode("utf-16-le") in raw


def test_setup_ui_app_shortcuts_checkbox_and_build_release_payload(qapp, tmp_path, monkeypatch):
    import build_release
    import create_icon
    import installer_app.setup_ui as setup_mod

    # 1. Setup UI has chk_app_shortcuts checked by default and forwards to register_installed_app
    setup = setup_mod.CustomSetupWindow()
    try:
        assert hasattr(setup, "chk_app_shortcuts")
        assert setup.chk_app_shortcuts.isChecked() is True
        assert "11" in setup.chk_app_shortcuts.text()

        payload_zip = tmp_path / "HyperSetTools_Payload.zip"
        with zipfile.ZipFile(payload_zip, "w") as zf:
            zf.writestr("HyperVideoWin.exe", b"MZ")

        dest_dir = tmp_path / "InstallAppShortcuts"
        captured = {}
        monkeypatch.setattr(setup_mod, "_res_path", lambda rel: str(payload_zip) if rel.endswith(".zip") else str(tmp_path / rel))
        monkeypatch.setattr(setup_mod, "stop_running_app", lambda: None)
        monkeypatch.setattr(
            setup_mod,
            "register_installed_app",
            lambda *a, **kw: captured.update(kw),
        )

        setup.edit_dir.setText(str(dest_dir))
        setup.chk_app_shortcuts.setChecked(False)
        setup.start_install()
        import time as _t

        for _ in range(150):
            qapp.processEvents()
            if setup.stack.currentIndex() == 2:
                break
            _t.sleep(0.02)
        assert setup.stack.currentIndex() == 2
        assert captured.get("app_shortcuts") is False
    finally:
        setup.close()

    # 2. build_release._build_payload_archive copies resources/app_icons/*.ico to both root and source/
    fake_root = tmp_path / "repo"
    (fake_root / "resources").mkdir(parents=True)
    create_icon.create_app_icon(output_dir=str(fake_root / "resources"))
    create_icon.create_workspace_ico_badges(output_dir=str(fake_root / "resources" / "app_icons"))
    (fake_root / "main.py").write_text("print('ok')\n", encoding="utf-8")

    dist_dir = tmp_path / "dist_app"
    dist_dir.mkdir()
    (dist_dir / "HyperVideoWin.exe").write_bytes(b"MZ")
    uninst = tmp_path / "HyperSetTools_Uninstall.exe"
    uninst.write_bytes(b"MZ")
    out_zip = tmp_path / "out_payload.zip"

    monkeypatch.setattr(build_release, "ROOT", str(fake_root))
    build_release._build_payload_archive(str(dist_dir), str(uninst), str(out_zip))

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
    assert "resources/app_icons/mantrajaap.ico" in names
    assert "source/resources/app_icons/mantrajaap.ico" in names
    assert "resources/app_icons/hypervideo.ico" in names
    assert "source/resources/app_icons/hypervideo.ico" in names


def test_welcome_screen_pin_shortcut_button_and_mainwindow_handler(qapp, tmp_path, monkeypatch):
    from gui.main_window import MainWindow
    from gui.workspace_registry import WORKSPACE_SPECS
    import installer_app.win_integration as wi

    win = MainWindow(db_path=str(tmp_path / "hub_pin.db"))
    try:
        assert len(win.welcome_screen._card_shortcut_buttons) == len(WORKSPACE_SPECS)
        for spec in WORKSPACE_SPECS:
            btn = win.welcome_screen._card_shortcut_buttons[spec.key]
            assert "Pin Desktop Shortcut for" in btn.toolTip()

        created = []
        desktop_dir = tmp_path / "DesktopPin"
        desktop_dir.mkdir()
        monkeypatch.setattr(wi, "_desktop_dir", lambda: str(desktop_dir))
        monkeypatch.setattr(
            wi,
            "create_windows_shortcut",
            lambda lnk, tgt, **kw: created.append((lnk, tgt, kw)),
        )

        # Clicking pin button on Mantra Jaap card emits shortcut_requested and shows toast
        pin_btn = win.welcome_screen._card_shortcut_buttons["mantrajaap"]
        pin_btn.click()

        if os.name == "nt":
            assert len(created) == 1
            assert created[0][0].endswith("Mantra Jaap.lnk")
            assert "--app mantrajaap" in created[0][2].get("arguments", "")
        assert win.toast_overlay.active_toast_count() >= 1
    finally:
        win.close()


# ---------------------------------------------------------------------------
# Task 2: System Tray, Floating HUD, Thermal Guard & TabHardware Sparklines
# ---------------------------------------------------------------------------


def test_thermal_guard_hysteresis_evaluation():
    from core.hardware import HardwareManager, HardwareTelemetry

    # Missing / invalid sensors never trigger pause and clear an existing pause
    no_sensors = HardwareTelemetry(timestamp=1.0, cpu_temp_c=None, gpu_devices=[{"temp_c": 0.0}, {"temp_c": 3.5}])
    assert HardwareManager.evaluate_thermal_guard(no_sensors, currently_paused=False)[0] is False
    assert HardwareManager.evaluate_thermal_guard(no_sensors, currently_paused=True)[0] is False

    # Below threshold (84.9C < 85.0C) -> do not pause
    warm = HardwareTelemetry(timestamp=2.0, cpu_temp_c=84.9, gpu_devices=[{"device_name": "GPU0", "temp_c": 70.0}])
    assert HardwareManager.evaluate_thermal_guard(warm, threshold_c=85.0, hysteresis_c=5.0, currently_paused=False) == (False, "")

    # At threshold (85.0C) -> pause
    hot_cpu = HardwareTelemetry(timestamp=3.0, cpu_temp_c=85.0, gpu_devices=[{"device_name": "GPU0", "temp_c": 72.0}])
    pause, reason = HardwareManager.evaluate_thermal_guard(hot_cpu, threshold_c=85.0, hysteresis_c=5.0, currently_paused=False)
    assert pause is True
    assert "CPU" in reason

    # GPU hotter than CPU triggers pause naming GPU
    hot_gpu = HardwareTelemetry(
        timestamp=4.0,
        cpu_temp_c=65.0,
        gpu_devices=[{"device_name": "Radeon RX 7900", "temp_c": 88.5}],
    )
    pause_g, reason_g = HardwareManager.evaluate_thermal_guard(hot_gpu, threshold_c=85.0, hysteresis_c=5.0, currently_paused=False)
    assert pause_g is True
    assert "Radeon RX 7900" in reason_g

    # Hysteresis: remain paused while > (85 - 5 = 80C)
    still_warm = HardwareTelemetry(timestamp=5.0, cpu_temp_c=82.0, gpu_devices=[])
    assert HardwareManager.evaluate_thermal_guard(still_warm, threshold_c=85.0, hysteresis_c=5.0, currently_paused=True)[0] is True
    edge_warm = HardwareTelemetry(timestamp=6.0, cpu_temp_c=80.1, gpu_devices=[])
    assert HardwareManager.evaluate_thermal_guard(edge_warm, threshold_c=85.0, hysteresis_c=5.0, currently_paused=True)[0] is True

    # Resume once <= 80.0C
    cooled_edge = HardwareTelemetry(timestamp=7.0, cpu_temp_c=80.0, gpu_devices=[])
    res_pause, res_reason = HardwareManager.evaluate_thermal_guard(
        cooled_edge, threshold_c=85.0, hysteresis_c=5.0, currently_paused=True
    )
    assert res_pause is False
    assert "80.0" in res_reason


def test_scheduler_thermal_pause_and_resume_preserves_manual_pauses(tmp_path):
    import threading
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.scheduler import ActiveJobHandle, JobScheduler

    db = JobDatabase(str(tmp_path / "sched_thermal.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    sched = JobScheduler(db, hw, max_concurrent_jobs=1)
    try:
        j_run = db.create_job({"name": "running_job", "input_file": "a.mp4"})
        db.update_job(j_run, status="running")

        j_manual = db.create_job({"name": "manual_paused_job", "input_file": "b.mp4"})
        db.update_job(j_manual, status="paused")

        j_queued = db.create_job({"name": "queued_job", "input_file": "c.mp4"})
        db.update_job(j_queued, status="queued")

        h_run = ActiveJobHandle(
            job_id=j_run,
            thread=threading.current_thread(),
            process_holder=[None],
            cancel_event=threading.Event(),
            pause_event=threading.Event(),
        )
        manual_pause_evt = threading.Event()
        manual_pause_evt.set()
        h_manual = ActiveJobHandle(
            job_id=j_manual,
            thread=threading.current_thread(),
            process_holder=[None],
            cancel_event=threading.Event(),
            pause_event=manual_pause_evt,
        )
        with sched._lock:
            sched._active_jobs[j_run] = h_run
            sched._active_jobs[j_manual] = h_manual

        paused = sched.pause_all_active()
        assert paused == [j_run]
        assert sched._thermal_paused_job_ids == {j_run}
        assert h_run.pause_event.is_set() is True
        assert db.get_job(j_run)["status"] == "paused"
        assert db.get_job(j_manual)["status"] == "paused"
        assert db.get_job(j_queued)["status"] == "queued"

        resumed = sched.resume_thermal_paused()
        assert resumed == [j_run]
        assert sched._thermal_paused_job_ids == set()
        assert h_run.pause_event.is_set() is False
        assert db.get_job(j_run)["status"] == "running"
        # Manual pause must remain untouched
        assert h_manual.pause_event.is_set() is True
        assert db.get_job(j_manual)["status"] == "paused"
    finally:
        with sched._lock:
            sched._active_jobs.clear()
        sched.shutdown()
        hw.close()
        db.close()


def test_tab_hardware_sparkline_rolling_window_and_paint(qapp, tmp_path):
    from core.database import JobDatabase
    from core.hardware import HardwareManager, HardwareTelemetry
    from gui.tab_hardware import TabHardware, TelemetrySparklineWidget

    db = JobDatabase(str(tmp_path / "hw_spark.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    tab = TabHardware(hw, db)
    try:
        assert hasattr(tab, "sparkline_widget")
        assert isinstance(tab.sparkline_widget, TelemetrySparklineWidget)

        for i in range(165):
            telem = HardwareTelemetry(
                timestamp=1000.0 + i * 2.0,
                cpu_util=float((i * 3) % 100),
                cpu_temp_c=45.0 + (i % 35) if i % 10 != 0 else None,
                ram_used_mb=8192.0,
                ram_total_mb=16384.0,
                ram_percent=50.0,
                hdd_util=float((i * 2) % 90),
                hdd_temp_c=38.0,
                gpu_devices=[{"device_id": "0", "device_name": "GPU0", "gpu_util": float(i % 80), "enc_util": 20.0, "vram_used_mb": 512.0, "vram_total_mb": 4096.0, "temp_c": 52.0 + (i % 25)}],
            )
            tab.update_telemetry(telem)

        assert tab.sparkline_widget.sample_count == 150
        pix = tab.sparkline_widget.grab()
        assert not pix.isNull()
        assert pix.width() > 0 and pix.height() > 0
    finally:
        tab.close()
        hw.close()
        db.close()


def test_system_tray_controller_and_floating_hud(qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSystemTrayIcon
    from core.hardware import HardwareTelemetry
    from gui.system_tray import FloatingTelemetryHUD, StudioTrayController

    # Simulate offscreen CI where system tray is unavailable
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    tray = StudioTrayController()
    try:
        assert tray.tray_available is False
        tray.show()
        tray.hide()
        tray.show_message("Title", "Body")
        tray.set_tooltip("Test Tooltip")

        hits = []
        tray.show_window_requested.connect(lambda: hits.append("show"))
        tray.toggle_hud_requested.connect(lambda: hits.append("hud"))
        tray.jaap_increment_requested.connect(lambda: hits.append("jaap"))
        tray.pause_resume_queue_requested.connect(lambda: hits.append("pause"))
        tray.quit_app_requested.connect(lambda: hits.append("quit"))

        tray.act_show.trigger()
        tray.act_toggle_hud.trigger()
        tray.act_jaap.trigger()
        tray.act_pause_resume.trigger()
        tray.act_quit.trigger()
        assert hits == ["show", "hud", "jaap", "pause", "quit"]

        tray.set_queue_paused(True)
        assert "Resume" in tray.act_pause_resume.text()
        tray.set_queue_paused(False)
        assert "Pause" in tray.act_pause_resume.text()
    finally:
        tray.cleanup()

    hud = FloatingTelemetryHUD()
    try:
        flags = hud.windowFlags()
        assert bool(flags & Qt.FramelessWindowHint)
        assert bool(flags & Qt.WindowStaysOnTopHint)
        assert hud.testAttribute(Qt.WA_TranslucentBackground)

        telem = HardwareTelemetry(
            timestamp=10.0,
            cpu_util=42.0,
            cpu_temp_c=61.0,
            ram_percent=55.0,
            hdd_util=18.0,
            hdd_temp_c=37.0,
            gpu_devices=[{"device_name": "GPU0", "gpu_util": 73.0, "temp_c": 66.0}],
        )
        hud.update_telemetry(telem, thermal_paused=False, active_jobs=1)
        pill = hud.lbl_telemetry.text()
        assert "CPU 42%" in pill
        assert "RAM 55%" in pill
        assert "GPU 73%" in pill
        assert "HDD 18%" in pill

        hud_hits = []
        hud.jaap_increment_requested.connect(lambda: hud_hits.append("jaap"))
        hud.restore_hub_requested.connect(lambda: hud_hits.append("restore"))
        hud.btn_jaap.click()
        hud.btn_restore.click()
        assert hud_hits == ["jaap", "restore"]
    finally:
        hud.close()


def test_settings_and_mainwindow_thermal_guard_hud_and_tray_lifecycle(qapp, tmp_path):
    from core.hardware import HardwareTelemetry
    from core.mantra_jaap_engine import active_mantra, load_state_from_db
    from gui.main_window import MainWindow

    win = MainWindow(db_path=str(tmp_path / "v5_task2.db"))
    try:
        settings_tab = win.tab_settings
        assert settings_tab.chk_minimize_to_tray.isChecked() is False
        assert settings_tab.chk_thermal_guard.isChecked() is False
        assert settings_tab.spin_thermal_temp.minimum() == 65
        assert settings_tab.spin_thermal_temp.maximum() == 105
        assert settings_tab.spin_thermal_temp.value() == 85

        settings_tab.chk_minimize_to_tray.setChecked(True)
        settings_tab.chk_thermal_guard.setChecked(True)
        settings_tab.spin_thermal_temp.setValue(88)
        settings_tab._save_settings(silent=True)

        assert win.db.get_setting("minimize_to_tray") == "1"
        assert win.db.get_setting("thermal_guard_enabled") == "1"
        assert win.db.get_setting("thermal_guard_temp_c") == "88"

        settings_tab.chk_thermal_guard.setChecked(False)
        settings_tab.reload_from_db()
        assert settings_tab.chk_thermal_guard.isChecked() is True
        assert settings_tab.spin_thermal_temp.value() == 88

        # Open floating HUD and evaluate thermal guard via _apply_telemetry_snapshot
        win.toggle_floating_hud()
        assert win.floating_hud is not None and win.floating_hud.isVisible()

        hot_telem = HardwareTelemetry(
            timestamp=100.0,
            cpu_util=92.0,
            cpu_temp_c=89.0,
            ram_percent=64.0,
            hdd_util=12.0,
            gpu_devices=[{"device_id": "0", "device_name": "GPU0", "gpu_util": 80.0, "temp_c": 75.0}],
        )
        win._apply_telemetry_snapshot(hot_telem)
        assert win._thermal_guard_paused is True
        assert win.toast_overlay.active_toast_count() >= 1
        assert "CPU 92%" in win.floating_hud.lbl_telemetry.text()

        # Cooldown below 88 - 5 = 83C resumes thermal guard
        cool_telem = HardwareTelemetry(
            timestamp=102.0,
            cpu_util=22.0,
            cpu_temp_c=81.0,
            ram_percent=50.0,
            hdd_util=5.0,
            gpu_devices=[{"device_id": "0", "device_name": "GPU0", "gpu_util": 10.0, "temp_c": 60.0}],
        )
        win._apply_telemetry_snapshot(cool_telem)
        assert win._thermal_guard_paused is False

        # Quick +1 Mantra Jaap works even before MantraJaapWorkspace is mounted
        before_count = active_mantra(load_state_from_db(win.db))["count"]
        win.quick_increment_jaap()
        after_count = active_mantra(load_state_from_db(win.db))["count"]
        assert after_count == before_count + 1
    finally:
        # Programmatic win.close() must never block even when minimize_to_tray is enabled
        assert win.close() is True


def test_scheduler_paused_queued_job_skipped_and_no_double_queue(tmp_path, monkeypatch):
    from core.database import JobDatabase
    from core.hardware import HardwareManager, HardwareTelemetry
    from core.scheduler import JobScheduler

    # Non-finite sensor values must never trigger thermal guard pause
    bad_telem = HardwareTelemetry(
        timestamp=8.0,
        cpu_temp_c=float("nan"),
        gpu_devices=[{"device_name": "GPU0", "temp_c": float("inf")}],
    )
    assert HardwareManager.evaluate_thermal_guard(bad_telem, currently_paused=False) == (False, "")

    db = JobDatabase(str(tmp_path / "sched_pause_queued.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    # Keep worker loop deterministic so we can assert exact queue and _execute_job state
    monkeypatch.setattr(JobScheduler, "_start_worker_threads", lambda self: None)
    sched = JobScheduler(db, hw, max_concurrent_jobs=1)
    try:
        src_file = tmp_path / "in.mp4"
        src_file.write_bytes(b"fake")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        temp_dir = tmp_path / "tmp_work"
        temp_dir.mkdir()

        jid = db.create_job(
            {
                "name": "queued_pause_test",
                "input_file": str(src_file),
                "output_dir": str(out_dir),
                "temp_dir": str(temp_dir),
            }
        )

        probe_calls = []

        def _fake_probe(path):
            probe_calls.append(path)
            raise RuntimeError("reached_ffmpeg_stage")

        monkeypatch.setattr(sched.video_engine, "probe_video_details", _fake_probe)

        # 1. Queue job, then pause queue before worker pops it
        sched.queue_job(jid)
        assert list(sched._queue.queue).count(jid) == 1
        paused = sched.pause_queue_manual()
        assert jid in paused
        assert db.get_job(jid)["status"] == "paused"

        # 2. If worker pops the stale queued item while paused, _execute_job must skip it cleanly
        popped = sched._queue.get_nowait()
        assert popped == jid
        sched._execute_job(popped)
        sched._queue.task_done()
        assert probe_calls == []
        assert db.get_job(jid)["status"] == "paused"

        # 3. Re-queue and pause again while still sitting in _queue, then resume: must not double-queue
        sched.resume_job(jid)
        assert list(sched._queue.queue).count(jid) == 1
        sched.pause_queue_manual()
        assert db.get_job(jid)["status"] == "paused"
        assert list(sched._queue.queue).count(jid) == 1

        resumed = sched.resume_queue_manual()
        assert resumed == [jid]
        assert db.get_job(jid)["status"] == "queued"
        assert list(sched._queue.queue).count(jid) == 1

        # 4. Now popping and executing runs normally (reaches probe_video_details once)
        popped2 = sched._queue.get_nowait()
        sched._execute_job(popped2)
        sched._queue.task_done()
        assert len(probe_calls) == 1
        assert sched._queue.empty()
    finally:
        with sched._lock:
            sched._active_jobs.clear()
        sched.shutdown()
        hw.close()
        db.close()


def test_workflow_pipeline_store_runner_and_dialog(qapp, tmp_path):
    from core.database import JobDatabase
    from core.workflow_pipeline import WorkflowPipeline, WorkflowRunner, WorkflowStep, WorkflowStore
    from gui.main_window import MainWindow

    db = JobDatabase(str(tmp_path / "wf.db"))
    try:
        store = WorkflowStore(db)
        starters = store.load_pipelines()
        assert len(starters) >= 2

        wf = WorkflowPipeline(
            id="wf_custom",
            name="Custom Test Chain",
            steps=[
                WorkflowStep(kind="cloud_backup", label="Backup", params={"format": "db"}),
                WorkflowStep(kind="toast_notify", label="Done", params={"message": "ok"}),
                WorkflowStep(kind="toast_notify", label="Disabled Step", enabled=False),
            ],
        )
        store.upsert_pipeline(wf)
        reloaded = store.get_pipeline("wf_custom")
        assert reloaded is not None
        assert len(reloaded.steps) == 3

        ran_steps = []
        report = WorkflowRunner.run_pipeline(
            reloaded,
            handlers={
                "cloud_backup": lambda st, _log: (ran_steps.append(st.kind), {"ok": True})[1],
                "toast_notify": lambda st, _log: (ran_steps.append(st.kind), {"ok": True})[1],
            },
        )
        assert report.success is True
        assert report.steps_completed == 2
        assert ran_steps == ["cloud_backup", "toast_notify"]

        assert store.delete_pipeline("wf_custom") is True
        assert store.get_pipeline("wf_custom") is None
    finally:
        db.close()

    win = MainWindow(db_path=str(tmp_path / "wf_gui.db"))
    try:
        assert hasattr(win.welcome_screen, "btn_workflows")
        dlg = win.build_workflow_pipelines_dialog()
        assert dlg.list_pipelines.count() >= 2
        # Select quick backup recipe and add a harmless toast-only workflow and run it via GUI
        dlg.handlers["cloud_backup"] = lambda st, log: (log("Mock backup ok"), {"uploaded": "mock.db"})[1]
        dlg.list_pipelines.setCurrentRow(1)
        dlg._on_run_clicked()
        import time as _twf
        for _ in range(100):
            qapp.processEvents()
            if not dlg._running:
                break
            _twf.sleep(0.02)
        assert dlg._running is False
        assert "Completed" in dlg.lbl_run_status.text()
        dlg.close()
    finally:
        win.close()


def test_scheduled_cloud_backup_retention_and_config(qapp, tmp_path):
    import datetime
    import time
    from core.cloud_backup import (
        CloudBackupManager,
        CloudBackupScheduler,
        CloudProviderTarget,
        load_cloud_config,
        save_cloud_config,
    )
    from core.database import JobDatabase
    from gui.main_window import MainWindow

    db = JobDatabase(str(tmp_path / "sched_cloud.db"))
    sync_dir = tmp_path / "CloudSync"
    sync_dir.mkdir()
    try:
        cfg = load_cloud_config(db)
        cfg["last_provider"] = "custom_folder"
        cfg["custom_folder"] = str(sync_dir)
        cfg["auto_schedule"]["enabled"] = True
        cfg["auto_schedule"]["interval_minutes"] = 15
        cfg["auto_schedule"]["keep_last_n"] = 2
        cfg["auto_schedule"]["on_exit"] = True
        save_cloud_config(db, cfg)

        assert CloudBackupScheduler.is_due(cfg) is True

        target = CloudProviderTarget("custom_folder", "Custom", "local_folder", str(sync_dir), detected=True)
        for i in range(4):
            f = sync_dir / f"HyperSetTools_CloudBackup_20261222_00000{i}.db"
            f.write_bytes(b"SQLite" + bytes([i]))
            os.utime(f, (1700000000 + i * 10, 1700000000 + i * 10))

        pruned = CloudBackupManager.prune_old_backups(target, cfg, keep_last_n=2, db=db)
        assert len(pruned) == 2
        remaining = [e.name for e in CloudBackupManager.list_backups(target, cfg, db=db)]
        assert len(remaining) == 2
        assert "HyperSetTools_CloudBackup_20261222_000003.db" in remaining
        assert "HyperSetTools_CloudBackup_20261222_000002.db" in remaining

        res = CloudBackupScheduler.run_backup_once(
            db,
            stage_export_fn=lambda p, _fmt: db.export_global_db(p),
            keep_last_n=2,
            target=target,
        )
        assert res["ok"] is True
        assert len(CloudBackupManager.list_backups(target, cfg, db=db)) == 2
        updated_cfg = load_cloud_config(db)
        assert updated_cfg["auto_schedule"]["last_run_iso"]
        assert CloudBackupScheduler.is_due(updated_cfg, now_ts=time.time()) is False
        # Future interval becomes due again
        assert CloudBackupScheduler.is_due(
            updated_cfg,
            now_ts=(datetime.datetime.now(datetime.timezone.utc).timestamp() + 2000),
        ) is True
    finally:
        db.close()

    win = MainWindow(db_path=str(tmp_path / "dlg_cloud.db"))
    try:
        dlg = win.build_cloud_backup_dialog()
        dlg.chk_auto_backup.setChecked(True)
        dlg.spin_auto_interval.setValue(30)
        dlg.chk_auto_on_exit.setChecked(True)
        dlg.spin_keep_last_n.setValue(5)
        dlg._save_schedule_settings()
        reloaded = load_cloud_config(win.db)
        assert reloaded["auto_schedule"]["enabled"] is True
        assert reloaded["auto_schedule"]["interval_minutes"] == 30
        assert reloaded["auto_schedule"]["on_exit"] is True
        assert reloaded["auto_schedule"]["keep_last_n"] == 5
        dlg.close()
    finally:
        win.close()


def test_app_updater_asset_selection_sha256_and_version_bump(tmp_path, monkeypatch):
    import hashlib
    import io
    import build_release
    from core import app_updater
    from gui import about_dialog
    from installer_app import setup_ui, win_integration

    assert app_updater.APP_VERSION == "6.0.0"
    assert about_dialog.APP_VERSION == "6.0.0"
    assert build_release.VERSION == "6.0.0"
    assert setup_ui.APP_VERSION == "6.0.0"
    assert win_integration.APP_VERSION == "6.0.0"

    sample_assets = [
        {"name": "HyperSetTools_Setup.exe", "browser_download_url": "https://example.com/Setup.exe", "size": 100},
        {"name": "HyperSetTools_WinARM64_Setup.exe", "browser_download_url": "https://example.com/ARM64.exe", "size": 100},
        {"name": "HyperSetTools_6.0.0_linux_amd64.deb", "browser_download_url": "https://example.com/app.deb", "size": 100},
        {"name": "HyperSetTools_6.0.0_macOS_arm64.dmg", "browser_download_url": "https://example.com/app.dmg", "size": 100},
        {"name": "HyperSetTools_Setup.exe.sha256", "browser_download_url": "https://example.com/Setup.sha256", "size": 64},
    ]

    assert app_updater.select_release_asset(sample_assets, "win32", "AMD64")["name"] == "HyperSetTools_Setup.exe"
    assert app_updater.select_release_asset(sample_assets, "win32", "ARM64")["name"] == "HyperSetTools_WinARM64_Setup.exe"
    assert app_updater.select_release_asset(sample_assets, "linux", "x86_64")["name"] == "HyperSetTools_6.0.0_linux_amd64.deb"
    assert app_updater.select_release_asset(sample_assets, "darwin", "arm64")["name"] == "HyperSetTools_6.0.0_macOS_arm64.dmg"

    payload = b"MZ-hyper-set-tools-installer-bytes"
    good_sha = hashlib.sha256(payload).hexdigest()
    assert app_updater.parse_sha256_text(f"{good_sha} *HyperSetTools_Setup.exe\n", "HyperSetTools_Setup.exe") == good_sha

    class _FakeResp(io.BytesIO):
        def __init__(self, data: bytes):
            super().__init__(data)
            self.headers = {"Content-Length": str(len(data))}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    monkeypatch.setattr(app_updater.urllib.request, "urlopen", lambda req, timeout=30.0: _FakeResp(payload))

    dest = tmp_path / "dl" / "HyperSetTools_Setup.exe"
    info = app_updater.download_verified_asset(
        "https://example.com/Setup.exe",
        str(dest),
        expected_sha256=good_sha,
        expected_size=len(payload),
    )
    assert os.path.isfile(dest)
    assert dest.read_bytes() == payload
    assert info["sha256_verified"] is True

    # Corrupted checksum must fail closed and clean up .part without overwriting
    bad_dest = tmp_path / "dl" / "Bad_Setup.exe"
    with pytest.raises(ValueError, match="SHA-256"):
        app_updater.download_verified_asset(
            "https://example.com/Setup.exe",
            str(bad_dest),
            expected_sha256="0" * 64,
        )
    assert not os.path.exists(bad_dest)
    assert not os.path.exists(str(bad_dest) + ".part")

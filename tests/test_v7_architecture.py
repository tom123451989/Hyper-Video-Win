"""Tests for Hyper Set Tools v7.0.0 ('Prism Workspace OS') - Wave 1."""

from __future__ import annotations

import os
import sys
import types

import pytest
from PIL import Image


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_v7_prism_halo_icon_and_workspace_icos(qapp, tmp_path):
    import create_icon
    from gui import icons
    from gui.workspace_registry import WORKSPACE_SPECS

    # 1. Flagship v7 Prism Halo master icon (512x512 RGBA PNG + multi-res ICO)
    res = create_icon.create_app_icon(output_dir=str(tmp_path))
    assert os.path.isfile(res["png"])
    assert os.path.isfile(res["ico"])
    assert os.path.getsize(res["ico"]) > 0

    with Image.open(res["png"]) as im:
        assert im.size == (512, 512)
        assert im.mode == "RGBA"
        # Transparent rounded corner, opaque sculpted prism center
        assert im.getpixel((2, 2))[3] == 0
        assert im.getpixel((256, 256))[3] > 210

    expected_sizes = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}
    with Image.open(res["ico"]) as ico:
        ico_sizes = set(ico.info.get("sizes") or ())
        assert expected_sizes.issubset(ico_sizes), f"Missing ICO sizes: {expected_sizes - ico_sizes}"

    # 2. All 11 canonical workspace keys get non-empty multi-res .ico files
    badges = create_icon.create_workspace_ico_badges(output_dir=str(tmp_path / "app_icons"))
    canonical_keys = {spec.key for spec in WORKSPACE_SPECS}
    assert len(canonical_keys) == 11
    assert set(badges.keys()) == canonical_keys
    for key in canonical_keys:
        ico_p = badges[key]
        assert os.path.isfile(ico_p), f"Missing badge .ico for {key}"
        assert os.path.getsize(ico_p) > 0, f"Empty badge .ico for {key}"

    # 3. Five new v7 spatial/scene/shelf SVG icons exist and render non-null pixmaps
    new_icons = ("layout_split_v", "layout_cockpit", "layout_quad", "shelf", "scene")
    welcome_body = icons.APP_ICON_KEYS["welcome"]
    for name in new_icons:
        defined_body = icons.APP_ICON_KEYS.get(name) or icons._EXTRA_SVG_PATHS.get(name)
        assert defined_body, f"Missing SVG definition for '{name}'"
        assert defined_body != welcome_body
        qicon = icons.get_svg_icon(name, "#38BDF8", 20)
        assert not qicon.isNull(), f"Null QIcon for '{name}'"
        pm = icons.render_svg_pixmap(name, "#38BDF8", 20)
        assert not pm.isNull() and pm.width() == 20 and pm.height() == 20


def test_dwm_mica_and_reduce_motion_token_budget(qapp, tmp_path):
    from gui.main_window import MainWindow
    from gui.theme import (
        THEME_CHOICES,
        apply_dwm_window_frame,
        compile_app_qss,
        effective_anim_ms,
        is_mica_enabled,
        is_reduced_motion,
        is_windows_11_22h2,
        set_mica_enabled,
        set_reduced_motion,
    )

    prev_mica = is_mica_enabled()
    prev_motion = is_reduced_motion()
    try:
        # 1. All 5 themes compile cleanly under 18,000 bytes with custom accent
        assert len(THEME_CHOICES) == 5
        for key, _label in THEME_CHOICES:
            qss = compile_app_qss(key, "#38BDF8")
            assert isinstance(qss, str) and len(qss) > 1000
            assert len(qss.encode("utf-8")) < 18000, f"QSS for '{key}' exceeded 18KB budget: {len(qss.encode('utf-8'))}"
            assert "#38BDF8" in qss

        # 2. OS check helper always returns bool safely
        assert isinstance(is_windows_11_22h2(), bool)

        # 3. Runtime flags for Mica and Reduce Motion
        set_mica_enabled(True)
        assert is_mica_enabled() is True
        set_mica_enabled(False)
        assert is_mica_enabled() is False

        set_reduced_motion(False)
        assert is_reduced_motion() is False
        assert effective_anim_ms(180) == 180
        assert effective_anim_ms(0) == 0
        assert effective_anim_ms(-12) == 0

        set_reduced_motion(True)
        assert is_reduced_motion() is True
        assert effective_anim_ms(180) == 0

        # 4. Offscreen safety for apply_dwm_window_frame
        win = MainWindow(db_path=str(tmp_path / "dwm_offscreen.db"))
        try:
            win.show()
            qapp.processEvents()
            set_mica_enabled(True)
            apply_dwm_window_frame(win)
            apply_dwm_window_frame(win, "liquid_glass")
            set_mica_enabled(False)
            apply_dwm_window_frame(win, "dark")
        finally:
            win.close()
    finally:
        set_mica_enabled(prev_mica)
        set_reduced_motion(prev_motion)


def test_apply_dwm_window_frame_backdrop_modes(qapp, monkeypatch):
    import ctypes
    from PySide6.QtWidgets import QWidget
    from gui import theme

    calls = []

    class _FakeDwmapi:
        def DwmSetWindowAttribute(self, hwnd, attr, pv_attr, cb_attr):
            calls.append((hwnd, attr, ctypes.cast(pv_attr, ctypes.POINTER(ctypes.c_int)).contents.value))
            return 0

    fake_windll = types.SimpleNamespace(dwmapi=_FakeDwmapi())
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)
    monkeypatch.setattr(theme, "is_windows_11_22h2", lambda: True)

    class _FakeWin(QWidget):
        def isWindow(self):
            return True

        def isVisible(self):
            return True

        def winId(self):
            return 12345

    win = _FakeWin()
    prev_mica = theme.is_mica_enabled()
    try:
        # Mica enabled on dark -> DWMWA_SYSTEMBACKDROP_TYPE (38) = 2 (Mica)
        calls.clear()
        theme.set_mica_enabled(True)
        theme.apply_dwm_window_frame(win, "dark")
        assert (12345, 38, 2) in calls

        # Mica enabled on liquid_glass -> 3 (Acrylic)
        calls.clear()
        theme.apply_dwm_window_frame(win, "liquid_glass")
        assert (12345, 38, 3) in calls

        # Mica disabled -> 0 (Auto)
        calls.clear()
        theme.set_mica_enabled(False)
        theme.apply_dwm_window_frame(win, "dark")
        assert (12345, 38, 0) in calls

        # Non-Win11-22H2 build -> never sends attribute 38
        calls.clear()
        monkeypatch.setattr(theme, "is_windows_11_22h2", lambda: False)
        theme.set_mica_enabled(True)
        theme.apply_dwm_window_frame(win, "dark")
        assert not any(attr == 38 for _, attr, _ in calls)
    finally:
        theme.set_mica_enabled(prev_mica)


def test_mica_and_reduce_motion_settings_persistence(qapp, tmp_path):
    from gui.main_window import MainWindow
    from gui.theme import effective_anim_ms, is_mica_enabled, is_reduced_motion, set_mica_enabled, set_reduced_motion

    db_path = str(tmp_path / "v7_prefs.db")
    prev_mica = is_mica_enabled()
    prev_motion = is_reduced_motion()
    try:
        set_mica_enabled(False)
        set_reduced_motion(False)

        win = MainWindow(db_path=db_path)
        try:
            assert is_mica_enabled() is False
            assert is_reduced_motion() is False
            ts = win.tab_settings
            assert hasattr(ts, "chk_mica_backdrop")
            assert hasattr(ts, "chk_reduce_motion")
            ts.chk_mica_backdrop.setChecked(True)
            ts.chk_reduce_motion.setChecked(True)
            ts._save_settings(silent=True)
            assert win.db.get_setting("app_mica_backdrop") == "1"
            assert win.db.get_setting("app_reduce_motion") == "1"
            assert is_mica_enabled() is True
            assert is_reduced_motion() is True
            assert effective_anim_ms(180) == 0
        finally:
            win.close()

        # Reset runtime globals and confirm MainWindow restores them from SQLite on cold boot
        set_mica_enabled(False)
        set_reduced_motion(False)

        win2 = MainWindow(db_path=db_path)
        try:
            assert is_mica_enabled() is True
            assert is_reduced_motion() is True
            assert effective_anim_ms(180) == 0
            assert win2.tab_settings.chk_mica_backdrop.isChecked() is True
            assert win2.tab_settings.chk_reduce_motion.isChecked() is True
        finally:
            win2.close()
    finally:
        set_mica_enabled(prev_mica)
        set_reduced_motion(prev_motion)


def test_spatial_layouts_scenes_and_close_safety(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QLabel
    from core.database import ASSET_SHELF_SETTING_KEY, MAX_ASSET_SHELF_ITEMS, WORKSPACE_SCENES_SETTING_KEY, JobDatabase
    from gui import main_window as mw_mod
    from gui.main_window import MainWindow
    from gui.studio_chrome import ActivityDrawer, StudioAppDock, StudioTopBar, WorkspaceTabHost
    from gui.theme import set_reduced_motion

    # 1. Standalone WorkspaceTabHost spatial modes across 4 singleton widgets
    flushed, disposed = [], []

    class DummyPane(QLabel):
        def flush_state_to_db(self):
            flushed.append(self.text())

        def dispose_workspace(self):
            disposed.append(self.text())

    hub = QLabel("Hub")
    host = WorkspaceTabHost(hub)
    host.resize(1200, 800)
    host.show()

    w_hv = host.mount_singleton("hypervideo", lambda: DummyPane("HV"))
    w_tw = host.mount_singleton("textwriter", lambda: DummyPane("TW"))
    w_mj = host.mount_singleton("mantrajaap", lambda: DummyPane("MJ"))
    w_ss = host.mount_singleton("spreadsheet", lambda: DummyPane("SS"))
    panes = (w_hv, w_tw, w_mj, w_ss)
    all_keys = ("hypervideo", "textwriter", "mantrajaap", "spreadsheet")

    layout_events = []
    host.layout_changed.connect(lambda mode, keys: layout_events.append((mode, keys)))

    expected = [
        ("single", ("hypervideo",), 1, False),
        ("split_h", ("hypervideo", "textwriter"), 2, True),
        ("split_v", ("hypervideo", "textwriter"), 2, True),
        ("cockpit_1_2", ("hypervideo", "textwriter", "mantrajaap"), 3, True),
        ("quad_2_2", all_keys, 4, True),
    ]
    for mode, keys, exp_count, exp_split in expected:
        assert host.set_layout_mode(mode, keys) is True
        qapp.processEvents()
        assert host.layout_mode() == mode
        assert host.layout_keys() == keys
        assert len(host.layout_keys()) == exp_count
        visible = [w for w in panes if w.isVisible()]
        assert len(visible) == exp_count, f"Expected {exp_count} visible panes in {mode}, got {len(visible)}"
        assert host.is_split_active() is exp_split
        if mode == "single":
            assert host.split_keys() == ()
        else:
            assert host.split_keys() == keys

    assert layout_events[-1] == ("quad_2_2", all_keys)
    # Invalid / duplicate keys guard
    assert host.set_layout_mode("split_h", ("hypervideo", "hypervideo")) is False
    assert host.set_layout_mode("unknown_layout", all_keys) is False

    # 2. Export & close safety from quad_2_2 -> cockpit_1_2 -> split_h -> single -> welcome
    exported = host.export_scene(name="Quad Studio")
    assert exported["layout_mode"] == "quad_2_2"
    assert exported["keys"] == list(all_keys)

    assert host.close_tab("textwriter") is True
    qapp.processEvents()
    assert flushed == ["TW"] and disposed == ["TW"]
    assert "textwriter" not in host.mounted_keys()
    assert host.layout_mode() == "cockpit_1_2"
    assert len(host.layout_keys()) == 3
    assert "textwriter" not in host.layout_keys()
    assert len([w for w in (w_hv, w_mj, w_ss) if w.isVisible()]) == 3

    # Detach (popout) from cockpit_1_2 -> 2 panes without disposing widget
    detached = host.detach_workspace("mantrajaap")
    qapp.processEvents()
    assert detached is w_mj
    assert "MJ" not in disposed
    assert host.layout_mode() in ("split_h", "split_v")
    assert len(host.layout_keys()) == 2
    assert len([w for w in (w_hv, w_ss) if w.isVisible()]) == 2

    # Reattach and close remaining cleanly
    host.reattach_workspace("mantrajaap", w_mj)
    assert host.close_tab("spreadsheet") is True
    assert host.close_tab("mantrajaap") is True
    assert host.layout_mode() == "single"
    assert host.active_key() == "hypervideo"
    assert host.close_tab("hypervideo") is True
    assert host.layout_mode() == "single"
    assert host.active_key() == "welcome"
    host.close()

    # 3. JobDatabase Scene CRUD & Asset Shelf dedup/max-20 persistence
    db_path = str(tmp_path / "spatial.db")
    db = JobDatabase(db_path)
    try:
        saved = db.save_workspace_scene(
            name="Video Cockpit",
            layout_mode="cockpit_1_2",
            keys=["hypervideo", "textwriter", "spreadsheet"],
            active_key="hypervideo",
        )
        assert saved["id"]
        assert db.get_setting(WORKSPACE_SCENES_SETTING_KEY)
        scenes = db.list_workspace_scenes()
        assert len(scenes) == 1
        assert scenes[0]["name"] == "Video Cockpit"
        assert scenes[0]["layout_mode"] == "cockpit_1_2"
        assert scenes[0]["keys"] == ["hypervideo", "textwriter", "spreadsheet"]

        # Apply saved scene onto fresh host
        host2 = WorkspaceTabHost(QLabel("Hub2"))
        host2.resize(1000, 700)
        host2.show()
        for k in ("hypervideo", "textwriter", "spreadsheet"):
            host2.mount_singleton(k, lambda key=k: QLabel(key))
        assert host2.apply_scene(scenes[0]) is True
        assert host2.layout_mode() == "cockpit_1_2"
        assert host2.layout_keys() == ("hypervideo", "textwriter", "spreadsheet")
        host2.close()

        # Asset Shelf dedup + pin preservation + max 20 items
        pinned_path = str(tmp_path / "pinned_clip.mp4")
        db.add_asset_shelf_item(pinned_path, app_key="hypervideo", pinned=True)
        db.add_asset_shelf_item(pinned_path, app_key="vl1", pinned=False)
        shelf = db.list_asset_shelf()
        assert len(shelf) == 1
        assert shelf[0]["pinned"] is True
        for i in range(25):
            db.add_asset_shelf_item(str(tmp_path / f"recent_{i}.md"), app_key="textwriter", pinned=False)
        shelf = db.list_asset_shelf()
        assert len(shelf) == MAX_ASSET_SHELF_ITEMS
        assert db.get_setting(ASSET_SHELF_SETTING_KEY)
        assert any(os.path.normcase(it["path"]) == os.path.normcase(os.path.abspath(pinned_path)) for it in shelf)

        # ActivityDrawer Asset Shelf offscreen rendering, button signals, and drag-to-pin (files + folders)
        from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDropEvent
        from PySide6.QtWidgets import QPushButton

        drawer = ActivityDrawer()
        opened_paths, pinned_events = [], []
        drawer.open_asset_requested.connect(opened_paths.append)
        drawer.pin_asset_requested.connect(lambda p, k: pinned_events.append((p, k)))
        drawer.set_asset_shelf(shelf[:4])
        assert drawer.asset_shelf_count() == 4
        # Exercise card open/pin buttons and header file/folder pickers
        card_btns = drawer._shelf_cards[0].findChildren(QPushButton)
        assert len(card_btns) == 2
        card_btns[0].click()
        card_btns[1].click()
        assert opened_paths == [shelf[0]["path"]]
        assert pinned_events[0] == (shelf[0]["path"], shelf[0]["app_key"])
        drawer.btn_pin_asset.click()
        drawer.btn_pin_folder.click()
        assert pinned_events[1] == ("", "")
        assert pinned_events[2] == ("", "__folder__")
        # Exercise drag-and-drop of both a file and a folder onto ActivityDrawer
        drop_file = tmp_path / "dropped_video.mp4"
        drop_file.write_bytes(b"mp4")
        drop_dir = tmp_path / "dropped_folder"
        drop_dir.mkdir()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(drop_file)), QUrl.fromLocalFile(str(drop_dir))])
        drag_ev = QDragEnterEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        drawer.dragEnterEvent(drag_ev)
        assert drag_ev.isAccepted()
        drop_ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        drawer.dropEvent(drop_ev)
        assert drop_ev.isAccepted()
        dropped_paths = {os.path.normcase(p) for p, _k in pinned_events[3:]}
        assert os.path.normcase(os.path.normpath(str(drop_file))) in dropped_paths
        assert os.path.normcase(os.path.normpath(str(drop_dir))) in dropped_paths
        drawer.update_theme_ui("dark")
        drawer.close()

        # StudioTopBar layout menu button, active check-state refresh & signals
        bar = StudioTopBar()
        requested_modes = []
        save_hits = []
        bar.layout_mode_requested.connect(requested_modes.append)
        bar.save_scene_requested.connect(lambda: save_hits.append(True))
        assert hasattr(bar, "btn_layout")
        bar._layout_actions["quad_2_2"].trigger()
        bar._save_scene_action.trigger()
        assert requested_modes == ["quad_2_2"]
        assert save_hits == [True]
        bar.set_layout_mode("quad_2_2")
        assert bar._layout_actions["quad_2_2"].isChecked() is True
        assert bar._layout_actions["single"].isChecked() is False
        # Switching layout without calling update_theme_ui must update menu check-state & icon
        bar.set_layout_mode("cockpit_1_2")
        assert bar._layout_actions["cockpit_1_2"].isChecked() is True
        assert bar._layout_actions["quad_2_2"].isChecked() is False
        assert not bar._layout_actions["cockpit_1_2"].icon().isNull()
        bar.update_theme_ui("liquid_glass")
        assert bar._layout_actions["cockpit_1_2"].isChecked() is True
        bar.close()

        # StudioAppDock respects Reduce Motion
        from gui.theme import is_reduced_motion
        prev_motion = is_reduced_motion()
        try:
            set_reduced_motion(True)
            dock = StudioAppDock(collapsed=True)
            dock.set_collapsed(False, animate=True)
            assert not dock.is_collapsed and dock.maximumWidth() == dock.expanded_width
            dock.close()
        finally:
            set_reduced_motion(prev_motion)

        assert db.delete_workspace_scene(saved["id"]) is True
        assert db.list_workspace_scenes() == []
    finally:
        db.close()

    # 4. MainWindow integration: scenes strip, active_key guard, recent pin, Ctrl+K, shelf, popout DWM
    dwm_calls = []
    monkeypatch.setattr(
        mw_mod,
        "apply_dwm_window_frame",
        lambda w, t=None, mica_enabled=None: dwm_calls.append((w, t)),
    )
    win = MainWindow(db_path=db_path)
    try:
        win.show()
        qapp.processEvents()

        # Explicit keys saved while currently on Hub ('welcome') must NOT store mismatched active_key='welcome'
        assert win.tab_host.active_key() == "welcome"
        saved_scene = win.save_workspace_scene(
            "Writing Trio",
            layout_mode="cockpit_1_2",
            keys=["textwriter", "spreadsheet", "mantrajaap"],
        )
        assert saved_scene["active_key"] == "textwriter"
        assert win.welcome_screen.scene_count() >= 1
        assert win.apply_workspace_scene(saved_scene) is True
        assert win.tab_host.layout_mode() == "cockpit_1_2"
        assert win.tab_host.layout_keys() == ("textwriter", "spreadsheet", "mantrajaap")

        sample_note = tmp_path / "shelf_note.md"
        sample_note.write_text("hello", encoding="utf-8")
        win._handle_routed_file("textwriter", str(sample_note))
        assert any(
            os.path.normcase(it["path"]) == os.path.normcase(os.path.abspath(str(sample_note)))
            for it in win.db.list_asset_shelf()
        )
        assert win.activity_drawer.asset_shelf_count() >= 1

        # Recent job with existing local input_file gets a pin-to-shelf button on WelcomeScreen
        recent_vid = tmp_path / "recent_job.mp4"
        recent_vid.write_bytes(b"vid")
        win.db.create_job({"name": "PinRecentJob", "input_file": str(recent_vid)})
        win.welcome_screen.refresh_recent_strip(win.db)
        assert len(win.welcome_screen._recent_pin_buttons) >= 1
        win.welcome_screen._recent_pin_buttons[0].click()
        assert any(
            os.path.normcase(it["path"]) == os.path.normcase(os.path.abspath(str(recent_vid))) and it["pinned"]
            for it in win.db.list_asset_shelf()
        )

        dlg = win.build_command_palette()
        labels = [dlg.list_actions.item(i).text() for i in range(dlg.list_actions.count())]
        dlg.close()
        assert any("Quad" in lbl for lbl in labels)
        assert any("Cockpit" in lbl for lbl in labels)
        assert any("Writing Trio" in lbl for lbl in labels)

        pop = win.popout_workspace("textwriter")
        assert pop is not None
        assert any(w is pop for w, _t in dwm_calls), "Expected apply_dwm_window_frame(pop, theme) on popout"
        pop.close()
        qapp.processEvents()
    finally:
        win.close()
        qapp.processEvents()


def test_thermal_guard_hysteresis_and_workflow_tokens(qapp, tmp_path):
    import datetime
    import json
    import threading
    from core.database import JobDatabase
    from core.hardware import GPUDevice, HardwareManager
    from core.scheduler import ActiveJobHandle, JobScheduler
    from core.spreadsheet_engine import load_workbook_from_db
    from core.workflow_pipeline import (
        STEP_KINDS,
        WorkflowPipeline,
        WorkflowRunner,
        WorkflowStep,
        WorkflowStore,
        WorkflowWatchPoller,
        build_default_db_handlers,
        evaluate_watch_triggers,
        validate_pipeline,
    )
    from gui.tab_hardware import TabHardware
    from gui.workflow_dialog import WorkflowPipelinesDialog

    db = JobDatabase(str(tmp_path / "v7_task3.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    # Inject heterogeneous mock GPUs + CPU fallback
    hw.devices = [
        GPUDevice(
            index=0,
            name="NVIDIA RTX Mock",
            vendor="NVIDIA",
            vram_total_mb=12288.0,
            supported_codecs=["h264_nvenc"],
            preferred_codec="h264_nvenc",
            is_available=True,
        ),
        GPUDevice(
            index=0,
            name="AMD Radeon Mock",
            vendor="AMD",
            vram_total_mb=8192.0,
            supported_codecs=["h264_amf"],
            preferred_codec="h264_amf",
            is_available=True,
        ),
        GPUDevice(
            index=0,
            name="Host CPU Processor",
            vendor="CPU",
            vram_total_mb=0.0,
            supported_codecs=["libx264"],
            preferred_codec="libx264",
            is_available=True,
        ),
    ]
    hw.query_nvidia_telemetry = lambda: []  # keep deterministic headless

    sched = JobScheduler(db, hw, max_concurrent_jobs=1)
    try:
        # 1. Thermal Guard hysteresis + manual-vs-thermal pause isolation
        j_hot = db.create_job({"name": "active_render", "input_file": str(tmp_path / "a.mp4")})
        db.update_job(j_hot, status="running")
        j_manual = db.create_job({"name": "manual_paused", "input_file": str(tmp_path / "b.mp4")})
        db.update_job(j_manual, status="running")

        h_hot = ActiveJobHandle(
            job_id=j_hot,
            thread=threading.current_thread(),
            process_holder=[None],
            cancel_event=threading.Event(),
            pause_event=threading.Event(),
        )
        h_manual = ActiveJobHandle(
            job_id=j_manual,
            thread=threading.current_thread(),
            process_holder=[None],
            cancel_event=threading.Event(),
            pause_event=threading.Event(),
        )
        with sched._lock:
            sched._active_jobs[j_hot] = h_hot
            sched._active_jobs[j_manual] = h_manual

        # Pause j_manual explicitly via pause_job() -> must stay in _manual_paused_job_ids
        assert sched.pause_job(j_manual) is True
        assert j_manual in sched._manual_paused_job_ids
        assert h_manual.pause_event.is_set() is True

        # Inverted / equal resume_temp_c must enforce safe hysteresis (resume <= pause - 5.0 by default)
        cfg = sched.set_thermal_guard(True, pause_temp_c=85.0, resume_temp_c=86.0)
        assert cfg["pause_temp_c"] == 85.0
        assert cfg["resume_temp_c"] == 80.0

        # Feed 86.0C -> pauses active non-manual job only
        r_pause = sched.check_thermal_policy({"cpu_temp_c": 86.0})
        assert r_pause["action"] == "paused"
        assert r_pause["throttled"] is True
        assert sched._thermal_paused_job_ids == {j_hot}
        assert j_manual not in sched._thermal_paused_job_ids
        assert h_hot.pause_event.is_set() is True
        assert db.get_job(j_hot)["status"] == "paused"

        # Feed 83.0C (inside 80..85 hysteresis band) -> stays paused
        r_hold = sched.check_thermal_policy({"gpu_devices": [{"device_name": "NVIDIA RTX Mock", "temp_c": 83.0}]})
        assert r_hold["action"] == "hold_paused"
        assert r_hold["throttled"] is True
        assert h_hot.pause_event.is_set() is True
        assert j_hot in sched._thermal_paused_job_ids

        # Feed 79.0C (<= 80.0C) -> resumes thermal-paused job, keeps manual-paused job paused!
        r_resume = sched.check_thermal_policy({"cpu_temp_c": 79.0})
        assert r_resume["action"] == "resumed"
        assert r_resume["throttled"] is False
        assert r_resume["resumed_ids"] == [j_hot]
        assert h_hot.pause_event.is_set() is False
        assert db.get_job(j_hot)["status"] == "running"
        assert h_manual.pause_event.is_set() is True
        assert db.get_job(j_manual)["status"] == "paused"
        assert j_manual in sched._manual_paused_job_ids

        # User manually pauses a thermally paused job -> thermal resume must NOT overwrite it
        assert sched.check_thermal_policy({"cpu_temp_c": 88.0})["action"] == "paused"
        assert j_hot in sched._thermal_paused_job_ids
        assert sched.pause_job(j_hot) is True
        assert j_hot in sched._manual_paused_job_ids
        assert j_hot not in sched._thermal_paused_job_ids
        r_cool = sched.check_thermal_policy({"cpu_temp_c": 70.0})
        assert r_cool["action"] == "resumed"
        assert r_cool["resumed_ids"] == []
        assert h_hot.pause_event.is_set() is True
        assert db.get_job(j_hot)["status"] == "paused"

        status = sched.thermal_guard_status()
        assert status["enabled"] is True
        assert status["throttled"] is False
        assert status["last_temp_c"] == 70.0

        # 2. Heterogeneous Multi-GPU encoder load balancing + explicit override + CPU fallback
        pick1 = sched.select_balanced_encoder("Auto")
        pick2 = sched.select_balanced_encoder("Auto")
        pick3 = sched.select_balanced_encoder("Auto")
        assert {pick1["vendor"], pick2["vendor"]} == {"NVIDIA", "AMD"}
        assert pick3["vendor"] == pick1["vendor"]

        # Active load forces selection onto idle GPU
        hw.devices[0].active_jobs = 3
        hw.devices[1].active_jobs = 0
        assert sched.select_balanced_encoder("Auto")["vendor"] == "AMD"

        # Explicit device choice overrides load balancing
        forced_nv = sched.select_balanced_encoder("NVIDIA")
        assert forced_nv["vendor"] == "NVIDIA"
        assert forced_nv["codec"] == "h264_nvenc"
        forced_cpu = sched.select_balanced_encoder("CPU")
        assert forced_cpu["vendor"] == "CPU"
        assert forced_cpu["codec"] == "libx264"

        # 3. Workflow v2: new STEP_KINDS, context token substitution & persistence
        for k in ("textwriter_append", "spreadsheet_append_row", "loop100_scene"):
            assert k in STEP_KINDS

        sample_out = tmp_path / "renders" / "clip_final.mp4"
        sample_out.parent.mkdir(parents=True, exist_ok=True)
        sample_out.write_bytes(b"mp4")
        today_iso = datetime.date.today().isoformat()

        handlers = build_default_db_handlers(db)
        handlers["mp4auto_run"] = lambda st, log: {"output": str(sample_out), "job_count": 2}
        down_calls = []

        wf = WorkflowPipeline(
            id="wf_v7_chain",
            name="Render -> Notes -> Sheet -> Loop100",
            steps=[
                WorkflowStep(kind="mp4auto_run", label="Produce Clip", params={"cycles": 1}),
                WorkflowStep(
                    kind="textwriter_append",
                    label="Log to Notes",
                    params={
                        "tab_title": "Render Log",
                        "text": "{date} | {last_output} | {last_folder} | jobs={job_count}",
                    },
                ),
                WorkflowStep(
                    kind="spreadsheet_append_row",
                    label="Log to Sheet",
                    params={
                        "workbook_name": "Render Metrics",
                        "sheet_name": "Runs",
                        "values": ["{date}", "{last_output}", "{last_folder}", "{job_count}"],
                    },
                ),
                WorkflowStep(
                    kind="loop100_scene",
                    label="Stage Audio",
                    params={"audio_path": "{last_output}", "player_count": 40, "volume_pct": 65, "loop_enabled": False},
                ),
            ],
            watch_enabled=True,
            watch_folder=str(tmp_path / "watch"),
            watch_extensions=["mp4", ".wav"],
        )
        store = WorkflowStore(db)
        store.upsert_pipeline(wf)
        reloaded_wf = store.get_pipeline("wf_v7_chain")
        assert reloaded_wf is not None
        assert reloaded_wf.watch_enabled is True
        assert reloaded_wf.watch_folder == str(tmp_path / "watch")
        assert reloaded_wf.watch_config().normalized_extensions() == [".mp4", ".wav"]

        report = WorkflowRunner.run_pipeline(reloaded_wf, handlers=handlers)
        assert report.success is True
        assert report.steps_completed == 4
        # Saved template params must NOT have been mutated in place
        assert "{last_output}" in reloaded_wf.steps[1].params["text"]

        notes = json.loads(db.get_setting("textwriter_notes_json", "[]"))
        log_tab = next(t for t in notes if t["title"] == "Render Log")
        assert f"{today_iso} | {sample_out} | {sample_out.parent} | jobs=2" in log_tab["content"]

        wb = load_workbook_from_db(db)
        assert wb["name"] == "Render Metrics"
        runs_sh = next(s for s in wb["sheets"] if s["name"] == "Runs")
        assert runs_sh["cells"]["A1"]["raw"] == today_iso
        assert runs_sh["cells"]["B1"]["raw"] == str(sample_out)
        assert runs_sh["cells"]["C1"]["raw"] == str(sample_out.parent)
        assert runs_sh["cells"]["D1"]["raw"] == "2"

        loop_state = json.loads(db.get_setting("loop100_state", "{}"))
        assert loop_state["last_audio_path"] == str(sample_out)
        assert loop_state["player_count"] == 40
        assert loop_state["volume_pct"] == 65
        assert loop_state["loop_enabled"] is False

        # 4. Step failure MUST halt downstream {last_output} step & never leak prior run output
        fail_wf = WorkflowPipeline(
            id="wf_fail",
            name="Fail Propagation Test",
            steps=[
                WorkflowStep(kind="mp4auto_run", label="Broken Step", params={}),
                WorkflowStep(
                    kind="textwriter_append",
                    label="Should Not Run",
                    params={"tab_title": "Fail Log", "text": "LEAKED={last_output}"},
                ),
            ],
        )
        fail_handlers = dict(handlers)
        fail_handlers["mp4auto_run"] = lambda st, log: (_ for _ in ()).throw(RuntimeError("encode boom"))
        fail_handlers["textwriter_append"] = lambda st, log: (down_calls.append(st.params["text"]), {"ok": True})[1]
        fail_report = WorkflowRunner.run_pipeline(fail_wf, handlers=fail_handlers)
        assert fail_report.success is False
        assert fail_report.steps_completed == 0
        assert down_calls == []

        # Handler returning {"error": "..."} also halts downstream cleanly
        dict_err_handlers = dict(handlers)
        dict_err_handlers["mp4auto_run"] = lambda st, log: {"error": "soft failure", "output": "stale.mp4"}
        dict_err_handlers["textwriter_append"] = lambda st, log: (down_calls.append(st.params["text"]), {"ok": True})[1]
        dict_err_report = WorkflowRunner.run_pipeline(fail_wf, handlers=dict_err_handlers)
        assert dict_err_report.success is False
        assert down_calls == []

        # 5. Watch-folder stability poller ignores changing/first-seen files, triggers once stable
        watch_dir = tmp_path / "watch"
        watch_dir.mkdir(parents=True, exist_ok=True)
        drop_vid = watch_dir / "incoming.mp4"
        drop_vid.write_bytes(b"partial")
        poller = WorkflowWatchPoller(min_stable_polls=2)
        assert evaluate_watch_triggers([reloaded_wf], poller=poller) == []
        triggers = evaluate_watch_triggers([reloaded_wf], poller=poller)
        assert len(triggers) == 1
        assert triggers[0]["pipeline_id"] == "wf_v7_chain"
        assert triggers[0]["file_path"] == str(drop_vid)
        # Already triggered file must not fire again
        assert evaluate_watch_triggers([reloaded_wf], poller=poller) == []

        # 6. TabHardware Thermal Guard controls + persistence (offscreen)
        hw_tab = TabHardware(hw, db)
        try:
            assert hasattr(hw_tab, "chk_thermal_guard")
            assert hasattr(hw_tab, "spin_thermal_pause")
            assert hasattr(hw_tab, "lbl_thermal_resume")
            assert hasattr(hw_tab, "badge_thermal_policy")
            hw_tab.chk_thermal_guard.setChecked(True)
            hw_tab.spin_thermal_pause.setValue(87)
            assert db.get_setting("thermal_guard_enabled") == "1"
            assert db.get_setting("thermal_pause_temp_c") == "87"
            assert db.get_setting("thermal_guard_temp_c") == "87"
            assert "82" in hw_tab.lbl_thermal_resume.text()
            hw_tab.update_thermal_policy_status({"enabled": True, "throttled": True, "temp_c": 88.5, "source": "CPU", "reason": "hot"})
            assert "THROTTL" in hw_tab.badge_thermal_policy.text().upper()
        finally:
            hw_tab.close()

        # 7. WorkflowPipelinesDialog new steps, token chips, watch controls & Dry-Run validation (offscreen)
        dlg = WorkflowPipelinesDialog(db=db, handlers=handlers)
        try:
            combo_kinds = [dlg.combo_step_kind.itemData(i) for i in range(dlg.combo_step_kind.count())]
            assert "textwriter_append" in combo_kinds
            assert "spreadsheet_append_row" in combo_kinds
            assert "loop100_scene" in combo_kinds
            assert hasattr(dlg, "btn_validate_pipeline")
            assert hasattr(dlg, "chk_watch_enabled")
            assert hasattr(dlg, "edit_watch_folder")
            assert hasattr(dlg, "edit_watch_exts")
            assert set(dlg._token_buttons.keys()) == {"{last_output}", "{last_folder}", "{date}", "{job_count}"}

            dry = validate_pipeline(reloaded_wf, known_handlers=handlers.keys())
            assert dry["valid"] is True
            assert "{last_output}" in dry["tokens_used"]
            assert dlg.validate_current_pipeline()["valid"] is True
        finally:
            dlg.close()
    finally:
        with sched._lock:
            sched._active_jobs.clear()
        sched.shutdown()
        hw.close()
        db.close()


def test_v7_task3_review_fixes(qapp, tmp_path):
    import threading
    import time
    from PySide6.QtCore import QRunnable, QThreadPool
    from PySide6.QtWidgets import QLabel
    from core.database import JobDatabase
    from core.hardware import GPUDevice, HardwareManager, HardwareTelemetry
    from core.scheduler import JobScheduler
    from core.workflow_pipeline import WorkflowStep
    from gui.main_window import MainWindow

    # 1. JobScheduler._lock MUST NOT be held during query_nvidia_telemetry() subprocess call
    db = JobDatabase(str(tmp_path / "v7_r1_lock.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    hw.devices = [
        GPUDevice(index=0, name="RTX A", vendor="NVIDIA", preferred_codec="h264_nvenc", is_available=True),
        GPUDevice(index=1, name="RTX B", vendor="NVIDIA", preferred_codec="h264_nvenc", is_available=True),
    ]
    sched = JobScheduler(db, hw, max_concurrent_jobs=1)
    lock_free_in_probe = []
    try:
        def _fake_nv_query():
            # Probe lock acquisition from another thread to verify scheduler lock is not held
            acquired = []

            def _try_lock():
                ok = sched._lock.acquire(blocking=False)
                acquired.append(ok)
                if ok:
                    sched._lock.release()

            t = threading.Thread(target=_try_lock)
            t.start()
            t.join(timeout=2.0)
            lock_free_in_probe.append(acquired == [True])
            return [{"device_id": "0", "enc_util": 50.0}, {"device_id": "1", "enc_util": 10.0}]

        hw.query_nvidia_telemetry = _fake_nv_query
        pick = sched.select_balanced_encoder("Auto", reserve=True)
        assert lock_free_in_probe == [True], "JobScheduler._lock must not be held across query_nvidia_telemetry()"
        assert pick["index"] == 1
        assert pick["device"].active_jobs == 1
    finally:
        sched.shutdown()
        hw.close()
        db.close()

    # 2, 3, 4. Cross-thread QThreadPool reload signal, THROTTLED badge preservation, unsaved TabSettings preservation
    win = MainWindow(db_path=str(tmp_path / "v7_r1_mw.db"))
    try:
        reloaded_hits = []

        class _MockWorkspace(QLabel):
            def reload_from_db(self):
                reloaded_hits.append(threading.current_thread() is threading.main_thread())

        mock_tw = _MockWorkspace("mock_tw")
        win.tab_host.mount_singleton("textwriter", lambda: mock_tw)
        handlers = win._build_workflow_handlers()
        step = WorkflowStep(kind="textwriter_append", params={"tab_title": "BG", "text": "from worker"})
        done_evt = threading.Event()

        class _PoolJob(QRunnable):
            def run(self):
                try:
                    handlers["textwriter_append"](step, lambda _m: None)
                    handlers["toast_notify"](
                        WorkflowStep(kind="toast_notify", params={"title": "BG Toast", "message": "ok"}),
                        lambda _m: None,
                    )
                finally:
                    done_evt.set()

        QThreadPool.globalInstance().start(_PoolJob())
        assert done_evt.wait(timeout=5.0)
        for _ in range(25):
            qapp.processEvents()
            if reloaded_hits and win.toast_overlay.active_toast_count() >= 1:
                break
            time.sleep(0.01)
        assert reloaded_hits == [True], f"Expected GUI-thread reload from QThreadPool worker, got {reloaded_hits}"
        assert win.toast_overlay.active_toast_count() >= 1

        # Trigger live THROTTLED state via telemetry snapshot
        hw_tab = win.tab_hardware
        settings_tab = win.tab_settings
        hw_tab.chk_thermal_guard.setChecked(True)
        hw_tab.spin_thermal_pause.setValue(85)
        hot = HardwareTelemetry(timestamp=1.0, cpu_util=80.0, cpu_temp_c=89.0)
        win._apply_telemetry_snapshot(hot)
        assert win._thermal_guard_paused is True
        assert "THROTTL" in hw_tab.badge_thermal_policy.text().upper()

        # _apply_saved_settings() must NOT clobber live THROTTLED badge to NORMAL
        win._apply_saved_settings()
        assert "THROTTL" in hw_tab.badge_thermal_policy.text().upper()

        # Unsaved TabSettings edits must survive TabHardware thermal threshold/toggle changes
        orig_conc = settings_tab.spin_concurrency.value()
        settings_tab.spin_concurrency.setValue(min(8, orig_conc + 2))
        settings_tab.edit_def_output.setText(str(tmp_path / "unsaved_dir"))
        settings_tab.chk_minimize_to_tray.setChecked(True)

        hw_tab.spin_thermal_pause.setValue(84)
        # Badge stays THROTTLED and thermal field on TabSettings syncs
        assert "THROTTL" in hw_tab.badge_thermal_policy.text().upper()
        assert settings_tab.spin_thermal_temp.value() == 84
        # Unsaved non-thermal edits remain untouched!
        assert settings_tab.spin_concurrency.value() == min(8, orig_conc + 2)
        assert settings_tab.edit_def_output.text() == str(tmp_path / "unsaved_dir")
        assert settings_tab.chk_minimize_to_tray.isChecked() is True
    finally:
        win.close()
        qapp.processEvents()


def test_hypervideo_storyboard_and_mp4auto_live_diff(qapp, tmp_path, monkeypatch):
    import subprocess
    import threading
    import time
    from pathlib import Path
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QPixmap
    from core import ffmpeg_engine
    from core.database import JobDatabase
    from core.ffmpeg_engine import VideoEngine, cleanup_storyboard_dir, extract_storyboard_frames
    from core.hardware import HardwareManager
    from core.mp4auto_engine import MP4AutoEngine
    from core.workflow_pipeline import WorkflowPipeline, WorkflowStep, WorkflowStore
    from gui.main_window import MainWindow
    from gui.tab_mp4auto import MP4AutoWorkspace
    from gui.tab_queue import StoryboardStripWidget, TabQueue

    # 1. VideoEngine.extract_storyboard_frames + module function command building & fallbacks
    sample_vid = tmp_path / "source.mp4"
    sample_vid.write_bytes(b"fake-video-bytes")
    sb_dir = tmp_path / "sb_out"
    recorded_cmds = []

    def _make_dummy_png(out_file: str) -> None:
        pm = QPixmap(32, 18)
        pm.fill(Qt.cyan)
        assert pm.save(out_file, "PNG") or pm.save(out_file, "JPG")

    def _fake_run_ok(cmd, timeout=None, text=True, **kwargs):
        recorded_cmds.append(list(cmd))
        out_path = cmd[-1]
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        _make_dummy_png(out_path)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(ffmpeg_engine, "run_silent", _fake_run_ok)
    engine = VideoEngine(ffmpeg_bin="ffmpeg_mock", ffprobe_bin="ffprobe_mock")
    frames = engine.extract_storyboard_frames(
        str(sample_vid),
        count=4,
        duration_sec=20.0,
        output_dir=str(sb_dir),
    )
    assert len(frames) == 4
    assert len(recorded_cmds) == 4
    for idx, (entry, cmd) in enumerate(zip(frames, recorded_cmds)):
        assert cmd[0] == "ffmpeg_mock"
        assert "-ss" in cmd and "-i" in cmd and "-frames:v" in cmd
        assert cmd.index("-ss") < cmd.index("-i")
        assert entry["index"] == idx
        assert os.path.isfile(entry["path"])
        assert 0.0 <= entry["timestamp_sec"] < 20.0
    timestamps = [f["timestamp_sec"] for f in frames]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == 4

    # Deterministic temp cache dir when output_dir is omitted + cleanup helper
    det_frames_a = extract_storyboard_frames(str(sample_vid), count=2, duration_sec=10.0, ffmpeg_path="ffmpeg_mock")
    det_frames_b = extract_storyboard_frames(str(sample_vid), count=2, duration_sec=10.0, ffmpeg_path="ffmpeg_mock")
    assert len(det_frames_a) == 2
    assert os.path.dirname(det_frames_a[0]["path"]) == os.path.dirname(det_frames_b[0]["path"])
    det_dir = os.path.dirname(det_frames_a[0]["path"])
    assert os.path.isdir(det_dir)
    cleanup_storyboard_dir(det_dir)
    assert not os.path.exists(det_dir)

    # Graceful [] fallbacks: missing file, duration <= 0, missing binary, non-zero exit
    assert engine.extract_storyboard_frames(str(tmp_path / "nope.mp4"), count=4, duration_sec=10.0) == []
    assert engine.extract_storyboard_frames(str(sample_vid), count=4, duration_sec=0.0) == []
    assert engine.extract_storyboard_frames(str(sample_vid), count=4, duration_sec=-5.0) == []

    monkeypatch.setattr(
        ffmpeg_engine,
        "run_silent",
        lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError("ffmpeg missing")),
    )
    assert engine.extract_storyboard_frames(str(sample_vid), count=4, duration_sec=10.0, output_dir=str(tmp_path / "sb_miss")) == []

    monkeypatch.setattr(
        ffmpeg_engine,
        "run_silent",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="decode error"),
    )
    assert engine.extract_storyboard_frames(str(sample_vid), count=4, duration_sec=10.0, output_dir=str(tmp_path / "sb_fail")) == []

    # Restore success runner for StoryboardStripWidget async check
    monkeypatch.setattr(ffmpeg_engine, "run_silent", _fake_run_ok)

    # 2. MP4AutoEngine.preview_next_batch — exact summed suffix plan with zero disk mutation
    mp4_dir = tmp_path / "mp4_clips"
    mp4_dir.mkdir()
    c5 = mp4_dir / "clip_5.mp4"
    c10 = mp4_dir / "clip_10.mp4"
    c5.write_bytes(b"clip5")
    c10.write_bytes(b"clip10")
    before_listing = sorted(p.name for p in mp4_dir.iterdir())
    before_stats = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in mp4_dir.iterdir()}

    mp4_eng = MP4AutoEngine(ffmpeg_bin="ffmpeg_mock", ffprobe_bin="ffprobe_mock")
    dur_map = {"clip_5.mp4": 5.0, "clip_10.mp4": 10.0}
    monkeypatch.setattr(
        mp4_eng,
        "probe_media",
        lambda p: {"duration": dur_map[Path(p).name], "width": 1280, "height": 720, "has_audio": True}
        if Path(p).name in dur_map
        else None,
    )
    plan = mp4_eng.preview_next_batch(mp4_dir, prefix="clip_", target_duration="30", cycles=1)
    assert len(plan) == 1
    row = plan[0]
    assert row["source_files"] == ["clip_5.mp4", "clip_10.mp4"]
    assert row["planned_output_name"] == "clip_15.mp4"
    assert row["planned_output_path"] == str(mp4_dir / "clip_15.mp4")
    assert row["cumulative_seconds"] == pytest.approx(15.0)
    assert row["status"] == "ready"
    # Confirm zero disk mutations
    assert sorted(p.name for p in mp4_dir.iterdir()) == before_listing
    assert {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in mp4_dir.iterdir()} == before_stats
    assert not (mp4_dir / "clip_15.mp4").exists()

    # 3. TabQueue: StoryboardStripWidget click vs Shift+Click, async delivery, Batch Profile Matrix, Post-Job Workflow
    db_path = str(tmp_path / "v7_task4.db")
    db = JobDatabase(db_path)
    hw = HardwareManager(db=db, defer_probe=True)
    wf_store = WorkflowStore(db)
    wf_store.upsert_pipeline(
        WorkflowPipeline(
            id="wf_post_render",
            name="Post Render Hook",
            steps=[WorkflowStep(kind="toast_notify", label="Done Toast", params={"title": "OK", "message": "done"})],
        )
    )

    tq = TabQueue(db, hw)
    try:
        assert isinstance(tq.storyboard_strip, StoryboardStripWidget)
        tq.storyboard_strip.set_frames(frames, cache_dir=str(sb_dir), owns_cache_dir=False)
        assert tq.storyboard_strip.tile_count() == 4

        tile_in = tq.storyboard_strip._frame_buttons[1]
        tile_out = tq.storyboard_strip._frame_buttons[3]
        ev_in = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(4, 4),
            QPointF(4, 4),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        tile_in.mousePressEvent(ev_in)
        ev_out = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(4, 4),
            QPointF(4, 4),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.ShiftModifier,
        )
        tile_out.mousePressEvent(ev_out)
        assert tq.spin_trim_start.value() == pytest.approx(frames[1]["timestamp_sec"], abs=0.01)
        assert tq.spin_trim_end.value() == pytest.approx(frames[3]["timestamp_sec"], abs=0.01)
        assert tq.trim_timeline._start_sec == pytest.approx(frames[1]["timestamp_sec"], abs=0.01)
        assert tq.trim_timeline._end_sec == pytest.approx(frames[3]["timestamp_sec"], abs=0.01)

        # Async load via QThreadPool refreshes strip cleanly & evicts previous owned temp dir
        async_seen_main_thread = []
        orig_apply = tq.storyboard_strip._apply_loaded_frames

        def _spy_apply(gen, out_dir, loaded):
            async_seen_main_thread.append(threading.current_thread() is threading.main_thread())
            return orig_apply(gen, out_dir, loaded)

        monkeypatch.setattr(tq.storyboard_strip, "_apply_loaded_frames", _spy_apply)
        tq.storyboard_strip.load_video(str(sample_vid), duration_sec=16.0, count=3)
        deadline = time.time() + 5.0
        while time.time() < deadline and not async_seen_main_thread:
            qapp.processEvents()
            time.sleep(0.01)
        assert async_seen_main_thread == [True]
        assert tq.storyboard_strip.tile_count() == 3
        first_owned_dir = tq.storyboard_strip._cache_dir
        assert os.path.isdir(first_owned_dir)

        tq.storyboard_strip.cleanup()
        assert not os.path.exists(first_owned_dir)

        # Batch Profile Matrix updates queued jobs (and skips non-queued jobs)
        j1 = db.create_job({"name": "BatchA", "input_file": str(sample_vid), "speed_factor": 2.0, "join_times": 2, "full_repeats": 1, "status": "queued"})
        j2 = db.create_job({"name": "BatchB", "input_file": str(sample_vid), "speed_factor": 2.0, "join_times": 2, "full_repeats": 1, "status": "queued"})
        j_done = db.create_job({"name": "DoneC", "input_file": str(sample_vid), "speed_factor": 2.0, "join_times": 2, "full_repeats": 1, "status": "completed"})
        tq.refresh_queue()

        tq.spin_batch_speed.setValue(4.5)
        tq.spin_batch_join.setValue(5)
        tq.spin_batch_repeats.setValue(2)
        mute_idx = tq.combo_batch_audio.findData("mute")
        assert mute_idx >= 0
        tq.combo_batch_audio.setCurrentIndex(mute_idx)

        # Apply to selected row only (find row for j1 via UserRole)
        for r in range(tq.table.rowCount()):
            if tq.table.item(r, 0).data(Qt.UserRole) == j1:
                tq.table.selectRow(r)
                break
        assert tq.apply_batch_profile(scope="selected") == 1
        assert db.get_job(j1)["speed_factor"] == pytest.approx(4.5)
        assert db.get_job(j1)["join_times"] == 5
        assert db.get_job(j1)["full_repeats"] == 2
        assert db.get_job(j1)["include_audio"] == 0
        assert db.get_job(j2)["speed_factor"] == pytest.approx(2.0)

        # Apply to all queued updates j1 & j2, leaves completed job untouched
        loud_idx = tq.combo_batch_audio.findData("loudnorm")
        assert loud_idx >= 0
        tq.combo_batch_audio.setCurrentIndex(loud_idx)
        tq.spin_batch_speed.setValue(8.0)
        assert tq.apply_batch_profile(scope="queued") == 2
        assert db.get_job(j2)["speed_factor"] == pytest.approx(8.0)
        assert db.get_job(j2)["audio_loudnorm"] == 1
        assert db.get_job(j_done)["speed_factor"] == pytest.approx(2.0)

        # Post-Job Workflow Trigger combo persists in settings, presets & job payload
        wf_idx = tq.combo_post_workflow.findData("wf_post_render")
        assert wf_idx >= 0
        tq.combo_post_workflow.setCurrentIndex(wf_idx)
        assert db.get_setting("post_job_workflow_id") == "wf_post_render"
        payload = tq.build_job_payload(str(sample_vid), str(tmp_path))
        assert payload["chain_config_json"]["post_workflow_pipeline_id"] == "wf_post_render"
        pid = tq.save_current_preset("With WF")
        tq.combo_post_workflow.setCurrentIndex(0)
        assert tq.apply_preset_by_id(pid) is True
        assert tq.combo_post_workflow.currentData() == "wf_post_render"
    finally:
        tq.close()
        hw.close()
        db.close()

    # 4. MP4AutoWorkspace Live Folder Diff Preview + Watch status pill
    db2 = JobDatabase(db_path)
    hw2 = HardwareManager(db=db2, defer_probe=True)
    ws = MP4AutoWorkspace(hw2, db=db2)
    try:
        ws.folder_edit.setText(str(mp4_dir))
        ws.prefix_edit.setText("clip_")
        monkeypatch.setattr(
            ws.engine,
            "probe_media",
            lambda p: {"duration": dur_map[Path(p).name], "width": 1280, "height": 720, "has_audio": True}
            if Path(p).name in dur_map
            else None,
        )
        assert hasattr(ws, "badge_watch_status")
        assert hasattr(ws, "btn_toggle_diff_preview")
        assert hasattr(ws, "btn_preview_diff")
        assert hasattr(ws, "table_diff_preview")
        assert ws.diff_preview_panel.isHidden()

        ws.btn_preview_diff.click()
        deadline = time.time() + 5.0
        while time.time() < deadline and getattr(ws, "_diff_preview_busy", False):
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()
        assert not ws.diff_preview_panel.isHidden()
        assert ws.table_diff_preview.rowCount() == 1
        assert "clip_5.mp4" in ws.table_diff_preview.item(0, 0).text()
        assert "clip_10.mp4" in ws.table_diff_preview.item(0, 0).text()
        assert ws.table_diff_preview.item(0, 1).text() == "clip_15.mp4"
        assert "15" in ws.table_diff_preview.item(0, 2).text()
        assert ws.table_diff_preview.item(0, 3).text().lower() == "ready"

        ws.chk_auto_watch.setChecked(True)
        assert "ON" in ws.badge_watch_status.text().upper()
        ws.chk_auto_watch.setChecked(False)
        assert "OFF" in ws.badge_watch_status.text().upper()
    finally:
        ws.dispose_workspace()
        ws.close()
        hw2.close()
        db2.close()

    # 5. MainWindow post-job workflow trigger hook fires exactly once on job completion
    win = MainWindow(db_path=db_path)
    try:
        fired = []
        monkeypatch.setattr(
            win,
            "trigger_workflow_pipeline",
            lambda wf_id, initial_context=None: (fired.append((wf_id, initial_context)), True)[1],
        )
        j_wf = win.db.create_job(
            {
                "name": "WF_Done",
                "input_file": str(sample_vid),
                "chain_config_json": {"post_workflow_pipeline_id": "wf_post_render"},
                "status": "completed",
            }
        )
        win._handle_job_done(j_wf, str(tmp_path / "rendered.mp4"))
        assert len(fired) == 1
        assert fired[0][0] == "wf_post_render"
        assert fired[0][1]["last_output"] == str(tmp_path / "rendered.mp4")

        # Hub-synced Watch status pill reflects MP4AutoWorkspace toggle cleanly
        assert win.welcome_screen.badge_mp4auto_watch is not None
        assert "OFF" in win.welcome_screen.badge_mp4auto_watch.text().upper()
        mp4_ws = win.mp4auto_workspace
        mp4_ws.chk_auto_watch.setChecked(True)
        assert "ON" in win.welcome_screen.badge_mp4auto_watch.text().upper()
        mp4_ws.chk_auto_watch.setChecked(False)
        assert "OFF" in win.welcome_screen.badge_mp4auto_watch.text().upper()
    finally:
        win.close()
        qapp.processEvents()


def test_v7_final_fix_wave_regressions(tmp_path, qapp, monkeypatch):
    import threading
    import time
    from pathlib import Path
    from PySide6.QtCore import QThreadPool
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.hyper_mantra_engine import (
        _entry_effective_sci_rank,
        big_pow,
        compute_unlocked_milestones,
        sci_rank,
        to_big,
    )
    from core.spreadsheet_engine import (
        SETTING_KEY_ACTIVE_WORKBOOK,
        add_sheet,
        create_starter_workbook,
        save_workbook_to_db,
    )
    from core.workflow_pipeline import (
        WorkflowPipeline,
        WorkflowStep,
        WorkflowStore,
        WorkflowWatchPoller,
        append_spreadsheet_row,
    )
    from gui.main_window import MainWindow
    from gui.tab_mp4auto import MP4AutoWorkspace
    from gui.tab_spreadsheet import SpreadsheetWorkspace

    db_path = str(tmp_path / "fix_wave.db")

    # 1. Minor #3: 3^^3 = 3^27 (not falsely Googol 1e100)
    rank_3_3 = _entry_effective_sci_rank({"hyperState": {"base": "3", "op": 4, "iter": 3}})
    assert rank_3_3 == sci_rank(big_pow(to_big(3), 27))
    unlocked_ids = {t["id"] for t in compute_unlocked_milestones({"hyperState": {"base": "3", "op": 4, "iter": 3}})}
    assert "crore_10m" in unlocked_ids
    assert "googol" not in unlocked_ids

    # 2. Important #3: append_spreadsheet_row does not hijack hypersheets_active_workbook_id,
    #    and SpreadsheetWorkspace.reload_from_db preserves unsaved edits & active sheet.
    db = JobDatabase(db_path)
    try:
        user_wb = create_starter_workbook("User Ledger")
        user_s2 = add_sheet(user_wb, "Notes")
        user_wb["activeSheetId"] = user_s2["id"]
        save_workbook_to_db(db, user_wb, set_active=True)
        assert db.get_setting(SETTING_KEY_ACTIVE_WORKBOOK) == user_wb["id"]

        res = append_spreadsheet_row(db, ["2026-12-27", "clip.mp4", "ok"], workbook_name="Workflow Log")
        assert res["workbook_name"] == "Workflow Log"
        assert res["workbook_id"] != user_wb["id"]
        assert db.get_setting(SETTING_KEY_ACTIVE_WORKBOOK) == user_wb["id"]

        sw = SpreadsheetWorkspace(db=db)
        try:
            assert sw.workbook["id"] == user_wb["id"]
            assert sw.workbook["activeSheetId"] == user_s2["id"]

            # Unsaved pending edit in open workbook must NOT be discarded by reload_from_db()
            sw.workbook["sheets"][1]["cells"]["A1"] = {"raw": "UNSAVED_DRAFT"}
            sw._save_timer.start()
            sw.reload_from_db()
            assert sw.workbook["id"] == user_wb["id"]
            assert sw.workbook["sheets"][1]["cells"]["A1"]["raw"] == "UNSAVED_DRAFT"
            sw._save_timer.stop()

            # Same-workbook workflow append refreshes updated cells while preserving active sheet
            append_spreadsheet_row(db, ["appended_val"], workbook_id=user_wb["id"], sheet_name="Sheet1")
            sw.reload_from_db()
            assert sw.workbook["id"] == user_wb["id"]
            assert sw.workbook["activeSheetId"] == user_s2["id"]
            assert sw.workbook["sheets"][0]["cells"]["A1"]["raw"] == "appended_val"
        finally:
            sw.dispose_workspace()
            sw.close()
            sw.deleteLater()
            qapp.processEvents()
    finally:
        db.close()

    # 3. Important #1: MP4AutoWorkspace.refresh_diff_preview runs off GUI thread & ignores stale generations
    dir_a = tmp_path / "mp4_a"
    dir_b = tmp_path / "mp4_b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "a_5.mp4").write_bytes(b"a")
    (dir_b / "b_5.mp4").write_bytes(b"b")
    (dir_b / "b_10.mp4").write_bytes(b"b2")

    db_m = JobDatabase(db_path)
    hw_m = HardwareManager(db=db_m, defer_probe=True)
    mp4_ws = MP4AutoWorkspace(hw_m, db=db_m)
    try:
        probe_threads = []
        gate = threading.Event()

        def _fake_probe(p):
            probe_threads.append(threading.current_thread() is threading.main_thread())
            name = Path(p).name
            if name == "a_5.mp4":
                gate.wait(timeout=1.5)
                return {"duration": 5.0, "width": 1280, "height": 720, "has_audio": True}
            return {"duration": 5.0, "width": 1280, "height": 720, "has_audio": True}

        monkeypatch.setattr(mp4_ws.engine, "probe_media", _fake_probe)

        # Trigger slow dir_a preview, then immediately switch to dir_b and trigger again
        mp4_ws.folder_edit.setText(str(dir_a))
        mp4_ws.prefix_edit.setText("a_")
        mp4_ws.refresh_diff_preview()

        mp4_ws.folder_edit.setText(str(dir_b))
        mp4_ws.prefix_edit.setText("b_")
        mp4_ws.refresh_diff_preview()

        deadline = time.time() + 5.0
        while time.time() < deadline and getattr(mp4_ws, "_diff_preview_busy", False):
            qapp.processEvents()
            time.sleep(0.01)
        gate.set()
        for _ in range(10):
            qapp.processEvents()
            time.sleep(0.01)

        assert probe_threads and all(is_main is False for is_main in probe_threads)
        assert mp4_ws.table_diff_preview.rowCount() == 1
        assert "b_5.mp4" in mp4_ws.table_diff_preview.item(0, 0).text()
        assert mp4_ws.table_diff_preview.item(0, 1).text() == "b_15.mp4"
    finally:
        mp4_ws.dispose_workspace()
        QThreadPool.globalInstance().waitForDone(1500)
        mp4_ws.close()
        mp4_ws.deleteLater()
        qapp.processEvents()
        hw_m.close()
        db_m.close()

    # 4. Critical #1 + Minor #2: MainWindow WorkflowWatchPoller wiring, _seen pruning,
    #    Prism Workspace Hub status text, and Global Search PDF #page= jump
    watch_dir = tmp_path / "win_watch"
    watch_dir.mkdir()
    watched_file = watch_dir / "drop_clip.mp4"
    watched_file.write_bytes(b"video_payload")
    old_ts = time.time() - 10.0
    os.utime(watched_file, (old_ts, old_ts))

    from tests.test_v3_media_and_viewers import _write_minimal_text_pdf

    pdf_path = tmp_path / "search_jump.pdf"
    _write_minimal_text_pdf(pdf_path, ["PageOneAlpha", "PageTwoBetaJump", "PageThreeGamma"])

    win = MainWindow(db_path=db_path)
    try:
        # Minor #2a: Prism Workspace Hub status label
        assert "Prism Workspace Hub" in win.lbl_status_context.text()
        assert "Aurora Studio Hub" not in win.lbl_status_context.text()

        # Critical #1: _workflow_watch_poller exists and dispatches once per file snapshot
        assert isinstance(win._workflow_watch_poller, WorkflowWatchPoller)
        assert win._workflow_watch_timer.isActive()

        wf = WorkflowPipeline(
            id="wf_win_watch",
            name="Win Watch Pipe",
            steps=[WorkflowStep(kind="toast_notify", params={"title": "Watched", "message": "{last_output}"})],
            watch_enabled=True,
            watch_folder=str(watch_dir),
            watch_extensions=[".mp4"],
        )
        WorkflowStore(win.db).upsert_pipeline(wf)

        dispatched = []
        monkeypatch.setattr(
            win,
            "trigger_workflow_pipeline",
            lambda pid, initial_context=None: (dispatched.append((pid, initial_context)), True)[1],
        )

        def _run_poll_once():
            win._poll_workflow_watch_triggers()
            dl = time.time() + 4.0
            while time.time() < dl and win._workflow_watch_busy:
                qapp.processEvents()
                time.sleep(0.01)
            qapp.processEvents()

        _run_poll_once()
        assert dispatched == []
        _run_poll_once()
        assert len(dispatched) == 1
        assert dispatched[0][0] == "wf_win_watch"
        assert dispatched[0][1]["last_output"] == str(watched_file)
        assert dispatched[0][1]["last_folder"] == str(watch_dir)
        assert len(win._workflow_watch_poller._seen) == 1

        # Same file snapshot does not re-fire
        _run_poll_once()
        assert len(dispatched) == 1

        # Deleting the file prunes _seen cleanly on next poll
        watched_file.unlink()
        _run_poll_once()
        assert len(win._workflow_watch_poller._seen) == 0

        # Disabling pipeline prunes _seen and LRU cap bounds long-session memory
        cap_poller = WorkflowWatchPoller(min_stable_polls=1, max_seen=16)
        cap_dir = tmp_path / "cap_watch"
        cap_dir.mkdir()
        for idx in range(20):
            f = cap_dir / f"c_{idx}.mp4"
            f.write_bytes(b"x")
        cap_wf = WorkflowPipeline(
            id="wf_cap",
            name="Cap Pipe",
            steps=[WorkflowStep(kind="toast_notify", params={"title": "x", "message": "y"})],
            watch_enabled=True,
            watch_folder=str(cap_dir),
            watch_extensions=[".mp4"],
        )
        cap_poller.poll([cap_wf])
        assert len(cap_poller._seen) == 16
        cap_wf.watch_enabled = False
        cap_poller.poll([cap_wf])
        assert len(cap_poller._seen) == 0

        # Minor #2b: Global Search PDF #page= jump opens PDFViewer4 at exact page index
        pdf_ws = win.switch_app("pdfviewer4")
        pdf_ws.open_file(str(pdf_path))
        pdf_ws.spin_bm_page.setValue(2)
        pdf_ws.edit_bm_note.setPlainText("UniqueV7SearchJumpMarker")
        pdf_ws.btn_bm_save.click()
        pdf_ws._on_clear()
        assert pdf_ws.doc.pageCount() == 0

        dlg = win.build_global_search_dialog()
        try:
            dlg.search_edit.setText("UniqueV7SearchJumpMarker")
            qapp.processEvents()
            assert dlg.list_results.count() >= 1
            dlg.list_results.setCurrentRow(0)
            dlg.search_edit.returnPressed.emit()
            qapp.processEvents()
        finally:
            dlg.close()
            dlg.deleteLater()

        assert pdf_ws.doc.pageCount() == 3
        assert pdf_ws._current_page_idx == 1
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
        assert not win._workflow_watch_timer.isActive()

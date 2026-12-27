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

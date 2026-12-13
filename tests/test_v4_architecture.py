"""Tests for Hyper Set Tools v4.0 (Aurora Studio) core performance architecture."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from unittest.mock import patch

import pytest


def test_db_v4_debounce_flush_and_media_probe_cache(tmp_path):
    from core.database import JobDatabase

    db = JobDatabase(str(tmp_path / "v4_core.db"))
    assert db.get_connection().execute("PRAGMA temp_store;").fetchone()[0] == 2  # MEMORY
    assert db.get_connection().execute("PRAGMA cache_size;").fetchone()[0] == -16384

    db.set_setting_debounced("rapid_key", "v1", delay_ms=5000)
    db.set_setting_debounced("rapid_key", "v2", delay_ms=5000)
    flushed = db.flush_pending_settings()
    assert flushed == 1
    assert db.get_setting("rapid_key") == "v2"
    assert db.flush_pending_settings() == 0

    db.put_cached_media_probe("/tmp/clip.mp4", 1024, 999999, {"duration": 12.5, "fps": 30.0})
    assert db.get_cached_media_probe("/tmp/clip.mp4", 1024, 999999)["duration"] == 12.5
    # Stale size/mtime invalidates cache automatically (Review Focus #1)
    assert db.get_cached_media_probe("/tmp/clip.mp4", 2048, 999999) is None
    assert db.get_cached_media_probe("/tmp/clip.mp4", 1024, 111111) is None

    jid = db.create_job(
        {
            "name": "ChainJob",
            "input_file": "a.mp4",
            "chain_action": "renamer_preset",
            "chain_config_json": '{"preset":"Clip"}',
        }
    )
    job = db.get_job(jid)
    assert job["chain_action"] == "renamer_preset"
    assert job["chain_config_json"] == '{"preset":"Clip"}'

    db.update_job(jid, chain_action="mp4auto_watch", chain_config_json='{"profile":"fast"}')
    job2 = db.get_job(jid)
    assert job2["chain_action"] == "mp4auto_watch"
    assert job2["chain_config_json"] == '{"profile":"fast"}'
    db.close()


def test_db_v4_debounce_auto_flushes_on_export_and_close(tmp_path):
    from core.database import JobDatabase

    db_path = str(tmp_path / "flush_hooks.db")
    db = JobDatabase(db_path)

    # 1. export_global_db flushes pending debounced settings
    db.set_setting_debounced("deb_export_db", "val_db", delay_ms=5000)
    snap_db = str(tmp_path / "snap.db")
    db.export_global_db(snap_db)
    assert db.get_setting("deb_export_db") == "val_db"

    # 2. export_global_json flushes pending debounced settings
    db.set_setting_debounced("deb_export_json", "val_json", delay_ms=5000)
    payload = json.loads(db.export_global_json())
    kv = {r["key"]: r["value"] for r in payload["tables"]["app_settings"]}
    assert kv["deb_export_json"] == "val_json"

    # 3. Direct set_setting cancels stale debounced overwrite for same key
    db.set_setting_debounced("race_key", "stale_val", delay_ms=5000)
    db.set_setting("race_key", "fresh_val")
    assert db.flush_pending_settings() == 0
    assert db.get_setting("race_key") == "fresh_val"

    # 4. Timer-driven background flush coalesces multiple keys after delay_ms
    db.set_setting_debounced("timer_a", "t1", delay_ms=40)
    db.set_setting_debounced("timer_b", "t2", delay_ms=40)
    db.set_setting_debounced("timer_a", "t1_final", delay_ms=40)
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and db.get_setting("timer_a") != "t1_final":
        time.sleep(0.02)
    assert db.get_setting("timer_a") == "t1_final"
    assert db.get_setting("timer_b") == "t2"

    # 5. close() flushes pending debounced settings before closing
    db.set_setting_debounced("deb_close", "val_close", delay_ms=5000)
    db.close()

    reopened = JobDatabase(db_path)
    assert reopened.get_setting("deb_close") == "val_close"
    reopened.close()


def test_db_v4_legacy_v2_migration_adds_chain_columns(tmp_path):
    from core.database import JobDatabase

    legacy_path = str(tmp_path / "legacy_v3.db")
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        """
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            input_file TEXT NOT NULL,
            output_dir TEXT NOT NULL,
            final_file TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        "INSERT INTO jobs (id, name, input_file, output_dir, final_file, status, created_at) "
        "VALUES ('j1', 'Legacy', 'in.mp4', 'out', 'out/f.mp4', 'completed', '2026-01-01T00:00:00Z');"
    )
    conn.commit()
    conn.close()

    db = JobDatabase(legacy_path)
    job = db.get_job("j1")
    assert job is not None
    assert job["chain_action"] == "none"
    assert job["chain_config_json"] == "{}"
    db.close()


def test_hardware_manager_defer_probe_loads_cache_without_subprocess(tmp_path, monkeypatch):
    from core.database import JobDatabase
    from core.hardware import HardwareManager

    db = JobDatabase(str(tmp_path / "hw.db"))
    db.set_setting(
        "hw_profile_cache_json",
        json.dumps(
            {
                "key": "cached",
                "devices": [
                    {
                        "index": 0,
                        "name": "Cached GPU",
                        "vendor": "NVIDIA",
                        "vram_total_mb": 8192.0,
                        "preferred_codec": "h264_nvenc",
                        "supported_codecs": ["h264_nvenc"],
                    }
                ],
            }
        ),
    )
    with patch(
        "core.hardware.run_silent",
        side_effect=AssertionError("Must not probe subprocesses when defer_probe=True"),
    ):
        mgr = HardwareManager(db=db, defer_probe=True)
    assert any("Cached GPU" in d.name for d in mgr.devices)
    assert any(d.vendor == "CPU" for d in mgr.devices)
    db.close()


def test_hardware_manager_cache_invalidation_on_swapped_ffmpeg(tmp_path):
    from core.database import JobDatabase
    from core.hardware import HardwareManager

    ff1 = tmp_path / "ffmpeg_v1.exe"
    ff2 = tmp_path / "ffmpeg_v2.exe"
    ff1.write_bytes(b"v1")
    ff2.write_bytes(b"v2")

    db = JobDatabase(str(tmp_path / "hw_cache_key.db"))

    # Empty cache with defer_probe=True falls back to CPU cleanly with zero subprocesses
    with patch(
        "core.hardware.run_silent",
        side_effect=AssertionError("Must not probe subprocesses when defer_probe=True"),
    ):
        mgr_empty = HardwareManager(ffmpeg_bin=str(ff1), db=db, defer_probe=True)
    assert len(mgr_empty.devices) == 1
    assert mgr_empty.devices[0].vendor == "CPU"

    # Simulate refresh_devices() saving a GPU profile keyed by (platform, ffmpeg_bin, mtime)
    with patch.object(HardwareManager, "detect_nvidia_gpus", return_value=[]), \
         patch.object(HardwareManager, "detect_amd_gpus", return_value=[]), \
         patch.object(HardwareManager, "detect_intel_gpus", return_value=[]), \
         patch.object(HardwareManager, "detect_apple_gpus", return_value=[]), \
         patch.object(HardwareManager, "probe_encoder", return_value=True):
        mgr1 = HardwareManager(ffmpeg_bin=str(ff1), db=db, defer_probe=False)
        # Inject a detected GPU and re-save via mocked detect_nvidia_gpus
        from core.hardware import GPUDevice

        fake_gpu = GPUDevice(
            index=0,
            name="Test NVIDIA GPU",
            vendor="NVIDIA",
            vram_total_mb=4096.0,
            supported_codecs=["h264_nvenc"],
            preferred_codec="h264_nvenc",
            is_available=True,
        )
        with patch.object(HardwareManager, "detect_nvidia_gpus", return_value=[fake_gpu]):
            mgr1.refresh_devices()

    cached_raw = json.loads(db.get_setting("hw_profile_cache_json"))
    assert cached_raw["key"][0] == sys.platform
    assert cached_raw["key"][1] == str(ff1)

    # Same binary & mtime -> cache hit with defer_probe=True
    with patch("core.hardware.run_silent", side_effect=AssertionError("Must not probe subprocesses")):
        mgr_hit = HardwareManager(ffmpeg_bin=str(ff1), db=db, defer_probe=True)
    assert any(d.name == "Test NVIDIA GPU" for d in mgr_hit.devices)

    # Swapped ffmpeg_bin -> cache invalidates automatically
    with patch("core.hardware.run_silent", side_effect=AssertionError("Must not probe subprocesses")):
        mgr_swapped = HardwareManager(ffmpeg_bin=str(ff2), db=db, defer_probe=True)
    assert not any(d.name == "Test NVIDIA GPU" for d in mgr_swapped.devices)
    assert mgr_swapped.devices[0].vendor == "CPU"

    # Modified mtime on ff1 -> cache invalidates automatically
    stat = ff1.stat()
    os.utime(ff1, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    with patch("core.hardware.run_silent", side_effect=AssertionError("Must not probe subprocesses")):
        mgr_stale = HardwareManager(ffmpeg_bin=str(ff1), db=db, defer_probe=True)
    assert not any(d.name == "Test NVIDIA GPU" for d in mgr_stale.devices)
    db.close()


def test_video_engine_probe_media_cache_hit_and_invalidation(tmp_path):
    from core.database import JobDatabase
    from core.ffmpeg_engine import VideoEngine

    media = tmp_path / "sample.mp4"
    media.write_bytes(b"0" * 2048)

    db = JobDatabase(str(tmp_path / "probe.db"))
    engine = VideoEngine(db=db)

    fake_meta_v1 = {
        "format": {"duration": "12.5", "size": "2048", "bit_rate": "100000"},
        "streams": [{"codec_type": "video", "width": 1920, "height": 1080, "codec_name": "h264", "r_frame_rate": "30/1"}],
    }
    fake_meta_v2 = {
        "format": {"duration": "25.0", "size": "4096", "bit_rate": "200000"},
        "streams": [{"codec_type": "video", "width": 1920, "height": 1080, "codec_name": "h264", "r_frame_rate": "60/1"}],
    }

    with patch.object(engine.verifier, "probe_media", return_value=fake_meta_v1) as mock_probe:
        assert engine.probe_video_duration(str(media)) == 12.5
        assert mock_probe.call_count == 1

        # Second call hits SQLite cache without invoking ffprobe subprocess
        details = engine.probe_video_details(str(media))
        assert details["duration"] == 12.5
        assert details["fps"] == 30.0
        assert mock_probe.call_count == 1

    # Updating file size/mtime invalidates cache and triggers fresh probe
    media.write_bytes(b"1" * 4096)
    st = media.stat()
    os.utime(media, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    with patch.object(engine.verifier, "probe_media", return_value=fake_meta_v2) as mock_probe2:
        details2 = engine.probe_video_details(str(media))
        assert details2["duration"] == 25.0
        assert details2["fps"] == 60.0
        assert mock_probe2.call_count == 1

    db.close()


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_icons_and_compiled_aurora_theme(qapp):
    from gui.icons import APP_ICON_KEYS, get_svg_icon, render_svg_pixmap
    from gui.theme import THEME_CHOICES, ThemeTokens, THEME_TOKENS, get_theme_stylesheet, apply_theme_effects
    from PySide6.QtWidgets import QFrame

    expected_keys = {
        "welcome", "hypervideo", "mp4auto", "renamer", "textwriter",
        "mantrajaap", "spreadsheet", "mc6", "vl1", "pdfviewer4",
        "500i", "loop100", "settings", "split", "cloud", "bell", "search",
    }
    assert expected_keys.issubset(set(APP_ICON_KEYS.keys()))

    for key in APP_ICON_KEYS:
        pm = render_svg_pixmap(key, "#38BDF8", 24)
        assert not pm.isNull() and pm.width() >= 24 and pm.height() >= 24
        assert not get_svg_icon(key).isNull()

    # Unknown icon falls back cleanly without returning a null pixmap
    fallback_pm = render_svg_pixmap("nonexistent_icon_xyz", "#F1F5F9", 20)
    assert not fallback_pm.isNull()

    qss_dark = get_theme_stylesheet("dark")
    qss_glass = get_theme_stylesheet("liquid_glass")
    qss_light = get_theme_stylesheet("light")
    qss_neu = get_theme_stylesheet("neumorphism")

    for qss in (qss_dark, qss_glass, qss_light, qss_neu):
        assert len(qss) < 18000  # Compiled compact QSS instead of 54KB duplicate templates
        for selector in (
            "#StudioTopBar", "#StudioTabBtn", "#StudioAppDock", "#StudioStatusBar",
            "#ToastCard", "#ActivityDrawer", "#DropZoneCard", "#CategoryPill",
            "#PrimaryBtn", "#SecondaryBtn", "#DangerBtn", "#Card", "#WelcomeCard",
            "#Sidebar", "#TopHeaderBar",
        ):
            assert selector in qss, f"Missing selector {selector}"

    assert "#0E131F" in qss_dark and "#0B0F1A" in qss_dark
    assert len(THEME_CHOICES) == 4
    assert isinstance(THEME_TOKENS["dark"], ThemeTokens)

    card = QFrame()
    card.setObjectName("WelcomeCard")
    apply_theme_effects(card, "liquid_glass")
    assert card.graphicsEffect() is None  # Zero CPU QGraphicsDropShadowEffect raster cost
    apply_theme_effects(card, "neumorphism")
    assert card.graphicsEffect() is None


def test_icons_fallback_and_components_theme_tokens(qapp, monkeypatch):
    import gui.icons as icons_mod
    from gui.components import MetricGauge, SPACING
    from gui.theme import apply_theme_effects, get_theme_tokens
    from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect

    # Verify QPainter fallback produces valid non-null pixmaps when QtSvg is unavailable
    monkeypatch.setattr(icons_mod, "_HAS_QTSVG", False)
    icons_mod._PIXMAP_CACHE.clear()
    for key in ("hypervideo", "mantrajaap", "split", "welcome"):
        pm = icons_mod.render_svg_pixmap(key, "#38BDF8", 24)
        assert not pm.isNull() and pm.width() == 24 and pm.height() == 24
        assert not icons_mod.get_svg_icon(key, "#38BDF8", 20).isNull()
    icons_mod._PIXMAP_CACHE.clear()

    # Verify SPACING v4 tokens and MetricGauge integration with ThemeTokens
    assert SPACING["studio_topbar_height"] == 44
    assert SPACING["studio_statusbar_height"] == 28
    assert SPACING["studio_dock_collapsed"] == 52
    assert SPACING["studio_dock_expanded"] == 220

    gauge = MetricGauge("CPU")
    gauge.set_value(42.0, 100.0, "Normal")
    for name in ("dark", "light", "liquid_glass", "neumorphism"):
        gauge.apply_theme(name)
        assert get_theme_tokens(name).progress_bg in gauge.progress.styleSheet()

    # Any legacy QGraphicsDropShadowEffect on child frame is cleared by apply_theme_effects
    host = QFrame()
    child = QFrame(host)
    child.setObjectName("Card")
    child.setGraphicsEffect(QGraphicsDropShadowEffect(child))
    assert child.graphicsEffect() is not None
    apply_theme_effects(host, "liquid_glass")
    assert child.graphicsEffect() is None


def test_workspace_tab_host_singleton_split_and_unmount_frees_widget(qapp):
    from gui.workspace_registry import WORKSPACE_SPECS, route_path_to_workspaces
    from gui.studio_chrome import WorkspaceTabHost, StudioTopBar, StudioAppDock, ToastOverlay
    from PySide6.QtWidgets import QLabel

    assert len(WORKSPACE_SPECS) == 11
    assert any(s.key == "vl1" for s in route_path_to_workspaces("clip.mp4"))
    assert route_path_to_workspaces("notes.pdf")[0].key == "pdfviewer4"
    assert route_path_to_workspaces("unknown.bin") == []  # Review Focus #5

    flushed, disposed = [], []

    class DummyWs(QLabel):
        def flush_state_to_db(self):
            flushed.append(self.text())

        def dispose_workspace(self):
            disposed.append(self.text())

    host = WorkspaceTabHost(QLabel("Hub"))
    w1 = host.ensure_mounted("hypervideo", lambda: DummyWs("HV"))
    w2 = host.ensure_mounted("textwriter", lambda: DummyWs("TW"))
    assert w2 is not None
    assert host.ensure_mounted("hypervideo", lambda: DummyWs("DUP")) is w1  # Singleton
    host.activate("hypervideo")
    host.enable_split("hypervideo", "textwriter")
    assert host.is_split_active() and host.split_keys() == ("hypervideo", "textwriter")
    # Review Focus #4: closing right split tab exits split cleanly without leaving blank pane
    host.close_tab("textwriter")
    assert flushed == ["TW"] and disposed == ["TW"]
    assert not host.is_split_active() and "textwriter" not in host.mounted_keys()

    bar = StudioTopBar()
    assert bar.height() == 44
    dock = StudioAppDock()
    assert dock.collapsed_width == 52
    toast = ToastOverlay(host)
    toast.show_toast("Done", "Exported cleanly", level="success")
    assert toast.active_toast_count() == 1


def test_studio_chrome_dock_topbar_split_toast_and_drawer_behaviors(qapp):
    import subprocess
    from gui.workspace_registry import WORKSPACE_SPECS, get_workspace_spec
    from gui.studio_chrome import (
        ActivityDrawer,
        StudioAppDock,
        StudioTopBar,
        ToastOverlay,
        WorkspaceTabHost,
    )
    from PySide6.QtWidgets import QLabel

    # Registry stays 100% static metadata: importing gui.workspace_registry must not import heavy tabs
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, gui.workspace_registry; "
            "heavy = [m for m in sys.modules if m.startswith('gui.tab_')]; "
            "assert not heavy, heavy",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr

    expected_keys = {
        "hypervideo", "mp4auto", "renamer", "textwriter", "mantrajaap",
        "spreadsheet", "mc6", "vl1", "pdfviewer4", "500i", "loop100",
    }
    assert {s.key for s in WORKSPACE_SPECS} == expected_keys
    assert get_workspace_spec("hypersheets").key == "spreadsheet"
    assert get_workspace_spec("unknown_key_xyz") is None

    # WorkspaceTabHost: same-key split guard, swap_split, closing left split pane preserves right pane
    hub = QLabel("Hub")
    host = WorkspaceTabHost(hub)
    w_a = host.mount_singleton("renamer", lambda: QLabel("Renamer"))
    w_b = host.mount_singleton("spreadsheet", lambda: QLabel("Sheets"))
    assert host.enable_split("renamer", "renamer") is False
    assert not host.is_split_active()
    assert host.enable_split("renamer", "spreadsheet") is True
    assert host.swap_split() is True
    assert host.split_keys() == ("spreadsheet", "renamer")
    assert host.close_tab("spreadsheet") is True
    assert not host.is_split_active()
    assert host.active_key() == "renamer"
    assert w_a.parent() is not None and w_b is not None

    # StudioTopBar: sync_open_tabs, signals, telemetry, active jobs, zero animations on ready chip
    bar = StudioTopBar()
    selected, closed, split_hits, focus_hits = [], [], [], []
    bar.tab_selected.connect(selected.append)
    bar.tab_closed.connect(closed.append)
    bar.split_toggled.connect(lambda: split_hits.append(True))
    bar.focus_toggled.connect(lambda: focus_hits.append(True))
    bar.sync_open_tabs([("renamer", "Renamer"), ("textwriter", "Writer")], active_key="renamer")
    assert bar.open_tab_keys() == ["renamer", "textwriter"]
    bar._tab_buttons["textwriter"].click()
    bar._tab_close_buttons["textwriter"].click()
    bar.btn_split.click()
    bar.btn_focus.click()
    assert selected == ["textwriter"] and closed == ["textwriter"]
    assert split_hits == [True] and focus_hits == [True]
    bar.set_telemetry("CPU 18% • RAM 41%")
    assert "CPU 18%" in bar.lbl_telemetry.text()
    bar.set_active_jobs(3)
    assert "3" in bar.btn_jobs_badge.text()
    for theme_name in ("dark", "light", "liquid_glass", "neumorphism"):
        bar.update_theme_ui(theme_name)

    # StudioAppDock: expand/collapse and pinned favorites
    dock = StudioAppDock()
    assert dock.collapsed_width == 52 and dock.expanded_width == 220
    assert dock.is_collapsed is True
    dock.set_collapsed(False, animate=False)
    assert not dock.is_collapsed and dock.maximumWidth() == 220
    dock.set_collapsed(True, animate=False)
    assert dock.is_collapsed and dock.maximumWidth() == 52
    pinned_events = []
    dock.pin_toggled.connect(pinned_events.append)
    dock.toggle_pin("hypervideo")
    assert "hypervideo" in dock.pinned_keys() and pinned_events == ["hypervideo"]

    # ToastOverlay: action callback + bounded stack + auto-dismiss
    overlay = ToastOverlay(host, max_toasts=3)
    actions_fired = []
    card1 = overlay.show_toast(
        "Export",
        "Saved",
        level="success",
        action_label="Open",
        on_action=lambda: actions_fired.append("clicked"),
        duration_ms=0,
    )
    overlay.show_toast("T2", "M2", duration_ms=0)
    overlay.show_toast("T3", "M3", duration_ms=0)
    overlay.show_toast("T4", "M4", duration_ms=0)
    assert overlay.active_toast_count() == 3  # Bounded to max_toasts=3
    btn_act = card1.findChild(type(bar.btn_split), "ToastActionBtn")
    if btn_act is not None:
        btn_act.click()
        assert actions_fired == ["clicked"]

    # Auto-dismiss expiry
    overlay.clear_all()
    overlay.show_toast("Auto", "Expires", duration_ms=40)
    assert overlay.active_toast_count() == 1
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and overlay.active_toast_count() > 0:
        qapp.processEvents()
        time.sleep(0.02)
    assert overlay.active_toast_count() == 0

    # ActivityDrawer: queue items, notifications, cloud backup trigger
    drawer = ActivityDrawer()
    cloud_clicks = []
    drawer.cloud_backup_requested.connect(lambda: cloud_clicks.append(True))
    drawer.set_active_jobs([{"id": "j1", "name": "Encode Clip", "status": "running", "progress": 65}])
    drawer.add_notification("Backup", "Snapshot ready", level="success")
    assert drawer.notification_count() == 1
    drawer.btn_cloud_backup.click()
    assert cloud_clicks == [True]
    for theme_name in ("dark", "light", "liquid_glass", "neumorphism"):
        dock.update_theme_ui(theme_name)
        overlay.update_theme_ui(theme_name)
        drawer.update_theme_ui(theme_name)


def test_mainwindow_v4_lazy_boot_tabs_split_and_focus(qapp, tmp_path):
    from gui.main_window import MainWindow

    db_path = str(tmp_path / "v4_shell.db")
    win = MainWindow(db_path=db_path)
    # Only Hub booted -> zero heavy workspaces instantiated yet
    assert len(win.tab_host.mounted_keys()) == 0
    assert win.header_bar.height() == 44

    # Search filtering & category tabs on Welcome Hub
    win.welcome_screen.set_category_filter("docs")
    assert win.welcome_screen.visible_card_count() >= 2
    win.welcome_screen.set_search_query("hypersheets")
    assert win.welcome_screen.visible_card_count() == 1

    # Lazy mount via switch_app + Split View + Focus Mode F11 + close unmount
    win.switch_app("textwriter")
    win.switch_app("renamer")
    assert set(win.tab_host.mounted_keys()) == {"textwriter", "renamer"}
    win.toggle_split_view()
    assert win.tab_host.is_split_active()
    win.toggle_focus_mode()
    assert win.dock.isHidden()
    win.toggle_focus_mode()
    assert not win.dock.isHidden()

    win.close_workspace_tab("renamer")
    assert "renamer" not in win.tab_host.mounted_keys()
    win.close()


def test_welcome_hub_recent_drop_routing_and_mainwindow_v4_compat(qapp, tmp_path):
    from core.spreadsheet_engine import save_workbook_to_db
    from gui.main_window import MainWindow
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    db_path = str(tmp_path / "v4_hub_compat.db")
    win = MainWindow(db_path=db_path)

    # Seed recent workbook, video preset, and video job
    save_workbook_to_db(
        win.db,
        {
            "id": "wb_recent_1",
            "name": "Aurora Budget",
            "sheets": [{"id": "s1", "name": "Sheet1", "rows": 5, "cols": 5, "cells": {}}],
            "activeSheetId": "s1",
        },
    )
    win.db.save_video_preset(None, "Ultra Fast 10x", {"speed_factor": 10.0, "crf": 24})
    win.db.create_job(
        {
            "id": "job_recent_1",
            "name": "Demo Clip",
            "input_file": str(tmp_path / "demo.mp4"),
            "status": "completed",
        }
    )

    win.welcome_screen.refresh_recent_strip(win.db)
    assert not win.welcome_screen.recent_strip.isHidden()
    assert win.welcome_screen.recent_strip.isVisibleTo(win.welcome_screen)
    assert win.welcome_screen.recent_item_count() >= 2

    # Category filtering returns all 11 cards under "all" with balanced 6-col layout (no orphan hole)
    win.welcome_screen.set_search_query("")
    win.welcome_screen.set_category_filter("all")
    assert win.welcome_screen.visible_card_count() == 11
    grid = win.welcome_screen.cards_grid
    row_spans = {}
    for i in range(grid.count()):
        r, _c, _rs, cs = grid.getItemPosition(i)
        row_spans[r] = row_spans.get(r, 0) + cs
    assert all(span == 6 for span in row_spans.values()), row_spans

    # Subprocess check: booting MainWindow imports zero heavy gui.tab_* modules
    import subprocess
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys, tempfile; os.environ['QT_QPA_PLATFORM']='offscreen'; "
            "from PySide6.QtWidgets import QApplication; app = QApplication([]); "
            "from gui.main_window import MainWindow; "
            "d = tempfile.mkdtemp(); w = MainWindow(db_path=os.path.join(d, 'boot.db')); "
            "heavy = [m for m in sys.modules if m.startswith('gui.tab_')]; "
            "w.close(); assert not heavy, heavy",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr

    # Universal Drop Zone routes .pdf -> pdfviewer4 cleanly
    pdf_file = tmp_path / "manual.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    routed = []
    win.welcome_screen.file_routed.connect(lambda k, p: routed.append((k, p)))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(pdf_file))])
    enter_ev = QDragEnterEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    win.welcome_screen.drop_zone.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted()
    drop_ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    win.welcome_screen.drop_zone.dropEvent(drop_ev)
    assert routed == [("pdfviewer4", str(pdf_file))]
    assert "pdfviewer4" in win.tab_host.mounted_keys()

    # Lazy HyperVideo property proxy mounts on demand with segmented 5-tab stack
    assert not win.tab_host.is_mounted("hypervideo")
    assert win.stack.count() == 5
    win._navigate_to(2)
    assert win.stack.currentIndex() == 2
    assert win.tab_host.is_mounted("hypervideo")

    # Command palette includes workspaces, presets, recent workbooks, and split pairs
    dlg = win.build_command_palette()
    labels = [dlg.list_actions.item(i).text() for i in range(dlg.list_actions.count())]
    assert any("Aurora Budget" in lbl for lbl in labels)
    assert any("Ultra Fast 10x" in lbl for lbl in labels)
    assert any("Split View" in lbl for lbl in labels)
    dlg.close()

    # Debounced setting flushed on closeEvent
    win.db.set_setting_debounced("shutdown_flush_probe", "persisted_ok", delay_ms=10000)
    win.close()

    from core.database import JobDatabase
    reopened = JobDatabase(db_path)
    assert reopened.get_setting("shutdown_flush_probe") == "persisted_ok"
    reopened.close()


def test_task5_no_duplicate_nav_rails_and_lifecycle_hooks(qapp, tmp_path):
    """Task 5: All 9 non-spreadsheet workspaces drop 240px nav rails & support flush/dispose/apply_theme."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QWidget

    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.local_media_server import LocalMediaServer
    from gui.components import CollapsibleNavRail
    from gui.web_host import HostedWebViewport
    from gui.tab_hyper_mantra import HyperMantraWorkspace
    from gui.tab_image_grid import ImageGridWorkspace
    from gui.tab_loop100 import Loop100Workspace
    from gui.tab_mantra_jaap import MantraJaapWorkspace
    from gui.tab_mp4auto import MP4AutoWorkspace
    from gui.tab_pdf_viewer import PdfViewerWorkspace
    from gui.tab_renamer import RenamerWorkspace
    from gui.tab_text_writer import TextWriterWorkspace
    from gui.tab_vl1_grid import Vl1GridWorkspace

    db = JobDatabase(str(tmp_path / "task5_lifecycle.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    srv = LocalMediaServer()

    try:
        workspaces = [
            TextWriterWorkspace(db=db),
            MantraJaapWorkspace(db=db),
            HyperMantraWorkspace(db=db),
            MP4AutoWorkspace(hardware_mgr=hw, db=db),
            RenamerWorkspace(db=db),
            Vl1GridWorkspace(db=db, media_server=srv),
            PdfViewerWorkspace(db=db),
            ImageGridWorkspace(db=db),
            Loop100Workspace(db=db, media_server=srv),
        ]

        for ws in workspaces:
            # No 240px CollapsibleNavRail inside any of the 9 workspaces
            assert ws.findChildren(CollapsibleNavRail) == [], type(ws).__name__
            assert getattr(ws, "nav_rail", None) is None, type(ws).__name__
            if hasattr(ws, "toggle_nav_rail"):
                ws.toggle_nav_rail()  # Safe no-op

            # Standard v4 lifecycle hooks
            assert hasattr(ws, "flush_state_to_db"), type(ws).__name__
            assert hasattr(ws, "dispose_workspace"), type(ws).__name__
            assert hasattr(ws, "apply_theme"), type(ws).__name__

            ws.apply_theme("light")
            ws.apply_theme("dark")
            ws.flush_state_to_db()
            ws.dispose_workspace()

            # Zero active repeating/pending QTimers left after dispose_workspace()
            active_timers = [t for t in ws.findChildren(QTimer) if t.isActive()]
            assert active_timers == [], f"{type(ws).__name__} leaked active timers: {active_timers}"
            ws.deleteLater()

        # HostedWebViewport.dispose() safely removes and clears an initialized web_view
        vp = HostedWebViewport("Test VP")

        class _FakeWebView(QWidget):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.stopped = False
                self.deleted = False

            def stop(self):
                self.stopped = True

            def deleteLater(self):
                self.deleted = True
                super().deleteLater()

        fake_view = _FakeWebView(vp)
        vp.web_view = fake_view
        vp.layout_box.addWidget(fake_view)
        vp.dispose()
        assert vp.web_view is None
        assert fake_view.stopped is True
        assert fake_view.deleted is True
        vp.deleteLater()
    finally:
        srv.shutdown()
        db.close()


def test_task5_open_file_universal_drop_and_bounded_caches(qapp, tmp_path):
    """Task 5: open_file() routes cleanly without blocking dialogs & pixmap caches stay bounded/cleared."""
    from PIL import Image
    from PySide6.QtGui import QPainter, QPdfWriter, QPixmap, QPixmapCache

    from core.database import JobDatabase
    from core.image_grid_engine import ImagePixmapLruCache
    from core.local_media_server import LocalMediaServer
    from core.pdf_thumbs_engine import ThumbnailLruCache
    from gui.tab_image_grid import ImageGridWorkspace
    from gui.tab_loop100 import Loop100Workspace
    from gui.tab_pdf_viewer import PdfViewerWorkspace
    from gui.tab_renamer import RenamerWorkspace
    from gui.tab_text_writer import TextWriterWorkspace
    from gui.tab_vl1_grid import Vl1GridWorkspace

    # Create real test assets
    md_file = tmp_path / "dropped_note.md"
    md_file.write_text("# Dropped Heading\nBody line", encoding="utf-8")

    img_file = tmp_path / "dropped_tile.png"
    Image.new("RGBA", (80, 80), (64, 156, 255, 255)).save(img_file)

    pdf_file = tmp_path / "dropped_sample.pdf"
    pdf_writer = QPdfWriter(str(pdf_file))
    painter = QPainter(pdf_writer)
    painter.drawText(100, 100, "Page 1")
    painter.end()

    audio_file = tmp_path / "dropped_audio.wav"
    audio_file.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")

    video_file = tmp_path / "dropped_video.webm"
    video_file.write_bytes(b"\x1a\x45\xdf\xa3")

    rename_file = tmp_path / "rename_me.txt"
    rename_file.write_text("hi", encoding="utf-8")

    db = JobDatabase(str(tmp_path / "task5_open_file.db"))
    srv = LocalMediaServer()
    try:
        # TextWriter open_file
        tw = TextWriterWorkspace(db=db)
        tw.open_file(str(md_file))
        assert "# Dropped Heading" in tw.editor.toPlainText()
        assert tw.current_file_path == str(md_file)
        tw.dispose_workspace()

        # PdfViewer open_file + bounded QPixmapCache / LRU cleanup
        pv = PdfViewerWorkspace(db=db)
        pv.open_file(str(pdf_file))
        assert pv.engine.last_pdf_path == str(pdf_file)
        assert pv.doc.pageCount() >= 1
        assert len(pv.cache) >= 1
        assert len(pv._qpixmap_cache_keys) >= 1
        pv.dispose_workspace()
        assert len(pv.cache) == 0
        assert len(pv._qpixmap_cache_keys) == 0

        # ImageGrid open_file + bounded ImagePixmapLruCache + cleanup
        ig = ImageGridWorkspace(db=db)
        ig.open_file(str(img_file))
        assert ig.engine.last_image_path == str(img_file)
        assert ig._src_pixmap is not None and not ig._src_pixmap.isNull()
        assert len(ig.pixmap_cache) >= 1
        ig.dispose_workspace()
        assert ig._src_pixmap is None
        assert len(ig.pixmap_cache) == 0
        assert len(ig._qpixmap_cache_keys) == 0

        # Bounded ImagePixmapLruCache eviction
        img_lru = ImagePixmapLruCache(max_items=4)
        for i in range(6):
            pm = QPixmap(16, 16)
            img_lru.put(f"k{i}", pm)
        assert len(img_lru) == 4
        assert img_lru.get("k0") is None
        assert img_lru.get("k5") is not None

        # VL1 open_file (local + URL)
        vl1 = Vl1GridWorkspace(db=db, media_server=srv)
        vl1.open_file(str(video_file))
        assert vl1.engine.source_type == "local"
        assert vl1.engine.source_value == str(video_file)
        vl1.dispose_workspace()

        # Loop100 open_file
        l100 = Loop100Workspace(db=db, media_server=srv)
        l100.open_file(str(audio_file))
        assert l100.engine.last_audio_path == str(audio_file)
        l100.dispose_workspace()

        # Renamer open_file
        rn = RenamerWorkspace(db=db)
        rn.open_file(str(rename_file))
        assert str(rename_file) in rn.files
        rn.dispose_workspace()

        # ThumbnailLruCache respects configured QPixmapCache bound helper
        assert QPixmapCache.cacheLimit() <= 32768
        assert isinstance(ThumbnailLruCache(max_items=8), ThumbnailLruCache)
    finally:
        srv.shutdown()
        db.close()


def test_task5_mp4auto_time_and_disposed_bridge_guards(qapp, tmp_path, monkeypatch):
    """Task 5 Fix Round 1: MP4Auto time.time() usage & _disposed guards on all MP4AutoBridge slots."""
    from core.database import JobDatabase
    from core.ffmpeg_engine import JobProgress
    from core.hardware import HardwareManager
    from core.mp4auto_engine import MP4CycleResult, MP4ScanResult
    from gui.tab_mp4auto import MP4AutoWorkspace

    db = JobDatabase(str(tmp_path / "mp4_guards.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    work_dir = tmp_path / "mp4_src"
    work_dir.mkdir()

    ws = MP4AutoWorkspace(hardware_mgr=hw, db=db)
    try:
        ws.folder_edit.setText(str(work_dir))
        ws.prefix_edit.setText("CLIP")

        # Exercise _start_processing() and _tick_elapsed() -> requires `import time`
        monkeypatch.setattr(ws.engine, "run_cumulative_processing", lambda *a, **kw: [])
        ws._start_processing()
        assert isinstance(ws._start_time, float)
        ws._start_time -= 65.0
        ws._tick_elapsed()
        assert ws.lbl_elapsed.text() == "01:05"
        qapp.processEvents()

        # Snapshot widget state right before dispose_workspace()
        ws.dispose_workspace()
        assert ws._disposed is True
        ws._is_running = False
        log_before = ws.txt_log.toPlainText()
        scan_rows_before = ws.table_scan.rowCount()
        res_rows_before = ws.table_results.rowCount()
        status_before = ws.lbl_scan_status.text()

        start_calls = []
        monkeypatch.setattr(ws, "_start_processing", lambda: start_calls.append(True))

        # All MP4AutoBridge slots must no-op cleanly when _disposed is True
        ws._on_watch_trigger_ready(("CLIP1.mp4", "CLIP2.mp4"))
        assert start_calls == []
        ws._on_scan_finished(
            MP4ScanResult(
                rows=[["CLIP1.mp4", 1.0, 1]],
                valid_paths=[],
                skipped_files=[],
                total_duration=1.0,
                status_message="Found 1",
            )
        )
        ws._on_scan_failed("boom")
        ws._append_log("should not append")
        ws._on_progress_updated(
            1,
            2,
            JobProgress(
                job_id="j1",
                round_idx=1,
                step="speedup",
                percent=50.0,
                fps=30.0,
                speed="2.0x",
                eta_sec=10.0,
                current_time_sec=5.0,
                target_duration_sec=10.0,
            ),
        )
        ws._on_cycle_completed(
            MP4CycleResult(
                cycle=1,
                files_merged=2,
                output_filename="out.mp4",
                output_path=str(work_dir / "out.mp4"),
                actual_duration=1.0,
                speed_multiplier=1.0,
            )
        )
        ws._on_run_finished([])
        ws._on_run_failed("cancelled")

        assert ws.txt_log.toPlainText() == log_before
        assert ws.table_scan.rowCount() == scan_rows_before
        assert ws.table_results.rowCount() == res_rows_before
        assert ws.lbl_scan_status.text() == status_before
    finally:
        ws.dispose_workspace()
        ws.deleteLater()
        db.close()


def test_task6_hypersheets_virtualized_model_shared_freeze_and_batch_perf(qapp, tmp_path):
    """Task 6: Sparse QAbstractTableModel, 4-quadrant shared model, 5000-cell fill <0.5s, compact bar & lifecycle."""
    from PySide6.QtCore import QAbstractItemModel, QTimer
    from PySide6.QtWidgets import QTableView

    from core.database import JobDatabase
    from core.spreadsheet_engine import active_sheet, create_starter_workbook, save_workbook_to_db
    from gui.components import CollapsibleNavRail
    from gui.tab_spreadsheet import (
        HyperSheetDelegate,
        HyperSheetTableModel,
        SpreadsheetTableView,
        SpreadsheetWorkspace,
    )

    db = JobDatabase(str(tmp_path / "task6_sheets.db"))
    wb_main = create_starter_workbook("Main Active Book")
    save_workbook_to_db(db, wb_main, set_active=True)

    wb_alt = create_starter_workbook("Palette Target Book")
    wb_alt["sheets"][0]["cells"]["A1"] = {"raw": "FromPalette"}
    save_workbook_to_db(db, wb_alt, set_active=False)

    csv_file = tmp_path / "drop_data.csv"
    csv_file.write_text("Item,Qty\nApple,12\nPear,8\n", encoding="utf-8")

    ws = SpreadsheetWorkspace(db=db)
    ws.show()
    try:
        # 1. No duplicate 240px CollapsibleNavRail; compact top workbook controls preserved
        assert ws.findChildren(CollapsibleNavRail) == []
        assert getattr(ws, "nav_rail", None) is None
        ws.toggle_nav_rail()  # Safe no-op
        assert ws.combo_workbooks.count() >= 1
        assert ws.btn_new_wb is not None and ws.btn_save_db is not None

        # 2. Virtualized QAbstractTableModel + QTableView + shared 4-quadrant model
        assert isinstance(ws.table, SpreadsheetTableView)
        assert isinstance(ws.table, QTableView)
        assert isinstance(ws.table.model(), HyperSheetTableModel)
        assert isinstance(ws.table.model(), QAbstractItemModel)
        assert isinstance(ws.delegate, HyperSheetDelegate)
        assert ws.frozen_top_table.model() is ws.table.model()
        assert ws.frozen_left_table.model() is ws.table.model()
        assert ws.frozen_corner_table.model() is ws.table.model()

        # Freeze panes show shared model values without item cloning
        ws._on_cell_edited(0, 0, "HeaderA")
        ws._on_cell_edited(1, 1, "BodyB2")
        ws._set_freeze(1, 1)
        qapp.processEvents()
        assert ws.frozen_corner_table.isVisible()
        assert ws.frozen_corner_table.model().index(0, 0).data() == "HeaderA"
        assert ws.table.isRowHidden(0) and ws.table.isColumnHidden(0)
        ws._set_freeze(0, 0)

        # 3. 5,000-cell batch fill under 0.5s (500 rows x 10 cols)
        sh = active_sheet(ws.workbook)
        sh["rowCount"] = 520
        sh["colCount"] = 12
        ws._render_sheet_to_grid(preserve_cursor=False)
        for c in range(10):
            sh["cells"][f"{chr(65 + c)}1"] = {"raw": str(c + 1)}
        ws._render_sheet_to_grid(preserve_cursor=False)

        ws.table.setCurrentCell(0, 0)
        ws.table.select_range(0, 0, 499, 9, True)
        t0 = time.perf_counter()
        ws.fill_down_selection()
        qapp.processEvents()
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.5, f"5,000-cell batch fill took {elapsed:.3f}s (budget 0.5s)"
        assert ws.table.cell_value_at(499, 9) == "10"
        assert ws.table.cell_raw_at(499, 0) == "1"

        # 4. open_workbook_by_id & open_file (drag/drop non-blocking)
        ws.open_workbook_by_id(wb_alt["id"])
        assert ws.workbook["id"] == wb_alt["id"]
        assert ws.table.cell_value_at(0, 0) == "FromPalette"

        ws.open_file(str(csv_file))
        assert ws.table.cell_value_at(0, 0) == "Item"
        assert ws.table.cell_value_at(1, 1) == "12"

        # 5. Theme & lifecycle hooks (flush_state_to_db + dispose_workspace stops timers)
        ws.apply_theme("light")
        assert ws.delegate.dark_theme is False
        ws.apply_theme("dark")
        assert ws.delegate.dark_theme is True

        ws.schedule_save()
        ws.flush_state_to_db()
        ws.dispose_workspace()
        active_timers = [t for t in ws.findChildren(QTimer) if t.isActive()]
        assert active_timers == [], f"Leaked active timers: {active_timers}"
    finally:
        ws.dispose_workspace()
        ws.deleteLater()
        db.close()


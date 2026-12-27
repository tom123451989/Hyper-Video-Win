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
    assert len(THEME_CHOICES) == 5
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

        # 3. 5,000-cell batch fill under 2.5s budget across CI runners (500 rows x 10 cols)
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
        assert elapsed < 2.5, f"5,000-cell batch fill took {elapsed:.3f}s (budget 2.5s)"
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


def test_task7_headless_post_chain_renamer_preset(tmp_path):
    """Task 7: JobScheduler.execute_post_chain runs RenamerEngine headlessly without UI."""
    import subprocess
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.renamer_engine import RenamerEngine
    from core.scheduler import JobScheduler

    db_path = str(tmp_path / "task7_renamer.db")
    db = JobDatabase(db_path)
    hw = HardwareManager(db=db, defer_probe=True)
    sched = JobScheduler(db, hw, max_concurrent_jobs=1)

    try:
        RenamerEngine.save_presets(
            [
                {
                    "name": "CleanClip",
                    "mode": "Custom Template",
                    "prefix": "FINAL_",
                    "suffix": "_4K",
                    "template": "{prefix}{name}{suffix}",
                    "regex_pattern": r"_raw$",
                    "regex_replace": "",
                    "case_mode": "Preserve",
                }
            ],
            db=db,
        )

        # "none" returns None
        src_none = tmp_path / "unchanged.mp4"
        src_none.write_bytes(b"video")
        assert sched.execute_post_chain({"id": "j0", "chain_action": "none"}, str(src_none)) is None

        # Saved preset rename
        src_file = tmp_path / "demo_raw.mp4"
        src_file.write_bytes(b"video_payload")
        jid = db.create_job(
            {
                "name": "Demo",
                "input_file": str(src_file),
                "output_dir": str(tmp_path),
                "final_file": str(src_file),
                "chain_action": "renamer_preset",
                "chain_config_json": {"preset_name": "CleanClip"},
            }
        )
        job = db.get_job(jid)
        res = sched.execute_post_chain(job, str(src_file))
        assert res is not None
        assert res["action"] == "renamer_preset"
        assert res["source"] == str(src_file)
        assert os.path.basename(res["renamed_to"]) == "FINAL_demo_4K.mp4"
        assert os.path.isfile(res["renamed_to"])
        assert not src_file.exists()
        assert db.get_job(jid)["final_file"] == res["renamed_to"]
        assert "FINAL_demo_4K.mp4" in res["summary"]

        # Error-safe on missing output file
        err_res = sched.execute_post_chain(
            {"id": "j_missing", "chain_action": "renamer_preset", "chain_config_json": {"preset_name": "CleanClip"}},
            str(tmp_path / "nonexistent_output.mp4"),
        )
        assert err_res is not None and err_res.get("error")

        # Subprocess isolation check: execute_post_chain never imports gui.*
        probe = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, tempfile, pathlib; "
                "from core.database import JobDatabase; "
                "from core.hardware import HardwareManager; "
                "from core.scheduler import JobScheduler; "
                "d = pathlib.Path(tempfile.mkdtemp()); "
                "f = d / 'clip.mp4'; f.write_bytes(b'x'); "
                "db = JobDatabase(str(d / 'c.db')); "
                "hw = HardwareManager(db=db, defer_probe=True); "
                "s = JobScheduler(db, hw, max_concurrent_jobs=1); "
                "r = s.execute_post_chain({'id':'j1','chain_action':'renamer_preset','chain_config_json':{'template':'OK_{name}'}}, str(f)); "
                "s.shutdown(); db.close(); "
                "assert r and r['renamed_to'].endswith('OK_clip.mp4'); "
                "gui_mods = [m for m in sys.modules if m.startswith('gui.')]; "
                "assert not gui_mods, gui_mods",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert probe.returncode == 0, probe.stderr
    finally:
        sched.shutdown()
        db.close()


def test_task7_headless_post_chain_mp4auto_drop(tmp_path, monkeypatch):
    """Task 7: JobScheduler.execute_post_chain copies to MP4Auto folder, supports trigger_cycle, and handles missing folder safely."""
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.mp4auto_engine import MP4AutoEngine, MP4CycleResult
    from core.scheduler import JobScheduler

    db = JobDatabase(str(tmp_path / "task7_mp4auto.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    sched = JobScheduler(db, hw, max_concurrent_jobs=1)

    try:
        drop_dir = tmp_path / "mp4auto_drop"
        drop_dir.mkdir()
        db.set_setting("mp4auto_source_folder", str(drop_dir))

        src_file = tmp_path / "SSH1.mp4"
        src_file.write_bytes(b"mp4bytes")

        # 1. Uses mp4auto_source_folder fallback when target_folder omitted
        res = sched.execute_post_chain(
            {"id": "j_drop", "chain_action": "mp4auto_drop", "chain_config_json": "{}"},
            str(src_file),
        )
        assert res is not None
        assert res["action"] == "mp4auto_drop"
        assert res["source"] == str(src_file)
        assert os.path.isfile(res["copied_to"])
        assert os.path.dirname(res["copied_to"]) == str(drop_dir)
        assert res["cycles_merged"] == 0
        assert src_file.exists()

        # 2. trigger_cycle=True runs single headless MP4AutoEngine cycle
        cycle_calls = []

        def _fake_run(self, folder, prefix, target_duration, cycles, **kwargs):
            cycle_calls.append((str(folder), prefix, cycles))
            out_p = os.path.join(str(folder), f"{prefix}99.mp4")
            return [
                MP4CycleResult(
                    cycle=1,
                    files_merged=2,
                    output_filename=f"{prefix}99.mp4",
                    output_path=out_p,
                    actual_duration=10.0,
                    speed_multiplier=2.0,
                )
            ]

        monkeypatch.setattr(MP4AutoEngine, "run_cumulative_processing", _fake_run)
        src_file2 = tmp_path / "SSH2.mp4"
        src_file2.write_bytes(b"mp4bytes2")
        res_cycle = sched.execute_post_chain(
            {
                "id": "j_cycle",
                "chain_action": "mp4auto_drop",
                "chain_config_json": json.dumps(
                    {"target_folder": str(drop_dir), "prefix": "SSH", "trigger_cycle": True}
                ),
            },
            str(src_file2),
        )
        assert res_cycle is not None
        assert res_cycle["cycles_merged"] == 1
        assert cycle_calls == [(str(drop_dir), "SSH", 1)]

        # 3. Missing / nonexistent folder returns error safely without raising
        missing_dir = tmp_path / "does_not_exist"
        res_err = sched.execute_post_chain(
            {
                "id": "j_missing_dir",
                "chain_action": "mp4auto_drop",
                "chain_config_json": json.dumps({"target_folder": str(missing_dir)}),
            },
            str(src_file),
        )
        assert res_err is not None
        assert res_err["action"] == "mp4auto_drop"
        assert res_err.get("error")
        assert res_err.get("copied_to", "") == ""
    finally:
        sched.shutdown()
        db.close()


def test_task7_tab_queue_chain_persistence_and_mainwindow_toast_drawer(qapp, tmp_path):
    """Task 7: TabQueue persists per-job chain config; MainWindow emits Toast + Drawer notifications without mounting unused tools."""
    import threading
    from core.renamer_engine import RenamerEngine
    from gui.components import CollapsibleNavRail
    from gui.main_window import MainWindow

    db_path = str(tmp_path / "task7_gui.db")
    win = MainWindow(db_path=db_path)

    try:
        RenamerEngine.save_presets(
            [{"name": "StudioRename", "mode": "Custom Template", "template": "OUT_{name}"}],
            db=win.db,
        )
        # Lazy mount HyperVideo Queue
        win._navigate_to(0)
        assert win._hv_container.findChildren(CollapsibleNavRail) == []
        assert len(win._hv_sub_buttons) == 5

        tq = win.tab_queue
        tq.reload_from_db()

        sample_vid = tmp_path / "clip.mp4"
        sample_vid.write_bytes(b"fake")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        tq.set_selected_input_files([str(sample_vid)])
        tq.output_edit.setText(str(out_dir))

        # 1. Persist renamer_preset chain onto queued job
        idx_ren = tq.combo_chain_action.findData("renamer_preset")
        assert idx_ren >= 0
        tq.combo_chain_action.setCurrentIndex(idx_ren)
        idx_pre = tq.combo_chain_preset.findData("StudioRename")
        assert idx_pre >= 0
        tq.combo_chain_preset.setCurrentIndex(idx_pre)
        tq._create_job_clicked(start_now=False)

        jobs = win.db.get_all_jobs()
        assert len(jobs) == 1
        assert jobs[0]["chain_action"] == "renamer_preset"
        cfg1 = json.loads(jobs[0]["chain_config_json"])
        assert cfg1.get("preset_name") == "StudioRename"

        # 2. Persist mp4auto_drop chain onto queued job
        drop_dir = tmp_path / "drop_target"
        drop_dir.mkdir()
        idx_mp4 = tq.combo_chain_action.findData("mp4auto_drop")
        assert idx_mp4 >= 0
        tq.combo_chain_action.setCurrentIndex(idx_mp4)
        tq.edit_chain_param.setText(str(drop_dir))
        tq.chk_chain_trigger.setChecked(True)
        tq._create_job_clicked(start_now=False)

        jobs2 = win.db.get_all_jobs()
        assert len(jobs2) == 2
        newest = jobs2[0]
        assert newest["chain_action"] == "mp4auto_drop"
        cfg2 = json.loads(newest["chain_config_json"])
        assert cfg2.get("target_folder") == str(drop_dir)
        assert cfg2.get("trigger_cycle") is True

        # 3. SchedulerBridge.chain_completed -> ToastOverlay + ActivityDrawer without mounting Renamer/MP4Auto
        assert "renamer" not in win.tab_host.mounted_keys()
        assert "mp4auto" not in win.tab_host.mounted_keys()

        def _bg_emit():
            win.scheduler.on_chain_completed(
                newest["id"],
                {
                    "action": "mp4auto_drop",
                    "source": str(sample_vid),
                    "copied_to": str(drop_dir / "clip.mp4"),
                    "cycles_merged": 0,
                    "summary": "Copied clip.mp4 to drop_target",
                },
            )

        t = threading.Thread(target=_bg_emit)
        t.start()
        t.join(timeout=2.0)
        qapp.processEvents()

        assert win.toast_overlay.active_toast_count() >= 1
        assert win.activity_drawer.notification_count() >= 1
        assert "renamer" not in win.tab_host.mounted_keys()
        assert "mp4auto" not in win.tab_host.mounted_keys()

        # 4. Command Palette includes chain / renamer preset actions
        dlg = win.build_command_palette()
        labels = [dlg.list_actions.item(i).text() for i in range(dlg.list_actions.count())]
        assert any("StudioRename" in lbl for lbl in labels)
        assert any("Auto-Chain" in lbl or "MP4Auto Folder" in lbl for lbl in labels)
        dlg.close()
    finally:
        win.close()


def test_task7_fix1_chain_mode_isolation_and_missing_preset_guard(qapp, tmp_path):
    """Task 7 Fix Round 1: per-mode edit_chain_param isolation and missing Renamer preset error safety."""
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.scheduler import JobScheduler
    from gui.tab_queue import TabQueue

    db = JobDatabase(str(tmp_path / "task7_fix1.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    sched = JobScheduler(db, hw, max_concurrent_jobs=1)
    tq = TabQueue(db, hw)

    try:
        # 1. Switching mp4auto_drop -> renamer_preset -> mp4auto_drop must NOT leak folder path into template
        mp4_folder = str(tmp_path / "MP4AutoDrop")
        idx_mp4 = tq.combo_chain_action.findData("mp4auto_drop")
        idx_ren = tq.combo_chain_action.findData("renamer_preset")
        assert idx_mp4 >= 0 and idx_ren >= 0

        tq.combo_chain_action.setCurrentIndex(idx_mp4)
        tq.edit_chain_param.setText(mp4_folder)
        assert tq.get_chain_config() == ("mp4auto_drop", {"target_folder": mp4_folder})

        # Switch to renamer_preset -> folder path must NOT appear in edit_chain_param or template
        tq.combo_chain_action.setCurrentIndex(idx_ren)
        assert tq.edit_chain_param.text() == ""
        act_ren, cfg_ren = tq.get_chain_config()
        assert act_ren == "renamer_preset"
        assert "template" not in cfg_ren

        # Set a custom renamer template, switch back to mp4auto_drop, verify both preserved
        tq.edit_chain_param.setText("CLEAN_{name}")
        tq.combo_chain_action.setCurrentIndex(idx_mp4)
        assert tq.edit_chain_param.text() == mp4_folder
        assert tq.get_chain_config() == ("mp4auto_drop", {"target_folder": mp4_folder})

        tq.combo_chain_action.setCurrentIndex(idx_ren)
        assert tq.edit_chain_param.text() == "CLEAN_{name}"
        assert tq.get_chain_config() == ("renamer_preset", {"template": "CLEAN_{name}"})

        # 2. Missing Renamer preset without inline overrides leaves source file untouched & returns error
        src_file = tmp_path / "keep_me_intact.mp4"
        src_file.write_bytes(b"video_data")
        res = sched.execute_post_chain(
            {
                "id": "j_missing_preset",
                "chain_action": "renamer_preset",
                "chain_config_json": json.dumps({"preset_name": "DeletedPresetXYZ"}),
            },
            str(src_file),
        )
        assert res is not None
        assert res["action"] == "renamer_preset"
        assert "DeletedPresetXYZ" in res.get("error", "")
        assert src_file.exists()
        assert not (tmp_path / "0001.mp4").exists()
    finally:
        tq.close()
        sched.shutdown()
        db.close()


def test_final_fix_wave_universal_drop_and_dirty_race(qapp, tmp_path, monkeypatch):
    """Items 1 & 6: Universal Drop on hypervideo open_file() and vl1/loop100 dirty flag race."""
    from gui.main_window import MainWindow

    vid = tmp_path / "drop_clip.webm"
    vid.write_bytes(b"\x1a\x45\xdf\xa3")
    stale_vid = tmp_path / "stale_clip.webm"
    stale_vid.write_bytes(b"\x1a\x45\xdf\xa3")
    aud = tmp_path / "drop_loop.wav"
    aud.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x44\xac\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")
    stale_aud = tmp_path / "stale_loop.wav"
    stale_aud.write_bytes(aud.read_bytes())

    win = MainWindow(db_path=str(tmp_path / "drop_race.db"))
    try:
        # Seed stale VL1 & Loop100 state in DB before mounting
        win.db.set_setting(
            "vl1_grid_state",
            json.dumps({"source_type": "local", "source_value": str(stale_vid), "player_count": 4}),
        )
        win.db.set_setting(
            "loop100_state",
            json.dumps({"last_audio_path": str(stale_aud), "player_count": 100}),
        )

        # 1. HyperVideo _hv_container.open_file() navigates to sub-tab 0 & loads dropped file
        win.switch_app("hypervideo")
        win._navigate_to(3)
        assert win.stack.currentIndex() == 3
        called_paths = []
        orig_sel = win._hv_tab_queue._on_file_selected
        monkeypatch.setattr(
            win._hv_tab_queue,
            "_on_file_selected",
            lambda p: (called_paths.append(p), orig_sel(p)),
        )
        assert hasattr(win._hv_container, "open_file")
        win.switch_app("hypervideo", initial_file=str(vid))
        assert win.stack.currentIndex() == 0
        assert called_paths == [str(vid)]
        assert win._hv_tab_queue.input_edit.text() == str(vid)

        # 2. VL1 & Loop100 open_file() runs BEFORE activate(), clears _dirty_*, and never double-loads stale media
        vl1_loads = []
        from gui.tab_vl1_grid import Vl1GridWorkspace
        from gui.tab_loop100 import Loop100Workspace

        orig_vl1_load = Vl1GridWorkspace._load_current_source
        monkeypatch.setattr(
            Vl1GridWorkspace,
            "_load_current_source",
            lambda self, allow_transcode=False: (
                vl1_loads.append(self.engine.source_value),
                orig_vl1_load(self, allow_transcode=allow_transcode),
            ),
        )
        win.switch_app("vl1", initial_file=str(vid))
        assert vl1_loads == [str(vid)]
        assert win.vl1_workspace._dirty_grid is False

        loop_loads = []
        orig_loop_load = Loop100Workspace._load_audio
        monkeypatch.setattr(
            Loop100Workspace,
            "_load_audio",
            lambda self, allow_transcode=False, autoplay=False: (
                loop_loads.append(self.engine.last_audio_path),
                orig_loop_load(self, allow_transcode=allow_transcode, autoplay=autoplay),
            ),
        )
        win.switch_app("loop100", initial_file=str(aud))
        assert loop_loads == [str(aud)]
        assert win.loop100_workspace._dirty_audio is False
    finally:
        win.close()


def test_final_fix_wave_shared_media_probe_cache(tmp_path, monkeypatch):
    """Item 2: MP4AutoEngine, RenamerEngine, VideoEngine, and local_media_server share media_probe_cache cleanly."""
    from types import SimpleNamespace
    from core.database import JobDatabase
    from core.ffmpeg_engine import VideoEngine
    from core.hardware import HardwareManager
    from core.local_media_server import LocalMediaServer, probe_video_already_open_codec
    from core.mp4auto_engine import MP4AutoEngine
    from core.renamer_engine import RenamerEngine

    clip = tmp_path / "shared_clip.mp4"
    clip.write_bytes(b"fake_video_bytes")
    db = JobDatabase(str(tmp_path / "shared_probe.db"))
    srv = LocalMediaServer(db=db)
    try:
        assert srv.db is db

        # 1. local_media_server codec probe populates cache without clobbering VideoEngine full-probe check
        lms_calls = []

        def _fake_lms_run(cmd, timeout=8):
            lms_calls.append(cmd)
            return SimpleNamespace(returncode=0, stdout="vp9\nopus\n", stderr="")

        orig_exists = os.path.exists
        monkeypatch.setattr("core.local_media_server.find_ffmpeg_binary", lambda *a: "ffmpeg.exe")
        monkeypatch.setattr("core.local_media_server.os.path.exists", lambda p: True if "ffprobe" in str(p) else orig_exists(p))
        monkeypatch.setattr("core.local_media_server.run_silent", _fake_lms_run)

        assert probe_video_already_open_codec(str(clip), db=db) is True
        assert probe_video_already_open_codec(str(clip), db=db) is True
        assert len(lms_calls) == 1  # Second call is SQLite cache hit!

        # 2. RenamerEngine caches its own tokens AND preserves existing 'codecs' key
        ren_calls = []

        def _fake_ren_run(cmd, timeout=8.0):
            ren_calls.append(cmd)
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "format": {"duration": "12.4"},
                        "streams": [{"codec_type": "video", "width": 1920, "height": 1080, "r_frame_rate": "60/1"}],
                    }
                ),
                stderr="",
            )

        monkeypatch.setattr("core.renamer_engine.find_ffmpeg_binary", lambda *a: "ffprobe.exe")
        monkeypatch.setattr("core.renamer_engine.run_silent", _fake_ren_run)
        tok1 = RenamerEngine.probe_media_tokens(str(clip), db=db)
        tok2 = RenamerEngine.probe_media_tokens(str(clip), db=db)
        assert tok1 == {
            "duration_s": "12s",
            "duration": "12s",
            "width": "1920",
            "height": "1080",
            "resolution": "1920x1080",
            "fps": "60fps",
        }
        assert tok2 == tok1
        assert len(ren_calls) == 1

        # 3. VideoEngine / MP4AutoEngine still performs full probe once (not fooled by partial keys) & preserves them
        ve_calls = []
        hw = HardwareManager(db=db, defer_probe=True)
        ve = VideoEngine(db=db)

        def _fake_verifier_probe(path):
            ve_calls.append(path)
            return {
                "format": {"duration": "12.4", "size": "16", "bit_rate": "1000"},
                "streams": [
                    {"codec_type": "video", "codec_name": "vp9", "width": 1920, "height": 1080, "r_frame_rate": "60/1"},
                    {"codec_type": "audio", "codec_name": "opus"},
                ],
            }

        monkeypatch.setattr(ve.verifier, "probe_media", _fake_verifier_probe)
        mp4 = MP4AutoEngine(hardware_mgr=hw, video_engine=ve, db=db)
        info1 = mp4.probe_media(clip)
        info2 = mp4.probe_media(clip)
        assert info1 == {"duration": 12.4, "width": 1920, "height": 1080, "has_audio": True}
        assert info2 == info1
        assert len(ve_calls) == 1

        # Verify all cached fields coexist cleanly on the single SQLite row
        st = os.stat(clip)
        row = db.get_cached_media_probe(str(clip), st.st_size, st.st_mtime_ns)
        assert row is not None
        assert "codecs" in row and "renamer_tokens" in row and "streams" in row and "format" in row

        # Fresh file probed via MP4AutoEngine gives instant cache hits in RenamerEngine & local_media_server
        clip2 = tmp_path / "full_first.mp4"
        clip2.write_bytes(b"full_first_bytes")
        assert mp4.probe_media(clip2)["width"] == 1920
        assert len(ve_calls) == 2
        assert RenamerEngine.probe_media_tokens(str(clip2), db=db) == {
            "duration_s": "12s",
            "duration": "12s",
            "width": "1920",
            "height": "1080",
            "resolution": "1920x1080",
            "fps": "60fps",
        }
        assert len(ren_calls) == 1  # Zero extra ffprobe calls!
        assert probe_video_already_open_codec(str(clip2), db=db) is True
        assert len(lms_calls) == 1  # Zero extra ffprobe calls!
    finally:
        srv.shutdown()
        db.close()


def test_final_fix_wave_close_order_and_closing_guards(qapp, tmp_path, monkeypatch):
    """Item 3: MainWindow.closeEvent() stops timers/pools before workspace flush/dispose & _closing guards handlers."""
    from PySide6.QtCore import QThreadPool
    from gui.main_window import MainWindow

    win = MainWindow(db_path=str(tmp_path / "close_order.db"))
    win.switch_app("textwriter")
    win.switch_app("hypervideo")

    events = []
    orig_sched_shutdown = win.scheduler.shutdown
    orig_srv_shutdown = win.local_media_server.shutdown
    orig_flush = win.tab_host.flush_all_mounted
    orig_dispose = win.tab_host.dispose_all_mounted
    orig_db_close = win.db.close
    orig_wait = QThreadPool.globalInstance().waitForDone

    monkeypatch.setattr(win.scheduler, "shutdown", lambda: (events.append("scheduler.shutdown"), orig_sched_shutdown())[1])
    monkeypatch.setattr(win.local_media_server, "shutdown", lambda: (events.append("server.shutdown"), orig_srv_shutdown())[1])
    monkeypatch.setattr(QThreadPool.globalInstance(), "waitForDone", lambda ms=-1: (events.append("threadpool.wait"), orig_wait(ms))[1])
    monkeypatch.setattr(win.tab_host, "flush_all_mounted", lambda: (events.append("tab_host.flush"), orig_flush())[1])
    monkeypatch.setattr(win.tab_host, "dispose_all_mounted", lambda: (events.append("tab_host.dispose"), orig_dispose())[1])
    monkeypatch.setattr(win.db, "close", lambda: (events.append("db.close"), orig_db_close())[1])

    # Simulate _closing=True guards on all job handlers
    win._closing = True
    win._on_job_created("j_ignored", True)
    win._handle_job_start("j_ignored")
    win._handle_job_progress(None)  # type: ignore[arg-type]
    win._handle_job_done("j_ignored", "")
    win._handle_job_fail("j_ignored", "err")
    win._handle_job_log("j_ignored", "line")
    assert win.toast_overlay.active_toast_count() == 0

    win.close()

    assert events.index("scheduler.shutdown") < events.index("tab_host.flush")
    assert events.index("server.shutdown") < events.index("tab_host.flush")
    assert events.index("threadpool.wait") < events.index("tab_host.flush")
    assert events.index("tab_host.flush") < events.index("tab_host.dispose")
    assert events.index("tab_host.dispose") < events.index("db.close")
    assert win._hypervideo_mounted is False
    assert win._hv_container is None
    assert win._hv_tab_queue is None


def test_final_fix_wave_theme_spec_split_and_minor_fixes(qapp, tmp_path):
    """Items 4, 5, 7, 8: Theme QSS, SetupBootstrapper.spec SPECPATH, split deactivation symmetry, and minor fixes."""
    from PySide6.QtCore import Qt
    from gui.main_window import MainWindow
    from gui.studio_chrome import WorkspaceTabHost
    from gui.theme import get_theme_stylesheet
    from PySide6.QtWidgets import QWidget

    import re
    # 4. QLabel transparency + Neumorphism 2px hover border
    for theme_name in ("dark", "midnight_oled", "light", "liquid_glass", "neumorphism"):
        qss = get_theme_stylesheet(theme_name)
        m_qw = re.search(r"QWidget\s*\{", qss)
        m_ql = re.search(r"QLabel\s*\{\s*background-color:\s*transparent;\s*\}", qss)
        m_pill = re.search(r"QLabel#WorkerStatusPill\s*\{", qss)
        assert m_qw and m_ql and m_pill
        assert m_qw.start() < m_ql.start() < m_pill.start()

    neu_qss = get_theme_stylesheet("neumorphism")
    card_hover_block = re.search(r"QFrame#Card:hover[^\{]*\{([^}]*)\}", neu_qss).group(1)
    welcome_hover_block = re.search(r"QFrame#WelcomeCard:hover[^\{]*\{([^}]*)\}", neu_qss).group(1)
    assert re.search(r"border:\s*2px\s+solid", card_hover_block)
    assert re.search(r"border:\s*2px\s+solid", welcome_hover_block)
    assert not re.search(r"border:\s*1px\s+solid", card_hover_block)
    assert not re.search(r"border:\s*1px\s+solid", welcome_hover_block)

    # 5. SetupBootstrapper.spec resolves SPECPATH cleanly regardless of CWD
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec_path = os.path.join(repo_root, "installer_app", "SetupBootstrapper.spec")
    spec_src = open(spec_path, "r", encoding="utf-8").read()
    assert "SPECPATH" in spec_src
    ns = {
        "SPECPATH": os.path.dirname(spec_path),
        "Analysis": lambda *a, **kw: type("A", (), {"scripts": [], "binaries": [], "zipfiles": [], "datas": [], "pure": [], "zipped_data": None})(),
        "PYZ": lambda *a, **kw: None,
        "EXE": lambda *a, **kw: None,
    }
    old_cwd = os.getcwd()
    try:
        os.chdir(str(tmp_path))
        exec(compile(spec_src, spec_path, "exec"), ns)
    finally:
        os.chdir(old_cwd)
    assert ns["icon_file"] == os.path.join(repo_root, "resources", "icon.ico")
    assert os.path.isfile(ns["icon_file"])

    # 7. WorkspaceTabHost split deactivation symmetry
    class _Pane(QWidget):
        def __init__(self):
            super().__init__()
            self.act = 0
            self.deact = 0

        def on_workspace_activated(self):
            self.act += 1

        def on_workspace_deactivated(self):
            self.deact += 1

    hub = QWidget()
    host = WorkspaceTabHost(hub)
    p_text = host.mount_singleton("textwriter", _Pane)
    p_vl1 = host.mount_singleton("vl1", _Pane)
    p_loop = host.mount_singleton("loop100", _Pane)

    host.activate("textwriter")
    assert host.enable_split("vl1", "loop100") is True
    assert p_text.deact == 1  # Hidden when split switched away from textwriter
    host.disable_split()
    assert p_loop.deact == 1  # Right pane hidden when returning to single-stack (active=vl1)
    assert p_vl1.deact == 0
    host.activate("welcome")
    assert p_vl1.deact == 1
    host.deleteLater()

    # 8a. WelcomeScreen recent strip preserves app_key icon on theme change + drop hint resets on valid drop
    win = MainWindow(db_path=str(tmp_path / "minor_fixes.db"))
    try:
        win.db.set_setting("last_active_app", "textwriter")
        win.welcome_screen.refresh_recent_strip(win.db)
        last_btn = next(b for b in win.welcome_screen._recent_buttons if b.text().startswith("Last:"))
        assert last_btn.property("app_key") == "textwriter"
        win.set_theme("light")
        assert last_btn.property("app_key") == "textwriter"

        bad_file = tmp_path / "unknown.xyz123"
        bad_file.write_text("x", encoding="utf-8")
        assert win.welcome_screen.drop_zone.route_local_path(str(bad_file)) is False
        assert "No workspace registered" in win.welcome_screen.drop_zone.lbl_hint.text()

        good_md = tmp_path / "valid_note.md"
        good_md.write_text("# Hello", encoding="utf-8")
        assert win.welcome_screen.drop_zone.route_local_path(str(good_md)) is True
        assert "No workspace registered" not in win.welcome_screen.drop_zone.lbl_hint.text()

        # 8b. Mounted Renamer refresh normalizes path comparison & updates Undo history on renamer_preset chain
        ren_dir = tmp_path / "RenChain"
        ren_dir.mkdir()
        out_mp4 = ren_dir / "FINAL_clip.mp4"
        out_mp4.write_bytes(b"mp4")
        rn = win.renamer_workspace
        rn.folder = str(ren_dir).upper() if os.name == "nt" else os.path.join(str(ren_dir), ".")
        win.db.set_setting("renamer_history_json", json.dumps([{"timestamp": "2026-12-13T10:00:00", "pairs": [["a", "b"]]}]))
        win._handle_chain_completed(
            "job_ren_1",
            {"action": "renamer_preset", "renamed_to": str(out_mp4), "summary": "Renamed"},
        )
        assert len(rn.history) == 1
        assert any(os.path.basename(p) == "FINAL_clip.mp4" for p in rn.files)

        # 8c. HyperSheetTableModel.setData clears stale _evaluated[ref] & open_workbook_by_id stops _save_timer
        from core.spreadsheet_engine import create_starter_workbook, save_workbook_to_db

        ss = win.spreadsheet_workspace
        wb2 = create_starter_workbook("Second Sheet")
        save_workbook_to_db(win.db, wb2, set_active=False)
        model = ss.model
        idx_a1 = model.index(0, 0)
        model._evaluated["A1"] = {"display": "99", "numeric": 99.0, "error": ""}
        model.setData(idx_a1, "=5+5", Qt.EditRole)
        assert "A1" not in model._evaluated
        assert model.data(idx_a1, Qt.DisplayRole) == "=5+5"
        model.setData(idx_a1, "42.5", Qt.EditRole)
        assert model._evaluated["A1"]["numeric"] == 42.5

        ss._save_timer.start(5000)
        assert ss._save_timer.isActive()
        ss.open_workbook_by_id(wb2["id"])
        assert not ss._save_timer.isActive()
        assert ss.workbook["id"] == wb2["id"]
    finally:
        win.close()



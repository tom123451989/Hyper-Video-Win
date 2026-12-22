"""Tests for Hyper Set Tools v6.0.0 ('HyperNova Studio')."""

from __future__ import annotations

import os
import sys

import pytest
from PIL import Image


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_v6_prism_core_icon_and_duotone_svg_icons(qapp, tmp_path):
    import create_icon
    from gui.icons import get_duotone_svg_icon, get_svg_icon, render_duotone_pixmap

    res = create_icon.create_app_icon(output_dir=str(tmp_path))
    assert os.path.isfile(res["png"])
    assert os.path.isfile(res["ico"])
    with Image.open(res["png"]) as im:
        assert im.size == (512, 512)
        assert im.mode == "RGBA"
        # Transparent rounded corner, opaque sculpted prism center
        assert im.getpixel((2, 2))[3] == 0
        assert im.getpixel((256, 256))[3] > 210

    badges = create_icon.create_workspace_ico_badges(output_dir=str(tmp_path / "badges"))
    assert len(badges) == 11
    for key, ico_p in badges.items():
        assert os.path.isfile(ico_p)

    # New v6 chrome SVG icons & duotone renderer
    for name in ("popout", "palette", "minimize", "maximize", "restore", "sparkle"):
        assert not get_svg_icon(name, "#38BDF8", 16).isNull()
    pm = render_duotone_pixmap("hypervideo", "#38BDF8", "#0EA5E9", 24)
    assert not pm.isNull() and pm.width() == 24
    assert not get_duotone_svg_icon("mantrajaap", "#F59E0B", size=24).isNull()


def test_v6_midnight_oled_theme_and_dynamic_accent_compiler(tmp_path, monkeypatch):
    from gui import theme

    assert "midnight_oled" in theme.THEME_TOKENS
    assert any(k == "midnight_oled" for k, _ in theme.THEME_CHOICES)
    assert theme.normalize_theme_key("oled") == "midnight_oled"
    assert theme.is_dark_theme("midnight_oled") is True

    # Dynamic accent presets & arbitrary hex override compile cleanly
    assert len(theme.ACCENT_PRESETS) >= 5
    tokens = theme.get_theme_tokens("midnight_oled", accent_hex="#818CF8")
    assert tokens.accent == "#818CF8"

    qss_default = theme.get_theme_stylesheet("dark")
    qss_violet = theme.get_theme_stylesheet("midnight_oled", accent_hex="#818CF8")
    assert "#818CF8" in qss_violet
    assert "#WindowCtrlBtn" in qss_default
    assert "#BentoHeroCard" in qss_default
    assert len(qss_violet.encode("utf-8")) < 18000

    # Invalid hex falls back safely to theme default accent
    safe_tokens = theme.get_theme_tokens("light", accent_hex="not-a-color!!")
    assert safe_tokens.accent == theme.THEME_TOKENS["light"].accent


def test_v6_frameless_topbar_bento_hub_accent_and_popout(qapp, tmp_path):
    from gui.main_window import MainWindow

    db_path = str(tmp_path / "v6_shell.db")
    win = MainWindow(db_path=db_path)
    try:
        win.show()
        qapp.processEvents()

        # 1. Custom Frameless TopBar chrome controls exist & fit 44px StudioTopBar height
        assert win.header_bar.height() == 44
        assert hasattr(win.header_bar, "btn_win_min")
        assert hasattr(win.header_bar, "btn_win_max")
        assert hasattr(win.header_bar, "btn_win_close")
        assert hasattr(win.header_bar, "btn_popout")
        assert hasattr(win.header_bar, "btn_accent")

        # 2. Bento Hub Hero cards & Accent Swatch bar exist cleanly
        assert hasattr(win.welcome_screen, "hero_resume_card")
        assert hasattr(win.welcome_screen, "hero_pulse_card")
        assert len(win.welcome_screen._accent_buttons) >= 5

        # 3. Dynamic Accent + Midnight OLED persistence across restart
        win.set_theme("midnight_oled")
        win.set_accent_color("#818CF8")
        assert win.current_theme == "midnight_oled"
        assert win.current_accent == "#818CF8"
        assert "#818CF8" in win.styleSheet()
        assert win.db.get_setting("theme") == "midnight_oled"
        assert win.db.get_setting("accent_color") == "#818CF8"

        # 4. Pop-out workspace into multi-monitor PopoutWorkspaceWindow and clean re-dock back into TabHost
        win.switch_app("textwriter")
        qapp.processEvents()
        assert win.tab_host.is_mounted("textwriter")
        pop = win.popout_workspace("textwriter")
        assert pop is not None
        assert "textwriter" in win._popout_windows
        assert pop.isVisible()

        # Closing popout re-attaches workspace cleanly without destroying it
        pop.close()
        qapp.processEvents()
        assert "textwriter" not in win._popout_windows
        assert win.tab_host.is_mounted("textwriter")
    finally:
        win.close()

    # Restart restores theme + dynamic accent
    win2 = MainWindow(db_path=db_path)
    try:
        assert win2.current_theme == "midnight_oled"
        assert win2.current_accent == "#818CF8"
    finally:
        win2.close()


def test_v6_global_search_fts_vault_safe_and_dialog(qapp, tmp_path):
    import json
    from core.database import JobDatabase
    from core.text_writer_engine import seal_note_vault
    from gui.main_window import MainWindow

    db = JobDatabase(str(tmp_path / "search_v6.db"))
    try:
        db.create_job({"name": "GalaxyTimelapse", "input_file": "space_4k.mp4"})
        db.get_connection().execute(
            "INSERT INTO spreadsheets (id, name, data_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?);",
            (
                "ss_budget_1",
                "QuarterlyBudget",
                json.dumps({"sheets": [{"name": "Revenue", "cells": {"A1": {"v": "SolarProfit"}}}]}),
                "2026-12-22T00:00:00Z",
                "2026-12-22T00:00:00Z",
            ),
        )
        db.get_connection().commit()
        db.set_setting(
            "mantra_jaap_state",
            json.dumps({"mantras": [{"id": "m1", "name": "Gayatri", "text": "Om Bhur Bhuvah Svah"}], "activeMantraId": "m1"}),
        )
        # Store both a normal note tab and a locked vault tab -> locked ciphertext/plaintext must NOT appear
        locked_blob = seal_note_vault("SuperSecretVaultToken999", "pass123")
        db.set_setting(
            "textwriter_notes_json",
            json.dumps([
                {"id": "n1", "title": "PublicPlan", "content": "PublicLaunchChecklist"},
                {"id": "n2", "title": "PrivateVault", "content": locked_blob, "locked": True},
            ]),
        )

        hits_budget = db.search_global("SolarProfit")
        assert any(h["app_key"] == "spreadsheet" and "QuarterlyBudget" in h["title"] for h in hits_budget)

        hits_mantra = db.search_global("Bhuvah")
        assert any(h["app_key"] == "mantrajaap" for h in hits_mantra)

        hits_pub = db.search_global("PublicLaunchChecklist")
        assert any(h["app_key"] == "textwriter" for h in hits_pub)

        # Encrypted vault content never leaks into global search
        assert db.search_global("HSTVAULT1") == []
        assert db.search_global("SuperSecretVaultToken999") == []
    finally:
        db.close()

    win = MainWindow(db_path=str(tmp_path / "search_v6_gui.db"))
    try:
        win.db.create_job({"name": "RocketClipJob", "input_file": "rocket.mp4"})
        dlg = win.build_global_search_dialog()
        dlg.search_edit.setText("RocketClipJob")
        qapp.processEvents()
        assert dlg.list_results.count() >= 1
        dlg.close()
    finally:
        win.close()


def test_v6_ffmpeg_hwaccel_and_lossless_smart_cut():
    from core.ffmpeg_engine import VideoEngine

    eng = VideoEngine(ffmpeg_bin="ffmpeg", ffprobe_bin="ffprobe")
    # 1. Lossless fast-cut (-c copy) when speed==1.0, crop==none, trim enabled, lossless_cut==True
    cmd_cut, win_s, out_s = eng.build_speedup_command(
        input_file="raw.mp4",
        output_file="cut.mp4",
        speed_factor=1.0,
        codec="h264_nvenc",
        input_duration_sec=30.0,
        options={"trim_start_sec": 4.0, "trim_end_sec": 14.0, "crop_preset": "none", "lossless_cut": True},
    )
    assert "-ss" in cmd_cut and "-to" in cmd_cut
    assert "-c:v" in cmd_cut and cmd_cut[cmd_cut.index("-c:v") + 1] == "copy"
    assert "-c:a" in cmd_cut and cmd_cut[cmd_cut.index("-c:a") + 1] == "copy"
    assert win_s == pytest.approx(10.0)
    assert out_s == pytest.approx(10.0)

    # 2. GPU zero-copy hwaccel flag injected cleanly on encoded pipeline when enabled
    cmd_hw, _, _ = eng.build_speedup_command(
        input_file="raw.mp4",
        output_file="fast.mp4",
        speed_factor=2.0,
        codec="h264_nvenc",
        input_duration_sec=20.0,
        options={"use_hwaccel": True},
    )
    assert "-hwaccel" in cmd_hw
    assert cmd_hw[cmd_hw.index("-hwaccel") + 1] == "cuda"
    assert cmd_hw.index("-hwaccel") < cmd_hw.index("-i")


def test_v6_wave3a_video_mp4auto_profiles_and_renamer_tokens(qapp, tmp_path):
    from PySide6.QtGui import QPixmap
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    from core.mp4auto_engine import load_watch_profiles
    from core.renamer_engine import RenamerEngine
    from gui.tab_queue import TabQueue, _overlay_crop_guide
    from gui.tab_mp4auto import MP4AutoWorkspace
    from gui.tab_renamer import RenamerWorkspace

    db = JobDatabase(str(tmp_path / "wave3a.db"))
    try:
        # 1. HyperVideo TabQueue: timeline trim scrubber, crop guide, lossless_cut & hwaccel serialization
        qtab = TabQueue(db=db, hardware_mgr=HardwareManager())
        qtab.chk_lossless_cut.setChecked(True)
        qtab.chk_use_hwaccel.setChecked(True)
        qtab._on_timeline_trim_changed(5.0, 25.0)
        assert qtab.spin_trim_start.value() == pytest.approx(5.0)
        assert qtab.spin_trim_end.value() == pytest.approx(25.0)
        payload = qtab.build_job_payload(str(tmp_path / "clip.mp4"))
        assert payload["lossless_cut"] is True
        assert payload["use_hwaccel"] is True
        pm = QPixmap(160, 90)
        cropped_pm = _overlay_crop_guide(pm, "9:16")
        assert not cropped_pm.isNull() and cropped_pm.size() == pm.size()
        qtab.close()

        # 2. MP4Auto Multi-Watch Profiles save, list & apply roundtrip
        mp4 = MP4AutoWorkspace(hardware_mgr=HardwareManager(), db=db)
        watch_dir = str(tmp_path / "ClipsA")
        mp4.folder_edit.setText(watch_dir)
        mp4.prefix_edit.setText("CHANT")
        mp4.target_edit.setText("108")
        mp4.spin_watch_interval_sec.setValue(12)
        mp4.save_current_watch_profile("Evening Chants")
        profiles = load_watch_profiles(db)
        assert len(profiles) == 1 and profiles[0]["prefix"] == "CHANT"
        mp4.prefix_edit.setText("OTHER")
        mp4.apply_watch_profile(profiles[0])
        assert mp4.prefix_edit.text() == "CHANT"
        assert mp4.spin_watch_interval_sec.value() == 12
        mp4.close()

        # 3. HyperBatch Renamer {width}, {height}, {duration} tokens + live regex indicator
        toks = RenamerEngine._tokens_from_probe_payload(
            {"format": {"duration": "42.4"}, "streams": [{"codec_type": "video", "width": 1920, "height": 1080, "r_frame_rate": "60/1"}]}
        )
        assert toks["width"] == "1920"
        assert toks["height"] == "1080"
        assert toks["duration"] == "42s"

        f1 = tmp_path / "01_scene_a.mp4"
        f2 = tmp_path / "notes.txt"
        f1.write_text("x", encoding="utf-8")
        f2.write_text("y", encoding="utf-8")
        ren = RenamerWorkspace(db=db)
        ren.files = [str(f1), str(f2)]
        ren._media_meta_cache[str(f1)] = toks
        ren.combo_mode.setCurrentText("Custom Template")
        ren.edit_template.setText("{name}_{width}x{height}_{duration}")
        ren.edit_regex_find.setText(r"^(\d+)_(.+)$")
        ren.edit_regex_replace.setText(r"\2_\1")
        ren.refresh_preview()
        assert "1/2" in ren.lbl_regex_status.text()
        matched_row = next(r for r in ren.preview_rows if r.old_name == "01_scene_a.mp4")
        assert matched_row.new_name == "scene_a_01_1920x1080_42s.mp4"
        ren.edit_regex_find.setText(r"[unclosed(")
        ren.refresh_preview()
        assert "Regex error:" in ren.lbl_regex_status.text()
        ren.dispose_workspace()
        for _w in (ren, mp4, qtab):
            _w.close()
            _w.deleteLater()
        qapp.processEvents()
    finally:
        db.close()


def test_v6_wave3b_writer_mantra_sheets_and_media(qapp, tmp_path):
    import struct
    from PySide6.QtGui import QImage, QColor
    from core.database import JobDatabase
    from core.local_media_server import LocalMediaServer
    from core.mantra_jaap_engine import detect_acoustic_beat_peak
    from core.spreadsheet_engine import evaluate_conditional_rules, active_sheet
    from gui.tab_text_writer import TextWriterWorkspace
    from gui.tab_mantra_jaap import MantraJaapWorkspace
    from gui.tab_hyper_mantra import HyperMantraWorkspace
    from gui.tab_spreadsheet import SpreadsheetWorkspace
    from gui.tab_vl1_grid import Vl1GridWorkspace
    from gui.tab_loop100 import Loop100Workspace
    from gui.tab_pdf_viewer import PdfViewerWorkspace
    from gui.tab_image_grid import ImageGridWorkspace

    db = JobDatabase(str(tmp_path / "wave3b.db"))
    srv = LocalMediaServer(db=db)
    try:
        # 1. Text Writer: Daily Word Goal, Zen Typewriter Mode, Tab Diff
        tw = TextWriterWorkspace(db=db)
        tw.spin_word_goal.setValue(4)
        tw.btn_zen_mode.setChecked(True)
        tw.editor.setPlainText("alpha beta gamma delta")
        assert "4/4" in tw.lbl_word_goal.text()
        tw.add_note_tab()
        tw.editor.setPlainText("alpha beta CHANGED delta")
        diff_txt = tw.build_tab_diff_text(0, 1)
        assert "-alpha beta gamma delta" in diff_txt and "+alpha beta CHANGED delta" in diff_txt
        tw.close()

        # 2. Mantra Jaap: Acoustic Beat Detector + Sankalp Milestone Overlay
        quiet_pcm = struct.pack("<4h", 100, -100, 50, -50)
        loud_pcm = struct.pack("<4h", 20000, -20000, 20000, -20000)
        hit0, rms0, last0 = detect_acoustic_beat_peak(quiet_pcm, threshold=0.2, now_ms=100.0)
        assert not hit0 and rms0 < 0.05
        hit1, rms1, last1 = detect_acoustic_beat_peak(loud_pcm, threshold=0.2, now_ms=500.0, last_beat_ms=last0)
        assert hit1 and rms1 > 0.5
        hit2, _rms2, _last2 = detect_acoustic_beat_peak(loud_pcm, threshold=0.2, now_ms=600.0, last_beat_ms=last1, cooldown_ms=280.0)
        assert not hit2  # debounced inside cooldown

        mj = MantraJaapWorkspace(db=db)
        mj.trigger_milestone_celebration("🎯 Test Milestone")
        assert mj._celebration_overlay is not None
        mc6 = HyperMantraWorkspace(db=db)
        mc6.trigger_milestone_celebration("✨ Test Banner")
        assert mc6._celebrate_banner.isVisible() is False or mc6._celebrate_banner.text() == "✨ Test Banner"
        mj.close()
        mc6.close()

        # 3. HyperSheets: Color-Scale Conditional Rule, Column Double-Click Auto-Fit, Inline Chart Overlay
        cs_lo = evaluate_conditional_rules(
            [{"range": "A1:A5", "op": "color_scale", "min_val": 0, "max_val": 100}],
            {"display": "0", "numeric": 0.0},
            0,
            0,
        )
        cs_hi = evaluate_conditional_rules(
            [{"range": "A1:A5", "op": "color_scale", "min_val": 0, "max_val": 100}],
            {"display": "100", "numeric": 100.0},
            1,
            0,
        )
        assert cs_lo.get("bg") == "#22C55E" and cs_hi.get("bg") == "#EF4444"

        ss = SpreadsheetWorkspace(db=db)
        sh = active_sheet(ss.workbook)
        sh["cells"]["A1"] = {"raw": "Item"}
        sh["cells"]["B1"] = {"raw": "Value"}
        sh["cells"]["A2"] = {"raw": "WidestCategoryHeaderLabelHere"}
        sh["cells"]["B2"] = {"raw": "42"}
        ss._render_sheet_to_grid()
        ss._autofit_column_index(0)
        assert int(sh["colWidths"]["0"]) > 110
        ss._toggle_inline_chart_overlay()
        assert ss.lbl_inline_chart.pixmap() is not None and not ss.lbl_inline_chart.pixmap().isNull()
        ss.close()

        # 4. VL1, Loop100, PDFViewer4, 500i enhancements
        vl1 = Vl1GridWorkspace(db=db, media_server=srv)
        vl1.chk_ab_loop.setChecked(True)
        vl1.spin_ab_start.setValue(2.5)
        vl1.spin_ab_end.setValue(9.5)
        vl1.spin_count.setValue(9)
        vl1.save_playlist_preset("Morning 9-Grid")
        vl1.dispose_workspace()
        vl1.close()

        vl1_b = Vl1GridWorkspace(db=db, media_server=srv)
        assert vl1_b.chk_ab_loop.isChecked() and vl1_b.spin_ab_end.value() == pytest.approx(9.5)
        assert len(vl1_b._playlists) == 1 and vl1_b._playlists[0]["name"] == "Morning 9-Grid"
        vl1_b.dispose_workspace()
        vl1_b.close()

        l100 = Loop100Workspace(db=db, media_server=srv)
        l100.chk_ab_loop.setChecked(True)
        l100.spin_ab_start.setValue(1.0)
        l100.spin_ab_end.setValue(6.0)
        l100.save_playlist_preset("Drone Preset")
        assert len(l100._playlists) == 1
        l100.dispose_workspace()
        l100.close()

        pdf = PdfViewerWorkspace(db=db)
        pdf.btn_dual_page.setChecked(True)
        pdf.flush_to_db()
        pdf.dispose_workspace()
        pdf.close()
        pdf2 = PdfViewerWorkspace(db=db)
        assert pdf2.btn_dual_page.isChecked() is True
        pdf2.dispose_workspace()
        pdf2.close()

        img_src = tmp_path / "tile_src.png"
        im = QImage(128, 128, QImage.Format_ARGB32)
        im.fill(QColor("#38BDF8"))
        im.save(str(img_src))
        g500 = ImageGridWorkspace(db=db)
        g500.spin_copies.setValue(16)
        g500.open_file(str(img_src))
        collage_out = tmp_path / "collage_out.png"
        g500.export_collage_image(str(collage_out), target_width=1024)
        assert collage_out.is_file() and collage_out.stat().st_size > 200
        g500.dispose_workspace()
        for _w in (tw, mj, mc6, ss, vl1, vl1_b, l100, pdf, pdf2, g500):
            _w.close()
            _w.deleteLater()
        qapp.processEvents()
    finally:
        srv.shutdown()
        db.close()

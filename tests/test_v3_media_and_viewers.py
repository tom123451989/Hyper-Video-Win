"""Tests for VL1, PDFViewer4, 500i, Loop100 engines, LocalMediaServer & 11-app MainWindow."""

from __future__ import annotations

import os
import urllib.error
import urllib.request

from PIL import Image
from PySide6.QtWidgets import QApplication

from core.database import JobDatabase
from core.image_grid_engine import DEFAULT_COPY_COUNT, DEFAULT_TILE_SIZE, compute_cover_crop_rect, compute_grid_geometry
from core.local_media_server import LocalMediaServer
from core.loop100_engine import BATCH_RANGES, Loop100Engine, build_loop100_html
from core.pdf_thumbs_engine import ThumbnailLruCache, compute_thumb_size, plan_thumbnail_render_order
from core.vl1_engine import Vl1Engine, build_vl1_grid_html, classify_video_url, extract_youtube_info
from gui.main_window import MainWindow
from gui.tab_settings import STARTUP_CHOICES


def _app():
    return QApplication.instance() or QApplication([])


def test_vl1_url_parser_and_virtualized_html():
    assert extract_youtube_info("https://youtu.be/dQw4w9WgXcQ?t=1m30s") == {
        "id": "dQw4w9WgXcQ",
        "start_seconds": 90,
    }
    assert extract_youtube_info("https://www.youtube.com/shorts/abcDEF12345?start=15") == {
        "id": "abcDEF12345",
        "start_seconds": 15,
    }
    assert classify_video_url("https://example.com/clip.webm")["kind"] == "direct"
    assert classify_video_url("not-a-url") is None

    html_small = build_vl1_grid_html("local", "/media/x", player_count=4)
    assert '"mutedAll": false' in html_small
    html_big = build_vl1_grid_html("local", "/media/x", player_count=10000)
    assert '"count": 10000' in html_big
    assert '"mutedAll": true' in html_big
    assert '"poolCap": 48' in html_big


def test_local_media_server_range_and_token_isolation(tmp_path):
    sample = tmp_path / "sample.mp3"
    sample.write_bytes(b"0123456789ABCDEF")
    srv = LocalMediaServer()
    try:
        m_url = srv.register_media(str(sample))
        p_url = srv.register_html("test_page.html", "<h1>OK</h1>")

        with urllib.request.urlopen(p_url, timeout=5) as resp:
            assert resp.status == 200
            assert resp.read().decode("utf-8") == "<h1>OK</h1>"

        req = urllib.request.Request(m_url, headers={"Range": "bytes=4-9"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 206
            assert resp.headers["Content-Range"] == "bytes 4-9/16"
            assert resp.read() == b"456789"

        # Unknown token blocked
        bad_url = f"{srv.base_url}/media/does_not_exist"
        try:
            urllib.request.urlopen(bad_url, timeout=5)
            assert False, "Expected 403"
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        srv.shutdown()


def test_pdf_and_500i_and_loop100_engines():
    # PDF planner + LRU
    assert compute_thumb_size(612, 792, 110)[0] == 110
    order = plan_thumbnail_render_order(page_count=50, visible_indices=[10, 11, 12], already_cached={0, 10})
    assert order == [11, 12, 1, 2, 3, 4]
    lru = ThumbnailLruCache(max_items=16)
    for i in range(25):
        lru.put(i, f"pm_{i}")
    assert len(lru) == 16
    assert lru.get(0) is None
    assert lru.get(24) == "pm_24"

    # 500i crop & grid geometry
    assert compute_cover_crop_rect(800, 600) == (100, 0, 600, 600)
    cols, rows, h = compute_grid_geometry(720, DEFAULT_COPY_COUNT, DEFAULT_TILE_SIZE)
    assert cols >= 15 and rows * cols >= 500 and h > 300

    # loop100 batch ranges & HTML
    assert len(BATCH_RANGES) == 10
    assert BATCH_RANGES[0] == (0, 10) and BATCH_RANGES[9] == (90, 100)
    html_loop = build_loop100_html("/media/audio1", player_count=100, autoplay_on_load=False)
    assert '"count": 100' in html_loop
    assert '"autoplay": false' in html_loop
    assert "loop100PlayRange" in html_loop and "loop100PauseRange" in html_loop


def test_mainwindow_11_app_integration_and_persistence(tmp_path):
    _app()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    db_file = str(tmp_path / "suite_v3.db")
    img_file = tmp_path / "tile.png"
    Image.new("RGBA", (64, 64), (30, 144, 255, 255)).save(img_file)

    win = MainWindow(db_path=db_file)
    try:
        from gui.workspace_registry import WORKSPACE_SPECS

        # Aurora Studio Hub holds Welcome + 11 static registered workspaces
        assert len(WORKSPACE_SPECS) == 11
        assert win.tab_host.active_key() == "welcome"
        startup_keys = {k for _, k in STARTUP_CHOICES}
        for req_key in ("mc6", "vl1", "pdfviewer4", "500i", "loop100"):
            assert req_key in startup_keys

        # Switch across all 5 new workspaces cleanly
        for k in ("mc6", "vl1", "pdfviewer4", "500i", "loop100"):
            win.switch_app(k)
            assert win.tab_host.active_key() == k

        # Load image inside 500i and persist
        win.image_grid_workspace._load_image_file(str(img_file), persist=True)
        assert win.image_grid_workspace.engine.copy_count == 500

        # Command palette contains all 11 apps
        pal = win.build_command_palette()
        labels = "\n".join(lbl for lbl, _, _ in pal._all_actions)
        for token in ("MC6", "MP4 Grid", "PDF Thumbnail", "500x Image", "100x Audio"):
            assert token in labels

        # Global DB export + reload across all 11 workspaces
        export_path = str(tmp_path / "backup_v3.db")
        counts = win.export_global_database_file(export_path)
        assert counts["app_settings"] >= 1
        win.import_global_database_file(export_path, merge_mode="replace")
        assert win.image_grid_workspace.engine.last_image_path == str(img_file)
    finally:
        win.close()


def test_custom_installer_ui_steps():
    _app()
    from installer_app.setup_ui import APP_VERSION, CustomSetupWindow

    assert APP_VERSION == "4.0.4"
    setup = CustomSetupWindow()
    assert setup.stack.count() == 3
    assert setup.stack.currentIndex() == 0
    assert setup.drawer.isHidden()
    setup._toggle_customize()
    assert not setup.drawer.isHidden()
    setup.prog_bar.setValue(65)
    setup.stack.setCurrentIndex(1)
    setup._on_backend_done(0, "")
    assert setup.stack.currentIndex() == 2
    assert setup.prog_bar.value() == 100
    setup.close()


def test_custom_installer_real_zip_progress(tmp_path, monkeypatch):
    import zipfile
    import pytest
    from PySide6.QtWidgets import QApplication
    import installer_app.setup_ui as setup_mod

    app = _app()

    # Pre-populate target_dir with a huge stale file to ensure progress NEVER jumps based on existing disk bytes
    dest_dir = tmp_path / "InstallDest"
    dest_dir.mkdir()
    (dest_dir / "old_stale_blob.bin").write_bytes(b"X" * 2_000_000)

    payload_zip = tmp_path / "HyperSetTools_Payload.zip"
    with zipfile.ZipFile(payload_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("HyperVideoWin.exe", b"MZ" + b"\x00" * 524_288)
        zf.writestr("_internal/runtime.dll", b"DLL" + b"\x01" * 524_288)
        zf.writestr("source/main.py", "print('hello')\n")

    progress_samples = []
    extracted_bytes = setup_mod.extract_payload_zip(
        str(payload_zip),
        str(dest_dir),
        progress_cb=lambda w, tot, df, tf, rel: progress_samples.append((w, tot, df, tf)),
    )
    assert extracted_bytes > 1_000_000
    assert (dest_dir / "HyperVideoWin.exe").is_file()
    assert (dest_dir / "source" / "main.py").is_file()
    # Must show real incremental byte ticks (<100% mid-stream, ==100% at end)
    ratios = [w / tot for w, tot, _, _ in progress_samples]
    assert ratios[0] < 0.85
    assert ratios[-1] == 1.0

    # Zip-slip guard
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "bad")
    with pytest.raises(RuntimeError):
        setup_mod.extract_payload_zip(str(bad_zip), str(dest_dir))

    # Full widget extraction flow with mocked registry/shortcuts & stop_running_app
    setup = setup_mod.CustomSetupWindow()
    setup.edit_dir.setText(str(dest_dir))
    setup.chk_keep_db.setChecked(True)
    monkeypatch.setattr(setup_mod, "_res_path", lambda rel: str(payload_zip) if rel.endswith(".zip") else str(tmp_path / rel))
    monkeypatch.setattr(setup_mod, "stop_running_app", lambda: None)
    monkeypatch.setattr(setup_mod, "register_installed_app", lambda *a, **kw: None)

    setup.start_install()
    assert setup.prog_bar.value() == 0
    for _ in range(150):
        app.processEvents()
        if setup.stack.currentIndex() == 2:
            break
        import time as _t
        _t.sleep(0.02)

    assert setup.stack.currentIndex() == 2
    assert setup.prog_bar.value() == 100
    assert not (dest_dir / "old_stale_blob.bin").exists()
    setup.close()


def test_stale_hklm_duplicate_cleanup(monkeypatch):
    import installer_app.win_integration as wi

    deleted = []
    if wi.winreg is None:
        return

    sample = [(r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{B58F8D69-823E-4B7C-901D-2879E3352A89}_is1", 0x0100, "/reg:64")]
    monkeypatch.setattr(wi, "_find_stale_hklm_uninstall_entries", lambda: sample)
    monkeypatch.setattr(wi.winreg, "DeleteKeyEx", lambda root, sub, sam, res: deleted.append((sub, sam)), raising=False)

    assert wi.cleanup_stale_hklm_uninstall_entries(allow_elevation=False) is True
    assert len(deleted) == 1
    assert "{B58F8D69-823E-4B7C-901D-2879E3352A89}_is1" in deleted[0][0]


def test_build_release_arch_resolution():
    import build_release

    assert build_release.resolve_target_arch("arm64") == "arm64"
    assert build_release.resolve_target_arch("aarch64") == "arm64"
    assert build_release.resolve_target_arch("x64") == "x64"
    assert build_release.resolve_target_arch("amd64") == "x64"

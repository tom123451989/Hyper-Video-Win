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
    from installer_app.setup_ui import APP_VERSION, CustomSetupWindow, SETUP_APP_USER_MODEL_ID, _load_installer_icon, _set_installer_app_id

    assert APP_VERSION == "6.0.0"
    assert "Installer" in SETUP_APP_USER_MODEL_ID
    _set_installer_app_id()
    assert not _load_installer_icon().isNull()
    setup = CustomSetupWindow()
    assert not setup.windowIcon().isNull()
    assert hasattr(setup, "_apply_native_win32_icons")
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


def _write_minimal_text_pdf(dest_path, pages_text):
    """Write a minimal valid multi-page PDF with searchable Helvetica text."""
    objects = []
    kids_refs = []
    page_objs = []
    next_id = 4
    for txt in pages_text:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        kids_refs.append(f"{page_id} 0 R")
        safe = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 18 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
        page_objs.append((page_id, content_id, stream))
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(kids_refs)}] /Count {len(pages_text)} >>\nendobj\n".encode(
            "latin-1"
        )
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    for page_id, content_id, stream in page_objs:
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n".encode("latin-1")
        )
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream\nendobj\n"
        )
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    dest_path.write_bytes(bytes(buf))


def test_pdfviewer4_search_bookmarks_and_export_engine(tmp_path):
    import gc
    from PySide6.QtPdf import QPdfDocument
    from core.pdf_thumbs_engine import (
        PdfBookmarksStore,
        export_pdf_page_subset,
        merge_pdfs_rendered,
        parse_page_range_expr,
        search_pdf_text_pages,
    )

    _app()
    pdf_main = tmp_path / "doc_main.pdf"
    pdf_extra = tmp_path / "doc_extra.pdf"
    _write_minimal_text_pdf(pdf_main, ["Aurora Invoice One", "Hyper Studio Two", "Aurora Summary Three"])
    _write_minimal_text_pdf(pdf_extra, ["Fourth Combined Page"])

    doc = QPdfDocument()
    assert doc.load(str(pdf_main)) == QPdfDocument.Error.None_
    try:
        # Full-text search
        hits = search_pdf_text_pages(doc, "aurora")
        assert [p for p, _ in hits] == [0, 2]
        assert "Aurora" in hits[0][1]
        assert search_pdf_text_pages(doc, "") == []
        assert search_pdf_text_pages(None, "aurora") == []

        # Range parser & QPdfWriter subset export
        assert parse_page_range_expr("1, 3", doc.pageCount()) == [0, 2]
        assert parse_page_range_expr("2-3", doc.pageCount()) == [1, 2]

        out_subset = tmp_path / "subset.pdf"
        written = export_pdf_page_subset(doc, [0, 2], str(out_subset), dpi=120)
        assert written == 2
        assert out_subset.is_file() and out_subset.stat().st_size > 100

        verify_sub = QPdfDocument()
        assert verify_sub.load(str(out_subset)) == QPdfDocument.Error.None_
        assert verify_sub.pageCount() == 2
        verify_sub.close()
        del verify_sub
    finally:
        doc.close()
        del doc

    # Multi-PDF rendered merge + overwrite protection
    import pytest as _pytest

    out_merged = tmp_path / "merged.pdf"
    with _pytest.raises(ValueError):
        merge_pdfs_rendered([str(pdf_main), str(pdf_extra)], str(pdf_main), dpi=120)

    merged_count = merge_pdfs_rendered([str(pdf_main), str(pdf_extra)], str(out_merged), dpi=120)
    assert merged_count == 4
    assert not any(p.name.endswith(".tmp.pdf") for p in tmp_path.iterdir())
    verify_merged = QPdfDocument()
    assert verify_merged.load(str(out_merged)) == QPdfDocument.Error.None_
    assert verify_merged.pageCount() == 4
    verify_merged.close()
    del verify_merged
    gc.collect()

    # SQLite bookmarks & notes persistence across reload
    db_path = str(tmp_path / "bookmarks.db")
    db1 = JobDatabase(db_path)
    store1 = PdfBookmarksStore(db1)
    store1.add_or_update(str(pdf_main), 2, "Review totals")
    store1.add_or_update(str(pdf_main), 0, "Cover")
    listed = store1.list_bookmarks(str(pdf_main))
    assert [b["page"] for b in listed] == [0, 2]
    assert listed[0]["note"] == "Cover"
    assert listed[1]["note"] == "Review totals"
    assert listed[1]["updated_at"]
    db1.close()

    db2 = JobDatabase(db_path)
    store2 = PdfBookmarksStore(db2)
    reloaded = store2.list_bookmarks(str(pdf_main))
    assert [b["page"] for b in reloaded] == [0, 2]
    assert reloaded[1]["note"] == "Review totals"
    assert store2.remove(str(pdf_main), 0) is True
    assert [b["page"] for b in store2.list_bookmarks(str(pdf_main))] == [2]
    db2.close()


def test_pdfviewer4_workspace_search_bookmarks_ui(tmp_path, monkeypatch):
    import time as _t
    from PySide6.QtCore import Qt
    from gui.tab_pdf_viewer import PdfCombineDialog, PdfExportPagesDialog, PdfViewerWorkspace
    from gui.theme import get_theme_tokens

    app = _app()

    def _wait_until(pred, timeout_s=3.0):
        deadline = _t.monotonic() + timeout_s
        while _t.monotonic() < deadline:
            app.processEvents()
            if pred():
                return True
            _t.sleep(0.015)
        app.processEvents()
        return pred()

    pdf_path = tmp_path / "ui_sample.pdf"
    pdf_path2 = tmp_path / "ui_sample2.pdf"
    _write_minimal_text_pdf(pdf_path, ["Aurora Alpha", "Middle Beta", "Aurora Gamma"])
    _write_minimal_text_pdf(pdf_path2, ["Extra Page"])
    db = JobDatabase(str(tmp_path / "ui_pdf.db"))
    ws = PdfViewerWorkspace(db)
    try:
        ws.open_file(str(pdf_path))
        assert ws.doc.pageCount() == 3

        # Shortcut context & 4-theme token styling
        assert ws._shortcut_find.context() == Qt.WidgetWithChildrenShortcut
        for theme_key in ("dark", "light", "liquid_glass", "neumorphism"):
            ws.set_theme(theme_key)
            tokens = get_theme_tokens(theme_key)
            assert tokens.accent in ws.hdr_eye.styleSheet()
            assert tokens.text_muted in ws.lbl_meta.styleSheet()

        # Debounced non-blocking search bar navigation
        ws.edit_pdf_search.setText("aurora")
        assert _wait_until(lambda: ws.lbl_find_count.text() == "1 / 2")
        assert ws._current_page_idx == 0
        ws.btn_find_next.click()
        assert ws.lbl_find_count.text() == "2 / 2"
        assert ws._current_page_idx == 2
        ws.btn_find_prev.click()
        assert ws.lbl_find_count.text() == "1 / 2"
        assert ws._current_page_idx == 0

        # Bookmarks & Notes side panel
        was_hidden = ws.bookmarks_panel.isHidden()
        ws.btn_toggle_bookmarks.click()
        assert ws.bookmarks_panel.isHidden() is (not was_hidden)

        ws.spin_bm_page.setValue(2)  # 1-based page 2 -> index 1
        ws.edit_bm_note.setPlainText("Important middle page")
        ws.btn_bm_save.click()
        assert ws.list_bookmarks.count() == 1
        assert db.get_setting("pdf_bookmarks_json")

        # Click-to-jump
        ws._current_page_idx = 0
        item = ws.list_bookmarks.item(0)
        ws._on_bookmark_item_clicked(item)
        assert ws._current_page_idx == 1

        # Remove bookmark via UI
        ws.btn_bm_remove.click()
        assert ws.list_bookmarks.count() == 0

        # Non-blocking Export & Combine dialogs
        assert ws.btn_export_pages.text()
        assert ws.btn_combine_pdfs.text()

        out_sub = tmp_path / "dlg_sub.pdf"
        monkeypatch.setattr(
            "gui.tab_pdf_viewer.QFileDialog.getSaveFileName",
            staticmethod(lambda *a, **kw: (str(out_sub), "PDF Files (*.pdf)")),
        )
        exp_dlg = PdfExportPagesDialog(ws.doc, default_range="1, 3", parent=ws, source_pdf_path=str(pdf_path))
        exp_dlg._on_accept()
        assert _wait_until(lambda: exp_dlg.exported_count == 2 and not exp_dlg._is_running)
        assert out_sub.is_file()
        exp_dlg.close()

        out_comb = tmp_path / "dlg_comb.pdf"
        monkeypatch.setattr(
            "gui.tab_pdf_viewer.QFileDialog.getSaveFileName",
            staticmethod(lambda *a, **kw: (str(out_comb), "PDF Files (*.pdf)")),
        )
        comb_dlg = PdfCombineDialog(initial_pdf=str(pdf_path), parent=ws)
        comb_dlg._add_path_item(str(pdf_path2))
        comb_dlg._on_accept()
        assert _wait_until(lambda: comb_dlg.merged_pages == 4 and not comb_dlg._is_running)
        assert out_comb.is_file()
        comb_dlg.close()

        # Clear resets search query, doc, and current path
        ws._on_clear()
        assert ws.edit_pdf_search.text() == ""
        assert ws.lbl_find_count.text() == "0 / 0"
        assert ws.doc.pageCount() == 0
        assert ws._current_pdf_path == ""

        # Failed load closes prior QPdfDocument cleanly
        ws.open_file(str(pdf_path))
        assert ws.doc.pageCount() == 3
        ws._load_pdf(str(tmp_path / "does_not_exist.pdf"), persist=False, show_error_dialog=False)
        assert ws.doc.pageCount() == 0
        assert ws._current_pdf_path == ""
    finally:
        ws.dispose_workspace()
        ws.close()
        db.close()

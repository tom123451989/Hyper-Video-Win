"""Automated unit & GUI tests for Text Writer (rolling 2-3 page Markdown notebook)."""

from __future__ import annotations
import os
import sys
import time
import tempfile
import pytest
from PySide6.QtWidgets import QApplication

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.database import JobDatabase
from core.text_writer_engine import (
    DEFAULT_CHARS_PER_PAGE,
    PurgedArchiveWriter,
    compute_max_chars,
    compute_text_stats,
    compute_trim_pos,
    trim_rolling_text,
)
from gui.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_rolling_trim_and_word_boundary():
    max_c = compute_max_chars(pages=2, chars_per_page=3000)
    assert max_c == 6000

    short_txt = "Hello Markdown!\n" * 10
    purged, kept = trim_rolling_text(short_txt, max_c)
    assert purged == ""
    assert kept == short_txt

    # Exceed limit with line breaks
    chunk = "Alpha beta gamma delta epsilon line.\n"
    long_txt = chunk * 300  # > 10,000 chars
    purged, kept = trim_rolling_text(long_txt, max_c)
    assert len(purged) > 0
    assert len(kept) <= max_c
    assert purged + kept == long_txt
    # Should snap cleanly to line start
    assert kept.startswith("Alpha")

    # Unbroken single token > limit still strictly enforces <= max_chars
    solid = "X" * 12000
    purged2, kept2 = trim_rolling_text(solid, max_c)
    assert len(kept2) == max_c
    assert len(purged2) == 12000 - max_c


def test_text_stats_calculation():
    text = "# Title\nHello world from Text Writer.\n" * 100
    stats = compute_text_stats(text, pages=3, chars_per_page=3000)
    assert stats.chars == len(text)
    assert stats.max_chars == 9000
    assert stats.words == 700
    assert stats.lines == 201
    assert 0 < stats.pages_used <= 3.0


def test_purged_archive_writer_async(tmp_path):
    arch_file = tmp_path / "archive.md"
    writer = PurgedArchiveWriter()
    writer.enqueue(str(arch_file), "First purged block\n")
    writer.enqueue(str(arch_file), "Second purged block\n")
    writer.flush_and_stop(timeout=3.0)

    assert arch_file.is_file()
    content = arch_file.read_text(encoding="utf-8")
    assert "First purged block\nSecond purged block\n" == content


def test_text_writer_gui_rolling_purge_and_md_features(qapp):
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "textwriter_test.db")
    win = MainWindow(db_path=db_path)

    # 1. Launch Text Writer from Welcome Screen
    assert win.welcome_screen.btn_open_textwriter is not None
    win.welcome_screen.btn_open_textwriter.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "textwriter"

    tw = win.textwriter_workspace
    assert tw._max_chars == 3 * DEFAULT_CHARS_PER_PAGE  # Default 3 pages = 9,000 chars

    # 2. Simulate massive paste (~160,000 chars = ~53 pages) -> must auto-purge without freezing!
    t0 = time.perf_counter()
    huge_text = "".join(f"Line {i:05d}: Writing continuous Markdown text smoothly.\n" for i in range(3000))
    assert len(huge_text) > 150_000
    tw.editor.setPlainText(huge_text)
    qapp.processEvents()
    elapsed = time.perf_counter() - t0

    assert elapsed < 3.0, f"Editor took too long ({elapsed:.2f}s) on large paste!"
    remaining = tw.editor.toPlainText()
    assert len(remaining) <= 9000
    assert tw.total_purged_chars > 140_000
    # Latest lines at tail must be preserved cleanly
    assert "Line 02999" in remaining

    # 3. Verify extended max pages dropdown (beyond 3 pages: 5, 10, 15, 25, 50, 100)
    page_values = [tw.combo_pages.itemData(i) for i in range(tw.combo_pages.count())]
    for expected_pg in (2, 3, 5, 10, 15, 25, 50, 100):
        assert expected_pg in page_values

    # Switch rolling capacity to 2 Pages (6,000 chars) -> enforces immediate trim
    tw.combo_pages.setCurrentIndex(0)
    qapp.processEvents()
    assert tw._max_chars == 6000
    assert len(tw.editor.toPlainText()) <= 6000

    # Switch rolling capacity above 3 pages -> 25 Pages (75,000 chars)
    idx_25 = tw.combo_pages.findData(25)
    assert idx_25 >= 0
    tw.combo_pages.setCurrentIndex(idx_25)
    qapp.processEvents()
    assert tw._pages_limit == 25
    assert tw._max_chars == 75000

    # Verify continuous non-repeating true-color generation across 500 lines and 500 words
    from core.text_writer_engine import pick_random_color
    line_colors = [pick_random_color(i, seed=777, theme="dark") for i in range(500)]
    word_colors = [pick_random_color((i // 10) * 1_000_003 + (i % 10), seed=777, theme="neumorphism") for i in range(500)]
    assert len(set(line_colors)) > 480  # True 24-bit spectrum: virtually all unique, zero small-cycle repeats
    assert len(set(word_colors)) > 480
    assert all(line_colors[k] != line_colors[k + 1] for k in range(499))

    # 4. Test Random Line Colors and Random Word Colors + Shuffle
    tw.editor.setPlainText("# Line One Header\nSecond colorful line\nThird vibrant line words")
    idx_line = tw.combo_color_mode.findData("line")
    assert idx_line >= 0
    tw.combo_color_mode.setCurrentIndex(idx_line)
    qapp.processEvents()
    assert tw._color_mode == "line"
    assert tw.btn_shuffle_colors.isEnabled()
    line_html = tw.preview.toHtml()
    assert "color:" in line_html

    old_seed = tw._color_seed
    tw.btn_shuffle_colors.click()
    qapp.processEvents()
    assert tw._color_seed != old_seed

    idx_word = tw.combo_color_mode.findData("word")
    assert idx_word >= 0
    tw.combo_color_mode.setCurrentIndex(idx_word)
    qapp.processEvents()
    assert tw._color_mode == "word"
    word_html = tw.preview.toHtml()
    assert "color:" in word_html

    # Back to Standard Markdown for formatting assertions
    tw.combo_color_mode.setCurrentIndex(0)
    qapp.processEvents()
    assert tw._color_mode == "standard"
    assert not tw.btn_shuffle_colors.isEnabled()

    # 5. Test Markdown formatting toolbar & View mode switching
    tw.editor.setPlainText("Notebook Heading")
    tw.editor.selectAll()
    tw.btn_bold.click()
    assert "**Notebook Heading**" in tw.editor.toPlainText()

    tw.btn_h1.click()
    assert tw.editor.toPlainText().startswith("# ")

    tw._update_preview()
    preview_html = tw.preview.toHtml()
    assert "Notebook Heading" in preview_html
    assert ("<h1" in preview_html or "font-weight:700" in preview_html or "<b>" in preview_html or "<strong>" in preview_html)

    # View modes: Write Only -> Preview Only -> Split
    tw.combo_view.setCurrentIndex(1)
    assert tw.preview_container.isHidden()
    tw.combo_view.setCurrentIndex(2)
    assert tw.editor_container.isHidden()
    tw.combo_view.setCurrentIndex(0)
    assert not tw.editor_container.isHidden() and not tw.preview_container.isHidden()

    # Re-enable Random Line Colors before save to verify DB persistence of both page limit (25) & color mode ("line")
    tw.combo_color_mode.setCurrentIndex(idx_line)
    qapp.processEvents()

    # 6. Test Return Home & Persistence across restarts
    tw.btn_home.click()
    qapp.processEvents()
    assert win.tab_host.active_key() == "welcome"

    tw._save_settings()
    win.db.close()
    win.close()

    win2 = MainWindow(db_path=db_path)
    assert win2.textwriter_workspace._pages_limit == 25
    assert win2.textwriter_workspace._color_mode == "line"
    assert win2.textwriter_workspace.btn_shuffle_colors.isEnabled()
    assert "**Notebook Heading**" in win2.textwriter_workspace.editor.toPlainText()
    win2.textwriter_workspace.shutdown()
    win2.db.close()
    win2.close()


def test_text_writer_custom_paste_key_and_continuous_hold(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest

    db_path = str(tmp_path / "tw_custom_paste.db")
    win = MainWindow(db_path=db_path)
    win.show()
    win.activateWindow()
    win.switch_app("textwriter")
    qapp.processEvents()

    tw = win.textwriter_workspace
    tw.editor.clear()
    qapp.processEvents()

    # Cross-platform clipboard stub (Ubuntu/macOS offscreen QPA clipboard is a no-op)
    clip_box = {"text": "FAST_CLIP "}
    cb_cls = type(qapp.clipboard())
    monkeypatch.setattr(cb_cls, "text", lambda _self, *args, **kwargs: clip_box["text"])

    # 1. Start key capture & cancel via Escape
    tw.btn_map_paste_key.click()
    qapp.processEvents()
    assert tw._capturing_paste_key is True
    QTest.keyClick(tw, Qt.Key_Escape)
    qapp.processEvents()
    assert tw._capturing_paste_key is False
    assert tw._custom_paste_key_code is None

    # 2. Capture custom key 'P'
    tw.btn_map_paste_key.click()
    qapp.processEvents()
    QTest.keyClick(tw, Qt.Key_P)
    qapp.processEvents()
    assert tw._capturing_paste_key is False
    assert tw._custom_paste_key_code == int(Qt.Key_P)
    assert "P" in tw.lbl_custom_paste_key.text()
    assert tw.btn_clear_paste_key.isEnabled() is True

    # 3. Single press + rapid continuous key-hold auto-repeats paste at full speed
    tw.editor.setFocus()
    qapp.processEvents()
    press_ev = QKeyEvent(QEvent.KeyPress, Qt.Key_P, Qt.NoModifier, "p", autorep=False)
    QApplication.sendEvent(tw.editor, press_ev)
    for _ in range(24):
        rep_ev = QKeyEvent(QEvent.KeyPress, Qt.Key_P, Qt.NoModifier, "p", autorep=True)
        QApplication.sendEvent(tw.editor, rep_ev)
    qapp.processEvents()
    assert tw.editor.toPlainText().count("FAST_CLIP ") == 25

    # 4. Mapped key inside Find input types 'p' normally rather than pasting into editor
    tw.find_bar.setVisible(True)
    tw.edit_find.setFocus()
    qapp.processEvents()
    QTest.keyClick(tw.edit_find, Qt.Key_P)
    qapp.processEvents()
    assert tw.edit_find.text() == "p"
    assert tw.editor.toPlainText().count("FAST_CLIP ") == 25

    # 5. Persistence across MainWindow restarts + Reset clears binding cleanly
    tw._save_settings()
    win.close()

    win2 = MainWindow(db_path=db_path)
    win2.show()
    win2.activateWindow()
    win2.switch_app("textwriter")
    qapp.processEvents()
    tw2 = win2.textwriter_workspace
    assert tw2._custom_paste_key_code == int(Qt.Key_P)
    assert "P" in tw2.lbl_custom_paste_key.text()

    tw2.btn_clear_paste_key.click()
    qapp.processEvents()
    assert tw2._custom_paste_key_code is None
    assert tw2.btn_clear_paste_key.isEnabled() is False

    tw2.editor.clear()
    tw2.editor.setFocus()
    qapp.processEvents()
    QTest.keyClick(tw2.editor, Qt.Key_P)
    qapp.processEvents()
    assert tw2.editor.toPlainText() == "p"

    win2.close()


def test_text_writer_multitabs_separator_throttle_snippets(qapp, tmp_path, monkeypatch):
    import time
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest

    db_path = str(tmp_path / "tw_v240.db")
    seed_db = JobDatabase(db_path)
    seed_db.set_setting("textwriter_draft", "# Legacy Note Content")
    seed_db.close()

    win = MainWindow(db_path=db_path)
    win.show()
    win.activateWindow()
    win.switch_app("textwriter")
    qapp.processEvents()

    tw = win.textwriter_workspace
    assert tw.get_note_tab_count() == 1
    assert "# Legacy Note Content" in tw.editor.toPlainText()

    # Add second independent note tab
    tw.add_note_tab("Log Two")
    assert tw.get_note_tab_count() == 2
    tw.editor.setPlainText("Second note text")
    tw.switch_note_tab(0)
    assert "# Legacy Note Content" in tw.editor.toPlainText()
    tw.switch_note_tab(1)
    assert tw.editor.toPlainText() == "Second note text"

    # Configure mapped paste key + separator="newline" + throttle 0ms
    clip_box = {"text": "ROW"}
    cb_cls = type(qapp.clipboard())
    monkeypatch.setattr(cb_cls, "text", lambda _self, *args, **kwargs: clip_box["text"])
    tw.editor.clear()
    tw.btn_map_paste_key.click()
    QTest.keyClick(tw, Qt.Key_K)
    tw.combo_paste_sep.setCurrentIndex(tw.combo_paste_sep.findData("newline"))
    tw.combo_paste_delay.setCurrentIndex(tw.combo_paste_delay.findData(0))

    tw.editor.setFocus()
    for rep in (False, True, True):
        QApplication.sendEvent(tw.editor, QKeyEvent(QEvent.KeyPress, Qt.Key_K, Qt.NoModifier, "k", autorep=rep))
    qapp.processEvents()
    assert tw.editor.toPlainText().count("ROW\n") == 3

    # Test 200ms throttle suppresses rapid auto-repeat bursts
    tw.editor.clear()
    tw.combo_paste_delay.setCurrentIndex(tw.combo_paste_delay.findData(200))
    QApplication.sendEvent(tw.editor, QKeyEvent(QEvent.KeyPress, Qt.Key_K, Qt.NoModifier, "k", autorep=False))
    QApplication.sendEvent(tw.editor, QKeyEvent(QEvent.KeyPress, Qt.Key_K, Qt.NoModifier, "k", autorep=True))
    assert tw.editor.toPlainText().count("ROW\n") == 1
    time.sleep(0.22)
    QApplication.sendEvent(tw.editor, QKeyEvent(QEvent.KeyPress, Qt.Key_K, Qt.NoModifier, "k", autorep=True))
    assert tw.editor.toPlainText().count("ROW\n") == 2

    # Pinned Quick Snippets + archive drawer availability
    tw.add_pinned_snippet("QuickSig")
    assert "QuickSig" in tw.get_pinned_snippets()
    assert tw.btn_view_archive is not None

    tw._save_settings()
    win.close()

    # Reopen and verify multi-tab & paste separator/snippet persistence
    win2 = MainWindow(db_path=db_path)
    tw2 = win2.textwriter_workspace
    assert tw2.get_note_tab_count() == 2
    assert tw2.combo_paste_sep.currentData() == "newline"
    assert "QuickSig" in tw2.get_pinned_snippets()
    win2.close()


def test_text_writer_tab_close_confirm_and_index_shift(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    db_path = str(tmp_path / "tw_tabs.db")
    win = MainWindow(db_path=db_path)
    win.switch_app("textwriter")
    tw = win.textwriter_workspace
    tw.editor.setPlainText("Tab One Important Content")
    tw.add_note_tab("Tab Two")
    tw.editor.setPlainText("Tab Two Important Content")
    tw.add_note_tab("Tab Three")
    tw.editor.setPlainText("Tab Three Active")

    # Declining confirmation must keep non-empty tab 0 intact
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    tw._close_note_tab(0)
    assert tw.get_note_tab_count() == 3

    # Accepting confirmation on tab 0 while active index is 2 must keep "Tab Three Active" selected!
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    tw._close_note_tab(0)
    assert tw.get_note_tab_count() == 2
    assert tw._active_note_idx == 1
    assert tw.editor.toPlainText() == "Tab Three Active"
    win.close()


def test_text_writer_rolling_full_buffer_colors_and_scroll_keep_advancing(qapp, tmp_path, monkeypatch):
    """Pasting identical lines past 100% capacity must keep advancing colors and keep bottom visible."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest

    db_path = str(tmp_path / "tw_rolling_scroll.db")
    win = MainWindow(db_path=db_path)
    try:
        win.resize(980, 620)
        win.show()
        win.switch_app("textwriter")
        qapp.processEvents()

        tw = win.textwriter_workspace
        # Configure 2-page rolling cap (6,000 chars), Random Word Colors, End custom paste key + newline
        tw.combo_pages.setCurrentIndex(tw.combo_pages.findData(2))
        tw.combo_color_mode.setCurrentIndex(tw.combo_color_mode.findData("word"))
        tw.combo_paste_sep.setCurrentIndex(tw.combo_paste_sep.findData("newline"))
        tw.combo_paste_delay.setCurrentIndex(tw.combo_paste_delay.findData(0))

        mantra = "Om Hreem Shreem Kleem Sarvada Mantra Practice Line " * 4  # ~200 chars/line
        cb_cls = type(qapp.clipboard())
        monkeypatch.setattr(cb_cls, "text", lambda _self, *args, **kwargs: mantra)

        tw.editor.clear()
        tw.btn_map_paste_key.click()
        QTest.keyClick(tw, Qt.Key_End)
        tw.editor.setFocus()
        qapp.processEvents()

        # Hold End past 2-page capacity (60 pastes = ~12,000 chars -> ~6,000 purged!)
        for idx in range(60):
            ev = QKeyEvent(QEvent.KeyPress, Qt.Key_End, Qt.NoModifier, "", autorep=(idx > 0))
            QApplication.sendEvent(tw.editor, ev)
        qapp.processEvents()

        assert tw.total_purged_chars > 4000
        assert len(tw.editor.toPlainText()) <= tw._max_chars

        # Inspect applied syntax-highlighter foreground colors on the last 6 non-empty blocks.
        # Before the fix, every visible mantra row shared the exact same blockNumber() color sequence!
        doc = tw.editor.document()
        first_word_colors = []
        blk = doc.lastBlock()
        while blk.isValid() and len(first_word_colors) < 6:
            if blk.text().strip():
                layout = blk.layout()
                ranges = layout.formats() if layout is not None else []
                first_word_colors.append(ranges[0].format.foreground().color().name() if ranges else "")
            blk = blk.previous()

        assert len(first_word_colors) == 6
        assert len(set(first_word_colors)) >= 5, f"Expected distinct rolling word colors at 100%, got {first_word_colors}"

        # Cursor and scrollbar stay at bottom after rolling trims
        vbar = tw.editor.verticalScrollBar()
        assert vbar.maximum() > 0
        assert vbar.value() >= vbar.maximum() - 2
        assert tw.editor.textCursor().position() == max(0, doc.characterCount() - 1)
    finally:
        win.close()

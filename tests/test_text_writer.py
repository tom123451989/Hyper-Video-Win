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
    VAULT_PREFIX,
    PurgedArchiveWriter,
    compute_max_chars,
    compute_text_stats,
    compute_trim_pos,
    is_vault_locked_payload,
    seal_note_vault,
    trim_rolling_text,
    unseal_note_vault,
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


def test_pbkdf2_note_vault_seal_unseal_and_tamper_protection():
    secret_md = "# Confidential Plan\n- Secret key: `alpha-99`\n- Unicode: 🔒 नमस्ते 🚀"
    token1 = seal_note_vault(secret_md, "correct-horse-battery")
    token2 = seal_note_vault(secret_md, "correct-horse-battery")

    assert token1.startswith(VAULT_PREFIX)
    assert token2.startswith(VAULT_PREFIX)
    assert token1 != token2  # 16-byte random salt produces unique tokens
    assert "Confidential Plan" not in token1
    assert "alpha-99" not in token1
    assert is_vault_locked_payload(token1) is True
    assert is_vault_locked_payload(secret_md) is False
    assert is_vault_locked_payload("") is False

    assert unseal_note_vault(token1, "correct-horse-battery") == secret_md
    assert unseal_note_vault(token2, "correct-horse-battery") == secret_md

    # Empty plaintext roundtrip
    empty_tok = seal_note_vault("", "pw")
    assert is_vault_locked_payload(empty_tok) is True
    assert unseal_note_vault(empty_tok, "pw") == ""

    # Empty passphrase rejected
    with pytest.raises(ValueError):
        seal_note_vault(secret_md, "")

    # Wrong passphrase fails closed with explicit ValueError
    with pytest.raises(ValueError, match="Invalid passphrase or corrupted vault note"):
        unseal_note_vault(token1, "wrong-passphrase")

    # Corrupted / tampered payload fails HMAC check before decrypting
    tampered = token1[:-4] + ("AAAA" if not token1.endswith("AAAA") else "BBBB")
    with pytest.raises(ValueError, match="Invalid passphrase or corrupted vault note"):
        unseal_note_vault(tampered, "correct-horse-battery")

    with pytest.raises(ValueError, match="Invalid passphrase or corrupted vault note"):
        unseal_note_vault("NOT_VAULT:abc", "correct-horse-battery")


def test_text_writer_sync_scroll_proportional_and_persisted(qapp, tmp_path):
    db_path = str(tmp_path / "tw_sync_scroll.db")
    win = MainWindow(db_path=db_path)
    try:
        win.resize(980, 540)
        win.show()
        win.switch_app("textwriter")
        qapp.processEvents()

        tw = win.textwriter_workspace
        assert tw.btn_sync_scroll.isCheckable() is True
        assert tw.btn_sync_scroll.isChecked() is False

        # Populate enough Markdown lines so both editor and preview have scrollable ranges
        long_md = "\n\n".join(f"## Section {i}\nParagraph line {i} with enough Markdown content." for i in range(60))
        tw.combo_pages.setCurrentIndex(tw.combo_pages.findData(25))
        tw.editor.setPlainText(long_md)
        tw._update_preview()
        qapp.processEvents()

        ed_bar = tw.editor.verticalScrollBar()
        pv_bar = tw.preview.verticalScrollBar()
        assert ed_bar.maximum() > 20
        assert pv_bar.maximum() > 20

        # When unchecked, scrolling editor does not move preview
        ed_bar.setValue(0)
        pv_bar.setValue(0)
        ed_bar.setValue(ed_bar.maximum() // 2)
        qapp.processEvents()
        assert pv_bar.value() == 0

        # Enable Sync Scroll via checkable button
        tw.btn_sync_scroll.click()
        qapp.processEvents()
        assert tw.btn_sync_scroll.isChecked() is True
        assert tw._sync_scroll is True

        # Editor -> Preview proportional sync (~45%, guaranteed distinct from initial 50% step)
        qapp.processEvents()
        target_ed = max(1, int(round(ed_bar.maximum() * 0.45)))
        ed_bar.setValue(target_ed)
        qapp.processEvents()
        expected_pv = int(round((ed_bar.value() / float(ed_bar.maximum())) * pv_bar.maximum()))
        assert abs(pv_bar.value() - expected_pv) <= max(16, pv_bar.singleStep())

        # Preview -> Editor proportional sync (~80%) without feedback oscillation
        target_pv = int(round(pv_bar.maximum() * 0.8))
        pv_bar.setValue(target_pv)
        qapp.processEvents()
        expected_ed = int(round((pv_bar.value() / float(pv_bar.maximum())) * ed_bar.maximum()))
        assert abs(ed_bar.value() - expected_ed) <= max(2, ed_bar.singleStep())

        # Persistence across restarts
        tw._save_settings()
        win.close()

        win2 = MainWindow(db_path=db_path)
        win2.switch_app("textwriter")
        qapp.processEvents()
        tw2 = win2.textwriter_workspace
        assert tw2.btn_sync_scroll.isChecked() is True
        assert tw2._sync_scroll is True
        win2.close()
    finally:
        win.close()


def test_text_writer_vault_lock_unlock_ui_and_persistence(qapp, tmp_path, monkeypatch):
    import json as _json
    from PySide6.QtWidgets import QFrame, QInputDialog, QMessageBox

    db_path = str(tmp_path / "tw_vault_ui.db")
    win = MainWindow(db_path=db_path)
    try:
        win.resize(980, 620)
        win.show()
        win.switch_app("textwriter")
        qapp.processEvents()

        tw = win.textwriter_workspace
        secret_note = "# Top Secret Vault\nPrivate recovery phrase: obsidian-aurora-42"
        tw.editor.setPlainText(secret_note)
        tw.add_note_tab("Public Tab")
        tw.editor.setPlainText("Public visible text")
        tw.switch_note_tab(0)
        qapp.processEvents()

        # 1. Mismatched passphrases abort without locking
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a) or QMessageBox.Ok))
        responses = iter([("vault-pass-1", True), ("different-pass", True)])
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: next(responses)))
        tw.btn_vault_lock.click()
        qapp.processEvents()
        assert len(warnings) == 1
        assert tw._note_tabs[0].get("is_locked", False) is False
        assert tw.editor.toPlainText() == secret_note

        # 2. Matching passphrases seal note, hide plaintext on screen and disk, show QFrame#VaultOverlay
        responses2 = iter([("vault-pass-1", True), ("vault-pass-1", True)])
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: next(responses2)))
        tw.btn_vault_lock.click()
        qapp.processEvents()

        tab0 = tw._note_tabs[0]
        assert tab0["is_locked"] is True
        assert is_vault_locked_payload(tab0["content"]) is True
        assert tw.editor.toPlainText() == ""
        assert tw.editor.isHidden() is True
        overlay = tw.findChild(QFrame, "VaultOverlay")
        assert overlay is not None
        assert overlay.isHidden() is False
        assert "Unlock Note" in tw.btn_vault_unlock.text()
        assert "obsidian-aurora-42" not in tw.preview.toPlainText()

        # Rolling purge and _update_stats skip locked tab without altering ciphertext
        sealed_snapshot = tab0["content"]
        assert tw._enforce_rolling_limit() == 0
        tw._update_stats()
        assert tw._note_tabs[0]["content"] == sealed_snapshot

        # Plaintext must not be exposed on disk in SQLite settings
        raw_notes = win.db.get_setting("textwriter_notes_json", "")
        raw_draft = win.db.get_setting("textwriter_draft", "")
        assert "obsidian-aurora-42" not in raw_notes
        assert "obsidian-aurora-42" not in raw_draft
        parsed_notes = _json.loads(raw_notes)
        assert parsed_notes[0]["is_locked"] is True
        assert is_vault_locked_payload(parsed_notes[0]["content"])

        # Switching to unlocked tab shows editor, switching back to tab 0 shows VaultOverlay again
        tw.switch_note_tab(1)
        qapp.processEvents()
        assert tw.editor.isHidden() is False
        assert overlay.isHidden() is True
        assert tw.editor.toPlainText() == "Public visible text"

        tw.switch_note_tab(0)
        qapp.processEvents()
        assert tw.editor.isHidden() is True
        assert overlay.isHidden() is False
        assert tw._note_tabs[0]["content"] == sealed_snapshot

        win.close()

        # 3. Reloading MainWindow preserves locked state and VaultOverlay
        win2 = MainWindow(db_path=db_path)
        win2.resize(980, 620)
        win2.show()
        win2.switch_app("textwriter")
        qapp.processEvents()
        tw2 = win2.textwriter_workspace
        assert tw2._note_tabs[0]["is_locked"] is True
        assert tw2.editor.isHidden() is True
        assert tw2.vault_overlay.isHidden() is False
        assert tw2.editor.toPlainText() == ""

        # 4. Wrong passphrase on unlock fails closed without corrupting ciphertext
        warnings2 = []
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warnings2.append(a) or QMessageBox.Ok))
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("wrong-pw", True)))
        tw2.btn_vault_unlock.click()
        qapp.processEvents()
        assert len(warnings2) == 1
        assert tw2._note_tabs[0]["is_locked"] is True
        assert tw2._note_tabs[0]["content"] == sealed_snapshot
        assert tw2.vault_overlay.isHidden() is False

        # 5. Correct passphrase unlocks cleanly and restores plaintext
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("vault-pass-1", True)))
        tw2.btn_vault_unlock.click()
        qapp.processEvents()
        assert tw2._note_tabs[0]["is_locked"] is False
        assert tw2._note_tabs[0]["content"] == secret_note
        assert tw2.editor.isHidden() is False
        assert tw2.vault_overlay.isHidden() is True
        assert tw2.editor.toPlainText() == secret_note
        win2.close()
    finally:
        win.close()


def test_text_writer_100_page_hold_paste_speed_and_zen_mode(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest

    db_path = str(tmp_path / "tw_100pg_speed.db")
    win = MainWindow(db_path=db_path)
    try:
        win.resize(1100, 700)
        win.show()
        win.activateWindow()
        win.switch_app("textwriter")
        qapp.processEvents()

        tw = win.textwriter_workspace
        idx_100 = tw.combo_pages.findData(100)
        assert idx_100 >= 0
        tw.combo_pages.setCurrentIndex(idx_100)
        tw.combo_view.setCurrentIndex(1)  # Write Only
        idx_word = tw.combo_color_mode.findData("word")
        tw.combo_color_mode.setCurrentIndex(idx_word)  # Random Word Colors

        # Pre-fill rolling buffer to ~99.9% of 100 pages (300,000 chars)
        mantra_line = (
            "Maa om ksharaum narasimhaaya shree trailokyavijaya bagalaamukhee kavachasya "
            "bhairavaha rishi ushNik Chanda ananta ati rayo japa phalaavaapnuyaat sakala "
            "mantra sarvoccha ati siddhi sadaa sarvatra sarvadaa hum phat svahaa ||\n"
        )
        reps = 299_800 // len(mantra_line)
        tw.editor.setPlainText(mantra_line * reps)
        cur = tw.editor.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        tw.editor.setTextCursor(cur)
        qapp.processEvents()
        assert tw._max_chars == 300_000
        assert tw.editor.document().characterCount() - 1 > 290_000

        # Configure End key hold-to-paste at Full Speed (0ms throttle)
        cb_cls = type(qapp.clipboard())
        monkeypatch.setattr(cb_cls, "text", lambda _self, *a, **k: mantra_line.rstrip("\n"))
        tw.btn_map_paste_key.click()
        QTest.keyClick(tw, Qt.Key_End)
        tw.combo_paste_sep.setCurrentIndex(tw.combo_paste_sep.findData("newline"))
        tw.combo_paste_delay.setCurrentIndex(tw.combo_paste_delay.findData(0))
        tw.editor.setFocus()
        qapp.processEvents()

        # Stress test: 50 continuous full-speed auto-repeat pastes pushing past 300k boundary
        t0 = time.perf_counter()
        for i in range(50):
            QApplication.sendEvent(
                tw.editor,
                QKeyEvent(QEvent.KeyPress, Qt.Key_End, Qt.NoModifier, "", autorep=(i > 0)),
            )
        qapp.processEvents()
        elapsed = time.perf_counter() - t0
        assert elapsed < 3.0, f"100-page hold paste too slow: {elapsed:.2f}s"
        assert tw.editor.document().characterCount() - 1 <= 300_000
        assert tw.total_purged_chars > 10_000

        # Coalesced word count catch-up produces exact words match
        tw._flush_exact_word_count()
        exact_words = len(tw.editor.toPlainText().split())
        assert f"{exact_words:,}" in tw.lbl_words_stat.text()

        # Verify Zen Typewriter Mode centers scroll & persists
        assert tw.editor.centerOnScroll() is False
        tw.btn_zen_mode.setChecked(True)
        qapp.processEvents()
        assert tw.editor.centerOnScroll() is True
        assert "Zen: ON" in tw.btn_zen_mode.text()

        tw._save_settings()
    finally:
        win.close()

    win2 = MainWindow(db_path=db_path)
    try:
        win2.switch_app("textwriter")
        qapp.processEvents()
        tw2 = win2.textwriter_workspace
        assert tw2.btn_zen_mode.isChecked() is True
        assert tw2.editor.centerOnScroll() is True
        tw2.btn_zen_mode.setChecked(False)
        qapp.processEvents()
        assert tw2.editor.centerOnScroll() is False
        assert tw2.btn_zen_mode.text() == "🧘 Zen"
    finally:
        win2.close()


def test_v7_heading_outline_navigator_and_auto_snippet(qapp, tmp_path):
    import datetime as _dt
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from core.text_writer_engine import expand_snippet_trigger, extract_markdown_headings

    # 1. Pure heading extraction ignores fenced code blocks
    sample_doc = (
        "# Chapter One\n"
        "Intro paragraph.\n\n"
        "```python\n"
        "# not a markdown heading\n"
        "```\n\n"
        "## Section A\n"
        + ("Filler line for multi-page height.\n" * 120)
        + "### Subsection Deep\n"
        "Final body line.\n"
    )
    headings = extract_markdown_headings(sample_doc)
    assert [(h["level"], h["title"]) for h in headings] == [
        (1, "Chapter One"),
        (2, "Section A"),
        (3, "Subsection Deep"),
    ]
    assert headings[0]["block_index"] == 0 and headings[0]["line"] == 1
    assert headings[1]["block_index"] == 7 and headings[1]["line"] == 8
    assert headings[2]["block_index"] == 128

    # 2. Pure snippet expansion helper (;date, ;ts, ;hr, ;s1..;s9)
    fixed_now = _dt.datetime(2026, 12, 27, 9, 30, 15)
    assert expand_snippet_trigger("Log ;date ", now=fixed_now) == (6, "2026-12-27 ")
    assert expand_snippet_trigger(";ts ", now=fixed_now) == (4, "2026-12-27 09:30:15 ")
    assert expand_snippet_trigger(";hr ", now=fixed_now) == (4, "\n---\n")
    assert expand_snippet_trigger("Note ;s1 ", pinned_snippets=["Om Namah Shivaya"], now=fixed_now) == (
        4,
        "Om Namah Shivaya ",
    )
    assert expand_snippet_trigger("plain word ", pinned_snippets=["Om"], now=fixed_now) is None

    # 3. GUI Outline Navigator + live auto-snippet + Linked Practice HUD in offscreen MainWindow
    db_path = str(tmp_path / "tw_v7_outline.db")
    win = MainWindow(db_path=db_path)
    try:
        win.resize(1120, 680)
        win.show()
        win.switch_app("textwriter")
        qapp.processEvents()

        tw = win.textwriter_workspace
        tw.combo_pages.setCurrentIndex(tw.combo_pages.findData(25))
        tw.editor.setPlainText(sample_doc)
        qapp.processEvents()

        # Open collapsible Outline Navigator (Ctrl+Shift+O / button)
        assert tw.outline_panel.isVisible() is False
        tw.btn_outline.click()
        qapp.processEvents()
        assert tw.outline_panel.isVisible() is True
        assert tw.outline_list.count() == 3
        assert "Section A" in tw.outline_list.item(1).text()

        # Clicking item 2 jumps editor cursor to target block_index
        target_item = tw.outline_list.item(2)
        tw.outline_list.itemClicked.emit(target_item)
        qapp.processEvents()
        assert tw.editor.textCursor().blockNumber() == headings[2]["block_index"]

        # Pinned snippet + live typing `;date ` & `;s1 ` inside unlocked editor
        tw.add_pinned_snippet("Om Shanti")
        tw.editor.clear()
        tw.editor.setFocus()
        qapp.processEvents()
        QTest.keyClicks(tw.editor, ";date ")
        qapp.processEvents()
        today_iso = _dt.date.today().isoformat()
        assert tw.editor.toPlainText().startswith(today_iso + " ")

        QTest.keyClicks(tw.editor, ";s1 ")
        qapp.processEvents()
        assert "Om Shanti " in tw.editor.toPlainText()

        # Linked Practice HUD increments Mantra count cleanly & stays synced
        assert hasattr(tw, "lbl_practice_hud")
        tw.btn_hud_mantra_plus.click()
        qapp.processEvents()
        assert "1" in tw.lbl_practice_hud.text()

        # Locked vault disables outline cleanly
        assert tw.lock_active_note("pw-v7") is True
        qapp.processEvents()
        assert tw.outline_list.count() == 0
        assert tw.outline_list.isEnabled() is False
    finally:
        win.close()


def test_text_writer_copy_last_and_auto_paste(qapp, tmp_path, monkeypatch):
    from core.database import JobDatabase
    from gui.tab_text_writer import TextWriterWorkspace

    clip_box = {"text": ""}

    class _FakeClip:
        def __init__(self) -> None:
            self._cb_list: list = []

        def text(self, *_a, **_k) -> str:
            return clip_box["text"]

        def setText(self, val: str, *_a, **_k) -> None:
            clip_box["text"] = str(val or "")

    fake_clip = _FakeClip()
    monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: fake_clip))

    db_path = str(tmp_path / "tw_copy_last_autopaste.db")
    db1 = JobDatabase(db_path)
    tw1 = TextWriterWorkspace(db=db1)
    try:
        tw1.resize(1100, 720)
        tw1.show()
        qapp.processEvents()

        # Initially empty
        assert hasattr(tw1, "btn_copy_last")
        assert hasattr(tw1, "btn_auto_paste")
        assert tw1.btn_auto_paste.isCheckable() is True
        assert tw1.btn_copy_last.isEnabled() is False

        # User pastes mantra text while clipboard has content -> persisted cleanly in SQLite
        mantra = "Om Namo Bhagavate Vasudevaya"
        clip_box["text"] = mantra
        tw1.editor.clear()
        tw1.combo_paste_sep.setCurrentIndex(tw1.combo_paste_sep.findData("space"))
        tw1.combo_paste_delay.setCurrentIndex(tw1.combo_paste_delay.findData(0))  # Speed: Full
        assert tw1._paste_clipboard_fast(is_repeat=False) is True
        assert db1.get_setting("textwriter_last_copied_text") == mantra
        assert tw1.btn_copy_last.isEnabled() is True

        # Clicking Copy All copies full buffer WITHOUT overwriting last copied snippet
        tw1.editor.setPlainText("Full document body line 1\nLine 2")
        tw1._copy_all()
        assert db1.get_setting("textwriter_last_copied_text") == mantra
    finally:
        tw1.dispose_workspace()
        db1.close()

    # Simulate PC reboot / fresh session with empty system clipboard -> Copy Last restores snippet!
    clip_box["text"] = ""
    db2 = JobDatabase(db_path)
    tw2 = TextWriterWorkspace(db=db2)
    try:
        tw2.resize(1100, 720)
        tw2.show()
        qapp.processEvents()

        assert tw2.btn_copy_last.isEnabled() is True
        tw2.btn_copy_last.click()
        qapp.processEvents()
        assert clip_box["text"] == "Om Namo Bhagavate Vasudevaya"

        # Toggle Auto Paste ON -> pastes continuously at Full Speed until toggled OFF
        tw2.editor.clear()
        tw2.combo_paste_sep.setCurrentIndex(tw2.combo_paste_sep.findData("space"))
        tw2.combo_paste_delay.setCurrentIndex(tw2.combo_paste_delay.findData(0))
        tw2.btn_auto_paste.click()
        qapp.processEvents()
        assert tw2.btn_auto_paste.isChecked() is True
        assert tw2._auto_paste_timer.isActive() is True

        deadline = time.monotonic() + 1.5
        while tw2.editor.toPlainText().count("Om Namo Bhagavate Vasudevaya") < 5 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.01)

        count_before_stop = tw2.editor.toPlainText().count("Om Namo Bhagavate Vasudevaya")
        assert count_before_stop >= 5

        # Click Auto Paste again -> stops immediately and stays stopped
        tw2.btn_auto_paste.click()
        qapp.processEvents()
        assert tw2.btn_auto_paste.isChecked() is False
        assert tw2._auto_paste_timer.isActive() is False
        count_at_stop = tw2.editor.toPlainText().count("Om Namo Bhagavate Vasudevaya")
        time.sleep(0.05)
        qapp.processEvents()
        assert tw2.editor.toPlainText().count("Om Namo Bhagavate Vasudevaya") == count_at_stop

        # Empty clipboard + Auto Paste refusal cleanly unchecks without starting timer
        clip_box["text"] = ""
        tw2.btn_auto_paste.click()
        qapp.processEvents()
        assert tw2.btn_auto_paste.isChecked() is False
        assert tw2._auto_paste_timer.isActive() is False
    finally:
        tw2.dispose_workspace()
        db2.close()

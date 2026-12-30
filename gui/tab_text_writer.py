"""Text Writer — Modern Markdown Notebook Workspace with Freeze-Proof Rolling 2-3 Page Buffer.
Automatically purges oldest text from the start when new text exceeds the configured 2-3 page
window, preventing editor lag or system freezes while supporting live Markdown highlighting,
split preview, inline find/replace, export, and optional asynchronous purge archiving.
"""

from __future__ import annotations
import difflib
import json
import os
import re
import time
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QTextBrowser, QSplitter, QFrame, QComboBox,
    QSpinBox, QCheckBox, QLineEdit, QFileDialog, QMessageBox,
    QProgressBar, QApplication, QTabBar,
    QInputDialog, QDialog, QListWidget, QListWidgetItem
)
from PySide6.QtCore import Qt, Signal, SIGNAL, QTimer, QEvent, QObject
from PySide6.QtGui import (
    QFont, QColor, QTextCharFormat, QSyntaxHighlighter,
    QTextCursor, QKeySequence, QShortcut
)

from core.database import JobDatabase
from core.text_writer_engine import (
    DEFAULT_CHARS_PER_PAGE,
    DEFAULT_PAGES,
    PAGE_LIMIT_OPTIONS,
    PurgedArchiveWriter,
    compute_max_chars,
    compute_text_stats,
    compute_trim_pos,
    compute_trim_pos_from_head,
    expand_snippet_trigger,
    extract_markdown_headings,
    is_vault_locked_payload,
    new_color_seed,
    pick_random_color,
    seal_note_vault,
    unseal_note_vault,
    _splitmix64,
)
from gui.components import get_current_theme
from gui.theme import is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets


DEFAULT_WELCOME_NOTE = """# Welcome to Text Writer

A fast, **freeze-proof rolling Markdown notebook** built into Hyper Set Tools.

## Why a Rolling 2–3 Page Buffer?
- Holds up to **2–3 pages** (~6,000–9,000 characters) in the active notebook.
- As soon as you type or paste past the limit, **older text at the top is automatically purged** so the editor stays instant and lightweight.
- Enable **Auto-Archive Purged Text** above if you want purged sections saved to a `.md` log file in the background.

## Modern Markdown Features
- Use the toolbar for **Headings** (`#`), **Bold** (`**text**`), *Italic* (`*text*`), ~~Strikethrough~~, `Inline Code`, Blockquotes, Checklists, Tables, and Links.
- Switch between **Split View**, **Write Only**, and **Preview Only** anytime.

> **Tip:** Press `Ctrl+F` to search inside your active rolling note.
"""


class MarkdownHighlighter(QSyntaxHighlighter):
    """Lightweight regex-based Markdown syntax highlighter with pooled Golden-Angle random line/word colors."""

    _POOL_SIZE = 1024

    def __init__(self, document, theme: str = "dark"):
        super().__init__(document)
        self.theme = theme.lower()
        self.color_mode = "standard"  # 'standard', 'line', or 'word'
        self.color_seed = 1337
        self.line_offset = 0
        self.inline_word_offset = 0
        self._word_re = re.compile(r"\S+")
        self._pool_key: Optional[Tuple[int, bool]] = None
        self._fmt_pool: List[QTextCharFormat] = []
        self._build_rules()
        self._ensure_color_pool()

    def _ensure_color_pool(self) -> None:
        is_light = self.theme in ("light", "neumorphism", "neumorphic", "soft")
        key = (self.color_seed, is_light)
        if self._pool_key == key and len(self._fmt_pool) == self._POOL_SIZE:
            return
        pool: List[QTextCharFormat] = []
        for idx in range(self._POOL_SIZE):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(pick_random_color(idx, self.color_seed, self.theme)))
            pool.append(fmt)
        self._fmt_pool = pool
        self._pool_key = key

    def set_line_offset(self, line_offset: int, inline_word_offset: int = 0) -> None:
        """Advance rolling line/word color index without rehighlighting existing lines."""
        self.line_offset = max(0, int(line_offset))
        self.inline_word_offset = max(0, int(inline_word_offset))

    def set_theme(self, theme: str) -> None:
        self.theme = theme.lower()
        self._build_rules()
        self._ensure_color_pool()
        self.rehighlight()

    def set_color_mode(self, mode: str, seed: Optional[int] = None) -> None:
        self.color_mode = (mode or "standard").lower()
        if seed is not None:
            self.color_seed = int(seed)
        self._ensure_color_pool()
        self.rehighlight()

    def _build_rules(self) -> None:
        is_dark = is_dark_theme(self.theme)

        self.rules: List[Tuple[re.Pattern, QTextCharFormat, str]] = []

        # Headings (# .. ######)
        h_fmt = QTextCharFormat()
        h_fmt.setForeground(QColor("#56B6FF" if is_dark else "#005A9E"))
        h_fmt.setFontWeight(QFont.Bold)
        self.rules.append((re.compile(r"^#{1,6}\s+.*$"), h_fmt, "#"))

        # Bold (**text** or __text__)
        b_fmt = QTextCharFormat()
        b_fmt.setFontWeight(QFont.Bold)
        b_fmt.setForeground(QColor("#F3F3F3" if is_dark else "#111111"))
        self.rules.append((re.compile(r"(\*\*|__)(?=\S)(.+?[*_]*)(?<=\S)\1"), b_fmt, "*_"))

        # Italic (*text* or _text_)
        i_fmt = QTextCharFormat()
        i_fmt.setFontItalic(True)
        i_fmt.setForeground(QColor("#D7BA7D" if is_dark else "#795E26"))
        self.rules.append((re.compile(r"(?<!\*)\*(?!\*)([^*\n]+)\*(?!\*)"), i_fmt, "*"))

        # Strikethrough (~~text~~)
        s_fmt = QTextCharFormat()
        s_fmt.setFontStrikeOut(True)
        s_fmt.setForeground(QColor("#999999" if is_dark else "#666666"))
        self.rules.append((re.compile(r"~~[^~\n]+~~"), s_fmt, "~"))

        # Inline code (`code`)
        c_fmt = QTextCharFormat()
        c_fmt.setForeground(QColor("#CE9178" if is_dark else "#A31515"))
        c_fmt.setBackground(QColor("#2D2D30" if is_dark else "#ECECEE"))
        self.rules.append((re.compile(r"`[^`\n]+`"), c_fmt, "`"))

        # Blockquote (> ...)
        q_fmt = QTextCharFormat()
        q_fmt.setForeground(QColor("#6A9955" if is_dark else "#008000"))
        q_fmt.setFontItalic(True)
        self.rules.append((re.compile(r"^\s*>.*$"), q_fmt, ">"))

        # Lists & Task Checkboxes (-, *, +, 1., - [ ], - [x])
        l_fmt = QTextCharFormat()
        l_fmt.setForeground(QColor("#4EC9B0" if is_dark else "#0078D4"))
        l_fmt.setFontWeight(QFont.Bold)
        self.rules.append((re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(?:\[[ xX]\]\s+)?"), l_fmt, "-*+."))

        # Links [label](url)
        link_fmt = QTextCharFormat()
        link_fmt.setForeground(QColor("#4FC1FF" if is_dark else "#0066CC"))
        link_fmt.setFontUnderline(True)
        self.rules.append((re.compile(r"\[[^\]]+\]\([^)]+\)"), link_fmt, "["))

        # Horizontal rule
        hr_fmt = QTextCharFormat()
        hr_fmt.setForeground(QColor("#666666" if is_dark else "#999999"))
        hr_fmt.setFontWeight(QFont.Bold)
        self.rules.append((re.compile(r"^\s*(?:---|\*\*\*|___)\s*$"), hr_fmt, "-*_"))

        # Code fence format (```)
        self.fence_fmt = QTextCharFormat()
        self.fence_fmt.setForeground(QColor("#9CDCFE" if is_dark else "#0451A5"))
        self.fence_fmt.setBackground(QColor("#252528" if is_dark else "#F3F3F5"))

    def highlightBlock(self, text: str) -> None:
        prev_state = self.previousBlockState()
        in_code = (prev_state == 1)

        if text.startswith("```") or (len(text) > 3 and text.lstrip().startswith("```")):
            self.setFormat(0, len(text), self.fence_fmt)
            self.setCurrentBlockState(0 if in_code else 1)
            return

        if in_code:
            self.setFormat(0, len(text), self.fence_fmt)
            self.setCurrentBlockState(1)
            return

        self.setCurrentBlockState(0)
        matched_any = False
        # Fast pre-check avoids scanning all 9 Markdown regexes on plain/mantra lines
        if text and ("#" in text or "*" in text or "_" in text or "~" in text or "`" in text or ">" in text or "[" in text or "-" in text or "+" in text or "." in text):
            for pattern, fmt, triggers in self.rules:
                if any(ch in text for ch in triggers):
                    for m in pattern.finditer(text):
                        matched_any = True
                        self.setFormat(m.start(), m.end() - m.start(), fmt)

        # Apply pooled Golden-Angle random line or word colors with zero per-word QColor/QTextCharFormat allocations
        if self.color_mode == "line" and text:
            blk_idx = self.line_offset + self.currentBlock().blockNumber()
            slot = _splitmix64(((blk_idx + 1) * 0xD6E8FEB86659FD93) ^ (self.color_seed * 0xA5A3564E27F8865B)) & 1023
            pool_fmt = self._fmt_pool[slot]
            if not matched_any:
                self.setFormat(0, len(text), pool_fmt)
            else:
                qcol = pool_fmt.foreground()
                for i in range(len(text)):
                    fmt = self.format(i)
                    fmt.setForeground(qcol)
                    self.setFormat(i, 1, fmt)
        elif self.color_mode == "word" and text:
            raw_blk = self.currentBlock().blockNumber()
            blk_idx = self.line_offset + raw_blk
            word_base = self.inline_word_offset if raw_blk == 0 else 0
            pool = self._fmt_pool
            seed_mix = self.color_seed * 0xA5A3564E27F8865B
            base_idx = blk_idx * 1_000_003 + word_base
            if not matched_any:
                for w_idx, m in enumerate(self._word_re.finditer(text)):
                    slot = _splitmix64(((base_idx + w_idx + 1) * 0xD6E8FEB86659FD93) ^ seed_mix) & 1023
                    self.setFormat(m.start(), m.end() - m.start(), pool[slot])
            else:
                for w_idx, m in enumerate(self._word_re.finditer(text)):
                    slot = _splitmix64(((base_idx + w_idx + 1) * 0xD6E8FEB86659FD93) ^ seed_mix) & 1023
                    qcol = pool[slot].foreground()
                    for i in range(m.start(), m.end()):
                        fmt = self.format(i)
                        fmt.setForeground(qcol)
                        self.setFormat(i, 1, fmt)


class TextWriterWorkspace(QWidget):
    """Rolling Page Markdown Notebook Workspace for Hyper Set Tools."""
    switch_home_requested = Signal()
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    mantra_quick_increment_requested = Signal()
    loop100_toggle_requested = Signal()

    def __init__(self, db: Optional[JobDatabase] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.archive_writer = PurgedArchiveWriter()

        self._pages_limit: int = DEFAULT_PAGES
        self._chars_per_page: int = DEFAULT_CHARS_PER_PAGE
        self._max_chars: int = compute_max_chars(self._pages_limit, self._chars_per_page)
        self._color_mode: str = "standard"
        self._color_seed: int = new_color_seed()
        self._is_trimming: bool = False
        self._initialized: bool = False
        self.total_purged_chars: int = 0
        self._purged_lines_offset: int = 0
        self._inline_word_offset: int = 0
        self.current_file_path: str = ""
        self._custom_paste_key_code: Optional[int] = None
        self._custom_paste_key_label: str = ""
        self._capturing_paste_key: bool = False
        self._last_hold_paste_ts: float = 0.0
        self._last_copied_text: str = ""
        self._ignore_clipboard_capture: bool = False
        self._clipboard_connected: bool = False

        self._note_tabs: List[Dict[str, Any]] = []
        self._active_note_idx: int = 0
        self._pinned_snippets: List[str] = []
        self._sync_scroll: bool = False
        self._scroll_syncing: bool = False

        # Debounce timers keep typing silky-smooth with zero UI stalls
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self._update_preview)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(900)
        self._save_timer.timeout.connect(self._save_draft_only)

        self._word_count_timer = QTimer(self)
        self._word_count_timer.setSingleShot(True)
        self._word_count_timer.setInterval(120)
        self._word_count_timer.timeout.connect(self._flush_exact_word_count)
        self._cached_word_count: int = 0

        self._outline_timer = QTimer(self)
        self._outline_timer.setSingleShot(True)
        self._outline_timer.setInterval(250)
        self._outline_timer.timeout.connect(self._refresh_outline_navigator)

        self._auto_paste_timer = QTimer(self)
        self._auto_paste_timer.setSingleShot(False)
        self._auto_paste_timer.setTimerType(Qt.PreciseTimer)
        self._auto_paste_timer.timeout.connect(self._on_auto_paste_tick)

        self._build_ui()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._load_saved_settings()
        cb = QApplication.clipboard()
        if cb is not None and hasattr(cb, "dataChanged"):
            try:
                cb.dataChanged.connect(self._on_clipboard_data_changed)
                self._clipboard_connected = True
            except Exception:
                self._clipboard_connected = False
        self._initialized = True
        self._enforce_rolling_limit()
        self._update_stats()
        self._update_preview()
        self.refresh_practice_hud()

    # ------------------------------------------------------------------
    # Custom Paste Key Mapping (Full-Speed Continuous Hold Support)
    # ------------------------------------------------------------------
    @staticmethod
    def _format_qt_key_label(key_code: int, event_text: str = "") -> str:
        if key_code in (Qt.Key_Return, Qt.Key_Enter):
            return "Enter"
        if key_code == Qt.Key_Space:
            return "Space"
        if key_code == Qt.Key_Tab:
            return "Tab"
        if key_code == Qt.Key_Backspace:
            return "Backspace"
        seq = QKeySequence(key_code).toString(QKeySequence.NativeText).strip()
        if seq:
            return seq
        cleaned = (event_text or "").strip().upper()
        return cleaned if cleaned else f"Key {key_code}"

    def _stop_capture_paste_key(self) -> None:
        self._capturing_paste_key = False
        if hasattr(self, "btn_map_paste_key"):
            self.btn_map_paste_key.setText("🎯 Map Key")
            self.btn_map_paste_key.setObjectName("")
            self.btn_map_paste_key.style().unpolish(self.btn_map_paste_key)
            self.btn_map_paste_key.style().polish(self.btn_map_paste_key)

    def _start_capture_paste_key(self) -> None:
        if self._capturing_paste_key:
            self._stop_capture_paste_key()
            return
        self._capturing_paste_key = True
        self.btn_map_paste_key.setText("Press Key... (Esc)")
        self.btn_map_paste_key.setObjectName("PrimaryBtn")
        self.btn_map_paste_key.style().unpolish(self.btn_map_paste_key)
        self.btn_map_paste_key.style().polish(self.btn_map_paste_key)
        self.setFocus()
        self.lbl_status.setText("Press any keyboard key to map as full-speed Paste shortcut (Esc cancels).")

    def _clear_custom_paste_key(self) -> None:
        self._stop_capture_paste_key()
        self._custom_paste_key_code = None
        self._custom_paste_key_label = ""
        self._refresh_custom_paste_ui()
        self._save_settings()
        self.lbl_status.setText("Custom paste key cleared.")

    def _refresh_custom_paste_ui(self) -> None:
        if self._custom_paste_key_code is not None and self._custom_paste_key_label:
            self.lbl_custom_paste_key.setText(f"{self._custom_paste_key_label} (Hold = Fast)")
            self.btn_clear_paste_key.setEnabled(True)
        else:
            self.lbl_custom_paste_key.setText("None")
            self.btn_clear_paste_key.setEnabled(False)

    def _is_paste_key_match(self, key_code: int) -> bool:
        kc = self._custom_paste_key_code
        if kc is None:
            return False
        if key_code == kc:
            return True
        if kc in (int(Qt.Key_Return), int(Qt.Key_Enter)) and key_code in (int(Qt.Key_Return), int(Qt.Key_Enter)):
            return True
        return False

    def _formatted_paste_suffix(self) -> str:
        sep_key = (self.combo_paste_sep.currentData() if hasattr(self, "combo_paste_sep") else "none") or "none"
        if sep_key == "newline":
            return "\n"
        if sep_key == "double_newline":
            return "\n\n"
        if sep_key == "space":
            return " "
        if sep_key == "tab":
            return "\t"
        if sep_key == "timestamp":
            return f" [{datetime.now().strftime('%H:%M:%S')}]\n"
        return ""

    def _refresh_copy_last_ui(self) -> None:
        if not hasattr(self, "btn_copy_last"):
            return
        has_saved = bool(self._last_copied_text)
        self.btn_copy_last.setEnabled(has_saved)
        if has_saved:
            preview = self._last_copied_text.replace("\n", " ").strip()[:50]
            ellipsis = "..." if len(self._last_copied_text) > 50 else ""
            self.btn_copy_last.setToolTip(
                f"Copy your last saved text ({len(self._last_copied_text):,} chars) back to clipboard: \"{preview}{ellipsis}\""
            )
        else:
            self.btn_copy_last.setToolTip(
                "No copied/pasted text saved yet — copies or pastes are remembered across PC restarts."
            )

    def _record_last_copied_text(self, text: str) -> None:
        raw = str(text or "")
        if not raw or self._ignore_clipboard_capture:
            return
        if self._is_active_tab_locked() or is_vault_locked_payload(raw):
            return
        if len(raw) > 100_000:
            raw = raw[:100_000]
        if raw == self._last_copied_text:
            return
        self._last_copied_text = raw
        self._refresh_copy_last_ui()
        if self.db and getattr(self, "_initialized", False):
            self.db.set_setting("textwriter_last_copied_text", self._last_copied_text)
            self.db.flush_pending_settings()

    def _on_clipboard_data_changed(self) -> None:
        if self._ignore_clipboard_capture:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            self._record_last_copied_text(cb.text())

    def _copy_last_used_text(self) -> None:
        if not self._last_copied_text:
            self.lbl_status.setText("No previously saved copied text yet.")
            return
        cb = QApplication.clipboard()
        if cb is None:
            return
        self._ignore_clipboard_capture = True
        try:
            cb.setText(self._last_copied_text)
        finally:
            self._ignore_clipboard_capture = False
        if not self._is_active_tab_locked():
            self.editor.setFocus()
        self.lbl_status.setText(
            f"Copied last saved text ({len(self._last_copied_text):,} chars) to clipboard — ready to paste."
        )

    def _set_auto_paste_btn_style(self, active: bool) -> None:
        if not hasattr(self, "btn_auto_paste"):
            return
        self.btn_auto_paste.blockSignals(True)
        self.btn_auto_paste.setChecked(bool(active))
        self.btn_auto_paste.blockSignals(False)
        self.btn_auto_paste.setText("⏹ Stop Auto Paste" if active else "⚡ Auto Paste")
        self.btn_auto_paste.setObjectName("PrimaryBtn" if active else "")
        self.btn_auto_paste.style().unpolish(self.btn_auto_paste)
        self.btn_auto_paste.style().polish(self.btn_auto_paste)

    def _stop_auto_paste(self, status_msg: Optional[str] = None) -> None:
        was_active = self._auto_paste_timer.isActive()
        self._auto_paste_timer.stop()
        self._set_auto_paste_btn_style(False)
        if status_msg and hasattr(self, "lbl_status"):
            self.lbl_status.setText(status_msg)
        elif was_active and hasattr(self, "lbl_status"):
            self.lbl_status.setText("Auto Paste stopped.")

    def _on_paste_delay_changed(self) -> None:
        if self._auto_paste_timer.isActive() and hasattr(self, "combo_paste_delay"):
            delay_ms = int(self.combo_paste_delay.currentData() or 0)
            self._auto_paste_timer.setInterval(max(1, delay_ms))
        self._save_settings()

    def _on_auto_paste_toggled(self, checked: bool) -> None:
        if not checked:
            self._stop_auto_paste("Auto Paste stopped.")
            return
        if self._is_active_tab_locked():
            self._stop_auto_paste("Unlock the note vault before auto-pasting.")
            return
        cb = QApplication.clipboard()
        clip_txt = cb.text() if cb is not None else ""
        if not clip_txt:
            self._stop_auto_paste("Clipboard is empty — copy text or click '📋 Copy Last' first.")
            return
        self._set_auto_paste_btn_style(True)
        self.editor.setFocus()
        self._paste_clipboard_fast(is_repeat=False)
        delay_ms = int(self.combo_paste_delay.currentData() or 0) if hasattr(self, "combo_paste_delay") else 0
        self._auto_paste_timer.start(max(1, delay_ms))
        speed_desc = "full speed" if delay_ms == 0 else f"every {delay_ms}ms"
        self.lbl_status.setText(
            f"⚡ Auto Paste active ({speed_desc}) — click '⏹ Stop Auto Paste' or press Esc to stop."
        )

    def _on_auto_paste_tick(self) -> None:
        if not self.isVisible() or self._is_active_tab_locked() or QApplication.activeModalWidget() is not None:
            self._stop_auto_paste()
            return
        if not self._paste_clipboard_fast(is_repeat=True):
            self._stop_auto_paste("Auto Paste stopped — clipboard is empty.")

    def _paste_clipboard_fast(self, is_repeat: bool = False) -> bool:
        """Insert clipboard text at cursor immediately at full speed (supports continuous key-hold)."""
        if self._is_active_tab_locked():
            return False
        clip = QApplication.clipboard()
        clip_text = clip.text() if clip is not None else ""
        if not clip_text:
            return False
        if not is_repeat:
            self._record_last_copied_text(clip_text)
        payload = clip_text + self._formatted_paste_suffix()
        doc = self.editor.document()
        doc_len = max(0, doc.characterCount() - 1)
        disable_undo = bool(is_repeat and doc_len >= 50_000)
        was_undo = doc.isUndoRedoEnabled()
        if disable_undo and was_undo:
            doc.setUndoRedoEnabled(False)
        try:
            cur = self.editor.textCursor()
            cur.insertText(payload)
            self.editor.setTextCursor(cur)
            self.editor.ensureCursorVisible()
        finally:
            if disable_undo and was_undo:
                doc.setUndoRedoEnabled(True)
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self.isVisible():
            if self._capturing_paste_key:
                self._stop_capture_paste_key()
            return False

        win = self.window()
        if isinstance(watched, QWidget) and win is not None:
            if watched is not win and not win.isAncestorOf(watched):
                return False

        if QApplication.activeModalWidget() is not None:
            return False

        if self._capturing_paste_key:
            if event.type() == QEvent.ShortcutOverride:
                event.accept()
                return True
            if event.type() == QEvent.KeyPress:
                k = int(event.key())
                if k in (
                    int(Qt.Key_Shift),
                    int(Qt.Key_Control),
                    int(Qt.Key_Alt),
                    int(Qt.Key_AltGr),
                    int(Qt.Key_Meta),
                    int(Qt.Key_unknown),
                ):
                    return True
                if k == int(Qt.Key_Escape):
                    self._stop_capture_paste_key()
                    self.lbl_status.setText("Custom paste key mapping cancelled.")
                    return True
                label = self._format_qt_key_label(k, event.text())
                self._custom_paste_key_code = k
                self._custom_paste_key_label = label
                self._stop_capture_paste_key()
                self._refresh_custom_paste_ui()
                self._save_settings()
                self.editor.setFocus()
                self.lbl_status.setText(f"Mapped '{label}' to full-speed Paste inside editor (hold to repeat).")
                return True

        # Stop Auto Paste cleanly on Esc anywhere inside the workspace
        if (
            self._auto_paste_timer.isActive()
            and event.type() == QEvent.KeyPress
            and int(event.key()) == int(Qt.Key_Escape)
        ):
            self._stop_auto_paste("Auto Paste stopped (Esc).")
            event.accept()
            return True

        # Capture standard Ctrl+V paste into last-copied persistence before letting Qt paste
        if (
            event.type() == QEvent.KeyPress
            and not event.isAutoRepeat()
            and QApplication.focusWidget() is self.editor
            and event.matches(QKeySequence.Paste)
        ):
            cb = QApplication.clipboard()
            if cb is not None:
                self._record_last_copied_text(cb.text())

        # Continuous Paste: explicitly allow both initial KeyPress AND KeyPress auto-repeat!
        if self._custom_paste_key_code is not None and event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            mods = event.modifiers()
            if mods & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
                return False
            fw = QApplication.focusWidget()
            if fw is not self.editor:
                return False
            k = int(event.key())
            if self._is_paste_key_match(k):
                if event.type() == QEvent.ShortcutOverride:
                    event.accept()
                    return False
                delay_ms = int(self.combo_paste_delay.currentData() or 0) if hasattr(self, "combo_paste_delay") else 0
                now_mono = time.monotonic()
                if event.isAutoRepeat() and delay_ms > 0:
                    if (now_mono - self._last_hold_paste_ts) * 1000.0 < delay_ms:
                        event.accept()
                        return True
                self._last_hold_paste_ts = now_mono
                self._paste_clipboard_fast(is_repeat=event.isAutoRepeat())
                event.accept()
                return True

        # Auto-Expanding ;snippet Triggers on single Spacebar inside unlocked editor
        if (
            event.type() == QEvent.KeyPress
            and not event.isAutoRepeat()
            and int(event.key()) == int(Qt.Key_Space)
            and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
            and QApplication.focusWidget() is self.editor
        ):
            if self._try_expand_snippet_on_space():
                event.accept()
                return True

        return False

    def _try_expand_snippet_on_space(self) -> bool:
        """Expand ;date, ;ts, ;hr, or ;s1..;s9 when Spacebar is pressed after trigger token."""
        if self._is_trimming or self._is_active_tab_locked():
            return False
        cur = self.editor.textCursor()
        if cur.hasSelection():
            return False
        before_in_block = cur.block().text()[:cur.positionInBlock()]
        res = expand_snippet_trigger(before_in_block + " ", pinned_snippets=self._pinned_snippets)
        if res is None:
            return False
        replace_len, replacement = res
        chars_to_delete = max(0, replace_len - 1)
        if chars_to_delete <= 0 or chars_to_delete > cur.positionInBlock():
            return False
        cur.beginEditBlock()
        cur.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, chars_to_delete)
        cur.insertText(replacement)
        cur.endEditBlock()
        self.editor.setTextCursor(cur)
        self.editor.ensureCursorVisible()
        return True

    def hideEvent(self, event) -> None:
        if self._capturing_paste_key:
            self._stop_capture_paste_key()
        if self._auto_paste_timer.isActive():
            self._stop_auto_paste("Auto Paste stopped (switched workspace).")
        super().hideEvent(event)

    def _build_ui(self) -> None:
        m_layout = QVBoxLayout(self)
        m_layout.setContentsMargins(14, 10, 14, 10)
        m_layout.setSpacing(8)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=self.switch_home_requested.emit,
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        # Top Controls Strip: File Actions, Max Pages, View Mode, Text Color Mode, Font Size, Auto-Archive
        ctrl_frame = QFrame()
        ctrl_frame.setObjectName("Card")
        ctrl_col = QVBoxLayout(ctrl_frame)
        ctrl_col.setContentsMargins(12, 8, 12, 8)
        ctrl_col.setSpacing(6)

        file_row = QHBoxLayout()
        file_row.setSpacing(6)

        lbl_hdr = QLabel("✍️ Markdown Notebook")
        lbl_hdr.setStyleSheet("font-size: 15px; font-weight: 700; background: transparent; border: none;")
        file_row.addWidget(lbl_hdr)

        # Linked Practice HUD Pill
        self.practice_hud_pill = QFrame()
        self.practice_hud_pill.setObjectName("NestedOptionsFrame")
        hud_l = QHBoxLayout(self.practice_hud_pill)
        hud_l.setContentsMargins(8, 2, 8, 2)
        hud_l.setSpacing(6)
        self.lbl_practice_hud = QLabel("📿 Sankalp: 0")
        self.lbl_practice_hud.setStyleSheet("font-size: 11px; font-weight: 700;")
        hud_l.addWidget(self.lbl_practice_hud)
        self.btn_hud_mantra_plus = QPushButton("+1 Jaap")
        self.btn_hud_mantra_plus.setFocusPolicy(Qt.NoFocus)
        self.btn_hud_mantra_plus.setCursor(Qt.PointingHandCursor)
        self.btn_hud_mantra_plus.setStyleSheet("padding: 2px 8px; font-size: 11px; font-weight: 700;")
        self.btn_hud_mantra_plus.setToolTip("Quick-increment active Mantra Jaap (+1) without leaving Text Writer")
        self.btn_hud_mantra_plus.clicked.connect(self._on_hud_mantra_plus)
        hud_l.addWidget(self.btn_hud_mantra_plus)
        self.btn_hud_loop_toggle = QPushButton("▶ Loop100")
        self.btn_hud_loop_toggle.setFocusPolicy(Qt.NoFocus)
        self.btn_hud_loop_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_hud_loop_toggle.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_hud_loop_toggle.setToolTip("Toggle Loop100 audio play/pause")
        self.btn_hud_loop_toggle.clicked.connect(self._on_hud_loop_toggle)
        hud_l.addWidget(self.btn_hud_loop_toggle)
        file_row.addWidget(self.practice_hud_pill)

        file_row.addStretch()

        self.btn_new_note = QPushButton("📄 New")
        self.btn_new_note.setFocusPolicy(Qt.NoFocus)
        self.btn_new_note.setCursor(Qt.PointingHandCursor)
        self.btn_new_note.setToolTip("Start a fresh blank Markdown note")
        self.btn_new_note.clicked.connect(self._new_note)
        file_row.addWidget(self.btn_new_note)

        self.btn_open_md = QPushButton("📂 Open...")
        self.btn_open_md.setFocusPolicy(Qt.NoFocus)
        self.btn_open_md.setCursor(Qt.PointingHandCursor)
        self.btn_open_md.setToolTip("Open .md or .txt file")
        self.btn_open_md.clicked.connect(self._open_file)
        file_row.addWidget(self.btn_open_md)

        self.btn_save_md = QPushButton("💾 Save As...")
        self.btn_save_md.setFocusPolicy(Qt.NoFocus)
        self.btn_save_md.setCursor(Qt.PointingHandCursor)
        self.btn_save_md.setToolTip("Save active note as .md or .txt")
        self.btn_save_md.clicked.connect(self._save_markdown_as)
        file_row.addWidget(self.btn_save_md)

        self.btn_export_html = QPushButton("🌐 HTML")
        self.btn_export_html.setFocusPolicy(Qt.NoFocus)
        self.btn_export_html.setCursor(Qt.PointingHandCursor)
        self.btn_export_html.setToolTip("Export rendered preview to HTML")
        self.btn_export_html.clicked.connect(self._export_html)
        file_row.addWidget(self.btn_export_html)

        self.btn_copy_all = QPushButton("📋 Copy All")
        self.btn_copy_all.setFocusPolicy(Qt.NoFocus)
        self.btn_copy_all.setCursor(Qt.PointingHandCursor)
        self.btn_copy_all.setToolTip("Copy entire active note to clipboard")
        self.btn_copy_all.clicked.connect(self._copy_all)
        file_row.addWidget(self.btn_copy_all)

        ctrl_col.addLayout(file_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)

        ctrl_row.addWidget(QLabel("Max Pages:"))
        self.combo_pages = QComboBox()
        for pg in PAGE_LIMIT_OPTIONS:
            self.combo_pages.addItem(f"{pg} Pages (~{pg * DEFAULT_CHARS_PER_PAGE:,} chars)", pg)
        default_idx = self.combo_pages.findData(DEFAULT_PAGES)
        if default_idx >= 0:
            self.combo_pages.setCurrentIndex(default_idx)
        self.combo_pages.setToolTip("Automatically purges oldest top text once active buffer exceeds the selected page limit")
        self.combo_pages.currentIndexChanged.connect(self._on_page_limit_changed)
        ctrl_row.addWidget(self.combo_pages)

        ctrl_row.addWidget(QLabel("View:"))
        self.combo_view = QComboBox()
        self.combo_view.addItems(["Split (Write + Preview)", "Write Only", "Preview Only"])
        self.combo_view.currentIndexChanged.connect(self._on_view_mode_changed)
        ctrl_row.addWidget(self.combo_view)

        ctrl_row.addWidget(QLabel("Colors:"))
        self.combo_color_mode = QComboBox()
        self.combo_color_mode.addItem("Standard Markdown", "standard")
        self.combo_color_mode.addItem("🎨 Random Line Colors", "line")
        self.combo_color_mode.addItem("🌈 Random Word Colors", "word")
        self.combo_color_mode.setToolTip("Display each line or word in vibrant random colors across both editor and preview")
        self.combo_color_mode.currentIndexChanged.connect(self._on_color_mode_changed)
        ctrl_row.addWidget(self.combo_color_mode)

        self.btn_shuffle_colors = QPushButton("🎲 Shuffle")
        self.btn_shuffle_colors.setCursor(Qt.PointingHandCursor)
        self.btn_shuffle_colors.setEnabled(False)
        self.btn_shuffle_colors.setToolTip("Generate a new random color mix for lines/words")
        self.btn_shuffle_colors.clicked.connect(self._shuffle_colors)
        ctrl_row.addWidget(self.btn_shuffle_colors)

        ctrl_row.addWidget(QLabel("Font:"))
        self.spin_font = QSpinBox()
        self.spin_font.setRange(10, 26)
        self.spin_font.setValue(13)
        self.spin_font.setSuffix(" pt")
        self.spin_font.valueChanged.connect(self._apply_editor_font)
        ctrl_row.addWidget(self.spin_font)

        ctrl_row.addStretch()
        ctrl_col.addLayout(ctrl_row)

        arch_row = QHBoxLayout()
        arch_row.setSpacing(8)

        self.chk_auto_archive = QCheckBox("Archive purged text to file")
        self.chk_auto_archive.setToolTip(
            "Optional: Appends older purged chunks to a .md file asynchronously in the background"
        )
        self.chk_auto_archive.toggled.connect(self._on_archive_toggled)
        arch_row.addWidget(self.chk_auto_archive)

        self.edit_archive_path = QLineEdit()
        self.edit_archive_path.setPlaceholderText("Optional archive .md file path...")
        self.edit_archive_path.setMinimumWidth(220)
        self.edit_archive_path.setMaximumWidth(340)
        self.edit_archive_path.setEnabled(False)
        arch_row.addWidget(self.edit_archive_path, 1)

        self.btn_browse_archive = QPushButton("📁 Browse")
        self.btn_browse_archive.setEnabled(False)
        self.btn_browse_archive.setToolTip("Choose .md file to receive purged text chunks")
        self.btn_browse_archive.clicked.connect(self._browse_archive_path)
        arch_row.addWidget(self.btn_browse_archive)

        self.btn_view_archive = QPushButton("📜 View Archive")
        self.btn_view_archive.setFocusPolicy(Qt.NoFocus)
        self.btn_view_archive.setToolTip("Inspect and search purged archive lines without leaving Text Writer")
        self.btn_view_archive.clicked.connect(self._open_archive_drawer)
        arch_row.addWidget(self.btn_view_archive)
        arch_row.addStretch()
        ctrl_col.addLayout(arch_row)

        paste_key_row = QHBoxLayout()
        paste_key_row.setSpacing(8)

        self.lbl_pk_hdr = QLabel("⌨️ Paste Key:")
        self.lbl_pk_hdr.setStyleSheet("font-size: 12px; font-weight: 700; color: #3aa0ff;")
        paste_key_row.addWidget(self.lbl_pk_hdr)

        self.lbl_custom_paste_key = QLabel("None")
        self.lbl_custom_paste_key.setStyleSheet("font-size: 12px; font-weight: 600;")
        self.lbl_custom_paste_key.setToolTip("Mapped key (hold down in editor to repeat-paste at full speed)")
        paste_key_row.addWidget(self.lbl_custom_paste_key)

        self.btn_map_paste_key = QPushButton("🎯 Map Key")
        self.btn_map_paste_key.setFocusPolicy(Qt.NoFocus)
        self.btn_map_paste_key.setCursor(Qt.PointingHandCursor)
        self.btn_map_paste_key.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        self.btn_map_paste_key.setToolTip(
            "Click, then press ANY keyboard key. Pressing or holding it in the editor pastes at full speed!"
        )
        self.btn_map_paste_key.clicked.connect(self._start_capture_paste_key)
        paste_key_row.addWidget(self.btn_map_paste_key)

        self.btn_clear_paste_key = QPushButton("Reset")
        self.btn_clear_paste_key.setFocusPolicy(Qt.NoFocus)
        self.btn_clear_paste_key.setCursor(Qt.PointingHandCursor)
        self.btn_clear_paste_key.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        self.btn_clear_paste_key.setEnabled(False)
        self.btn_clear_paste_key.clicked.connect(self._clear_custom_paste_key)
        paste_key_row.addWidget(self.btn_clear_paste_key)

        self.combo_paste_sep = QComboBox()
        self.combo_paste_sep.setFocusPolicy(Qt.NoFocus)
        self.combo_paste_sep.addItem("Sep: None", "none")
        self.combo_paste_sep.addItem("Sep: Newline", "newline")
        self.combo_paste_sep.addItem("Sep: Blank Line", "double_newline")
        self.combo_paste_sep.addItem("Sep: Space", "space")
        self.combo_paste_sep.addItem("Sep: Tab", "tab")
        self.combo_paste_sep.addItem("Sep: Time + \\n", "timestamp")
        self.combo_paste_sep.currentIndexChanged.connect(lambda _i: self._save_settings())
        paste_key_row.addWidget(self.combo_paste_sep)

        self.combo_paste_delay = QComboBox()
        self.combo_paste_delay.setFocusPolicy(Qt.NoFocus)
        for ms_val, lbl_ms in ((0, "Speed: Full"), (25, "25ms"), (50, "50ms"), (100, "100ms"), (200, "200ms"), (250, "250ms")):
            self.combo_paste_delay.addItem(lbl_ms, ms_val)
        self.combo_paste_delay.currentIndexChanged.connect(lambda _i: self._on_paste_delay_changed())
        paste_key_row.addWidget(self.combo_paste_delay)

        self.btn_copy_last = QPushButton("📋 Copy Last")
        self.btn_copy_last.setFocusPolicy(Qt.NoFocus)
        self.btn_copy_last.setCursor(Qt.PointingHandCursor)
        self.btn_copy_last.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        self.btn_copy_last.setEnabled(False)
        self.btn_copy_last.clicked.connect(self._copy_last_used_text)
        paste_key_row.addWidget(self.btn_copy_last)

        self.btn_auto_paste = QPushButton("⚡ Auto Paste")
        self.btn_auto_paste.setCheckable(True)
        self.btn_auto_paste.setFocusPolicy(Qt.NoFocus)
        self.btn_auto_paste.setCursor(Qt.PointingHandCursor)
        self.btn_auto_paste.setStyleSheet("padding: 3px 10px; font-size: 12px;")
        self.btn_auto_paste.setToolTip(
            "Automatically paste clipboard text continuously at selected speed until clicked again (or Esc)"
        )
        self.btn_auto_paste.toggled.connect(self._on_auto_paste_toggled)
        paste_key_row.addWidget(self.btn_auto_paste)

        paste_key_row.addStretch()
        ctrl_col.addLayout(paste_key_row)

        # Compact inline Rolling Buffer Health Bar
        buf_row = QHBoxLayout()
        buf_row.setSpacing(10)

        self.lbl_buf_hdr = QLabel("ROLLING BUFFER (MAX 3 PAGES)")
        self.lbl_buf_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #3aa0ff; letter-spacing: 0.5px;")
        buf_row.addWidget(self.lbl_buf_hdr)

        self.prog_buffer = QProgressBar()
        self.prog_buffer.setRange(0, 100)
        self.prog_buffer.setValue(0)
        self.prog_buffer.setTextVisible(True)
        self.prog_buffer.setFixedSize(110, 14)
        buf_row.addWidget(self.prog_buffer)

        self.lbl_pages_stat = QLabel("Pages: 0.00 / 3.0")
        self.lbl_pages_stat.setStyleSheet("font-size: 11px; font-weight: 600;")
        buf_row.addWidget(self.lbl_pages_stat)

        self.lbl_chars_stat = QLabel("Chars: 0 / 9,000")
        self.lbl_chars_stat.setObjectName("CardSub")
        buf_row.addWidget(self.lbl_chars_stat)

        self.lbl_words_stat = QLabel("Words: 0  •  Lines: 1")
        self.lbl_words_stat.setObjectName("CardSub")
        buf_row.addWidget(self.lbl_words_stat)

        self.lbl_purged_stat = QLabel("Auto-purged: 0 chars")
        self.lbl_purged_stat.setStyleSheet("font-size: 11px; color: #E8A838; font-weight: 600;")
        buf_row.addWidget(self.lbl_purged_stat)

        buf_row.addWidget(QLabel("Goal:"))
        self.spin_word_goal = QSpinBox()
        self.spin_word_goal.setRange(0, 500000)
        self.spin_word_goal.setSingleStep(100)
        self.spin_word_goal.setSpecialValueText("Off")
        self.spin_word_goal.setToolTip("Daily Word Goal (0 = Off)")
        self.spin_word_goal.valueChanged.connect(lambda _v: (self._update_stats(), self._save_settings()))
        buf_row.addWidget(self.spin_word_goal)

        self.lbl_word_goal = QLabel("")
        self.lbl_word_goal.setObjectName("CardSub")
        self.lbl_word_goal.setStyleSheet("font-size: 11px; font-weight: 600;")
        buf_row.addWidget(self.lbl_word_goal)
        buf_row.addStretch()
        ctrl_col.addLayout(buf_row)

        m_layout.addWidget(ctrl_frame)

        # Markdown Formatting Toolbar
        tb_frame = QFrame()
        tb_frame.setObjectName("NestedOptionsFrame")
        tb_layout = QHBoxLayout(tb_frame)
        tb_layout.setContentsMargins(8, 5, 8, 5)
        tb_layout.setSpacing(4)

        def add_md_btn(label: str, tip: str, cb) -> QPushButton:
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(28)
            b.setStyleSheet("padding: 2px 8px; font-size: 12px; font-weight: 600;")
            b.clicked.connect(cb)
            tb_layout.addWidget(b)
            return b

        self.btn_h1 = add_md_btn("H1", "Heading 1 (# )", lambda: self._toggle_line_prefix("# "))
        self.btn_h2 = add_md_btn("H2", "Heading 2 (## )", lambda: self._toggle_line_prefix("## "))
        self.btn_h3 = add_md_btn("H3", "Heading 3 (### )", lambda: self._toggle_line_prefix("### "))
        self.btn_bold = add_md_btn("B", "Bold (**text**)", lambda: self._wrap_selection("**", "**", "bold text"))
        self.btn_italic = add_md_btn("I", "Italic (*text*)", lambda: self._wrap_selection("*", "*", "italic text"))
        self.btn_strike = add_md_btn("S", "Strikethrough (~~text~~)", lambda: self._wrap_selection("~~", "~~", "strikethrough"))
        self.btn_code = add_md_btn("`Code`", "Inline Code (`code`)", lambda: self._wrap_selection("`", "`", "code"))
        self.btn_codeblock = add_md_btn("{ } Block", "Code Fence Block (```)", self._insert_code_block)
        self.btn_quote = add_md_btn("❝ Quote", "Blockquote (> )", lambda: self._toggle_line_prefix("> "))
        self.btn_ul = add_md_btn("• List", "Bullet List (- )", lambda: self._toggle_line_prefix("- "))
        self.btn_ol = add_md_btn("1. List", "Numbered List (1. )", lambda: self._toggle_line_prefix("1. "))
        self.btn_task = add_md_btn("☑ Task", "Task Checklist (- [ ] )", lambda: self._toggle_line_prefix("- [ ] "))
        self.btn_hr = add_md_btn("― Rule", "Horizontal Divider (---)", lambda: self._insert_snippet("\n---\n"))
        self.btn_link = add_md_btn("🔗 Link", "Markdown Link", lambda: self._wrap_selection("[", "](https://example.com)", "link text"))
        self.btn_table = add_md_btn("⊞ Table", "Insert Markdown Table", self._insert_table)
        self.btn_time = add_md_btn("🕒 Time", "Insert Current Timestamp", self._insert_timestamp)

        tb_layout.addStretch()

        self.btn_sync_scroll = QPushButton("🔁 Sync Scroll")
        self.btn_sync_scroll.setCheckable(True)
        self.btn_sync_scroll.setFocusPolicy(Qt.NoFocus)
        self.btn_sync_scroll.setToolTip("Proportionally sync vertical scrolling between editor and preview")
        self.btn_sync_scroll.setCursor(Qt.PointingHandCursor)
        self.btn_sync_scroll.setFixedHeight(28)
        self.btn_sync_scroll.setStyleSheet("padding: 2px 8px; font-size: 12px; font-weight: 600;")
        self.btn_sync_scroll.toggled.connect(self._on_sync_scroll_toggled)
        tb_layout.addWidget(self.btn_sync_scroll)

        self.btn_zen_mode = QPushButton("🧘 Zen")
        self.btn_zen_mode.setCheckable(True)
        self.btn_zen_mode.setFocusPolicy(Qt.NoFocus)
        self.btn_zen_mode.setToolTip("Zen Typewriter Mode: keeps active cursor line vertically centered")
        self.btn_zen_mode.setCursor(Qt.PointingHandCursor)
        self.btn_zen_mode.setFixedHeight(28)
        self.btn_zen_mode.setStyleSheet("padding: 2px 8px; font-size: 12px; font-weight: 600;")
        self.btn_zen_mode.toggled.connect(self._on_zen_mode_toggled)
        tb_layout.addWidget(self.btn_zen_mode)

        self.btn_compare_tabs = add_md_btn("🆚 Diff", "Compare two note tabs side-by-side (unified diff)", self._open_tab_diff_dialog)
        self.btn_compare_tabs.setFocusPolicy(Qt.NoFocus)

        self.btn_vault_lock = add_md_btn(
            "🔒 Vault",
            "Lock or unlock the active note tab with PBKDF2-SHA256 passphrase encryption",
            self._on_vault_lock_clicked,
        )
        self.btn_vault_lock.setFocusPolicy(Qt.NoFocus)

        self.btn_outline = QPushButton("📑 Outline")
        self.btn_outline.setCheckable(True)
        self.btn_outline.setFocusPolicy(Qt.NoFocus)
        self.btn_outline.setToolTip("Toggle Heading Outline Navigator (Ctrl+Shift+O)")
        self.btn_outline.setCursor(Qt.PointingHandCursor)
        self.btn_outline.setFixedHeight(28)
        self.btn_outline.setStyleSheet("padding: 2px 8px; font-size: 12px; font-weight: 600;")
        self.btn_outline.toggled.connect(lambda c: self._toggle_outline_panel(c))
        tb_layout.addWidget(self.btn_outline)

        self.btn_find_toggle = add_md_btn("🔍 Find", "Find & Replace (Ctrl+F)", self._toggle_find_bar)
        m_layout.addWidget(tb_frame)

        # Pinned Snippets Strip
        self.snippets_frame = QFrame()
        self.snippets_frame.setObjectName("NestedOptionsFrame")
        self.snippets_layout = QHBoxLayout(self.snippets_frame)
        self.snippets_layout.setContentsMargins(8, 4, 8, 4)
        self.snippets_layout.setSpacing(6)
        self.btn_pin_snippet = QPushButton("📌 + Pin Snippet")
        self.btn_pin_snippet.setFocusPolicy(Qt.NoFocus)
        self.btn_pin_snippet.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_pin_snippet.clicked.connect(self._prompt_pin_snippet)
        self.snippets_layout.addWidget(self.btn_pin_snippet)
        self.snippets_layout.addStretch()
        m_layout.addWidget(self.snippets_frame)

        # Multi-Tab Notebook Bar
        tab_strip = QHBoxLayout()
        tab_strip.setSpacing(6)
        self.note_tab_bar = QTabBar()
        self.note_tab_bar.setTabsClosable(True)
        self.note_tab_bar.setExpanding(False)
        self.note_tab_bar.currentChanged.connect(self._on_note_tab_changed)
        self.note_tab_bar.tabCloseRequested.connect(self._close_note_tab)
        self.note_tab_bar.tabBarDoubleClicked.connect(self._rename_note_tab)
        tab_strip.addWidget(self.note_tab_bar, 1)
        self.btn_add_tab = QPushButton("+ Note Tab")
        self.btn_add_tab.setFocusPolicy(Qt.NoFocus)
        self.btn_add_tab.setStyleSheet("padding: 3px 10px; font-size: 11px; font-weight: 600;")
        self.btn_add_tab.clicked.connect(lambda: self.add_note_tab())
        tab_strip.addWidget(self.btn_add_tab)
        m_layout.addLayout(tab_strip)

        # Inline Find & Replace Bar (hidden by default)
        self.find_bar = QFrame()
        self.find_bar.setObjectName("NestedOptionsFrame")
        self.find_bar.setVisible(False)
        fb_row = QHBoxLayout(self.find_bar)
        fb_row.setContentsMargins(8, 5, 8, 5)
        fb_row.setSpacing(6)

        fb_row.addWidget(QLabel("Find:"))
        self.edit_find = QLineEdit()
        self.edit_find.setPlaceholderText("Search text...")
        self.edit_find.returnPressed.connect(self._find_next)
        fb_row.addWidget(self.edit_find, 1)

        btn_find_next = QPushButton("Next")
        btn_find_next.clicked.connect(self._find_next)
        fb_row.addWidget(btn_find_next)

        fb_row.addWidget(QLabel("Replace:"))
        self.edit_replace = QLineEdit()
        self.edit_replace.setPlaceholderText("Replacement...")
        fb_row.addWidget(self.edit_replace, 1)

        btn_replace = QPushButton("Replace")
        btn_replace.clicked.connect(self._replace_current)
        fb_row.addWidget(btn_replace)

        btn_replace_all = QPushButton("All")
        btn_replace_all.clicked.connect(self._replace_all)
        fb_row.addWidget(btn_replace_all)

        btn_find_close = QPushButton("✕")
        btn_find_close.setFixedWidth(28)
        btn_find_close.clicked.connect(lambda: self.find_bar.setVisible(False))
        fb_row.addWidget(btn_find_close)
        m_layout.addWidget(self.find_bar)

        # Ctrl+F & Ctrl+Shift+O shortcuts
        self.shortcut_find = QShortcut(QKeySequence("Ctrl+F"), self)
        self.shortcut_find.activated.connect(self._open_find_bar)
        self.shortcut_outline = QShortcut(QKeySequence("Ctrl+Shift+O"), self)
        self.shortcut_outline.activated.connect(lambda: self._toggle_outline_panel())

        # Notebook Split Workspace: Outline (Optional Left) + Editor + Live Markdown Preview
        self.splitter = QSplitter(Qt.Horizontal)

        self.outline_panel = QFrame()
        self.outline_panel.setObjectName("Card")
        self.outline_panel.setMinimumWidth(190)
        self.outline_panel.setMaximumWidth(280)
        self.outline_panel.setVisible(False)
        out_l = QVBoxLayout(self.outline_panel)
        out_l.setContentsMargins(8, 8, 8, 8)
        out_l.setSpacing(6)
        lbl_out_hdr = QLabel("HEADING OUTLINE (H1–H3)")
        lbl_out_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #3aa0ff; letter-spacing: 0.5px; background: transparent; border: none;")
        out_l.addWidget(lbl_out_hdr)
        self.outline_list = QListWidget()
        self.outline_list.setFocusPolicy(Qt.NoFocus)
        self.outline_list.itemClicked.connect(self._jump_to_outline_item)
        out_l.addWidget(self.outline_list, 1)

        # Editor container
        self.editor_container = QFrame()
        self.editor_container.setObjectName("Card")
        ed_l = QVBoxLayout(self.editor_container)
        ed_l.setContentsMargins(10, 8, 10, 8)
        ed_l.setSpacing(4)

        lbl_ed_hdr = QLabel("MARKDOWN EDITOR (AUTO-ROLLING BUFFER)")
        lbl_ed_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #3aa0ff; letter-spacing: 0.5px; background: transparent; border: none;")
        ed_l.addWidget(lbl_ed_hdr)

        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "Start writing Markdown notes here... Older top text automatically purges after 2–3 pages so typing never slows down."
        )
        self.editor.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.editor.setTabStopDistance(28)
        self.highlighter = MarkdownHighlighter(self.editor.document(), theme=get_current_theme())
        self.editor.textChanged.connect(self._on_editor_text_changed)
        self.editor.cursorPositionChanged.connect(self._on_cursor_pos_zen)
        self.editor.verticalScrollBar().valueChanged.connect(self._on_editor_scroll_changed)
        ed_l.addWidget(self.editor, 1)

        self.vault_overlay = QFrame()
        self.vault_overlay.setObjectName("VaultOverlay")
        self.vault_overlay.setVisible(False)
        ov_l = QVBoxLayout(self.vault_overlay)
        ov_l.setContentsMargins(24, 24, 24, 24)
        ov_l.setSpacing(12)
        ov_l.addStretch(1)

        self.lbl_vault_icon = QLabel("🔒")
        self.lbl_vault_icon.setAlignment(Qt.AlignCenter)
        self.lbl_vault_icon.setStyleSheet("font-size: 36px; background: transparent; border: none;")
        ov_l.addWidget(self.lbl_vault_icon)

        self.lbl_vault_title = QLabel("Note Vault Locked")
        self.lbl_vault_title.setAlignment(Qt.AlignCenter)
        self.lbl_vault_title.setObjectName("CardTitle")
        ov_l.addWidget(self.lbl_vault_title)

        self.lbl_vault_desc = QLabel(
            "This note is encrypted at rest with PBKDF2-SHA256 + HMAC-SHA256.\n"
            "Plaintext is hidden from screen and disk until unlocked."
        )
        self.lbl_vault_desc.setAlignment(Qt.AlignCenter)
        self.lbl_vault_desc.setWordWrap(True)
        self.lbl_vault_desc.setObjectName("CardSub")
        ov_l.addWidget(self.lbl_vault_desc)

        ov_btn_row = QHBoxLayout()
        ov_btn_row.addStretch()
        self.btn_vault_unlock = QPushButton("🔓 Unlock Note")
        self.btn_vault_unlock.setObjectName("PrimaryBtn")
        self.btn_vault_unlock.setFocusPolicy(Qt.NoFocus)
        self.btn_vault_unlock.setCursor(Qt.PointingHandCursor)
        self.btn_vault_unlock.setMinimumHeight(34)
        self.btn_vault_unlock.clicked.connect(self._on_vault_lock_clicked)
        ov_btn_row.addWidget(self.btn_vault_unlock)
        ov_btn_row.addStretch()
        ov_l.addLayout(ov_btn_row)
        ov_l.addStretch(1)
        ed_l.addWidget(self.vault_overlay, 1)

        # Preview container
        self.preview_container = QFrame()
        self.preview_container.setObjectName("Card")
        pv_l = QVBoxLayout(self.preview_container)
        pv_l.setContentsMargins(10, 8, 10, 8)
        pv_l.setSpacing(4)

        lbl_pv_hdr = QLabel("LIVE NOTEBOOK PREVIEW")
        lbl_pv_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #3cd070; letter-spacing: 0.5px; background: transparent; border: none;")
        pv_l.addWidget(lbl_pv_hdr)

        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.preview.setReadOnly(True)
        self.preview.verticalScrollBar().valueChanged.connect(self._on_preview_scroll_changed)
        pv_l.addWidget(self.preview, 1)

        self.splitter.addWidget(self.outline_panel)
        self.splitter.addWidget(self.editor_container)
        self.splitter.addWidget(self.preview_container)
        self.splitter.setSizes([0, 520, 480])
        m_layout.addWidget(self.splitter, 1)

        # Bottom Status Strip
        status_row = QHBoxLayout()
        status_row.setContentsMargins(4, 0, 4, 0)
        self.lbl_status = QLabel("Ready — Rolling window holds up to 3 pages (9,000 chars) smoothly with zero lag.")
        self.lbl_status.setObjectName("CardSub")
        status_row.addWidget(self.lbl_status, 1)
        m_layout.addLayout(status_row)

        self._apply_editor_font()
        self.update_theme_ui(get_current_theme())

    # ------------------------------------------------------------------
    # Freeze-proof Rolling Buffer Engine
    # ------------------------------------------------------------------
    def _on_editor_text_changed(self) -> None:
        if self._is_trimming or self._is_active_tab_locked():
            return
        self._enforce_rolling_limit_core()
        self._update_stats()
        if not self.preview_container.isHidden() and not self._preview_timer.isActive():
            self._preview_timer.start()
        if hasattr(self, "outline_panel") and self.outline_panel.isVisible():
            self._outline_timer.start()
        doc_len = max(0, self.editor.document().characterCount() - 1)
        self._save_timer.setInterval(1400 if doc_len >= 60_000 else 900)
        self._save_timer.start()

    def _enforce_rolling_limit(self) -> int:
        """
        Ensure the active document never exceeds self._max_chars (2-100 pages).
        Slices off oldest characters at the start cleanly in one atomic cursor operation
        so memory and rendering stay bounded without ever freezing the GUI.
        Returns number of purged characters.
        """
        cut, _kept = self._enforce_rolling_limit_core()
        return cut

    def _enforce_rolling_limit_with_text(self) -> Optional[str]:
        _cut, kept = self._enforce_rolling_limit_core()
        return kept

    def _enforce_rolling_limit_core(self) -> Tuple[int, Optional[str]]:
        if self._is_active_tab_locked():
            return 0, None
        # O(1) check before reading document string
        doc = self.editor.document()
        doc_len = max(0, doc.characterCount() - 1)
        if doc_len <= self._max_chars:
            return 0, None

        raw_cut = doc_len - self._max_chars
        head_end = min(doc_len, raw_cut + 160)
        head_cur = QTextCursor(doc)
        head_cur.setPosition(0)
        head_cur.setPosition(head_end, QTextCursor.KeepAnchor)
        # Qt uses U+2029 paragraph separator inside QTextCursor.selectedText()
        head_text = head_cur.selectedText().replace("\u2029", "\n")

        cut = compute_trim_pos_from_head(head_text, raw_cut, doc_len)
        if cut <= 0:
            return 0, None

        purged_chunk = head_text[:cut]

        cur = self.editor.textCursor()
        old_pos = cur.position()
        old_anchor = cur.anchor()
        blocks_before = doc.blockCount()

        self._is_trimming = True
        self.editor.blockSignals(True)
        # Skip undo snapshots during large-buffer or large rolling purges so 100-page paste holds O(1) memory
        big_purge = cut > 5_000 or doc_len > 20_000
        was_undo = doc.isUndoRedoEnabled()
        try:
            if big_purge and was_undo:
                doc.setUndoRedoEnabled(False)
            trim_cur = QTextCursor(doc)
            trim_cur.setPosition(0)
            trim_cur.setPosition(cut, QTextCursor.KeepAnchor)
            trim_cur.removeSelectedText()

            # Restore shifted cursor smoothly so typing/pasting continues seamlessly at bottom
            doc_max = max(0, doc.characterCount() - 1)
            new_anchor = max(0, min(doc_max, old_anchor - cut))
            new_pos = max(0, min(doc_max, old_pos - cut))
            restore_cur = self.editor.textCursor()
            restore_cur.setPosition(new_anchor)
            restore_cur.setPosition(new_pos, QTextCursor.MoveMode.KeepAnchor if new_pos != new_anchor else QTextCursor.MoveMode.MoveAnchor)
            self.editor.setTextCursor(restore_cur)
        finally:
            if big_purge and was_undo:
                doc.setUndoRedoEnabled(True)
            self.editor.blockSignals(False)
            self._is_trimming = False

        blocks_after = doc.blockCount()
        purged_blocks = max(0, blocks_before - blocks_after)
        if purged_blocks > 0:
            self._purged_lines_offset += purged_blocks
            self._inline_word_offset = 0
        else:
            self._inline_word_offset += len(purged_chunk.split())
        self.highlighter.set_line_offset(self._purged_lines_offset, self._inline_word_offset)
        self.editor.ensureCursorVisible()

        self.total_purged_chars += cut

        if self.chk_auto_archive.isChecked():
            arch_path = self.edit_archive_path.text().strip()
            if arch_path:
                self.archive_writer.enqueue(arch_path, purged_chunk)

        self.lbl_status.setText(
            f"Auto-purged oldest {cut:,} chars (limit {self._pages_limit} pages / {self._max_chars:,} chars) — keeping editor smooth."
        )
        return cut, None

    def _flush_exact_word_count(self) -> None:
        if self._is_active_tab_locked():
            return
        doc = self.editor.document()
        chars = max(0, doc.characterCount() - 1)
        if chars == 0:
            self._cached_word_count = 0
        else:
            text = self.editor.toPlainText()
            self._cached_word_count = len(text.split()) if text.strip() else 0
        lines = doc.blockCount() if chars > 0 else 0
        self.lbl_words_stat.setText(f"Words: {self._cached_word_count:,}  •  Lines: {lines:,}")
        self._refresh_word_goal_badge(self._cached_word_count)

    def _refresh_word_goal_badge(self, words: int) -> None:
        if hasattr(self, "spin_word_goal") and hasattr(self, "lbl_word_goal"):
            goal = int(self.spin_word_goal.value())
            if goal > 0:
                pct_g = min(100, int(round((words / float(goal)) * 100.0)))
                mark = " ✅" if words >= goal else ""
                self.lbl_word_goal.setText(f"{words:,}/{goal:,} ({pct_g}%){mark}")
            else:
                self.lbl_word_goal.setText("")

    def _update_stats(self, precomputed_text: Optional[str] = None) -> None:
        if self._is_active_tab_locked():
            self.prog_buffer.setValue(0)
            if hasattr(self, "lbl_buf_hdr"):
                self.lbl_buf_hdr.setText(f"VAULT LOCKED (MAX {self._pages_limit} PAGES)")
            self.lbl_pages_stat.setText(f"Pages: 🔒 / {self._pages_limit}.0")
            self.lbl_chars_stat.setText("Chars: 🔒 Locked")
            self.lbl_words_stat.setText("Words: 🔒  •  Lines: 🔒")
            return
        doc = self.editor.document()
        if precomputed_text is not None:
            stats = compute_text_stats(precomputed_text, pages=self._pages_limit, chars_per_page=self._chars_per_page)
            chars, lines, words = stats.chars, stats.lines, stats.words
            self._cached_word_count = words
            pages_used = stats.pages_used
            fill_pct = stats.fill_percent
            self._word_count_timer.stop()
        else:
            chars = max(0, doc.characterCount() - 1)
            lines = doc.blockCount() if chars > 0 else 0
            pages_used = round(chars / float(self._chars_per_page), 2) if self._chars_per_page > 0 else 0.0
            fill_pct = min(100.0, (chars / float(self._max_chars)) * 100.0) if self._max_chars > 0 else 0.0
            if chars < 15_000:
                text = self.editor.toPlainText()
                words = len(text.split()) if text.strip() else 0
                self._cached_word_count = words
                self._word_count_timer.stop()
            else:
                # Avoid synchronous O(300k) string split per key repeat; coalesce exact count cleanly
                words = self._cached_word_count
                self._word_count_timer.start()

        self.prog_buffer.setValue(int(round(fill_pct)))
        if hasattr(self, "lbl_buf_hdr"):
            self.lbl_buf_hdr.setText(f"ROLLING BUFFER (MAX {self._pages_limit} PAGES)")
        self.lbl_pages_stat.setText(f"Pages: {pages_used:.2f} / {self._pages_limit}.0")
        self.lbl_chars_stat.setText(f"Chars: {chars:,} / {self._max_chars:,}")
        self.lbl_words_stat.setText(f"Words: {words:,}  •  Lines: {lines:,}")
        line_note = f" • {self._purged_lines_offset:,} lines" if self._purged_lines_offset > 0 else ""
        self.lbl_purged_stat.setText(f"Auto-purged: {self.total_purged_chars:,} chars{line_note}")
        self._refresh_word_goal_badge(words)

    def _update_preview(self) -> None:
        if self.preview_container.isHidden():
            return
        self._scroll_syncing = True
        try:
            if self._is_active_tab_locked():
                self.preview.setHtml(
                    "<div style='text-align:center; padding:48px 20px;'>"
                    "<h2>🔒 Note Vault Locked</h2>"
                    "<p>This note is encrypted with PBKDF2-SHA256 + HMAC-SHA256.<br>"
                    "Unlock the tab to view or edit its Markdown content.</p>"
                    "</div>"
                )
                return

            # Save scroll fraction so preview stays steady while writing (or track editor if sync enabled)
            vbar = self.preview.verticalScrollBar()
            ed_vbar = self.editor.verticalScrollBar()
            if self._sync_scroll and ed_vbar.maximum() > 0:
                ratio = ed_vbar.value() / float(ed_vbar.maximum())
            else:
                old_max = max(1, vbar.maximum())
                ratio = vbar.value() / float(old_max) if old_max > 0 else 0.0

            self.preview.setMarkdown(self.editor.toPlainText())
            if self._color_mode in ("line", "word"):
                self._apply_random_preview_colors()
            # Settle Qt's incremental document layout before reading/applying scrollbar maximum
            doc_layout = self.preview.document().documentLayout()
            if doc_layout is not None:
                doc_layout.documentSize()

            new_max = vbar.maximum()
            if new_max > 0:
                vbar.setValue(int(round(ratio * new_max)))
        finally:
            self._scroll_syncing = False

    def _apply_random_preview_colors(self) -> None:
        """Apply random per-line or per-word foreground colors cleanly to rendered preview."""
        doc = self.preview.document()
        theme = get_current_theme()
        cur = QTextCursor(doc)
        blk = doc.begin()
        blk_idx = self._purged_lines_offset
        word_re = re.compile(r"\S+")

        cur.beginEditBlock()
        while blk.isValid():
            text = blk.text()
            if text:
                if self._color_mode == "line":
                    color_hex = pick_random_color(blk_idx, self._color_seed, theme)
                    fmt = QTextCharFormat()
                    fmt.setForeground(QColor(color_hex))
                    cur.setPosition(blk.position())
                    cur.setPosition(blk.position() + len(text), QTextCursor.KeepAnchor)
                    cur.mergeCharFormat(fmt)
                elif self._color_mode == "word":
                    for w_idx, m in enumerate(word_re.finditer(text)):
                        color_hex = pick_random_color(blk_idx * 1_000_003 + w_idx, self._color_seed, theme)
                        fmt = QTextCharFormat()
                        fmt.setForeground(QColor(color_hex))
                        cur.setPosition(blk.position() + m.start())
                        cur.setPosition(blk.position() + m.end(), QTextCursor.KeepAnchor)
                        cur.mergeCharFormat(fmt)
            blk = blk.next()
            blk_idx += 1
        cur.endEditBlock()

    # ------------------------------------------------------------------
    # Controls & Settings Persistence
    # ------------------------------------------------------------------
    def _on_page_limit_changed(self) -> None:
        pages = self.combo_pages.currentData()
        if isinstance(pages, int):
            self._pages_limit = pages
            self._max_chars = compute_max_chars(self._pages_limit, self._chars_per_page)
            self._enforce_rolling_limit()
            self._update_stats()
            self._update_preview()
            self._save_settings()
            self.lbl_status.setText(
                f"Rolling buffer set to {self._pages_limit} pages ({self._max_chars:,} chars max)."
            )

    def _on_color_mode_changed(self) -> None:
        mode = self.combo_color_mode.currentData() or "standard"
        self._color_mode = str(mode)
        self.btn_shuffle_colors.setEnabled(self._color_mode in ("line", "word"))
        self.highlighter.set_color_mode(self._color_mode, self._color_seed)
        self._update_preview()
        self._save_settings()
        label_map = {
            "standard": "Standard Markdown syntax colors",
            "line": "Random per-line text colors enabled",
            "word": "Random per-word text colors enabled",
        }
        self.lbl_status.setText(label_map.get(self._color_mode, "Updated color mode."))

    def _shuffle_colors(self) -> None:
        self._color_seed = new_color_seed()
        self.highlighter.set_color_mode(self._color_mode, self._color_seed)
        self._update_preview()
        self._save_settings()
        self.lbl_status.setText("Shuffled random line/word text colors.")

    def _on_view_mode_changed(self, idx: int) -> None:
        if idx == 0:
            self.editor_container.setVisible(True)
            self.preview_container.setVisible(True)
            self._update_preview()
        elif idx == 1:
            self.editor_container.setVisible(True)
            self.preview_container.setVisible(False)
        else:
            self.editor_container.setVisible(False)
            self.preview_container.setVisible(True)
            self._update_preview()
        self._save_settings()

    def _apply_editor_font(self) -> None:
        pt = self.spin_font.value()
        mono = QFont("Consolas" if os.name == "nt" else "Monospace", pt)
        mono.setStyleHint(QFont.Monospace)
        self.editor.setFont(mono)

        sans = QFont("Segoe UI" if os.name == "nt" else "Sans Serif", pt)
        self.preview.setFont(sans)
        self._save_settings()

    def _on_archive_toggled(self, checked: bool) -> None:
        self.edit_archive_path.setEnabled(checked)
        self.btn_browse_archive.setEnabled(checked)
        if checked and not self.edit_archive_path.text().strip():
            default_arch = os.path.join(os.path.expanduser("~"), "TextWriter_Purged_Archive.md")
            self.edit_archive_path.setText(default_arch)
        self._save_settings()

    def _browse_archive_path(self) -> None:
        p, _ = QFileDialog.getSaveFileName(
            self,
            "Select Markdown File to Archive Purged Text",
            self.edit_archive_path.text().strip() or os.path.expanduser("~"),
            "Markdown Files (*.md);;Text Files (*.txt);;All Files (*)",
        )
        if p:
            self.edit_archive_path.setText(p)
            self._save_settings()

    def _load_saved_settings(self) -> None:
        if not self.db:
            self.editor.setPlainText(DEFAULT_WELCOME_NOTE)
            return

        pages_str = self.db.get_setting("textwriter_pages", "3") or "3"
        pages = int(pages_str) if pages_str.isdigit() else DEFAULT_PAGES
        idx_pg = self.combo_pages.findData(pages)
        if idx_pg < 0:
            pages = DEFAULT_PAGES
            idx_pg = self.combo_pages.findData(DEFAULT_PAGES)
        self._pages_limit = pages
        self._max_chars = compute_max_chars(self._pages_limit, self._chars_per_page)
        self.combo_pages.blockSignals(True)
        if idx_pg >= 0:
            self.combo_pages.setCurrentIndex(idx_pg)
        self.combo_pages.blockSignals(False)

        color_mode = (self.db.get_setting("textwriter_color_mode", "standard") or "standard").lower()
        seed_str = self.db.get_setting("textwriter_color_seed", "") or ""
        if seed_str.isdigit():
            self._color_seed = int(seed_str)
        idx_cm = self.combo_color_mode.findData(color_mode)
        if idx_cm < 0:
            color_mode = "standard"
            idx_cm = 0
        self._color_mode = color_mode
        self.combo_color_mode.blockSignals(True)
        self.combo_color_mode.setCurrentIndex(idx_cm)
        self.combo_color_mode.blockSignals(False)
        self.btn_shuffle_colors.setEnabled(self._color_mode in ("line", "word"))
        self.highlighter.set_color_mode(self._color_mode, self._color_seed)

        view_idx = int(self.db.get_setting("textwriter_view_mode", "0") or "0")
        self.combo_view.blockSignals(True)
        self.combo_view.setCurrentIndex(max(0, min(2, view_idx)))
        self.combo_view.blockSignals(False)
        self._on_view_mode_changed(self.combo_view.currentIndex())

        font_pt = int(self.db.get_setting("textwriter_font_size", "13") or "13")
        self.spin_font.blockSignals(True)
        self.spin_font.setValue(max(10, min(26, font_pt)))
        self.spin_font.blockSignals(False)
        self._apply_editor_font()

        arch_enabled = (self.db.get_setting("textwriter_auto_archive", "0") or "0") == "1"
        arch_path = self.db.get_setting("textwriter_archive_path", "") or ""
        self.edit_archive_path.setText(arch_path)
        self.chk_auto_archive.blockSignals(True)
        self.chk_auto_archive.setChecked(arch_enabled)
        self.chk_auto_archive.blockSignals(False)
        self.edit_archive_path.setEnabled(arch_enabled)
        self.btn_browse_archive.setEnabled(arch_enabled)

        self._sync_scroll = (self.db.get_setting("textwriter_sync_scroll", "0") or "0") == "1"
        self._refresh_sync_scroll_btn()

        saved_draft = self.db.get_setting("textwriter_draft", None)
        notes_raw = self.db.get_setting("textwriter_notes_json", "") or ""
        loaded_tabs: List[Dict[str, Any]] = []
        if notes_raw:
            try:
                parsed_tabs = json.loads(notes_raw)
                if isinstance(parsed_tabs, list):
                    loaded_tabs = [t for t in parsed_tabs if isinstance(t, dict)]
            except Exception:
                loaded_tabs = []
        if not loaded_tabs:
            initial_txt = saved_draft if saved_draft is not None else DEFAULT_WELCOME_NOTE
            loaded_tabs = [{
                "id": str(uuid.uuid4()),
                "title": "Note 1",
                "content": initial_txt,
                "pages": self._pages_limit,
                "color_mode": self._color_mode,
                "color_seed": self._color_seed,
            }]
        self._note_tabs = loaded_tabs
        try:
            act_idx = int(self.db.get_setting("textwriter_active_tab", "0") or "0")
        except ValueError:
            act_idx = 0
        self._active_note_idx = max(0, min(len(self._note_tabs) - 1, act_idx))
        self._rebuild_note_tab_bar()
        self._load_active_tab_into_editor()

        sep_key = (self.db.get_setting("textwriter_paste_separator", "none") or "none").lower()
        idx_sep = self.combo_paste_sep.findData(sep_key)
        self.combo_paste_sep.blockSignals(True)
        self.combo_paste_sep.setCurrentIndex(idx_sep if idx_sep >= 0 else 0)
        self.combo_paste_sep.blockSignals(False)

        try:
            delay_ms = int(self.db.get_setting("textwriter_paste_delay_ms", "0") or "0")
        except ValueError:
            delay_ms = 0
        idx_del = self.combo_paste_delay.findData(delay_ms)
        self.combo_paste_delay.blockSignals(True)
        self.combo_paste_delay.setCurrentIndex(idx_del if idx_del >= 0 else 0)
        self.combo_paste_delay.blockSignals(False)

        snip_raw = self.db.get_setting("textwriter_snippets_json", "") or ""
        try:
            s_list = json.loads(snip_raw) if snip_raw else []
            self._pinned_snippets = [str(x) for x in s_list if str(x)] if isinstance(s_list, list) else []
        except Exception:
            self._pinned_snippets = []
        self._rebuild_snippet_chips()

        kc_raw = (self.db.get_setting("textwriter_custom_paste_key_code", "") or "").strip()
        kl_raw = (self.db.get_setting("textwriter_custom_paste_key_label", "") or "").strip()
        try:
            kc_val = int(kc_raw) if kc_raw else None
        except ValueError:
            kc_val = None
        if kc_val is not None and kc_val > 0:
            self._custom_paste_key_code = kc_val
            self._custom_paste_key_label = kl_raw or self._format_qt_key_label(kc_val)
        else:
            self._custom_paste_key_code = None
            self._custom_paste_key_label = ""
        self._refresh_custom_paste_ui()
        self._last_copied_text = self.db.get_setting("textwriter_last_copied_text", "") or ""
        self._refresh_copy_last_ui()

        if hasattr(self, "spin_word_goal"):
            try:
                wg = max(0, int(self.db.get_setting("textwriter_daily_word_goal", "0") or "0"))
            except ValueError:
                wg = 0
            self.spin_word_goal.blockSignals(True)
            self.spin_word_goal.setValue(wg)
            self.spin_word_goal.blockSignals(False)
        if hasattr(self, "btn_zen_mode"):
            zen_on = self.db.get_setting("textwriter_zen_mode", "0") == "1"
            self.btn_zen_mode.blockSignals(True)
            self.btn_zen_mode.setChecked(zen_on)
            self.btn_zen_mode.blockSignals(False)
            self._apply_zen_mode_ui(zen_on)

    # ------------------------------------------------------------------
    # Sync Scroll & PBKDF2 Note Vault Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _is_tab_locked(tab: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(tab, dict):
            return False
        return bool(tab.get("is_locked") or is_vault_locked_payload(str(tab.get("content") or "")))

    def _is_active_tab_locked(self) -> bool:
        if not self._note_tabs:
            return False
        idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
        return self._is_tab_locked(self._note_tabs[idx])

    def _refresh_sync_scroll_btn(self) -> None:
        if not hasattr(self, "btn_sync_scroll"):
            return
        self.btn_sync_scroll.blockSignals(True)
        self.btn_sync_scroll.setChecked(self._sync_scroll)
        self.btn_sync_scroll.blockSignals(False)
        self.btn_sync_scroll.setObjectName("PrimaryBtn" if self._sync_scroll else "")
        self.btn_sync_scroll.style().unpolish(self.btn_sync_scroll)
        self.btn_sync_scroll.style().polish(self.btn_sync_scroll)

    def _on_sync_scroll_toggled(self, checked: bool) -> None:
        self._sync_scroll = bool(checked)
        self._refresh_sync_scroll_btn()
        if self._sync_scroll and not self._is_active_tab_locked():
            self._sync_scrollbar(self.editor.verticalScrollBar(), self.preview.verticalScrollBar())
        self._save_settings()
        self.lbl_status.setText("Sync Scroll enabled." if self._sync_scroll else "Sync Scroll disabled.")

    def _sync_scrollbar(self, source_bar, target_bar) -> None:
        if not self._sync_scroll or self._scroll_syncing or self._is_active_tab_locked():
            return
        src_max = source_bar.maximum()
        dst_max = target_bar.maximum()
        if src_max <= 0 or dst_max <= 0:
            return
        ratio = max(0.0, min(1.0, source_bar.value() / float(src_max)))
        target_val = int(round(ratio * dst_max))
        self._scroll_syncing = True
        try:
            if target_bar.value() != target_val:
                target_bar.setValue(target_val)
                updated_max = target_bar.maximum()
                if updated_max > 0 and updated_max != dst_max:
                    adjusted_val = int(round(ratio * updated_max))
                    if target_bar.value() != adjusted_val:
                        target_bar.setValue(adjusted_val)
        finally:
            self._scroll_syncing = False

    def _on_editor_scroll_changed(self, _value: int) -> None:
        self._sync_scrollbar(self.editor.verticalScrollBar(), self.preview.verticalScrollBar())

    def _on_preview_scroll_changed(self, _value: int) -> None:
        self._sync_scrollbar(self.preview.verticalScrollBar(), self.editor.verticalScrollBar())

    def _apply_vault_ui_state(self, locked: bool) -> None:
        self.editor.setReadOnly(locked)
        self.editor.setVisible(not locked)
        self.vault_overlay.setVisible(locked)
        self.btn_vault_lock.setText("🔓 Unlock" if locked else "🔒 Vault")
        self.btn_vault_lock.setObjectName("PrimaryBtn" if locked else "")
        self.btn_vault_lock.style().unpolish(self.btn_vault_lock)
        self.btn_vault_lock.style().polish(self.btn_vault_lock)
        for btn in (
            self.btn_h1, self.btn_h2, self.btn_h3, self.btn_bold, self.btn_italic,
            self.btn_strike, self.btn_code, self.btn_codeblock, self.btn_quote,
            self.btn_ul, self.btn_ol, self.btn_task, self.btn_hr, self.btn_link,
            self.btn_table, self.btn_time,
        ):
            btn.setEnabled(not locked)
        if hasattr(self, "outline_panel"):
            self._refresh_outline_navigator()

    def _toggle_outline_panel(self, visible: Optional[bool] = None) -> None:
        if not hasattr(self, "outline_panel"):
            return
        target = (not self.outline_panel.isVisible()) if visible is None else bool(visible)
        self.outline_panel.setVisible(target)
        if hasattr(self, "btn_outline") and self.btn_outline.isChecked() != target:
            self.btn_outline.blockSignals(True)
            self.btn_outline.setChecked(target)
            self.btn_outline.blockSignals(False)
        if target:
            self._refresh_outline_navigator()
            sizes = self.splitter.sizes()
            if len(sizes) == 3 and sizes[0] < 160:
                self.splitter.setSizes([210, max(240, sizes[1] - 110), max(200, sizes[2] - 100)])

    def _refresh_outline_navigator(self) -> None:
        if not hasattr(self, "outline_list"):
            return
        self.outline_list.clear()
        if self._is_active_tab_locked():
            self.outline_list.setEnabled(False)
            return
        self.outline_list.setEnabled(True)
        if not self.outline_panel.isVisible():
            return
        headings = extract_markdown_headings(self.editor.toPlainText())
        for h in headings:
            indent = "  " * max(0, int(h["level"]) - 1)
            item = QListWidgetItem(f"{indent}H{h['level']} · {h['title']}")
            item.setData(Qt.UserRole, int(h["block_index"]))
            item.setToolTip(f"Line {h['line']}")
            self.outline_list.addItem(item)

    def _jump_to_outline_item(self, item: QListWidgetItem) -> None:
        if item is None or self._is_active_tab_locked():
            return
        block_idx = item.data(Qt.UserRole)
        if block_idx is None:
            return
        blk = self.editor.document().findBlockByNumber(int(block_idx))
        if blk.isValid():
            cur = self.editor.textCursor()
            cur.setPosition(blk.position())
            self.editor.setTextCursor(cur)
            self.editor.ensureCursorVisible()
            self.editor.setFocus()

    def refresh_practice_hud(self) -> None:
        if not hasattr(self, "lbl_practice_hud"):
            return
        if self.db is None:
            self.lbl_practice_hud.setText("📿 Sankalp: 0")
            return
        try:
            from core.mantra_jaap_engine import active_mantra, compute_streak_stats, load_state_from_db
            st = load_state_from_db(self.db)
            sk = compute_streak_stats(active_mantra(st))
            today_c = int(sk.get("todayCount") or 0)
            tgt = int(sk.get("dailyTarget") or 0)
            txt = f"📿 Sankalp: {today_c:,} / {tgt:,}" if tgt > 0 else f"📿 Sankalp: {today_c:,}"
            self.lbl_practice_hud.setText(txt)
        except Exception:
            pass

    def _on_hud_mantra_plus(self) -> None:
        if self.receivers(SIGNAL("mantra_quick_increment_requested()")) > 0:
            self.mantra_quick_increment_requested.emit()
        elif self.db is not None:
            try:
                from core.mantra_jaap_engine import active_mantra, increment_jaap, load_state_from_db, save_state_to_db
                st = load_state_from_db(self.db)
                increment_jaap(active_mantra(st))
                save_state_to_db(self.db, st)
            except Exception:
                pass
        self.refresh_practice_hud()

    def _on_hud_loop_toggle(self) -> None:
        self.loop100_toggle_requested.emit()

    def set_loop_hud_playing(self, playing: bool) -> None:
        if hasattr(self, "btn_hud_loop_toggle"):
            self.btn_hud_loop_toggle.setText("⏸ Loop100" if playing else "▶ Loop100")

    def on_workspace_activated(self) -> None:
        self.refresh_practice_hud()

    def _on_vault_lock_clicked(self) -> None:
        if self._is_active_tab_locked():
            self._prompt_unlock_active_tab()
        else:
            self._prompt_lock_active_tab()

    def _prompt_lock_active_tab(self) -> None:
        p1, ok1 = QInputDialog.getText(
            self,
            "Lock Note in Vault",
            "Enter passphrase to encrypt this note:",
            QLineEdit.Password,
        )
        if not ok1:
            return
        if not p1:
            QMessageBox.warning(self, "Empty Passphrase", "Please enter a non-empty passphrase.")
            return
        p2, ok2 = QInputDialog.getText(
            self,
            "Confirm Vault Passphrase",
            "Re-enter passphrase to confirm:",
            QLineEdit.Password,
        )
        if not ok2:
            return
        if p1 != p2:
            QMessageBox.warning(self, "Passphrase Mismatch", "Passphrases do not match. Note was not locked.")
            return
        self.lock_active_note(p1)

    def lock_active_note(self, passphrase: str) -> bool:
        """Encrypt active tab content with PBKDF2-SHA256 + HMAC-SHA256 and enable locked shield."""
        self._stop_auto_paste()
        self._sync_active_tab_from_editor()
        if not self._note_tabs:
            return False
        idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
        tab = self._note_tabs[idx]
        if self._is_tab_locked(tab):
            return True
        plaintext = str(tab.get("content") or "")
        sealed = seal_note_vault(plaintext, passphrase)
        tab["content"] = sealed
        tab["is_locked"] = True

        self.editor.blockSignals(True)
        self.editor.setPlainText("")
        self.editor.document().clearUndoRedoStacks()
        self.editor.blockSignals(False)
        self._apply_vault_ui_state(True)
        self._rebuild_note_tab_bar()
        self._update_stats()
        self._update_preview()
        self._save_settings()
        self.lbl_status.setText("Note encrypted and locked in PBKDF2 Vault.")
        return True

    def _prompt_unlock_active_tab(self) -> None:
        passphrase, ok = QInputDialog.getText(
            self,
            "Unlock Vault Note",
            "Enter passphrase to unlock this note:",
            QLineEdit.Password,
        )
        if not ok:
            return
        try:
            self.unlock_active_note(passphrase)
        except ValueError as exc:
            QMessageBox.warning(self, "Unlock Failed", str(exc))
            self.lbl_status.setText("Unlock failed: invalid passphrase or corrupted vault note.")

    def unlock_active_note(self, passphrase: str) -> bool:
        """Decrypt active locked tab using passphrase; fails closed with ValueError on mismatch."""
        if not self._note_tabs:
            return False
        idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
        tab = self._note_tabs[idx]
        token = str(tab.get("content") or "")
        plaintext = unseal_note_vault(token, passphrase)
        tab["content"] = plaintext
        tab["is_locked"] = False

        self._apply_vault_ui_state(False)
        self.editor.blockSignals(True)
        self.editor.setPlainText(plaintext)
        self.editor.document().clearUndoRedoStacks()
        self.editor.blockSignals(False)
        self._rebuild_note_tab_bar()
        self._enforce_rolling_limit()
        self._update_stats()
        self._update_preview()
        self._save_settings()
        self.lbl_status.setText("Vault note unlocked.")
        return True

    def _sync_active_tab_from_editor(self) -> None:
        if not self._note_tabs:
            self._note_tabs = [{
                "id": str(uuid.uuid4()),
                "title": "Note 1",
                "content": self.editor.toPlainText(),
                "pages": self._pages_limit,
                "color_mode": self._color_mode,
                "color_seed": self._color_seed,
                "purged_lines": self._purged_lines_offset,
                "sync_scroll": self._sync_scroll,
                "is_locked": False,
            }]
            self._active_note_idx = 0
            return
        idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
        tab = self._note_tabs[idx]
        if not self._is_tab_locked(tab):
            tab["content"] = self.editor.toPlainText()
            tab["is_locked"] = False
        else:
            tab["is_locked"] = True
        tab["pages"] = self._pages_limit
        tab["color_mode"] = self._color_mode
        tab["color_seed"] = self._color_seed
        tab["purged_lines"] = self._purged_lines_offset
        tab["sync_scroll"] = self._sync_scroll

    def _load_active_tab_into_editor(self) -> None:
        if not self._note_tabs:
            return
        idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
        tab = self._note_tabs[idx]
        pages = int(tab.get("pages") or self._pages_limit or DEFAULT_PAGES)
        self._pages_limit = pages
        self._max_chars = compute_max_chars(pages, self._chars_per_page)
        idx_pg = self.combo_pages.findData(pages)
        if idx_pg >= 0:
            self.combo_pages.blockSignals(True)
            self.combo_pages.setCurrentIndex(idx_pg)
            self.combo_pages.blockSignals(False)
        cm = str(tab.get("color_mode") or "standard").lower()
        self._color_mode = cm
        if tab.get("color_seed"):
            self._color_seed = int(tab["color_seed"])
        idx_cm = self.combo_color_mode.findData(cm)
        self.combo_color_mode.blockSignals(True)
        self.combo_color_mode.setCurrentIndex(idx_cm if idx_cm >= 0 else 0)
        self.combo_color_mode.blockSignals(False)
        self.btn_shuffle_colors.setEnabled(self._color_mode in ("line", "word"))
        self._purged_lines_offset = max(0, int(tab.get("purged_lines") or 0))
        self._inline_word_offset = 0
        self.highlighter.set_line_offset(self._purged_lines_offset, 0)
        self.highlighter.set_color_mode(self._color_mode, self._color_seed)

        if "sync_scroll" in tab:
            self._sync_scroll = bool(tab.get("sync_scroll"))
        self._refresh_sync_scroll_btn()

        locked = self._is_tab_locked(tab)
        tab["is_locked"] = locked
        if locked and self._auto_paste_timer.isActive():
            self._stop_auto_paste()
        self.editor.blockSignals(True)
        self.editor.setPlainText("" if locked else str(tab.get("content") or ""))
        self.editor.document().clearUndoRedoStacks()
        self.editor.blockSignals(False)
        self._apply_vault_ui_state(locked)
        self._update_stats()
        self._update_preview()
        if hasattr(self, "outline_panel") and self.outline_panel.isVisible():
            self._refresh_outline_navigator()

    def _rebuild_note_tab_bar(self) -> None:
        self.note_tab_bar.blockSignals(True)
        while self.note_tab_bar.count() > 0:
            self.note_tab_bar.removeTab(0)
        for t in self._note_tabs:
            title = str(t.get("title") or "Note")
            label = f"🔒 {title}" if self._is_tab_locked(t) else title
            self.note_tab_bar.addTab(label)
        if self._note_tabs:
            self._active_note_idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
            self.note_tab_bar.setCurrentIndex(self._active_note_idx)
        self.note_tab_bar.blockSignals(False)

    def get_note_tab_count(self) -> int:
        return len(self._note_tabs)

    def add_note_tab(self, title: Optional[str] = None) -> int:
        self._sync_active_tab_from_editor()
        idx_new = len(self._note_tabs)
        tname = (title or "").strip() or f"Note {idx_new + 1}"
        self._note_tabs.append({
            "id": str(uuid.uuid4()),
            "title": tname,
            "content": "",
            "pages": self._pages_limit,
            "color_mode": self._color_mode,
            "color_seed": self._color_seed,
            "sync_scroll": self._sync_scroll,
            "is_locked": False,
        })
        self._active_note_idx = idx_new
        self._rebuild_note_tab_bar()
        self._load_active_tab_into_editor()
        self._save_settings()
        return idx_new

    def switch_note_tab(self, index: int) -> None:
        if not (0 <= index < len(self._note_tabs)):
            return
        if index != self._active_note_idx:
            self._sync_active_tab_from_editor()
            self._active_note_idx = index
            self._rebuild_note_tab_bar()
            self._load_active_tab_into_editor()
            self._save_settings()

    def _on_note_tab_changed(self, index: int) -> None:
        if 0 <= index < len(self._note_tabs) and index != self._active_note_idx:
            self._sync_active_tab_from_editor()
            self._active_note_idx = index
            self._load_active_tab_into_editor()
            self._save_settings()

    def _rename_note_tab(self, index: int) -> None:
        if not (0 <= index < len(self._note_tabs)):
            return
        cur_name = str(self._note_tabs[index].get("title") or f"Note {index + 1}")
        name, ok = QInputDialog.getText(self, "Rename Note Tab", "Tab title:", text=cur_name)
        if ok and name.strip():
            self._note_tabs[index]["title"] = name.strip()
            self._rebuild_note_tab_bar()
            self._save_settings()

    def _close_note_tab(self, index: int) -> None:
        if len(self._note_tabs) <= 1 or not (0 <= index < len(self._note_tabs)):
            return
        self._sync_active_tab_from_editor()
        tab = self._note_tabs[index]
        content = str(tab.get("content") or "").strip()
        title = str(tab.get("title") or f"Note {index + 1}")
        if content and content != DEFAULT_WELCOME_NOTE.strip():
            ans = QMessageBox.question(
                self,
                "Close Note Tab",
                f"Close '{title}'? Unsaved notes in this tab will be discarded.",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
        self._note_tabs.pop(index)
        if index < self._active_note_idx:
            self._active_note_idx -= 1
        self._active_note_idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
        self._rebuild_note_tab_bar()
        self._load_active_tab_into_editor()
        self._save_settings()

    def add_pinned_snippet(self, text: str) -> None:
        clean = str(text or "")
        if not clean:
            return
        if clean not in self._pinned_snippets:
            self._pinned_snippets.append(clean)
            self._rebuild_snippet_chips()
            self._save_settings()

    def get_pinned_snippets(self) -> List[str]:
        return list(self._pinned_snippets)

    def _prompt_pin_snippet(self) -> None:
        sel = self.editor.textCursor().selectedText().replace("\u2029", "\n").strip()
        if not sel:
            clip = QApplication.clipboard()
            sel = (clip.text() if clip else "").strip()
        val, ok = QInputDialog.getText(self, "Pin Quick Snippet", "Snippet text to copy to clipboard cleanly:", text=sel[:120])
        if ok and val:
            self.add_pinned_snippet(val)

    def _rebuild_snippet_chips(self) -> None:
        while self.snippets_layout.count() > 1:
            it = self.snippets_layout.takeAt(1)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        for idx, snip in enumerate(self._pinned_snippets[:10]):
            preview_lbl = snip.replace("\n", " ")[:20] + ("..." if len(snip) > 20 else "")
            chip = QPushButton(f"📋 {preview_lbl}")
            chip.setFocusPolicy(Qt.NoFocus)
            chip.setStyleSheet("padding: 2px 8px; font-size: 11px;")
            chip.setToolTip(f"Copy '{snip[:120]}' to clipboard (Right-click to remove)")
            chip.clicked.connect(lambda _=False, s=snip: self._copy_snippet_to_clipboard(s))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(lambda _pos, i=idx: self._remove_snippet(i))
            self.snippets_layout.addWidget(chip)
        self.snippets_layout.addStretch()

    def _copy_snippet_to_clipboard(self, snip: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(snip)
        self.editor.setFocus()
        self.lbl_status.setText(f"Copied snippet '{snip[:28]}' to clipboard.")

    def _remove_snippet(self, idx: int) -> None:
        if 0 <= idx < len(self._pinned_snippets):
            self._pinned_snippets.pop(idx)
            self._rebuild_snippet_chips()
            self._save_settings()

    def _open_archive_drawer(self) -> None:
        path = self.edit_archive_path.text().strip()
        dlg = QDialog(self)
        dlg.setWindowTitle("Purged Archive Viewer")
        dlg.resize(620, 420)
        lay = QVBoxLayout(dlg)
        info = QLabel(f"Archive File: {path or '(No archive path configured yet)'}")
        info.setObjectName("CardSub")
        lay.addWidget(info)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                txt.setPlainText(content[-80000:])
            except Exception as exc:
                txt.setPlainText(f"Unable to read archive: {exc}")
        else:
            txt.setPlainText("Archive file is empty or has not been created yet.")
        lay.addWidget(txt, 1)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(dlg.accept)
        lay.addWidget(btn_close)
        dlg.exec()

    def reload_from_db(self) -> None:
        if hasattr(self, "_save_timer"):
            self._save_timer.stop()
        was_init = getattr(self, "_initialized", True)
        self._initialized = False
        try:
            self._load_saved_settings()
            self._update_stats()
            self._update_preview()
        finally:
            self._initialized = was_init

    def _active_draft_for_storage(self) -> str:
        if self._is_active_tab_locked():
            idx = max(0, min(len(self._note_tabs) - 1, self._active_note_idx))
            return str(self._note_tabs[idx].get("content") or "")
        return self.editor.toPlainText()

    def _save_draft_only(self) -> None:
        if not self.db or not getattr(self, "_initialized", False):
            return
        self._sync_active_tab_from_editor()
        self.db.set_setting("textwriter_draft", self._active_draft_for_storage())
        self.db.set_setting("textwriter_notes_json", json.dumps(self._note_tabs, ensure_ascii=False))
        self.db.set_setting("textwriter_active_tab", str(self._active_note_idx))

    def _save_settings(self) -> None:
        if not self.db or not getattr(self, "_initialized", False):
            return
        self._sync_active_tab_from_editor()
        self.db.set_setting("textwriter_pages", str(self._pages_limit))
        self.db.set_setting("textwriter_color_mode", self._color_mode)
        self.db.set_setting("textwriter_color_seed", str(self._color_seed))
        self.db.set_setting("textwriter_view_mode", str(self.combo_view.currentIndex()))
        self.db.set_setting("textwriter_font_size", str(self.spin_font.value()))
        self.db.set_setting("textwriter_auto_archive", "1" if self.chk_auto_archive.isChecked() else "0")
        self.db.set_setting("textwriter_archive_path", self.edit_archive_path.text().strip())
        self.db.set_setting("textwriter_sync_scroll", "1" if self._sync_scroll else "0")
        self.db.set_setting("textwriter_paste_separator", str(self.combo_paste_sep.currentData() or "none"))
        self.db.set_setting("textwriter_paste_delay_ms", str(self.combo_paste_delay.currentData() or 0))
        self.db.set_setting("textwriter_snippets_json", json.dumps(self._pinned_snippets, ensure_ascii=False))
        self.db.set_setting("textwriter_notes_json", json.dumps(self._note_tabs, ensure_ascii=False))
        self.db.set_setting("textwriter_active_tab", str(self._active_note_idx))
        self.db.set_setting(
            "textwriter_custom_paste_key_code",
            str(self._custom_paste_key_code) if self._custom_paste_key_code is not None else "",
        )
        self.db.set_setting("textwriter_custom_paste_key_label", self._custom_paste_key_label or "")
        if self._last_copied_text:
            self.db.set_setting("textwriter_last_copied_text", self._last_copied_text)
        if hasattr(self, "spin_word_goal"):
            self.db.set_setting("textwriter_daily_word_goal", str(self.spin_word_goal.value()))
        if hasattr(self, "btn_zen_mode"):
            self.db.set_setting("textwriter_zen_mode", "1" if self.btn_zen_mode.isChecked() else "0")
        self.db.set_setting("textwriter_draft", self._active_draft_for_storage())

    def _apply_zen_mode_ui(self, enabled: bool) -> None:
        self.editor.setCenterOnScroll(bool(enabled))
        if hasattr(self, "btn_zen_mode"):
            self.btn_zen_mode.setText("🧘 Zen: ON" if enabled else "🧘 Zen")
        if enabled:
            self._on_cursor_pos_zen()

    def _on_zen_mode_toggled(self, checked: bool) -> None:
        self._apply_zen_mode_ui(bool(checked))
        self.lbl_status.setText(
            "Zen Typewriter Mode ON — active line centered vertically."
            if checked
            else "Zen Typewriter Mode OFF."
        )
        self._save_settings()

    def _on_cursor_pos_zen(self) -> None:
        if self._is_trimming:
            return
        if hasattr(self, "btn_zen_mode") and self.btn_zen_mode.isChecked():
            try:
                self.editor.centerCursor()
            except Exception:
                pass

    def build_tab_diff_text(self, idx_a: int, idx_b: int) -> str:
        """Return unified diff between two unlocked note tabs (skipping locked vault tabs)."""
        self._sync_active_tab_from_editor()
        if not (0 <= idx_a < len(self._note_tabs) and 0 <= idx_b < len(self._note_tabs)):
            return ""
        ta = self._note_tabs[idx_a]
        tb = self._note_tabs[idx_b]
        if self._is_tab_locked(ta) or self._is_tab_locked(tb):
            return "[Locked vault tabs cannot be diffed until unlocked.]"
        a_lines = str(ta.get("content") or "").splitlines(keepends=True)
        b_lines = str(tb.get("content") or "").splitlines(keepends=True)
        diff = list(difflib.unified_diff(
            a_lines,
            b_lines,
            fromfile=str(ta.get("title") or f"Tab {idx_a + 1}"),
            tofile=str(tb.get("title") or f"Tab {idx_b + 1}"),
            n=3,
        ))
        return "".join(diff) if diff else "No differences between selected tabs."

    def _open_tab_diff_dialog(self) -> None:
        self._sync_active_tab_from_editor()
        if len(self._note_tabs) < 2:
            QMessageBox.information(self, "Compare Note Tabs", "Create at least 2 note tabs to compare differences.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Compare Note Tabs (Unified Diff)")
        dlg.resize(680, 440)
        lay = QVBoxLayout(dlg)
        top = QHBoxLayout()
        cb_a = QComboBox()
        cb_b = QComboBox()
        for i, tab in enumerate(self._note_tabs):
            title = str(tab.get("title") or f"Note {i + 1}")
            cb_a.addItem(title, i)
            cb_b.addItem(title, i)
        cb_a.setCurrentIndex(0)
        cb_b.setCurrentIndex(min(1, len(self._note_tabs) - 1))
        top.addWidget(QLabel("From:"))
        top.addWidget(cb_a, 1)
        top.addWidget(QLabel("To:"))
        top.addWidget(cb_b, 1)
        lay.addLayout(top)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        lay.addWidget(txt, 1)

        def _refresh() -> None:
            txt.setPlainText(self.build_tab_diff_text(int(cb_a.currentData() or 0), int(cb_b.currentData() or 0)))

        cb_a.currentIndexChanged.connect(lambda _i: _refresh())
        cb_b.currentIndexChanged.connect(lambda _i: _refresh())
        _refresh()
        btn_ok = QPushButton("Close")
        btn_ok.clicked.connect(dlg.accept)
        lay.addWidget(btn_ok, 0, Qt.AlignRight)
        dlg.exec()

    # ------------------------------------------------------------------
    # Markdown Editing & Formatting Helpers
    # ------------------------------------------------------------------
    def _guard_unlocked_action(self) -> bool:
        if self._is_active_tab_locked():
            self.lbl_status.setText("Unlock this note tab before editing, searching, or exporting.")
            return False
        return True

    def _wrap_selection(self, left: str, right: str, placeholder: str) -> None:
        if not self._guard_unlocked_action():
            return
        cur = self.editor.textCursor()
        selected = cur.selectedText().replace("\u2029", "\n")
        if selected:
            if selected.startswith(left) and selected.endswith(right) and len(selected) >= len(left) + len(right):
                inner = selected[len(left): len(selected) - len(right)]
                cur.insertText(inner)
            else:
                cur.insertText(f"{left}{selected}{right}")
        else:
            cur.insertText(f"{left}{placeholder}{right}")
            # Highlight placeholder for instant overwrite
            cur.movePosition(QTextCursor.Left, QTextCursor.MoveAnchor, len(right))
            cur.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, len(placeholder))
            self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def _toggle_line_prefix(self, prefix: str) -> None:
        if not self._guard_unlocked_action():
            return
        cur = self.editor.textCursor()
        cur.beginEditBlock()
        start_block = self.editor.document().findBlock(cur.selectionStart()).blockNumber()
        end_pos = cur.selectionEnd()
        end_block = self.editor.document().findBlock(end_pos).blockNumber()

        for blk_num in range(start_block, end_block + 1):
            blk = self.editor.document().findBlockByNumber(blk_num)
            line_cur = QTextCursor(blk)
            line_cur.movePosition(QTextCursor.StartOfBlock)
            txt = blk.text()
            if txt.startswith(prefix):
                line_cur.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, len(prefix))
                line_cur.removeSelectedText()
            else:
                line_cur.insertText(prefix)
        cur.endEditBlock()
        self.editor.setFocus()

    def _insert_snippet(self, snippet: str) -> None:
        if not self._guard_unlocked_action():
            return
        cur = self.editor.textCursor()
        cur.insertText(snippet)
        self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def _insert_code_block(self) -> None:
        if not self._guard_unlocked_action():
            return
        cur = self.editor.textCursor()
        selected = cur.selectedText().replace("\u2029", "\n") or "code here"
        cur.insertText(f"\n```\n{selected}\n```\n")
        self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def _insert_table(self) -> None:
        tbl = (
            "\n| Column 1 | Column 2 | Column 3 |\n"
            "| :--- | :---: | ---: |\n"
            "| Item A | Details | Value |\n"
            "| Item B | Details | Value |\n"
        )
        self._insert_snippet(tbl)

    def _insert_timestamp(self) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        self._insert_snippet(f"`{stamp}` ")

    # ------------------------------------------------------------------
    # Find & Replace + File Operations
    # ------------------------------------------------------------------
    def _toggle_find_bar(self) -> None:
        vis = not self.find_bar.isVisible()
        self.find_bar.setVisible(vis)
        if vis:
            self.edit_find.setFocus()
            self.edit_find.selectAll()

    def _open_find_bar(self) -> None:
        self.find_bar.setVisible(True)
        self.edit_find.setFocus()
        self.edit_find.selectAll()

    def _find_next(self) -> None:
        if not self._guard_unlocked_action():
            return
        query = self.edit_find.text()
        if not query:
            return
        if not self.editor.find(query):
            # Wrap search to start
            cur = self.editor.textCursor()
            cur.movePosition(QTextCursor.Start)
            self.editor.setTextCursor(cur)
            if not self.editor.find(query):
                self.lbl_status.setText(f"No matches found for '{query}'.")

    def _replace_current(self) -> None:
        if not self._guard_unlocked_action():
            return
        query = self.edit_find.text()
        repl = self.edit_replace.text()
        if not query:
            return
        cur = self.editor.textCursor()
        if cur.hasSelection() and cur.selectedText() == query:
            cur.insertText(repl)
        self._find_next()

    def _replace_all(self) -> None:
        if not self._guard_unlocked_action():
            return
        query = self.edit_find.text()
        repl = self.edit_replace.text()
        if not query:
            return
        text = self.editor.toPlainText()
        count = text.count(query)
        if count > 0:
            self.editor.setPlainText(text.replace(query, repl))
            self.lbl_status.setText(f"Replaced {count} occurrence(s) of '{query}'.")

    def _new_note(self) -> None:
        if not self._guard_unlocked_action():
            return
        if self.editor.toPlainText().strip():
            ans = QMessageBox.question(
                self,
                "New Blank Note",
                "Clear the current note buffer and start fresh?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
        self.current_file_path = ""
        self.total_purged_chars = 0
        self._purged_lines_offset = 0
        self._inline_word_offset = 0
        self.highlighter.set_line_offset(0, 0)
        self.editor.clear()
        self._save_draft_only()
        self.lbl_status.setText("Started a fresh blank Markdown note.")

    def open_file(self, path: str) -> None:
        """Load a Markdown or text file directly without modal file or error dialogs."""
        if path and os.path.isfile(path):
            if self._is_active_tab_locked():
                self.add_note_tab(os.path.basename(path))
            self._load_file_path(path, show_error_dialog=False)

    def _open_file(self) -> None:
        if not self._guard_unlocked_action():
            return
        p, _ = QFileDialog.getOpenFileName(
            self,
            "Open Markdown or Text File",
            os.path.dirname(self.current_file_path) if self.current_file_path else os.path.expanduser("~"),
            "Markdown & Text (*.md *.markdown *.txt);;All Files (*)",
        )
        if p:
            self._load_file_path(p, show_error_dialog=True)

    def _load_file_path(self, p: str, show_error_dialog: bool = True) -> None:
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            self.current_file_path = p
            # Guard large files by pre-slicing tail before inserting into QPlainTextEdit -> zero freeze!
            if len(content) > self._max_chars:
                cut = compute_trim_pos(content, self._max_chars)
                kept = content[cut:]
                self.total_purged_chars += cut
                self._purged_lines_offset += content[:cut].count("\n")
                self._inline_word_offset = 0
                self.highlighter.set_line_offset(self._purged_lines_offset, 0)
                self.editor.setPlainText(kept)
                self.lbl_status.setText(
                    f"Opened {os.path.basename(p)} (kept latest {len(kept):,} chars; trimmed older {cut:,} chars)."
                )
            else:
                self.editor.setPlainText(content)
                self.lbl_status.setText(f"Opened {os.path.basename(p)}.")
        except Exception as exc:
            self.lbl_status.setText(f"Could not open file: {exc}")
            if show_error_dialog:
                QMessageBox.warning(self, "Open Failed", f"Could not open file:\n{exc}")

    def _save_markdown_as(self) -> None:
        if not self._guard_unlocked_action():
            return
        default_path = self.current_file_path or os.path.join(os.path.expanduser("~"), "TextWriter_Note.md")
        p, _ = QFileDialog.getSaveFileName(
            self,
            "Save Markdown Note",
            default_path,
            "Markdown Files (*.md);;Text Files (*.txt);;All Files (*)",
        )
        if not p:
            return
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.editor.toPlainText())
            self.current_file_path = p
            self.lbl_status.setText(f"Saved note to {p}.")
        except Exception as exc:
            QMessageBox.warning(self, "Save Failed", f"Could not save file:\n{exc}")

    def _export_html(self) -> None:
        if not self._guard_unlocked_action():
            return
        default_path = os.path.join(os.path.expanduser("~"), "TextWriter_Export.html")
        p, _ = QFileDialog.getSaveFileName(
            self,
            "Export Rendered HTML",
            default_path,
            "HTML Files (*.html)",
        )
        if not p:
            return
        try:
            self._update_preview()
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.preview.toHtml())
            self.lbl_status.setText(f"Exported HTML to {p}.")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", f"Could not export HTML:\n{exc}")

    def _copy_all(self) -> None:
        if not self._guard_unlocked_action():
            return
        self._ignore_clipboard_capture = True
        try:
            QApplication.clipboard().setText(self.editor.toPlainText())
        finally:
            self._ignore_clipboard_capture = False
        self.lbl_status.setText("Copied entire active note to clipboard.")

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def apply_theme(self, theme_name: str) -> None:
        self.update_theme_ui(theme_name)

    def update_theme_ui(self, theme_name: str) -> None:
        key = (theme_name or "dark").lower()
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, key)
        is_light_surface = not is_dark_theme(key)
        if hasattr(self, "lbl_buf_hdr"):
            accent = "#005A9E" if is_light_surface else "#3aa0ff"
            self.lbl_buf_hdr.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {accent}; letter-spacing: 0.5px;")
        if hasattr(self, "lbl_pk_hdr"):
            accent = "#005A9E" if is_light_surface else "#3aa0ff"
            self.lbl_pk_hdr.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {accent};")
        if hasattr(self, "lbl_purged_stat"):
            warn_hex = "#9A6700" if is_light_surface else "#E8A838"
            self.lbl_purged_stat.setStyleSheet(f"font-size: 11px; color: {warn_hex}; font-weight: 600;")
        if hasattr(self, "highlighter"):
            self.highlighter.set_theme(key)

        if key == "liquid_glass":
            css = (
                "body { color: #F2F7FF; font-family: 'Segoe UI', sans-serif; line-height: 1.6; }"
                "h1, h2, h3 { color: #5BE8FF; }"
                "code, pre { background-color: rgba(255,255,255,28); color: #A6F0FF; padding: 2px 5px; border-radius: 4px; }"
                "blockquote { border-left: 3px solid #4AE8FF; padding-left: 10px; color: #BEE0FF; }"
                "table { border-collapse: collapse; margin: 8px 0; }"
                "th, td { border: 1px solid rgba(175,225,255,60); padding: 6px 10px; }"
                "a { color: #6CEBFF; }"
            )
            ed_style = "QPlainTextEdit { background: rgba(7, 18, 38, 175); color: #F2F7FF; border: none; border-radius: 10px; }"
            pv_style = "QTextBrowser { background: rgba(7, 18, 38, 175); color: #F2F7FF; border: none; border-radius: 10px; }"
        elif key == "neumorphism":
            css = (
                "body { color: #1E2738; font-family: 'Segoe UI', sans-serif; line-height: 1.6; }"
                "h1, h2, h3 { color: #365CE0; }"
                "code, pre { background-color: #D7DFE9; color: #9E2A47; padding: 2px 5px; border-radius: 4px; }"
                "blockquote { border-left: 3px solid #4D74F9; padding-left: 10px; color: #526078; }"
                "table { border-collapse: collapse; margin: 8px 0; }"
                "th, td { border: 1px solid #C0CAD8; padding: 6px 10px; }"
                "a { color: #365CE0; }"
            )
            ed_style = "QPlainTextEdit { background: #E9EEF5; color: #1E2738; border: none; border-radius: 10px; }"
            pv_style = "QTextBrowser { background: #E9EEF5; color: #1E2738; border: none; border-radius: 10px; }"
        elif is_light_surface:
            css = (
                "body { color: #1B1B1E; font-family: 'Segoe UI', sans-serif; line-height: 1.6; }"
                "h1, h2, h3 { color: #005A9E; }"
                "code, pre { background-color: #EFEFF2; color: #A31515; padding: 2px 5px; border-radius: 4px; }"
                "blockquote { border-left: 3px solid #0078D4; padding-left: 10px; color: #555555; }"
                "table { border-collapse: collapse; margin: 8px 0; }"
                "th, td { border: 1px solid #D0D0D5; padding: 6px 10px; }"
                "a { color: #0066CC; }"
            )
            ed_style = "QPlainTextEdit { background: #FFFFFF; color: #1B1B1E; border: none; }"
            pv_style = "QTextBrowser { background: #FFFFFF; color: #1B1B1E; border: none; }"
        else:
            css = (
                "body { color: #EAEAEF; font-family: 'Segoe UI', sans-serif; line-height: 1.6; }"
                "h1, h2, h3 { color: #56B6FF; }"
                "code, pre { background-color: #2B2B30; color: #CE9178; padding: 2px 5px; border-radius: 4px; }"
                "blockquote { border-left: 3px solid #3AA0FF; padding-left: 10px; color: #A6A6B2; }"
                "table { border-collapse: collapse; margin: 8px 0; }"
                "th, td { border: 1px solid #3C3C44; padding: 6px 10px; }"
                "a { color: #4FC1FF; }"
            )
            ed_style = "QPlainTextEdit { background: #1B1B1F; color: #EAEAEF; border: none; }"
            pv_style = "QTextBrowser { background: #1B1B1F; color: #EAEAEF; border: none; }"

        self.preview.document().setDefaultStyleSheet(css)
        self.editor.setStyleSheet(ed_style)
        self.preview.setStyleSheet(pv_style)
        if hasattr(self, "vault_overlay"):
            if key == "liquid_glass":
                ov_style = (
                    "QFrame#VaultOverlay { background: rgba(7, 18, 38, 195); "
                    "border: 1px solid rgba(150, 242, 255, 110); border-radius: 12px; }"
                )
            elif key == "neumorphism":
                ov_style = (
                    "QFrame#VaultOverlay { background: #E9EEF5; "
                    "border: 1px solid #B6C1D1; border-radius: 12px; }"
                )
            elif is_light_surface:
                ov_style = (
                    "QFrame#VaultOverlay { background: #F8FAFC; "
                    "border: 1px solid #D0D7E2; border-radius: 10px; }"
                )
            else:
                ov_style = (
                    "QFrame#VaultOverlay { background: #141822; "
                    "border: 1px solid #28344B; border-radius: 10px; }"
                )
            self.vault_overlay.setStyleSheet(ov_style)
        self._update_preview()

    def flush_state_to_db(self) -> None:
        self._save_timer.stop()
        self._save_settings()

    def dispose_workspace(self) -> None:
        self._auto_paste_timer.stop()
        self._preview_timer.stop()
        self._save_timer.stop()
        self._word_count_timer.stop()
        self._outline_timer.stop()
        self.shutdown()

    def shutdown(self) -> None:
        self._stop_auto_paste()
        self._preview_timer.stop()
        self._save_timer.stop()
        self._word_count_timer.stop()
        self._outline_timer.stop()
        self._stop_capture_paste_key()
        if self._clipboard_connected:
            cb = QApplication.clipboard()
            if cb is not None and hasattr(cb, "dataChanged"):
                try:
                    cb.dataChanged.disconnect(self._on_clipboard_data_changed)
                except Exception:
                    pass
            self._clipboard_connected = False
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        self._save_settings()
        self.archive_writer.flush_and_stop(timeout=2.0)

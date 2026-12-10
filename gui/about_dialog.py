"""About & Detailed Documentation Dialog for Hyper Set Tools.
Shared cleanly across Welcome Screen, HyperVideo Win, and MP4Auto Processor.
"""

from __future__ import annotations
import os
import sys
from typing import Optional
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QTabWidget, QWidget, QTextBrowser, QMessageBox
)
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QPixmap, QDesktopServices

from core.hardware import HardwareManager
from core.process_utils import find_ffmpeg_binary

DOCS_URL = "https://github.com/tom123451989/Hyper-Video-Win#readme"


def get_resource_file(rel_path: str) -> str:
    """Resolve bundled resource or documentation path for dev and PyInstaller builds."""
    if hasattr(sys, "_MEIPASS"):
        p = os.path.join(sys._MEIPASS, rel_path)
        if os.path.exists(p):
            return p
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


class AboutDialog(QDialog):
    """Fluent About & How-To-Use Dialog with clickable complete documentation links."""

    def __init__(self, hardware_mgr: Optional[HardwareManager] = None, active_app: str = "Hyper Set Tools", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self.active_app = active_app
        self.setWindowTitle("About Hyper Set Tools — Documentation & Guide")
        self.resize(740, 580)
        self.setMinimumSize(640, 480)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        # Header Card
        hdr_card = QFrame()
        hdr_card.setObjectName("Card")
        hdr_layout = QHBoxLayout(hdr_card)
        hdr_layout.setSpacing(16)

        icon_path = get_resource_file(os.path.join("resources", "icon.png"))
        if os.path.exists(icon_path):
            lbl_icon = QLabel()
            pix = QPixmap(icon_path).scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl_icon.setPixmap(pix)
            hdr_layout.addWidget(lbl_icon)

        info_col = QVBoxLayout()
        info_col.setSpacing(3)

        lbl_title = QLabel("Hyper Set Tools — Production Edition (v2.3.0)")
        lbl_title.setStyleSheet("font-size: 18px; font-weight: 700;")
        info_col.addWidget(lbl_title)

        lbl_dev = QLabel("Developer: Chotu TPP  •  Windows / Ubuntu Linux / macOS Suite")
        lbl_dev.setStyleSheet("font-size: 13px; font-weight: 600; color: #0078D4;")
        info_col.addWidget(lbl_dev)

        lbl_apps = QLabel(
            f"Active Workspace: {self.active_app}  |  Includes: HyperVideo Win, MP4Auto, HyperBatch Renamer, Text Writer, Mantra Jaap & HyperSheets Grid"
        )
        lbl_apps.setObjectName("CardSub")
        info_col.addWidget(lbl_apps)

        hdr_layout.addLayout(info_col, 1)
        layout.addWidget(hdr_card)

        # Tabbed Overview & Quick Start Guide
        tabs = QTabWidget()

        # Tab 1: Brief How-To-Use (Both Apps)
        guide_browser = QTextBrowser()
        guide_browser.setOpenExternalLinks(True)
        guide_browser.setHtml(self._build_brief_guide_html())
        tabs.addTab(guide_browser, "📖 Quick Start & How to Use")

        # Tab 2: App & System Details
        details_browser = QTextBrowser()
        details_browser.setOpenExternalLinks(True)
        details_browser.setHtml(self._build_system_details_html())
        tabs.addTab(details_browser, "ℹ️ App Details & Hardware")

        layout.addWidget(tabs, 1)

        # Documentation Links Card
        docs_card = QFrame()
        docs_card.setObjectName("NestedOptionsFrame")
        docs_row = QHBoxLayout(docs_card)
        docs_row.setContentsMargins(12, 10, 12, 10)
        docs_row.setSpacing(10)

        lbl_doc_hint = QLabel(
            f"<b>Complete Documentation:</b> "
            f"<a href='{DOCS_URL}' style='color:#3aa0ff;'>Online GitHub Guide</a>"
        )
        lbl_doc_hint.setOpenExternalLinks(True)
        lbl_doc_hint.setTextInteractionFlags(Qt.TextBrowserInteraction)
        docs_row.addWidget(lbl_doc_hint, 1)

        self.btn_open_offline_docs = QPushButton("📘 Open Complete Offline User Guide")
        self.btn_open_offline_docs.setObjectName("PrimaryBtn")
        self.btn_open_offline_docs.setCursor(Qt.PointingHandCursor)
        self.btn_open_offline_docs.clicked.connect(self._open_offline_documentation)
        docs_row.addWidget(self.btn_open_offline_docs)

        self.btn_open_online_docs = QPushButton("🌐 Open Online Docs")
        self.btn_open_online_docs.setCursor(Qt.PointingHandCursor)
        self.btn_open_online_docs.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(DOCS_URL))
        )
        docs_row.addWidget(self.btn_open_online_docs)

        layout.addWidget(docs_card)

        # Close button row
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_close = QPushButton("Close")
        self.btn_close.setMinimumWidth(100)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def _build_brief_guide_html(self) -> str:
        return """
        <div style="font-family: 'Segoe UI', sans-serif; line-height: 1.55; padding: 6px;">
          <h3 style="color: #3aa0ff; margin-top: 4px;">⚡ 1. HyperVideo Win (Multi-Round Speed &amp; Concat)</h3>
          <ul>
            <li><b>Step 1:</b> Pick or drag-and-drop a video file, then verify or choose your output folder.</li>
            <li><b>Step 2:</b> Set your <i>Speed-Up Factor</i> (0.001x to 1T&times;), <i>Join Times</i>, and <i>Full Repeats</i> (uncapped).</li>
            <li><b>Step 3:</b> Adjust Audio Boost %, True-Peak Studio Limiter, and Target GPU/CPU Encoder.</li>
            <li><b>Step 4:</b> Click <b>Add to Queue</b> or <b>Start Processing Now</b> and monitor speed, FPS, and ETA live.</li>
          </ul>

          <h3 style="color: #3aa0ff;">🎬 2. MP4Auto Processor (Cumulative Prefix Merger)</h3>
          <ul>
            <li><b>Step 1:</b> Browse to a folder containing numbered MP4 files (e.g. <code>SSH1.mp4</code>, <code>SSH2.mp4</code>).</li>
            <li><b>Step 2:</b> Enter the exact <i>Filename Prefix</i> (e.g. <code>SSH</code>) and click <b>Scan MP4 Files</b>.</li>
            <li><b>Step 3:</b> Enter <i>Target Duration</i> (<code>30</code>, <code>01:30</code>, or <code>00:05:00</code>) and <i>Auto Process Count (Cycles)</i>.</li>
            <li><b>Step 4 (Optional Retention):</b> Enable <b>Keep Latest MP4s (1–1000)</b> so if the folder reaches e.g. 101+ files, the app automatically keeps only the latest 100 MP4s and deletes older ones.</li>
            <li><b>Step 5:</b> Click <b>START CUMULATIVE PROCESSING</b> — each cycle outputs <code>Prefix + Sum(Suffixes).mp4</code> and feeds it into the next cycle.</li>
          </ul>

          <h3 style="color: #3aa0ff;">📝 3. HyperBatch Renamer (Safe Bulk File Renamer)</h3>
          <ul>
            <li><b>Step 1:</b> Click <b>Choose Folder...</b> or <b>Add Files...</b> (optionally check <i>Include subfolders</i>).</li>
            <li><b>Step 2:</b> Pick <i>Sequential</i> or <i>Custom Template</i> (<code>{prefix} {suffix} {number} {name} {ext}</code>), start/step/padding, and sort order.</li>
            <li><b>Step 3:</b> Inspect the live Preview Table (highlights <code>Ready</code>, <code>UNCHANGED</code>, or <code>CONFLICT</code>), then click <b>RENAME FILES</b>.</li>
            <li><b>Step 4:</b> Click <b>Undo Last Rename</b> anytime to safely restore original filenames (history saved across sessions), or export a CSV plan.</li>
          </ul>

          <h3 style="color: #3aa0ff;">✍️ 4. Text Writer (Rolling Page Markdown Notebook)</h3>
          <ul>
            <li><b>Rolling Buffer (Anti-Freeze):</b> Choose from <b>2 to 100 pages</b> (~6,000 to 300,000 chars, default 3 pages). Once exceeded, older text at the start is purged automatically so typing never lags.</li>
            <li><b>Random Text &amp; Line Colors:</b> Select <i>Random Line Colors</i> or <i>Random Word Colors</i> (plus <i>Shuffle</i>) in the top bar to colorize lines or words vibrantly across both editor and preview.</li>
            <li><b>Modern Markdown Toolbar &amp; Preview:</b> Toggle Headings (<code>H1–H3</code>), <b>Bold</b>, <i>Italic</i>, Strikethrough, Code, Lists, Task Checklists, Blockquotes, Links, Tables, and live Split/Write/Preview modes.</li>
            <li><b>Optional Background Archive &amp; Custom Paste Key:</b> Enable <i>Archive purged text to file</i> to save trimmed text asynchronously, and click <i>🎯 Map Key</i> to bind any keyboard key as a full-speed hold-to-repeat Paste shortcut inside the editor.</li>
          </ul>

          <h3 style="color: #3aa0ff;">ॐ 5. Mantra Jaap (Digital &amp; Physical Mala Counter)</h3>
          <ul>
            <li><b>Multi-Mantra &amp; Sessions:</b> Create multiple mantras with top-center deity photo, editable scrollable text, and isolated practice sessions.</li>
            <li><b>Unified Digital + Physical Mala Counting:</b> Tap <b>COUNT JAAP (+1)</b> (or press <code>Space</code> or any custom mapped keyboard key via <b>Map Key</b>) and log completed physical beads via <b>Add Physical Mala (108 beads)</b>. Undo supports both single counts and full physical mala entries cleanly.</li>
            <li><b>Android Capacitor JSON Backup Portability:</b> Import and export JSON backups compatible with your Android Mantra Jaap app; all data auto-saves persistently inside <code>hyper_video.db</code>.</li>
          </ul>

          <h3 style="color: #3aa0ff;">📊 6. HyperSheets Grid (Desktop Spreadsheet &amp; Formula Studio)</h3>
          <ul>
            <li><b>Full Grid &amp; Styling Tools:</b> Edit cells directly or via the <code>fx</code> formula bar, merge/unmerge blocks, color fills &amp; text, apply borders, horizontal/vertical alignment, text wrap, font families/sizes, and number formats (<code>₹</code>, <code>$</code>, <code>%</code>, decimals).</li>
            <li><b>Live Formula Engine &amp; Data Tools:</b> Supports <code>=SUM</code>, <code>=AVERAGE</code>, <code>=COUNT</code>, <code>=COUNTA</code>, <code>=COUNTIF</code>, <code>=SUMIF</code>, <code>=IF</code>, <code>=IFERROR</code>, <code>=CONCAT</code>, <code>=ROUND</code>, arithmetic, ranges, cross-sheet references, Fill Down/Right (<code>Ctrl+D</code>/<code>Ctrl+R</code>), Sort, Filter, Find/Replace (<code>Ctrl+F</code>), and Undo/Redo (<code>Ctrl+Z</code>/<code>Ctrl+Y</code>).</li>
            <li><b>SQLite Workbook Library &amp; File I/O:</b> Create, open, duplicate, rename, and delete workbooks stored cleanly in <code>hyper_video.db</code>, or open/export Excel (<code>.xlsx</code>), <code>.csv</code>, <code>.tsv</code>, <code>.json</code>, <code>.html</code>, and PDF.</li>
          </ul>

          <p style="margin-top: 10px;">
            👉 Click <b>"Open Complete Offline User Guide"</b> below for detailed formulas, screenshots workflow, and troubleshooting!
          </p>
        </div>
        """

    def _build_system_details_html(self) -> str:
        ffmpeg_path = find_ffmpeg_binary("ffmpeg")
        ffprobe_path = find_ffmpeg_binary("ffprobe")
        hw_lines = ""
        if self.hardware_mgr:
            for d in self.hardware_mgr.devices:
                codecs = ", ".join(d.supported_codecs) if d.supported_codecs else "CPU Fallback"
                hw_lines += f"<li><b>{d.vendor}</b>: {d.display_name} ({codecs})</li>"
        else:
            hw_lines = "<li>Hardware manager info unavailable</li>"

        return f"""
        <div style="font-family: 'Segoe UI', sans-serif; line-height: 1.55; padding: 6px;">
          <h3 style="color: #3aa0ff; margin-top: 4px;">📦 Application Details</h3>
          <ul>
            <li><b>Suite Name:</b> Hyper Set Tools</li>
            <li><b>Version:</b> 2.3.0 Production Edition</li>
            <li><b>Developer:</b> Chotu TPP</li>
            <li><b>Included Modules:</b> HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer, Mantra Jaap &amp; HyperSheets Grid</li>
            <li><b>Python / Qt Runtime:</b> Python {sys.version.split()[0]} (PySide6 Fluent UI)</li>
          </ul>

          <h3 style="color: #3aa0ff;">🔧 Media Binaries</h3>
          <ul>
            <li><b>FFmpeg:</b> <code>{ffmpeg_path}</code></li>
            <li><b>FFprobe:</b> <code>{ffprobe_path}</code></li>
          </ul>

          <h3 style="color: #3aa0ff;">🚀 Detected Processing Hardware</h3>
          <ul>{hw_lines}</ul>
        </div>
        """

    def _open_offline_documentation(self) -> None:
        guide_path = get_resource_file(os.path.join("docs", "USER_GUIDE.html"))
        if os.path.exists(guide_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(guide_path))
        else:
            QDesktopServices.openUrl(QUrl(DOCS_URL))

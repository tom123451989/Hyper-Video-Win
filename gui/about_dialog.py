"""About & Detailed Documentation Dialog for Hyper Set Tools.
Shared cleanly across Welcome Screen, HyperVideo Win, and MP4Auto Processor.
"""

from __future__ import annotations
import os
import sys
import tempfile
from typing import Any, Dict, Optional
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QTabWidget, QWidget, QTextBrowser, QMessageBox, QProgressDialog
)
from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QPixmap, QDesktopServices

from core.app_updater import (
    APP_VERSION,
    DOCS_URL,
    RELEASES_URL,
    compare_release_versions,
    download_verified_asset,
    fetch_latest_release,
    launch_downloaded_installer,
    parse_semver,
)
from core.hardware import HardwareManager
from core.process_utils import find_ffmpeg_binary
from gui.components import WorkerTaskRunner


def check_latest_github_release(
    repo: str = "tom123451989/Hyper-Video-Win",
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Query GitHub Releases API for latest version + platform installer asset on explicit user check."""
    return fetch_latest_release(repo=repo, timeout=timeout)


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
    _update_checked = Signal(dict)

    def __init__(self, hardware_mgr: Optional[HardwareManager] = None, active_app: str = "Hyper Set Tools", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.hardware_mgr = hardware_mgr
        self.active_app = active_app
        self._runner = WorkerTaskRunner(self)
        self._closed = False
        self.setWindowTitle("About Hyper Set Tools — Documentation & Guide")
        self.resize(740, 580)
        self.setMinimumSize(640, 480)
        self._update_checked.connect(self._show_update_result)
        self._build_ui()

    def closeEvent(self, event) -> None:
        self._closed = True
        super().closeEvent(event)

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

        lbl_title = QLabel(f"Hyper Set Tools — Prism Workspace OS (v{APP_VERSION})")
        lbl_title.setStyleSheet("font-size: 18px; font-weight: 700;")
        info_col.addWidget(lbl_title)

        lbl_dev = QLabel("Developer: Chotu TPP  •  Windows / Ubuntu Linux / macOS Suite")
        lbl_dev.setStyleSheet("font-size: 13px; font-weight: 600; color: #0078D4;")
        info_col.addWidget(lbl_dev)

        lbl_apps = QLabel(
            f"Active Workspace: {self.active_app}  |  11-App Suite: HyperVideo Win, MP4Auto, Renamer, Text Writer, Mantra Jaap, HyperSheets, MC6 Counter, VL1 Grid, PDFViewer4, 500x Image Grid & 100x Audio Looper"
        )
        lbl_apps.setWordWrap(True)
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

        self.btn_check_updates = QPushButton("🔄 Check Updates")
        self.btn_check_updates.setCursor(Qt.PointingHandCursor)
        self.btn_check_updates.clicked.connect(self._on_check_updates_clicked)
        docs_row.addWidget(self.btn_check_updates)

        layout.addWidget(docs_card)

        # Close button row
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_close = QPushButton("Close")
        self.btn_close.setMinimumWidth(100)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def _on_check_updates_clicked(self) -> None:
        self.btn_check_updates.setEnabled(False)
        self.btn_check_updates.setText("Checking...")
        self._runner.submit(
            check_latest_github_release,
            on_result=self._update_checked.emit,
            on_error=lambda msg: self._update_checked.emit(
                {"ok": False, "current": APP_VERSION, "latest": "", "has_update": False, "url": RELEASES_URL, "error": msg}
            ),
        )

    def _show_update_result(self, res: Dict[str, Any]) -> None:
        if self._closed:
            return
        self.btn_check_updates.setEnabled(True)
        self.btn_check_updates.setText("🔄 Check Updates")
        if not res.get("ok"):
            QMessageBox.warning(
                self,
                "Update Check Failed",
                f"Could not reach GitHub Releases:\n{res.get('error', 'Network error')}",
            )
            return
        if res.get("has_update"):
            asset = res.get("asset") if isinstance(res.get("asset"), dict) else None
            if asset and asset.get("browser_download_url"):
                name = str(asset.get("name") or "installer")
                ans = QMessageBox.question(
                    self,
                    "Update Available",
                    f"Version {res['latest']} is available (current: v{res['current']}).\n"
                    f"Installer: {name}\n\n"
                    "Download & verify SHA-256 installer now? (Click No to open releases page instead.)",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                )
                if ans == QMessageBox.Yes:
                    self._download_and_launch_update(asset, str(res.get("sha256") or ""))
                elif ans == QMessageBox.No:
                    QDesktopServices.openUrl(QUrl(res["url"]))
            else:
                ans = QMessageBox.question(
                    self,
                    "Update Available",
                    f"A new version ({res['latest']}) is available (current: v{res['current']}).\nOpen the release download page?",
                    QMessageBox.Yes | QMessageBox.No,
                )
                if ans == QMessageBox.Yes:
                    QDesktopServices.openUrl(QUrl(res["url"]))
        else:
            QMessageBox.information(
                self,
                "Up to Date",
                f"You are running the latest version (v{res['current']}).",
            )

    def _download_and_launch_update(self, asset: Dict[str, Any], sha256_hex: str) -> None:
        name = os.path.basename(str(asset.get("name") or "HyperSetTools_Update.exe"))
        url = str(asset.get("browser_download_url") or "")
        expected_size = int(asset.get("size") or 0)
        dl_dir = os.path.join(tempfile.gettempdir(), "HyperSetTools_Updates")
        dest_path = os.path.join(dl_dir, name)

        prog = QProgressDialog(f"Downloading & verifying {name}...", "Hide", 0, 0, self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setAutoClose(True)
        prog.show()

        def _do_download() -> Dict[str, Any]:
            return download_verified_asset(
                url=url,
                dest_path=dest_path,
                expected_sha256=sha256_hex,
                expected_size=expected_size,
            )

        def _on_dl_ok(info: Dict[str, Any]) -> None:
            prog.close()
            if self._closed:
                return
            verified_lbl = "SHA-256 verified" if info.get("sha256_verified") else "downloaded & size checked"
            ans = QMessageBox.question(
                self,
                "Installer Ready",
                f"Successfully {verified_lbl}:\n{info['path']}\n\nLaunch installer now?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans == QMessageBox.Yes:
                launch_downloaded_installer(str(info["path"]))

        def _on_dl_err(msg: str) -> None:
            prog.close()
            if self._closed:
                return
            QMessageBox.warning(self, "Update Download Failed", f"Could not verify or download installer:\n{msg}")

        self._runner.submit(_do_download, on_result=_on_dl_ok, on_error=_on_dl_err)

    def _build_brief_guide_html(self) -> str:
        return """
        <div style="font-family: 'Segoe UI', sans-serif; line-height: 1.55; padding: 6px;">
          <h3 style="color: #38bdf8; margin-top: 4px;">✨ Prism Workspace OS v7.0.0 Flagship Architecture &amp; Upgrades</h3>
          <ul>
            <li><b>Prism Halo 3D Identity, DWM Mica/Acrylic &amp; Reduce Motion:</b> Custom <b>Prism Halo v7.0</b> icon + duotone chrome SVG icons, Windows 11 <code>DWMWA_SYSTEMBACKDROP_TYPE</code> Mica/Acrylic window backdrop, <b>Reduce Motion</b> accessibility toggle, 5 themes (including <b>Midnight OLED</b> with <code>hypernova</code> config compatibility), and 6 dynamic accent presets with instant QSS disk caching.</li>
            <li><b>Spatial Multi-Pane Layouts, Saved Scenes &amp; Asset Shelf:</b> Switch seamlessly between <b>1x1 Single</b>, <b>Split L|R</b>, <b>Split T|B</b>, <b>1+2 Cockpit</b>, and <b>2x2 Quad</b> grids; save/restore <b>Workspace Scenes</b> from the Hub or <code>Ctrl+K</code>; and pin cross-app files in the shared <b>Asset Shelf</b> inside the Activity Drawer.</li>
            <li><b>Thermal Guard Hysteresis, Multi-GPU Balancing &amp; Workflows v2:</b> Automatic temperature hysteresis throttling (pause at threshold, cool <code>5°C</code> before resume), multi-GPU encoder balancing, and Visual Workflow Builder v2 with <code>{last_output}</code> / <code>{last_folder}</code> / <code>{date}</code> token chaining, Dry-Run validation, and <code>textwriter_append</code>, <code>spreadsheet_append_row</code>, and <code>loop100_scene</code> steps.</li>
            <li><b>Prism Workspace OS 11-App v7 Upgrades:</b> HyperVideo Win <b>Storyboard Keyframe Strip</b>, Batch Profile Matrix &amp; post-job workflow trigger; MP4Auto <b>Live Diff Preview</b> &amp; Hub-synced Watch badge; HyperBatch Renamer <b>Multi-Batch Rollback Timeline</b> &amp; Preset Chaining; Text Writer <code>Ctrl+Shift+O</code> <b>Heading Outline</b>, auto-expanding <code>;snippet</code> triggers &amp; Linked Practice pill; Mantra Jaap <b>365-Day Sankalp Heatmap</b> &amp; synthesized <b>Ambient Drone Resonance</b>; MC6 <b>Milestone Achievement Vault</b> &amp; live ops/sec ETA; HyperSheets <b><code>XLOOKUP</code> / <code>VLOOKUP</code> / <code>IFS</code> / <code>TEXTJOIN</code></b>, <b>Quick Pivot Summary</b> &amp; multi-step Undo/Redo; VL1 <b>Synced Scene Presets</b>, Global Speed (<code>0.25x–4x</code>) &amp; Synced Scrub; PDFViewer4 <b>FTS5 Bookmarks/Margin Notes</b>, Copy Page Text &amp; Jump Strip; 500i cached tile filters &amp; 4-image Comparison Strip; and Loop100 <b>Soundscape Scene Mixer</b>, Master Fade &amp; Auto-Duck.</li>
          </ul>

          <h3 style="color: #3aa0ff;">⚡ 1. HyperVideo Win (Multi-Round Speed &amp; Concat + Auto-Chain)</h3>
          <ul>
            <li><b>Step 1:</b> Pick or drag-and-drop a video file, then verify or choose your output folder.</li>
            <li><b>Step 2:</b> Set your <i>Speed-Up Factor</i> (0.001x to 1T&times;), <i>Join Times</i>, and <i>Full Repeats</i> (uncapped).</li>
            <li><b>Step 3:</b> Adjust Audio Boost %, True-Peak Studio Limiter, Target GPU/CPU Encoder, and optional <b>Post-Job Auto-Chain</b> (headless <i>Renamer Preset</i> or <i>MP4Auto Drop</i> triggered automatically on verified completion).</li>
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

          <h3 style="color: #3aa0ff;">📊 6. HyperSheets Grid (Virtualized Spreadsheet &amp; Formula Studio)</h3>
          <ul>
            <li><b>Virtualized 60 FPS Grid &amp; 4-Quadrant Freeze Panes:</b> Backed by a sparse <code>QTableView</code> / <code>QAbstractTableModel</code> engine with shared 4-quadrant Freeze Panes for instant scrolling and zero-lag batch fills.</li>
            <li><b>Full Grid &amp; Styling Tools:</b> Edit cells directly or via the <code>fx</code> formula bar, merge/unmerge blocks, color fills &amp; text, apply borders, horizontal/vertical alignment, text wrap, font families/sizes, and number formats (<code>₹</code>, <code>$</code>, <code>%</code>, decimals).</li>
            <li><b>Live Formula Engine &amp; Data Tools:</b> Supports <code>=SUM</code>, <code>=AVERAGE</code>, <code>=COUNT</code>, <code>=COUNTA</code>, <code>=COUNTIF</code>, <code>=SUMIF</code>, <code>=IF</code>, <code>=IFERROR</code>, <code>=CONCAT</code>, <code>=ROUND</code>, arithmetic, ranges, cross-sheet references, Fill Down/Right (<code>Ctrl+D</code>/<code>Ctrl+R</code>), Sort, Filter, Find/Replace (<code>Ctrl+F</code>), and Undo/Redo (<code>Ctrl+Z</code>/<code>Ctrl+Y</code>).</li>
            <li><b>SQLite Workbook Library &amp; File I/O:</b> Create, open, duplicate, rename, and delete workbooks stored cleanly in <code>hyper_video.db</code>, or open/export Excel (<code>.xlsx</code>), <code>.csv</code>, <code>.tsv</code>, <code>.json</code>, <code>.html</code>, and PDF.</li>
          </ul>

          <h3 style="color: #3aa0ff;">⚡ 7. Hyper Mantra Counter (MC6 Hyper-Scale Engine)</h3>
          <ul>
            <li><b>Hyper-Ops 1–10:</b> Standard Add, Multiply, Exponentiation (<code>^</code>), Tetration (<code>&uarr;&uarr;</code>) up to Decation (<code>&uarr;&uarr;&uarr;&uarr;&uarr;&uarr;&uarr;&uarr;</code>) with arbitrary-exponent scientific notation.</li>
            <li><b>Turbo, Boost &amp; Right-Click Lock:</b> Toggle Turbo (<code>50K/tick</code> up to <code>Googol</code> &amp; <code>Googolplex</code>), hold Trigger/Repeat for up to <code>1 Crore&times;</code> Boost, right-click Repeat to swap Turbo &harr; Normal Auto-Repeat (`1s` to `0.0039ms`), search daily history, upload deity image, and switch Light/Dark/Sattvic mood — saved completely offline in SQLite.</li>
          </ul>

          <h3 style="color: #3aa0ff;">📺 8. MP4 Grid Player (VL1 — 1 to 10,000 Players)</h3>
          <ul>
            <li><b>Local Video + YouTube/Shorts/Direct URLs:</b> Browse any local video (MP4/MOV/MKV are transparently cached to open WebM via bundled FFmpeg) or paste YouTube/Shorts/Direct URLs with <code>t=</code>/<code>start=</code> timestamps.</li>
            <li><b>Smart Viewport Pool:</b> Simultaneous live grid up to 48 players, and virtualized active pooling from 49 up to 10,000 tiles with Play All, Pause All, Repeat All, Mute All, and per-tile Remove.</li>
          </ul>

          <h3 style="color: #3aa0ff;">📄 9. PDF Thumbnail Viewer (PDFViewer4)</h3>
          <ul>
            <li><b>100% Offline Thumbnails:</b> Powered by <code>QtPdf</code> with eager first-5-page priority rendering + lazy viewport scroll queue, bounded LRU cache, 60px–280px size presets, and click-to-zoom High-Res Inspector.</li>
          </ul>

          <h3 style="color: #3aa0ff;">🖼️ 10. 500x Image Grid (500i)</h3>
          <ul>
            <li><b>High-Speed Tile Duplicator:</b> Draws 500 bordered 30&times;30px cover-cropped copies (configurable 1–2,000 copies &amp; pixel sizes) at 60 FPS using a single cached GPU pixmap.</li>
          </ul>

          <h3 style="color: #3aa0ff;">🎵 11. 100x Audio Looper (Loop100)</h3>
          <ul>
            <li><b>Batch Looping Audio Grid:</b> Loads MP3/WAV/OGG/M4A into 100 looping players with Master Volume, Loop toggle, Play/Pause All, and all 10 batch range controls (<code>Play/Pause 1-10</code> through <code>91-100</code>).</li>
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
            <li><b>Suite Name:</b> Hyper Set Tools — Prism Workspace OS</li>
            <li><b>Version:</b> 7.0.0 Prism Workspace OS Edition</li>
            <li><b>Developer:</b> Chotu TPP</li>
            <li><b>Included Modules (11 Apps):</b> HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer, Mantra Jaap, HyperSheets Grid, Hyper Mantra Counter (MC6), MP4 Grid Player (VL1), PDF Thumbnail Viewer, 500x Image Grid &amp; 100x Audio Looper</li>
            <li><b>Python / Qt Runtime:</b> Python {sys.version.split()[0]} (PySide6 Prism Workspace OS UI)</li>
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

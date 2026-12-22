# Hyper Set Tools v5.0.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver **Hyper Set Tools v5.0.0** (Option A Full Flagship + Newly Designed Aurora Prism App Icon & Direct App Shortcuts) across all 11 workspaces, background automation, thermal/ARM64 parity, and cross-platform packaging.

**Architecture:** Preserve the sub-300ms `MainWindow` + `WorkspaceTabHost` lazy singleton architecture, `ThemeTokens` compiled QSS (`Obsidian Dark`, `Alabaster Light`, `Liquid Glass`, `Neumorphism`), debounced SQLite WAL persistence (`hyper_video.db`), and non-blocking `QThreadPool` / Signal bridges while adding a shared native `PySide6.QtMultimedia` fallback layer, system tray + thermal guard controller, workflow recipe engine, and per-app `.ico` / shortcut generator.

**Tech Stack:** Python 3.12/3.13, `PySide6 >= 6.6.0` (`QtCore`, `QtGui`, `QtWidgets`, `QtSvg`, `QtPdf`, `QtPdfWidgets`, `QtMultimedia`, `QtMultimediaWidgets`, optional `QtWebEngineWidgets`), `Pillow`, `openpyxl`, `psutil`, `ctypes` Win32 (`pdh.dll`, `atiadlxx.dll`, `IShellLinkW`, `DeviceIoControl`), FFmpeg/FFprobe, PyInstaller.

**Spec:** `C:\Users\tom12\.gemini\antigravity\brain\2ad9bd65-2e16-46e3-a9cc-2b3b658c7d95\v5_0_0_upgrade_plan.md`

## Global Constraints
- Keep `requirements.txt` free of third-party packages unavailable on PyPI `win_arm64` / `win_amd64` / Linux / macOS; use Python stdlib + PySide6/Pillow/openpyxl/psutil only.
- Preserve existing `hyper_video.db` schema backwards compatibility via additive migrations and safe defaults (`ALTER TABLE` / JSON `setdefault`).
- All subprocess calls MUST use `core.process_utils.run_silent` / `CREATE_NO_WINDOW` on Windows and execute off the GUI thread.
- Keep `test_unix_installer_scripts_present_and_lf_endings` passing: `.sh`, `.command`, and `.github/workflows/*.yml` must keep LF line endings.
- Maintain strict 8px spacing grid and 4-theme parity (`dark`, `light`, `glass`, `neumorphism`) across every new widget/dialog.

## Review Focus
- `main.py --app <invalid_key>` or missing file argument must fall back cleanly to Hub or toast warning rather than crashing startup.
- `QtMultimedia` or `QtWebEngine` missing/stubbed on Windows ARM64 or headless Linux CI (`QT_QPA_PLATFORM=offscreen`) must fall back gracefully without raising unhandled exceptions.
- Thermal Guard auto-pause must include hysteresis (e.g., pause at `>= threshold`, resume only after cooling `>= 5C` below threshold) and must never pause non-queued user manual controls permanently.
- Encrypted Text Writer notes must fail closed on wrong passphrase without corrupting ciphertext or plain SQLite backup exports.
- Scheduled Auto Cloud Backup & In-App Updater must validate file paths/extensions, verify non-empty downloads/hashes, and avoid blocking UI close (`flush_pending_settings` first).

---

### Task 1: Aurora Prism v5.0 Master Icon, Per-App `.ico` Badges & `--app` Direct Shortcuts

**Files:**
- Modify: `create_icon.py:1-100`
- Modify: `installer_app/win_integration.py:15-35, 160-240, 360-445`
- Modify: `installer_app/setup_ui.py:320-350, 520-585`
- Modify: `main.py:30-97`
- Modify: `gui/main_window.py:100-270`
- Modify: `gui/welcome_screen.py:320-430, 610-660`
- Modify: `build_release.py:120-210`
- Test: `tests/test_v5_architecture.py` (new test file)

**Interfaces:**
- Produces: `create_icon.create_app_icon(output_dir="resources") -> dict[str, str]`, `create_icon.create_workspace_ico_badges(output_dir="resources/app_icons") -> dict[str, str]`, `main.py --app <workspace_key> [path]`, `installer_app.win_integration.create_app_shortcut(target_dir, app_key, title, location="desktop"|"startmenu", icon_path="")`.

- [ ] **Step 1: Write failing tests for Aurora Prism icon & per-app `.ico` generation + `--app` parsing + shortcut arguments**
  Assert `create_icon.create_app_icon()` creates `512x512` `icon.png` + multi-size `icon.ico`, `create_workspace_ico_badges()` creates valid `.ico` files for all 11 `WORKSPACE_SPECS` keys, `main.parse_launch_args(["--app", "mantrajaap"])` extracts `app_key="mantrajaap"`, and `create_windows_shortcut(..., arguments="--app mantrajaap")` sets shortcut arguments cleanly.
- [ ] **Step 2: Run test to verify failure**
  Run: `pytest tests/test_v5_architecture.py -k icon -v` -> Expected FAIL (`parse_launch_args` / `create_workspace_ico_badges` undefined).
- [ ] **Step 3: Implement Aurora Prism v5.0 icon redesign, per-app SVG-backed `.ico` generator, `--app` CLI flag, Start Menu `Apps` shortcuts & Hub "Create Shortcut" menu**
- [ ] **Step 4: Re-run tests & verify PASS**

---

### Task 2: System Tray Controller, Floating Telemetry/Jaap HUD, Thermal Guard & TabHardware Sparklines

**Files:**
- Create: `gui/system_tray.py`
- Modify: `core/hardware.py:720-760, 1050-1131`
- Modify: `core/scheduler.py:60-180`
- Modify: `gui/tab_hardware.py:30-145`
- Modify: `gui/main_window.py:240-310, 1425-1565`
- Modify: `gui/tab_settings.py:45-210`
- Test: `tests/test_v5_architecture.py`

**Interfaces:**
- Produces: `gui.system_tray.StudioTrayController`, `gui.system_tray.FloatingTelemetryHUD`, `HardwareManager.evaluate_thermal_guard(telem, threshold_c=85.0, hysteresis_c=5.0, currently_paused=False) -> tuple[bool, str]`, `gui.tab_hardware.TelemetrySparklineWidget`.

- [ ] **Step 1: Write failing tests for Thermal Guard hysteresis (`>=85C` pause, `>80C` hold, `<=80C` resume), Tray controller actions (`QSystemTrayIcon` optional/headless safe), and `TelemetrySparklineWidget` series updates**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement `StudioTrayController`, `FloatingTelemetryHUD` (CPU/RAM/GPU/HDD live % + C + `+1 Jaap`), Thermal Guard scheduler hook with Settings toggle/threshold spinbox, and rolling 5-minute metric sparklines in `TabHardware`**
- [ ] **Step 4: Run tests & verify PASS**

---

### Task 3: Native `QtMultimedia` Backends for `Loop100` & `VL1` (Windows ARM64 Parity)

**Files:**
- Create: `core/native_media_backend.py`
- Modify: `gui/tab_loop100.py:45-383`
- Modify: `gui/tab_vl1_grid.py:40-448`
- Modify: `HyperVideoWin.spec:13-68`
- Test: `tests/test_v5_architecture.py`

**Interfaces:**
- Consumes: `gui.web_host.is_webengine_supported()`, `core.loop100_engine`, `core.vl1_engine`
- Produces: `core.native_media_backend.NativeAudioPool` (pure `QtMultimedia.QMediaPlayer` + `QAudioOutput` pool with batch play/pause/volume/loop), `NativeVideoGridFallback` (thumbnail/looping tile grid for local MP4s on non-WebEngine environments like Windows ARM64).

- [ ] **Step 1: Write failing tests simulating `is_webengine_supported() == False` across `Loop100Workspace` & `Vl1GridWorkspace` verifying native audio pool controls & local video tile rendering work without WebEngine**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement `NativeAudioPool` + `NativeVideoTilePanel`, wire clean fallback automatically when Chromium WebEngine is unavailable (and optional toggle), ensure `HyperVideoWin.spec` includes `PySide6.QtMultimedia` & `PySide6.QtMultimediaWidgets`**
- [ ] **Step 4: Run `tests/test_v3_media_and_viewers.py` & `tests/test_v5_architecture.py` -> PASS**

---

### Task 4: HyperVideo Win Pre-Queue Trim/Crop + Target-MB Bitrate Calculator & MP4Auto Auto-Watch

**Files:**
- Modify: `core/ffmpeg_engine.py:40-260`
- Modify: `core/mp4auto_engine.py:380-495`
- Modify: `gui/tab_queue.py:80-420`
- Modify: `gui/tab_mp4auto.py:120-520`
- Test: `tests/test_v5_architecture.py`

**Interfaces:**
- Produces: `core.ffmpeg_engine.compute_target_video_bitrate_kbps(target_mb, duration_sec, audio_kbps=128) -> int`, `VideoEngine` `-ss`/`-to`/crop filter args, `MP4AutoWorkspace.set_watch_mode(enabled: bool)`.

- [ ] **Step 1: Write failing tests for target-MB bitrate calculation, FFmpeg command trim/crop flags, and debounced MP4Auto folder-watch trigger**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement Trim In/Out + Crop presets + Target-MB calculator in `TabQueue`, FFmpeg filter builder in `core/ffmpeg_engine.py`, and background file-stability watcher toggle in `MP4AutoWorkspace`**
- [ ] **Step 4: Run tests & verify PASS**

---

### Task 5: Mantra Jaap & MC6 Read View Line-Tracker, Ambient Sound Synth & 365-Day Heatmap

**Files:**
- Modify: `core/mantra_jaap_engine.py:180-656`
- Modify: `gui/tab_mantra_jaap.py:550-1150`
- Modify: `gui/tab_hyper_mantra.py:200-550`
- Test: `tests/test_mantra_jaap.py`

**Interfaces:**
- Produces: `compute_practice_heatmap(state, days=365) -> list[tuple[str, int]]`, `SoundChimePlayer.toggle_ambient(kind: str, enabled: bool)`, `MantraHeatmapWidget` (interactive 52-week `QPainter` calendar heatmap), Read View auto-advancing highlighted line tracker (`highlightEveryN`).

- [ ] **Step 1: Write failing tests for 365-day heatmap aggregation, Read View verse highlight stepping (`count // N % total_lines`), and procedural ambient `.wav` generation**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement engine functions, `QPainter` 52-week heatmap card, Read View line highlight stepper, and subtle ambient tanpura/bell audio toggle**
- [ ] **Step 4: Run `pytest tests/test_mantra_jaap.py tests/test_hyper_mantra.py -v` -> PASS**

---

### Task 6: Text Writer Sync Scroll & PBKDF2 Authenticated Note Vault Lock

**Files:**
- Modify: `core/text_writer_engine.py:1-220`
- Modify: `gui/tab_text_writer.py:280-1150`
- Test: `tests/test_text_writer.py`

**Interfaces:**
- Produces: `seal_note_vault(plaintext: str, passphrase: str) -> str`, `unseal_note_vault(token: str, passphrase: str) -> str` (using stdlib `hashlib.pbkdf2_hmac` + `hmac.compare_digest` + `secrets`), `TextWriterWorkspace` Sync Scroll toggle & per-tab Lock/Unlock Vault dialog.

- [ ] **Step 1: Write failing tests for PBKDF2 vault seal/unseal roundtrip, wrong-passphrase `ValueError`, per-tab lock UI hiding plaintext until unlocked, and synchronized editor-preview scroll ratio**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement `seal_note_vault`/`unseal_note_vault`, lock overlay/unlock dialog in `TextWriterWorkspace`, and proportional scroll sync listener**
- [ ] **Step 4: Run `pytest tests/test_text_writer.py -v` -> PASS**

---

### Task 7: HyperSheets Sparklines, Named Ranges, Quick Pivot Summary & Table Import

**Files:**
- Modify: `core/spreadsheet_engine.py:120-750`
- Modify: `gui/tab_spreadsheet.py:180-1050`
- Test: `tests/test_spreadsheet.py`

**Interfaces:**
- Produces: `SpreadsheetEngine` support for `named_ranges: dict[str, str]`, `=SPARKLINE(range)` evaluation token -> `QPainter` micro-chart delegate, and `build_pivot_summary(rows, group_idx, val_idx, agg) -> list[list]`.

- [ ] **Step 1: Write failing tests for Named Range resolution (`=SUM(Sales)`), `=SPARKLINE(A1:A5)` series extraction, and `SUM`/`AVG`/`COUNT` pivot aggregation**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement engine formulas/pivot/named ranges and UI dialogs + Sparkline `QStyledItemDelegate`**
- [ ] **Step 4: Run `pytest tests/test_spreadsheet.py -v` -> PASS**

---

### Task 8: PDFViewer4 Full-Text Search, SQLite Bookmarks/Notes & Merge/Extract Pages

**Files:**
- Modify: `core/pdf_thumbs_engine.py:1-220`
- Modify: `gui/tab_pdf_viewer.py:80-460`
- Test: `tests/test_v3_media_and_viewers.py`

**Interfaces:**
- Produces: `PdfBookmarksStore` (persisted in SQLite `pdf_bookmarks` setting), `search_pdf_text_pages(doc, query) -> list[tuple[int, str]]`, and `export_pdf_page_subset(doc, pages, out_pdf_path)` via `QPdfWriter`.

- [ ] **Step 1: Write failing tests for page text search indexing, SQLite bookmark/annotation persistence across reload, and `QPdfWriter` page subset export**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement `Ctrl+F` find bar + match counter, bookmarks/notes sidebar, and Extract/Merge Pages export action**
- [ ] **Step 4: Run `pytest tests/test_v3_media_and_viewers.py -v` -> PASS**

---

### Task 9: Visual Workflow Pipelines, Scheduled Cloud Backup, In-App Verified Updater & `v5.0.0` Build/Docs

**Files:**
- Create: `core/workflow_pipeline.py`
- Create: `core/app_updater.py`
- Modify: `core/cloud_backup.py:700-894`
- Modify: `gui/cloud_backup_dialog.py:1-350`
- Modify: `gui/about_dialog.py:1-380`
- Modify: `gui/main_window.py:1250-1565`
- Modify: `build_release.py`, `installer.iss`, `HyperVideoWin.spec`, `installer_app/*`, `linux/build_deb.sh`, `macos/build_macos.sh`, `README.md`, `DESIGN.md`
- Test: `tests/test_v5_architecture.py`

**Interfaces:**
- Produces: `WorkflowPipeline` (`steps`, JSON save/load, off-thread execution with progress signals into `ActivityDrawer`), `CloudBackupScheduler` (auto-interval/on-exit snapshot + retention prune), `check_latest_github_release(arch)` + SHA-256 verified installer download/launch in `AboutDialog`.

- [ ] **Step 1: Write failing tests for `WorkflowPipeline` step execution & DB persistence, Cloud Backup auto-retention pruning (`keep_last_n`), and `app_updater.select_release_asset(assets, sys.platform, arch)`**
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement pipeline runner UI, scheduled cloud backup toggle + retention UI, verified GitHub Releases in-app updater, bump version metadata to `5.0.0`, regenerate Aurora Prism icons (`create_icon.py`), update `README.md` & `DESIGN.md`, and run full `pytest tests/ -v` + `python build_release.py`**
- [ ] **Step 4: Verify all tests pass (`exit code 0`), build artifacts succeed, and update status cleanly**

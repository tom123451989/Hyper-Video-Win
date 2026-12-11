# Hyper Set Tools v2.4.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Option 2 unified single-batch selected by user) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver Hyper Set Tools v2.4.0 across the Suite Shell and all 6 existing desktop workspaces while maintaining 100% backward compatibility with `hyper_video.db` and Android/Spreadsheet JSON backups.

**Architecture:** All new preferences and presets persist via `core/database.py` (`app_settings` keys, normalized `video_presets` table included in `GLOBAL_BACKUP_TABLES`, and backward-compatible JSON keys inside `mantra_jaap_state` and `spreadsheets.data_json`). Each engine cleanly separates pure Python logic from PySide6 workspace UI (`gui/tab_*.py`, `gui/main_window.py`) so every capability has deterministic unit and offscreen GUI tests before final Windows/Linux/macOS packaging.

**Tech Stack:** Python 3.12/3.13, PySide6 (Qt6 Widgets, `QPainter`, `QShortcut`, `QTimer`), SQLite 3 WAL, `FFmpeg`/`FFprobe`, `openpyxl`, `Pillow`, `pytest`, PyInstaller + Inno Setup 7, GitHub Actions CI.

**Spec:** Approved design document at `v2_4_0_design_plan.md` (Option A across all 6 apps + Suite Shell, Option 2 single-batch delivery).

## Global Constraints

- Zero cloud accounts or automatic background network uploads; update checks only query GitHub Releases API on explicit user click.
- No heavy external dependencies (`matplotlib`, `numpy`, `scipy`) added to `requirements.txt` — render charts directly with `PySide6.QtGui.QPainter`.
- 100% backward compatibility with existing v2.3.0 SQLite WAL databases (`hyper_video.db`), Global DB `.db`/`.json` backups, and Capacitor Android `mantra-jaap-v1` JSON exports.
- All 4 GUI themes (`dark`, `light`, `liquid_glass`, `neumorphism`) must preserve readable contrast (`welcome_screen.lbl_sub` height >= 28px on Ubuntu/macOS offscreen CI) and `reload_from_db()` must refresh every new workspace state live.

## Review Focus

- **Global DB Import Drop/Preserve:** Importing a v2.3.0 backup lacking `video_presets` or new JSON keys must succeed cleanly in both `replace` and `merge` modes without crashing on missing tables/fields (`Task 1`).
- **MP4Auto Active Write Guard:** Auto-Watch must not enqueue or prune MP4 files whose file size or `mtime` changed within the stability window, preventing corrupted partial Google Drive sync reads (`Task 4`).
- **Renamer Regex Invalid Input & Case Collisions:** Typing an incomplete or invalid regex pattern during live preview must surface a clear validation status instead of raising unhandled exceptions, and case-only renames on Windows must still route cleanly through two-phase atomic swap (`Task 5`).
- **Text Writer Hold-Paste Separator + Rolling Trim Interaction:** Continuous auto-repeat paste with an active separator (`\n`, `Timestamp + \n`, etc.) must stay within `max_chars` without dropping the cursor position or freezing `QPlainTextEdit` (`Task 6`).
- **Spreadsheet Conditional Formatting vs Explicit Cell Styles:** Dynamic conditional formatting colors must visually render via `SpreadsheetDelegate` / model evaluation without mutating saved user `bg`/`fg` cell properties (`Task 8`).

---

### Task 1: Unified Database Presets Table & Global Backup Continuity

**Files:**
- Modify: `core/database.py`
- Test: `tests/test_global_db.py`

**Interfaces:**
- Produces:
  - `GLOBAL_BACKUP_TABLES: Tuple[str, ...]` (`("jobs", "rounds", "hardware_metrics", "app_settings", "spreadsheets", "video_presets")`)
  - `JobDatabase.save_video_preset(preset_id: Optional[str], name: str, config: Dict[str, Any]) -> str`
  - `JobDatabase.list_video_presets() -> List[Dict[str, Any]]`
  - `JobDatabase.delete_video_preset(preset_id: str) -> bool`

- [ ] **Step 1: Write failing tests for `video_presets` CRUD and backward-compatible v2.3.0 Global DB import**

Add `test_video_presets_crud_and_global_db_roundtrip` and `test_import_legacy_v230_backup_without_video_presets` in `tests/test_global_db.py` asserting preset save/list/delete round-trip, Global DB export/import inclusion, and clean import when `video_presets` is absent from a legacy `.db`/`.json`.

- [ ] **Step 2: Run targeted tests to verify failure**

Run: `python -m pytest tests/test_global_db.py -v`
Expected: FAIL (`AttributeError: 'JobDatabase' object has no attribute 'save_video_preset'`).

- [ ] **Step 3: Implement `video_presets` schema and update `export_global_db` / `export_global_json` / `inspect_global_backup` / `import_global_database`**

In `core/database.py`, add `CREATE TABLE IF NOT EXISTS video_presets (id TEXT PRIMARY KEY, name TEXT NOT NULL, config_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)`, replace the hardcoded 5-table tuples with `GLOBAL_BACKUP_TABLES`, gracefully handle optional presence of `video_presets` in legacy imports, and add `save_video_preset`, `list_video_presets`, and `delete_video_preset`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_global_db.py -v`
Expected: PASS.

---

### Task 2: Suite Shell — Command Palette (`Ctrl+K`), Startup Target & Update Check

**Files:**
- Modify: `gui/main_window.py`, `gui/tab_settings.py`, `gui/about_dialog.py`
- Test: `tests/test_gui.py`

**Interfaces:**
- Consumes: `JobDatabase.get_setting` / `set_setting` (`startup_target`, `last_active_app`)
- Produces:
  - `CommandPaletteDialog(actions: List[Tuple[str, str, Callable]], parent=None)` in `gui/main_window.py`
  - `MainWindow.open_command_palette() -> None` bound to `QShortcut(QKeySequence("Ctrl+K"), self)`
  - `check_latest_github_release(repo: str = "tom123451989/Hyper-Video-Win", timeout: float = 5.0) -> Dict[str, Any]` in `gui/about_dialog.py`

- [ ] **Step 1: Write failing GUI/unit tests for startup preference, `last_active_app`, and Command Palette filtering**

Add tests in `tests/test_gui.py` verifying:
  - Setting `startup_target="text_writer"` opens directly onto Text Writer on `MainWindow(db_path=...)` creation while `"welcome"` opens `WelcomeScreen`.
  - Opening `MainWindow.open_command_palette()` filters entries by substring (e.g. `"Sheets"`, `"Mantra"`, `"Global DB"`, `"Light"`) and executes the selected action.
  - `TabSettings.reload_from_db()` restores `startup_target`.

- [ ] **Step 2: Run test to verify failure**

Run: `python -m pytest tests/test_gui.py -k "command_palette or startup_target" -v`
Expected: FAIL.

- [ ] **Step 3: Implement `CommandPaletteDialog`, `startup_target` / `last_active_app` persistence, and manual GitHub Release checker**

Implement `CommandPaletteDialog` in `gui/main_window.py`, update `switch_app()` to record `last_active_app`, apply `startup_target` in `MainWindow.__init__`, add the Startup Preference combo + "Check for Updates" button in `gui/tab_settings.py` & `gui/about_dialog.py`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_gui.py -v`
Expected: PASS.

---

### Task 3: HyperVideo Win — Encoding Profiles, Multi-File Batch Drop & Completion Action

**Files:**
- Modify: `gui/tab_queue.py`, `gui/main_window.py`
- Test: `tests/test_gui.py`

**Interfaces:**
- Consumes: `JobDatabase.save_video_preset`, `list_video_presets`, `delete_video_preset` (Task 1)
- Produces:
  - `VideoDropLineEdit.files_dropped = Signal(list)`
  - `TabQueue.get_selected_input_files() -> List[str]`
  - `TabQueue._apply_preset(preset_id: str) -> None`
  - Post-queue completion preference `post_queue_action` (`"none"`, `"notify"`, `"open_folder"`) in `app_settings`

- [ ] **Step 1: Write failing tests for HyperVideo profile save/apply/delete, multi-file queue submission, and completion action**

Add tests in `tests/test_gui.py` verifying saving/applying/deleting an encoding profile updates `spin_speed`/`spin_join`/`spin_repeats`/`combo_encoder`/`combo_preset`, dropping/setting multiple file paths enqueues N jobs cleanly, and `post_queue_action` persists across `reload_from_db()`.

- [ ] **Step 2: Run test to verify failure**

Run: `python -m pytest tests/test_gui.py -k "video_preset or batch_queue" -v`
Expected: FAIL.

- [ ] **Step 3: Implement preset toolbar, multi-file queue loop, and completion handler**

Update `VideoDropLineEdit` & `TabQueue` in `gui/tab_queue.py` with Encoding Preset selector + Save/Delete buttons, multi-file `QFileDialog.getOpenFileNames` + multi-URL drop support, and wire `post_queue_action` execution in `gui/main_window.py` when active/queued job counts reach zero.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_gui.py -v`
Expected: PASS.

---

### Task 4: MP4Auto Processor — Auto-Watch Mode & Prune Dry-Run Preview

**Files:**
- Modify: `core/mp4auto_engine.py`, `gui/tab_mp4auto.py`
- Test: `tests/test_mp4auto.py`

**Interfaces:**
- Produces:
  - `MP4AutoEngine.plan_retention_prune(folder: Path, max_keep_mp4s: Optional[int], ignore_names: set[str] | None = None) -> Dict[str, List[Path]]` (`{"keep": [...], "prune": [...]}`)
  - `MP4AutoEngine.are_files_stable(paths: List[Path], settle_seconds: float = 1.0) -> bool`
  - Safe archive move support: `prune_folder_mp4s(..., archive_dir: Optional[Path] = None)`
  - `MP4AutoWorkspace._watch_timer` (`15s`–`300s` interval) + `archive_pruned` toggle persisted in `app_settings`

- [ ] **Step 1: Write failing unit tests for prune dry-run preview, `_pruned_archive/` move mode, and file stability detection**

Add tests in `tests/test_mp4auto.py` verifying `plan_retention_prune()` accurately splits keep vs prune lists, `archive_dir` moves pruned MP4s cleanly instead of unlinking, and `are_files_stable()` rejects actively changing file sizes/mtimes.

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest tests/test_mp4auto.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement dry-run planner, archive-move prune mode, stability check, and Auto-Watch UI**

Add `plan_retention_prune`, `are_files_stable`, and optional `archive_dir` handling in `core/mp4auto_engine.py`; add Watch toggle, interval spinbox, archive checkbox, and Keep/Prune dry-run summary in `gui/tab_mp4auto.py` (with `reload_from_db()` support).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_mp4auto.py -v`
Expected: PASS.

---

### Task 5: HyperBatch Renamer — Regex Replace, Case Transform, Media Tokens & Presets

**Files:**
- Modify: `core/renamer_engine.py`, `gui/tab_renamer.py`
- Test: `tests/test_renamer.py`

**Interfaces:**
- Produces:
  - `RenamerEngine.CASE_MODES` (`"Preserve"`, `"lower"`, `"UPPER"`, `"Title Case"`, `"snake_case"`, `"Normalize Spaces"`)
  - Extended `RenamerEngine.make_new_name(..., regex_pattern: str = "", regex_replace: str = "", case_mode: str = "Preserve", media_meta: Optional[Dict[str, str]] = None) -> str` supporting `{date}`, `{parent}`, `{duration_s}`, `{resolution}`, `{fps}`
  - `RenamerEngine.probe_media_tokens(path: str, ffprobe_bin: Optional[str] = None) -> Dict[str, str]`
  - `renamer_presets_json` persistence in `app_settings`

- [ ] **Step 1: Write failing tests for regex search/replace, invalid regex error handling, case transforms, and token substitution**

Add tests in `tests/test_renamer.py` covering regex capture groups, safe `ValueError` on invalid regex, `snake_case`/`Title Case` transforms, `{parent}`/`{date}`/`{resolution}` token resolution, and two-phase swap-cycle safety for case changes.

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest tests/test_renamer.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement extended rename rules, lazy cached `ffprobe` metadata resolver, and preset bar**

Extend `RenamerEngine` in `core/renamer_engine.py` and add Regex/Replace inputs, Case selector, Preset save/load controls, and non-blocking regex error alert banner in `gui/tab_renamer.py`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_renamer.py -v`
Expected: PASS.

---

### Task 6: Text Writer — Multi-Tab Notebooks, Hold-Paste Separator/Throttle, Snippets & Archive Drawer

**Files:**
- Modify: `gui/tab_text_writer.py`, `core/text_writer_engine.py`
- Test: `tests/test_text_writer.py`

**Interfaces:**
- Produces:
  - SQLite-persisted multi-tab state `textwriter_notes_json` (auto-migrates legacy `textwriter_content`) with tab actions (`+ Note`, double-click rename, close)
  - Hold-paste controls persisted in `app_settings`: `textwriter_paste_separator` (`"none"`, `"newline"`, `"double_newline"`, `"space"`, `"tab"`, `"timestamp"`) and `textwriter_paste_delay_ms` (`0`, `25`, `50`, `100`, `250`)
  - Quick Snippets bar (`textwriter_snippets_json`) + In-App Purged Archive Viewer dialog

- [ ] **Step 1: Write failing tests for multi-tab isolation, hold-paste separator & throttle rate limiting, snippet copy, and legacy single-note migration**

Add tests in `tests/test_text_writer.py` asserting:
  - Opening `TextWriterWorkspace` with only legacy `textwriter_content` migrates cleanly into Tab 1.
  - Creating Tab 2 keeps independent content, page limit, and color mode across `reload_from_db()`.
  - Holding the mapped custom paste key with `separator="newline"` inserts `\n` between pastes while rolling purge still enforces `max_chars`; `paste_delay_ms=100` skips rapid auto-repeats inside 100ms.

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest tests/test_text_writer.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement multi-tab notebook bar, separator/throttle controls in `_paste_clipboard_fast()`, pinned snippets chip strip, and Purged Archive viewer**

Update `gui/tab_text_writer.py` cleanly keeping responsive layout widths and 4-theme compatibility.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_text_writer.py -v`
Expected: PASS.

---

### Task 7: Mantra Jaap — Daily Sankalp Goals, Streak Stats, Custom Chimes & Floating Mini-Counter

**Files:**
- Modify: `core/mantra_jaap_engine.py`, `gui/tab_mantra_jaap.py`
- Test: `tests/test_mantra_jaap.py`

**Interfaces:**
- Produces in `core/mantra_jaap_engine.py`:
  - `set_daily_target(state: Dict[str, Any], target: int) -> None`
  - `compute_streak_stats(mantra: Dict[str, Any], today_date: Optional[datetime.date] = None) -> Dict[str, Any]` (`todayCount`, `dailyTarget`, `targetMet`, `streakDays`)
  - Daily count aggregation updated cleanly inside `increment_jaap` / `add_physical_malas` / `undo_last_action` via `dailyCounts: Dict[str, int]` inside each mantra record
- Produces in `gui/tab_mantra_jaap.py`:
  - `FloatingMantraMiniWindow(QWidget)` (`Qt.WindowStaysOnTopHint`) synced bidirectionally with `MantraJaapWorkspace`
  - Custom tap/milestone `.wav`/`.mp3` chime file pickers

- [ ] **Step 1: Write failing tests for daily sankalp counts, multi-day streak calculation, undo adjustment on today's count, and JSON backup compatibility**

Add tests in `tests/test_mantra_jaap.py` verifying daily counts increment/undo properly, `streakDays` counts consecutive qualifying days accurately, and `validate_and_import_backup()` handles both v1 Android exports (no `dailyCounts`) and v2.4.0 exports cleanly.

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest tests/test_mantra_jaap.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement sankalp engine metrics, `FloatingMantraMiniWindow`, and custom chime picker**

Extend `core/mantra_jaap_engine.py` (`normalize_mantra`, `increment_jaap`, `add_physical_malas`, `undo_last_action`, `SoundChimePlayer`) and update `gui/tab_mantra_jaap.py` (including safe cleanup on close and `reload_from_db()`).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_mantra_jaap.py -v`
Expected: PASS.

---

### Task 8: HyperSheets Grid — Extended Formulas, Freeze Panes, Auto-Fill Handle, Conditional Formatting, Data Validation & Embedded Charts

**Files:**
- Modify: `core/spreadsheet_engine.py`, `gui/tab_spreadsheet.py`
- Test: `tests/test_spreadsheet.py`

**Interfaces:**
- Produces in `core/spreadsheet_engine.py`:
  - Formula functions: `SUMIF`, `COUNTIF`, `COUNTA`, `VLOOKUP`, `ROUND`, `ABS`, `LEN`, `CONCAT`, `LOWER`, `UPPER`, `TODAY`, `NOW`
  - `compute_autofill_values(source_cells: List[Dict[str, Any]], count: int, axis: str) -> List[str]` (linear arithmetic progression, date sequence, or `$`-aware formula shifting)
  - `evaluate_conditional_rules(rules: List[Dict[str, Any]], cell_eval: Dict[str, Any], row: int, col: int) -> Dict[str, str]`
- Produces in `gui/tab_spreadsheet.py`:
  - Frozen top-row / left-column viewport synchronization (`View -> Freeze Top Row / Freeze First Column / Freeze to Selection / Unfreeze`) stored per sheet (`frozenRows`, `frozenCols`)
  - Draggable selection-corner Auto-Fill handle + `Conditional Formatting` dialog + `Data Validation` dropdown `QComboBox` delegate + `Insert -> Chart` (`QPainter` Bar / Line / Pie dialog with PNG export)

- [ ] **Step 1: Write failing tests for new formula functions, Auto-Fill progressions, conditional formatting matching, dropdown validation, and chart series extraction**

Add tests in `tests/test_spreadsheet.py` covering `SUMIF`/`COUNTIF`/`VLOOKUP`/`ROUND`/`TODAY`, numeric & formula Auto-Fill with `$A$1` anchors, conditional formatting evaluation leaving stored cell styles untouched, freeze persistence in SQLite, and chart dialog construction on offscreen QPA.

- [ ] **Step 2: Run tests to verify failure**

Run: `python -m pytest tests/test_spreadsheet.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement engine extensions and UI widgets cleanly in `core/spreadsheet_engine.py` and `gui/tab_spreadsheet.py`**

Implement formula additions, Auto-Fill engine, conditional rule evaluator, frozen pane sync, corner drag overlay/handle, dropdown item delegate, and `SheetChartDialog` (`QPainter` Bar/Line/Pie + Save PNG).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_spreadsheet.py -v`
Expected: PASS.

---

### Task 9: Final Integration, Visual Audit, Packaging Metadata & Cross-Platform Release Prep

**Files:**
- Modify: `installer.iss`, `linux/build_deb.sh`, `macos/build_macos.sh`, `gui/about_dialog.py`, `gui/tab_settings.py`, `gui/welcome_screen.py`, `docs/USER_GUIDE.html`, `README.md`, `tests/test_cross_platform.py`
- Build artifacts: `HyperVideoWin.exe`, `HyperSetTools_Setup.exe`

- [ ] **Step 1: Update version metadata (`2.4.0`), docs, README, and `test_cross_platform.py` version assertions**
- [ ] **Step 2: Run full test suite & offscreen 4-theme screenshot checks**

Run: `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest tests/ -v`
Expected: All existing 56 tests + new v2.4.0 tests PASS cleanly; inspect offscreen screenshots across all 4 themes for readable text, no clipped buttons, and `welcome_screen.lbl_sub.height() >= 28`.

- [ ] **Step 3: Build `HyperVideoWin.exe` (PyInstaller) & `HyperSetTools_Setup.exe` (Inno Setup 7)**
- [ ] **Step 4: Commit cleanly, tag `v2.4.0`, push to GitHub, and verify all 4 CI jobs (`build-ubuntu`, `test-windows`, `build-macos`, `publish-release`) succeed.**

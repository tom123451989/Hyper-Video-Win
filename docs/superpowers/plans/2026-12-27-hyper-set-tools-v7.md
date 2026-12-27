# Hyper Set Tools v7.0.0 ("Prism Workspace OS") Implementation Plan

> **For agentic workers:** Follow the steps below carefully. Each task uses TDD (`write failing test -> verify failure -> implement -> verify pass`), respects the global constraints below, and ends cleanly before moving on.

**Goal:** Deliver **Hyper Set Tools v7.0.0 ("Prism Workspace OS")** across shell UX, speed/automation core, all 11 workspaces, and cross-platform packaging while keeping every existing test green.

**Architecture:** Preserve the pure-Python + PySide6 lazy-mounted singleton architecture (`WorkspaceTabHost` + `JobDatabase` WAL/FTS5 + `JobScheduler`), extending `WorkspaceTabHost` from 2-pane horizontal split to multi-pane spatial grid layouts (`1x1`, `split_h`, `split_v`, `cockpit_1_2`, `quad_2_2`) with SQLite-persisted Workspace Scenes, upgrading `gui/theme.py` for Windows 11 `DWMWA_SYSTEMBACKDROP_TYPE` Mica/Acrylic + `reduce_motion`, adding thermal-aware concurrency + context-token chaining to `JobScheduler` / `WorkflowPipeline`, and shipping focused per-app v7 engines/UI across all 11 workspaces.

**Tech Stack:** Python 3.12+, PySide6 (`QtWidgets`, `QtGui`, `QtCore`, `QtSvg`, `QtPdf`, `QtMultimedia` optional), Pillow, `openpyxl`, `psutil`, SQLite (WAL + FTS5 with `LIKE` fallback), FFmpeg/FFprobe, PyInstaller (`--onedir`), Inno Setup 7.

**Spec:** Approved design document `v7_0_0_upgrade_plan.md` (Option A — "Prism Workspace OS").

**Global Constraints:**
- Compiled stylesheet returned by `compile_app_qss()` MUST stay **under `18,000` bytes** (`tests/test_gui.py::test_theme_switching`).
- Every GUI module MUST import cleanly and pass automated tests under headless `QT_QPA_PLATFORM=offscreen` on Windows, macOS Intel/Universal2, and Ubuntu (`no` audio device or display server required; guard `QtMultimedia` / Windows `ctypes` DWM / `winreg` calls defensively).
- Zero new C/Rust native binary dependencies — stay 100% compatible with Windows `x64`, Windows `ARM64` (`win_arm64`), macOS `Universal2`, and Ubuntu `.deb`.
- Maintain strict `8px` spacing grid (`SPACING` tokens in `gui/components.py`), preserve `MainWindow(db_path=...)` fast cold boot (`< 300ms` in tests), and keep backward compatibility with v2.3–v6.0 Global SQLite/JSON backups (`core/database.py`, `core/cloud_backup.py`).
- Preserve Win32 `AppUserModelID` + native `HICON` (`WM_SETICON`) icon binding on `MainWindow`, `PopoutWorkspaceWindow`, and `installer_app/setup_ui.py`.

**Review Focus:**
1. **Spatial Layout Reparenting & Close/Popout Safety:** Moving live singleton widgets cleanly between `_single_stack`, horizontal/vertical splitters, `cockpit_1_2` (`1` left + `2` stacked right), and `quad_2_2` (`2x2`) without widget destruction, focus traps, or orphaned empty panes when closing/popping out a workspace (`test_v7_architecture.py::test_spatial_layouts_scenes_and_close_safety`).
2. **Mica/DWM & Offscreen Headless Safety:** Setting Windows 11 `DWMWA_SYSTEMBACKDROP_TYPE` (`38`) on `hwnd` safely behind OS/build-number guards so Windows 10, macOS, Linux, and `QT_QPA_PLATFORM=offscreen` never raise or corrupt painted translucent fallbacks (`test_v7_architecture.py::test_dwm_mica_and_reduce_motion_token_budget`).
3. **Thermal Guard Hysteresis & Workflow `{last_output}` Error Propagation:** Preventing thermal throttling oscillation by enforcing resume hysteresis (`threshold - 5°C`), stopping cleanly on cancel, and preventing stale `{last_output}` injection when a preceding workflow step fails (`test_v7_architecture.py::test_thermal_guard_hysteresis_and_workflow_tokens`).
4. **HyperSheets Multi-Step Undo/Redo + `XLOOKUP`/`IFS` Cycle Safety:** Ensuring bulk edits, Auto-Fill, paste, and Pivot generation record atomic reversible snapshots cleanly capped in memory, and formula evaluation detects cross-sheet circular references gracefully (`test_spreadsheet.py::test_v7_xlookup_ifs_pivot_and_undo_redo`).
5. **Dual-Side PDF & 500i Cached Filter Memory Boundedness:** Clearing/evicting cached filtered tile pixmaps and PDF search models on reload/close so headless memory and GUI responsiveness remain tight (`test_v3_media_and_viewers.py::test_v7_viewer_and_grid_enhancements`).

---

## Task 1: v7 "Prism Halo" Iconography, Windows 11 DWM Mica/Acrylic & Reduce Motion

**Files:**
- Modify: `create_icon.py` (`create_app_icon`, `create_workspace_ico_badges`)
- Modify: `gui/theme.py` (`ThemeTokens`, `compile_app_qss`, `apply_dwm_window_frame`, `is_reduced_motion`, `set_reduced_motion`)
- Modify: `gui/icons.py` (new layout icons: `layout_split_v`, `layout_cockpit`, `layout_quad`, `shelf`, `scene`)
- Modify: `gui/components.py` & `gui/tab_settings.py` (Mica backdrop toggle + Reduce Motion checkbox wired to SQLite `app_settings`)
- Test: `tests/test_v7_architecture.py`

### Steps
- [ ] **Step 1: Write failing tests in `tests/test_v7_architecture.py` (Wave 1)**
  - Add `test_v7_prism_halo_icon_and_workspace_icos(tmp_path)`: assert `create_app_icon()` produces `icon.png` (`512x512` RGBA) & multi-res `icon.ico`, and `create_workspace_ico_badges()` generates non-empty `.ico` files for all 11 canonical workspace keys.
  - Add `test_dwm_mica_and_reduce_motion_token_budget(qapp, tmp_path)`: iterate all 5 `THEME_CHOICES`, verify `len(compile_app_qss(key, "#38BDF8")) < 18000`, verify `set_mica_enabled(True)` + `set_reduced_motion(True)` update flags cleanly without crash when calling `apply_dwm_window_frame(win)` in `offscreen` mode.
  - Run `pytest tests/test_v7_architecture.py -v` -> confirm failures.
- [ ] **Step 2: Implement v7 Prism Halo Icons & Theme Controls**
  - Update `create_icon.py`: add chamfered outer **Prism Halo** ring, crisp high-contrast `16x16` core silhouette, and refreshed v7 satin gradient tokens. Regenerate `resources/icon.png`, `resources/icon.ico`, `resources/app_icons/*.ico`.
  - Update `gui/icons.py`: add crisp SVG glyphs for `layout_split_v`, `layout_cockpit`, `layout_quad`, `shelf`, and `scene`.
  - Update `gui/theme.py`: add thread-safe runtime flags/settings for `mica_backdrop` (`DWMWA_SYSTEMBACKDROP_TYPE = 38`: `2` Mica / `3` Acrylic / `0` Auto when `is_windows_11_22h2()`) and `reduce_motion` (`duration = 0ms` query helper `effective_anim_ms(ms)`), keeping compiled QSS well under `18,000` bytes.
  - Wire Mica & Reduce Motion toggles in `gui/tab_settings.py` (and load at startup in `gui/main_window.py`).
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_v7_architecture.py tests/test_gui.py -v` -> verify PASS.

---

## Task 2: Spatial Multi-Pane Layout Engine (`1x1`, `Split L|R`, `Split T|B`, `1+2 Cockpit`, `2x2 Quad`), Saved Scenes & Asset Shelf

**Files:**
- Modify: `core/database.py` (helpers/constants for `workspace_scenes_json` & `asset_shelf_json` + schema v7 version marker)
- Modify: `gui/studio_chrome.py` (`WorkspaceTabHost`: `set_layout_mode(mode, keys=...)`, `layout_mode()`, `apply_scene(scene_dict)`, `export_scene()`; `StudioTopBar`: layout mode selector menu + scene switcher; `ActivityDrawer`: Shared Drag/Pin Asset Shelf section)
- Modify: `gui/welcome_screen.py` (Hub **Workspace Scenes** strip + v7 badge `"v7.0.0 • Prism Workspace OS"` + drag-to-Asset-Shelf integration)
- Modify: `gui/main_window.py` (connect layout switches, Save/Load Workspace Scene dialog/actions, `Ctrl+K` commands for scenes & layouts, initial `AssetShelf` population on file open/drop)
- Test: `tests/test_v7_architecture.py`

### Steps
- [ ] **Step 1: Write failing tests in `tests/test_v7_architecture.py`**
  - Add `test_spatial_layouts_scenes_and_close_safety(qapp, tmp_path)`: mount `WorkspaceTabHost` with 4 workspaces, switch across `"single"`, `"split_h"`, `"split_v"`, `"cockpit_1_2"`, and `"quad_2_2"`, assert exact visible pane count (`1, 2, 2, 3, 4`), close one active pane mid-quad without orphaned widgets or runtime errors, save/load a Workspace Scene round-trip via `JobDatabase`, and test Asset Shelf pin/add/dedup persistence (`MAX 20`).
  - Run `pytest tests/test_v7_architecture.py -k spatial -v` -> confirm failure.
- [ ] **Step 2: Implement Spatial `WorkspaceTabHost`, Scenes & Asset Shelf**
  - Extend `WorkspaceTabHost` (`gui/studio_chrome.py`) using a nested `QSplitter` container (`_layout_root`) so switching modes reparents existing singleton widgets cleanly without destroying child widget state; preserve existing `set_split_mode(...)` / `is_split_active()` / `split_changed` signatures for backwards compatibility with v4–v6 tests!
  - Add `StudioTopBar` compact Layout Switcher button (`1x1`, `Split L|R`, `Split T|B`, `1+2 Cockpit`, `2x2 Quad`, `Save Current Scene...`) and connect `effective_anim_ms()` for Reduce Motion compliance.
  - Add Shared Asset Shelf tab/section in `ActivityDrawer` (`pin_asset(path)`, `open_in_workspace(path, key)`), wired into `MainWindow` file openers & `WelcomeScreen` drop zone, plus Hub quick-launch pills for saved Workspace Scenes.
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_v7_architecture.py tests/test_v4_architecture.py tests/test_v6_architecture.py -v` -> verify PASS.

---

## Task 3: Thermal-Aware Dynamic Concurrency, Multi-GPU Balancing & Visual Workflow Builder v2

**Files:**
- Modify: `core/scheduler.py` (`set_thermal_guard(enabled, pause_temp_c, resume_temp_c)`, `check_thermal_policy(telemetry)`, multi-GPU encoder load selection helper)
- Modify: `core/workflow_pipeline.py` (add `textwriter_append`, `spreadsheet_append_row`, `loop100_scene` step kinds, `{last_output}` / `{last_folder}` / `{date}` / `{job_count}` token substitution, step error abort policy, and Watch Trigger attachment config)
- Modify: `gui/workflow_dialog.py` & `gui/tab_hardware.py` (Thermal Guard sliders/toggle + Workflow v2 step editors, token hint chips, Dry-Run preview, and live per-step log output)
- Test: `tests/test_v7_architecture.py`, `tests/test_hardware.py`

### Steps
- [ ] **Step 1: Write failing tests in `tests/test_v7_architecture.py`**
  - Add `test_thermal_guard_hysteresis_and_workflow_tokens(tmp_path)`: simulate telemetry temp crossing threshold (`>= 85°C` -> auto-pauses active FFmpeg job handles, stays paused at `83°C` hysteresis band, auto-resumes cleanly at `<= 78°C`); test `WorkflowEngine` chaining `{last_output}`, `{last_folder}`, `{date}` into `textwriter_append` & `spreadsheet_append_row`, and halting before downstream token steps on simulated failure.
  - Run `pytest tests/test_v7_architecture.py -k thermal -v` -> confirm failure.
- [ ] **Step 2: Implement Thermal Guard Hysteresis & Workflow Builder v2**
  - Implement hysteresis-safe thermal throttling in `JobScheduler` (`core/scheduler.py`), tracking `_thermal_paused_job_ids` cleanly and persisting thresholds in `JobDatabase` (`thermal_guard_enabled`, `thermal_pause_temp_c`).
  - Extend `STEP_KINDS` & `WorkflowRunner` in `core/workflow_pipeline.py` with `{last_output}` context dictionary propagation, `textwriter_append`, `spreadsheet_append_row`, `loop100_scene`, and a `WatchFolderTrigger` poll hook integrated cleanly with `MainWindow` timer ticks.
  - Upgrade `gui/workflow_dialog.py` with editors for the new steps, one-click `{last_output}` token chips, Dry-Run validator, and scrollable per-step execution log.
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_v7_architecture.py tests/test_hardware.py tests/test_backend_e2e.py -v` -> verify PASS.

---

## Task 4: Media Workspaces v7 — `HyperVideo Win` Storyboard Keyframe Strip & Batch Profile Matrix + `MP4Auto` Live Diff Preview

**Files:**
- Modify: `core/ffmpeg_engine.py` (`extract_storyboard_frames(input_path, count=8, ...)` via `ffmpeg` thumbnail seek + temp dir cleanup)
- Modify: `gui/tab_queue.py` (`StoryboardStripWidget` asynchronous thumbnail loader on `QThreadPool`, click-to-set Trim In/Out markers, Batch Profile Matrix apply-all toolbar, post-job workflow selector)
- Modify: `core/mp4auto_engine.py` (`preview_next_batch(...)` returning exact planned output names, matched inputs & cumulative duration)
- Modify: `gui/tab_mp4auto.py` (collapsible Live Diff Preview table + Hub-synced Watch status indicator)
- Test: `tests/test_v5_video_mp4auto.py`, `tests/test_v7_architecture.py`

### Steps
- [ ] **Step 1: Write failing tests**
  - In `tests/test_v7_architecture.py`, add `test_hypervideo_storyboard_and_mp4auto_live_diff(qapp, tmp_path, monkeypatch)`: test `extract_storyboard_frames` command construction & graceful fallback when ffmpeg is absent; test `MP4AutoEngine.preview_next_batch()` returning accurate summed suffix targets (`10s`, `30s`, etc.) without mutating files on disk; mount both tabs headless and exercise click handlers.
  - Run `pytest tests/test_v7_architecture.py -k storyboard -v` -> confirm failure.
- [ ] **Step 2: Implement HyperVideo & MP4Auto v7 Upgrades**
  - Add `extract_storyboard_frames()` in `core/ffmpeg_engine.py` and render clickable horizontal keyframe tiles in `gui/tab_queue.py` (Shift+Click sets Trim Out, Click sets Trim In) alongside Batch Profile Matrix & Post-Job Workflow trigger dropdown.
  - Add `preview_next_batch()` in `core/mp4auto_engine.py` and wire a crisp Live Diff Preview panel inside `gui/tab_mp4auto.py`.
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_v5_video_mp4auto.py tests/test_mp4auto.py tests/test_v7_architecture.py -v` -> verify PASS.

---

## Task 5: Docs & Practice Workspaces v7 — `Renamer` Rollback Timeline & Preset Chaining + `Text Writer` Heading Outline & Linked Practice + `Mantra Jaap` Heatmap & Ambient Drone + `MC6` Milestone Vault

**Files:**
- Modify: `core/renamer_engine.py` & `gui/tab_renamer.py` (multi-batch SQLite rollback timeline `undo_batch_id(...)`, rule-chaining pipeline list)
- Modify: `gui/tab_text_writer.py` (`Ctrl+Shift+O` collapsible H1–H3 Heading Outline Navigator on 100-page docs, auto-expanding `;snippet` triggers, Linked Practice mini pill syncing with `Mantra Jaap` / `Loop100`)
- Modify: `core/mantra_jaap_engine.py` & `gui/tab_mantra_jaap.py` (365-day Sankalp Analytics Heatmap grid widget, pure-Python PCM sine/tanpura harmonic WAV generator in memory for zero-asset **Ambient Drone Resonance Mode**, v2 Always-on-Top Mini Pill)
- Modify: `core/hyper_mantra_engine.py` & `gui/tab_hyper_mantra.py` (Milestone Achievement Vault + live ops/sec & target ETA gauge + 1-click export milestone log to `Text Writer`)
- Test: `tests/test_renamer.py`, `tests/test_text_writer.py`, `tests/test_mantra_jaap.py`, `tests/test_hyper_mantra.py`

### Steps
- [ ] **Step 1: Write failing tests across domain test files**
  - `tests/test_renamer.py`: `test_v7_batch_rollback_timeline_and_preset_chaining` (apply 2 sequential batches cleanly, inspect timeline rows from DB, undo specific earlier batch cleanly).
  - `tests/test_text_writer.py`: `test_v7_heading_outline_navigator_and_auto_snippet` (insert `# H1` / `## H2` headings in multi-page doc, build outline entries with exact block offsets, jump cursor cleanly; verify auto-expanding snippet helper).
  - `tests/test_mantra_jaap.py`: `test_v7_sankalp_heatmap_and_synthesized_drone_wav` (aggregate multi-day counts into 12-week/year heatmap intensities; generate valid lossless PCM RIFF WAV drone bytes in-memory with zero external files).
  - `tests/test_hyper_mantra.py`: `test_v7_milestone_vault_and_rate_eta` (verify unlocked milestone badges at `108`, `1K`, `1L`, `1C`, `Googol` tiers + ops/sec ETA calc).
  - Run these 4 new tests -> confirm failures.
- [ ] **Step 2: Implement Renamer, Text Writer, Mantra Jaap & MC6 v7 Upgrades**
  - Implement cleanly behind existing engine contracts; keep headless/QtAudio optional guards intact.
  - Ensure `TextWriterWorkspace`'s Outline Navigator uses incremental/debounced parsing (`QTimer` 250ms) so 100-page high-speed paste remains zero-lag.
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_renamer.py tests/test_text_writer.py tests/test_mantra_jaap.py tests/test_hyper_mantra.py -v` -> verify PASS.

---

## Task 6: `HyperSheets` v7 Engine (`XLOOKUP`/`VLOOKUP`/`IFS`/`TEXTJOIN`, Quick Pivot Summary Card, Multi-Step `UndoStack`)

**Files:**
- Modify: `core/spreadsheet_engine.py` (`XLOOKUP`, `VLOOKUP`, `IFS`, `TEXTJOIN` evaluation with cycle detection, `compute_pivot_summary(rows, group_col, value_col, agg="SUM")`, bounded `UndoStack` snapshot manager)
- Modify: `gui/tab_spreadsheet.py` (wire `Ctrl+Z` / `Ctrl+Y` toolbar + keyboard multi-step Undo/Redo across edits/fills/pastes, Quick Pivot Summary dialog/card inserting clean summary sheet or floating card)
- Test: `tests/test_spreadsheet.py`

### Steps
- [ ] **Step 1: Write failing test in `tests/test_spreadsheet.py`**
  - Add `test_v7_xlookup_ifs_pivot_and_undo_redo(qapp, tmp_path)`: test `=XLOOKUP(...)`, `=VLOOKUP(...)`, `=IFS(...)`, `=TEXTJOIN(...)`, circular ref returning `#CYCLE!` / `#REF!`, `compute_pivot_summary` (`SUM`/`COUNT`/`AVG`), and 3-step `Undo`/`Redo` inside `SpreadsheetWorkspace`.
  - Run `pytest tests/test_spreadsheet.py -k v7 -v` -> confirm failure.
- [ ] **Step 2: Implement Formula Functions, Pivot Summary & Multi-Step Undo/Redo**
  - Add clean single-responsibility helpers inside `core/spreadsheet_engine.py` and hook GUI undo/redo buttons + Pivot dialog in `gui/tab_spreadsheet.py`.
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_spreadsheet.py -v` -> verify PASS.

---

## Task 7: Grid & Viewer Workspaces v7 — `VL1`, `PDFViewer4`, `500i`, `Loop100` + FTS5 Bookmark Indexing

**Files:**
- Modify: `core/database.py` (index PDF bookmarks/notes into `global_search_fts` + persist `vl1_scenes_json` & `loop100_scenes_json`)
- Modify: `core/vl1_engine.py` & `gui/tab_vl1_grid.py` (Multi-Tile Synced Scene Presets + Global Speed `0.25x–4x` & Synced Scrub bar)
- Modify: `core/pdf_thumbs_engine.py` & `gui/tab_pdf_viewer.py` (Full-Text Search bar + Copy Page Text + SQLite-persisted Bookmarks/Margin Notes + bottom Jump-to-Page strip)
- Modify: `core/image_grid_engine.py` & `gui/tab_image_grid.py` (cached tile filter presets: `None`, `Warm`, `Mono`, `High Contrast`, `Rounded Card` + up to 4-image Multi-Source Comparison Strip mode)
- Modify: `core/loop100_engine.py` & `gui/tab_loop100.py` (Soundscape Scene Mixer presets + Master Fade In/Out timer + Auto-Duck toggle)
- Test: `tests/test_v3_media_and_viewers.py`

### Steps
- [ ] **Step 1: Write failing test in `tests/test_v3_media_and_viewers.py`**
  - Add `test_v7_viewer_and_grid_enhancements(qapp, tmp_path)`: verify `PdfBookmarks` SQLite save + `search_global()` FTS5 retrieval, `ImageGridEngine` multi-source tile mapping & filter cache key isolation, `Vl1` scene preset round-trip + global speed factor bounds, and `Loop100` soundscape preset + fade/ducking math.
  - Run `pytest tests/test_v3_media_and_viewers.py -k v7 -v` -> confirm failure.
- [ ] **Step 2: Implement Grid & Viewer v7 Features**
  - Wire FTS5 bookmark indexing in `core/database.py`, search/bookmarks in `gui/tab_pdf_viewer.py`, tile filters & multi-image alternation in `core/image_grid_engine.py` / `gui/tab_image_grid.py`, scene/speed controls in `gui/tab_vl1_grid.py`, and Soundscape Mixer + fade/ducking in `gui/tab_loop100.py`.
- [ ] **Step 3: Run tests**
  - Run `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/test_v3_media_and_viewers.py tests/test_global_db.py -v` -> verify PASS.

---

## Task 8: Version `7.0.0`, Documentation, Full Verification, Local Build & Cross-Platform Release Prep

**Files:**
- Modify: `core/app_updater.py`, `core/cloud_backup.py`, `gui/about_dialog.py`, `gui/tab_settings.py`, `gui/web_host.py`, `gui/welcome_screen.py`, `build_release.py`, `installer_app/setup_ui.py`, `installer_app/win_integration.py`, `installer.iss`, `linux/build_deb.sh`, `macos/build_macos.sh`, `.github/workflows/build_installers.yml` (bump `7.0.0` + v7 Prism Workspace OS copy + preserve `AppUserModelID`/`HICON` registration & LF line endings on shell scripts)
- Modify: `DESIGN.md`, `README.md` (document v7.0.0 architecture, Mica/Spatial layouts, Workflows v2, and all 11 workspace upgrades)

### Steps
- [ ] **Step 1: Bump all Version Strings (`7.0.0`) & Refresh Docs (`DESIGN.md`, `README.md`)**
  - Update every version string cleanly; double-check `linux/build_deb.sh` and `macos/build_macos.sh` keep Unix LF line endings (`tests/test_cross_platform.py`).
- [ ] **Step 2: Full Regression Verification Suite**
  - Run full suite: `$env:QT_QPA_PLATFORM='offscreen'; pytest tests/ -v` -> require **100% pass, 0 failures, 0 skipped assertions**.
- [ ] **Step 3: Local Windows x64 Executable & Custom Setup Build + Smoke Check**
  - Run `python build_release.py` -> verify `release/HyperVideoWin.exe`, `release/HyperSetTools_Setup.exe`, and `release/HyperSetTools_Win64_Portable.zip` build cleanly with fresh v7 Prism Halo `.ico` & Win32 `HICON` taskbar binding.
- [ ] **Step 4: Final Report & Push/Release Confirmation**
  - Summarize verified test counts and build artifacts concisely, then ask user before pushing to GitHub / tagging `v7.0.0`.

# Hyper Set Tools v4.0 ("Aurora Studio") — Design Specification

**Date:** 2026-12-13  
**Approach Selected:** **Approach A — Aurora Studio Pure PySide6 + Lazy Virtualized Core**  
**Scope Size:** Full Project (`v3.0.0` → `v4.0.0`)

---

## 1. Intent & Why

Hyper Set Tools `v3.0.0` successfully unified 11 desktop workspaces (HyperVideo Win, MP4Auto Processor, HyperBatch Renamer, Text Writer, Mantra Jaap, HyperSheets Grid, Hyper Mantra Counter MC6, MP4 Grid Player VL1, PDF Thumbnail Viewer, 500x Image Grid, and 100x Audio Looper) under a shared SQLite database, cloud backup dialog, and cross-platform CI installers.

However, inspecting the `v3.0.0` codebase revealed structural bottlenecks that hold back cold startup, UI fluidity, and flagship visual polish:
1. **Eager Startup Tax (`gui/main_window.py`)**: All 11 workspace modules are imported and constructed eagerly inside `MainWindow.__init__()` before the Welcome screen renders.
2. **Synchronous Hardware Probing (`core/hardware.py`)**: `HardwareManager.__init__()` synchronously spawns `ffmpeg` / `nvidia-smi` encoder probes on the UI thread prior to first paint.
3. **Duplicated 54 KB Stylesheets & CPU Drop Shadows (`gui/theme.py`)**: Four copy-pasted QSS blocks (2,254 lines) are parsed on startup/theme switch, and `apply_theme_effects()` installs per-card `QGraphicsDropShadowEffect` wrappers in `liquid_glass` and `neumorphism`, adding raster overhead during scrolling and resizing.
4. **Cell-Object Overhead (`gui/tab_spreadsheet.py`)**: Dense `QTableWidgetItem` allocation per cell constrains scrolling, multi-cell fill, and large paste throughput, while `app_settings` writes commit SQLite transactions per UI action.
5. **Dated Multi-Chrome UX (`gui/welcome_screen.py`, `gui/main_window.py`)**: An 11-card fixed 3-column grid leaves an asymmetric empty cell at `(3, 2)`; HyperVideo nests a second sidebar tab stack; opening multiple tools requires hopping back to Home; notifications interrupt workflows via modal `QMessageBox` dialogs.

**v4.0 "Aurora Studio"** eliminates those bottlenecks and elevates the suite to a fast-booting, multi-tabbed, split-capable modern studio desktop shell while preserving 100% of existing SQLite schemas, user data, and cross-platform CI builds (Windows `.exe`, macOS `.dmg`, Ubuntu `.deb`/`.tar.gz`).

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **Sub-300ms Warm-Cached Startup & Lean Memory**: Render the Studio Hub immediately with lazy per-workspace module loading, cached background hardware discovery, and deferred `QtWebEngine` import.
- **Next-Gen "Aurora Studio" Multi-Tab GUI**: Replace single-page switching with a slim custom Studio Chrome (44px Tabbed Top Bar + 52px SVG Icon Dock + Category-Balanced Studio Hub + Multi-Workspace Tabs + Side-by-Side Split View + Focus Mode `F11`).
- **60 FPS Virtualized & Debounced Core**: Refactor `HyperSheets` onto a sparse `QAbstractTableModel` + `QTableView`, batch SQLite settings writes with a 250ms debounced flusher, replace `QGraphicsDropShadowEffect` with painted vector borders/tokens, and cache `ffprobe` media metadata in SQLite.
- **High-Value Workflow Upgrades**: Universal Drag-and-Drop File Router on the Hub/Chrome, Non-Blocking Corner Toast Stack + Slide-Out Live Task Queue & Sync Drawer, and HyperVideo -> HyperBatch / MP4Auto completion chains.
- **Matched v4 Custom Installer & Docs**: Update `installer_app/setup_ui.py`, `AboutDialog`, `docs/USER_GUIDE.html`, and `README.md` cleanly for v4.0.0.

### Non-Goals
- **No C++/Cython Native Extension Compilation**: Keep pure Python + PySide6 so Windows/macOS/Ubuntu GitHub Actions CI remains fast and dependency-minimal.
- **No QML/QtQuick Scene Graph Rewrite**: Keep all workspaces in `QWidget` + `QPainter` + compiled QSS so existing widgets, shortcuts, and offscreen CI tests stay reliable across all OSes.
- **No Breaking Schema Changes**: Existing v2/v3 SQLite databases, Global DB `.db`/`.json` backups, and Android Mantra Jaap JSON exports must open and migrate seamlessly.

### Anti-Goals (Failure Conditions)
- Losing user settings or breaking any existing v3 feature across the 11 tools.
- Introducing startup window flickering, Ready-pill flashing, or blocking UI-thread subprocess calls.
- Breaking Windows AppUserModelID taskbar grouping or any of the 5 GitHub Actions release artifacts.

---

## 3. Architectural Approaches Considered

| Approach | Summary | Why Chosen / Rejected |
| --- | --- | --- |
| **A. Aurora Studio Pure PySide6 + Lazy Virtualized Core** | Modular PySide6 shell refactor, lazy workspace factories, SQLite HW/ffprobe caches, sparse `QAbstractTableModel` sheet view, token-compiled QSS, async non-blocking chrome. | **Chosen.** Maximizes real speed & UI polish with zero CI/packaging risk across Windows, Ubuntu, and macOS. |
| B. QtQuick/QML Shell + Embedded `QWidget` Panes | Rewrite shell chrome in QML shaders. | Rejected: `QQuickWidget` + `PyInstaller` + Chromium/offscreen bugs across Linux/macOS CI. |
| C. Approach A + Cython/C++ Extensions | Native compiled array/formula kernels. | Rejected: Adds multi-OS compiler toolchains to CI for marginal gains over sparse Python/Qt model virtualization. |

---

## 4. Detailed Architecture & Optimization Design

### 4.1 Lazy Workspace Factory, Singleton Tab Lifecycle & Proxies (`gui/workspace_registry.py`, `gui/main_window.py`)
- Define a lightweight `WORKSPACE_SPECS` registry metadata table (static tuples: `key`, `title`, `subtitle`, `category`, `svg_icon_name`, `module_path`, `class_name`, `accepted_extensions`) — **zero heavy module imports at startup**.
- `MainWindow.__init__()` builds **only**:
  1. `JobDatabase` (with v4 PRAGMAs, additive `jobs` columns, `media_probe_cache` table & 250ms debounced settings writer)
  2. `HardwareManager(..., defer_probe=True)` (hydrates cached GPU/encoders from SQLite immediately, triggers background probe `50ms` after first paint)
  3. `StudioTopBar`, `StudioAppDock`, `WorkspaceTabHost`, and `WelcomeScreen` (Aurora Hub)
- **Singleton Tab & Unmount-on-Close Model**: Each workspace `app_key` opens at most one active workspace tab (preventing concurrent SQLite state key collisions on shared drafts/counters). Closing a tab (`×`) calls `flush_state_to_db()` / `on_workspace_deactivated()`, disposes timers/audio/WebEngine viewports (`dispose_workspace()`), removes it from `_mounted_workspaces`, and calls `deleteLater()` to reclaim RAM immediately. Reopening instantiates fresh from SQLite cleanly.
- Calling `switch_app(key)`, `open_workspace_tab(key)`, or accessing any legacy attribute (`win.tab_queue`, `win.tab_active`, `win.spreadsheet_workspace`, `win.hypervideo_container`, etc.) runs `_ensure_workspace(key)` transparently via `@property` lazy initializers.
- `flush_all_workspaces_to_db()`, `set_theme()`, `on_close()`, and `import_global_database_file()` iterate only over currently **instantiated** workspaces (`_mounted_workspaces`), cutting cold startup memory and import count dramatically.

### 4.2 Cached Asynchronous Hardware & `ffprobe` Pipeline (`core/hardware.py`, `core/database.py`, `core/verifier.py`)
- **Hardware Cache**: `JobDatabase` stores `hw_profile_cache_json` keyed by `(platform, ffmpeg_bin_mtime)`. `HardwareManager(db=..., defer_probe=True)` loads cached `GPUDevice` entries in `<2ms` on startup, then schedules `refresh_devices()` via `WorkerTaskRunner` after the window shows, emitting a signal to update UI selectors and header badges quietly if anything changed.
- **Headless Schema Extension (`jobs` table)**: Additive idempotent `ALTER TABLE jobs ADD COLUMN ...` migrations for `chain_action TEXT DEFAULT 'none'` and `chain_config_json TEXT DEFAULT '{}'` — 100% compatible with importing v2/v3 `.db`/`.json` backups (which default to `'none'`).
- **`ffprobe` Metadata Cache**: Add `media_probe_cache` table in SQLite keyed by `(normalized_path, size_bytes, mtime_ns)`. `VideoEngine.probe_media()`, `MP4AutoEngine`, `RenamerEngine` media-token scanner, and `Vl1Engine` share this cache, eliminating duplicate `ffprobe` spawns on repeated previews or queued batches.
- **Tuned SQLite PRAGMAs & 250ms Debounced Settings Writer**:
  - Enable `PRAGMA temp_store=MEMORY;` and `PRAGMA cache_size=-16384;` (16 MB page cache) alongside `WAL` + `synchronous=NORMAL`.
  - Add `db.set_setting_debounced(key, value, delay_ms=250)` + `db.flush_pending_settings()`, called automatically before `export_global_*`, `backup`, and window close so rapid slider drags, grid zoom, and Text Writer cursor state never stall on per-keystroke disk flushes.

### 4.3 Token-Compiled Theme System & Vector Iconography (`gui/theme.py`, `gui/icons.py`)
- Replace the 4 duplicated QSS string literals (~54 KB) in `gui/theme.py` with a structured `ThemeTokens` dataclass (`Obsidian Studio` dark primary, `Alabaster Daylight` light, `Frosted Glass`, `Soft Slate`) compiled through a single `_compile_qss(tokens)` builder (`~70%` smaller QSS, single source of truth, sub-20ms runtime theme switching).
- Keep exact public API (`THEME_CHOICES`, `is_dark_theme`, `get_theme_stylesheet`, `apply_theme_effects`, `_apply_windows_dwm_frame`) and internal token compatibility (`#0E131F` primary canvas dark, `#0B0F1A` chrome) while **removing expensive `QGraphicsDropShadowEffect` allocations** from scrollable card containers — using crisp CSS/border tokens and subtle gradient elevation instead.
- Create `gui/icons.py`: pure-Python procedural `QIcon`/`QPixmap` SVG renderer producing razor-sharp, theme-tinted crisp vector icons for the 11 apps, navigation dock, toolbar actions, and toast badges (no external network assets needed, crisp at 100%–250% HiDPI).

### 4.4 60 FPS Virtualized Grids & Deferred Chromium (`gui/tab_spreadsheet.py`, `gui/web_host.py`, `gui/tab_image_grid.py`, `gui/tab_pdf_viewer.py`)
- **HyperSheets Virtualization (`HyperSheetTableModel`)**:
  - Replace `SpreadsheetTableWidget(QTableWidget)` and the 3 auxiliary frozen `QTableWidget` panes with `QTableView` + a shared sparse `HyperSheetTableModel(QAbstractTableModel)` reading directly from the backing sheet dict/sparse cell map (`(r, c) -> CellData`) with a lightweight `QStyledItemDelegate` for borders, fills, text styles, and conditional formatting (note: existing standalone sheet chart viewer remains intact; no new `=SPARKLINE` cell formula is added in v4).
  - Provides clean helper APIs (`cell_raw`, `cell_style`, `setSelectionRanges`, `rowSpan`/`columnSpan` or `setSpan` delegation, `model().dataChanged`) so conditional formatting, merges, validation dropdowns, Undo/Redo, 4-quadrant Freeze Panes (sharing the single backing model zero-copy!), and `.xlsx`/CSV/JSON/PDF I/O run seamlessly at 60 FPS.
  - Coalesce multi-cell edits (paste, Fill Down, Auto-Fill, Clear) with single `dataChanged(topLeft, bottomRight)` emissions instead of O(N²) widget item creation.
- **Deferred WebEngine**: Keep `PySide6.QtWebEngineWidgets` strictly un-imported until the user loads an external Web/YouTube URL inside `Vl1GridWorkspace`. Local MP4 grids, HyperSheets, PDF Viewer, Text Writer, and Mantra tools consume zero Chromium memory.
- **Image/PDF Tile Viewport Cache**: Standardize `QPixmapCache` / bounded LRU pixmap cache in `500x Image Grid` and `PDF Thumbnail Viewer` with non-blocking prefetch on `QThreadPool`.

---

## 5. New Modern Attractive GUI ("Aurora Studio" Shell)

### 5.1 Studio Shell Chrome Architecture
```text
+------------------------------------------------------------------------------------+
| [Brand]  [Hub]  [HyperVideo x]  [HyperSheets x]  [+]   | [Ctrl+K] [CPU/GPU] [Bell] | 44px Top Tabbed Bar
+------+-----------------------------------------------------------------------------+
| Dock |  SEARCH OR DROP ANY FILE (.mp4, .pdf, .xlsx, .md, .png)...          [All ▾] |
| 52px |-----------------------------------------------------------------------------|
| Home |  CONTINUE WHERE YOU LEFT OFF (Latest Job / Sheet / Note / Mantra Session)   |
|  *   |-----------------------------------------------------------------------------|
| Media|  STUDIO WORKSPACES   [All (11)] [Video & Media] [Docs & Data] [Grids] [Jaap]|
| Docs |   +-------------------+  +-------------------+  +-------------------+       |
| Grds |   | [SVG] HyperVideo  |  | [SVG] MP4Auto     |  | [SVG] BatchRenam  |       |
| Jaap |   | Speedup + Queue   |  | Prefix Merger     |  | Atomic Undo       |       |
|  --  |   +-------------------+  +-------------------+  +-------------------+       |
| Split|   ... (Category-balanced layout — zero orphan empty slot)                   |
| Setg |                                                                             |
+------+-----------------------------------------------------------------------------+
| [o] Idle  |  1 Running Task [Open Drawer ^]  |  Cloud: Ready      [Theme ▾] [F11]  | 28px Studio Status Bar
+------------------------------------------------------------------------------------+
```

1. **44px Tabbed Top Bar (`StudioTopBar`)**:
   - Displays open workspace tabs (`Hub` pinned + closable open app tabs so switching between e.g. `HyperVideo` and `HyperSheets` preserves scroll/selection/state without returning Home).
   - Houses **Command Palette (`Ctrl+K`)**, **Compact Live Telemetry Sparkline Chip**, **Split View Toggle**, **Focus Mode (`F11`)**, **Theme Quick-Toggle + Picker**, **About**, and **Activity Bell** (opens the slide-out drawer).
   - Preserves clean Windows 11 DWM caption/border sync (applied only when visible to avoid startup flicker).
2. **52px Expandable Studio App Dock (`StudioAppDock`) & Strip Duplicate Sidebars**:
   - Slim icon-first left navigation dock (`52px` collapsed, `220px` expanded via animated `OutCubic` toggle, pinned favorites persisted in SQLite, crisp `gui/icons.py` monochrome/accent SVG icons).
   - **No Per-App Outer `nav_rail` Duplication**: Workspaces strip their `240px` `CollapsibleNavRail` sidebars and promote workspace-specific controls directly into clean **compact inline top toolbars / action bars** (keeping two workspaces side-by-side in Split View spacious!):
     - `HyperVideo Win`: 5 sub-tabs (`Create`, `Queue`, `Active`, `Monitor`, `History`, `Settings`) rendered as a crisp segmented top pill bar inside the HyperVideo pane.
     - `HyperSheets`: workbook selector, New/Duplicate/Delete workbook, Save/Open/Export, and selection summary bar unified cleanly into its top toolbar/footer strip.
     - `Text Writer`: rolling buffer capacity (`2–100 pages`), New/Open/Save/HTML/Copy, and Custom Paste Key unified into its compact top strip.
     - `Mantra Jaap`: Android JSON Import/Export & mala stats integrated into its header/practice strip.
3. **Command-First Studio Hub (`WelcomeScreen` v4)**:
   - **No Empty Grid Hole**: Grouped into clean workflow filter pills (`All`, `Video & Media`, `Docs & Data`, `Massive Grids`, `Mantra Practice`) + clean responsive rows (`3+3+3+2` centered or `4-col / 3-col` balanced breakpoints + quick action strip in the right card/action zone).
   - **Live Filter Search Bar + Universal Drop Target**: Typing filters workspace cards instantaneously; dropping `.mp4/.mkv/.mov` offers 1-click launch into HyperVideo Win / MP4 Grid / 100x Looper; `.pdf` -> PDF Thumbnail Viewer; `.xlsx/.csv/.json` -> HyperSheets; `.png/.jpg` -> 500x Image Grid; `.md/.txt` -> Text Writer.
   - **Continue Recent Strip**: Surfacing the user's actual latest HyperVideo job, Text Writer tab, HyperSheets workbook, and Mantra streak directly from SQLite.
   - **Integrated Utility Strip**: Global DB Export/Import + Cloud Backup & Retrieve + Hardware Summary cleanly surfaced without cluttering cards.
4. **Side-by-Side Split View (`QSplitter`)**:
   - A 1-click Split toggle in the top bar lets users pair any **two distinct open workspaces simultaneously side-by-side** (e.g., `HyperVideo Win` queue beside `HyperBatch Renamer`, or `PDF Thumbnail Viewer` beside `Text Writer`), with a draggable `QSplitter`, swap-panes button, and clean close-pane toggle. Since duplicate `240px` sidebars are removed, both panes stay spacious on `1180px+` screens.
5. **Non-Blocking Toast Stack & Slide-Over Task Drawer (`ToastOverlay`, `ActivityDrawer`)**:
   - Background completions (exports, cloud uploads/restores, batch renames, video renders) surface as sleek auto-dismissing bottom-right **Toast Cards** with clickable action buttons (*Open Folder*, *Undo*, *Switch App*), never freezing flows behind modal popups for routine feedback.
   - A slide-out **Live Activity Drawer** aggregates active FFmpeg queues, Cloud sync history, and recent notifications in one place.

---

## 6. High-Value v4 Feature Upgrades

1. **HyperVideo -> Per-Job Headless Auto-Chain (`Core Scheduler` + `TabQueue`)**:
   - Add per-job post-completion chain options in `TabQueue` (`None`, `Apply Renamer Preset to Output`, `Send to MP4Auto Watched Folder + Trigger Cycle`) stored on `jobs.chain_action` / `jobs.chain_config_json`.
   - When a job completes (`JobScheduler` / `_handle_job_done`), execute the chain **headlessly in a background worker** using `RenamerEngine` or file-copy + `MP4AutoEngine` directly (no need to mount the Renamer or MP4Auto GUI workspace!), surfacing a non-blocking Toast notification with the renamed path or merged clip count (plus refreshing the workspace view if currently open).
2. **Preset Quick-Actions Inside Command Palette (`Ctrl+K`)**:
   - Search not only apps and themes, but also **recent workbooks, saved presets, recent PDFs/folders, and split-view pairs**.
3. **Matched v4 Installer & Documentation**:
   - Bump `APP_VERSION = "4.0.0"` cleanly across `installer_app/setup_ui.py`, `installer.iss`, `HyperVideoWin.spec`, `gui/about_dialog.py`, `docs/USER_GUIDE.html`, `DESIGN.md`, and `README.md`.
   - Align `installer_app/setup_ui.py` palette/SVG icons with Aurora Studio tokens and display clear install metrics.

---

## 7. Verification & Acceptance Criteria

- **Startup & Memory Benchmark Tests (`tests/test_v4_architecture.py`)**:
  - Verify `MainWindow` instantiates with `< 2` heavy workspace modules constructed at boot when `startup_target == "welcome"`.
  - Verify lazy attribute proxies (`tab_queue`, `spreadsheet_workspace`, etc.) construct on demand and round-trip cleanly with `flush_all_workspaces_to_db()`, `import_global_database_file()`, and `set_theme()`.
  - Verify `HardwareManager(..., defer_probe=True)` initializes from SQLite cache without running synchronous subprocess probes on the GUI thread.
  - Verify `db.set_setting_debounced()` coalesces rapid writes and flushes safely on close/backup.
- **GUI & Virtualization Tests (Updated for v4 Architecture)**:
  - Update legacy v3-only internal structural assertions in `tests/test_gui.py`, `tests/test_v3_media_and_viewers.py`, and `tests/test_spreadsheet.py` (`header_bar == 56` -> `44px StudioTopBar`, `QGraphicsDropShadowEffect` checks -> token/elevation checks, `app_stack.count() == 12` -> `WorkspaceTabHost` + lazy mount checks, `QTableWidget` -> `QTableView`/`HyperSheetTableModel` APIs) while preserving 100% functional test coverage across all 11 apps.
  - Verify Multi-Tab workspace opening, closing/unmount-on-close RAM reclamation, Split-View dual-pane mounting, Focus Mode `F11`, Hub category filtering + search, Universal Drop extension routing, ToastOverlay non-blocking display, Headless HyperVideo Auto-Chain execution, and `HyperSheetTableModel` (`QTableView`) editing, formulas, merges, 4-quadrant freeze panes, Undo/Redo, and `.xlsx`/CSV export parity.
- **Full Regression & Cross-Platform Release**:
  - All existing 85 tests + new v4 tests pass cleanly under `QT_QPA_PLATFORM=offscreen` locally (`pytest tests/ -v`) and across GitHub Actions (`windows-latest`, `ubuntu-24.04`, `macos-latest`) producing `.exe`, `.zip`, `.deb`, `.tar.gz`, and `.dmg` under `v4.0.0`.

---

## 8. Left to the Builder

- Exact SVG path strings in `gui/icons.py` matching the 11 tools and Aurora Studio controls.
- Exact QSS spacing/padding tweaks (`4px` / `8px` multiples) and animation easing curves (`160ms–200ms OutCubic`).
- Internal helper naming inside `HyperSheetTableModel` and `ToastOverlay` so existing tests pass cleanly.

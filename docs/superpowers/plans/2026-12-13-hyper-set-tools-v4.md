# Hyper Set Tools v4.0 ("Aurora Studio") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade Hyper Set Tools from v3.0.0 to **v4.0.0 ("Aurora Studio")** with sub-300ms warm startup, cached async hardware/`ffprobe` discovery, 60 FPS virtualized grids (`HyperSheets`), debounced SQLite writes, a token-compiled theme engine without per-card `QGraphicsDropShadowEffect` overhead, and a multi-tabbed split-capable Aurora Studio GUI across all 11 workspaces.

**Architecture:** `MainWindow` boots only `JobDatabase`, cached `HardwareManager(..., defer_probe=True)`, `StudioTopBar` (44px tabbed bar), `StudioAppDock` (52px expandable SVG icon dock), `WorkspaceTabHost` (singleton tabs + `QSplitter` split view + unmount-on-close RAM cleanup), and the category-balanced `WelcomeScreen` Hub. All 11 workspace modules load dynamically on first activation via `WORKSPACE_SPECS` and lazy `@property` proxies on `MainWindow`, while per-app duplicate `nav_rail` sidebars move into compact inline toolbars so Split View stays roomy.

**Tech Stack:** Python 3.12+, PySide6 (`QAbstractTableModel`, `QTableView`, `QSplitter`, `QSvgRenderer`/`QtSvg` or pure `QPainter` SVG paths, `QPropertyAnimation`, `QThreadPool`), SQLite WAL, `openpyxl`, `Pillow`, `pytest`.

**Spec:** [`docs/superpowers/specs/2026-12-13-hyper-set-tools-v4-design.md`](file:///C:/Users/tom12/OneDrive/Desktop/Windows%20APP/Hyper%20Video%20Win/docs/superpowers/specs/2026-12-13-hyper-set-tools-v4-design.md)

## Global Constraints
- Preserve backward compatibility for existing v2/v3 SQLite databases, Global Backup `.db`/`.json` files, and Android Mantra Jaap JSON exports (`core/database.py`).
- Preserve Windows 11 `AppUserModelID` (`HyperVideoWin.Production.Windows11.App`), visible-only DWM frame theming, and zero startup HWND/Ready-pill flickering.
- Zero new native C++/Cython dependencies or `PySide6.QtWebEngineWidgets` eager import at startup (`requirements.txt` stays pure Python + PySide6 stack).
- Keep UNIX line endings (`LF`) on `*.sh`, `*.command`, and `.github/workflows/build_installers.yml`.
- Preserve 100% functional capabilities across all 11 workspaces while migrating v3-only internal UI assertions (`56px` header, `QGraphicsDropShadowEffect`, `QTableWidget` calls, `app_stack.count() == 12`) cleanly to v4 Aurora Studio equivalents.

## Review Focus
1. **Stale `ffprobe` / Hardware Cache after External Binary or File Edit:** Key `media_probe_cache` by `(normalized_path, size_bytes, mtime_ns)` and `hw_profile_cache_json` by `(platform, ffmpeg_bin, ffmpeg_mtime)` so updated media files or swapped FFmpeg binaries invalidate immediately.
2. **Unsaved Debounced Settings Lost on Immediate Exit or Global Backup:** Ensure `db.flush_pending_settings()` runs synchronously at the start of `close()`, `export_global_db()`, `export_global_json()`, and `flush_all_workspaces_to_db()`.
3. **Dangling Signals or Timers After Tab Unmount (`×` Close):** Unmounting a workspace tab (especially `VL1`, `100x Looper`, `MP4Auto`, `TextWriter`, `HyperSheets`) must stop active `QTimer`s / `QMediaPlayer`s / `HostedWebViewport`, remove from `_mounted_workspaces`, and guard lazy `@property` getters so deleted C++ `QObject`s never raise `RuntimeError`.
4. **Split View With Duplicate or Closed Panes:** Activating Split View with the same app on both sides or closing either split pane must fall back gracefully without blank frames or crashing `QSplitter`.
5. **Universal Drop Routing on Unsupported Extensions:** Dropping unknown extensions or folders containing mixed files onto the Hub Drop Zone must never crash; show a clear Toast message or open `HyperBatch Renamer` cleanly.

---

## File Structure Overview

- **Core & Engine Optimization**
  - `core/database.py`: SQLite v4 PRAGMAs (`temp_store=MEMORY`, `cache_size=-16384`), idempotent `jobs` columns (`chain_action`, `chain_config_json`), `media_probe_cache` CRUD, `set_setting_debounced()` / `flush_pending_settings()`, hardware profile cache helpers.
  - `core/hardware.py`: `defer_probe: bool = False` option + SQLite `hw_profile_cache_json` hydration + background probe refresh.
  - `core/ffmpeg_engine.py`, `core/mp4auto_engine.py`, `core/renamer_engine.py`: Optional `db` / shared `probe_media_cached()` lookup.
  - `core/scheduler.py`: Per-job headless `chain_action` executor (`renamer_preset`, `mp4auto_drop`) triggered on job completion without requiring GUI workspace mounts.
- **v4 Design System, Icons & Studio Shell**
  - `gui/icons.py` *(new)*: Pure-Python vector SVG renderer (`get_icon(name, color, size)`, `get_pixmap(...)`) for all 11 workspaces and Studio chrome controls.
  - `gui/theme.py`: `ThemeTokens` + `_compile_qss(tokens)` replacing duplicated QSS blocks; remove `QGraphicsDropShadowEffect` allocations in `apply_theme_effects()`.
  - `gui/workspace_registry.py` *(new)*: Static `WORKSPACE_SPECS` metadata (`key`, `title`, `subtitle`, `category`, `icon`, `module`, `cls`, `extensions`, `legacy_attr`) + dynamic importer.
  - `gui/studio_chrome.py` *(new)*: `StudioTopBar` (44px tabbed chrome), `StudioAppDock` (52px expandable dock + pins), `WorkspaceTabHost` (singleton tabs + `QSplitter` dual-pane split view + unmount cleanup), `ToastOverlay` (non-blocking corner toasts), `ActivityDrawer` (slide-out queue/sync drawer).
  - `gui/welcome_screen.py`: Reimagined Category-Balanced Aurora Hub (`All`, `Video & Media`, `Docs & Data`, `Massive Grids`, `Mantra Practice`), live search bar, Continue Recent strip, Universal Drop Zone, Global DB + Cloud Sync bar.
  - `gui/main_window.py`: Lazy workspace factory + `@property` compat proxies, Split View & Focus Mode (`F11`), `Ctrl+K` recent/preset launcher, Toast + Drawer wiring.
- **Workspaces & Virtualized `HyperSheets`**
  - `gui/web_host.py`, `gui/tab_queue.py`, `gui/tab_text_writer.py`, `gui/tab_mantra_jaap.py`, `gui/tab_hyper_mantra.py`, `gui/tab_mp4auto.py`, `gui/tab_renamer.py`, `gui/tab_vl1_grid.py`, `gui/tab_pdf_viewer.py`, `gui/tab_image_grid.py`, `gui/tab_loop100.py`: Strip duplicate outer `240px` `nav_rail` sidebars; promote tool actions into inline compact toolbars; wire `dispose_workspace()` cleanup hooks; add per-job auto-chain selector in `TabQueue`; add LRU pixmap cache bounds in `PdfViewerWorkspace` / `ImageGridWorkspace`.
  - `gui/tab_spreadsheet.py`: Refactor `SpreadsheetTableWidget` onto `HyperSheetTableModel(QAbstractTableModel)` + `QTableView` + lightweight `QStyledItemDelegate`, sharing the single model across main view + 3 frozen quadrants, while exposing clean view/model compatibility helpers and compact inline top bar.
- **Packaging, Tests & Docs**
  - `installer_app/setup_ui.py`, `installer.iss`, `HyperVideoWin.spec`, `gui/about_dialog.py`, `docs/USER_GUIDE.html`, `DESIGN.md`, `README.md`.
  - `tests/test_v4_architecture.py` *(new)* + updates to `tests/test_gui.py`, `tests/test_v3_media_and_viewers.py`, `tests/test_spreadsheet.py`.

---

### Task 1: Core v4 Performance Layer (SQLite PRAGMAs, Debounce, Media Cache & Async Hardware Cache)

**Files:**
- Modify: `core/database.py`
- Modify: `core/hardware.py`
- Modify: `core/ffmpeg_engine.py`
- Test: `tests/test_v4_architecture.py` *(new)*

**Interfaces:**
- Produces on `JobDatabase`:
  - `set_setting_debounced(self, key: str, value: str, delay_ms: int = 250) -> None`
  - `flush_pending_settings(self) -> int`
  - `get_cached_media_probe(self, path: str, size_bytes: int, mtime_ns: int) -> Optional[Dict[str, Any]]`
  - `put_cached_media_probe(self, path: str, size_bytes: int, mtime_ns: int, payload: Dict[str, Any]) -> None`
  - `create_job(job_dict)` / `update_job(...)` supporting optional `chain_action` and `chain_config_json`
- Produces on `HardwareManager`:
  - `__init__(self, ffmpeg_bin: Optional[str] = None, db: Optional[JobDatabase] = None, defer_probe: bool = False)`
  - `refresh_devices(self) -> List[GPUDevice]` (saves `hw_profile_cache_json` to `db` when provided)

- [ ] **Step 1: Write failing unit tests in `tests/test_v4_architecture.py`**

```python
def test_db_v4_debounce_flush_and_media_probe_cache(tmp_path):
    from core.database import JobDatabase
    db = JobDatabase(str(tmp_path / "v4_core.db"))
    assert db.get_connection().execute("PRAGMA temp_store;").fetchone()[0] == 2  # MEMORY
    db.set_setting_debounced("rapid_key", "v1", delay_ms=5000)
    db.set_setting_debounced("rapid_key", "v2", delay_ms=5000)
    flushed = db.flush_pending_settings()
    assert flushed == 1
    assert db.get_setting("rapid_key") == "v2"

    db.put_cached_media_probe("/tmp/clip.mp4", 1024, 999999, {"duration": 12.5, "fps": 30.0})
    assert db.get_cached_media_probe("/tmp/clip.mp4", 1024, 999999)["duration"] == 12.5
    # Stale size/mtime invalidates cache automatically (Review Focus #1)
    assert db.get_cached_media_probe("/tmp/clip.mp4", 2048, 999999) is None
    assert db.get_cached_media_probe("/tmp/clip.mp4", 1024, 111111) is None

    jid = db.create_job({"name": "ChainJob", "input_file": "a.mp4", "chain_action": "renamer_preset", "chain_config_json": '{"preset":"Clip"}'})
    assert db.get_job(jid)["chain_action"] == "renamer_preset"
    db.close()

def test_hardware_manager_defer_probe_loads_cache_without_subprocess(tmp_path, monkeypatch):
    import json
    from unittest.mock import patch
    from core.database import JobDatabase
    from core.hardware import HardwareManager
    db = JobDatabase(str(tmp_path / "hw.db"))
    db.set_setting("hw_profile_cache_json", json.dumps({
        "key": "cached",
        "devices": [{"index": 0, "name": "Cached GPU", "vendor": "NVIDIA", "vram_total_mb": 8192.0, "preferred_codec": "h264_nvenc", "supported_codecs": ["h264_nvenc"]}],
    }))
    with patch("core.hardware.run_silent", side_effect=AssertionError("Must not probe subprocesses when defer_probe=True")):
        mgr = HardwareManager(db=db, defer_probe=True)
    assert any("Cached GPU" in d.name for d in mgr.devices)
    db.close()
```

- [ ] **Step 2: Run tests to verify failure**
  Run: `QT_QPA_PLATFORM=offscreen python -m pytest tests/test_v4_architecture.py -v` -> FAIL (`set_setting_debounced` / `defer_probe` missing).

- [ ] **Step 3: Implement `JobDatabase` v4 optimizations (`core/database.py`)**
  - Add `PRAGMA temp_store=MEMORY;` and `PRAGMA cache_size=-16384;` in `get_connection()`.
  - Create table `media_probe_cache (norm_path TEXT PRIMARY KEY, size_bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, payload_json TEXT NOT NULL, updated_at TEXT NOT NULL)` and idempotent `ALTER TABLE jobs ADD COLUMN chain_action TEXT NOT NULL DEFAULT 'none'` / `chain_config_json TEXT NOT NULL DEFAULT '{}'`.
  - Implement `set_setting_debounced(key, value, delay_ms=250)` using `threading.Timer` coalescing into `_pending_settings`, `flush_pending_settings()` writing all pending keys in one transaction, and invoke `flush_pending_settings()` at top of `export_global_db()`, `export_global_json()`, and `close()`.
  - Add `get_cached_media_probe` and `put_cached_media_probe`.

- [ ] **Step 4: Implement `HardwareManager(..., db=None, defer_probe=False)` & `VideoEngine.probe_media(..., db=None)`**
  - In `core/hardware.py`: allow `db` + `defer_probe`; cache key includes `(sys.platform, self.ffmpeg_bin, mtime)`; hydrate `self.devices` from `hw_profile_cache_json` (plus CPU fallback) when `defer_probe=True` with zero subprocess calls, and persist updated devices when `refresh_devices()` runs.
  - In `core/ffmpeg_engine.py`: add optional `db: Optional[JobDatabase] = None` parameter to `VideoEngine` / `probe_media()` returning cached info on `(path, st_size, st_mtime_ns)` match and writing on miss.

- [ ] **Step 5: Verify Task 1 tests + existing DB/Hardware tests pass**
  Run: `QT_QPA_PLATFORM=offscreen python -m pytest tests/test_v4_architecture.py tests/test_global_db.py tests/test_hardware.py -v` -> all PASS.

- [ ] **Step 6: Commit Task 1** (`git commit -m "perf(core): add sqlite v4 pragmas, debounced writes, probe cache, and deferred hw probe"`).

---

### Task 2: Vector Icon Renderer (`gui/icons.py`) & Parameterized Aurora Theme Engine (`gui/theme.py`)

**Files:**
- Create: `gui/icons.py`
- Modify: `gui/theme.py`
- Modify: `gui/components.py`
- Test: `tests/test_v4_architecture.py`

**Interfaces:**
- Produces in `gui/icons.py`:
  - `render_svg_pixmap(icon_name: str, color: str = "#F1F5F9", size: int = 20) -> QPixmap`
  - `get_svg_icon(icon_name: str, color: str = "#F1F5F9", size: int = 20) -> QIcon`
  - `APP_ICON_KEYS`: mapping for `"welcome"`, `"hypervideo"`, `"mp4auto"`, `"renamer"`, `"textwriter"`, `"mantrajaap"`, `"spreadsheet"`, `"mc6"`, `"vl1"`, `"pdfviewer4"`, `"500i"`, `"loop100"`, `"settings"`, `"split"`, `"cloud"`, `"bell"`, `"search"`.
- Produces in `gui/theme.py`:
  - `ThemeTokens` dataclass + `THEME_TOKENS: Dict[str, ThemeTokens]`
  - Preserves `THEME_CHOICES`, `is_dark_theme`, `get_theme_stylesheet`, `apply_theme_effects`, `_apply_windows_dwm_frame` while **removing `QGraphicsDropShadowEffect` allocations** and cutting QSS footprint via `_compile_qss(tokens: ThemeTokens) -> str`.

- [ ] **Step 1: Write failing tests in `tests/test_v4_architecture.py`**

```python
def test_icons_and_compiled_aurora_theme(qapp):
    from gui.icons import APP_ICON_KEYS, get_svg_icon, render_svg_pixmap
    from gui.theme import THEME_CHOICES, get_theme_stylesheet, apply_theme_effects
    from PySide6.QtWidgets import QFrame

    for key in APP_ICON_KEYS:
        pm = render_svg_pixmap(key, "#38BDF8", 24)
        assert not pm.isNull() and pm.width() == 24
        assert not get_svg_icon(key).isNull()

    qss_dark = get_theme_stylesheet("dark")
    qss_glass = get_theme_stylesheet("liquid_glass")
    assert "#StudioTopBar" in qss_dark and "#StudioAppDock" in qss_dark
    assert len(qss_dark) < 18000  # Compiled compact QSS instead of 54KB duplicate templates
    assert len(THEME_CHOICES) == 4

    card = QFrame()
    card.setObjectName("WelcomeCard")
    apply_theme_effects(card, "liquid_glass")
    assert card.graphicsEffect() is None  # Zero CPU QGraphicsDropShadowEffect raster cost
```

- [ ] **Step 2: Run test to verify failure** -> FAIL (`No module named 'gui.icons'`).

- [ ] **Step 3: Implement `gui/icons.py`**
  - Define crisp `24x24` SVG path strings using `QtSvg.QSvgRenderer` (with clean `QPainter` polygon fallback if `QtSvg` is unavailable) rendering into device-pixel-aware `QPixmap` / `QIcon`.

- [ ] **Step 4: Implement `ThemeTokens` & `_compile_qss` in `gui/theme.py` + refine `gui/components.py`**
  - Compile Aurora Studio QSS covering `#StudioTopBar` (44px), `#StudioTabBtn`, `#StudioAppDock` (52px/220px), `#StudioStatusBar` (28px), `#ToastCard`, `#ActivityDrawer`, `#Card`, `#WelcomeCard`, `#DropZoneCard`, `#CategoryPill`, `#PrimaryBtn`, `#SecondaryBtn`, `#DangerBtn`, tables, inputs, and scrollbars.
  - Keep `#0E131F` dark primary / `#0B0F1A` chrome aligned with the custom installer, remove `QGraphicsDropShadowEffect` calls from `apply_theme_effects()`, and keep `_apply_windows_dwm_frame` visible-window guarded.

- [ ] **Step 5: Run tests (`pytest tests/test_v4_architecture.py -k "icons_and_compiled" -v`) -> PASS.**

- [ ] **Step 6: Commit Task 2.**

---

### Task 3: Aurora Studio Chrome (`StudioTopBar`, `StudioAppDock`, `WorkspaceTabHost`, `ToastOverlay`, `ActivityDrawer`) & `WorkspaceRegistry`

**Files:**
- Create: `gui/workspace_registry.py`
- Create: `gui/studio_chrome.py`
- Test: `tests/test_v4_architecture.py`

**Interfaces:**
- Produces in `gui/workspace_registry.py`:
  - `WorkspaceSpec` dataclass (`key`, `title`, `short_title`, `subtitle`, `category`, `icon_name`, `module_path`, `class_name`, `extensions`, `legacy_attr`)
  - `WORKSPACE_SPECS: Tuple[WorkspaceSpec, ...]` & `get_workspace_spec(key: str) -> Optional[WorkspaceSpec]` & `route_path_to_workspaces(path: str) -> List[WorkspaceSpec]`
- Produces in `gui/studio_chrome.py`:
  - `StudioTopBar(QFrame)` (`height() == 44`, `sync_open_tabs(...)`, `set_telemetry(...)`, `set_active_jobs(count)`, signals: `tab_selected(str)`, `tab_closed(str)`, `home_requested`, `split_toggled`, `focus_toggled`, `command_palette_requested`, `theme_selected(str)`, `theme_toggle_requested`, `about_requested`, `drawer_toggled`)
  - `StudioAppDock(QFrame)` (`52px` collapsed / `220px` expanded animated dock, pin favorites toggle, signals: `app_requested(str)`, `pin_toggled(str)`)
  - `WorkspaceTabHost(QWidget)` (`mount_singleton(key, factory_fn)`, `activate(key)`, `close_tab(key)` calling `flush_state_to_db` + `dispose_workspace` + `deleteLater()`, `enable_split(left_key, right_key)`, `disable_split()`, `swap_split()`, `mounted_keys() -> List[str]`)
  - `ToastOverlay(QWidget)` (`show_toast(title, message, level="info", action_label="", on_action=None, duration_ms=4000)`)
  - `ActivityDrawer(QFrame)` (slide-over right panel showing active queue items, recent notifications, and Cloud Backup trigger)

- [ ] **Step 1: Write failing tests in `tests/test_v4_architecture.py`**

```python
def test_workspace_tab_host_singleton_split_and_unmount_frees_widget(qapp):
    from gui.workspace_registry import WORKSPACE_SPECS, route_path_to_workspaces
    from gui.studio_chrome import WorkspaceTabHost, StudioTopBar, StudioAppDock, ToastOverlay
    from PySide6.QtWidgets import QLabel

    assert len(WORKSPACE_SPECS) == 11
    assert any(s.key == "vl1" for s in route_path_to_workspaces("clip.mp4"))
    assert route_path_to_workspaces("notes.pdf")[0].key == "pdfviewer4"
    assert route_path_to_workspaces("unknown.bin") == []  # Review Focus #5

    flushed, disposed = [], []
    class DummyWs(QLabel):
        def flush_state_to_db(self): flushed.append(self.text())
        def dispose_workspace(self): disposed.append(self.text())

    host = WorkspaceTabHost(QLabel("Hub"))
    w1 = host.ensure_mounted("hypervideo", lambda: DummyWs("HV"))
    w2 = host.ensure_mounted("textwriter", lambda: DummyWs("TW"))
    assert host.ensure_mounted("hypervideo", lambda: DummyWs("DUP")) is w1  # Singleton
    host.activate("hypervideo")
    host.enable_split("hypervideo", "textwriter")
    assert host.is_split_active() and host.split_keys() == ("hypervideo", "textwriter")
    # Review Focus #4: closing right split tab exits split cleanly without leaving blank pane
    host.close_tab("textwriter")
    assert flushed == ["TW"] and disposed == ["TW"]
    assert not host.is_split_active() and "textwriter" not in host.mounted_keys()

    bar = StudioTopBar()
    assert bar.height() == 44
    dock = StudioAppDock()
    assert dock.collapsed_width == 52
    toast = ToastOverlay(host)
    toast.show_toast("Done", "Exported cleanly", level="success")
    assert toast.active_toast_count() == 1
```

- [ ] **Step 2: Run test -> FAIL (`No module named 'gui.workspace_registry'`).**
- [ ] **Step 3: Implement `gui/workspace_registry.py` and `gui/studio_chrome.py`** carefully covering singleton ownership, clean `QSplitter` re-parenting between stacked view & split view (so `activate`/`enable_split`/`disable_split`/`close_tab` never lose ownership), Focus Mode toggling dock/bar visibility, and safe Toast auto-expiry.
- [ ] **Step 4: Run test -> PASS.**
- [ ] **Step 5: Commit Task 3.**

---

### Task 4: Reimagined Category-Balanced Aurora Hub (`gui/welcome_screen.py`) & Lazy `MainWindow` Shell (`gui/main_window.py`)

**Files:**
- Modify: `gui/welcome_screen.py`
- Modify: `gui/main_window.py`
- Test: `tests/test_v4_architecture.py`

**Interfaces:**
- Produces on `WelcomeScreen`:
  - Signals kept + added: `app_selected(str)`, `file_routed(str, str)` `(app_key, file_path)`, `theme_toggle_requested`, `theme_selected(str)`, `about_requested`, `global_db_*`, `cloud_backup_requested`.
  - Interactive controls: `search_edit: QLineEdit`, category filter pills (`all`, `media`, `docs`, `grids`, `practice`), `drop_zone` accepting dragged files, `recent_strip` populated via `refresh_recent_strip(db: JobDatabase)`, plus balanced 11-app grid (no awkward orphan hole via smart category layout / wide utility card).
- Produces on `MainWindow`:
  - Attributes: `header_bar` (instance of `StudioTopBar`, height 44px), `dock` (`StudioAppDock`), `tab_host` (`WorkspaceTabHost`), `toast_overlay` (`ToastOverlay`), `activity_drawer` (`ActivityDrawer`), `welcome_screen`.
  - Lazy `@property` accessors for `hypervideo_container`, `tab_queue`, `tab_active`, `tab_hardware`, `tab_history`, `tab_settings`, `stack`, `mp4auto_workspace`, `renamer_workspace`, `textwriter_workspace`, `mantra_workspace`, `spreadsheet_workspace`, `hyper_mantra_workspace`, `vl1_workspace`, `pdf_workspace`, `image_grid_workspace`, `loop100_workspace` (each calls `self._ensure_workspace(...)` safely).
  - `switch_app(app_key, initial_file: str = "")`, `close_workspace_tab(app_key)`, `toggle_split_view()`, `toggle_focus_mode()`, `open_command_palette()` (includes recent workbooks, presets, split pairs, and themes), `closeEvent()` flushing debounced DB + mounted workspaces cleanly.

- [ ] **Step 1: Write failing tests in `tests/test_v4_architecture.py`**

```python
def test_mainwindow_v4_lazy_boot_tabs_split_and_focus(qapp, tmp_path):
    from gui.main_window import MainWindow
    from PySide6.QtCore import Qt

    db_path = str(tmp_path / "v4_shell.db")
    win = MainWindow(db_path=db_path)
    # Only Hub booted -> zero heavy workspaces instantiated yet
    assert len(win.tab_host.mounted_keys()) == 0
    assert win.header_bar.height() == 44

    # Search filtering & category tabs on Welcome Hub
    win.welcome_screen.set_category_filter("docs")
    assert win.welcome_screen.visible_card_count() >= 2
    win.welcome_screen.set_search_query("hypersheets")
    assert win.welcome_screen.visible_card_count() == 1

    # Lazy mount via switch_app + Split View + Focus Mode F11 + close unmount
    win.switch_app("textwriter")
    win.switch_app("renamer")
    assert set(win.tab_host.mounted_keys()) == {"textwriter", "renamer"}
    win.toggle_split_view()
    assert win.tab_host.is_split_active()
    win.toggle_focus_mode()
    assert win.dock.isHidden()
    win.toggle_focus_mode()
    assert not win.dock.isHidden()

    win.close_workspace_tab("renamer")
    assert "renamer" not in win.tab_host.mounted_keys()
    win.close()
```

- [ ] **Step 2: Run test -> FAIL.**
- [ ] **Step 3: Refactor `gui/welcome_screen.py`** to v4 Aurora Studio Hub (Live Search, Category Filter Pills, Continue Recent Strip, Universal Drag-and-Drop Zone routing extensions via `route_path_to_workspaces`, balanced layout with zero awkward empty cell, Global DB & Cloud Backup strip).
- [ ] **Step 4: Refactor `gui/main_window.py`** to v4 lazy `WorkspaceTabHost` + `StudioTopBar` + `StudioAppDock` + `ToastOverlay` + `ActivityDrawer`, wiring `HardwareManager(..., db=self.db, defer_probe=True)`, lazy `@property` proxies, `F11` Focus Mode, Split View toggle, and clean shutdown flush.
- [ ] **Step 5: Run tests (`pytest tests/test_v4_architecture.py -v`) -> PASS.**
- [ ] **Step 6: Commit Task 4.**

---

### Task 5: Strip Duplicate Per-App Sidebars & Wire Workspace Cleanup Across the 10 Workspaces

**Files:**
- Modify: `gui/tab_text_writer.py`, `gui/tab_mantra_jaap.py`, `gui/tab_hyper_mantra.py`, `gui/tab_mp4auto.py`, `gui/tab_renamer.py`, `gui/tab_vl1_grid.py`, `gui/tab_pdf_viewer.py`, `gui/tab_image_grid.py`, `gui/tab_loop100.py`, `gui/web_host.py`, `core/pdf_thumbs_engine.py`, `core/image_grid_engine.py`
- Test: `tests/test_text_writer.py`, `tests/test_mantra_jaap.py`, `tests/test_hyper_mantra.py`, `tests/test_mp4auto.py`, `tests/test_renamer.py`, `tests/test_v3_media_and_viewers.py`

**Interfaces:**
- Every workspace implements cleanly:
  - `flush_state_to_db(self) -> None`
  - `dispose_workspace(self) -> None` (stops timers, players, media handles, clears cached pixmaps on unmount — Review Focus #3)
  - `apply_theme(self, theme_name: str) -> None`
  - `open_file(self, path: str) -> None` *(for file-opening tools: PDF Viewer, Text Writer, VL1, 500i, Loop100, Renamer)* so Universal Drop routes files directly into newly opened tabs!
- `gui/web_host.py`: `HostedWebViewport.dispose()` explicitly deletes `QWebEngineView` safely if initialized.

- [ ] **Step 1: Write failing workspace cleanup & drop-open tests in `tests/test_v4_architecture.py`** verifying `open_file()` / `dispose_workspace()` across TextWriter, PdfViewer, ImageGrid, Loop100, and VL1 without leftover active timers or raised errors.
- [ ] **Step 2: Run test -> FAIL.**
- [ ] **Step 3: Strip `240px` `CollapsibleNavRail` outer sidebars from the 9 non-sheet/non-HyperVideo workspaces** (leaving a unified `StudioAppDock` in `MainWindow` + compact inline top toolbars inside `TextWriterWorkspace` for rolling buffer/file buttons, `MantraJaapWorkspace` for JSON Import/Export & totals, and single-row action bars for `VL1`, `PdfViewer`, `ImageGrid`, `Loop100`, `MP4Auto`, `Renamer`, `MC6`; keep safe no-op compatibility aliases if any legacy caller checks `nav_rail` or `apply_theme`).
- [ ] **Step 4: Add bounded `QPixmapCache` / LRU cache in `PdfViewerWorkspace` & `ImageGridWorkspace` and `dispose_workspace()` hooks everywhere.**
- [ ] **Step 5: Run all workspace test suites (`pytest tests/test_text_writer.py tests/test_mantra_jaap.py tests/test_hyper_mantra.py tests/test_mp4auto.py tests/test_renamer.py tests/test_v3_media_and_viewers.py tests/test_v4_architecture.py -v`) -> PASS.**
- [ ] **Step 6: Commit Task 5.**

---

### Task 6: Virtualized `HyperSheets` Grid (`HyperSheetTableModel` + `QTableView`) & Compact Toolbar

**Files:**
- Modify: `gui/tab_spreadsheet.py`
- Modify: `tests/test_spreadsheet.py`
- Test: `tests/test_spreadsheet.py`, `tests/test_v4_architecture.py`

**Interfaces:**
- Produces in `gui/tab_spreadsheet.py`:
  - `HyperSheetTableModel(QAbstractTableModel)` backed directly by sheet dicts (`rows`, `cols`, `cells`, conditional styles cache, formulas/display cache).
  - `HyperSheetDelegate(QStyledItemDelegate)` rendering borders, custom fills, alignment, font bold/italic/underline, and validation indicator cleanly.
  - `SpreadsheetTableView(QTableView)` preserving compatibility methods (`setCurrentCell`, `currentRow`, `currentColumn`, `selectedRanges`, `setSpan`, `rowSpan`, `columnSpan`, `isRowHidden`, `cell_value_at(r, c)`, `cell_raw_at(r, c)`).
  - Shared single model attached to `self.table` + 3 frozen quadrants (`_frozen_top`, `_frozen_left`, `_frozen_corner`) with zero item cloning!
  - Relocates workbook selector, New/Dup/Del workbook, Save/Open/Export/Sample, and selection stats out of the removed `nav_rail` into a compact inline top toolbar strip so Split View has full width.

- [ ] **Step 1: Add virtualization & performance test in `tests/test_v4_architecture.py` (using `QAbstractItemModel` / 5,000-cell batch fill under 0.5s, plus 4-quadrant shared model assertion)** and update `QTableWidget`-specific test selectors in `tests/test_spreadsheet.py` where needed while keeping every behavioral assertion identical.
- [ ] **Step 2: Run `pytest tests/test_spreadsheet.py tests/test_v4_architecture.py -v` -> FAIL on new model assertions.**
- [ ] **Step 3: Implement `HyperSheetTableModel`, `HyperSheetDelegate`, and `SpreadsheetTableView(QTableView)` inside `gui/tab_spreadsheet.py`**, wiring 4-quadrant Freeze Panes onto the shared model, batched `dataChanged`, debounced DB auto-save (`set_setting_debounced` / workbook DB update), compact top workbook bar, and `dispose_workspace()` cleanup.
- [ ] **Step 4: Run `pytest tests/test_spreadsheet.py tests/test_v4_architecture.py -v` -> PASS.**
- [ ] **Step 5: Commit Task 6.**

---

### Task 7: Per-Job Headless HyperVideo Auto-Chain, Toast Notifications & Command Palette v4

**Files:**
- Modify: `core/scheduler.py`
- Modify: `gui/tab_queue.py`
- Modify: `gui/main_window.py`
- Test: `tests/test_v4_architecture.py`

**Interfaces:**
- Produces on `JobScheduler` / `MainWindow`:
  - `JobScheduler.execute_post_chain(job: Dict[str, Any], final_file: str) -> Optional[Dict[str, Any]]` executing headlessly on background worker when `chain_action == "renamer_preset"` (invokes `RenamerEngine`) or `chain_action == "mp4auto_drop"` (copies into configured `mp4auto_source_folder` and optionally runs one `MP4AutoEngine` cycle), returning Toast summary metadata emitted via `SchedulerBridge`.
  - `TabQueue` adds clean per-job **"After Encode Chain"** selector (`None`, `Auto-Rename with Preset`, `Send to MP4Auto Folder`) persisted on `jobs.chain_action` + `chain_config_json`.
  - `MainWindow` renders HyperVideo's 5 sub-tabs (`tab_queue`, `tab_active`, `tab_hardware`, `tab_history`, `tab_settings`) using a sleek segmented top pill bar (no `240px` outer sidebar) and surfaces completions cleanly via `ToastOverlay` + `ActivityDrawer`.

- [ ] **Step 1: Write failing test in `tests/test_v4_architecture.py`** testing headless `renamer_preset` chain and `mp4auto_drop` copy/trigger without mounting `RenamerWorkspace` or `MP4AutoWorkspace` UI, plus `TabQueue` per-job chain persistence.
- [ ] **Step 2: Run test -> FAIL.**
- [ ] **Step 3: Implement `execute_post_chain` in `core/scheduler.py`, segmented HyperVideo navigation & Toast/Drawer completion signals in `gui/main_window.py`, and per-job Chain controls in `gui/tab_queue.py`.**
- [ ] **Step 4: Run tests -> PASS.**
- [ ] **Step 5: Commit Task 7.**

---

### Task 8: Test Suite Alignment, v4.0.0 Custom Installer, Packaging & Documentation

**Files:**
- Modify: `tests/test_gui.py`, `tests/test_v3_media_and_viewers.py`, `tests/test_cross_platform.py`
- Modify: `installer_app/setup_ui.py`, `installer.iss`, `HyperVideoWin.spec`
- Modify: `gui/about_dialog.py`, `docs/USER_GUIDE.html`, `DESIGN.md`, `README.md`

**Interfaces:**
- All version badges/metadata updated cleanly from `3.0.0` to `4.0.0` (`APP_VERSION`, `MyAppVersion`, Welcome Hero badge, About dialog, installer version metadata).
- Legacy v3-only GUI unit assertions in `tests/test_gui.py` and `tests/test_v3_media_and_viewers.py` updated for v4 (`StudioTopBar` 44px, `StudioAppDock` 52px, `WorkspaceTabHost` multi-tab/split host, painted elevation without `QGraphicsDropShadowEffect`).

- [ ] **Step 1: Update `tests/test_gui.py` & `tests/test_v3_media_and_viewers.py`** so old `header_bar.height() == 56`, `QGraphicsDropShadowEffect`, `app_stack.count() == 12`, and `nav_rail.width()` assertions target the new v4 `StudioTopBar`, `StudioAppDock`, and `WorkspaceTabHost` components cleanly while preserving every behavioral test across all 11 workspaces.
- [ ] **Step 2: Update `installer_app/setup_ui.py`, `installer.iss`, `HyperVideoWin.spec`** (include `gui.icons`, `gui.workspace_registry`, `gui.studio_chrome`, bump version `4.0.0`, match Aurora Studio SVG/color accents on installer).
- [ ] **Step 3: Update `gui/about_dialog.py`, `docs/USER_GUIDE.html`, `DESIGN.md`, and `README.md`** for **v4.0.0 Aurora Studio** (documenting Multi-Tabs, Split View, Focus Mode `F11`, Universal Drop Hub, Virtualized HyperSheets, Cached Async Hardware/Probe, and Per-Job Auto-Chain).
- [ ] **Step 4: Run the full automated test suite locally (`QT_QPA_PLATFORM=offscreen python -m pytest tests/ -v`)** -> confirm ALL tests pass cleanly with zero failures or skipped assertions.
- [ ] **Step 5: Run `python build_release.py` locally** to verify standalone `--onedir` EXE (`4.0.0.0`) + `release/HyperSetTools_Setup.exe` + `release/HyperSetTools_Win64_Portable.zip` build cleanly.
- [ ] **Step 6: Commit Task 8.**

---

## Self-Review Results
- **Spec Coverage:** Lazy boot & proxies (§4.1 -> Tasks 3, 4), SQLite PRAGMAs/debounce/probe & HW cache (§4.2 -> Task 1), Token-compiled QSS & SVG icons without drop-shadow lag (§4.3 -> Task 2), `HyperSheets` `QTableView` virtualization + deferred Chromium + image/PDF cache (§4.4 -> Tasks 5, 6), Aurora Studio GUI Chrome/Tabs/Dock/Hub/Split/Toast/Drawer (§5 -> Tasks 3, 4, 5), Headless Per-Job Chain & Command Palette v4 (§6 -> Tasks 4, 7), Packaging/Installer/Tests/Docs (§7 -> Task 8). Zero gaps.
- **Type & Symbol Consistency:** Verified across all tasks (`StudioTopBar`, `StudioAppDock`, `WorkspaceTabHost`, `ToastOverlay`, `ActivityDrawer`, `WORKSPACE_SPECS`, `HyperSheetTableModel`, `flush_state_to_db()`, `dispose_workspace()`, `set_setting_debounced()`, `flush_pending_settings()`, `execute_post_chain()`).
- **Review Focus Pinned:** Every one of the 5 failure modes maps explicitly to concrete test assertions inside Tasks 1, 3, and 5.

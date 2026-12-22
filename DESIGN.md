# Hyper Set Tools v6.0.0 — HyperNova Studio Design System (`DESIGN.md`)

**Stack:** Pure Python + **PySide6** (`>= 6.6.0`, Compiled `ThemeTokens` QSS + `QSvgRenderer` Vector Icons + `QPropertyAnimation` + `QThreadPool` Signal Bridges)  
**Design Principles:** Painted Mica/Fluent elevation (zero per-card `QGraphicsDropShadowEffect` CPU raster overhead), crisp 1px hairline borders, clear typographic hierarchy, strict **8px spacing grid**, sub-300ms lazy workspace boot, zero UI-thread blocking.

---

## 1. Cohesive Color Palette

### Dark Mode Primary (Installer-Aligned Midnight Obsidian — Default)
| Token | Hex Value | Usage | Contrast / Notes |
| --- | --- | --- | --- |
| `--bg-canvas` | `#0E131F` | Main workspace & scrollable viewport canvas | Primary midnight obsidian canvas |
| `--bg-chrome` | `#0B0F1A` | Studio Top Bar (`#StudioTopBar`), SVG App Dock (`#StudioAppDock`), Status Bar (`#StudioStatusBar`) | Anchors persistent chrome & Windows 11 DWM titlebar seamlessly |
| `--bg-surface` | `#161D2E` | Modular `FluentCard` (`QFrame#Card`, `#WelcomeCard`) elevated containers | Distinct from canvas via 1px hairline + elevation |
| `--bg-surface-hover` | `#1B2438` | Interactive card / nav hover background | Crisp hover clarity |
| `--bg-subtle` | `#0B101B` | Input fields, nested option boxes (`#NestedOptionsFrame`), telemetry chips | Recessed input depth |
| `--border-hairline` | `#28344B` | Subtle `1px solid` card, rail, header, and input borders | Crisp non-muddy edge separation |
| `--border-hover` | `#38BDF8` | Interactive border highlight on hover & active controls | Flagship cyan glow accent |
| `--text-primary` | `#F1F5F9` | Primary headings, labels, active controls | `> 12:1` contrast on `--bg-surface` |
| `--text-secondary` | `#94A3B8` | Helper subtitles, metadata, inactive nav text | `> 5.8:1` WCAG AA compliant |
| `--text-muted` | `#64748B` | Placeholders, footer versions, axis labels | Intentional low-emphasis hierarchy |
| `--accent-primary` | `#0078D4 → #0EA5E9` | Primary CTAs (`#PrimaryBtn`), active slider fills & progress chunks | Official Windows 11 Fluent gradient accent |
| `--accent-bright` | `#38BDF8` | Active nav rail indicator (`3px` bar), active link & telemetry emphasis | Crisp readability on midnight obsidian surfaces |
| `--accent-subtle` | `rgba(56, 189, 248, 0.14)` | Active nav pill fill & version badge highlight | Quiet stateful selection |

### Light Mode Toggle (Alabaster Mica)
| Token | Hex Value | Usage | Contrast / Notes |
| --- | --- | --- | --- |
| `--bg-canvas` | `#F3F3F3` | Main workspace & scrollable canvas | Clean daytime desktop surface |
| `--bg-chrome` | `#EAECEF` | Collapsible Left Navigation Rail & Top Header Bar chrome | Separates navigation frame cleanly |
| `--bg-surface` | `#FFFFFF` | Modular `FluentCard` containers | Crisp elevated card contrast (`1px solid #DCE1EA`) |
| `--bg-surface-hover` | `#F7F9FC` | Subtle interactive surface lift | Minimal glare |
| `--bg-subtle` | `#F9FAFC` | Inputs, nested boxes, telemetry chips | Lightly recessed interior wells |
| `--border-hairline` | `#DCE1EA` | Subtle `1px solid` hairline borders on cards/chrome | Clean crisp geometry |
| `--text-primary` | `#14181F` | Headings & primary copy | `> 14:1` contrast on `#FFFFFF` |
| `--text-secondary` | `#525C6E` | Helper copy, subtitles, secondary chrome | `> 6.2:1` WCAG AA compliant |
| `--accent-primary` | `#0067B8` | Primary buttons, active borders, selected pills | High-contrast Windows Light Fluent blue |

### Semantic Status Colors
| State | Dark Tint / Text | Light Tint / Text | Meaning |
| --- | --- | --- | --- |
| Success | `#0E5A2F` / `#6CCB5F` | `#DFF6DD` / `#107C41` | Completed job, synced state, valid formula |
| Running / Active | `#004E8C` / `#60CDFF` | `#D0E8F9` / `#005A9E` | Active background worker or queued task |
| Warning / Paused | `#634C00` / `#FFD700` | `#FFF4CE` / `#8A6100` | Crash recovery notice, pause, validation alert |
| Error / Destructive | `#6E121B` / `#FF99A4` | `#FDE7E9` / `#A80000` | Failed job, dangerous action (`#DangerBtn`), collision |

*(The suite compiles **Obsidian Dark**, **Alabaster Light**, **Liquid Glass**, and **Neumorphism** cleanly from `ThemeTokens` (`gui/theme.py`) into compact `<18KB` QSS with painted bevels and zero `QGraphicsDropShadowEffect` overhead.)*

---

## 2. Typography Scale (`Segoe UI Variable`)

- **UI Font Stack:** `'Segoe UI Variable Text', 'Segoe UI Variable Display', 'Segoe UI', system-ui, sans-serif`
- **Monospace Stack (Logs, Formulas, Numeric Telemetry):** `'Cascadia Code', 'Consolas', monospace`
- **Hierarchy:**

| Role | Size | Weight | Usage | Rules |
| --- | --- | --- | --- | --- |
| Display Hero | `24px` | `700` | Welcome Portal hero title, Mantra primary readout | Sentence case, tight tracking |
| Page Title | `18px` | `700` | Top Header Bar active workspace title | Left-aligned, paired with 1-line helper |
| Card Title | `14px` | `600` | Modular `FluentCard` section headers | Word-wrapped, clean hierarchy |
| Body / Control | `13px` | `400` / `500` | Inputs, buttons, nav labels, table cells | Standard readable density |
| Caption / Helper | `12px` | `400` | `CardSub` descriptions, status hints | Minimum `4.5:1` contrast |
| Badge / Metadata | `11px` | `600` | Telemetry labels, status pills, version tags | Avoid excessive all-caps noise |

---

## 3. Strict 8px Spacing Grid & Layout Architecture

Every structural dimension adheres to **multiples of 8px** (`4px` micro, `8px` tight, `16px` standard card padding & gap, `24px` workspace margin, `32px` major rhythm):

```
+------------------------------------------------------------------------------------+
| [Hub] [Tab 1 ×] [Tab 2 ×]  |  [CPU/RAM] [N Tasks] [Ctrl+K] [Split] [F11] [Theme]   |  44px StudioTopBar
+------+------------------------------------------------------------------+----------+
| Dock |  WorkspaceTabHost (Single Active Tab or QSplitter Dual Split)    | Activity |
| 52px |  +-----------------------------+  +-----------------------------+ |  Drawer  |
| SVG  |  | Modular FluentCard          |  | Modular FluentCard          | |  (320px  |
| (or  |  | 1px border · 12px radius    |  | 1px border · 12px radius    | | slide-   |
| 220px|  | 16px internal padding       |  | 16px internal padding       | |  over)   |
| pin) |  +-----------------------------+  +-----------------------------+ |          |
+------+------------------------------------------------------------------+----------+
| Aurora Studio Hub • Context Status             Ctrl+K Palette • F11 Focus • Ctrl+B |  28px StudioStatusBar
+------------------------------------------------------------------------------------+
```

### Key Geometric Tokens
- **Studio Top Bar (`StudioTopBar` / `#StudioTopBar`):** `44px` fixed height (`studio_topbar_height`), pinned Hub button, scrollable closable workspace tabs, live telemetry pill, active task badge, `Ctrl+K` Command Palette, Split View toggle, `F11` Focus Mode toggle, 4-theme switcher, About, and Activity Bell.
- **Studio App Dock (`StudioAppDock` / `#StudioAppDock`):**
  - Collapsed width: `52px` (`studio_dock_collapsed`) SVG icon-only rail with hover tooltips (`gui/icons.py`).
  - Expanded width: `220px` (`studio_dock_expanded`) with app labels and pinned favorite reordering (`160ms` `OutCubic` `QPropertyAnimation`, `Ctrl+B`).
- **Studio Status Bar (`#StudioStatusBar`):** `28px` compact context & shortcut footer (`studio_statusbar_height`).
- **Workspace Tab Host (`WorkspaceTabHost`) & Overlays:** Singleton lazy workspace mounting (`gui/workspace_registry.py`), side-by-side `QSplitter` Split View, non-blocking bottom-right `ToastOverlay`, and slide-over `ActivityDrawer`.
- **Modular Content Cards (`FluentCard`):**
  - `border: 1px solid` hairline (`--border-hairline`)
  - `border-radius: 12px` (`13px` on `#WelcomeCard`)
  - `padding: 16px` (`2 × 8px`), inter-card gutter `16px` (`2 × 8px`).

---

## 4. Threading, Caching & UI Responsiveness Architecture

Heavy workloads **never** run on the Qt GUI event loop (`MainWindow` thread):
1. **Lazy Workspace Factory & Clean Unmount:** `MainWindow` boots only core DB/scheduler/chrome without importing heavy `gui.tab_*` modules (`<300ms` boot). Closing a tab flushes pending state and calls `dispose_workspace()` cleanly.
2. **Typed Qt `Signal` Bridges (`SchedulerBridge`, `MP4AutoBridge`, `WorkerTaskRunner`):** All FFmpeg encodes, FFprobe inspections, folder scans, GitHub Release HTTP checks, hardware telemetry sampling, and headless post-job Auto-Chains execute on dedicated background threads / `QThreadPool` workers (`setAutoDelete(True)`) and marshal state updates strictly back to the main thread via Qt Signals.
3. **Cached Async Hardware & `ffprobe` Media Cache:** `HardwareManager(defer_probe=True)` loads persisted GPU profiles immediately and refreshes off-thread; `VideoEngine` caches `ffprobe` metadata in SQLite `media_probe_cache` keyed by `(path, size, mtime_ns)`.
4. **Debounced SQLite Writer & Virtualized Views:** High-frequency settings writes coalesce via `db.set_setting_debounced(...)` (auto-flushed on export and shutdown), and `HyperSheets` uses a sparse `QTableView` + `QAbstractTableModel` with shared 4-quadrant Freeze Panes for 60 FPS scrolling.
5. **Prism Core 3D v6.0 Iconography, Midnight OLED, Bento Hub & FTS5 Search:** `create_icon.py` generates the sculpted **Prism Core 3D** emblem (`512px` PNG + `16..256px` ICO) and 11 per-workspace `.ico`/`.png` badges cleanly; `gui/theme.py` compiles 5 themes (adding true-black `#000000` **Midnight OLED**) + 6 dynamic accent presets with instant QSS disk caching; `gui/studio_chrome.py` supports detachable pop-out windows + frameless window chrome; `gui/welcome_screen.py` hosts dual Bento Hero cards; and `JobDatabase.search_global` provides sub-millisecond SQLite `FTS5` search (vault-safe), while `StudioTrayController`, `FloatingTelemetryHUD`, `WorkflowRunner`, `CloudBackupScheduler`, and `core.app_updater` run cleanly in the background.

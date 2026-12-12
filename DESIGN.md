# Hyper Set Tools — Windows 11 Fluent Design System (`DESIGN.md`)

**Stack:** Pure Python + **PySide6** (`>= 6.6.0`, QSS Fluent Tokens + `QPropertyAnimation` + `QThreadPool` Signal Bridges)  
**Design Principles:** Windows 11 Mica/Fluent elevation, tactile micro-interactions, clear typographic hierarchy, strict **8px spacing grid**, zero UI-thread blocking.

---

## 1. Cohesive Color Palette

### Dark Mode Primary (Installer-Aligned Midnight Obsidian — Default)
| Token | Hex Value | Usage | Contrast / Notes |
| --- | --- | --- | --- |
| `--bg-canvas` | `#0E131F` | Main workspace & scrollable viewport canvas | Primary midnight obsidian canvas |
| `--bg-chrome` | `#0B0F1A` | Collapsible Left Navigation Rail (`#Sidebar`) & Top Header Bar (`#TopHeaderBar`) | Anchors persistent chrome & Windows 11 DWM titlebar seamlessly |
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

*(The suite also preserves **Liquid Glass** and **Neumorphism** theme presets selectable from the theme switcher while keeping Dark Primary and Light Mode as the fast one-click toggle.)*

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
+-------------------------------------------------------------------------------+
| [☰]  Hyper Set Tools  •  Workspace Title   | [Worker Status] [Ctrl+K] [Theme] |  56px (7×8) Top Header Bar
+-----------+-------------------------------------------------------------------+
| Nav Rail  |  Banner Alerts (16px gutter, dismissable, Signal-driven)          |
|  240px    |  +-----------------------------+  +-----------------------------+ |
| (or 64px  |  | Modular FluentCard          |  | Modular FluentCard          | |
| collapsed |  | 1px border · 8px radius     |  | 1px border · 8px radius     | |
| icon mode)|  | 16px internal padding       |  | 16px internal padding       | |
|           |  +-----------------------------+  +-----------------------------+ |
|           |                     16px vertical & column gap                    |
+-----------+-------------------------------------------------------------------+
```

### Key Geometric Tokens
- **Top Header Bar (`#TopHeaderBar`):** `56px` fixed height (`7 × 8px`), `16px` horizontal padding, `8px` control spacing, `1px solid` bottom hairline border.
- **Collapsible Left Navigation Rail (`CollapsibleNavRail` / `#Sidebar`):**
  - Expanded width: `240px` (`30 × 8px`) with icon + label items (`8px` horizontal margins, `8px` vertical padding, `6px` pill radius, `3px` active left indicator).
  - Collapsed width: `64px` (`8 × 8px`) compact icon-only rail with rich hover tooltips and smooth `160ms` `OutCubic` `QPropertyAnimation`.
- **Modular Content Cards (`FluentCard`):**
  - `border: 1px solid` hairline (`--border-hairline`)
  - `border-radius: 8px` (`1 × 8px`)
  - `padding: 16px` (`2 × 8px`), inter-card gutter `16px` (`2 × 8px`).

---

## 4. Threading & UI Responsiveness Architecture

Heavy workloads **never** run on the Qt GUI event loop (`MainWindow` thread):
1. **Typed Qt `Signal` Bridges (`SchedulerBridge`, `MP4AutoBridge`, `WorkerTaskRunner`):** All FFmpeg encodes, FFprobe inspections, folder scans, GitHub Release HTTP checks, hardware telemetry sampling, and archive writes execute on dedicated background threads / `QThreadPool` workers (`setAutoDelete(True)`) and marshal state updates strictly back to the main thread via Qt Signals.
2. **Header Worker Pill Feedback:** `WorkerTaskRunner` tracks active asynchronous tasks (`active_count_changed(int)`) and updates the non-blocking header indicator pill live (`Ready` vs `Active Tasks (N)`).
3. **Cohesive Action Naming:** Buttons use clear active verbs matching user outcomes (`Queue Job`, `Scan Folder`, `Save Workbook`), avoiding vague copy or unrequested decorative chrome.

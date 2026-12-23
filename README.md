# Hyper Set Tools v6.0.0 (HyperNova Studio)

**Cross-Platform 11-App Media, Mantra, File, Markdown, Document, Grid & Spreadsheet Suite** — by **Chotu TPP**

Available natively for **Windows 11/10 (x64 & ARM64)**, **Ubuntu / Debian / Linux**, and **macOS (Apple Silicon & Intel)** featuring the **HyperNova Studio** Obsidian Prism Frameless Shell, **Prism Core 3D** iconography & direct `--app` app shortcuts, **5 compiled themes** (**Dark Fluent**, **Light Fluent**, **Liquid Glass**, **Neumorphism**, **Midnight OLED**) + **6 dynamic accent presets** (`Azure`, `Cyan`, `Violet`, `Emerald`, `Amber`, `Rose`), **Detachable Pop-Out Windows**, **SQLite FTS5 Global Search (`Ctrl+Shift+F`)**, Bento Hero Hub, System Tray + Floating Telemetry/Jaap HUD, Thermal Guard queue throttling, native `QtMultimedia` grids (Windows ARM64 parity), Visual Workflow Pipelines, Scheduled Auto Cloud Backup with retention pruning, SHA-256 Verified In-App Updater, Split View, Focus Mode (`F11`), and Universal Drag-and-Drop Hub.

---

## 📦 Download Installers

Download the latest installers for your operating system from the **[GitHub Releases](https://github.com/tom123451989/Hyper-Video-Win/releases)** page (or automated CI builds on **[GitHub Actions](https://github.com/tom123451989/Hyper-Video-Win/actions)**):

| Operating System | Recommended Installer | Alternative / Portable | What's Included |
| :--- | :--- | :--- | :--- |
| **Windows (10/11 x64)** | `HyperSetTools_Setup.exe` | `HyperSetTools_Win64_Portable.zip` | Frameless Windows 11 custom GUI installer (`--onedir` app, Qt6/WebEngine/Pdf, FFmpeg, FFprobe, AppUserModelID shortcuts, native uninstaller, docs & source) |
| **Windows 11 (ARM64)** | `HyperSetTools_WinARM64_Setup.exe` | `HyperSetTools_WinARM64_Portable.zip` | Native Snapdragon / ARM64 frameless Windows 11 installer (`win_arm64` PySide6/WebEngine, native ARM64 FFmpeg/FFprobe, AppUserModelID shortcuts, docs & source) |
| **Ubuntu / Debian / Linux** | `HyperSetTools_6.0.0_linux_amd64.deb` | `HyperSetTools_6.0.0_linux_amd64.tar.gz` or `./install_linux.sh` | Standalone app, CLI launcher, Desktop/Menu icons, XCB & WebEngine libs, FFmpeg integration, docs & source |
| **macOS (Apple Silicon & Intel)** | `HyperSetTools_6.0.0_macOS_x86_64.dmg` | `./install_macos.command` | Drag-and-drop `Hyper Set Tools.app` bundle (Intel & Apple Silicon via Rosetta 2), FFmpeg integration, docs & source |

---

## ✨ HyperNova Studio v6.0.0 Flagship Architecture & Highlights

- **Prism Core 3D Icon & Obsidian Prism Frameless Chrome:** Multi-size (`16px..256px`) **Prism Core 3D** master emblem + duotone chrome SVGs + 11 per-workspace `.ico`/`.png` badges in `resources/app_icons/`. Frameless top bar with drag-to-move, double-click maximize/restore, custom window buttons, and **Detachable Pop-Out Workspace Windows** (`popout`).
- **Midnight OLED Theme & 6 Dynamic Accent Presets + QSS Disk Cache:** True-black `#000000` OLED surface theme alongside Dark Fluent, Light Fluent, Liquid Glass & Neumorphism, custom accent picker persisted in SQLite (`accent_color`), and hash-keyed compiled QSS disk caching.
- **Bento Hero Hub & FTS5 Global Search (`Ctrl+Shift+F`):** Dual Hero Bento cards (Resume + Live Hardware Pulse), interactive category filters, and sub-millisecond SQLite `FTS5` search across jobs, spreadsheets, mantras & unlocked notes (strictly excluding PBKDF2-encrypted vault tabs).
- **System Tray, Floating HUD, Thermal Guard & Sparklines:** Optional Minimize-to-Tray background mode, always-on-top translucent Floating HUD (`CPU/RAM/GPU/HDD` + Quick `+1 Jaap`), 5-minute rolling `TabHardware` dual-axis sparklines, and configurable hysteresis **Thermal Guard** (`>= threshold` pauses active encodes; cools `5°C` before resuming).
- **Native `QtMultimedia` Grids (Windows ARM64 & Headless Parity):** `Loop100` (`NativeAudioPool`) and `VL1` (`NativeVideoTilePanel`) fall back automatically to pure `PySide6.QtMultimedia` + FFmpeg poster extraction when Chromium WebEngine is unavailable.
- **Visual Workflow Pipelines, Scheduled Auto-Backup & Verified Updater:** Build reusable SQLite workflow recipes across apps (`Workflows`), enable periodic / on-exit **Auto Cloud Backup** with `Keep Latest N` pruning, and verify GitHub Release installers via SHA-256 directly inside **About & Docs**.
- **Workspace v6.0 Upgrades:**
  - *HyperVideo Win:* Interactive Trim Timeline Scrubber + visual aspect Crop reticle overlay, **Lossless Smart Cut (`-c copy`)** when `1.0x` + Trim + no Crop + `Target MB = 0`, and GPU `-hwaccel` (`cuda` / `d3d11va` / `videotoolbox`) decode toggle.
  - *MP4Auto Processor:* Non-blocking **Watch Auto-Pilot** (`MP4FolderWatcher`) + **Saved Multi-Watch Profiles** persisted in SQLite.
  - *HyperBatch Renamer:* Extended `{width}`, `{height}`, `{duration}` media tokens via cached `ffprobe` + live **Regex Match Indicator** in the preview table.
  - *Text Writer:* **Zen Typewriter Mode** (cursor centering), **Daily Word Goal** tracker, **Tab Diff Compare (`difflib`)**, Sync Scroll, and PBKDF2 Encrypted Note Vault.
  - *Mantra Jaap & MC6:* Sankalp 100% 60fps `QPainter` lotus celebration overlay, optional offline microphone acoustic RMS beat trigger (`detect_acoustic_beat_peak`), 365-day Heatmap, and ambient tanpura/bowl synth.
  - *HyperSheets Grid:* **Color-Scale** conditional formatting (`color_scale`), double-click header column **Auto-Fit**, floating **Inline Chart Overlay**, `=SPARKLINE(...)`, Named Ranges, Pivot Summary & Table Import.
  - *VL1, Loop100, PDFViewer4 & 500i:* **A-B Loop** range markers & saved playlist presets (`VL1` / `Loop100`), **Dual-Page Spread Reading** toggle (`PDFViewer4`), and **4K Collage PNG/JPG/WebP Exporter** (`500i`).

- **Lazy Workspace Factory:** `MainWindow` boots directly into the Hub without loading heavy `gui.tab_*` modules, mounting each of the 11 workspaces on demand and freeing memory/timers cleanly on tab close.
- **44px `StudioTopBar` & 52px SVG `StudioAppDock`:** Open multiple closable workspace tabs across the top bar, pin favorite apps on the animated `52px ↔ 220px` SVG dock (`Ctrl+B`), and jump to any workspace, workbook, preset, or split pair via `Ctrl+K` Command Palette.
- **Split View & Focus Mode (`F11`):** Run any two workspaces side-by-side inside `WorkspaceTabHost` or press `F11` to hide chrome for distraction-free focus.
- **Category-Balanced Universal Drop Hub:** Search, filter by category (`Media`, `Docs`, `Grids`, `Practice`), resume from *Continue Recent*, or drop any local file/folder onto the Universal Drop Zone to open its matching workspace.
- **Cached Async Engine & Debounced SQLite:** `HardwareManager(defer_probe=True)` and `VideoEngine` cache GPU/encoder profiles and `ffprobe` metadata in SQLite alongside a debounced settings writer (`flush_pending_settings` on export/close).

---

## 🚀 Suite Applications (11 Workspaces)

All eleven applications launch from the **Aurora Studio Hub** featuring **StudioTopBar** tabs, **StudioAppDock** favorites, `Ctrl+K` Command Palette, **Split View**, `F11` **Focus Mode**, **Theme Selector & Dark/Light Mode**, **Global DB ▾** backup/restore menu, **☁️ Cloud Backup**, **About & Docs**, and a built-in **Source Code** developer portal:

1. **⚡ HyperVideo Win (Multi-Round Speed & Concat + Auto-Chain)**
   - High-speed recursive video speedup (`0.001x` to `1,000,000,000,000x`), stream-copy joining (`-c copy`), uncapped repeat rounds, and **Per-Job Headless Auto-Chain** (automatically run a saved *HyperBatch Renamer Preset* or drop verified output into *MP4Auto Processor*).
   - Multi-GPU scheduling (`NVIDIA NVENC`, `AMD AMF`, `Intel QSV`, `Apple VideoToolbox`) + all-core CPU (`libx264` / `libx265`) encoding.
   - Audio speed-up chains (`atempo` + `asetrate`), volume boost, **True-Peak Studio Limiter**, and EBU R128 loudness leveling.
   - Real-time telemetry gauges, live `-progress pipe:1` speed/FPS/ETA, process **Pause / Resume** (`NtSuspendProcess` on Windows, `SIGSTOP`/`SIGCONT` on Linux/macOS), disk-space forecasting, and SQLite WAL **Crash Recovery**.

2. **🎬 MP4Auto Processor (Cumulative Prefix MP4 Merger)**
   - Automatically scans local or synced folders (e.g. Google Drive) by filename prefix (`SSH1.mp4`, `SSH2.mp4`, ...).
   - Merges clips across cumulative cycles (`SSH1 + SSH2 -> SSH3.mp4`) and computes the exact speedup factor to match any target duration (`sec`, `MM:SS`, `HH:MM:SS`).
   - Built-in **Folder Retention Policy (`1–1000` latest MP4s)**: e.g., set to `100` so when 101+ files exist, only the latest 100 MP4s are kept and older ones are pruned automatically.

3. **📝 HyperBatch Renamer (Safe Bulk File Renamer)**
   - Fast bulk file/folder renaming with **Sequential (`prefix_0001.ext`)** and **Template** token modes (`{name}`, `{num}`, `{ext}`, `{date}`, `{parent}`), plus live conflict detection.
   - Two-phase atomic rename engine (swap-safe for case changes or swaps like `A <-> B`), persistent **Undo** history across restarts, and CSV mapping export.

4. **✍️ Text Writer (Freeze-Proof Rolling Markdown Notebook)**
   - Clean notebook workspace with full Markdown formatting toolbar (`H1`–`H3`, **Bold**, *Italic*, Strikethrough, Code, Code Blocks, Blockquotes, Bullet/Numbered/Task Lists, Tables, Links, Horizontal Rules, Timestamps), syntax highlighting, `Ctrl+F` Find & Replace, `.md` / `.html` export, and **Split / Write / Preview** views.
   - **Configurable Max Pages (`2` to `100` Pages):** Pick `2, 3, 5, 10, 15, 25, 50, or 100 Pages` (`~6,000–300,000` chars); automatically purges oldest top text without freezing even on massive pastes, with optional background archiving to `.md`.
   - **Random Line & Word Colors:** Switch top **Colors** mode between `Standard Markdown`, `Random Line Colors`, and `Random Word Colors` (plus **Shuffle**) to display each line or word in vibrant random colors across both editor and preview.
   - **Custom Hold-Paste Key Mapping:** Map any keyboard key (`🎯 Map Key` / `Reset`, persisted in SQLite) to act as a dedicated paste shortcut—holding the mapped key continuously pastes clipboard text at full key-repeat speed with throttled live Markdown preview updates.

5. **🕉️ Mantra Jaap (Sacred Jaap & Mala Counter)**
   - Calm offline-first daily jaap counter with deity picture upload, editable mantra text, isolated practice sessions, and unified Digital + Physical Bead mala tracking (`108` jaap per mala).
   - **Dual Keyboard Counting:** Count `+1` with `Space` **plus** any user-mapped custom keyboard key (`🎯 Map Key` / `Reset`, persisted in SQLite), alongside smart Undo, gentle chime feedback, and full Android Capacitor `.json` backup export/import.

6. **📊 HyperSheets Grid (Virtualized 60 FPS Spreadsheet Suite)**
   - Sparse virtualized `QTableView` + `HyperSheetTableModel` engine with shared 4-quadrant **Freeze Panes**, backed by SQLite WAL workbook storage (`spreadsheets` table) with live multi-cell selection preservation, Formula Bar, Find & Replace, Sort, and Filter.
   - Supports formulas (`SUM`, `AVERAGE`, `COUNT`, `MIN`, `MAX`, `IF`, `$`-anchored references), fills, font styles, borders, cell merging, Copy/Cut/Paste, Undo/Redo, and `.xlsx` / `.csv` / `.tsv` / `.json` / `.html` / PDF export.

7. **⚡ Hyper Mantra Counter (MC6 Hyper-Scale Engine)**
   - Arbitrary-exponent scientific notation counter supporting **Hyper-Operations 1–10** (Add, Multiply, Exponentiation, Tetration `↑↑` through Decation `↑↑↑↑↑↑↑↑`).
   - **Turbo (`50K/tick` to `Googol` / `Googolplex`) & Hold Boost (`1×`–`1 Crore×`):** Right-click the `Repeat` button to lock/switch Turbo ↔ Normal Auto-Repeat (`17` wall-clock intervals with restart catch-up), bind a custom keyboard key, upload deity picture, toggle Light/Dark/Sattvic mood, and query daily history offline in SQLite.

8. **📺 MP4 Grid Player (VL1 — 1 to 10,000 Players)**
   - Play local video files (MP4/MOV/MKV transparently cached to open WebM via bundled FFmpeg) or YouTube / Shorts / Embed / Live / Direct URLs with `t=`/`start=` timestamp support across **1 to 10,000** virtualized grid tiles (`48`-tile active viewport pool above 48 players), with Play All, Pause All, Repeat All, Mute All, and per-tile Remove.

9. **📄 PDF Thumbnail Viewer (PDFViewer4)**
   - 100% offline PDF thumbnail grid powered by `PySide6.QtPdf.QPdfDocument` with eager first-5-page priority rendering + lazy viewport scroll queue, bounded LRU cache, size presets (`60px`–`280px`), and click-to-zoom High-Res Inspector.

10. **🖼️ 500x Image Grid (500i)**
    - Instant 60 FPS GPU-cached canvas rendering **500** (up to `2,000`) bordered cover-cropped copies of any uploaded image with responsive column reflow and SQLite history.

11. **🎵 100x Audio Looper (Loop100)**
    - Loads `.mp3`/`.wav`/`.ogg`/`.m4a`/`.aac`/`.flac` into **100** synchronized looping audio players with Master Volume slider, Loop toggle, Play All, Pause All, and 10 batch-of-10 range controls (`Play/Pause 1-10` through `91-100`).

---

## 🛠️ Installation & Setup Guides

### Windows 10 / 11 (x64 & ARM64)
- **Setup Installer (Recommended):** Run `HyperSetTools_Setup.exe` (x64) or `HyperSetTools_WinARM64_Setup.exe` (ARM64) from [Releases](https://github.com/tom123451989/Hyper-Video-Win/releases). Features a custom Windows 11 frameless PySide6 single-pass installer (`--onedir` packaging, Desktop/Start Menu shortcuts with `AppUserModelID`, native Windows Installed Apps uninstaller, bundled FFmpeg/source/docs, and data retention across upgrades).
- **Portable Bundle:** Extract and run `HyperVideoWin.exe` from `HyperSetTools_Win64_Portable.zip` (x64) or `HyperSetTools_WinARM64_Portable.zip` (ARM64).
- **From Source:**
  ```powershell
  setup_environment.bat
  python main.py
  ```

### Ubuntu / Debian / Linux
- **Option A — Native `.deb` Package (Ubuntu / Debian):**
  ```bash
  sudo apt install ./HyperSetTools_6.0.0_linux_amd64.deb
  hypersettools
  ```
- **Option B — One-Command Universal Linux Installer** *(Ubuntu, Debian, Mint, Pop!\_OS, Fedora, Arch, openSUSE)*:
  ```bash
  git clone https://github.com/tom123451989/Hyper-Video-Win.git
  cd Hyper-Video-Win
  chmod +x install_linux.sh
  ./install_linux.sh          # User install (~/.local/share/HyperSetTools)
  # Or system-wide:
  ./install_linux.sh --system
  ```
  Automatically configures Python 3 `venv`, `PySide6`, Qt XCB runtime libraries, `FFmpeg`, menu/desktop icons, bundled source, HTML guide, and prompts to retain or reset `hyper_video.db`.
- **Uninstall (prompts whether to keep/remove user data):**
  ```bash
  ./install_linux.sh --uninstall
  ```

### macOS (Apple Silicon & Intel)
- **Option A — `.dmg` Installer:**
  Open `HyperSetTools_6.0.0_macOS_x86_64.dmg` from [Releases](https://github.com/tom123451989/Hyper-Video-Win/releases) and drag **Hyper Set Tools.app** into **Applications**.
  *(If macOS Gatekeeper prompts on first launch of an unsigned open-source app: Right-click **Hyper Set Tools.app** → **Open**.)*
- **Option B — Double-Click / Terminal Installer (auto-installs Homebrew, Python 3 & FFmpeg):**
  Double-click `install_macos.command` in Finder, or run:
  ```bash
  chmod +x install_macos.command
  ./install_macos.command
  ```
- **Uninstall (prompts whether to keep/remove user data):**
  ```bash
  ./install_macos.command --uninstall
  ```

---

## 💾 User Data Persistence & Global Database Backup

All 11 applications store settings, job history, MP4Auto folder/retention rules, HyperBatch undo logs/templates, Text Writer rolling state & custom paste key, Mantra Jaap & MC6 sessions/shortcuts, HyperSheets workbooks, media probe caches, and viewer states in a single unified SQLite WAL database (`hyper_video.db`), retained automatically across upgrades:

| OS | Default Database Path |
| :--- | :--- |
| **Windows** | `%LOCALAPPDATA%\HyperVideoWin\hyper_video.db` |
| **Ubuntu / Linux** | `~/.local/share/HyperVideoWin/hyper_video.db` |
| **macOS** | `~/Library/Application Support/HyperVideoWin/hyper_video.db` |

### 🗄️ Global Database Export & Import
Use **🗄️ Global DB ▾** on the Welcome Screen (or the **Global Database** controls in **Settings**) at any time to:
- **Export Global Backup (`.db` or `.json`):** Creates a WAL-safe hot SQLite snapshot or portable JSON archive across all 11 apps.
- **Import Global Backup (`.db` or `.json`):** Validates backup integrity, automatically saves a timestamped `.pre_import_*` safety snapshot of your current database, lets you choose **Replace** or **Merge** mode (preserving Mantra Jaap & MC6 daily history), and reloads all 11 workspaces live without restarting.
- **Cloud Backup & Retrieve:** Sync encrypted/authenticated `.db` snapshots with Google Drive, Dropbox, OneDrive, iCloud, or WebDAV right from the Welcome Screen.

---

## 🧪 Testing & Building from Source

```bash
# Hardware & FFmpeg probe check
python main.py --test-hardware

# Run automated test suite (105 tests)
python -m pytest tests/ -v
```

### Build Native Packages Locally
- **Windows:** `python build_release.py` (builds `--onedir` app, Inno silent payload, frameless Setup bootstrapper into `release/HyperSetTools_Setup.exe`, and portable zip).
- **Ubuntu / Debian (`.deb` + `.tar.gz`):** `bash linux/build_deb.sh`
- **macOS (`.app` + `.dmg`):** `bash macos/build_macos.sh`

---

## 📁 Project Structure

```text
Hyper-Video-Win/
├── main.py                      # Application bootloader (Windows / Linux / macOS)
├── requirements.txt             # Python dependencies (PySide6, psutil, openpyxl, Pillow, pytest)
├── HyperVideoWin.spec           # OS-aware PyInstaller build spec
├── installer.iss                # Windows Inno Setup 7 all-in-one installer script
├── setup_environment.bat        # Windows developer setup
├── install_linux.sh             # Universal Linux / Ubuntu installer & uninstaller
├── install_macos.command        # macOS .app + Homebrew/FFmpeg installer & uninstaller
├── core/
│   ├── database.py              # Unified cross-platform SQLite WAL database & Global DB backup/import
│   ├── hardware.py              # NVIDIA / AMD / Intel / Apple VideoToolbox / CPU telemetry
│   ├── audio.py                 # atempo chaining, True-Peak limiter, loudnorm
│   ├── forecaster.py            # Disk-space headroom forecasting
│   ├── ffmpeg_engine.py         # Multi-round pipeline & Windows/POSIX Pause/Resume
│   ├── verifier.py              # FFprobe media verification
│   ├── scheduler.py             # Multi-worker queue & crash recovery
│   ├── process_utils.py         # Silent execution, FFmpeg discovery & OS file/folder opener
│   ├── mp4auto_engine.py        # Cumulative prefix MP4 merger + folder retention
│   ├── renamer_engine.py        # Atomic batch renamer + swap-safe two-phase undo
│   ├── text_writer_engine.py    # Rolling 2–100 page Markdown buffer + async purge archive
│   ├── mantra_jaap_engine.py    # Mantra Jaap sessions, 108-bead mala engine & Android JSON backup
│   ├── spreadsheet_engine.py    # Formula AST evaluator, SQLite workbook engine & .xlsx/CSV/TSV I/O
│   ├── hyper_mantra_engine.py   # MC6 BigNum, Knuth hyper-ops 1–10, Turbo/Boost & auto-repeat engine
│   ├── local_media_server.py    # Loopback HTTP Range media server & cached FFmpeg WebM/Ogg prep
│   ├── vl1_engine.py            # VL1 URL/timestamp parser & virtualized 1..10,000 grid generator
│   ├── pdf_thumbs_engine.py     # Offline QtPdf eager-5/lazy viewport planner & LRU cache
│   ├── image_grid_engine.py     # 500i geometry & cover-crop helpers
│   ├── loop100_engine.py        # 100x audio looper & 10-batch range HTML/state engine
│   └── cloud_backup.py          # Google Drive, Dropbox, OneDrive & WebDAV backup providers
├── gui/
│   ├── main_window.py           # Aurora Studio lazy-loading shell, Split View, Focus Mode & Global DB
│   ├── studio_chrome.py         # StudioTopBar (44px), StudioAppDock (52px SVG), WorkspaceTabHost, ToastOverlay, ActivityDrawer
│   ├── workspace_registry.py    # Static metadata & lazy workspace factory + universal file routing
│   ├── icons.py                 # Theme-tinted SVG vector icon engine (QtSvg + QPainter fallback)
│   ├── theme.py                 # Compiled ThemeTokens QSS engine (4 themes, zero drop-shadow overhead)
│   ├── welcome_screen.py        # Aurora Studio Hub: search, category pills, Continue Recent & Universal Drop Zone
│   ├── web_host.py              # Guarded QtWebEngine viewport & shared compat chrome helpers
│   ├── tab_spreadsheet.py       # Virtualized HyperSheets QTableView + 4-quadrant Freeze Panes
│   ├── tab_hyper_mantra.py      # MC6 Hyper Mantra Counter & Daily Analytics UI
│   ├── tab_vl1_grid.py          # VL1 MP4 Grid Player (1–10K) UI
│   ├── tab_pdf_viewer.py        # PDF Thumbnail Viewer + High-Res Inspector UI
│   ├── tab_image_grid.py        # 500x Image Grid GPU QPainter canvas UI
│   ├── tab_loop100.py           # 100x Audio Looper UI
│   └── ...                      # HyperVideo, MP4Auto, Renamer, Text Writer, Mantra Jaap, About & Cloud Backup
├── installer_app/               # Windows 11 frameless PySide6 Setup bootstrapper & .spec
├── build_release.py             # One-click Windows --onedir + Custom Setup release builder
├── linux/                       # .deb/.tar.gz packager & Linux dev setup
├── macos/                       # .app/.dmg packager & macOS dev setup
├── docs/USER_GUIDE.html         # Complete offline HTML documentation
├── resources/                   # App icons (icon.ico, icon.png)
├── tests/                       # 105 automated unit, E2E, GUI, v4 architecture & cross-platform tests
└── .github/workflows/           # CI builds for Ubuntu, macOS, Windows & GitHub Releases
```

---

## 👤 Developer

Developed by **Chotu TPP** — https://github.com/tom123451989/Hyper-Video-Win

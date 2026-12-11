# Hyper Set Tools v2.4.0

**Cross-Platform Media, File, Markdown, Spiritual & Spreadsheet Suite** — by **Chotu TPP**

Available natively for **Windows 11/10**, **Ubuntu / Debian / Linux**, and **macOS (Apple Silicon & Intel)** with hardware-accelerated FFmpeg encoding, 4 studio GUI themes (**Dark Fluent**, **Light Fluent**, **Liquid Glass**, and **Neumorphism Soft-UI**), bundled source code, offline HTML documentation, Global Database backup/restore, and persistent user data across upgrades and uninstalls.

---

## 📦 Download Installers

Download the latest installers for your operating system from the **[GitHub Releases](https://github.com/tom123451989/Hyper-Video-Win/releases)** page (or automated CI builds on **[GitHub Actions](https://github.com/tom123451989/Hyper-Video-Win/actions)**):

| Operating System | Recommended Installer | Alternative / Portable | What's Included |
| :--- | :--- | :--- | :--- |
| **Windows (10/11)** | `HyperSetTools_Setup.exe` | `HyperVideoWin.exe` | Offline all-in-one installer (Python 3.13, PySide6, Qt6, FFmpeg, FFprobe, shortcuts, docs & source) |
| **Ubuntu / Debian / Linux** | `HyperSetTools_2.4.0_linux_amd64.deb` | `HyperSetTools_2.4.0_linux_amd64.tar.gz` or `./install_linux.sh` | Standalone app, CLI launcher, Desktop/Menu icons, XCB libs, FFmpeg integration, docs & source |
| **macOS (Apple Silicon & Intel)** | `HyperSetTools_2.4.0_macOS_arm64.dmg` | `./install_macos.command` | Drag-and-drop `Hyper Set Tools.app` bundle, VideoToolbox GPU support, docs & source |

---

## 🚀 Suite Applications

All six applications open from a unified **Welcome Screen** featuring quick switching (**Switch App / Home**), **Theme Selector & Dark/Light Mode** toggle, **Global DB ▾** backup/restore menu, **About & Docs**, and a built-in **Source Code** developer portal:

1. **⚡ HyperVideo Win (Multi-Round Speed & Concat)**
   - High-speed recursive video speedup (`0.001x` to `1,000,000,000,000x`), stream-copy joining (`-c copy`), and uncapped repeat rounds using scientific notation math.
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

6. **📊 HyperSheets Grid (Desktop Spreadsheet Suite)**
   - Multi-sheet spreadsheet workspace backed by SQLite WAL workbook storage (`spreadsheets` table) with live multi-cell selection preservation, Formula Bar, Find & Replace, Sort, and Filter.
   - Supports formulas (`SUM`, `AVERAGE`, `COUNT`, `MIN`, `MAX`, `IF`, `$`-anchored references), fills, font styles, borders, cell merging, Copy/Cut/Paste, Undo/Redo, and `.xlsx` / `.csv` / `.tsv` / `.json` / `.html` / PDF export.

---

## 🛠️ Installation & Setup Guides

### Windows 10 / 11
- **Setup Installer (Recommended):** Run `HyperSetTools_Setup.exe` from [Releases](https://github.com/tom123451989/Hyper-Video-Win/releases). Includes all dependencies offline, optional Desktop/Start Menu/Taskbar shortcuts, bundled source (`{app}\source`), and a wizard option to retain or reset existing user data across all 6 apps.
- **Portable Executable:** Run `HyperVideoWin.exe` directly with zero setup.
- **From Source:**
  ```powershell
  setup_environment.bat
  python main.py
  ```

### Ubuntu / Debian / Linux
- **Option A — Native `.deb` Package (Ubuntu / Debian):**
  ```bash
  sudo apt install ./HyperSetTools_2.4.0_linux_amd64.deb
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
  Open `HyperSetTools_2.4.0_macOS_arm64.dmg` from [Releases](https://github.com/tom123451989/Hyper-Video-Win/releases) and drag **Hyper Set Tools.app** into **Applications**.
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

All 6 applications store settings, job history, MP4Auto folder/retention rules, HyperBatch undo logs/templates, Text Writer rolling state & custom paste key, Mantra Jaap mantras/sessions/shortcuts, and HyperSheets workbooks in a single unified SQLite WAL database (`hyper_video.db`), retained automatically across upgrades:

| OS | Default Database Path |
| :--- | :--- |
| **Windows** | `%LOCALAPPDATA%\HyperVideoWin\hyper_video.db` |
| **Ubuntu / Linux** | `~/.local/share/HyperVideoWin/hyper_video.db` |
| **macOS** | `~/Library/Application Support/HyperVideoWin/hyper_video.db` |

### 🗄️ Global Database Export & Import
Use **🗄️ Global DB ▾** on the Welcome Screen (or the **Global Database** controls in **Settings**) at any time to:
- **Export Global Backup (`.db` or `.json`):** Creates a WAL-safe hot SQLite snapshot or portable JSON archive across all 6 apps.
- **Import Global Backup (`.db` or `.json`):** Validates backup integrity, automatically saves a timestamped `.pre_import_*` safety snapshot of your current database, lets you choose **Replace** or **Merge** mode, and reloads all 6 workspaces live without restarting.

---

## 🧪 Testing & Building from Source

```bash
# Hardware & FFmpeg probe check
python main.py --test-hardware

# Run automated test suite (71 tests)
python -m pytest tests/ -v
```

### Build Native Packages Locally
- **Windows:** `python -m PyInstaller HyperVideoWin.spec --noconfirm` and compile `installer.iss` with Inno Setup 7.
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
│   └── spreadsheet_engine.py    # Formula AST evaluator, SQLite workbook engine & .xlsx/CSV/TSV I/O
├── gui/
│   ├── main_window.py           # Welcome switcher, Global DB handlers & 6-app host window
│   ├── welcome_screen.py        # 6-app 3x2 launcher cards, Global DB menu, About/Docs & Source portal
│   ├── about_dialog.py          # App details, quick guide & HTML docs links
│   ├── theme.py                 # 4 themes: Dark Fluent, Light Fluent, Liquid Glass & Neumorphism
│   ├── components.py            # FluentCard, MetricGauge, StatusBadge, BannerAlert
│   ├── tab_queue.py / tab_active.py / tab_hardware.py / tab_history.py / tab_settings.py
│   ├── tab_mp4auto.py           # MP4Auto Processor workspace UI
│   ├── tab_renamer.py           # HyperBatch Renamer workspace UI
│   ├── tab_text_writer.py       # Text Writer notebook + Custom Hold-Paste Key UI
│   ├── tab_mantra_jaap.py       # Mantra Jaap counter + Custom Shortcut Key UI
│   └── tab_spreadsheet.py       # HyperSheets Grid desktop spreadsheet UI
├── linux/                       # .deb/.tar.gz packager & Linux dev setup
├── macos/                       # .app/.dmg packager & macOS dev setup
├── docs/USER_GUIDE.html         # Complete offline HTML documentation
├── resources/                   # App icons (icon.ico, icon.png)
├── tests/                       # 56 automated unit, E2E, GUI & cross-platform tests
└── .github/workflows/           # CI builds for Ubuntu, macOS, Windows & GitHub Releases
```

---

## 👤 Developer

Developed by **Chotu TPP** — https://github.com/tom123451989/Hyper-Video-Win

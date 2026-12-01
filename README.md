# Hyper Video Win — Production Edition

A high-performance Windows 11 desktop application for recursive multi-round video speed-up, concatenation, audio limiting, and multi-GPU acceleration, ported from `Multi_Round_Video_Speed_Up_+_Join.ipynb`.

---

## ✨ Features & Capabilities

- **Welcome Screen & Tri-App Suite (Hyper Set Tools by Chotu TPP)**:
  - **HyperVideo Win**: Recursive multi-round speed-up, stream-copy concatenation, batch queue, SQLite history & crash recovery.
  - **MP4Auto Processor**: Native Windows 11 Fluent UI port of cumulative prefix MP4 merging (`SSH1 + SSH2 -> SSH3`), folder scanning, exact target duration matching (`sec`, `MM:SS`, `HH:MM:SS`), folder retention (`1–1000`), and multi-GPU / multi-core CPU encoding.
  - **HyperBatch Renamer**: Native Windows 11 Fluent UI port of safe bulk file renaming with live preview, conflict detection, custom templates, two-phase swap-safe renaming, persistent undo history, and CSV export.
  - **Switch App / Home**, **About & Docs**, and **Source Code** access directly from the suite.

- **Modern Windows 11 Fluent GUI**:
  - Dark Mode & Light Mode with seamless 1-click live toggle.
  - Mica-inspired palettes, elevated card surfaces, Segoe UI Variable typography, rounded corners, and animated status badges.
  - Smooth sidebar navigation: **Queue & Create Job**, **Active Processing**, **Multi-GPU & Hardware**, **History & Analytics**, and **Settings & Diagnostics**.
  - Drag-and-Drop file picker, output directory chooser, and live effective multiplier calculator.
  - Clean alert management with one-click dismissible cards and history clearing.

- **Uncapped Ranges & Scientific Notation**:
  - Uncapped full repeats, join multiplier, speed factor (up to 1,000,000,000,000x), audio volume boost, and CRF/CQ.
  - Logarithmic calculation avoiding memory and integer string limits for astronomical numbers ($10^{100}$, $10^{1500}+$ copies).

- **Performance & Concatenation Optimization**:
  - Multi-round speedup using FFmpeg hardware acceleration (`h264_nvenc`, `hevc_nvenc`, `h264_amf`, `hevc_amf`, `h264_qsv`, or CPU fallback).
  - High-speed stream-copy join (`-c copy`) reducing concatenation time by over 99% (sub-second joins).
  - Multi-core CPU multithreading (`-threads 0`, `-filter_threads 0`) on audio and video chains.

- **SQLite Job Database & Crash Recovery**:
  - Persistent SQLite engine with Write-Ahead Logging (`WAL`) mode.
  - Full tracking of jobs, sequential rounds, file sizes, and hardware telemetry.
  - **Automatic Pause, Resume, and Crash Recovery**: If interrupted mid-render (e.g. system reboot or app crash), the app detects incomplete jobs on startup and allows seamless 1-click resumption from the exact round checkpoint without re-encoding completed rounds.

- **FFmpeg & FFprobe Integration**:
  - Real-time `-progress pipe:1` parsing for instantaneous speed multiplier, encoder FPS, elapsed time, and ETA calculations.
  - Non-blocking execution with live stdout/stderr log streaming.
  - True process pause/resume on Windows via `NtSuspendProcess` and `NtResumeProcess`.

- **Audio Processing & True-Peak Limiter**:
  - Multi-stage `atempo` cascading and hybrid high-speed resampling (`asetrate` + `aresample`) to handle extreme speedups.
  - Configurable volume boost with **True-Peak Limiter** (`alimiter`) to prevent clipping and distortion.
  - Optional EBU R128 dynamic loudness leveling.

- **Deployment & Distribution**:
  - Standalone portable Windows executable: `HyperVideoWin.exe`.
  - Professional Windows Inno Setup installer: `HyperSetTools_Setup.exe` (**Hyper Set Tools**, by **Chotu TPP**) with Desktop, Start Menu, and Taskbar shortcuts, automatic FFmpeg prerequisite check, automatic clean upgrades, and user database retention choices.

---

## 🚀 Quick Start

### Option A: Install via Windows Setup Installer (Recommended)
Run `HyperVideoWin_Setup.exe` and follow the setup wizard.

### Option B: Portable Executable
Run `HyperVideoWin.exe` directly (no installation or Python required).

### Option C: Run from Source
```powershell
python main.py
```
Or double-click `run_app.bat`.

### Probe Hardware from CLI:
```powershell
python main.py --test-hardware
```

### Running Automated Test Suite (22 Tests):
```powershell
python -m pytest tests -v
```

---

## 🛠️ Building & Packaging

### Rebuild Standalone Executable (PyInstaller):
```powershell
python -m PyInstaller HyperVideoWin.spec --noconfirm
Copy-Item dist\HyperVideoWin.exe .\HyperVideoWin.exe -Force
```

### Rebuild Windows Installer (Inno Setup):
```powershell
& "C:\Program Files\Inno Setup 7\ISCC.exe" installer.iss
Copy-Item installer\HyperVideoWin_Setup_v2.0.0.exe .\HyperVideoWin_Setup.exe -Force
```
Double-click `run_app.bat` or run from PowerShell / Command Prompt:
```powershell
python main.py
```

To probe and list all detected hardware devices from CLI:
```powershell
python main.py --test-hardware
```

### 2. Running Automated Tests
Run the complete test suite (15 unit and integration tests):
```powershell
python -m pytest tests -v
```

---

## 📁 Project Structure

```
Hyper Video Win/
├── core/
│   ├── __init__.py
│   ├── database.py         # SQLite WAL job storage, rounds, telemetry, recovery
│   ├── hardware.py         # NVIDIA / AMD / Intel / CPU detection, NVENC multi-GPU, metrics
│   ├── audio.py            # atempo chaining, True-Peak limiter, loudnorm, volume boost
│   ├── forecaster.py       # Disk space forecasting & drive capacity checking
│   ├── ffmpeg_engine.py    # FFmpeg multi-round pipeline, pipe progress, NtSuspend/Resume
│   ├── verifier.py         # FFprobe stream verification, duration auditing, error analysis
│   └── scheduler.py        # Multi-worker queue, multi-GPU load balancing, crash recovery
├── gui/
│   ├── __init__.py
│   ├── theme.py            # Windows 11 Fluent dark mode QSS stylesheets & palette
│   ├── components.py       # FluentCard, MetricGauge, StatusBadge, BannerAlert widgets
│   ├── tab_queue.py        # New job creator, drag-drop input, parameter sliders, queue table
│   ├── tab_active.py       # Active transcoding monitor, progress bar, live speed/FPS/ETA chips
│   ├── tab_hardware.py     # Real-time hardware telemetry gauges & compute device list
│   ├── tab_history.py      # Per-video & per-round history table, inspector, video launcher
│   ├── tab_settings.py     # Concurrency limit, safety margin, binary paths, DB maintenance
│   └── main_window.py      # Fluent sidebar navigation, recovery banner, telemetry poller
├── tests/
│   ├── test_audio.py
│   ├── test_backend_e2e.py
│   ├── test_forecaster.py
│   ├── test_gui.py
│   ├── test_hardware.py
│   ├── test_recovery.py
│   └── test_verifier.py
├── main.py                 # Application bootloader with High-DPI & Windows App ID setup
├── run_app.bat             # 1-click Windows desktop launcher
└── README.md
```

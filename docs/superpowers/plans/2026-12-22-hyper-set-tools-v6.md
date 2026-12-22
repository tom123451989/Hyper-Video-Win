# Hyper Set Tools v6.0.0 ("HyperNova Studio") Implementation Plan

> **Status:** Approved Option A (Obsidian Prism Frameless Shell + Prism Core 3D Icons + Dynamic Accent Theme Studio + Speed/FTS5/FFmpeg Optimizations + All-App v6 Upgrades).

**Goal:** Deliver **Hyper Set Tools v6.0.0** across four incremental, verified waves without breaking any of the 156 existing tests or cross-platform packaging pipelines.

---

## Wave 1: Visual Identity, Prism Core 3D Icons, Midnight OLED + Dynamic Accents, Frameless Win11 Chrome & Bento Hub
- **`create_icon.py`**:
  - Redesign `create_app_icon()` to render **Prism Core 3D** (`512x512` `icon.png` + `16..256` multi-res `icon.ico`): satin obsidian chassis with dual specular edge lighting, orbital aurora ring, and faceted 3D-shaded interlocked Hyper-Prism (`∞` + `>>`).
  - Upgrade `create_workspace_ico_badges()` with volumetric dual-rim satin gradient squircles + elevated glowing foreground glyphs across all 11 workspaces.
- **`gui/icons.py`**:
  - Add chrome icons (`popout`, `palette`, `minimize`, `maximize`, `restore`, `sparkle`, `globe`) and `render_duotone_pixmap` / `get_duotone_svg_icon` helper.
- **`gui/theme.py` & `gui/components.py`**:
  - Add 5th flagship theme `midnight_oled` (`"🌌 Midnight OLED"`).
  - Add dynamic accent customization (`ACCENT_PRESETS`, `with_accent()`, `compile_app_qss(theme_name, accent_hex)` with compiled QSS memory + temp-file hash cache for faster startup).
- **`gui/studio_chrome.py`, `gui/welcome_screen.py`, `gui/main_window.py`, `gui/tab_settings.py`**:
  - Upgrade `StudioTopBar` into a sleek drag-to-move Frameless Win11 Title/Tab Bar with integrated `Minimize`, `Maximize/Restore`, `Close`, `Pop-Out (↗)`, and Accent Swatch quick selector (respecting `SPACING["studio_topbar_height"]`).
  - Redesign `WelcomeScreen` into **Bento Hero Hub**: dual live Hero cards (*Quick Resume & Activity Pulse* + *Live Hardware & Disk Pulse*) above compact 4-column Bento glass tiles with 1-click Pop-Out + Desktop Pin actions, persistent theme/accent switching (`app_accent_hex` in DB).
  - Verify `test_gui.py`, `test_v4_architecture.py`, `test_v5_architecture.py`, and new Wave 1 tests in `tests/test_v6_architecture.py`.

## Wave 2: Multi-Monitor Pop-Out Windows, Cross-App SQLite FTS5 Search (`Ctrl+Shift+F`), Boot/DB Speedups & FFmpeg Zero-Copy / Fast-Cut
- **Multi-Monitor Pop-Out Windows (`gui/studio_chrome.py`, `gui/main_window.py`)**:
  - Support detaching any workspace tab into a synced standalone `PopoutWorkspaceWindow` and re-docking back into `WorkspaceTabHost` cleanly on window close or Dock button.
- **Unified SQLite FTS5 Global Search (`core/database.py`, `gui/main_window.py`)**:
  - Create additive `global_search_fts` virtual table (fallback-safe `LIKE` index if FTS5 disabled) indexing jobs, presets, spreadsheets, workflows, PDF notes, mantra texts, and unlocked text notes; expose `search_global(query)` + `Ctrl+Shift+F` Omni-Search inside Command Palette.
  - Batch `HyperSheets` saves inside SQLite transactions + capped WAL checkpoint optimization.
- **FFmpeg Accelerations (`core/ffmpeg_engine.py`, `gui/tab_queue.py`)**:
  - Optional `use_hwaccel` zero-copy GPU decode/encode flags (`cuda`, `d3d11va`, `videotoolbox`) + **Lossless Fast-Cut** (`-c copy` when `speed == 1.0`, `crop == none`, trim enabled).

## Wave 3: Per-App v6.0 Upgrades
- **`HyperVideo Win` (`gui/tab_queue.py`)**: Interactive visual trim slider & draggable frame crop overlay + `use_hwaccel` & lossless fast-cut toggles.
- **`MP4Auto` (`core/mp4auto_engine.py`, `gui/tab_mp4auto.py`)**: Multi-Watch saved folder profiles in SQLite.
- **`HyperBatch Renamer` (`core/renamer_engine.py`, `gui/tab_renamer.py`)**: Media metadata tokens (`{width}`, `{height}`, `{duration}`, `{fps}`, `{year}`) + live regex highlight.
- **`Text Writer` (`gui/tab_text_writer.py`)**: Zen Typewriter focus-line mode + Daily Word Goal progress badge + Tab Diff Compare dialog.
- **`Mantra Jaap` & `MC6` (`gui/tab_mantra_jaap.py`, `gui/tab_hyper_mantra.py`)**: Sankalp Milestone celebration animation overlay + optional offline mic acoustic beat detector threshold helper (`core/mantra_jaap_engine.py`, QtAudio optional/headless safe).
- **`HyperSheets` (`core/spreadsheet_engine.py`, `gui/tab_spreadsheet.py`)**: Live floating `QPainter` chart overlay (`bar`/`line`/`pie`) + Color Scale conditional formatting + double-click column Auto-Fit.
- **`VL1`, `Loop100`, `PDFViewer4`, `500i`**: A-B loop range state & playlist presets (`vl1`/`loop100`), Dual-Page Continuous Reader mode (`pdfviewer4`), and 4K Collage Sprite Exporter (`500i`).

## Wave 4: Version Bump `6.0.0`, Documentation, Full Verification & Installer Release
- Bump all version metadata (`6.0.0`), update `gui/about_dialog.py`, `README.md`, `DESIGN.md`, `installer.iss`, `build_release.py`, `linux/build_deb.sh`, `macos/build_macos.sh`, `installer_app/*`, and run full `pytest tests/ -v` + `python build_release.py`.

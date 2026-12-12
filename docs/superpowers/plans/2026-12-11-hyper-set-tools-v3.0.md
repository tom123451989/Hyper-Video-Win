# Hyper Set Tools v3.0.0 — Implementation Plan

> Reference Design Spec: `docs/superpowers/specs/2026-12-11-hyper-set-tools-v3.0-design.md`

---

## Global Constraints
- Preserve all existing v2.4 Fluent design tokens (`gui/theme.py`, `gui/components.py`, `DESIGN.md`) and 4-theme compatibility (`dark`, `light`, `liquid_glass`, `neumorphism`) across all 11 workspaces.
- Zero Firebase code in `mc6`; all persistence runs offline through SQLite `app_settings` (`hyper_video.db`) and participates automatically in Global DB Export/Import & Cloud Backup (`core/database.py`, `core/cloud_backup.py`).
- Handle PyPI `PySide6.QtWebEngineCore` open-codec reality cleanly via `LocalMediaServer` cached FFmpeg `.webm`/`.ogg` transcoding for proprietary local `.mp4`/`.m4a`/`.aac` files, and keep Chromium offscreen/CI tests safe via `gui/web_host.py`.
- Keep all 11 workspaces isolated cleanly; `MainWindow.switch_app()` triggers `on_workspace_activated()` / `on_workspace_deactivated()` lifecycle hooks for `vl1` and `loop100`.
- Package Windows main app in `--onedir` (`dist/HyperVideoWin/`) with PE version info + multi-res `.ico`, wrapped in `installer_app/setup_ui.py` (Frameless Windows 11 Fluent Setup front-end over silent Inno Setup backend `installer.iss`), built end-to-end via `build_release.py` -> `release/HyperSetTools_Setup.exe`.
- Stop after local `.exe`/installer verification and ask user before `git push` or GitHub Release upload.

---

## Task 1: Core Engines & Smart Database Merge
- `core/hyper_mantra_engine.py`: Normalized BigNum `{m, e}`, hyper-ops 1..10 (`↑`..`↑↑↑↑↑↑↑↑`), Turbo (`50K`..`Googol`/`Googolplex`), Boost (`1×`..`1 Crore×`), 17 `autoRepeatState` intervals + `CATCHUP_CAP`, daily history filtering & CSV formatting, canonical `mc6_counter_state` serde & entry rank comparator.
- `core/database.py`: Add `mc6_counter_state` smart merge inside `import_global_database(..., merge_mode="merge")` merging `mantras[]` by `text`, `max(dailyCounts[date])`, highest count/hyper-rank, and `godImageDataUrl`.
- `core/local_media_server.py`: Thread-safe `127.0.0.1:0` HTTP server with opaque UUID tokens, HTTP `Range` byte streaming (`206`), strict path isolation, cached FFmpeg `.webm`/`.ogg` conversion helper.
- `core/vl1_engine.py`: YouTube/Shorts/Direct URL + timestamp (`t=`/`start=`) parser, grid state serde, chunked virtualized HTML5 + YouTube IFrame generator (`<= 48` live concurrent elements, `IntersectionObserver` LRU pool for `49..10,000`).
- `core/loop100_engine.py`: `1..200` (default `100`) audio player state serde + HTML5 generator exposing `playAll`, `pauseAll`, `setLoopAll`, `setVolumeAll`, `playRange(start, end)`, `pauseRange(start, end)`.
- `core/pdf_thumbs_engine.py`: PDF size presets (`60`, `110`, `180`, `280`), viewport batch/priority planner (first 5 pages eager, lazy viewport around scroll), bounded LRU page cache helper, state serde.
- `core/image_grid_engine.py`: Image validation, aspect-fill crop helper, grid wrap dimension math (`30px` default, `500` copies default), state serde.

## Task 2: WebHost Guard & 5 New Fluent Workspaces (`gui/`)
- `gui/web_host.py`: Safe `QWebEngineView` factory + offscreen placeholder fallback.
- `gui/tab_hyper_mantra.py`: Native Fluent `mc6` workspace with Right-Click Lock state machine, 16ms Turbo/Hold loop, scoped Light/Dark/Sattvic mood selector, deity image picker, Daily History & Analytics dialog (search, date filter, CSV export, delete).
- `gui/tab_vl1_grid.py`: Fluent controls + FFmpeg `WorkerTaskRunner` cache prep + `QWebEngineView` grid + Mute-All smart policy + `on_workspace_activated`/`deactivated`.
- `gui/tab_pdf_viewer.py`: Native `PySide6.QtPdf.QPdfDocument` eager-5 + lazy viewport thumbnail grid + High-Res Modal Inspector.
- `gui/tab_image_grid.py`: High-speed `ImageGridCanvas` (`QPainter`) rendering 500 bordered `30×30px` copies cleanly on resize.
- `gui/tab_loop100.py`: Master controls + 10 batch-of-10 Play/Pause pairs (`1-10`..`91-100`) + `QWebEngineView` audio players + `on_workspace_activated`/`deactivated`.

## Task 3: Suite Wiring, Welcome Hub, About/Docs/README & CI (`v3.0.0`)
- `gui/welcome_screen.py`: Responsive 11-app card grid + `v3.0.0` header.
- `gui/main_window.py`: Register `mc6`, `vl1`, `pdfviewer4`, `500i`, `loop100` in `app_stack[7..11]`, `_sync_header_context`, `switch_app` activation hooks, `Ctrl+K` Command Palette, `reload_all_from_db`, `flush_all_workspaces_to_db`, shutdown `LocalMediaServer` on `closeEvent`.
- `gui/tab_settings.py`, `gui/about_dialog.py`, `core/cloud_backup.py`, `docs/USER_GUIDE.html`, `DESIGN.md`, `README.md`, `linux/build_deb.sh`, `macos/build_macos.sh`, `.github/workflows/build_installers.yml`.

## Task 4: Automated Verification Suite (`tests/`)
- `tests/test_hyper_mantra.py`
- `tests/test_v3_media_and_viewers.py`
- Run full `python -m pytest tests/ -v` + offscreen visual screenshot verification.

## Task 5: Windows `--onedir` Packaging, Frameless Custom Installer & `build_release.py`
- `HyperVideoWin.spec`: Windows `--onedir` + PE version metadata + WebEngine/QtPdf hidden imports.
- `installer.iss`: Silent Inno Setup 7 backend packaging `--onedir` `dist\HyperVideoWin\*` with `AppUserModelID`, Windows Installed Apps registration, and `unins000.exe` preserving DB.
- `installer_app/setup_ui.py` & `installer_app/SetupBootstrapper.spec`: Sleek frameless Fluent dark Windows 11 PySide6 installer UI (Hero Welcome + Customize -> Smooth Progress + Byte Telemetry -> Animated Checkmark + Launch App).
- `build_release.py`: One-click builder outputting `dist/HyperVideoWin/`, `release/HyperSetTools_Setup.exe`, and `release/HyperSetTools_Win64_Portable.zip`.

## Task 6: Final Verification & Release Readiness Gate
- Execute full `pytest tests/ -v` (zero failures).
- Execute `python build_release.py` cleanly, test `dist/HyperVideoWin/HyperVideoWin.exe --test-hardware`, inspect installer UI offscreen screenshot, verify `release/HyperSetTools_Setup.exe` & `release/HyperSetTools_Win64_Portable.zip`.
- Present results and **ask user before pushing to GitHub or publishing releases**.

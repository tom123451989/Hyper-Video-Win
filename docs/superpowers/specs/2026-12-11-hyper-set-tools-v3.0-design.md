# Hyper Set Tools v3.0.0 — Design Specification

**Date:** 2026-12-11  
**Target Suite Version:** `3.0.0` (updating all binaries, installers, About dialog, Cloud Backup User-Agent, docs, `DESIGN.md`, and `README.md`)  
**Architecture Decision:** **Approach A — Hybrid Native PySide6 + Targeted Local WebEngine** (Offline SQLite Persistence, Zero Firebase, Windows `--onedir` PyInstaller Build + Hybrid Frameless PySide6 Windows 11 Custom Installer over Silent Inno Setup Backend -> `release/HyperSetTools_Setup.exe`)

---

## 1. Overview & Scope

Expand **Hyper Set Tools** from 6 workspaces into an **11-app Windows 11 Fluent Desktop Suite** accessible from the Welcome Screen, Command Palette (`Ctrl+K`), Settings Startup Target Selector, and each workspace's Collapsible Left Navigation Rail (`← Home / Switch App`):

| App # | Key | Display Name | Origin Repo | Rendering & Engine Strategy | `app_settings` Persistence Key |
|---|---|---|---|---|---|
| 7 | `mc6` | **Hyper Mantra Counter** | `tom123451989/mc6` | Native PySide6 + Arbitrary-Exponent / Hyper-Op Engine | `mc6_counter_state` |
| 8 | `vl1` | **MP4 Grid Player (1–10K)** | `tom123451989/vl1` | Native Fluent Controls + `QWebEngineView` + `LocalMediaServer` (FFmpeg WebM cache for H.264/AAC) + Viewport Pool | `vl1_grid_state` |
| 9 | `pdfviewer4` | **PDF Thumbnail Viewer** | `tom123451989/pdfviewer4` | Native PySide6 + `PySide6.QtPdf.QPdfDocument` (100% Offline Eager-5 + Lazy Viewport Render) | `pdfviewer4_state` |
| 10 | `500i` | **500x Image Grid** | `tom123451989/500i` | Native PySide6 High-Speed `QPainter` Cached `QPixmap` Grid | `imagegrid500_state` |
| 11 | `loop100` | **100x Audio Looper** | `tom123451989/loop100` | Native Fluent Controls + `QWebEngineView` + `LocalMediaServer` (100x Looping Audio + 10x Batch Range Controls) | `loop100_state` |

Uncommitted v2.4 Fluent UI overhaul (`DESIGN.md`, `TopHeaderBar`, `CollapsibleNavRail`, `WorkerTaskRunner`) and Cloud Backup (`core/cloud_backup.py`, `gui/cloud_backup_dialog.py`) roll cleanly into `v3.0.0`.

---

## 2. Shared Infrastructure, Persistence & Packaging

### 2.1 SQLite Persistence & Global Backup Merge (`core/database.py`)
- All 5 new workspaces persist JSON state inside `app_settings` via `JobDatabase.set_setting()` / `get_setting()`.
- `app_settings` is already part of `GLOBAL_BACKUP_TABLES` and `_JSON_EXPORT_TABLES`, so Global DB `.db`/`.json` Export/Import and Google Drive/Dropbox Cloud Backup include all 11 apps seamlessly.
- **`mc6_counter_state` Smart Merge (`merge_mode="merge"`)**:
  - Merge `mantras` array keyed by non-empty `text`:
    - Merge `dailyCounts` dicts (`YYYY-MM-DD -> float/int`) taking `max(existing_day_val, incoming_day_val)` per date string.
    - Keep the mantra entry with higher rank via deterministic tuple comparator:
      - Hyper entries (`hyperState` present) rank `(1, int(op), sci_rank(iter), str(base))` above flat numeric entries `(0, 0, sci_rank(count), "")`, where `sci_rank(x)` compares finite floats or `(log_exponent, mantissa_sign)` cleanly so huge/googolplex values never overflow float64.
  - Union non-empty `godImageDataUrl` and restore scalar preferences only when unset locally.
- Every new workspace exposes `reload_from_db()` and `flush_to_db()`, hooked into `MainWindow.reload_all_from_db()` and `MainWindow.flush_all_workspaces_to_db()`.
- **Lazy Activation & Pause-on-Leave Lifecycle (`MainWindow.switch_app`)**:
  - `vl1` and `loop100` expose `on_workspace_activated()` and `on_workspace_deactivated()`.
  - `reload_from_db()` at startup or after Global DB Import only restores persisted settings/UI fields (and skips auto-playing restored sessions silently in the background).
  - `QWebEngineView` first loads/hydrates when `on_workspace_activated()` fires on entering the workspace (restored sessions load the grid in a **ready paused state** — suppressing `<audio autoplay>` on restored sessions until user clicks `Play All`/`Play X-Y`, and showing a 1-click `Reload Media` prompt if an old local `.mp4` WebM cache expired in `%TEMP%` rather than auto-transcoding silently on tab switch). Leaving (`on_workspace_deactivated()`) calls `pauseAll()` so 100 looping audio players or 48 video decoders never keep running invisibly in the background.

### 2.2 Local Loopback Media Server & Codec Compatibility (`core/local_media_server.py`)
PyPI `PySide6` (`6.12.0`) ships `QtWebEngineCore` built without proprietary H.264/AAC decoders, while Chromium natively decodes **VP8/VP9/AV1 Video (`.webm`)** and **MP3/WAV/Ogg-Vorbis/Opus Audio (`.mp3`, `.wav`, `.ogg`, `.opus`)** as well as YouTube IFrame embeds over an HTTP origin.
- **Loopback HTTP Server**: Single `ThreadingHTTPServer` bound strictly to `127.0.0.1` (`port=0`, OS-assigned ephemeral port) on a daemon thread:
  - Serves HTML templates over `http://127.0.0.1:<port>/vl1/<token>.html` and `/loop100/<token>.html` (valid HTTP origin prevents YouTube Error `150`/`153`).
  - Serves whitelisted local media files behind opaque UUID tokens (`/media/<token>`) supporting HTTP `Range: bytes=...` (`206 Partial Content` + `Accept-Ranges: bytes`).
  - Arbitrary filesystem reads outside registered tokens return `403`.
- **Transparent Cached FFmpeg Transcode for Proprietary Local Codecs**:
  - When a user picks a local file for `vl1` or `loop100`:
    - Direct passthrough for open WebEngine formats: `.webm`, `.mp3`, `.wav`, `.ogg`, `.opus`.
    - For `.mp4`, `.mov`, `.m4v`, `.mkv`, `.avi` (`vl1`) or `.m4a`, `.aac`, `.flac` (`loop100`): run a fast probe via `ffprobe` (`find_ffmpeg_binary()` sibling) or extension check; if codec is not natively WebEngine-playable (`h264`, `hevc`, `aac`, `alac`, `flac`), transcode **once** asynchronously via `WorkerTaskRunner` + bundled `ffmpeg` to a deterministic temp cache file `<tempdir>/HyperSetTools/webcache/<sha256_path_mtime_size>.webm` (`libvpx -deadline realtime -cpu-used 8 -crf 24 -b:v 0 -c:a libopus`) or `.ogg` (`-c:a libopus` / `libvorbis`)!
    - Shows non-blocking progress in the workspace banner while preparing the 1 cached stream; subsequent launches / all 1–10,000 tiles reuse that cached file instantaneously.
    - If `ffmpeg` is missing on a host, falls back cleanly to raw file passthrough with a clear info banner.

### 2.3 Guarded `QWebEngineView` Helper (`gui/web_host.py`)
- Configures `QWebEngineSettings`: `PlaybackRequiresUserGesture = False`, `JavascriptEnabled = True`, `LocalContentCanAccessRemoteUrls = True`.
- If `QT_QPA_PLATFORM == "offscreen"` or QtWebEngine import fails in minimal test environments, returns a lightweight safe placeholder `QWidget` so headless test suites execute without Chromium subprocess crashes while all Python engines + HTTP server endpoints are unit-tested directly.

### 2.4 `--onedir` App Packaging, Hybrid Custom Windows 11 Installer & `build_release.py`
- **Windows App Packaging (`HyperVideoWin.spec` `--onedir`)**:
  - Switch `win32` PyInstaller build in `HyperVideoWin.spec` to **`--onedir` (`COLLECT(...)` -> `dist/HyperVideoWin/HyperVideoWin.exe` + `_internal/`)** for fast instant startup (no multi-second `%TEMP%` extraction of Chromium/WebEngine) and reliable Windows 11 taskbar icon grouping (`APP_ID = "HyperVideoWin.Production.Windows11.App"`).
  - Generate `build/file_version_info.txt` (PE Version Resource `3.0.0.0`, Company `Chotu TPP`, Product `Hyper Set Tools`, OriginalFilename `HyperVideoWin.exe`) and verify/generate multi-resolution `resources/icon.ico` (`16, 24, 32, 48, 64, 128, 256`) + `resources/icon.png` (`512x512`).
  - Keep Linux `--onefile` (`dist/HyperSetTools`) for `.deb` & `.tar.gz`, and macOS `.app` bundle (`Hyper Set Tools.app`) for `.dmg`.
  - Add hidden imports: `PySide6.QtPdf`, `PySide6.QtPdfWidgets`, `PySide6.QtWebEngineWidgets`, `PySide6.QtWebEngineCore`, `PySide6.QtNetwork`, plus all new `core.*` and `gui.*` modules.
- **Hybrid Premium Windows 11 Custom Installer (`installer_app/setup_ui.py` + `installer.iss`)**:
  - **Backend Payload (`installer.iss`)**: Inno Setup 7 compiles `--onedir` `dist\HyperVideoWin\*`, `vendor\ffmpeg\*`, `docs\*`, `resources\*`, `source\*` into `build/HyperSetTools_InnoPayload.exe` (`Compression=lzma2/fast` for responsive extraction, `AppUserModelID: "HyperVideoWin.Production.Windows11.App"` on Desktop/Start Menu icons, `Installed Apps` registry with `UninstallDisplayIcon`, `unins000.exe` preserving `hyper_video.db` on uninstall).
  - **Frameless PySide6 Front-End (`installer_app/setup_ui.py`)**: Compiled as single-file bootstrapper `release/HyperSetTools_Setup.exe` embedding `HyperSetTools_InnoPayload.exe` + icons:
    - Sleek frameless window (`FramelessWindowHint` + `WA_TranslucentBackground`, rounded dark Fluent surface `#0F1420`, subtle drop shadow, draggable custom title bar with Minimize & Close buttons).
    - **Step 1 (Hero Welcome)**: App Icon, Name (`Hyper Set Tools`), Version (`v3.0.0`), primary **Install** CTA button, expandable **Customize** drawer (Install Directory picker defaulting to `%LOCALAPPDATA%\Programs\Hyper Set Tools`, toggles for Desktop Shortcut, Start Menu Shortcut, Add to User PATH).
    - **Step 2 (Animated Progress)**: Smooth `QProgressBar`, real-time percentage readout (tracking target directory byte growth against known installed footprint), and stage labels (`"Preparing installer..."`, `"Extracting files..."`, `"Configuring shortcuts & AppUserModelID..."`, `"Finalizing Windows registration..."`).
    - **Step 3 (Completion)**: Animated `QPainter` checkmark badge, completion status, and **Launch App** primary CTA button.
- **One-Click Build Automation (`build_release.py`)**:
  - Single script (`python build_release.py`) that:
    1. Verifies/generates brand icons (`create_icon.py`) & PE version info (`build/file_version_info.txt`),
    2. Builds `--onedir` app via PyInstaller (`dist/HyperVideoWin/`),
    3. Compiles silent Inno Setup payload via `ISCC.exe` (`build/HyperSetTools_InnoPayload.exe`),
    4. Builds frameless PySide6 Setup bootstrapper into `release/HyperSetTools_Setup.exe` (and packages `release/HyperSetTools_Win64_Portable.zip`), reporting exact verified outputs & byte sizes.

---

## 3. Exact Workspace Specifications

### 3.1 App #7: Hyper Mantra Counter (`mc6`)
**Files:** `core/hyper_mantra_engine.py`, `gui/tab_hyper_mantra.py`

#### Exact BigNum & Hyper-Operation Engine (`core/hyper_mantra_engine.py`)
Represent numbers internally as normalized scientific objects `{"m": int, "e": int | float}` (`MAX_SAFE_EXP = 9007199254740991`, `MAX_ABSORB_EXP = 100000`, `CATCHUP_CAP = 1000000`). JSON serialization uses `"m"` coerced to display/storage numeric or string forms (and for `e > MAX_SAFE_EXP` like `googolplex = {"m": 1, "e": 1e100}`, `e` stays Python `float` `1e+100`, serialized natively as JSON number/exponent while `activeCount`/`mantras[].count` stores formatted `"1 × 10^10^100"` or finite number string):
- **`big_normalize(x)`**: if `m == 0`, return `{"m": 0, "e": 0}`. While `abs(e) <= MAX_SAFE_EXP` and `m % 10 == 0`, divide `m //= 10` and `e += 1`.
- **`big_from_string(s)`**: strips spaces, replaces `^` with `e`, parses regex `^([+-]?)(\d+\.?\d*|\.\d+)(?:[eE]([+-]?\d+))?$`, aligns decimal point into integer mantissa + adjusted exponent, normalizes; also parses `"m × 10^10^N"` storage strings back cleanly.
- **`big_add(a, b)`**: aligns exponents using `e = min(a.e, b.e)`. If `a.e - e > 30` returns `a` (significant-digit cutoff matching `mc6`); similarly for `b.e - e > 30`. Otherwise sums aligned integer mantissas and normalizes.
- **`big_mul(a, b)`**: handles standard multiplication (`m = a.m * b.m`, `e = a.e + b.e`), and when `abs(e) > MAX_SAFE_EXP` absorbs smaller operand exponents `< MAX_ABSORB_EXP` cleanly just like `mc6`.
- **`big_pow(base, exp_int)`**: binary exponentiation capped at `exp_int <= 100000` matching `mc6`.
- **`parse_number_expression(raw)` & `parse_repetition_value(raw)`**: parses scalar strings (`1`, `1e5`) and single `base^exp` expressions (integer `0 <= exp <= 100000`); enforces minimum repetition value `>= 1`.
- **`big_to_display(a)`**:
  - When `abs(exp) > MAX_SAFE_EXP`: formats `<mantDisplay> × 10^[-]<expDisplay>` where `expDisplay` prints `10^<round(log10)>` for exact powers of 10 or `Math.abs(exp)` 2-decimal exponential.
  - Otherwise calculates `sciExp = digits - 1 + exp` and `flatLen`: if `-5 <= sciExp < 15` and `flatLen <= 13`, renders exact fixed/decimal digits; else if `abs(sciExp) < 1e6`, renders `<mantDisplay>e[+]<sciExp>`; else renders `<mantDisplay>×10^[-]<power10 or .2e>`.
- **Daily History Accounting (`dailyCounts`)**:
  - Single press / non-Turbo hold (`repeatMantra`): `dailyAmount = parsed_num if math.isfinite(parsed_num) else 1`, clamped at `min(amount, 1e15)`.
  - Turbo burst completion (`stopTurbo`): credits `min(turboFrames * min(turboBatch, 1e10), 1e15)` to today's `dailyCounts` once on burst stop (never per 16ms frame).
  - Wall-clock catch-up (`autoRepeatState` across switch/restart): reconciles `count` / `hyperState` directly without retroactive `dailyCounts` inflation. Never overflows float64.
- **Operations (`1..10`)**:
  - `op == 1` (**Standard Add**): `hyper_state = None`; `count = big_add(count, reps)`
  - `op == 2` (**Multiply ×**): `hyper_state = None`; `count = big_mul(count, reps)`
  - `op in 3..10` (**Symbolic Hyper-Operations**: `3` Exponentiation `^`, `4` Tetration `↑↑`, `5` Pentation `↑↑↑`, `6` Hexation `↑↑↑↑`, `7` Heptation `↑↑↑↑↑`, `8` Octation `↑↑↑↑↑↑`, `9` Nonation `↑↑↑↑↑↑↑`, `10` Decation `↑↑↑↑↑↑↑↑`):
    - Stores `hyper_state = {"base": raw, "op": op, "iter": iter_val}` in memory (`int` while `< 1e15`, upgrading automatically to `{"m": int, "e": int | float}` via `iter_add()`), and **canonically** serializes `iter` in SQLite JSON using `{"type": "num", "val": int}` or `{"type": "sci", "m": str(int), "e": int | float}` (never raw huge ints in JSON!).
    - Each normal press sets/increments `hyper_state.iter = iter_add(hyper_state.iter, 1)` (resets `iter = 1` if `base` or `op` changes) and zeroes `count`.
    - `format_hyper(state)`: `"<base> ^ <iter>"` for `op == 3`, else `"<base> " + ("↑" * (op - 2)) + " <iter>"`.
- **Perceived Count Display (`customNumberValue`)**: Visual-only suffix: `"Counts Done: " + baseDisplay + (" × " + customNumber if customNumber else "")`. Does **not** mutate numeric `count` or `dailyCounts`.
- **Turbo & Boost State Machine**:
  - **Turbo Speeds (`turboSpeedValue`)**: `"50000"`, `"500000"`, `"5000000"`, `"50000000"`, `"1000000000"` (default `Insane 1B/tick`), `"1000000000000"`, `"googol"` (`{"m": 1, "e": 100}`), `"googolplex"` (`{"m": 1, "e": 1e100}`).
  - **Boost Factors (`turboBoostValue`, active while holding trigger/mouse OR Right-Click Locked)**: `1`, `5`, `10` (default), `100`, `1000`, `10000`, `100000`, `10000000`.
  - **Turbo Tick Cadence & Hold State Machine (exact `mc6` parity)**:
    - Turbo drives a `16ms` (~60 Hz) math & display loop (`turboMathTimer` + display sync).
    - **Left-Mouse Hold on Repeat Button OR holding `Enter` / `customKey`** (outside text inputs):
      - When `turboEnabled == False`: triggers `repeatMantra()` immediately on press and repeats on hold (`16ms` repeat timer) until release.
      - When `turboEnabled == True` and Turbo is idle: starts Turbo (`keyStartedTurbo = True`) on press and stops Turbo on release.
      - When `turboEnabled == True` and Turbo is already locked active (`Start Auto Repeat` or Right-Click Lock): holding activates `boost_active = True` (`turboBoostFactor`) while held and deactivates Boost on release.
    - **`Start Auto Repeat` / `Stop Auto Repeat` button**: starts wall-clock Normal Auto-Repeat (`intervalMs`) when `turboEnabled == False`, or locks Continuous Turbo (`autoRepeatUsingTurbo = True`) when `turboEnabled == True`.
    - Per Turbo math tick (and per boost multiplier when `boost_active == True`):
      - If `op >= 3`: increments `hyper_state.iter` by `batch_sci * (boost_factor if boost_active else 1)`.
      - If `op == 2`: multiplies `count` by `big_pow(reps, min(100 * (boost_factor if boost_active else 1), 100000))`.
      - If `op == 1`: adds `big_mul(reps, batch_sci * (boost_factor if boost_active else 1))`.
  - **Exact 17 Normal Auto-Repeat Intervals (`intervalMs`) & Wall-Clock Catch-Up**:
    - Exact `mc6` list: `["1000", "500", "100", "50", "25", "13", "6", "3", "1", "0.5", "0.25", "0.125", "0.0625", "0.03125", "0.015625", "0.0078125", "0.00390625"]`.
    - Persists `autoRepeatState` (`startedAt`, `intervalMs`, `op`, `raw`, `applied`) across **workspace switches AND app restarts**. When `mc6` reloads/initializes with active `autoRepeatState`, computes `(now_ms - startedAt) // intervalMs - applied` (capped at `CATCHUP_CAP = 1,000,000`) and applies missed normal-mode ticks immediately with a catch-up notice banner (`op == 2` caps `exp = min(n, 100000)`, `op == 1` adds `big_mul(reps, n)`, `op >= 3` adds `n` to `hyper_state.iter`).
    - Right-Click on Repeat button runs exact 3-way toggle: Normal Running -> Switch to Locked Turbo+Boost; Locked Turbo Running -> Switch to Normal Auto-Repeat; Idle -> Start Locked Turbo+Boost.
- **Exact `mc6_counter_state` Schema**:
  ```json
  {
    "version": 1,
    "activeMantra": "Om",
    "activeCount": "0",
    "hyperState": {"base": "1", "op": 4, "iter": {"type": "num", "val": 12}},
    "mantras": [
      {
        "text": "Om",
        "count": "125000",
        "hyperState": {"base": "1", "op": 4, "iter": {"type": "num", "val": 12}},
        "dailyCounts": {"2026-12-11": 500},
        "godImageDataUrl": ""
      }
    ],
    "customNumberValue": "",
    "perPressValue": "1",
    "operationValue": "1",
    "intervalMs": "1000",
    "turboSpeedValue": "1000000000",
    "turboBoostValue": "10",
    "turboEnabled": false,
    "customKey": "",
    "localTheme": "follow_suite",
    "autoRepeatState": null
  }
  ```

#### UI Highlights (`gui/tab_hyper_mantra.py`)
- Native Fluent layout with scoped workspace color mood (`Follow Suite` uses active suite theme; `Light`: bg `#fdfaf6`, fg `#333333`, accent `#ff9800`; `Dark`: bg `#1e1e1e`, fg `#eeeeee`, accent `#90caf9`; `Sattvic`: bg `#fff7e6`, fg `#5c3c00`, accent `#fbc02d` — applied only inside `tab_hyper_mantra`, never overriding global suite shell chrome).
- In-app **Daily History & Analytics Dialog** replacing `mc6`'s missing `history.html`: searchable by mantra substring, filterable by `From`/`To` dates, sortable totals, CSV export, and safe Delete Mantra action. (Backup portability is handled cleanly via Global DB `.db`/`.json` Export/Import and Cloud Backup — no separate standalone `mc6` JSON file dialog needed.)

---

### 3.2 App #8: MP4 Grid Player (1–10K) (`vl1`)
**Files:** `core/vl1_engine.py`, `gui/tab_vl1_grid.py`

- **URL Parser & Remote URL Handling**: Port of `vl1` URL extraction supporting `youtu.be/`, `youtube.com/watch?v=`, `/shorts/`, `/embed/`, `/live/`, `/v/`, plus `t=` (`XhYmZs` or integer seconds) & `start=`; accepts direct `http://`/`https://` video URLs passed straight into Chromium `<video src="...">` **without** proxying/downloading remote streams (if an external URL uses H.264/AAC and Chromium raises `MEDIA_ERR_SRC_NOT_SUPPORTED` / `MEDIA_ERR_DECODE`, displays a clear non-blocking banner recommending downloading/opening as a local file for automatic WebM caching). Validates local video paths via `LocalMediaServer`.
- **Virtualized High-Count Grid (1–10,000 Players)**:
  - For `1 <= N <= 48`: All `N` `<video>` or YouTube `<iframe>` elements are mounted live simultaneously and obey `Play All` / `Pause All` / `Repeat All` (`loop`) concurrently.
  - For `49 <= N <= 10,000`: Creates all `N` numbered tile cards (`#1 .. #N` with individual `Remove` buttons) via chunked `requestAnimationFrame` DOM insertion (`100` tiles per tick), paired with an **`IntersectionObserver` + LRU active-decoder window (max `48` live media elements hydrated at a time)** so scrolling anywhere across 10,000 players hydrates smoothly on demand without crashing Chromium OOM while syncing global `isPlayingAll` / `repeatAll` state!
- **Playback Control & Audio Mute Policy**: Sticky toolbar provides `Play All`, `Pause All`, `Repeat All` toggleable pill, `Mute All` toggle (`muted_all` defaults to `false` for `1..4` players so audio plays as expected, and automatically defaults to `true` when generating `player_count > 4` to avoid 48-way audio clipping unless manually toggled back on), `Clear Grid`, and active tile count badge.
- **Persistence (`vl1_grid_state`)**: `{"source_type": "none|local|url", "source_value": "", "player_count": 4, "repeat_all": false, "muted_all": false, "recent_sources": []}`.

---

### 3.3 App #9: PDF Thumbnail Viewer (`pdfviewer4`)
**Files:** `core/pdf_thumbs_engine.py`, `gui/tab_pdf_viewer.py`

- Uses `PySide6.QtPdf.QPdfDocument` 100% offline.
- Computes page aspect-ratio scaled sizes for selected thumbnail preset (`60px` Ultra-Compact matching `pdfviewer4`, `110px` Compact, `180px` Medium, `280px` Large).
- Renders **pages 1–5 eagerly** immediately upon opening, then schedules remaining visible pages + `±150px` viewport margin dynamically on scroll via a background render queue (`QTimer`/thread-safe request pump) with bounded LRU pixmap cache (`250` pages max).
- Clicking any thumbnail opens a Crisp High-Res Inspector `QDialog` (`2x` scale).
- **Persistence (`pdfviewer4_state`)**: `{"last_pdf_path": "", "thumb_width": 110, "recent_pdfs": []}`.

---

### 3.4 App #10: 500x Image Grid (`500i`)
**Files:** `core/image_grid_engine.py`, `gui/tab_image_grid.py`

- Loads single image (`png, jpg, jpeg, gif, bmp, webp, ico`), pre-computes **one** shared center-cropped `object-fit: cover` `QPixmap` (default `30×30px` matching `500i`, adjustable `24px–128px`).
- Renders all `500` bordered copies (configurable `1–2000`, default `500`) inside a custom `ImageGridCanvas` (`QWidget.paintEvent` inside `QScrollArea`) that dynamically wraps columns on resize and draws all 500 copies in `< 2ms`.
- **Persistence (`imagegrid500_state`)**: `{"last_image_path": "", "copy_count": 500, "tile_size": 30, "show_border": true, "recent_images": []}`.

---

### 3.5 App #11: 100x Audio Looper (`loop100`)
**Files:** `core/loop100_engine.py`, `gui/tab_loop100.py`

- Serves theme-aware HTML5 `<audio controls loop autoplay>` grid (`100` players default, configurable `1–200`) via `LocalMediaServer` (reusing single cached `.mp3`/`.wav`/`.ogg` buffer or auto-transcoded cache for `.m4a`/`.aac`).
- Exposes exact sticky master + 10 batch controls matching `loop100`:
  - `Play All`, `Pause All`, `Loop Enabled` toggle, `Master Volume` slider (`0–100%`)
  - 10 Batch-of-10 pairs: `Play 1-10`/`Pause 1-10`, `Play 11-20`/`Pause 11-20`, ..., `Play 91-100`/`Pause 91-100`.
- **Persistence (`loop100_state`)**: `{"last_audio_path": "", "player_count": 100, "volume_pct": 100, "loop_enabled": true, "recent_audio_files": []}`.

---

## 4. Welcome Screen, Navigation, CI & Documentation

- **Welcome Screen (`gui/welcome_screen.py`)**: Displays all 11 workspace cards inside responsive multi-column `cards_scroll`, organized clearly with badges, feature bullets, and launch CTAs across all 4 suite themes (`dark`, `light`, `liquid_glass`, `neumorphism`).
- **Navigation (`gui/main_window.py`, `gui/tab_settings.py`)**: Keep each workspace's existing per-workspace `CollapsibleNavRail` pattern intact (no cross-app refactor across the 6 existing workspaces — each workspace includes `"← Home / Switch App"` returning to Welcome Screen plus local section controls). Register `mc6`, `vl1`, `pdfviewer4`, `500i`, `loop100` as `app_stack[7..11]`, `_sync_header_context()`, `build_command_palette()` (`Ctrl+K`), `STARTUP_CHOICES`, and DB lifecycle methods.
- **Version & Docs (`3.0.0`)**: Updates `gui/about_dialog.py`, `gui/tab_settings.py`, `core/cloud_backup.py`, `installer.iss`, `HyperVideoWin.spec`, `linux/build_deb.sh`, `macos/build_macos.sh`, `docs/USER_GUIDE.html`, `DESIGN.md`, and `README.md`.
- **CI Workflow (`.github/workflows/build_installers.yml`)**: Adds Linux `QtWebEngine` runtime `apt-get` packages (`libnss3`, `libnspr4`, `libatk1.0-0`, `libatk-bridge2.0-0`, `libdrm2`, `libxcomposite1`, `libxdamage1`, `libxfixes3`, `libxrandr2`, `libgbm1`, `libasound2t64 || libasound2`) and `QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox` during offscreen CI pytest runs.
- **Pre-Release Approval Gate**: Run full `pytest`, visual verification, execute `python build_release.py` to generate `--onedir` `dist/HyperVideoWin/` + `release/HyperSetTools_Setup.exe` + `release/HyperSetTools_Win64_Portable.zip` (and keep `.github/workflows/build_installers.yml` aligned with `release/HyperSetTools_*` release assets), and ask the user explicitly before pushing to GitHub or releasing cross-platform installers.

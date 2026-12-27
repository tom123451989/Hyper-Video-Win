"""100x Audio Looper Workspace View (loop100 desktop port).

Displays 100 (configurable 1..200) looping audio players inside HostedWebViewport
powered by LocalMediaServer + cached Ogg transcoding for non-native formats, with
Master Play/Pause/Loop/Volume and all 10x Batch Range Play/Pause (1-10..91-100).
Restored sessions load ready & paused until activated/played and pause automatically
when switching away from this workspace.
"""

from __future__ import annotations

import json
import os
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.local_media_server import (
    LocalMediaServer,
    ensure_webengine_playable_file,
    get_cached_transcode_path,
    needs_webengine_transcode,
)
from core.loop100_engine import (
    BATCH_RANGES,
    DEFAULT_AUDIO_COUNT,
    MAX_AUDIO_COUNT,
    Loop100Engine,
    Loop100Scene,
    build_loop100_html,
    compute_effective_gain,
    delete_loop100_scene,
    load_loop100_scenes,
    save_loop100_scene,
)
from core.native_media_backend import NativeAudioGridPanel, NativeAudioPool
from gui.components import FluentCard, WorkerTaskRunner
from gui.theme import is_dark_theme
from gui.web_host import (
    HostedWebViewport,
    create_compat_chrome_proxies,
    is_webengine_supported,
    sync_compat_theme_widgets,
)

SETTINGS_KEY = "loop100_state"


class Loop100Workspace(QWidget):
    """App #11: 100x Audio Looper (loop100)."""

    switch_app_requested = Signal(str)
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()
    global_db_requested = Signal()

    def __init__(
        self,
        db: JobDatabase,
        media_server: LocalMediaServer,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.media_server = media_server
        self.engine = Loop100Engine()
        self.native_pool = NativeAudioPool(count=self.engine.player_count, parent=self)
        self._dark = True
        self._activated = False
        self._dirty_audio = False
        self._transcoding = False
        self._disposed = False
        self._runner = WorkerTaskRunner(self)
        self._fade_factor: float = 1.0
        self._fade_target: float = 1.0
        self._fade_step: float = 0.08
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(40)
        self._fade_timer.timeout.connect(self._on_fade_tick)
        self._scenes: list = []

        self._build_ui()
        self.reload_from_db()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            parent=self,
            on_home=lambda: self.switch_app_requested.emit("welcome"),
            on_theme_selected=self.theme_selected.emit,
            on_theme_toggle=self.theme_toggle_requested.emit,
        )

        hdr_eye = QLabel("LOOP100 SYNCHRONIZED AUDIO PLAYERS  •  SQLITE PERSISTENT")
        hdr_eye.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: #60CDFF;")
        hdr_title = QLabel("100x Audio Looper")
        hdr_title.setStyleSheet("font-size: 22px; font-weight: 800;")
        lay.addWidget(hdr_eye)
        lay.addWidget(hdr_title)

        # Master Control Card
        ctrl = FluentCard()
        cl = ctrl._layout

        r1 = QHBoxLayout()
        btn_open = QPushButton("Browse Audio (.mp3 / .wav / .ogg / .m4a)...")
        btn_open.setObjectName("PrimaryBtn")
        btn_open.clicked.connect(self._on_browse_audio)
        r1.addWidget(btn_open)

        r1.addWidget(QLabel("Recent:"))
        self.combo_recent = QComboBox()
        self.combo_recent.setMinimumWidth(180)
        self.combo_recent.currentIndexChanged.connect(self._on_pick_recent)
        r1.addWidget(self.combo_recent, 1)

        r1.addWidget(QLabel("Players:"))
        self.spin_count = QSpinBox()
        self.spin_count.setRange(1, MAX_AUDIO_COUNT)
        self.spin_count.setValue(DEFAULT_AUDIO_COUNT)
        self.spin_count.valueChanged.connect(self._on_count_changed)
        r1.addWidget(self.spin_count)
        cl.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Master Volume:"))
        self.slider_vol = QSlider(Qt.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setValue(100)
        self.slider_vol.setMaximumWidth(150)
        self.slider_vol.valueChanged.connect(self._on_volume_changed)
        r2.addWidget(self.slider_vol)
        self.lbl_vol = QLabel("100%")
        r2.addWidget(self.lbl_vol)

        self.chk_native_audio = QCheckBox("Use Native Qt Audio")
        self.chk_native_audio.setToolTip(
            "Use PySide6.QtMultimedia instead of Chromium WebEngine (auto-enabled on Windows ARM64/offscreen)."
        )
        if not is_webengine_supported():
            self.chk_native_audio.setChecked(True)
            self.chk_native_audio.setEnabled(False)
        self.chk_native_audio.toggled.connect(self._on_native_audio_toggled)
        r2.addWidget(self.chk_native_audio)

        r2.addStretch()

        self.btn_loop = QPushButton("🔁 Loop: ON")
        self.btn_loop.setCheckable(True)
        self.btn_loop.setChecked(True)
        self.btn_loop.toggled.connect(self._on_loop_toggled)
        r2.addWidget(self.btn_loop)

        self.btn_play_all = QPushButton("▶ Play All")
        self.btn_play_all.setObjectName("PrimaryBtn")
        self.btn_play_all.clicked.connect(self.play_all)
        r2.addWidget(self.btn_play_all)

        self.btn_pause_all = QPushButton("⏸ Pause All")
        self.btn_pause_all.clicked.connect(self.pause_all)
        r2.addWidget(self.btn_pause_all)
        cl.addLayout(r2)

        # A-B Loop Range Markers & Saved Audio Track Presets
        r_ab = QHBoxLayout()
        self.chk_ab_loop = QCheckBox("A-B Loop")
        self.chk_ab_loop.toggled.connect(lambda _c: self.flush_to_db())
        r_ab.addWidget(self.chk_ab_loop)
        self.spin_ab_start = QDoubleSpinBox()
        self.spin_ab_start.setRange(0.0, 86400.0)
        self.spin_ab_start.setDecimals(1)
        self.spin_ab_start.setPrefix("A: ")
        self.spin_ab_start.setSuffix("s")
        self.spin_ab_start.valueChanged.connect(lambda _v: self.flush_to_db())
        r_ab.addWidget(self.spin_ab_start)
        self.spin_ab_end = QDoubleSpinBox()
        self.spin_ab_end.setRange(0.0, 86400.0)
        self.spin_ab_end.setDecimals(1)
        self.spin_ab_end.setPrefix("B: ")
        self.spin_ab_end.setSuffix("s")
        self.spin_ab_end.valueChanged.connect(lambda _v: self.flush_to_db())
        r_ab.addWidget(self.spin_ab_end)
        r_ab.addWidget(QLabel("Presets:"))
        self.combo_playlists = QComboBox()
        self.combo_playlists.setMinimumWidth(150)
        self.combo_playlists.addItem("-- Saved Track Presets --", -1)
        self.combo_playlists.currentIndexChanged.connect(self._on_playlist_selected)
        r_ab.addWidget(self.combo_playlists, 1)
        self.btn_save_playlist = QPushButton("💾 Save Preset")
        self.btn_save_playlist.clicked.connect(self._save_playlist_dialog)
        r_ab.addWidget(self.btn_save_playlist)
        cl.addLayout(r_ab)
        self._playlists: list = []

        # Row 4: Master Fade In/Out, Auto-Duck & Soundscape Scenes
        r_fx = QHBoxLayout()
        self.btn_fade_in = QPushButton("🌅 Fade In")
        self.btn_fade_in.clicked.connect(self.start_fade_in)
        r_fx.addWidget(self.btn_fade_in)

        self.btn_fade_out = QPushButton("🌙 Fade Out")
        self.btn_fade_out.clicked.connect(self.start_fade_out)
        r_fx.addWidget(self.btn_fade_out)

        self.chk_auto_duck = QCheckBox("Auto-Duck (35%)")
        self.chk_auto_duck.toggled.connect(self._on_auto_duck_toggled)
        r_fx.addWidget(self.chk_auto_duck)

        r_fx.addWidget(QLabel("Soundscape:"))
        self.combo_scenes = QComboBox()
        self.combo_scenes.setMinimumWidth(150)
        self.combo_scenes.addItem("-- Soundscape Scenes --", "")
        self.combo_scenes.currentIndexChanged.connect(self._on_scene_selected)
        r_fx.addWidget(self.combo_scenes, 1)

        self.btn_save_scene = QPushButton("💾 Save Scene")
        self.btn_save_scene.clicked.connect(self._save_scene_dialog)
        r_fx.addWidget(self.btn_save_scene)

        self.btn_delete_scene = QPushButton("Del Scene")
        self.btn_delete_scene.clicked.connect(self._on_delete_scene)
        r_fx.addWidget(self.btn_delete_scene)
        cl.addLayout(r_fx)

        # 10 Batch-of-10 Range Buttons (Play X-Y / Pause X-Y)
        batch_grid = QGridLayout()
        batch_grid.setSpacing(6)
        for idx, (s, e) in enumerate(BATCH_RANGES):
            col = idx % 5
            base_row = (idx // 5) * 2
            b_play = QPushButton(f"▶ Play {s + 1}-{e}")
            b_play.setStyleSheet("font-size: 11px; padding: 4px 6px;")
            b_play.clicked.connect(lambda _=False, a=s + 1, b=e: self.play_range(a, b))
            b_pause = QPushButton(f"⏸ Pause {s + 1}-{e}")
            b_pause.setStyleSheet("font-size: 11px; padding: 4px 6px;")
            b_pause.clicked.connect(lambda _=False, a=s + 1, b=e: self.pause_range(a, b))
            batch_grid.addWidget(b_play, base_row, col)
            batch_grid.addWidget(b_pause, base_row + 1, col)
        cl.addLayout(batch_grid)

        status_row = QHBoxLayout()
        self.lbl_status = QLabel("Browse an MP3/Audio file to populate 100 looping players.")
        self.lbl_status.setStyleSheet("font-size: 12px; color: #94a3b8;")
        status_row.addWidget(self.lbl_status, 1)
        self.btn_reload_audio = QPushButton("Reload & Cache Audio")
        self.btn_reload_audio.setVisible(False)
        self.btn_reload_audio.clicked.connect(lambda: self._load_audio(allow_transcode=True, autoplay=True))
        status_row.addWidget(self.btn_reload_audio)
        cl.addLayout(status_row)

        lay.addWidget(ctrl)

        grid_card = FluentCard()
        gl = grid_card._layout
        gl.setContentsMargins(6, 6, 6, 6)
        self.view_stack = QStackedWidget()
        self.view_stack.setMinimumHeight(360)
        self.viewport = HostedWebViewport("100x Audio Looper Ready (Select audio file to load)")
        self.native_panel = NativeAudioGridPanel(self.native_pool, parent=self)
        self.view_stack.addWidget(self.viewport)
        self.view_stack.addWidget(self.native_panel)
        self._sync_backend_view()
        gl.addWidget(self.view_stack)
        lay.addWidget(grid_card, 1)

    def is_native_audio_active(self) -> bool:
        """Return True when Native QtMultimedia audio backend should drive playback."""
        return (not is_webengine_supported()) or self.chk_native_audio.isChecked()

    def _sync_backend_view(self) -> None:
        self.view_stack.setCurrentWidget(self.native_panel if self.is_native_audio_active() else self.viewport)

    def _on_native_audio_toggled(self, _checked: bool) -> None:
        if self.is_native_audio_active():
            try:
                self.viewport.run_js("window.loop100PauseAll && window.loop100PauseAll();")
            except Exception:
                pass
        else:
            self.native_pool.pause_all()
        self._sync_backend_view()
        if self._activated and self.engine.last_audio_path:
            self._load_audio(allow_transcode=False, autoplay=False)

    def _restore_fade_if_muted(self) -> None:
        if not self._fade_timer.isActive() and self._fade_factor <= 0.0:
            self._fade_factor = 1.0
            self._apply_effective_volume()

    def play_all(self) -> None:
        self._restore_fade_if_muted()
        if self.is_native_audio_active():
            self.native_pool.play_all()
        else:
            self.viewport.run_js("window.loop100PlayAll && window.loop100PlayAll();")

    def pause_all(self) -> None:
        if self._fade_timer.isActive():
            self._fade_timer.stop()
        if self.is_native_audio_active():
            self.native_pool.pause_all()
        else:
            self.viewport.run_js("window.loop100PauseAll && window.loop100PauseAll();")

    def play_range(self, start_1based: int, end_1based: int) -> None:
        self._restore_fade_if_muted()
        if self.is_native_audio_active():
            self.native_pool.play_range(start_1based, end_1based)
        else:
            start0 = max(0, int(start_1based) - 1)
            self.viewport.run_js(f"window.loop100PlayRange && window.loop100PlayRange({start0}, {int(end_1based)});")

    def pause_range(self, start_1based: int, end_1based: int) -> None:
        if self.is_native_audio_active():
            self.native_pool.pause_range(start_1based, end_1based)
        else:
            start0 = max(0, int(start_1based) - 1)
            self.viewport.run_js(f"window.loop100PauseRange && window.loop100PauseRange({start0}, {int(end_1based)});")

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def set_theme(self, theme_name: str) -> None:
        self._dark = is_dark_theme(theme_name)
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)
        self.native_panel.set_dark_mode(self._dark)
        if self._activated and self.engine.last_audio_path and not self.is_native_audio_active():
            self._load_audio(allow_transcode=False, autoplay=False)

    def update_theme_ui(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def flush_to_db(self) -> None:
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))
        if hasattr(self, "chk_ab_loop"):
            self.db.set_setting(
                "loop100_ab_loop_json",
                json.dumps({
                    "enabled": bool(self.chk_ab_loop.isChecked()),
                    "a": float(self.spin_ab_start.value()),
                    "b": float(self.spin_ab_end.value()),
                }),
            )

    def _load_ab_and_playlists(self) -> None:
        ab_raw = self.db.get_setting("loop100_ab_loop_json", "")
        if ab_raw and hasattr(self, "chk_ab_loop"):
            try:
                ab = json.loads(ab_raw)
                self.chk_ab_loop.setChecked(bool(ab.get("enabled", False)))
                self.spin_ab_start.setValue(float(ab.get("a") or 0.0))
                self.spin_ab_end.setValue(float(ab.get("b") or 0.0))
            except Exception:
                pass
        pl_raw = self.db.get_setting("loop100_playlists_json", "")
        try:
            self._playlists = json.loads(pl_raw) if pl_raw else []
        except Exception:
            self._playlists = []
        self._refresh_playlists_combo()

    def _refresh_playlists_combo(self) -> None:
        if not hasattr(self, "combo_playlists"):
            return
        self.combo_playlists.blockSignals(True)
        self.combo_playlists.clear()
        self.combo_playlists.addItem("-- Saved Track Presets --", -1)
        for i, pl in enumerate(self._playlists):
            self.combo_playlists.addItem(f"{pl.get('name', 'Preset')} ({pl.get('count', 100)}x)", i)
        self.combo_playlists.blockSignals(False)

    def save_playlist_preset(self, name: str) -> None:
        clean = (name or "").strip() or "Loop100 Preset"
        entry = {
            "name": clean,
            "audio_path": self.engine.last_audio_path,
            "count": int(self.spin_count.value()),
            "volume_pct": int(self.slider_vol.value()),
            "ab_enabled": bool(self.chk_ab_loop.isChecked()),
            "ab_a": float(self.spin_ab_start.value()),
            "ab_b": float(self.spin_ab_end.value()),
        }
        self._playlists = [p for p in self._playlists if p.get("name") != clean] + [entry]
        self.db.set_setting("loop100_playlists_json", json.dumps(self._playlists, ensure_ascii=False))
        self._refresh_playlists_combo()

    def _save_playlist_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Loop100 Track Preset", "Preset name:")
        if ok and name.strip():
            self.save_playlist_preset(name.strip())

    def _on_playlist_selected(self, idx: int) -> None:
        pidx = self.combo_playlists.itemData(idx)
        if pidx is None or int(pidx) < 0 or int(pidx) >= len(self._playlists):
            return
        pl = self._playlists[int(pidx)]
        self.spin_count.setValue(int(pl.get("count") or 100))
        self.slider_vol.setValue(int(pl.get("volume_pct") or 100))
        self.chk_ab_loop.setChecked(bool(pl.get("ab_enabled", False)))
        self.spin_ab_start.setValue(float(pl.get("ab_a") or 0.0))
        self.spin_ab_end.setValue(float(pl.get("ab_b") or 0.0))
        if pl.get("audio_path") and os.path.isfile(str(pl["audio_path"])):
            self.open_file(str(pl["audio_path"]))

    def flush_state_to_db(self) -> None:
        self.flush_to_db()

    def dispose_workspace(self) -> None:
        self._disposed = True
        self._fade_timer.stop()
        try:
            self.native_pool.dispose()
        except Exception:
            pass
        try:
            self.viewport.run_js("window.loop100PauseAll && window.loop100PauseAll();")
        except Exception:
            pass
        self.viewport.dispose()

    def open_file(self, path: str) -> None:
        """Open a dropped audio file directly without modal prompts."""
        if path and os.path.isfile(path):
            self._dirty_audio = False
            self.engine.record_audio_path(path)
            self._refresh_recent()
            self.flush_to_db()
            self._load_audio(allow_transcode=True, autoplay=False)

    def reload_from_db(self) -> None:
        raw = self.db.get_setting(SETTINGS_KEY)
        if isinstance(raw, dict):
            self.engine.load_dict(raw)
        elif isinstance(raw, str) and raw.strip():
            try:
                self.engine.load_dict(json.loads(raw))
            except Exception:
                pass
        self.spin_count.blockSignals(True)
        self.spin_count.setValue(self.engine.player_count)
        self.spin_count.blockSignals(False)
        self.slider_vol.blockSignals(True)
        self.slider_vol.setValue(self.engine.volume_pct)
        self.slider_vol.blockSignals(False)
        self.lbl_vol.setText(f"{self.engine.volume_pct}%")
        self.btn_loop.blockSignals(True)
        self.btn_loop.setChecked(self.engine.loop_enabled)
        self.btn_loop.setText("🔁 Loop: ON" if self.engine.loop_enabled else "🔁 Loop: OFF")
        self.btn_loop.blockSignals(False)
        self.chk_auto_duck.blockSignals(True)
        self.chk_auto_duck.setChecked(self.engine.auto_duck)
        self.chk_auto_duck.blockSignals(False)
        self.native_pool.set_count(self.engine.player_count)
        self._apply_effective_volume()
        self.native_pool.set_loop(self.engine.loop_enabled)
        self._sync_backend_view()
        self._refresh_recent()
        self._load_ab_and_playlists()
        self._refresh_scenes_combo()
        self._dirty_audio = bool(self.engine.last_audio_path)
        self.btn_reload_audio.setVisible(False)
        if self.engine.last_audio_path:
            self.lbl_status.setText(
                f"Restored audio: {os.path.basename(self.engine.last_audio_path)} ({self.engine.player_count} players, paused)."
            )
            if self._activated:
                self._load_audio(allow_transcode=False, autoplay=False)
        else:
            msg = "Browse an audio file above to spawn 100 looping players."
            self.viewport.clear_blank(msg)
            self.native_panel.show_message(msg)

    def on_workspace_activated(self) -> None:
        self._activated = True
        self._sync_backend_view()
        if self._dirty_audio and self.engine.last_audio_path:
            self._dirty_audio = False
            self._load_audio(allow_transcode=False, autoplay=False)

    def on_workspace_deactivated(self) -> None:
        self._fade_timer.stop()
        self.native_pool.pause_all()
        self.viewport.run_js("window.loop100PauseAll && window.loop100PauseAll();")
        self.flush_to_db()

    def _refresh_recent(self) -> None:
        self.combo_recent.blockSignals(True)
        self.combo_recent.clear()
        self.combo_recent.addItem("-- Recent Audio --", "")
        for p in self.engine.recent_audio_files:
            self.combo_recent.addItem(os.path.basename(p), p)
        self.combo_recent.blockSignals(False)

    def _on_browse_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Audio File", "", "Audio (*.mp3 *.wav *.ogg *.opus *.m4a *.aac *.flac);;All Files (*)"
        )
        if path:
            self.engine.record_audio_path(path)
            self._refresh_recent()
            self.flush_to_db()
            self._load_audio(allow_transcode=True, autoplay=True)

    def _on_pick_recent(self) -> None:
        p = str(self.combo_recent.currentData() or "")
        if p:
            self.engine.record_audio_path(p)
            self.flush_to_db()
            self._load_audio(allow_transcode=True, autoplay=False)

    def _on_count_changed(self, n: int) -> None:
        self.engine.player_count = int(n)
        self.native_pool.set_count(int(n))
        self.flush_to_db()
        if self._activated and self.engine.last_audio_path and not self.is_native_audio_active():
            self._load_audio(allow_transcode=False, autoplay=False)

    def _apply_effective_volume(self) -> int:
        eff = compute_effective_gain(
            self.engine.volume_pct,
            fade_factor=self._fade_factor,
            duck_active=self.engine.auto_duck,
        )
        self.native_pool.set_volume(eff)
        if not self.is_native_audio_active():
            self.viewport.run_js(f"window.loop100SetVolume && window.loop100SetVolume({eff});")
        if eff != self.engine.volume_pct:
            self.lbl_vol.setText(f"{self.engine.volume_pct}% → {eff}%")
        else:
            self.lbl_vol.setText(f"{self.engine.volume_pct}%")
        return eff

    def _on_volume_changed(self, val: int) -> None:
        self.engine.volume_pct = int(val)
        self._apply_effective_volume()
        self.flush_to_db()

    def _on_auto_duck_toggled(self, checked: bool) -> None:
        self.engine.auto_duck = bool(checked)
        self._apply_effective_volume()
        self.flush_to_db()

    def start_fade_in(self) -> None:
        """Ramp master output smoothly from 0% up to current volume setting."""
        if self._disposed:
            return
        self._fade_factor = 0.0
        self._fade_target = 1.0
        self._apply_effective_volume()
        if self.is_native_audio_active():
            self.native_pool.play_all()
        else:
            self.viewport.run_js("window.loop100PlayAll && window.loop100PlayAll();")
        self._fade_timer.start()

    def start_fade_out(self) -> None:
        """Ramp master output smoothly down to 0% and pause on completion."""
        if self._disposed:
            return
        self._fade_target = 0.0
        self._fade_timer.start()

    def _on_fade_tick(self) -> None:
        if self._disposed:
            self._fade_timer.stop()
            return
        if self._fade_target > self._fade_factor:
            self._fade_factor = min(1.0, self._fade_factor + self._fade_step)
            self._apply_effective_volume()
            if self._fade_factor >= 1.0:
                self._fade_timer.stop()
        else:
            self._fade_factor = max(0.0, self._fade_factor - self._fade_step)
            self._apply_effective_volume()
            if self._fade_factor <= 0.0:
                self._fade_timer.stop()
                if self.is_native_audio_active():
                    self.native_pool.pause_all()
                else:
                    self.viewport.run_js("window.loop100PauseAll && window.loop100PauseAll();")

    def _refresh_scenes_combo(self) -> None:
        self._scenes = load_loop100_scenes(self.db)
        if not hasattr(self, "combo_scenes"):
            return
        self.combo_scenes.blockSignals(True)
        self.combo_scenes.clear()
        self.combo_scenes.addItem("-- Soundscape Scenes --", "")
        for sc in self._scenes:
            self.combo_scenes.addItem(
                f"{sc['name']} ({sc['player_count']}x • {sc['volume_pct']}%)",
                sc["name"],
            )
        self.combo_scenes.blockSignals(False)

    def save_scene_preset(self, name: str) -> dict:
        scene = Loop100Scene(
            name=(name or "").strip() or "Soundscape Scene",
            audio_path=self.engine.last_audio_path,
            player_count=int(self.spin_count.value()),
            volume_pct=int(self.slider_vol.value()),
            loop_enabled=bool(self.btn_loop.isChecked()),
            auto_duck=bool(self.chk_auto_duck.isChecked()),
            ab_enabled=bool(self.chk_ab_loop.isChecked()),
            ab_a=float(self.spin_ab_start.value()),
            ab_b=float(self.spin_ab_end.value()),
        )
        saved = save_loop100_scene(self.db, scene)
        self._refresh_scenes_combo()
        idx = self.combo_scenes.findData(saved["name"])
        if idx >= 0:
            self.combo_scenes.blockSignals(True)
            self.combo_scenes.setCurrentIndex(idx)
            self.combo_scenes.blockSignals(False)
        return saved

    def apply_scene_preset(self, name: str) -> bool:
        target = next((s for s in self._scenes if s.get("name") == name), None)
        if target is None:
            return False
        if self._fade_timer.isActive():
            self._fade_timer.stop()
        self._fade_factor = 1.0
        self.spin_count.setValue(int(target.get("player_count") or DEFAULT_AUDIO_COUNT))
        self.slider_vol.setValue(int(target.get("volume_pct", 100)))
        self.btn_loop.setChecked(bool(target.get("loop_enabled", True)))
        self.chk_auto_duck.setChecked(bool(target.get("auto_duck", False)))
        self.chk_ab_loop.setChecked(bool(target.get("ab_enabled", False)))
        self.spin_ab_start.setValue(float(target.get("ab_a") or 0.0))
        self.spin_ab_end.setValue(float(target.get("ab_b") or 0.0))
        self._apply_effective_volume()
        audio_p = str(target.get("audio_path") or "")
        if audio_p and os.path.isfile(audio_p):
            self.open_file(audio_p)
        return True

    def _save_scene_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Soundscape Scene", "Scene name:")
        if ok and name.strip():
            self.save_scene_preset(name.strip())

    def _on_scene_selected(self, idx: int) -> None:
        name = str(self.combo_scenes.itemData(idx) or "")
        if name:
            self.apply_scene_preset(name)

    def _on_delete_scene(self) -> None:
        name = str(self.combo_scenes.currentData() or "")
        if name and delete_loop100_scene(self.db, name):
            self._refresh_scenes_combo()

    def _on_loop_toggled(self, on: bool) -> None:
        self.engine.loop_enabled = bool(on)
        self.btn_loop.setText("🔁 Loop: ON" if on else "🔁 Loop: OFF")
        self.native_pool.set_loop(bool(on))
        if not self.is_native_audio_active():
            self.viewport.run_js(f"window.loop100SetLoop && window.loop100SetLoop({str(bool(on)).lower()});")
        self.flush_to_db()

    def _load_audio(self, allow_transcode: bool, autoplay: bool) -> None:
        self.btn_reload_audio.setVisible(False)
        self._sync_backend_view()
        src = self.engine.last_audio_path
        if not src or not os.path.isfile(src):
            self.lbl_status.setText(f"Audio file not found: {src}")
            self.viewport.clear_blank(f"File not found on disk: {src}")
            self.native_panel.show_message(f"File not found on disk: {src}")
            return

        if self.is_native_audio_active():
            self.native_pool.set_count(self.engine.player_count)
            self._apply_effective_volume()
            self.native_pool.set_loop(self.engine.loop_enabled)
            self.native_pool.set_source(src)
            if autoplay:
                self.native_pool.play_all()
            self.native_panel.refresh()
            state_txt = "Playing" if autoplay else "Ready & Paused (click Play All)"
            self.lbl_status.setText(
                f"Loaded {os.path.basename(src)} • {self.engine.player_count} native players • {state_txt}"
            )
            return

        if needs_webengine_transcode(src, "audio") and not allow_transcode:
            cached = get_cached_transcode_path(src, "audio")
            if os.path.isfile(cached) and os.path.getsize(cached) > 256:
                self._render_audio(cached, src, autoplay=autoplay)
                return
            self.lbl_status.setText(f"Click 'Reload & Cache Audio' to prepare {os.path.basename(src)}.")
            self.btn_reload_audio.setVisible(True)
            self.viewport.clear_blank("Click 'Reload & Cache Audio' to prepare audio cache.")
            return

        if not needs_webengine_transcode(src, "audio"):
            self._render_audio(src, src, autoplay=autoplay)
            return

        if self._transcoding:
            return
        self._transcoding = True
        self.lbl_status.setText(f"Preparing Ogg/WebEngine cache for {os.path.basename(src)}...")
        self._runner.submit(
            ensure_webengine_playable_file,
            src,
            "audio",
            db=getattr(self.media_server, "db", None) or self.db,
            on_result=lambda res, orig=src, ap=autoplay: self._on_audio_ready(res, orig, ap),
            on_error=lambda _e, orig=src, ap=autoplay: self._on_audio_fallback(orig, ap),
        )

    def _on_audio_ready(self, res, orig: str, autoplay: bool) -> None:
        self._transcoding = False
        if self._disposed:
            return
        playable, _ = res
        self._render_audio(playable, orig, autoplay=autoplay)

    def _on_audio_fallback(self, orig: str, autoplay: bool) -> None:
        self._transcoding = False
        if self._disposed:
            return
        self._render_audio(orig, orig, autoplay=autoplay)

    def _render_audio(self, playable_path: str, orig_path: str, autoplay: bool) -> None:
        media_url = self.media_server.register_media(playable_path)
        eff_vol = compute_effective_gain(
            self.engine.volume_pct,
            fade_factor=self._fade_factor,
            duck_active=self.engine.auto_duck,
        )
        html_doc = build_loop100_html(
            media_url=media_url,
            player_count=self.engine.player_count,
            loop_enabled=self.engine.loop_enabled,
            volume_pct=eff_vol,
            autoplay_on_load=autoplay,
            dark_mode=self._dark,
        )
        page_url = self.media_server.register_html("loop100.html", html_doc)
        self.viewport.load_url(page_url)
        state_txt = "Playing" if autoplay else "Ready & Paused (click Play All)"
        self.lbl_status.setText(
            f"Loaded {os.path.basename(orig_path)} • {self.engine.player_count} players • {state_txt}"
        )

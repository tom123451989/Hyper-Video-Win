"""MP4 Grid Player Workspace View (vl1 desktop port, 1..10,000 Players).

Combines native Windows 11 Fluent controls with HostedWebViewport + LocalMediaServer
(cached FFmpeg WebM transcode for H.264/AAC local files, smart 48-tile active pool
above 48 players, YouTube/Shorts/Direct URL + timestamp parsing, and lazy activation
with automatic pause-on-leave).
"""

from __future__ import annotations

import json
import os
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.database import JobDatabase
from core.local_media_server import LocalMediaServer, ensure_webengine_playable_file, needs_webengine_transcode
from core.native_media_backend import NativeVideoTilePanel
from core.vl1_engine import (
    MAX_PLAYER_COUNT,
    VL1_SPEED_PRESETS,
    Vl1Engine,
    Vl1Scene,
    build_vl1_grid_html,
    clamp_playback_rate,
    clamp_sync_position_pct,
    classify_video_url,
    delete_vl1_scene,
    load_vl1_scenes,
    save_vl1_scene,
)
from gui.components import FluentCard, WorkerTaskRunner
from gui.theme import is_dark_theme
from gui.web_host import (
    HostedWebViewport,
    create_compat_chrome_proxies,
    is_webengine_supported,
    sync_compat_theme_widgets,
)

SETTINGS_KEY = "vl1_grid_state"


class Vl1GridWorkspace(QWidget):
    """App #8: MP4 Grid Player (1-10K) (vl1)."""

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
        self.engine = Vl1Engine()
        self._dark = True
        self._activated = False
        self._dirty_grid = False
        self._transcoding = False
        self._disposed = False
        self._transcode_runner = WorkerTaskRunner(self)
        self._last_missing_cache_banner = False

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

        hdr_eye = QLabel("VL1 MULTI-STREAM GRID  •  SQLITE PERSISTENT")
        hdr_eye.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 1.4px; color: #60CDFF;")
        hdr_title = QLabel("MP4 Grid Player (1–10,000 Players)")
        hdr_title.setStyleSheet("font-size: 22px; font-weight: 800;")
        lay.addWidget(hdr_eye)
        lay.addWidget(hdr_title)

        # Controls Card
        ctrl = FluentCard()
        cl = ctrl._layout

        row1 = QHBoxLayout()
        btn_local = QPushButton("Browse Video File...")
        btn_local.setObjectName("PrimaryBtn")
        btn_local.clicked.connect(self._on_browse_video)
        row1.addWidget(btn_local)

        self.edit_url = QLineEdit()
        self.edit_url.setPlaceholderText("YouTube / Shorts / Embed / Live / Direct Video URL (e.g. youtu.be/..?t=30)")
        self.edit_url.returnPressed.connect(self._on_load_url)
        row1.addWidget(self.edit_url, 1)

        btn_url = QPushButton("Load URL")
        btn_url.clicked.connect(self._on_load_url)
        row1.addWidget(btn_url)

        self.combo_recent = QComboBox()
        self.combo_recent.setMinimumWidth(160)
        self.combo_recent.currentIndexChanged.connect(self._on_pick_recent)
        row1.addWidget(self.combo_recent)
        cl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Players (1–10,000):"))
        self.spin_count = QSpinBox()
        self.spin_count.setRange(1, MAX_PLAYER_COUNT)
        self.spin_count.setValue(4)
        self.spin_count.valueChanged.connect(self._on_count_changed)
        row2.addWidget(self.spin_count)

        for preset in (1, 4, 9, 25, 100, 1000):
            b = QPushButton(f"{preset}")
            b.setMaximumWidth(54)
            b.clicked.connect(lambda _=False, n=preset: self._apply_count_preset(n))
            row2.addWidget(b)

        btn_gen = QPushButton("Generate Grid")
        btn_gen.setObjectName("PrimaryBtn")
        btn_gen.clicked.connect(lambda: self._load_current_source(allow_transcode=True))
        row2.addWidget(btn_gen)

        self.chk_native_grid = QCheckBox("Use Native Qt Grid")
        self.chk_native_grid.setToolTip(
            "Use PySide6.QtMultimediaWidgets instead of Chromium WebEngine (auto-enabled on Windows ARM64/offscreen)."
        )
        if not is_webengine_supported():
            self.chk_native_grid.setChecked(True)
            self.chk_native_grid.setEnabled(False)
        self.chk_native_grid.toggled.connect(self._on_native_grid_toggled)
        row2.addWidget(self.chk_native_grid)

        row2.addStretch()

        self.btn_play_all = QPushButton("▶ Play All")
        self.btn_play_all.clicked.connect(self.play_all)
        row2.addWidget(self.btn_play_all)

        self.btn_pause_all = QPushButton("⏸ Pause All")
        self.btn_pause_all.clicked.connect(self.pause_all)
        row2.addWidget(self.btn_pause_all)

        self.btn_repeat = QPushButton("🔁 Repeat All: OFF")
        self.btn_repeat.setCheckable(True)
        self.btn_repeat.toggled.connect(self._on_repeat_toggled)
        row2.addWidget(self.btn_repeat)

        self.btn_mute = QPushButton("🔊 Muted: OFF")
        self.btn_mute.setCheckable(True)
        self.btn_mute.toggled.connect(self._on_mute_toggled)
        row2.addWidget(self.btn_mute)

        btn_clear = QPushButton("Clear")
        btn_clear.setObjectName("DangerBtn")
        btn_clear.clicked.connect(self._on_clear)
        row2.addWidget(btn_clear)
        cl.addLayout(row2)

        # Row 3: A-B Loop Range Markers & Saved Multi-Stream Playlist Presets
        row3 = QHBoxLayout()
        self.chk_ab_loop = QCheckBox("A-B Loop")
        self.chk_ab_loop.toggled.connect(lambda _c: self.flush_to_db())
        row3.addWidget(self.chk_ab_loop)
        self.spin_ab_start = QDoubleSpinBox()
        self.spin_ab_start.setRange(0.0, 86400.0)
        self.spin_ab_start.setDecimals(1)
        self.spin_ab_start.setPrefix("A: ")
        self.spin_ab_start.setSuffix("s")
        self.spin_ab_start.valueChanged.connect(lambda _v: self.flush_to_db())
        row3.addWidget(self.spin_ab_start)
        self.spin_ab_end = QDoubleSpinBox()
        self.spin_ab_end.setRange(0.0, 86400.0)
        self.spin_ab_end.setDecimals(1)
        self.spin_ab_end.setPrefix("B: ")
        self.spin_ab_end.setSuffix("s")
        self.spin_ab_end.valueChanged.connect(lambda _v: self.flush_to_db())
        row3.addWidget(self.spin_ab_end)

        row3.addWidget(QLabel("Playlists:"))
        self.combo_playlists = QComboBox()
        self.combo_playlists.setMinimumWidth(150)
        self.combo_playlists.addItem("-- Saved Playlists --", -1)
        self.combo_playlists.currentIndexChanged.connect(self._on_playlist_selected)
        row3.addWidget(self.combo_playlists, 1)
        self.btn_save_playlist = QPushButton("💾 Save Playlist")
        self.btn_save_playlist.clicked.connect(self._save_playlist_dialog)
        row3.addWidget(self.btn_save_playlist)
        cl.addLayout(row3)
        self._playlists: list = []

        # Row 4: Global Playback Speed, Synchronized Scrub & Multi-Tile Synced Scenes
        row4 = QHBoxLayout()
        row4.addWidget(QLabel("Speed:"))
        self.combo_speed = QComboBox()
        for rate in VL1_SPEED_PRESETS:
            self.combo_speed.addItem(f"{rate:g}x", float(rate))
        default_speed_idx = self.combo_speed.findData(1.0)
        if default_speed_idx >= 0:
            self.combo_speed.setCurrentIndex(default_speed_idx)
        self.combo_speed.currentIndexChanged.connect(self._on_speed_changed)
        row4.addWidget(self.combo_speed)

        row4.addWidget(QLabel("Sync Scrub:"))
        self.slider_sync_scrub = QSlider(Qt.Horizontal)
        self.slider_sync_scrub.setRange(0, 100)
        self.slider_sync_scrub.setValue(0)
        self.slider_sync_scrub.setMaximumWidth(160)
        self.slider_sync_scrub.valueChanged.connect(self._on_sync_scrub_changed)
        row4.addWidget(self.slider_sync_scrub)
        self.lbl_sync_scrub = QLabel("0%")
        self.lbl_sync_scrub.setMinimumWidth(34)
        row4.addWidget(self.lbl_sync_scrub)

        row4.addWidget(QLabel("Scenes:"))
        self.combo_scenes = QComboBox()
        self.combo_scenes.setMinimumWidth(150)
        self.combo_scenes.addItem("-- Synced Scenes --", "")
        self.combo_scenes.currentIndexChanged.connect(self._on_scene_selected)
        row4.addWidget(self.combo_scenes, 1)

        self.btn_save_scene = QPushButton("💾 Save Scene")
        self.btn_save_scene.clicked.connect(self._save_scene_dialog)
        row4.addWidget(self.btn_save_scene)

        self.btn_delete_scene = QPushButton("Del Scene")
        self.btn_delete_scene.clicked.connect(self._on_delete_scene)
        row4.addWidget(self.btn_delete_scene)
        cl.addLayout(row4)
        self._scenes: list = []

        self.banner_row = QHBoxLayout()
        self.lbl_status = QLabel("Pick a local video file or paste a YouTube/video URL to build a grid.")
        self.lbl_status.setStyleSheet("font-size: 12px; color: #94a3b8;")
        self.banner_row.addWidget(self.lbl_status, 1)
        self.btn_reload_media = QPushButton("Reload & Cache Media")
        self.btn_reload_media.setVisible(False)
        self.btn_reload_media.clicked.connect(lambda: self._load_current_source(allow_transcode=True))
        self.banner_row.addWidget(self.btn_reload_media)
        cl.addLayout(self.banner_row)

        lay.addWidget(ctrl)

        grid_card = FluentCard()
        gl = grid_card._layout
        gl.setContentsMargins(6, 6, 6, 6)
        self.view_stack = QStackedWidget()
        self.view_stack.setMinimumHeight(420)
        self.viewport = HostedWebViewport("VL1 Video Grid Ready (Pick video or URL to load tiles)")
        self.native_panel = NativeVideoTilePanel(parent=self)
        self.view_stack.addWidget(self.viewport)
        self.view_stack.addWidget(self.native_panel)
        self._sync_backend_view()
        gl.addWidget(self.view_stack)
        lay.addWidget(grid_card, 1)

    def is_native_grid_active(self) -> bool:
        """Return True when Native QtMultimedia video grid should render tiles."""
        return (not is_webengine_supported()) or self.chk_native_grid.isChecked()

    def _sync_backend_view(self) -> None:
        self.view_stack.setCurrentWidget(self.native_panel if self.is_native_grid_active() else self.viewport)

    def _on_native_grid_toggled(self, _checked: bool) -> None:
        if self.is_native_grid_active():
            try:
                self.viewport.run_js("window.vl1PauseAll && window.vl1PauseAll();")
            except Exception:
                pass
        else:
            self.native_panel.pause_all()
        self._sync_backend_view()
        if self._activated and self.engine.source_type != "none":
            self._load_current_source(allow_transcode=False)

    def play_all(self) -> None:
        if self.is_native_grid_active():
            self.native_panel.play_all()
        else:
            self.viewport.run_js("window.vl1PlayAll && window.vl1PlayAll();")

    def pause_all(self) -> None:
        if self.is_native_grid_active():
            self.native_panel.pause_all()
        else:
            self.viewport.run_js("window.vl1PauseAll && window.vl1PauseAll();")

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def set_theme(self, theme_name: str) -> None:
        self._dark = is_dark_theme(theme_name)
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, theme_name)
        self.native_panel.set_dark_mode(self._dark)
        if self._activated and self.engine.source_type != "none":
            self._load_current_source(allow_transcode=False)

    def update_theme_ui(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def apply_theme(self, theme_name: str) -> None:
        self.set_theme(theme_name)

    def flush_to_db(self) -> None:
        self.db.set_setting(SETTINGS_KEY, json.dumps(self.engine.to_dict(), ensure_ascii=False))
        if hasattr(self, "chk_ab_loop"):
            self.db.set_setting(
                "vl1_ab_loop_json",
                json.dumps({
                    "enabled": bool(self.chk_ab_loop.isChecked()),
                    "a": float(self.spin_ab_start.value()),
                    "b": float(self.spin_ab_end.value()),
                }),
            )

    def flush_state_to_db(self) -> None:
        self.flush_to_db()

    def dispose_workspace(self) -> None:
        self._disposed = True
        try:
            self.native_panel.dispose()
        except Exception:
            pass
        try:
            self.viewport.run_js("window.vl1PauseAll && window.vl1PauseAll();")
        except Exception:
            pass
        self.viewport.dispose()

    def open_file(self, path: str) -> None:
        """Open a local video file or URL directly (Universal Drop without modal prompts)."""
        if not path:
            return
        if os.path.isfile(path):
            self._dirty_grid = False
            self.engine.record_source("local", path)
            self._refresh_recent()
            self.flush_to_db()
            self._load_current_source(allow_transcode=True)
            return
        info = classify_video_url(path.strip())
        if info:
            self._dirty_grid = False
            self.edit_url.setText(path.strip())
            self.engine.record_source("url", path.strip())
            self._refresh_recent()
            self.flush_to_db()
            self._load_current_source(allow_transcode=False)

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
        self.btn_repeat.blockSignals(True)
        self.btn_repeat.setChecked(self.engine.repeat_all)
        self.btn_repeat.setText("🔁 Repeat All: ON" if self.engine.repeat_all else "🔁 Repeat All: OFF")
        self.btn_repeat.blockSignals(False)
        self.btn_mute.blockSignals(True)
        self.btn_mute.setChecked(self.engine.muted_all)
        self.btn_mute.setText("🔇 Muted: ON" if self.engine.muted_all else "🔊 Muted: OFF")
        self.btn_mute.blockSignals(False)
        self.edit_url.setText(self.engine.source_value if self.engine.source_type == "url" else "")
        self.combo_speed.blockSignals(True)
        sp_idx = self.combo_speed.findData(clamp_playback_rate(self.engine.playback_rate))
        self.combo_speed.setCurrentIndex(sp_idx if sp_idx >= 0 else max(0, self.combo_speed.findData(1.0)))
        self.combo_speed.blockSignals(False)
        scrub_int = int(round(clamp_sync_position_pct(self.engine.sync_position_pct)))
        self.slider_sync_scrub.blockSignals(True)
        self.slider_sync_scrub.setValue(scrub_int)
        self.slider_sync_scrub.blockSignals(False)
        self.lbl_sync_scrub.setText(f"{scrub_int}%")
        self.native_panel.set_repeat_all(self.engine.repeat_all)
        self.native_panel.set_muted_all(self.engine.muted_all)
        self.native_panel.set_playback_rate(self.engine.playback_rate)
        self.native_panel.set_position_pct(self.engine.sync_position_pct)
        self._sync_backend_view()
        self._refresh_recent()
        self._load_ab_and_playlists()
        self._refresh_scenes_combo()
        self._dirty_grid = self.engine.source_type != "none"
        self.btn_reload_media.setVisible(False)
        if self.engine.source_type != "none":
            self.lbl_status.setText(f"Restored source: {self.engine.source_value} ({self.engine.player_count} tiles).")
            if self._activated:
                self._load_current_source(allow_transcode=False)
        else:
            msg = "Select a local video file or enter a URL above."
            self.viewport.clear_blank(msg)
            self.native_panel.clear(msg)

    def on_workspace_activated(self) -> None:
        self._activated = True
        self._sync_backend_view()
        if self._dirty_grid and self.engine.source_type != "none":
            self._dirty_grid = False
            self._load_current_source(allow_transcode=False)

    def on_workspace_deactivated(self) -> None:
        self.native_panel.pause_all()
        self.viewport.run_js("window.vl1PauseAll && window.vl1PauseAll();")
        self.flush_to_db()

    def _refresh_recent(self) -> None:
        self.combo_recent.blockSignals(True)
        self.combo_recent.clear()
        self.combo_recent.addItem("-- Recent Sources --", "")
        for item in self.engine.recent_sources:
            val = item.get("value", "")
            lbl = os.path.basename(val) if item.get("type") == "local" else val[:48]
            self.combo_recent.addItem(lbl, item)
        self.combo_recent.blockSignals(False)

    def _apply_count_preset(self, n: int) -> None:
        self.spin_count.setValue(n)

    def _load_ab_and_playlists(self) -> None:
        ab_raw = self.db.get_setting("vl1_ab_loop_json", "")
        if ab_raw and hasattr(self, "chk_ab_loop"):
            try:
                ab = json.loads(ab_raw)
                self.chk_ab_loop.setChecked(bool(ab.get("enabled", False)))
                self.spin_ab_start.setValue(float(ab.get("a") or 0.0))
                self.spin_ab_end.setValue(float(ab.get("b") or 0.0))
            except Exception:
                pass
        pl_raw = self.db.get_setting("vl1_playlists_json", "")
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
        self.combo_playlists.addItem("-- Saved Playlists --", -1)
        for i, pl in enumerate(self._playlists):
            self.combo_playlists.addItem(f"{pl.get('name', 'Playlist')} ({pl.get('count', 4)}x)", i)
        self.combo_playlists.blockSignals(False)

    def save_playlist_preset(self, name: str) -> None:
        clean = (name or "").strip() or "VL1 Playlist"
        entry = {
            "name": clean,
            "source_type": self.engine.source_type,
            "source_value": self.engine.source_value,
            "count": int(self.spin_count.value()),
            "repeat_all": bool(self.btn_repeat.isChecked()),
            "ab_enabled": bool(self.chk_ab_loop.isChecked()),
            "ab_a": float(self.spin_ab_start.value()),
            "ab_b": float(self.spin_ab_end.value()),
        }
        self._playlists = [p for p in self._playlists if p.get("name") != clean] + [entry]
        self.db.set_setting("vl1_playlists_json", json.dumps(self._playlists, ensure_ascii=False))
        self._refresh_playlists_combo()

    def _save_playlist_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Save VL1 Playlist Preset", "Playlist name:")
        if ok and name.strip():
            self.save_playlist_preset(name.strip())

    def _on_playlist_selected(self, idx: int) -> None:
        pidx = self.combo_playlists.itemData(idx)
        if pidx is None or int(pidx) < 0 or int(pidx) >= len(self._playlists):
            return
        pl = self._playlists[int(pidx)]
        self.spin_count.setValue(int(pl.get("count") or 4))
        self.chk_ab_loop.setChecked(bool(pl.get("ab_enabled", False)))
        self.spin_ab_start.setValue(float(pl.get("ab_a") or 0.0))
        self.spin_ab_end.setValue(float(pl.get("ab_b") or 0.0))
        if pl.get("source_type") == "url" and pl.get("source_value"):
            self.open_file(str(pl["source_value"]))
        elif pl.get("source_type") == "local" and pl.get("source_value"):
            self.open_file(str(pl["source_value"]))

    def _on_speed_changed(self) -> None:
        rate = clamp_playback_rate(self.combo_speed.currentData() or 1.0)
        self.engine.playback_rate = rate
        self.native_panel.set_playback_rate(rate)
        if not self.is_native_grid_active():
            self.viewport.run_js(f"window.vl1SetPlaybackRate && window.vl1SetPlaybackRate({rate});")
        self.flush_to_db()

    def _on_sync_scrub_changed(self, value: int) -> None:
        pct = clamp_sync_position_pct(value)
        self.engine.sync_position_pct = pct
        self.lbl_sync_scrub.setText(f"{int(round(pct))}%")
        self.native_panel.set_position_pct(pct)
        if not self.is_native_grid_active():
            self.viewport.run_js(f"window.vl1SyncScrub && window.vl1SyncScrub({pct});")
        self.flush_to_db()

    def _refresh_scenes_combo(self) -> None:
        self._scenes = load_vl1_scenes(self.db)
        if not hasattr(self, "combo_scenes"):
            return
        self.combo_scenes.blockSignals(True)
        self.combo_scenes.clear()
        self.combo_scenes.addItem("-- Synced Scenes --", "")
        for sc in self._scenes:
            self.combo_scenes.addItem(
                f"{sc['name']} ({sc['player_count']}x @ {sc['playback_rate']:g}x)",
                sc["name"],
            )
        self.combo_scenes.blockSignals(False)

    def save_scene_preset(self, name: str) -> dict:
        scene = Vl1Scene(
            name=(name or "").strip() or "VL1 Scene",
            source_type=self.engine.source_type,
            source_value=self.engine.source_value,
            player_count=int(self.spin_count.value()),
            playback_rate=clamp_playback_rate(self.engine.playback_rate),
            sync_position_pct=clamp_sync_position_pct(self.engine.sync_position_pct),
            repeat_all=bool(self.btn_repeat.isChecked()),
            muted_all=bool(self.btn_mute.isChecked()),
            ab_enabled=bool(self.chk_ab_loop.isChecked()),
            ab_a=float(self.spin_ab_start.value()),
            ab_b=float(self.spin_ab_end.value()),
        )
        saved = save_vl1_scene(self.db, scene)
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
        self.spin_count.setValue(int(target.get("player_count") or 4))
        rate = clamp_playback_rate(target.get("playback_rate", 1.0))
        sp_idx = self.combo_speed.findData(rate)
        if sp_idx >= 0:
            self.combo_speed.setCurrentIndex(sp_idx)
        self.slider_sync_scrub.setValue(int(round(clamp_sync_position_pct(target.get("sync_position_pct", 0.0)))))
        self.btn_repeat.setChecked(bool(target.get("repeat_all", False)))
        self.btn_mute.setChecked(bool(target.get("muted_all", False)))
        self.chk_ab_loop.setChecked(bool(target.get("ab_enabled", False)))
        self.spin_ab_start.setValue(float(target.get("ab_a") or 0.0))
        self.spin_ab_end.setValue(float(target.get("ab_b") or 0.0))
        sval = str(target.get("source_value") or "")
        if sval:
            self.open_file(sval)
        return True

    def _save_scene_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "Save VL1 Synced Scene", "Scene name:")
        if ok and name.strip():
            self.save_scene_preset(name.strip())

    def _on_scene_selected(self, idx: int) -> None:
        name = str(self.combo_scenes.itemData(idx) or "")
        if name:
            self.apply_scene_preset(name)

    def _on_delete_scene(self) -> None:
        name = str(self.combo_scenes.currentData() or "")
        if name and delete_vl1_scene(self.db, name):
            self._refresh_scenes_combo()

    def _on_count_changed(self, n: int) -> None:
        prev = self.engine.player_count
        self.engine.player_count = int(n)
        if prev <= 4 < n and not self.btn_mute.isChecked():
            self.btn_mute.setChecked(True)
        elif n <= 4 < prev and self.btn_mute.isChecked():
            self.btn_mute.setChecked(False)
        self.flush_to_db()

    def _on_repeat_toggled(self, on: bool) -> None:
        self.engine.repeat_all = bool(on)
        self.btn_repeat.setText("🔁 Repeat All: ON" if on else "🔁 Repeat All: OFF")
        self.native_panel.set_repeat_all(bool(on))
        if not self.is_native_grid_active():
            self.viewport.run_js(f"window.vl1SetRepeatAll && window.vl1SetRepeatAll({str(bool(on)).lower()});")
        self.flush_to_db()

    def _on_mute_toggled(self, on: bool) -> None:
        self.engine.muted_all = bool(on)
        self.btn_mute.setText("🔇 Muted: ON" if on else "🔊 Muted: OFF")
        self.native_panel.set_muted_all(bool(on))
        if not self.is_native_grid_active():
            self.viewport.run_js(f"window.vl1SetMutedAll && window.vl1SetMutedAll({str(bool(on)).lower()});")
        self.flush_to_db()

    def _on_browse_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Video File",
            "",
            "Videos (*.mp4 *.webm *.mkv *.mov *.m4v *.avi);;All Files (*)",
        )
        if not path:
            return
        self.engine.record_source("local", path)
        self._refresh_recent()
        self.flush_to_db()
        self._load_current_source(allow_transcode=True)

    def _on_load_url(self) -> None:
        raw = self.edit_url.text().strip()
        info = classify_video_url(raw)
        if not info:
            QMessageBox.warning(self, "Invalid URL", "Please enter a valid YouTube link or direct http(s) video URL.")
            return
        self.engine.record_source("url", raw)
        self._refresh_recent()
        self.flush_to_db()
        self._load_current_source(allow_transcode=False)

    def _on_pick_recent(self) -> None:
        data = self.combo_recent.currentData()
        if not isinstance(data, dict) or not data.get("value"):
            return
        stype = data.get("type", "local")
        sval = data["value"]
        self.engine.record_source(stype, sval)
        if stype == "url":
            self.edit_url.setText(sval)
        self.flush_to_db()
        self._load_current_source(allow_transcode=True)

    def _on_clear(self) -> None:
        self.engine.source_type = "none"
        self.engine.source_value = ""
        self.edit_url.clear()
        self.btn_reload_media.setVisible(False)
        self.lbl_status.setText("Grid cleared.")
        msg = "Grid cleared — select a video or paste a URL above."
        self.viewport.clear_blank(msg)
        self.native_panel.clear(msg)
        self.flush_to_db()

    def _load_current_source(self, allow_transcode: bool) -> None:
        self.btn_reload_media.setVisible(False)
        self._sync_backend_view()
        if self.is_native_grid_active():
            if self.engine.source_type == "url":
                info = classify_video_url(self.engine.source_value)
                if not info:
                    return
                self.native_panel.load_grid(
                    [{"type": "url", "url": self.engine.source_value}],
                    count=self.engine.player_count,
                    show_urls=True,
                )
                self.native_panel.set_repeat_all(self.engine.repeat_all)
                self.native_panel.set_muted_all(self.engine.muted_all)
                self.native_panel.set_playback_rate(self.engine.playback_rate)
                self.native_panel.set_position_pct(self.engine.sync_position_pct)
                self.lbl_status.setText(
                    f"Native Grid: {self.engine.player_count} tiles ({info['kind'].upper()} — Open in Browser available)"
                )
                return

            if self.engine.source_type == "local":
                src_path = self.engine.source_value
                if not os.path.isfile(src_path):
                    self.lbl_status.setText(f"Saved local video not found: {src_path}")
                    self.native_panel.clear(f"File not found on disk: {src_path}")
                    return
                self.native_panel.load_grid(
                    [{"type": "local", "path": src_path}],
                    count=self.engine.player_count,
                    show_urls=True,
                )
                self.native_panel.set_repeat_all(self.engine.repeat_all)
                self.native_panel.set_muted_all(self.engine.muted_all)
                self.native_panel.set_playback_rate(self.engine.playback_rate)
                self.native_panel.set_position_pct(self.engine.sync_position_pct)
                self.lbl_status.setText(
                    f"Native Grid loaded {os.path.basename(src_path)} • {self.engine.player_count} tiles (Paused — click Play All)"
                )
                return

        if self.engine.source_type == "url":
            info = classify_video_url(self.engine.source_value)
            if not info:
                return
            if info["kind"] == "youtube":
                page_html = build_vl1_grid_html(
                    source_kind="youtube",
                    media_url="",
                    player_count=self.engine.player_count,
                    repeat_all=self.engine.repeat_all,
                    muted_all=self.engine.muted_all,
                    youtube_id=info["id"],
                    start_seconds=info["start_seconds"],
                    dark_mode=self._dark,
                    playback_rate=self.engine.playback_rate,
                    sync_position_pct=self.engine.sync_position_pct,
                )
            else:
                page_html = build_vl1_grid_html(
                    source_kind="direct",
                    media_url=info["url"],
                    player_count=self.engine.player_count,
                    repeat_all=self.engine.repeat_all,
                    muted_all=self.engine.muted_all,
                    dark_mode=self._dark,
                    playback_rate=self.engine.playback_rate,
                    sync_position_pct=self.engine.sync_position_pct,
                )
            url = self.media_server.register_html("vl1_grid.html", page_html)
            self.viewport.load_url(url)
            self.lbl_status.setText(f"Active Grid: {self.engine.player_count} tiles ({info['kind'].upper()})")
            return

        if self.engine.source_type == "local":
            src_path = self.engine.source_value
            if not os.path.isfile(src_path):
                self.lbl_status.setText(f"Saved local video not found: {src_path}")
                self.viewport.clear_blank(f"File not found on disk: {src_path}")
                return

            probe_db = getattr(self.media_server, "db", None) or self.db
            if needs_webengine_transcode(src_path, "video") and not allow_transcode:
                # Check if cached WebM already exists from earlier session
                from core.local_media_server import get_cached_transcode_path, probe_video_already_open_codec

                cached = get_cached_transcode_path(src_path, "video")
                if os.path.isfile(cached) and os.path.getsize(cached) > 1024:
                    self._render_local_media(cached, src_path)
                    return
                if probe_video_already_open_codec(src_path, db=probe_db):
                    self._render_local_media(src_path, src_path)
                    return
                # Do not block/spin background FFmpeg automatically on tab restore
                self.lbl_status.setText(
                    f"Ready to reload {os.path.basename(src_path)} ({self.engine.player_count} tiles). Click 'Reload & Cache Media'."
                )
                self.btn_reload_media.setVisible(True)
                self.viewport.clear_blank("Click 'Reload & Cache Media' above to prepare H.264/MP4 for Chromium grid.")
                return

            if self._transcoding:
                return
            self._transcoding = True
            self.lbl_status.setText(f"Preparing {os.path.basename(src_path)} for grid playback...")
            self._transcode_runner.submit(
                ensure_webengine_playable_file,
                src_path,
                "video",
                db=probe_db,
                on_result=lambda res, orig=src_path: self._on_transcode_done(res, orig),
                on_error=lambda err, orig=src_path: self._on_transcode_failed(err, orig),
            )

    def _on_transcode_done(self, result, orig_path: str) -> None:
        self._transcoding = False
        if self._disposed:
            return
        playable_path, _ = result
        self._render_local_media(playable_path, orig_path)

    def _on_transcode_failed(self, err: str, orig_path: str) -> None:
        self._transcoding = False
        if self._disposed:
            return
        self.lbl_status.setText(f"Cache warning ({err}); attempting direct stream...")
        self._render_local_media(orig_path, orig_path)

    def _render_local_media(self, playable_path: str, orig_path: str) -> None:
        media_url = self.media_server.register_media(playable_path)
        page_html = build_vl1_grid_html(
            source_kind="local",
            media_url=media_url,
            player_count=self.engine.player_count,
            repeat_all=self.engine.repeat_all,
            muted_all=self.engine.muted_all,
            dark_mode=self._dark,
            playback_rate=self.engine.playback_rate,
            sync_position_pct=self.engine.sync_position_pct,
        )
        page_url = self.media_server.register_html("vl1_grid.html", page_html)
        self.viewport.load_url(page_url)
        self.lbl_status.setText(
            f"Loaded {os.path.basename(orig_path)} • {self.engine.player_count} tiles (Paused — click Play All)"
        )

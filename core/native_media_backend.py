"""Native PySide6.QtMultimedia backends for Loop100 and VL1 (Windows ARM64 & headless parity).

Provides:
  - Graceful runtime detection for ``PySide6.QtMultimedia`` and
    ``PySide6.QtMultimediaWidgets`` (never crashes on headless CI or systems
    lacking audio output hardware).
  - ``NativeAudioPool``: configurable 1..200 looping audio pool backed by a
    capped active ``QMediaPlayer`` + ``QAudioOutput`` voice cache.
  - ``NativeAudioGridPanel``: lightweight interactive tile view for ``NativeAudioPool``.
  - ``NativeVideoTilePanel``: responsive grid of ``QMediaPlayer`` + ``QVideoWidget``
    live video tiles (capped active decoder pool) with FFmpeg/QLabel poster
    fallback tiles and external-open URL cards.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from PySide6.QtCore import QCoreApplication, Qt, QUrl, Signal, QObject
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.process_utils import find_ffmpeg_binary, run_silent
from core.vl1_engine import extract_youtube_info
from gui.components import WorkerTaskRunner

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer

    _HAS_QT_MULTIMEDIA = True
except Exception:
    QAudioOutput = None  # type: ignore[assignment]
    QMediaDevices = None  # type: ignore[assignment]
    QMediaPlayer = None  # type: ignore[assignment]
    _HAS_QT_MULTIMEDIA = False

try:
    from PySide6.QtMultimediaWidgets import QVideoWidget

    _HAS_QT_MULTIMEDIA_WIDGETS = True
except Exception:
    QVideoWidget = None  # type: ignore[assignment]
    _HAS_QT_MULTIMEDIA_WIDGETS = False


DEFAULT_MAX_AUDIO_VOICES = 32
MAX_NATIVE_AUDIO_COUNT = 200
DEFAULT_MAX_LIVE_VIDEO_PLAYERS = 16
MAX_RENDERED_VIDEO_TILES = 120


def _is_headless_platform() -> bool:
    """Return True when running under headless Qt platform plugins (e.g. offscreen CI)."""
    return os.environ.get("QT_QPA_PLATFORM", "").strip().lower() in ("offscreen", "minimal", "vnc")


def is_qt_multimedia_supported() -> bool:
    """Return True when PySide6.QtMultimedia imported cleanly."""
    return bool(_HAS_QT_MULTIMEDIA)


def is_qt_multimedia_widgets_supported() -> bool:
    """Return True when PySide6.QtMultimediaWidgets imported cleanly."""
    return bool(_HAS_QT_MULTIMEDIA_WIDGETS)


def has_audio_output_device() -> bool:
    """Return True if at least one physical/virtual Qt audio output device exists."""
    if _is_headless_platform() or not _HAS_QT_MULTIMEDIA or QMediaDevices is None or QCoreApplication.instance() is None:
        return False
    try:
        return bool(QMediaDevices.audioOutputs())
    except Exception:
        return False


def _dispose_qt_player(player: Any, audio_output: Any = None, video_widget: Any = None) -> None:
    """Safely stop, detach, and schedule deferred deletion for a QMediaPlayer and its outputs."""
    if player is not None:
        try:
            player.stop()
        except Exception:
            pass
        try:
            player.setSource(QUrl())
        except Exception:
            pass
        try:
            player.setParent(None)
        except Exception:
            pass
        try:
            player.deleteLater()
        except Exception:
            pass
    if audio_output is not None:
        try:
            audio_output.setParent(None)
        except Exception:
            pass
        try:
            audio_output.deleteLater()
        except Exception:
            pass
    if video_widget is not None:
        try:
            video_widget.hide()
            video_widget.setParent(None)
            video_widget.deleteLater()
        except Exception:
            pass


def get_poster_cache_path(video_path: str) -> str:
    """Return deterministic JPEG poster path for a local video file."""
    poster_dir = os.path.join(tempfile.gettempdir(), "HyperSetTools", "posters")
    os.makedirs(poster_dir, exist_ok=True)
    try:
        st = os.stat(video_path)
        payload = f"{os.path.abspath(video_path)}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")
    except OSError:
        payload = os.path.abspath(video_path).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:24]
    return os.path.join(poster_dir, f"{digest}.jpg")


def extract_video_poster(video_path: str) -> Optional[str]:
    """Extract a cached JPEG poster frame using FFmpeg without blocking the GUI thread."""
    if not video_path or not os.path.isfile(video_path):
        return None
    try:
        if os.path.getsize(video_path) < 256:
            return None
    except OSError:
        return None

    out_path = get_poster_cache_path(video_path)
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 128:
        return out_path

    ffmpeg_bin = find_ffmpeg_binary()
    if not ffmpeg_bin or not os.path.exists(ffmpeg_bin):
        return None

    for seek_sec in ("0.5", "0"):
        try:
            res = run_silent(
                [
                    ffmpeg_bin,
                    "-y",
                    "-ss",
                    seek_sec,
                    "-i",
                    video_path,
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=320:-2",
                    "-q:v",
                    "5",
                    out_path,
                ],
                timeout=8,
            )
            if res.returncode == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 128:
                return out_path
        except Exception:
            pass
    return None


class NativeAudioPool(QObject):
    """Multi-voice looping audio pool powered by PySide6.QtMultimedia.

    Maintains 1..N logical audio slots while capping live ``QMediaPlayer`` +
    ``QAudioOutput`` instances to ``max_active_voices`` to avoid OS audio mixer
    exhaustion. Falls back cleanly to headless state tracking when QtMultimedia
    or audio output devices are unavailable.
    """

    state_changed = Signal()
    error_occurred = Signal(str)

    def __init__(
        self,
        count: int = 100,
        max_active_voices: int = DEFAULT_MAX_AUDIO_VOICES,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._count = max(1, min(MAX_NATIVE_AUDIO_COUNT, int(count)))
        self._max_active_voices = max(1, int(max_active_voices))
        self._source_path: str = ""
        self._volume_pct: int = 100
        self._loop_enabled: bool = True
        self._playing_slots: Set[int] = set()
        self._voices: Dict[int, Tuple[Any, Any]] = {}
        self._voice_order: List[int] = []
        self._disposed = False

    @property
    def player_count(self) -> int:
        return self._count

    @property
    def count(self) -> int:
        return self._count

    @property
    def source_path(self) -> str:
        return self._source_path

    @property
    def volume_pct(self) -> int:
        return self._volume_pct

    @property
    def loop_enabled(self) -> bool:
        return self._loop_enabled

    @property
    def max_active_voices(self) -> int:
        return self._max_active_voices

    def _can_create_qt_voice(self) -> bool:
        return (
            not self._disposed
            and bool(_HAS_QT_MULTIMEDIA)
            and QMediaPlayer is not None
            and QAudioOutput is not None
            and QCoreApplication.instance() is not None
            and has_audio_output_device()
            and bool(self._source_path)
            and os.path.isfile(self._source_path)
        )

    def _evict_voice(self, idx: int) -> None:
        pair = self._voices.pop(idx, None)
        if idx in self._voice_order:
            self._voice_order.remove(idx)
        if pair is not None:
            player, audio_out = pair
            _dispose_qt_player(player, audio_out)

    def _evict_all_voices(self) -> None:
        for idx in list(self._voices.keys()):
            self._evict_voice(idx)

    def _ensure_voice(self, idx: int) -> Optional[Tuple[Any, Any]]:
        if idx in self._voices:
            if idx in self._voice_order:
                self._voice_order.remove(idx)
            self._voice_order.append(idx)
            return self._voices[idx]

        if not self._can_create_qt_voice():
            return None

        while len(self._voices) >= self._max_active_voices and self._voice_order:
            paused_candidate = next((i for i in self._voice_order if i not in self._playing_slots), None)
            evict_idx = paused_candidate if paused_candidate is not None else self._voice_order[0]
            self._evict_voice(evict_idx)

        try:
            player = QMediaPlayer(self)
            audio_out = QAudioOutput(self)
            player.setAudioOutput(audio_out)
            audio_out.setVolume(max(0.0, min(1.0, self._volume_pct / 100.0)))
            loops = QMediaPlayer.Loops.Infinite if self._loop_enabled else QMediaPlayer.Loops.Once
            player.setLoops(loops)
            player.setSource(QUrl.fromLocalFile(self._source_path))
            self._voices[idx] = (player, audio_out)
            self._voice_order.append(idx)
            return player, audio_out
        except Exception as exc:
            self.error_occurred.emit(str(exc))
            return None

    def set_count(self, n: int) -> None:
        new_count = max(1, min(MAX_NATIVE_AUDIO_COUNT, int(n)))
        if new_count == self._count:
            return
        self._count = new_count
        self._playing_slots = {idx for idx in self._playing_slots if idx < new_count}
        for idx in [i for i in self._voices if i >= new_count]:
            self._evict_voice(idx)
        self.state_changed.emit()

    def set_source(self, path: str) -> None:
        self._source_path = str(path or "")
        self._playing_slots.clear()
        self._evict_all_voices()
        self.state_changed.emit()

    def set_volume(self, pct: int) -> None:
        self._volume_pct = max(0, min(100, int(pct)))
        vol = self._volume_pct / 100.0
        for player, audio_out in list(self._voices.values()):
            try:
                audio_out.setVolume(vol)
            except Exception:
                pass
        self.state_changed.emit()

    def set_loop(self, enabled: bool) -> None:
        self._loop_enabled = bool(enabled)
        if _HAS_QT_MULTIMEDIA and QMediaPlayer is not None:
            loops = QMediaPlayer.Loops.Infinite if self._loop_enabled else QMediaPlayer.Loops.Once
            for player, _ in list(self._voices.values()):
                try:
                    player.setLoops(loops)
                except Exception:
                    pass
        self.state_changed.emit()

    def _start_slot(self, idx: int) -> None:
        self._playing_slots.add(idx)
        pair = self._ensure_voice(idx)
        if pair is not None:
            player, _ = pair
            try:
                player.play()
            except Exception:
                pass

    def _pause_slot(self, idx: int) -> None:
        self._playing_slots.discard(idx)
        pair = self._voices.get(idx)
        if pair is not None:
            player, _ = pair
            try:
                player.pause()
            except Exception:
                pass

    def play_range(self, start_1based: int, end_1based: int) -> None:
        lo = max(1, int(start_1based))
        hi = min(self._count, int(end_1based))
        if lo > hi:
            return
        target_indices = list(range(lo - 1, hi))
        for idx in target_indices:
            self._playing_slots.add(idx)

        if self._can_create_qt_voice():
            # Only materialize up to max_active_voices live players without create-then-evict churn.
            keep_existing = [i for i in self._voice_order if i in self._playing_slots][-self._max_active_voices :]
            chosen: List[int] = list(keep_existing)
            chosen_set = set(chosen)
            for idx in target_indices:
                if len(chosen) >= self._max_active_voices:
                    break
                if idx not in chosen_set:
                    chosen.append(idx)
                    chosen_set.add(idx)
            for idx in list(self._voices.keys()):
                if idx not in chosen_set:
                    self._evict_voice(idx)
            for idx in chosen:
                pair = self._ensure_voice(idx)
                if pair is not None:
                    player, _ = pair
                    try:
                        player.play()
                    except Exception:
                        pass
        self.state_changed.emit()

    def pause_range(self, start_1based: int, end_1based: int) -> None:
        lo = max(1, int(start_1based))
        hi = min(self._count, int(end_1based))
        if lo > hi:
            return
        for idx in range(lo - 1, hi):
            self._pause_slot(idx)
        self.state_changed.emit()

    def play_all(self) -> None:
        self.play_range(1, self._count)

    def pause_all(self) -> None:
        self._playing_slots.clear()
        for player, _ in list(self._voices.values()):
            try:
                player.pause()
            except Exception:
                pass
        self.state_changed.emit()

    def toggle_slot(self, slot_1based: int) -> bool:
        idx = int(slot_1based) - 1
        if idx < 0 or idx >= self._count:
            return False
        if idx in self._playing_slots:
            self._pause_slot(idx)
            self.state_changed.emit()
            return False
        self._start_slot(idx)
        self.state_changed.emit()
        return True

    def is_playing(self, slot_1based: int) -> bool:
        idx = int(slot_1based) - 1
        return idx in self._playing_slots

    def playing_count(self) -> int:
        return len(self._playing_slots)

    def active_voice_count(self) -> int:
        return len(self._voices)

    def dispose(self) -> None:
        self._disposed = True
        self._playing_slots.clear()
        self._evict_all_voices()


class NativeAudioGridPanel(QWidget):
    """Lightweight interactive tile grid visualizing and controlling a NativeAudioPool."""

    def __init__(self, pool: NativeAudioPool, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.pool = pool
        self._dark = True
        self._message: str = "Browse an audio file to populate native QtMultimedia players."
        self._slot_buttons: List[QPushButton] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        self.lbl_summary = QLabel(self._message)
        self.lbl_summary.setStyleSheet("font-size: 12px; color: #94a3b8; font-weight: 600;")
        root.addWidget(self.lbl_summary)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self._container = QWidget()
        self._grid = QGridLayout(self._container)
        self._grid.setContentsMargins(4, 4, 4, 4)
        self._grid.setSpacing(8)
        self.scroll.setWidget(self._container)
        root.addWidget(self.scroll, 1)

        self.pool.state_changed.connect(self.refresh)
        self.refresh()

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = bool(dark)
        self.refresh()

    def show_message(self, message: str) -> None:
        self._message = message
        self.refresh()

    def _rebuild_buttons(self, count: int) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._slot_buttons.clear()

        cols = 5 if count >= 10 else max(1, min(5, count))
        for idx in range(count):
            btn = QPushButton(f"#{idx + 1}  ⏸ Paused")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(34)
            btn.clicked.connect(lambda _=False, s=idx + 1: self.pool.toggle_slot(s))
            self._grid.addWidget(btn, idx // cols, idx % cols)
            self._slot_buttons.append(btn)

    def refresh(self) -> None:
        count = self.pool.player_count
        src = self.pool.source_path
        if not src or not os.path.isfile(src):
            self.lbl_summary.setText(self._message)
            if self._slot_buttons:
                self._rebuild_buttons(0)
            return

        if len(self._slot_buttons) != count:
            self._rebuild_buttons(count)

        playing_n = self.pool.playing_count()
        voices_n = self.pool.active_voice_count()
        dev_note = "QtMultimedia active" if has_audio_output_device() else "Headless/No audio output device"
        self.lbl_summary.setText(
            f"Native Audio Pool • {os.path.basename(src)} • {playing_n}/{count} playing "
            f"• {voices_n}/{self.pool.max_active_voices} live voices ({dev_note})"
        )

        active_bg = "#0ea5e9" if self._dark else "#0284c7"
        idle_bg = "#161e2e" if self._dark else "#ffffff"
        idle_fg = "#cbd5e1" if self._dark else "#1e293b"
        idle_border = "#28354d" if self._dark else "#cbd5e1"

        for idx, btn in enumerate(self._slot_buttons):
            playing = self.pool.is_playing(idx + 1)
            btn.setText(f"#{idx + 1}  {'▶ Playing' if playing else '⏸ Paused'}")
            if playing:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {active_bg}; color: #ffffff; border: 1px solid #38bdf8; "
                    f"border-radius: 6px; padding: 4px 8px; font-weight: 600; text-align: left; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {idle_bg}; color: {idle_fg}; border: 1px solid {idle_border}; "
                    f"border-radius: 6px; padding: 4px 8px; text-align: left; }}"
                )


class NativeVideoTilePanel(QWidget):
    """Responsive native Qt6 video & poster/URL tile grid for VL1 ARM64/non-WebEngine parity."""

    def __init__(
        self,
        max_live_players: int = DEFAULT_MAX_LIVE_VIDEO_PLAYERS,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._max_live_players = max(1, int(max_live_players))
        self._dark = True
        self._is_playing = False
        self._repeat_all = False
        self._muted_all = False
        self._playback_rate = 1.0
        self._sync_position_pct = 0.0
        self._tile_count = 0
        self._show_urls = True
        self._tiles: List[QFrame] = []
        self._players: List[Tuple[Any, Any, Any]] = []  # (QMediaPlayer, QAudioOutput, QVideoWidget)
        self._card_players: Dict[QFrame, Tuple[Any, Any, Any]] = {}
        self._poster_labels: Dict[str, List[QLabel]] = {}
        self._poster_runner = WorkerTaskRunner(self)
        self._disposed = False

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        self.lbl_stats = QLabel("Native Video Grid Ready (Pick video or URL to load tiles)")
        self.lbl_stats.setStyleSheet("font-size: 12px; color: #94a3b8; font-weight: 600;")
        root.addWidget(self.lbl_stats)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self._container = QWidget()
        self._grid = QGridLayout(self._container)
        self._grid.setContentsMargins(4, 4, 4, 4)
        self._grid.setSpacing(10)
        self.scroll.setWidget(self._container)
        root.addWidget(self.scroll, 1)

    @property
    def tile_count(self) -> int:
        return self._tile_count

    @property
    def rendered_tile_count(self) -> int:
        return len(self._tiles)

    @property
    def live_player_count(self) -> int:
        return len(self._players)

    @property
    def is_playing(self) -> bool:
        return self._is_playing

    @staticmethod
    def _normalize_entry(raw: Any) -> Optional[Dict[str, Any]]:
        if isinstance(raw, str):
            val = raw.strip()
            if not val:
                return None
            if val.startswith(("http://", "https://")):
                yt = extract_youtube_info(val)
                return {
                    "kind": "url",
                    "source": val,
                    "title": f"YouTube ({yt['id']})" if yt else val,
                    "youtube_id": yt["id"] if yt else "",
                    "start_seconds": yt["start_seconds"] if yt else 0,
                }
            return {
                "kind": "local",
                "source": val,
                "title": os.path.basename(val) or val,
                "youtube_id": "",
                "start_seconds": 0,
            }

        if isinstance(raw, dict):
            kind = str(raw.get("type") or raw.get("kind") or "").lower()
            source = str(raw.get("path") or raw.get("url") or raw.get("source") or raw.get("value") or "").strip()
            if not source:
                return None
            if kind not in ("local", "url"):
                kind = "url" if source.startswith(("http://", "https://")) else "local"
            yt = extract_youtube_info(source) if kind == "url" else None
            return {
                "kind": kind,
                "source": source,
                "title": str(raw.get("title") or (f"YouTube ({yt['id']})" if yt else os.path.basename(source) or source)),
                "youtube_id": yt["id"] if yt else "",
                "start_seconds": yt["start_seconds"] if yt else 0,
            }
        return None

    def _clear_players_and_tiles(self) -> None:
        for player, audio_out, video_widget in self._players:
            _dispose_qt_player(player, audio_out, video_widget)
        self._players.clear()
        self._card_players.clear()
        self._poster_labels.clear()

        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._tiles.clear()
        self._is_playing = False

    def clear(self, message: str = "Grid cleared — select a video or paste a URL above.") -> None:
        self._clear_players_and_tiles()
        self._tile_count = 0
        self.lbl_stats.setText(message)

    def _compute_cols(self, tile_count: int, cols: Optional[int]) -> int:
        if cols is not None and int(cols) > 0:
            return int(cols)
        if tile_count <= 1:
            return 1
        if tile_count <= 4:
            return 2
        if tile_count <= 9:
            return 3
        return 4

    def _can_create_live_video_slot(self, entry: Dict[str, Any], slot_idx: int) -> bool:
        return (
            not self._disposed
            and not _is_headless_platform()
            and entry["kind"] == "local"
            and len(self._players) < self._max_live_players
            and bool(_HAS_QT_MULTIMEDIA)
            and bool(_HAS_QT_MULTIMEDIA_WIDGETS)
            and QMediaPlayer is not None
            and QAudioOutput is not None
            and QVideoWidget is not None
            and QCoreApplication.instance() is not None
            and os.path.isfile(entry["source"])
        )

    def _request_poster_for(self, video_path: str) -> None:
        cached = get_poster_cache_path(video_path)
        if os.path.isfile(cached) and os.path.getsize(cached) > 128:
            self._apply_poster_pixmap(video_path, cached)
            return
        self._poster_runner.submit(
            extract_video_poster,
            video_path,
            on_result=lambda poster, src=video_path: self._apply_poster_pixmap(src, poster),
        )

    def _apply_poster_pixmap(self, video_path: str, poster_path: Optional[str]) -> None:
        if self._disposed or not poster_path or not os.path.isfile(poster_path):
            return
        pm = QPixmap(poster_path)
        if pm.isNull():
            return
        scaled = pm.scaled(300, 165, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        for lbl in self._poster_labels.get(video_path, []):
            try:
                lbl.setPixmap(scaled)
                lbl.setText("")
            except RuntimeError:
                pass

    def _open_external_url(self, url: str) -> None:
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _remove_tile(self, card: QFrame) -> None:
        player_tuple = self._card_players.pop(card, None)
        if player_tuple is not None:
            if player_tuple in self._players:
                self._players.remove(player_tuple)
            _dispose_qt_player(*player_tuple)
        if card in self._tiles:
            self._tiles.remove(card)
        self._grid.removeWidget(card)
        card.hide()
        card.setParent(None)
        card.deleteLater()
        self._tile_count = max(0, self._tile_count - 1)
        self.lbl_stats.setText(
            f"Tiles: {self._tile_count} • Active QtMultimedia decoders: {len(self._players)}/{self._max_live_players}"
        )

    def load_grid(
        self,
        entries: Sequence[Any],
        count: Optional[int] = None,
        cols: Optional[int] = None,
        show_urls: bool = True,
    ) -> None:
        self._clear_players_and_tiles()
        self._show_urls = bool(show_urls)

        normalized = [n for n in (self._normalize_entry(e) for e in (entries or [])) if n is not None]
        if not normalized:
            self._tile_count = 0
            self.lbl_stats.setText("No media entries to display.")
            return

        total = len(normalized) if count is None else max(0, int(count))
        self._tile_count = total
        if total == 0:
            self.lbl_stats.setText("Tiles: 0")
            return

        render_count = min(total, MAX_RENDERED_VIDEO_TILES)
        col_count = self._compute_cols(render_count, cols)
        poster_sources_needed: Set[str] = set()

        for i in range(render_count):
            entry = normalized[i % len(normalized)]
            card = QFrame(self._container)
            card.setObjectName("Card")
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(8, 8, 8, 8)
            cl.setSpacing(6)

            if self._can_create_live_video_slot(entry, i):
                try:
                    vw = QVideoWidget(card)
                    vw.setMinimumHeight(150)
                    vw.setMaximumHeight(180)
                    cl.addWidget(vw)
                    player = QMediaPlayer(card)
                    audio_out = QAudioOutput(card)
                    audio_out.setMuted(self._muted_all)
                    player.setAudioOutput(audio_out)
                    player.setVideoOutput(vw)
                    loops = QMediaPlayer.Loops.Infinite if self._repeat_all else QMediaPlayer.Loops.Once
                    player.setLoops(loops)
                    if hasattr(player, "setPlaybackRate"):
                        player.setPlaybackRate(self._playback_rate)
                    player.setSource(QUrl.fromLocalFile(entry["source"]))
                    player_tuple = (player, audio_out, vw)
                    self._players.append(player_tuple)
                    self._card_players[card] = player_tuple
                except Exception:
                    poster_lbl = self._build_poster_label(card, entry, i)
                    cl.addWidget(poster_lbl)
                    if entry["kind"] == "local":
                        self._poster_labels.setdefault(entry["source"], []).append(poster_lbl)
                        poster_sources_needed.add(entry["source"])
            elif entry["kind"] == "url":
                url_box = self._build_url_tile_body(card, entry, i, show_urls=self._show_urls)
                cl.addWidget(url_box)
            else:
                poster_lbl = self._build_poster_label(card, entry, i)
                cl.addWidget(poster_lbl)
                self._poster_labels.setdefault(entry["source"], []).append(poster_lbl)
                poster_sources_needed.add(entry["source"])

            foot = QHBoxLayout()
            foot_lbl = QLabel(f"#{i + 1} • {entry['title']}")
            foot_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
            foot.addWidget(foot_lbl, 1)

            if self._show_urls and entry["kind"] == "local":
                path_lbl = QLabel(os.path.basename(entry["source"]))
                path_lbl.setStyleSheet("font-size: 10px; color: #94a3b8;")
                foot.addWidget(path_lbl)

            btn_rm = QPushButton("Remove")
            btn_rm.setObjectName("DangerBtn")
            btn_rm.setStyleSheet("font-size: 11px; padding: 3px 8px;")
            btn_rm.clicked.connect(lambda _=False, c=card: self._remove_tile(c))
            foot.addWidget(btn_rm)
            cl.addLayout(foot)

            self._grid.addWidget(card, i // col_count, i % col_count)
            self._tiles.append(card)

        for src in poster_sources_needed:
            self._request_poster_for(src)

        cap_note = ""
        if total > render_count:
            cap_note = f" (showing first {render_count} tiles)"
        self.lbl_stats.setText(
            f"Native Grid: {total} tiles{cap_note} • Live QtMultimedia decoders: "
            f"{len(self._players)}/{self._max_live_players}"
        )

    def _build_poster_label(self, parent: QWidget, entry: Dict[str, Any], idx: int) -> QLabel:
        lbl = QLabel(parent)
        lbl.setMinimumHeight(150)
        lbl.setMaximumHeight(180)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setWordWrap(True)
        bg = "#070b14" if self._dark else "#e2e8f0"
        fg = "#94a3b8" if self._dark else "#334155"
        lbl.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 6px; padding: 8px; font-size: 12px;"
        )
        lbl.setText(f"🎬 Poster Tile #{idx + 1}\n{entry['title']}")
        return lbl

    def _build_url_tile_body(
        self, parent: QWidget, entry: Dict[str, Any], idx: int, show_urls: bool
    ) -> QFrame:
        box = QFrame(parent)
        box.setMinimumHeight(150)
        box.setMaximumHeight(180)
        bg = "#070b14" if self._dark else "#f1f5f9"
        fg = "#e2e8f0" if self._dark else "#1e293b"
        box.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 6px;")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.setSpacing(6)
        bl.addStretch()

        badge = f"📺 YouTube #{idx + 1}" if entry.get("youtube_id") else f"🌐 Web Video #{idx + 1}"
        if entry.get("start_seconds"):
            badge += f" • @{entry['start_seconds']}s"
        lbl_badge = QLabel(badge)
        lbl_badge.setAlignment(Qt.AlignCenter)
        lbl_badge.setStyleSheet("font-size: 13px; font-weight: 700; color: #38bdf8;")
        bl.addWidget(lbl_badge)

        if show_urls:
            lbl_url = QLabel(entry["source"])
            lbl_url.setAlignment(Qt.AlignCenter)
            lbl_url.setWordWrap(True)
            lbl_url.setStyleSheet("font-size: 11px; color: #94a3b8;")
            bl.addWidget(lbl_url)

        btn_open = QPushButton("🌐 Open in Browser")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.clicked.connect(lambda _=False, u=entry["source"]: self._open_external_url(u))
        bl.addWidget(btn_open, 0, Qt.AlignCenter)
        bl.addStretch()
        return box

    def play_all(self) -> None:
        self._is_playing = True
        for player, _, _ in self._players:
            try:
                player.play()
            except Exception:
                pass

    def pause_all(self) -> None:
        self._is_playing = False
        for player, _, _ in self._players:
            try:
                player.pause()
            except Exception:
                pass

    def set_repeat_all(self, enabled: bool) -> None:
        self._repeat_all = bool(enabled)
        if _HAS_QT_MULTIMEDIA and QMediaPlayer is not None:
            loops = QMediaPlayer.Loops.Infinite if self._repeat_all else QMediaPlayer.Loops.Once
            for player, _, _ in self._players:
                try:
                    player.setLoops(loops)
                except Exception:
                    pass

    def set_muted_all(self, muted: bool) -> None:
        self._muted_all = bool(muted)
        for _, audio_out, _ in self._players:
            try:
                audio_out.setMuted(self._muted_all)
            except Exception:
                pass

    def set_playback_rate(self, rate: float) -> None:
        from core.vl1_engine import clamp_playback_rate

        self._playback_rate = clamp_playback_rate(rate)
        for player, _, _ in self._players:
            try:
                if hasattr(player, "setPlaybackRate"):
                    player.setPlaybackRate(self._playback_rate)
            except Exception:
                pass

    def set_position_pct(self, pct: float) -> None:
        from core.vl1_engine import clamp_sync_position_pct

        self._sync_position_pct = clamp_sync_position_pct(pct)
        for player, _, _ in self._players:
            try:
                if hasattr(player, "duration") and hasattr(player, "setPosition"):
                    dur = int(player.duration() or 0)
                    if dur > 0:
                        player.setPosition(int(dur * self._sync_position_pct / 100.0))
            except Exception:
                pass

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = bool(dark)

    def dispose(self) -> None:
        self._disposed = True
        self._clear_players_and_tiles()

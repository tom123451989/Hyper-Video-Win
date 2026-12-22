"""Tests for Task 3: Native QtMultimedia Backends (Loop100 & VL1 Windows ARM64 Parity)."""

from __future__ import annotations

import math
import os
import struct
import sys
import wave

import pytest
from PySide6.QtWidgets import QApplication, QPushButton, QStackedWidget

from core.database import JobDatabase
from core.local_media_server import LocalMediaServer


@pytest.fixture
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _write_test_wav(path: str, duration_sec: float = 0.25) -> str:
    sample_rate = 22050
    n_samples = int(sample_rate * duration_sec)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = math.sin(2.0 * math.pi * 440.0 * (i / sample_rate)) * 0.2
            frames.extend(struct.pack("<h", int(val * 32767)))
        wf.writeframes(bytes(frames))
    return path


def test_native_audio_pool_range_volume_loop_and_cap(qapp, tmp_path):
    from core.native_media_backend import NativeAudioPool

    wav_path = _write_test_wav(str(tmp_path / "tone.wav"))
    pool = NativeAudioPool(count=100, max_active_voices=16)
    try:
        assert pool.player_count == 100
        pool.set_source(wav_path)
        pool.set_volume(65)
        assert pool.volume_pct == 65
        pool.set_loop(True)
        assert pool.loop_enabled is True

        # Batch 1-10 (1-based inclusive)
        pool.play_range(1, 10)
        assert pool.playing_count() == 10
        assert pool.is_playing(1) is True
        assert pool.is_playing(10) is True
        assert pool.is_playing(11) is False
        assert pool.active_voice_count() <= 16

        # Batch 91-100 (1-based inclusive)
        pool.play_range(91, 100)
        assert pool.playing_count() == 20
        assert pool.is_playing(91) is True
        assert pool.is_playing(100) is True
        assert pool.active_voice_count() <= 16

        pool.pause_range(1, 10)
        assert pool.playing_count() == 10
        assert pool.is_playing(1) is False
        assert pool.is_playing(95) is True

        pool.play_all()
        assert pool.playing_count() == 100
        assert pool.active_voice_count() <= 16

        pool.set_count(25)
        assert pool.player_count == 25
        assert pool.playing_count() == 25

        pool.pause_all()
        assert pool.playing_count() == 0
    finally:
        pool.dispose()
        assert pool.active_voice_count() == 0


def test_native_audio_pool_graceful_without_qtmultimedia_or_audio_device(qapp, tmp_path, monkeypatch):
    import core.native_media_backend as nmb

    wav_path = _write_test_wav(str(tmp_path / "headless.wav"))

    # Case 1: No physical audio output devices
    monkeypatch.setattr(nmb, "has_audio_output_device", lambda: False)
    pool_no_dev = nmb.NativeAudioPool(count=20, max_active_voices=8)
    try:
        pool_no_dev.set_source(wav_path)
        pool_no_dev.play_range(1, 5)
        assert pool_no_dev.playing_count() == 5
        assert pool_no_dev.active_voice_count() == 0
        pool_no_dev.set_volume(40)
        pool_no_dev.pause_all()
        assert pool_no_dev.playing_count() == 0
    finally:
        pool_no_dev.dispose()

    # Case 2: QtMultimedia completely absent
    monkeypatch.setattr(nmb, "_HAS_QT_MULTIMEDIA", False)
    pool_no_qt = nmb.NativeAudioPool(count=12, max_active_voices=4)
    try:
        pool_no_qt.set_source(wav_path)
        pool_no_qt.play_all()
        assert pool_no_qt.playing_count() == 12
        assert pool_no_qt.active_voice_count() == 0
        pool_no_qt.pause_range(3, 6)
        assert pool_no_qt.playing_count() == 8
    finally:
        pool_no_qt.dispose()


def test_native_video_tile_panel_local_pool_poster_and_urls(qapp, tmp_path, monkeypatch):
    from core.native_media_backend import NativeVideoTilePanel
    import core.native_media_backend as nmb

    fake_mp4 = tmp_path / "clip.mp4"
    fake_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    panel = NativeVideoTilePanel(max_live_players=4)
    try:
        # 1. Load 10 local tiles with pool cap 4 -> 4 live players + 6 poster fallback tiles
        panel.load_grid([{"type": "local", "path": str(fake_mp4)}], count=10, cols=5, show_urls=True)
        assert panel.tile_count == 10
        assert panel.rendered_tile_count == 10
        assert panel.live_player_count <= 4
        panel.play_all()
        assert panel.is_playing is True
        panel.pause_all()
        assert panel.is_playing is False

        # Removing a live tile disposes its player cleanly
        prev_live = panel.live_player_count
        rm_btns = [b for b in panel.findChildren(QPushButton) if b.text() == "Remove"]
        assert len(rm_btns) == 10
        rm_btns[0].click()
        assert panel.tile_count == 9
        assert panel.rendered_tile_count == 9
        if prev_live > 0:
            assert panel.live_player_count == prev_live - 1

        # 2. Load URL entries with show_urls=True then show_urls=False
        panel.load_grid(
            [
                {"type": "url", "url": "https://youtu.be/dQw4w9WgXcQ?t=30"},
                {"type": "url", "url": "https://example.com/stream.mp4"},
            ],
            count=2,
            cols=2,
            show_urls=True,
        )
        assert panel.rendered_tile_count == 2
        open_btns = [b for b in panel.findChildren(QPushButton) if "Open" in b.text()]
        assert len(open_btns) == 2

        # 3. Graceful fallback when QtMultimediaWidgets is absent
        monkeypatch.setattr(nmb, "_HAS_QT_MULTIMEDIA_WIDGETS", False)
        panel.load_grid([str(fake_mp4)], count=3, cols=3, show_urls=False)
        assert panel.rendered_tile_count == 3
        assert panel.live_player_count == 0
    finally:
        panel.dispose()
        assert panel.live_player_count == 0


def test_loop100_workspace_native_fallback_and_toggle(qapp, tmp_path, monkeypatch):
    import gui.tab_loop100 as tab_loop100

    db = JobDatabase(str(tmp_path / "loop100_native.db"))
    srv = LocalMediaServer(db=db)
    wav_path = _write_test_wav(str(tmp_path / "chant.wav"))

    # Simulate non-WebEngine platform (e.g. Windows ARM64 / offscreen)
    monkeypatch.setattr(tab_loop100, "is_webengine_supported", lambda: False)
    ws = tab_loop100.Loop100Workspace(db=db, media_server=srv)
    try:
        assert hasattr(ws, "viewport")
        assert hasattr(ws, "engine")
        assert hasattr(ws, "native_pool")
        assert isinstance(ws.view_stack, QStackedWidget)
        assert ws.is_native_audio_active() is True
        assert ws.view_stack.currentWidget() is ws.native_panel

        ws.on_workspace_activated()
        ws.spin_count.setValue(30)
        ws.open_file(wav_path)
        assert ws.native_pool.source_path == wav_path
        assert ws.native_pool.player_count == 30

        ws.play_range(1, 10)
        assert ws.native_pool.playing_count() == 10
        ws.pause_range(1, 10)
        assert ws.native_pool.playing_count() == 0

        ws.play_all()
        assert ws.native_pool.playing_count() == 30
        ws.slider_vol.setValue(55)
        assert ws.native_pool.volume_pct == 55
        ws.btn_loop.setChecked(False)
        assert ws.native_pool.loop_enabled is False

        # Batch button click integration (1-10)
        play_1_10 = next(b for b in ws.findChildren(QPushButton) if b.text() == "▶ Play 1-10")
        pause_1_10 = next(b for b in ws.findChildren(QPushButton) if b.text() == "⏸ Pause 1-10")
        ws.pause_all()
        play_1_10.click()
        assert ws.native_pool.playing_count() == 10
        assert ws.native_pool.is_playing(1) and ws.native_pool.is_playing(10)
        pause_1_10.click()
        assert ws.native_pool.playing_count() == 0

        ws.set_theme("light")
        ws.set_theme("dark")
        ws.on_workspace_deactivated()
        assert ws.native_pool.playing_count() == 0
    finally:
        ws.dispose_workspace()
        srv.shutdown()
        db.close()

    # Also verify toggle when WebEngine IS supported
    db2 = JobDatabase(str(tmp_path / "loop100_web.db"))
    srv2 = LocalMediaServer(db=db2)
    monkeypatch.setattr(tab_loop100, "is_webengine_supported", lambda: True)
    ws2 = tab_loop100.Loop100Workspace(db=db2, media_server=srv2)
    try:
        assert ws2.is_native_audio_active() is False
        assert ws2.view_stack.currentWidget() is ws2.viewport
        ws2.chk_native_audio.setChecked(True)
        assert ws2.is_native_audio_active() is True
        assert ws2.view_stack.currentWidget() is ws2.native_panel
    finally:
        ws2.dispose_workspace()
        srv2.shutdown()
        db2.close()


def test_vl1_grid_workspace_native_fallback_for_local_and_urls(qapp, tmp_path, monkeypatch):
    import gui.tab_vl1_grid as tab_vl1

    db = JobDatabase(str(tmp_path / "vl1_native.db"))
    srv = LocalMediaServer(db=db)
    fake_mp4 = tmp_path / "sample.mp4"
    fake_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)

    monkeypatch.setattr(tab_vl1, "is_webengine_supported", lambda: False)
    ws = tab_vl1.Vl1GridWorkspace(db=db, media_server=srv)
    try:
        assert hasattr(ws, "viewport")
        assert hasattr(ws, "native_panel")
        assert isinstance(ws.view_stack, QStackedWidget)
        assert ws.view_stack.currentWidget() is ws.native_panel

        ws.on_workspace_activated()
        ws.spin_count.setValue(6)
        ws.open_file(str(fake_mp4))
        assert ws.native_panel.tile_count == 6
        assert ws.native_panel.rendered_tile_count == 6

        ws.play_all()
        assert ws.native_panel.is_playing is True
        ws.pause_all()
        assert ws.native_panel.is_playing is False

        # URL fallback renders native URL tiles with external open button
        ws.open_file("https://youtu.be/dQw4w9WgXcQ?t=42")
        assert ws.native_panel.tile_count == 6
        open_btns = [b for b in ws.native_panel.findChildren(QPushButton) if "Open" in b.text()]
        assert len(open_btns) == 6

        ws._on_clear()
        assert ws.native_panel.rendered_tile_count == 0
    finally:
        ws.dispose_workspace()
        srv.shutdown()
        db.close()

    # When WebEngine IS supported, HostedWebViewport remains default
    db2 = JobDatabase(str(tmp_path / "vl1_web.db"))
    srv2 = LocalMediaServer(db=db2)
    monkeypatch.setattr(tab_vl1, "is_webengine_supported", lambda: True)
    ws2 = tab_vl1.Vl1GridWorkspace(db=db2, media_server=srv2)
    try:
        assert ws2.view_stack.currentWidget() is ws2.viewport
    finally:
        ws2.dispose_workspace()
        srv2.shutdown()
        db2.close()


def test_native_backends_live_player_cap_and_cleanup_deterministic(qapp, tmp_path, monkeypatch):
    """Deterministically exercise live QMediaPlayer/QAudioOutput/QVideoWidget voice caps."""
    import core.native_media_backend as nmb
    from PySide6.QtWidgets import QWidget

    created_players = []
    created_outputs = []

    class _FakeLoops:
        Infinite = -1
        Once = 1

    class _FakeMediaPlayer:
        Loops = _FakeLoops

        def __init__(self, parent=None):
            self.parent_obj = parent
            self.audio_out = None
            self.video_out = None
            self.loops = None
            self.source = None
            self.state = "stopped"
            created_players.append(self)

        def setAudioOutput(self, ao):
            self.audio_out = ao

        def setVideoOutput(self, vw):
            self.video_out = vw

        def setLoops(self, val):
            self.loops = val

        def setSource(self, url):
            self.source = url

        def play(self):
            self.state = "playing"

        def pause(self):
            self.state = "paused"

        def stop(self):
            self.state = "stopped"

        def setParent(self, p):
            self.parent_obj = p

        def deleteLater(self):
            self.state = "deleted"

    class _FakeAudioOutput:
        def __init__(self, parent=None):
            self.parent_obj = parent
            self.volume = 1.0
            self.muted = False
            created_outputs.append(self)

        def setVolume(self, v):
            self.volume = v

        def setMuted(self, m):
            self.muted = m

        def setParent(self, p):
            self.parent_obj = p

        def deleteLater(self):
            pass

    class _FakeVideoWidget(QWidget):
        pass

    monkeypatch.setattr(nmb, "_HAS_QT_MULTIMEDIA", True)
    monkeypatch.setattr(nmb, "_HAS_QT_MULTIMEDIA_WIDGETS", True)
    monkeypatch.setattr(nmb, "QMediaPlayer", _FakeMediaPlayer)
    monkeypatch.setattr(nmb, "QAudioOutput", _FakeAudioOutput)
    monkeypatch.setattr(nmb, "QVideoWidget", _FakeVideoWidget)
    monkeypatch.setattr(nmb, "_is_headless_platform", lambda: False)
    monkeypatch.setattr(nmb, "has_audio_output_device", lambda: True)

    wav_path = _write_test_wav(str(tmp_path / "live.wav"))
    pool = nmb.NativeAudioPool(count=20, max_active_voices=4)
    try:
        pool.set_source(wav_path)
        pool.set_volume(60)
        pool.set_loop(True)
        pool.play_all()
        assert pool.playing_count() == 20
        assert pool.active_voice_count() == 4
        assert len(created_players) == 4
        assert all(p.loops == -1 and p.state == "playing" for p in created_players)
        assert all(abs(ao.volume - 0.6) < 1e-6 for ao in created_outputs)

        pool.set_loop(False)
        assert all(p.loops == 1 for p in created_players)
        pool.pause_all()
        assert all(p.state == "paused" for p in created_players)
    finally:
        pool.dispose()
        assert all(p.state == "deleted" for p in created_players)

    fake_mp4 = tmp_path / "live_vid.mp4"
    fake_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    panel = nmb.NativeVideoTilePanel(max_live_players=3)
    try:
        panel.load_grid([{"type": "local", "path": str(fake_mp4)}], count=5, cols=3, show_urls=True)
        assert panel.live_player_count == 3
        assert panel.rendered_tile_count == 5
        panel.play_all()
        panel.set_muted_all(True)
        panel.set_repeat_all(True)
        rm_btns = [b for b in panel.findChildren(QPushButton) if b.text() == "Remove"]
        rm_btns[0].click()
        assert panel.live_player_count == 2
        assert panel.rendered_tile_count == 4
    finally:
        panel.dispose()
        assert panel.live_player_count == 0


def test_pyinstaller_spec_includes_qtmultimedia():
    spec_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "HyperVideoWin.spec")
    with open(spec_path, "r", encoding="utf-8") as fh:
        content = fh.read()
    assert "'PySide6.QtMultimedia'" in content
    assert "'PySide6.QtMultimediaWidgets'" in content
    assert "'core.native_media_backend'" in content

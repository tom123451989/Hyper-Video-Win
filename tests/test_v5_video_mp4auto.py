"""Tests for v5 Task 4: Pre-Queue Trim/Crop/Target-MB & MP4Auto Watch Auto-Pilot."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest
from PySide6.QtCore import QTimer


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app

from core.database import JobDatabase
from core.ffmpeg_engine import (
    VideoEngine,
    build_crop_filter,
    compute_target_video_bitrate_kbps,
    extract_preview_thumbnail,
)
from core.hardware import HardwareManager
from core.mp4auto_engine import MP4AutoEngine, MP4FolderWatcher
from core.process_utils import find_ffmpeg_binary, get_silent_flags


def _make_sample_mp4(path: str | Path, duration: float = 4.0, size: str = "320x240") -> str:
    ffmpeg_bin = find_ffmpeg_binary("ffmpeg")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size={size}:rate=25",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        str(path),
    ]
    flags, si = get_silent_flags()
    res = subprocess.run(cmd, capture_output=True, creationflags=flags, startupinfo=si)
    assert res.returncode == 0, res.stderr.decode(errors="ignore")
    return str(path)


def test_compute_target_video_bitrate_kbps():
    # 25 MB over 60s with 128 kbps audio -> (25 * 8192 / 60) - 128 = 3285 kbps
    kbps = compute_target_video_bitrate_kbps(25.0, 60.0, audio_kbps=128)
    assert 3200 <= kbps <= 3400

    # 0 or negative target MB means disabled (use CRF/CQ)
    assert compute_target_video_bitrate_kbps(0.0, 60.0) == 0
    assert compute_target_video_bitrate_kbps(-5.0, 60.0) == 0

    # Very small MB / long duration clamps to min_video_kbps
    assert compute_target_video_bitrate_kbps(0.5, 600.0, audio_kbps=128, min_video_kbps=120) == 120

    # Zero audio bitrate gives full budget to video
    kbps_no_audio = compute_target_video_bitrate_kbps(10.0, 10.0, audio_kbps=0)
    assert kbps_no_audio > compute_target_video_bitrate_kbps(10.0, 10.0, audio_kbps=192)


def test_build_speedup_command_trim_crop_target_bitrate():
    engine = VideoEngine(ffmpeg_bin="ffmpeg", ffprobe_bin="ffprobe")
    cmd, in_win, out_dur = engine.build_speedup_command(
        input_file="input.mp4",
        output_file="out.mp4",
        speed_factor=2.0,
        codec="libx264",
        preset="fast",
        crf=23,
        include_audio=True,
        input_duration_sec=20.0,
        options={
            "trim_start_sec": 2.5,
            "trim_end_sec": 12.5,
            "crop_preset": "16:9",
            "target_size_mb": 10.0,
        },
    )

    assert in_win == pytest.approx(10.0)
    assert out_dur == pytest.approx(5.0)
    assert "-ss" in cmd
    assert cmd[cmd.index("-ss") + 1] == "2.5"
    assert "-to" in cmd
    assert cmd[cmd.index("-to") + 1] == "12.5"
    assert cmd.index("-ss") < cmd.index("-i")
    assert cmd.index("-to") < cmd.index("-i")

    vf_idx = cmd.index("-filter:v")
    vf_val = cmd[vf_idx + 1]
    assert "setpts=PTS/2.0" in vf_val
    assert "crop=" in vf_val

    assert "-b:v" in cmd
    assert "-maxrate" in cmd
    assert "-bufsize" in cmd
    assert "-crf" not in cmd

    # Round 2 must NOT re-apply trim or crop
    cmd_r2, _, _ = engine.build_speedup_command(
        input_file="joined_r1.mp4",
        output_file="out_r2.mp4",
        speed_factor=2.0,
        codec="libx264",
        input_duration_sec=10.0,
        round_idx=2,
        options={
            "trim_start_sec": 2.5,
            "trim_end_sec": 12.5,
            "crop_preset": "16:9",
        },
    )
    assert "-ss" not in cmd_r2
    assert "-to" not in cmd_r2
    assert "crop=" not in cmd_r2[cmd_r2.index("-filter:v") + 1]


def test_build_crop_filter_presets():
    assert build_crop_filter("none") is None
    assert build_crop_filter("") is None
    for preset in ("16:9", "9:16", "1:1", "4:3", "16:9 Landscape", "9:16 Vertical"):
        flt = build_crop_filter(preset)
        assert flt is not None and flt.startswith("crop=")


def test_execute_speedup_round_real_ffmpeg_trim_crop_bitrate(tmp_path):
    src = _make_sample_mp4(tmp_path / "src.mp4", duration=4.0, size="320x240")
    out = str(tmp_path / "trimmed_cropped.mp4")

    engine = VideoEngine()
    report = engine.execute_speedup_round(
        input_file=src,
        output_file=out,
        speed_factor=2.0,
        codec="libx264",
        preset="ultrafast",
        crf=28,
        include_audio=True,
        options={
            "trim_start_sec": 1.0,
            "trim_end_sec": 3.0,
            "crop_preset": "16:9",
            "target_size_mb": 0.5,
        },
    )
    assert report.is_valid, report.error_message
    details = engine.probe_video_details(out)
    assert details["width"] == 320
    assert details["height"] == 180
    assert 0.7 <= details["duration"] <= 1.35


def test_extract_preview_thumbnail(tmp_path):
    src = _make_sample_mp4(tmp_path / "thumb_src.mp4", duration=2.0, size="320x240")
    thumb_path = str(tmp_path / "nested" / "preview.jpg")
    ffmpeg_bin = find_ffmpeg_binary("ffmpeg")

    result_path = extract_preview_thumbnail(ffmpeg_bin, src, 0.75, thumb_path)
    assert result_path == thumb_path
    assert os.path.isfile(thumb_path)
    assert os.path.getsize(thumb_path) > 500

    with pytest.raises(FileNotFoundError):
        extract_preview_thumbnail(ffmpeg_bin, str(tmp_path / "missing.mp4"), 0.5, thumb_path)


def test_tab_queue_trim_crop_target_mb_and_presets(qapp, tmp_path):
    from gui.tab_queue import TabQueue

    db = JobDatabase(str(tmp_path / "queue_v5.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    tq = TabQueue(db, hw)
    try:
        sample = _make_sample_mp4(tmp_path / "clip.mp4", duration=2.0)
        tq.set_selected_input_files([sample])

        assert hasattr(tq, "spin_trim_start")
        assert hasattr(tq, "spin_trim_end")
        assert hasattr(tq, "combo_crop_preset")
        assert hasattr(tq, "spin_target_mb")
        assert hasattr(tq, "lbl_target_bitrate_hint")
        assert hasattr(tq, "btn_preview_frame")
        assert hasattr(tq, "lbl_preview_thumb")

        # Default target MB = 0 -> CRF mode hint
        assert "crf" in tq.lbl_target_bitrate_hint.text().lower()

        tq.spin_trim_start.setValue(1.5)
        tq.spin_trim_end.setValue(11.5)
        idx_916 = tq.combo_crop_preset.findData("9:16")
        assert idx_916 >= 0
        tq.combo_crop_preset.setCurrentIndex(idx_916)
        tq.spin_target_mb.setValue(15.0)
        qapp.processEvents()

        assert "kbps" in tq.lbl_target_bitrate_hint.text().lower()

        payload = tq.build_job_payload(sample, str(tmp_path))
        assert payload["trim_start_sec"] == pytest.approx(1.5)
        assert payload["trim_end_sec"] == pytest.approx(11.5)
        assert payload["crop_preset"] == "9:16"
        assert payload["target_size_mb"] == pytest.approx(15.0)

        pid = tq.save_current_preset("Reels 15MB")
        # Reset controls and verify apply_preset_by_id restores all 4 fields
        tq.spin_trim_start.setValue(0.0)
        tq.spin_trim_end.setValue(0.0)
        tq.combo_crop_preset.setCurrentIndex(0)
        tq.spin_target_mb.setValue(0.0)

        assert tq.apply_preset_by_id(pid) is True
        assert tq.spin_trim_start.value() == pytest.approx(1.5)
        assert tq.spin_trim_end.value() == pytest.approx(11.5)
        assert tq.combo_crop_preset.currentData() == "9:16"
        assert tq.spin_target_mb.value() == pytest.approx(15.0)

        # Direct apply_preset dict API
        tq.apply_preset({
            "trim_start_sec": 0.5,
            "trim_end_sec": 4.0,
            "crop_preset": "1:1",
            "target_size_mb": 8.0,
        })
        assert tq.spin_trim_start.value() == pytest.approx(0.5)
        assert tq.spin_trim_end.value() == pytest.approx(4.0)
        assert tq.combo_crop_preset.currentData() == "1:1"
        assert tq.spin_target_mb.value() == pytest.approx(8.0)

        # Async preview frame button updates thumbnail pixmap off GUI thread
        tq.btn_preview_frame.click()
        deadline = time.time() + 10.0
        while time.time() < deadline:
            qapp.processEvents()
            pm = tq.lbl_preview_thumb.pixmap()
            if pm is not None and not pm.isNull():
                break
            time.sleep(0.05)
        pm = tq.lbl_preview_thumb.pixmap()
        assert pm is not None and not pm.isNull()
    finally:
        tq.close()
        db.close()


def test_mp4_folder_watcher_skips_growing_and_locked_files(tmp_path, monkeypatch):
    watcher = MP4FolderWatcher()
    f1 = tmp_path / "SSH1.mp4"
    f2 = tmp_path / "SSH2.mp4"
    f1.write_bytes(b"a" * 100)
    f2.write_bytes(b"b" * 100)

    # Tick 1: first observation records snapshots, does not trigger yet
    res1 = watcher.poll(tmp_path, "SSH")
    assert res1.should_trigger is False
    assert res1.stable_paths == []

    # Grow f2 before Tick 2
    f2.write_bytes(b"b" * 250)
    res2 = watcher.poll(tmp_path, "SSH")
    assert [p.name for p in res2.stable_paths] == ["SSH1.mp4"]
    assert "SSH2.mp4" in res2.skipped_unstable
    assert res2.should_trigger is False  # only 1 stable file so far

    # Tick 3: both files stable -> triggers
    res3 = watcher.poll(tmp_path, "SSH")
    assert [p.name for p in res3.stable_paths] == ["SSH1.mp4", "SSH2.mp4"]
    assert res3.should_trigger is True

    # Tick 4: no new clips arrived -> does not re-trigger
    res4 = watcher.poll(tmp_path, "SSH")
    assert res4.should_trigger is False

    # Add f3 as locked file (OSError on open) and verify it is skipped cleanly
    f3 = tmp_path / "SSH3.mp4"
    f3.write_bytes(b"c" * 120)
    orig_open = open

    def _mock_open(file, *args, **kwargs):
        if Path(file).name == "SSH3.mp4":
            raise PermissionError("locked by writer")
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", _mock_open)
    res5 = watcher.poll(tmp_path, "SSH")
    assert "SSH3.mp4" in res5.skipped_unstable
    assert res5.should_trigger is False


def test_mp4auto_workspace_watch_autopilot(qapp, tmp_path, monkeypatch):
    from gui.tab_mp4auto import MP4AutoWorkspace, MP4AutoWorker

    db = JobDatabase(str(tmp_path / "mp4auto_v5.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    src_dir = tmp_path / "watch_in"
    src_dir.mkdir()

    ws = MP4AutoWorkspace(hardware_mgr=hw, db=db)
    try:
        # Default poll interval is 5s
        assert ws.spin_watch_interval_sec.value() == 5
        assert ws.chk_auto_watch.isChecked() is False

        ws.folder_edit.setText(str(src_dir))
        ws.prefix_edit.setText("SSH")
        ws.spin_watch_interval_sec.setValue(6)
        ws.set_watch_mode(True)
        qapp.processEvents()

        assert ws.chk_auto_watch.isChecked() is True
        assert ws._watch_timer.isActive() is True
        assert ws._watch_timer.interval() == 6000
        assert db.get_setting("mp4auto_watch_enabled") == "1"
        assert db.get_setting("mp4auto_watch_interval") == "6"

        # Verify persistence reload into a fresh workspace
        ws2 = MP4AutoWorkspace(hardware_mgr=hw, db=db)
        try:
            assert ws2.chk_auto_watch.isChecked() is True
            assert ws2.spin_watch_interval_sec.value() == 6
            assert ws2._watch_timer.isActive() is True
        finally:
            ws2.dispose_workspace()

        # Verify cross-tick stability + automatic MP4AutoWorker launch
        f1 = src_dir / "SSH1.mp4"
        f2 = src_dir / "SSH2.mp4"
        f1.write_bytes(b"clip1_data")
        f2.write_bytes(b"clip2_data")

        launched_workers: List[Dict[str, Any]] = []

        def _fake_run_cumulative(self, **kwargs):
            launched_workers.append(kwargs)
            return []

        monkeypatch.setattr(MP4AutoEngine, "run_cumulative_processing", _fake_run_cumulative)

        # Tick 1: records initial sizes -> does not launch yet
        ws._watch_tick()
        qapp.processEvents()
        assert len(launched_workers) == 0

        # Modify f2 -> still growing -> skipped, no launch
        f2.write_bytes(b"clip2_data_growing")
        ws._watch_tick()
        qapp.processEvents()
        assert len(launched_workers) == 0

        # Tick 3: both clips unchanged across tick -> launches MP4AutoWorker
        assert issubclass(MP4AutoWorker, object)
        ws._watch_tick()
        deadline = time.time() + 5.0
        while time.time() < deadline and len(launched_workers) == 0:
            qapp.processEvents()
            time.sleep(0.02)

        assert len(launched_workers) == 1
        assert launched_workers[0]["prefix"] == "SSH"

        # If _is_running is True, another new stable clip must NOT launch a concurrent worker
        ws._is_running = True
        f3 = src_dir / "SSH3.mp4"
        f3.write_bytes(b"clip3_data")
        ws._watch_tick()
        ws._watch_tick()
        qapp.processEvents()
        assert len(launched_workers) == 1
    finally:
        ws.dispose_workspace()
        active_timers = [t for t in ws.findChildren(QTimer) if t.isActive()]
        assert active_timers == []
        db.close()


def test_job_database_and_scheduler_pass_trim_crop_target_mb(tmp_path, monkeypatch):
    from core.scheduler import JobScheduler

    db = JobDatabase(str(tmp_path / "sched_v5.db"))
    hw = HardwareManager(db=db, defer_probe=True)
    sched = JobScheduler(db=db, hardware_mgr=hw)
    src = tmp_path / "clip.mp4"
    _make_sample_mp4(src, duration=3.0)

    try:
        jid = db.create_job({
            "name": "trim_crop_mb_job",
            "input_file": str(src),
            "output_dir": str(tmp_path),
            "final_file": str(tmp_path / "final.mp4"),
            "speed_factor": 2.0,
            "join_times": 1,
            "full_repeats": 1,
            "trim_start_sec": 0.5,
            "trim_end_sec": 2.5,
            "crop_preset": "16:9",
            "target_size_mb": 4.0,
        })
        loaded = db.get_job(jid)
        assert loaded is not None
        assert loaded["trim_start_sec"] == pytest.approx(0.5)
        assert loaded["trim_end_sec"] == pytest.approx(2.5)
        assert loaded["crop_preset"] == "16:9"
        assert loaded["target_size_mb"] == pytest.approx(4.0)

        captured_calls: List[Dict[str, Any]] = []

        def _fake_exec_speedup(**kwargs):
            captured_calls.append(kwargs)
            raise RuntimeError("stop-after-capture")

        monkeypatch.setattr(sched.video_engine, "execute_speedup_round", _fake_exec_speedup)
        sched._execute_job(jid)
        assert len(captured_calls) == 1
        passed_job = captured_calls[0].get("job") or {}
        assert passed_job.get("trim_start_sec") == pytest.approx(0.5)
        assert passed_job.get("trim_end_sec") == pytest.approx(2.5)
        assert passed_job.get("crop_preset") == "16:9"
        assert passed_job.get("target_size_mb") == pytest.approx(4.0)
    finally:
        db.close()

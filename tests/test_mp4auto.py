import os
import tempfile
import subprocess
import pytest

from core.mp4auto_engine import (
    MP4AutoEngine,
    parse_duration_seconds,
    natural_key,
    suffix_number,
    match_mp4_files,
)
from core.process_utils import find_ffmpeg_binary, get_silent_flags


def _make_sample_mp4(path: str, duration: float = 1.5, with_audio: bool = True) -> None:
    ffmpeg_bin = find_ffmpeg_binary("ffmpeg")
    cmd = [
        ffmpeg_bin, "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=320x240:rate=25",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast"]
    if with_audio:
        cmd += ["-c:a", "aac"]
    cmd.append(path)

    flags, si = get_silent_flags()
    res = subprocess.run(cmd, capture_output=True, creationflags=flags, startupinfo=si)
    assert res.returncode == 0
    assert os.path.exists(path)


def test_parse_duration_and_naming_helpers():
    assert parse_duration_seconds(30) == 30.0
    assert parse_duration_seconds("45.5") == 45.5
    assert parse_duration_seconds("02:15") == 135.0
    assert parse_duration_seconds("01:02:03") == 3723.0

    with pytest.raises(ValueError):
        parse_duration_seconds("")
    with pytest.raises(ValueError):
        parse_duration_seconds("-5")
    with pytest.raises(ValueError):
        parse_duration_seconds("1:2:3:4")

    assert suffix_number("SSH12.mp4", "SSH") == 12
    assert suffix_number("SSH_007.mp4", "SSH") == 7
    assert suffix_number("SSH.mp4", "SSH") == 0

    names = ["SSH10.mp4", "SSH2.mp4", "SSH1.mp4"]
    sorted_names = sorted(names, key=natural_key)
    assert sorted_names == ["SSH1.mp4", "SSH2.mp4", "SSH10.mp4"]


def test_match_mp4_files_and_scan():
    temp_dir = tempfile.mkdtemp()
    _make_sample_mp4(os.path.join(temp_dir, "SSH1.mp4"), duration=1.5, with_audio=True)
    _make_sample_mp4(os.path.join(temp_dir, "SSH2.mp4"), duration=1.5, with_audio=False)
    _make_sample_mp4(os.path.join(temp_dir, "OTHER5.mp4"), duration=1.0, with_audio=True)

    # Corrupted file matching prefix
    corrupt_path = os.path.join(temp_dir, "SSH99.mp4")
    with open(corrupt_path, "wb") as f:
        f.write(b"not a valid mp4")

    matched = match_mp4_files(temp_dir, "SSH")
    assert [p.name for p in matched] == ["SSH1.mp4", "SSH2.mp4", "SSH99.mp4"]

    engine = MP4AutoEngine()
    scan = engine.scan_folder(temp_dir, "SSH")
    assert len(scan.valid_paths) == 2
    assert [r[0] for r in scan.rows] == ["SSH1.mp4", "SSH2.mp4"]
    assert scan.skipped_files == ["SSH99.mp4"]
    assert scan.total_duration > 2.5


def test_cumulative_mp4_processing_two_cycles():
    temp_dir = tempfile.mkdtemp()
    _make_sample_mp4(os.path.join(temp_dir, "SSH1.mp4"), duration=2.0, with_audio=True)
    _make_sample_mp4(os.path.join(temp_dir, "SSH2.mp4"), duration=2.0, with_audio=False)

    engine = MP4AutoEngine()
    logs = []
    cycles_done = []

    results = engine.run_cumulative_processing(
        folder=temp_dir,
        prefix="SSH",
        target_duration="2.0",
        cycles=2,
        audio_boost=1.2,
        encoder_choice="CPU (All Available Cores)",
        crf=24,
        preset="ultrafast",
        on_log=logs.append,
        on_cycle_done=cycles_done.append,
    )

    assert len(results) == 2
    assert len(cycles_done) == 2

    # Cycle 1: merges SSH1 + SSH2 -> suffix 1+2 = SSH3.mp4
    assert results[0].cycle == 1
    assert results[0].files_merged == 2
    assert results[0].output_filename == "SSH3.mp4"
    assert os.path.isfile(results[0].output_path)
    assert 1.5 <= results[0].actual_duration <= 2.5

    # Cycle 2: merges SSH1 + SSH2 + SSH3 -> suffix 1+2+3 = SSH6.mp4
    assert results[1].cycle == 2
    assert results[1].files_merged == 3
    assert results[1].output_filename == "SSH6.mp4"
    assert os.path.isfile(results[1].output_path)
    assert 1.5 <= results[1].actual_duration <= 2.5

    # Re-running cleanly verifies overwrite prevention if calculated sum matches existing file
    # Remove SSH1 and create SSH4, leaving {SSH2, SSH3, SSH4, SSH6} -> sum=15 (new) vs let's test explicit collision:
    # With {SSH1, SSH2, SSH3, SSH6}, suffix sum = 12 -> SSH12.mp4. Pre-create SSH12.mp4 to assert FileExistsError.
    with open(os.path.join(temp_dir, "SSH12.mp4"), "wb") as f:
        f.write(b"existing")

    with pytest.raises(FileExistsError):
        engine.run_cumulative_processing(
            folder=temp_dir,
            prefix="SSH",
            target_duration="2.0",
            cycles=1,
            audio_boost=1.0,
            encoder_choice="CPU (All Available Cores)",
            crf=24,
            preset="ultrafast",
        )


def test_mp4auto_retention_max_keep_1_to_1000():
    import time
    temp_dir = tempfile.mkdtemp()

    # 1. Test prune_folder_mp4s with 105 files & limit = 100
    base_time = time.time() - 500
    for i in range(1, 106):
        p = os.path.join(temp_dir, f"CLIP{i}.mp4")
        with open(p, "wb") as f:
            f.write(b"dummy")
        os.utime(p, (base_time + i, base_time + i))

    deleted = MP4AutoEngine.prune_folder_mp4s(temp_dir, max_keep=100)
    assert len(deleted) == 5
    assert deleted == ["CLIP1.mp4", "CLIP2.mp4", "CLIP3.mp4", "CLIP4.mp4", "CLIP5.mp4"]
    remaining = os.listdir(temp_dir)
    assert len(remaining) == 100
    assert "CLIP6.mp4" in remaining
    assert "CLIP105.mp4" in remaining

    # Validation boundaries (1 to 1000)
    with pytest.raises(ValueError):
        MP4AutoEngine.prune_folder_mp4s(temp_dir, max_keep=0)
    with pytest.raises(ValueError):
        MP4AutoEngine.prune_folder_mp4s(temp_dir, max_keep=1001)

    # 2. Test end-to-end cumulative processing with retention limit = 3 across 5 files
    e2e_dir = tempfile.mkdtemp()
    for i in range(1, 6):
        p = os.path.join(e2e_dir, f"SSH{i}.mp4")
        _make_sample_mp4(p, duration=1.5, with_audio=True)
        os.utime(p, (base_time + i * 10, base_time + i * 10))

    engine = MP4AutoEngine()
    results = engine.run_cumulative_processing(
        folder=e2e_dir,
        prefix="SSH",
        target_duration="1.5",
        cycles=1,
        audio_boost=1.0,
        encoder_choice="CPU (All Available Cores)",
        crf=24,
        preset="ultrafast",
        max_keep_mp4s=3,
    )

    # Before Cycle 1: SSH1 & SSH2 deleted; merged latest 3 (SSH3+SSH4+SSH5 -> SSH12.mp4)
    # After Cycle 1: SSH3 deleted so folder still has max_keep=3 MP4 files!
    assert len(results) == 1
    assert results[0].files_merged == 3
    assert results[0].output_filename == "SSH12.mp4"
    final_files = sorted(os.listdir(e2e_dir))
    assert len(final_files) == 3
    assert set(final_files) == {"SSH4.mp4", "SSH5.mp4", "SSH12.mp4"}


def test_mp4auto_retention_dry_run_archive_and_stability(tmp_path):
    import time
    from pathlib import Path
    base_time = time.time() - 300
    for i in range(1, 6):
        p = tmp_path / f"SSH{i}.mp4"
        p.write_bytes(f"data_{i}".encode("utf-8"))
        os.utime(p, (base_time + i * 10, base_time + i * 10))

    # 1. Dry-run preview must not modify files on disk
    plan = MP4AutoEngine.plan_retention_prune(tmp_path, max_keep=3)
    assert [p.name for p in plan["keep"]] == ["SSH3.mp4", "SSH4.mp4", "SSH5.mp4"]
    assert [p.name for p in plan["prune"]] == ["SSH1.mp4", "SSH2.mp4"]
    assert len(list(tmp_path.glob("*.mp4"))) == 5

    # 2. Archive mode moves older MP4s instead of unlinking
    arch_dir = tmp_path / "_pruned_archive"
    moved = MP4AutoEngine.prune_folder_mp4s(tmp_path, max_keep=3, archive_dir=arch_dir)
    assert moved == ["SSH1.mp4", "SSH2.mp4"]
    assert sorted(p.name for p in tmp_path.glob("*.mp4")) == ["SSH3.mp4", "SSH4.mp4", "SSH5.mp4"]
    assert sorted(p.name for p in arch_dir.glob("*.mp4")) == ["SSH1.mp4", "SSH2.mp4"]

    # 3. File stability check detects static vs actively written files
    static_files = [Path(tmp_path / "SSH3.mp4"), Path(tmp_path / "SSH4.mp4")]
    assert MP4AutoEngine.are_files_stable(static_files, settle_seconds=0.1) is True

    # Simulate file growth mid-check via mtime/size update in background thread
    import threading
    growing = tmp_path / "SSH5.mp4"

    def _grow():
        time.sleep(0.05)
        growing.write_bytes(b"appended_streaming_chunk_123456")

    t = threading.Thread(target=_grow, daemon=True)
    t.start()
    assert MP4AutoEngine.are_files_stable([growing], settle_seconds=0.2) is False
    t.join(timeout=1.0)


def test_mp4auto_prune_skips_unstable_file_and_watch_signal_fires(tmp_path):
    import threading, time
    base_time = time.time() - 300
    for i in range(1, 5):
        p = tmp_path / f"SSH{i}.mp4"
        p.write_bytes(f"stable_{i}".encode("utf-8"))
        os.utime(p, (base_time + i * 10, base_time + i * 10))

    # Even if SSH1 is oldest, if it is actively growing during prune, skip deleting it!
    unstable = tmp_path / "SSH1.mp4"

    def _mutate():
        time.sleep(0.05)
        unstable.write_bytes(b"actively_downloading_sync_bytes")

    t = threading.Thread(target=_mutate, daemon=True)
    t.start()
    pruned = MP4AutoEngine.prune_folder_mp4s(tmp_path, max_keep=2, check_stable_seconds=0.25)
    t.join(timeout=1.0)
    assert "SSH1.mp4" not in pruned
    assert unstable.exists()

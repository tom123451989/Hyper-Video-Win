"""Cross-platform compatibility tests for Windows, Ubuntu/Linux, and macOS."""

from __future__ import annotations
import os
import sys
import signal
from pathlib import Path
from unittest.mock import patch, MagicMock

from core.database import get_default_db_path
from core.process_utils import open_path, find_ffmpeg_binary, run_silent
from core.ffmpeg_engine import FFmpegProcessController, VideoEngine
from core.forecaster import DiskForecaster
from core.hardware import HardwareManager


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_default_db_path_linux_and_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setenv("HOME", str(tmp_path))

    # macOS default Application Support path
    monkeypatch.setattr(sys, "platform", "darwin")
    mac_path = get_default_db_path()
    assert "Library" in mac_path and "Application Support" in mac_path
    assert mac_path.endswith(os.path.join("HyperVideoWin", "hyper_video.db"))

    # Linux default XDG_DATA_HOME path
    monkeypatch.setattr(sys, "platform", "linux")
    xdg_dir = tmp_path / "xdg_data"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg_dir))
    linux_path = get_default_db_path()
    assert linux_path.startswith(str(xdg_dir))
    assert linux_path.endswith(os.path.join("HyperVideoWin", "hyper_video.db"))


def test_default_db_path_preserves_legacy_posix_db(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else p)

    legacy = tmp_path / "HyperVideoWin" / "hyper_video.db"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text("db", encoding="utf-8")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg_empty"))
    assert os.path.normpath(get_default_db_path()) == os.path.normpath(str(legacy))

    monkeypatch.setattr(sys, "platform", "darwin")
    assert os.path.normpath(get_default_db_path()) == os.path.normpath(str(legacy))


def test_open_path_dispatches_per_os(monkeypatch):
    assert open_path("") is False

    # Linux -> xdg-open
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(sys, "platform", "linux")
    with patch("core.process_utils.subprocess.Popen") as popen_mock:
        assert open_path("/tmp/demo") is True
        popen_mock.assert_called_once()
        assert popen_mock.call_args[0][0] == ["xdg-open", "/tmp/demo"]

    # macOS -> open
    monkeypatch.setattr(sys, "platform", "darwin")
    with patch("core.process_utils.subprocess.Popen") as popen_mock:
        assert open_path("/Applications/Hyper Set Tools.app") is True
        popen_mock.assert_called_once()
        assert popen_mock.call_args[0][0] == ["open", "/Applications/Hyper Set Tools.app"]


def test_find_ffmpeg_binary_posix_has_no_exe_suffix(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(sys, "platform", "linux")
    with patch("core.process_utils.shutil.which", return_value=None), \
         patch("core.process_utils.os.path.isfile", return_value=False):
        res = find_ffmpeg_binary("ffmpeg")
        assert res == "ffmpeg"
        assert not res.endswith(".exe")


def test_posix_process_controller_pause_resume(monkeypatch):
    fake_proc = MagicMock()
    fake_proc.pid = 424242
    fake_proc.poll.return_value = None

    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(signal, "SIGSTOP", 19, raising=False)
    monkeypatch.setattr(signal, "SIGCONT", 18, raising=False)

    ctrl = FFmpegProcessController(fake_proc)
    assert ctrl._handle is None

    with patch("core.ffmpeg_engine.os.kill") as kill_mock:
        assert ctrl.pause() is True
        kill_mock.assert_called_with(424242, 19)
        assert ctrl.resume() is True
        kill_mock.assert_called_with(424242, 18)


def test_videotoolbox_encoder_options():
    opts = VideoEngine.build_encoder_options("h264_videotoolbox", "fast", 23)
    assert "-c:v" in opts and "h264_videotoolbox" in opts
    assert "-q:v" in opts
    assert "-crf" not in opts
    assert "-preset" not in opts


def test_apple_videotoolbox_detection(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    mgr = object.__new__(HardwareManager)
    mgr._compiled_encoders = {"h264_videotoolbox", "hevc_videotoolbox"}
    mgr._probe_cache = {"h264_videotoolbox": True, "hevc_videotoolbox": True}
    with patch("core.hardware.run_silent", return_value=MagicMock(returncode=0, stdout="Apple M3 Max\n")):
        devs = mgr.detect_apple_gpus()
    assert len(devs) == 1
    assert devs[0].vendor == "Apple"
    assert "Apple M3 Max" in devs[0].name
    assert devs[0].preferred_codec == "h264_videotoolbox"


def test_forecaster_root_fallback_posix(monkeypatch):
    monkeypatch.setattr(os, "name", "posix")
    free_bytes = DiskForecaster.get_drive_free_space("/nonexistent_xyz_mount_12345")
    assert free_bytes > 0


def test_unix_installer_scripts_present_and_lf_endings():
    scripts = [
        "install_linux.sh",
        "linux/setup_linux.sh",
        "linux/build_deb.sh",
        "install_macos.command",
        "macos/setup_macos.sh",
        "macos/build_macos.sh",
        ".github/workflows/build_installers.yml",
    ]
    for rel in scripts:
        p = REPO_ROOT / rel
        assert p.is_file(), f"Missing cross-platform installer/CI file: {rel}"
        raw = p.read_bytes()
        assert b"\r\n" not in raw, f"CRLF line endings found in POSIX script {rel}; must be LF!"

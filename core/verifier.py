"""Output verification and error reporting module for Hyper Video Win.
Performs deep integrity checks, stream validation, duration auditing,
and decodability probes via FFprobe and FFmpeg.
"""

from __future__ import annotations
import os
import json
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, Tuple

from core.process_utils import run_silent, find_ffmpeg_binary

@dataclass
class VerificationReport:
    is_valid: bool
    file_path: str
    file_size_bytes: int
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    video_codec: str = "unknown"
    audio_codec: Optional[str] = None
    has_audio: bool = False
    error_message: Optional[str] = None
    stream_info: Dict[str, Any] = field(default_factory=dict)

class OutputVerifier:
    def __init__(self, ffprobe_bin: Optional[str] = None, ffmpeg_bin: Optional[str] = None):
        self.ffprobe_bin = ffprobe_bin or find_ffmpeg_binary("ffprobe")
        self.ffmpeg_bin = ffmpeg_bin or find_ffmpeg_binary("ffmpeg")

    def probe_media(self, file_path: str) -> Dict[str, Any]:
        """Probe media file and return JSON stream/format metadata."""
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"Media file not found: {file_path}")

        cmd = [
            self.ffprobe_bin,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            file_path
        ]
        res = run_silent(cmd, timeout=15.0)
        if res.returncode != 0:
            raise RuntimeError(f"FFprobe failed for {file_path}: {res.stderr}")
        try:
            return json.loads(res.stdout)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Failed to parse FFprobe JSON output: {e}")

    def verify(
        self,
        file_path: str,
        expected_duration_sec: Optional[float] = None,
        duration_tolerance_pct: float = 25.0,
        require_audio: bool = False
    ) -> VerificationReport:
        """
        Verify output file existence, size, container integrity, stream validity,
        and decodability.
        """
        if not os.path.exists(file_path):
            return VerificationReport(
                is_valid=False,
                file_path=file_path,
                file_size_bytes=0,
                error_message=f"Output file does not exist: {file_path}"
            )

        file_size = os.path.getsize(file_path)
        if file_size < 1024:
            return VerificationReport(
                is_valid=False,
                file_path=file_path,
                file_size_bytes=file_size,
                error_message=f"Output file is corrupt or truncated (Size: {file_size} bytes)"
            )

        # 1. Inspect format & streams
        try:
            meta = self.probe_media(file_path)
        except Exception as e:
            return VerificationReport(
                is_valid=False,
                file_path=file_path,
                file_size_bytes=file_size,
                error_message=f"FFprobe metadata probe failed: {str(e)}"
            )

        format_data = meta.get("format", {})
        streams = meta.get("streams", [])

        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

        if not video_stream:
            return VerificationReport(
                is_valid=False,
                file_path=file_path,
                file_size_bytes=file_size,
                error_message="No valid video stream found in output file"
            )

        duration = float(format_data.get("duration", video_stream.get("duration", 0.0)))
        width = int(video_stream.get("width", 0))
        height = int(video_stream.get("height", 0))
        v_codec = video_stream.get("codec_name", "unknown")
        a_codec = audio_stream.get("codec_name") if audio_stream else None
        has_audio = audio_stream is not None

        if require_audio and not has_audio:
            return VerificationReport(
                is_valid=False,
                file_path=file_path,
                file_size_bytes=file_size,
                duration_sec=duration,
                width=width,
                height=height,
                video_codec=v_codec,
                error_message="Job requested audio, but output contains no audio stream"
            )

        # Check duration if expected duration provided
        if expected_duration_sec and expected_duration_sec > 0:
            diff = abs(duration - expected_duration_sec)
            pct_diff = (diff / expected_duration_sec) * 100.0
            if pct_diff > duration_tolerance_pct and diff > 1.0:
                return VerificationReport(
                    is_valid=False,
                    file_path=file_path,
                    file_size_bytes=file_size,
                    duration_sec=duration,
                    width=width,
                    height=height,
                    video_codec=v_codec,
                    audio_codec=a_codec,
                    has_audio=has_audio,
                    error_message=(
                        f"Duration deviation ({duration:.2f}s) exceeds tolerance vs "
                        f"expected ({expected_duration_sec:.2f}s, diff: {pct_diff:.1f}%)"
                    )
                )

        # 2. Decode verification: test decode first second of packets
        try:
            decode_cmd = [
                self.ffmpeg_bin,
                "-hide_banner", "-loglevel", "error",
                "-i", file_path,
                "-t", "1.0",
                "-f", "null",
                "-"
            ]
            res = run_silent(decode_cmd, timeout=10.0)
            if res.returncode != 0:
                return VerificationReport(
                    is_valid=False,
                    file_path=file_path,
                    file_size_bytes=file_size,
                    duration_sec=duration,
                    width=width,
                    height=height,
                    video_codec=v_codec,
                    audio_codec=a_codec,
                    has_audio=has_audio,
                    error_message=f"Decode sanity check failed: {res.stderr.strip()}"
                )
        except Exception as e:
            return VerificationReport(
                is_valid=False,
                file_path=file_path,
                file_size_bytes=file_size,
                error_message=f"Decode test timed out or crashed: {str(e)}"
            )

        return VerificationReport(
            is_valid=True,
            file_path=file_path,
            file_size_bytes=file_size,
            duration_sec=duration,
            width=width,
            height=height,
            video_codec=v_codec,
            audio_codec=a_codec,
            has_audio=has_audio,
            stream_info={"streams": streams, "format": format_data}
        )

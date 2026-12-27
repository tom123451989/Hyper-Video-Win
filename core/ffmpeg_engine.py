"""FFmpeg and FFprobe execution pipeline engine for Hyper Video Win.
Manages multi-round speedup, concatenation, real-time progress parsing,
hardware encoder configuration, process pause/resume, and crash recovery.
"""

from __future__ import annotations
import os
import hashlib
import signal
import subprocess
import shutil
import tempfile
import time
import math
import ctypes
import re
import threading
from typing import Dict, Any, Optional, Callable, List, TYPE_CHECKING
from dataclasses import dataclass

from core.audio import AudioEngine
from core.verifier import OutputVerifier, VerificationReport
from core.process_utils import get_silent_flags, find_ffmpeg_binary, run_silent

CROP_PRESET_RATIOS: Dict[str, tuple[int, int]] = {
    "16:9": (16, 9),
    "9:16": (9, 16),
    "1:1": (1, 1),
    "4:3": (4, 3),
}


def normalize_crop_preset(crop_preset: Optional[str]) -> str:
    """Normalize crop preset labels (e.g. '16:9 Landscape') to canonical keys."""
    raw = str(crop_preset or "").strip().lower()
    if not raw or raw.startswith("none"):
        return "none"
    token = raw.split()[0]
    return token if token in CROP_PRESET_RATIOS else "none"


def build_crop_filter(crop_preset: Optional[str]) -> Optional[str]:
    """Build an FFmpeg center-crop filter string for the given aspect preset."""
    key = normalize_crop_preset(crop_preset)
    if key == "none":
        return None
    rw, rh = CROP_PRESET_RATIOS[key]
    return (
        f"crop='trunc(min(iw,ih*{rw}/{rh})/2)*2':"
        f"'trunc(min(ih,iw*{rh}/{rw})/2)*2':"
        f"'(iw-ow)/2':'(ih-oh)/2'"
    )


def compute_target_video_bitrate_kbps(
    target_mb: float,
    effective_duration_sec: float,
    audio_kbps: int = 128,
    min_video_kbps: int = 120,
) -> int:
    """Compute target video bitrate (kbps) to fit an output duration inside target_mb."""
    target = float(target_mb or 0.0)
    if not math.isfinite(target) or target <= 0.0:
        return 0
    dur = float(effective_duration_sec or 0.0)
    if not math.isfinite(dur) or dur <= 0.0:
        return max(1, int(min_video_kbps))
    total_kbps = (target * 8192.0) / dur
    video_kbps = int(round(total_kbps - max(0, int(audio_kbps))))
    return max(int(min_video_kbps), video_kbps)


def extract_preview_thumbnail(
    ffmpeg_bin: Optional[str],
    video_path: str,
    timestamp_sec: float,
    out_img_path: str,
) -> str:
    """Extract a single preview JPEG/PNG frame from video_path at timestamp_sec."""
    if not video_path or not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video file not found: {video_path}")
    bin_path = ffmpeg_bin or find_ffmpeg_binary("ffmpeg")
    out_abs = os.path.abspath(out_img_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    ts = max(0.0, float(timestamp_sec or 0.0))
    res = run_silent(
        [
            bin_path,
            "-y",
            "-ss",
            f"{ts:.3f}",
            "-i",
            video_path,
            "-frames:v",
            "1",
            "-q:v",
            "2",
            out_img_path,
        ],
        timeout=15.0,
    )
    if res.returncode != 0 or not os.path.isfile(out_img_path) or os.path.getsize(out_img_path) == 0:
        err = (res.stderr or "").strip()
        raise RuntimeError(f"Preview frame extraction failed (code {res.returncode}): {err}")
    return out_img_path


def cleanup_storyboard_dir(dir_path: Optional[str]) -> None:
    """Safely remove a temporary storyboard thumbnail directory if it exists."""
    raw = str(dir_path or "").strip()
    if not raw:
        return
    norm = os.path.abspath(raw)
    if os.path.dirname(norm) == norm or not os.path.isdir(norm):
        return
    try:
        shutil.rmtree(norm, ignore_errors=True)
    except Exception:
        pass


def extract_storyboard_frames(
    input_path: str,
    count: int = 8,
    duration_sec: float = 0.0,
    output_dir: Optional[str] = None,
    ffmpeg_path: str = "",
    cancel_event: Optional[threading.Event] = None,
) -> List[Dict[str, Any]]:
    """Extract evenly spaced storyboard keyframe thumbnails with graceful empty fallback."""
    if not input_path or not os.path.isfile(input_path):
        return []
    try:
        dur = float(duration_sec or 0.0)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(dur) or dur <= 0.0:
        return []
    try:
        frame_count = int(count)
    except (TypeError, ValueError):
        return []
    if frame_count <= 0:
        return []
    frame_count = min(32, frame_count)

    bin_path = (ffmpeg_path or "").strip() or find_ffmpeg_binary("ffmpeg")
    if not bin_path:
        return []

    if output_dir and str(output_dir).strip():
        target_dir = os.path.abspath(str(output_dir).strip())
    else:
        try:
            st = os.stat(input_path)
            sig = f"{os.path.abspath(input_path)}|{st.st_size}|{st.st_mtime_ns}|{frame_count}|{dur:.3f}"
        except OSError:
            sig = f"{os.path.abspath(input_path)}|{frame_count}|{dur:.3f}"
        digest = hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:16]
        target_dir = os.path.join(tempfile.gettempdir(), f"hv_storyboard_{digest}")

    try:
        os.makedirs(target_dir, exist_ok=True)
    except OSError:
        return []

    frames: List[Dict[str, Any]] = []
    step = dur / float(frame_count)
    for idx in range(frame_count):
        if cancel_event is not None and cancel_event.is_set():
            return []
        raw_ts = (idx + 0.5) * step
        ts = round(min(max(0.0, dur - 0.001), max(0.0, raw_ts)), 3) if dur > 0.001 else 0.0
        out_path = os.path.join(target_dir, f"frame_{idx:02d}.jpg")
        cmd = [
            bin_path,
            "-y",
            "-ss",
            f"{ts:.3f}",
            "-i",
            input_path,
            "-frames:v",
            "1",
            "-vf",
            "scale=160:-2",
            "-q:v",
            "5",
            out_path,
        ]
        try:
            res = run_silent(cmd, timeout=15.0)
        except (FileNotFoundError, OSError):
            return []
        except Exception:
            continue
        if cancel_event is not None and cancel_event.is_set():
            return []
        if res.returncode == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
            frames.append(
                {
                    "index": idx,
                    "timestamp_sec": ts,
                    "path": out_path,
                }
            )

    frames.sort(key=lambda item: (item["timestamp_sec"], item["index"]))
    return frames


def _format_sec(val: float) -> str:
    return f"{val:.3f}".rstrip("0").rstrip(".") or "0"

if TYPE_CHECKING:
    from core.database import JobDatabase

@dataclass
class JobProgress:
    job_id: str
    round_idx: int
    step: str  # 'speedup', 'joining', 'verifying'
    percent: float
    fps: float
    speed: str
    eta_sec: float
    current_time_sec: float
    target_duration_sec: float

class FFmpegProcessController:
    """Manages an active FFmpeg subprocess with cross-platform pause/resume (NtSuspend on Windows, SIGSTOP/SIGCONT on POSIX)."""
    def __init__(self, process: subprocess.Popen):
        self.process = process
        self.pid = process.pid
        self.is_paused = False
        self._lock = threading.Lock()
        self._handle = None
        if os.name == "nt":
            self._init_handle()

    def _init_handle(self) -> None:
        try:
            # 0x1F0FFF = PROCESS_ALL_ACCESS
            self._handle = ctypes.windll.kernel32.OpenProcess(0x1F0FFF, False, self.pid)
        except Exception:
            self._handle = None

    def pause(self) -> bool:
        with self._lock:
            if self.is_paused:
                return False
            if os.name == "nt":
                if not self._handle:
                    return False
                try:
                    res = ctypes.windll.ntdll.NtSuspendProcess(self._handle)
                    self.is_paused = (res == 0)
                    return self.is_paused
                except Exception:
                    return False
            else:
                try:
                    sigstop = getattr(signal, "SIGSTOP", None)
                    if sigstop is None or self.process.poll() is not None:
                        return False
                    os.kill(self.pid, sigstop)
                    self.is_paused = True
                    return True
                except Exception:
                    return False

    def resume(self) -> bool:
        with self._lock:
            if not self.is_paused:
                return False
            if os.name == "nt":
                if not self._handle:
                    return False
                try:
                    res = ctypes.windll.ntdll.NtResumeProcess(self._handle)
                    if res == 0:
                        self.is_paused = False
                        return True
                    return False
                except Exception:
                    return False
            else:
                try:
                    sigcont = getattr(signal, "SIGCONT", None)
                    if sigcont is None or self.process.poll() is not None:
                        return False
                    os.kill(self.pid, sigcont)
                    self.is_paused = False
                    return True
                except Exception:
                    return False

    def kill(self) -> None:
        with self._lock:
            if self.is_paused:
                self.resume()
            try:
                self.process.kill()
            except Exception:
                pass
            self.close()

    def close(self) -> None:
        if os.name == "nt" and self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None

class VideoEngine:
    def __init__(
        self,
        ffmpeg_bin: Optional[str] = None,
        ffprobe_bin: Optional[str] = None,
        db: Optional[JobDatabase] = None,
    ):
        self.ffmpeg_bin = ffmpeg_bin or find_ffmpeg_binary("ffmpeg")
        self.ffprobe_bin = ffprobe_bin or find_ffmpeg_binary("ffprobe")
        self.db = db
        self.verifier = OutputVerifier(self.ffprobe_bin, self.ffmpeg_bin)

    def probe_media(self, file_path: str, db: Optional[JobDatabase] = None) -> Dict[str, Any]:
        """Probe media metadata, using SQLite media_probe_cache keyed by (path, size, mtime_ns)."""
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"Media file not found: {file_path}")
        cache_db = db if db is not None else self.db
        cached: Optional[Dict[str, Any]] = None
        st = None
        if cache_db is not None:
            try:
                st = os.stat(file_path)
                cached = cache_db.get_cached_media_probe(file_path, st.st_size, st.st_mtime_ns)
                if isinstance(cached, dict) and ("streams" in cached or "format" in cached):
                    return cached
            except Exception:
                cached = None
        meta = self.verifier.probe_media(file_path)
        if cache_db is not None:
            try:
                if st is None:
                    st = os.stat(file_path)
                payload = {**cached, **meta} if isinstance(cached, dict) else meta
                cache_db.put_cached_media_probe(file_path, st.st_size, st.st_mtime_ns, payload)
                return payload
            except Exception:
                pass
        return meta

    def probe_video_duration(self, file_path: str, db: Optional[JobDatabase] = None) -> float:
        """Return video duration in seconds."""
        meta = self.probe_media(file_path, db=db)
        fmt = meta.get("format", {})
        if "duration" in fmt:
            return float(fmt["duration"])
        for s in meta.get("streams", []):
            if s.get("codec_type") == "video" and "duration" in s:
                return float(s["duration"])
        return 0.0

    def probe_video_details(self, file_path: str, db: Optional[JobDatabase] = None) -> Dict[str, Any]:
        """Return full stream details."""
        meta = self.probe_media(file_path, db=db)
        fmt = meta.get("format", {})
        streams = meta.get("streams", [])
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

        return {
            "duration": float(fmt.get("duration", v_stream.get("duration", 0.0))),
            "size_bytes": int(fmt.get("size", os.path.getsize(file_path))),
            "bitrate": int(fmt.get("bit_rate", 0)),
            "width": int(v_stream.get("width", 0)),
            "height": int(v_stream.get("height", 0)),
            "video_codec": v_stream.get("codec_name", "unknown"),
            "audio_codec": a_stream.get("codec_name") if a_stream else None,
            "has_audio": a_stream is not None,
            "fps": self._parse_fps(v_stream.get("r_frame_rate", "30/1")),
        }

    def extract_storyboard_frames(
        self,
        input_path: str,
        count: int = 8,
        duration_sec: float = 0.0,
        output_dir: Optional[str] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> List[Dict[str, Any]]:
        """Extract storyboard thumbnails using this engine's configured ffmpeg binary."""
        return extract_storyboard_frames(
            input_path=input_path,
            count=count,
            duration_sec=duration_sec,
            output_dir=output_dir,
            ffmpeg_path=self.ffmpeg_bin,
            cancel_event=cancel_event,
        )

    @staticmethod
    def build_encoder_options(
        codec: str,
        preset: str,
        crf: int,
        gpu_index: Optional[int] = None,
        target_video_kbps: Optional[int] = None,
    ) -> List[str]:
        """Build vendor-compatible options for NVENC, AMF, QSV, VideoToolbox, and CPU encoders."""
        opts = ["-c:v", codec]
        kbps = int(target_video_kbps) if target_video_kbps else 0
        rate_opts: List[str] = []
        if kbps > 0:
            maxrate = max(kbps, int(round(kbps * 1.25)))
            bufsize = kbps * 2
            rate_opts = ["-b:v", f"{kbps}k", "-maxrate", f"{maxrate}k", "-bufsize", f"{bufsize}k"]

        if "nvenc" in codec:
            if gpu_index is not None and gpu_index >= 0:
                opts += ["-gpu", str(gpu_index)]
            nvenc_preset = preset
            if preset == "ultrafast":
                nvenc_preset = "p1"
            elif preset == "veryfast":
                nvenc_preset = "p2"
            opts += ["-preset", nvenc_preset]
            opts += rate_opts if rate_opts else ["-cq", str(crf)]
        elif "amf" in codec:
            # AMF quality options: speed, balanced, quality
            amf_quality = "speed" if preset in ("ultrafast", "veryfast", "fast") else ("balanced" if preset == "medium" else "quality")
            opts += ["-usage", "transcoding", "-quality", amf_quality]
            if rate_opts:
                opts += ["-rc", "vbr_latency"] + rate_opts
            else:
                opts += ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
        elif "qsv" in codec:
            qsv_preset = "veryfast" if preset == "ultrafast" else preset
            opts += ["-preset", qsv_preset]
            opts += rate_opts if rate_opts else ["-global_quality", str(crf)]
        elif "videotoolbox" in codec:
            if rate_opts:
                opts += rate_opts + ["-allow_sw", "1"]
            else:
                # Apple VideoToolbox uses -q:v (1..100, higher is better quality)
                vt_quality = max(1, min(100, int(round(100 - crf * 1.5))))
                opts += ["-q:v", str(vt_quality), "-allow_sw", "1"]
        else:
            opts += ["-preset", preset]
            opts += rate_opts if rate_opts else ["-crf", str(crf)]
            opts += ["-threads", "0"]
        return opts

    @staticmethod
    def _parse_fps(fps_str: str) -> float:
        try:
            if "/" in fps_str:
                num, den = fps_str.split("/")
                return float(num) / float(den) if float(den) != 0 else 30.0
            return float(fps_str)
        except Exception:
            return 30.0

    def run_ffmpeg_with_progress(
        self,
        cmd: List[str],
        expected_duration_sec: float,
        job_id: str,
        round_idx: int,
        step_name: str,
        on_progress: Optional[Callable[[JobProgress], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        process_holder: Optional[List[Optional[FFmpegProcessController]]] = None,
        cancel_event: Optional[threading.Event] = None
    ) -> bool:
        """
        Execute FFmpeg process with real-time pipe progress tracking.
        """
        # Inject progress pipe options
        full_cmd = [cmd[0]] + ["-hide_banner", "-nostats", "-progress", "pipe:1"] + cmd[1:]

        if on_log:
            on_log(f"Executing: {' '.join(full_cmd)}\n")

        # Windows silent flags to prevent console window flashing
        creationflags, startupinfo = get_silent_flags()

        proc = subprocess.Popen(
            full_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            creationflags=creationflags,
            startupinfo=startupinfo
        )

        controller = FFmpegProcessController(proc)
        if process_holder is not None:
            process_holder[0] = controller

        cur_time_sec = 0.0
        cur_fps = 0.0
        cur_speed = "0.0x"
        start_time = time.time()

        # Thread to drain stderr
        stderr_lines: List[str] = []
        def read_stderr():
            try:
                for line in proc.stderr:
                    stderr_lines.append(line)
                    if on_log:
                        on_log(f"[FFmpeg] {line.strip()}")
            except Exception:
                pass

        err_thread = threading.Thread(target=read_stderr, daemon=True)
        err_thread.start()

        try:
            for line in proc.stdout:
                if cancel_event and cancel_event.is_set():
                    controller.kill()
                    return False

                line = line.strip()
                if not line:
                    continue

                if "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip()

                    if k == "out_time_us":
                        try:
                            cur_time_sec = float(v) / 1_000_000.0
                        except ValueError:
                            pass
                    elif k == "out_time":
                        try:
                            parts = v.split(":")
                            if len(parts) == 3:
                                cur_time_sec = float(parts[0]) * 3600.0 + float(parts[1]) * 60.0 + float(parts[2])
                        except Exception:
                            pass
                    elif k == "out_time_ms":
                        # Note: In modern FFmpeg builds, out_time_ms is in microseconds identical to out_time_us.
                        # Only use if cur_time_sec hasn't been set yet, and divide by 1_000_000.
                        try:
                            if cur_time_sec == 0.0:
                                cur_time_sec = float(v) / 1_000_000.0
                        except ValueError:
                            pass
                    elif k == "fps":
                        try:
                            cur_fps = float(v)
                        except ValueError:
                            pass
                    elif k == "speed":
                        cur_speed = v
                    elif k == "progress":
                        # Calculate progress and ETA accurately
                        elapsed = time.time() - start_time
                        if expected_duration_sec > 0:
                            pct = min(99.9, max(0.0, (cur_time_sec / expected_duration_sec) * 100.0))
                            remaining_sec = max(0.0, expected_duration_sec - cur_time_sec)

                            speed_val = 0.0
                            try:
                                speed_val = float(cur_speed.replace("x", "").strip())
                            except Exception:
                                speed_val = 0.0

                            if speed_val > 0.05 and remaining_sec > 0:
                                eta_sec = remaining_sec / speed_val
                            elif pct > 1.0 and elapsed > 0.5:
                                rate = cur_time_sec / elapsed
                                eta_sec = (remaining_sec / rate) if rate > 0 else 0.0
                            else:
                                eta_sec = 0.0
                        else:
                            pct = 50.0
                            eta_sec = 0.0

                        if v == "end":
                            pct = 100.0
                            eta_sec = 0.0

                        if on_progress:
                            on_progress(JobProgress(
                                job_id=job_id,
                                round_idx=round_idx,
                                step=step_name,
                                percent=pct,
                                fps=cur_fps,
                                speed=cur_speed,
                                eta_sec=eta_sec,
                                current_time_sec=cur_time_sec,
                                target_duration_sec=expected_duration_sec
                            ))

            proc.wait()
            err_thread.join(timeout=2.0)
            controller.close()

            if proc.returncode != 0:
                err_text = "".join(stderr_lines[-20:])
                raise RuntimeError(f"FFmpeg process returned error code {proc.returncode}:\n{err_text}")

            return True

        except Exception as e:
            controller.kill()
            err_thread.join(timeout=1.0)
            controller.close()
            raise e

    def build_speedup_command(
        self,
        input_file: str,
        output_file: str,
        speed_factor: float,
        codec: str,
        preset: str = "fast",
        crf: int = 28,
        include_audio: bool = True,
        audio_boost_percent: float = 150.0,
        audio_limiter: bool = True,
        audio_loudnorm: bool = False,
        gpu_index: Optional[int] = None,
        input_duration_sec: Optional[float] = None,
        round_idx: int = 1,
        options: Optional[Dict[str, Any]] = None,
        job: Optional[Dict[str, Any]] = None,
    ) -> tuple[List[str], float, float]:
        """Build FFmpeg CLI command for speedup round with optional trim, crop, and target-MB bitrate."""
        opts: Dict[str, Any] = {**(job or {}), **(options or {})}
        if input_duration_sec is None:
            input_duration = self.probe_video_duration(input_file) if os.path.isfile(input_file) else 0.0
        else:
            input_duration = float(input_duration_sec)

        apply_pre_edits = (round_idx == 1)
        trim_start = max(0.0, float(opts.get("trim_start_sec") or 0.0)) if apply_pre_edits else 0.0
        trim_end = max(0.0, float(opts.get("trim_end_sec") or 0.0)) if apply_pre_edits else 0.0
        crop_preset = normalize_crop_preset(opts.get("crop_preset")) if apply_pre_edits else "none"
        target_size_mb = max(0.0, float(opts.get("target_size_mb") or 0.0))
        lossless_cut = bool(opts.get("lossless_cut", False))
        use_hwaccel = bool(opts.get("use_hwaccel", False))

        # Compute trimmed input window duration
        if trim_end > trim_start:
            effective_in = (min(input_duration, trim_end) if input_duration > 0 else trim_end) - trim_start
            effective_in = max(0.05, effective_in)
        elif trim_start > 0 and input_duration > 0:
            effective_in = max(0.05, input_duration - trim_start)
        else:
            effective_in = input_duration

        expected_duration = effective_in / speed_factor if (speed_factor > 0 and effective_in > 0) else effective_in

        # Lossless Smart Cut fast-path (-c copy) when 1.0x speed, no crop, and trim range requested
        can_stream_copy_cut = (
            lossless_cut
            and apply_pre_edits
            and abs(float(speed_factor) - 1.0) < 1e-6
            and crop_preset == "none"
            and (trim_start > 0 or trim_end > trim_start)
            and target_size_mb <= 0.0
        )
        if can_stream_copy_cut:
            cut_cmd: List[str] = [self.ffmpeg_bin, "-y", "-threads", "0"]
            if trim_start > 0:
                cut_cmd += ["-ss", _format_sec(trim_start)]
            if trim_end > trim_start:
                cut_cmd += ["-to", _format_sec(trim_end)]
            cut_cmd += ["-i", input_file, "-c:v", "copy"]
            if include_audio:
                cut_cmd += ["-c:a", "copy"]
            else:
                cut_cmd += ["-an"]
            cut_cmd.append(output_file)
            return cut_cmd, effective_in, expected_duration

        v_filters = [f"setpts=PTS/{speed_factor}"]
        crop_filter = build_crop_filter(crop_preset)
        if crop_filter:
            v_filters.append(crop_filter)
        video_filter = ",".join(v_filters)

        audio_filter_str = None
        if include_audio:
            audio_filter_str = AudioEngine.build_audio_filter(
                speed_factor=speed_factor,
                boost_percent=audio_boost_percent,
                enable_limiter=audio_limiter,
                enable_loudnorm=audio_loudnorm
            )

        target_video_kbps: Optional[int] = None
        if target_size_mb > 0 and expected_duration > 0:
            join_times = max(1, int(opts.get("join_times") or 1))
            full_repeats = max(1, int(opts.get("full_repeats") or 1))
            if round_idx == 1 and (join_times > 1 or full_repeats > 1):
                try:
                    total_repeats = float(join_times ** full_repeats) if full_repeats * math.log10(join_times) < 9 else 1e9
                except Exception:
                    total_repeats = 1.0
            else:
                total_repeats = 1.0
            total_out_dur = expected_duration * total_repeats
            audio_kbps = 192 if audio_filter_str else 0
            target_video_kbps = compute_target_video_bitrate_kbps(
                target_mb=target_size_mb,
                effective_duration_sec=total_out_dur,
                audio_kbps=audio_kbps,
            )

        cmd: List[str] = [
            self.ffmpeg_bin, "-y",
            "-threads", "0",
            "-filter_threads", "0",
        ]
        if use_hwaccel:
            codec_low = (codec or "").lower()
            if "nvenc" in codec_low:
                cmd += ["-hwaccel", "cuda"]
            elif "videotoolbox" in codec_low:
                cmd += ["-hwaccel", "videotoolbox"]
            elif ("amf" in codec_low or "qsv" in codec_low) and sys.platform == "win32":
                cmd += ["-hwaccel", "d3d11va"]
        if trim_start > 0:
            cmd += ["-ss", _format_sec(trim_start)]
        if trim_end > trim_start:
            cmd += ["-to", _format_sec(trim_end)]

        cmd += [
            "-i", input_file,
            "-filter:v", video_filter,
        ]

        if audio_filter_str:
            cmd += ["-filter:a", audio_filter_str, "-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-an"]

        cmd += self.build_encoder_options(
            codec,
            preset,
            crf,
            gpu_index,
            target_video_kbps=target_video_kbps,
        )
        cmd.append(output_file)
        return cmd, effective_in, expected_duration

    def execute_speedup_round(
        self,
        input_file: str,
        output_file: str,
        speed_factor: float,
        codec: str,
        preset: str = "fast",
        crf: int = 28,
        include_audio: bool = True,
        audio_boost_percent: float = 150.0,
        audio_limiter: bool = True,
        audio_loudnorm: bool = False,
        gpu_index: Optional[int] = None,
        job_id: str = "",
        round_idx: int = 1,
        on_progress: Optional[Callable[[JobProgress], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        process_holder: Optional[List[Optional[FFmpegProcessController]]] = None,
        cancel_event: Optional[threading.Event] = None,
        options: Optional[Dict[str, Any]] = None,
        job: Optional[Dict[str, Any]] = None,
    ) -> VerificationReport:
        """
        Step 1: Speed up video and audio (with optional pre-queue trim, crop, and target-MB bitrate).
        """
        input_duration = self.probe_video_duration(input_file)
        cmd, effective_in, expected_duration = self.build_speedup_command(
            input_file=input_file,
            output_file=output_file,
            speed_factor=speed_factor,
            codec=codec,
            preset=preset,
            crf=crf,
            include_audio=include_audio,
            audio_boost_percent=audio_boost_percent,
            audio_limiter=audio_limiter,
            audio_loudnorm=audio_loudnorm,
            gpu_index=gpu_index,
            input_duration_sec=input_duration,
            round_idx=round_idx,
            options=options,
            job=job,
        )

        self.run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration_sec=effective_in if effective_in > 0 else input_duration,
            job_id=job_id,
            round_idx=round_idx,
            step_name="speedup",
            on_progress=on_progress,
            on_log=on_log,
            process_holder=process_holder,
            cancel_event=cancel_event
        )

        # Verification pass
        report = self.verifier.verify(
            file_path=output_file,
            expected_duration_sec=expected_duration,
            duration_tolerance_pct=35.0,
            require_audio=include_audio
        )
        return report

    def execute_join_round(
        self,
        speedup_file: str,
        concat_txt_file: str,
        output_file: str,
        join_times: int,
        codec: str,
        preset: str = "fast",
        crf: int = 28,
        include_audio: bool = True,
        gpu_index: Optional[int] = None,
        job_id: str = "",
        round_idx: int = 1,
        on_progress: Optional[Callable[[JobProgress], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        process_holder: Optional[List[Optional[FFmpegProcessController]]] = None,
        cancel_event: Optional[threading.Event] = None
    ) -> VerificationReport:
        """
        Step 2: Join multiple copies of the sped-up file via concat demuxer.
        """
        single_duration = self.probe_video_duration(speedup_file)
        expected_duration = single_duration * join_times

        # Write concat list with safe escaped paths
        clean_path = speedup_file.replace("\\", "/")
        with open(concat_txt_file, "w", encoding="utf-8") as f:
            for _ in range(join_times):
                f.write(f"file '{clean_path}'\n")

        # PERFORMANCE OPTIMIZATION:
        # Since all entries in concat_txt_file are identical copies of speedup_file,
        # stream-copying (-c copy) operates at pure disk bus speed (e.g. 500x-2000x)
        # without redundant re-encoding, reducing join time from minutes to under 1 second.
        try:
            cmd_copy = [
                self.ffmpeg_bin, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", concat_txt_file,
                "-c", "copy",
                output_file
            ]
            if on_log:
                on_log(f"⚡ Ultra-fast stream-copy join pass (-c copy)...\n")

            self.run_ffmpeg_with_progress(
                cmd=cmd_copy,
                expected_duration_sec=expected_duration,
                job_id=job_id,
                round_idx=round_idx,
                step_name="joining",
                on_progress=on_progress,
                on_log=on_log,
                process_holder=process_holder,
                cancel_event=cancel_event
            )

            report = self.verifier.verify(
                file_path=output_file,
                expected_duration_sec=expected_duration,
                duration_tolerance_pct=35.0,
                require_audio=include_audio
            )
            if report.is_valid:
                return report
            elif on_log:
                on_log(f"Stream-copy verify warning: {report.error_message}. Falling back to multithreaded transcode...\n")
        except Exception as e:
            if cancel_event and cancel_event.is_set():
                raise e
            if on_log:
                on_log(f"Stream copy fallback to full multithreaded transcode: {e}\n")

        # Fallback to full multithreaded re-encoding if stream copy is not supported
        cmd = [
            self.ffmpeg_bin, "-y",
            "-threads", "0",
            "-filter_threads", "0",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_txt_file,
        ]
        cmd += self.build_encoder_options(codec, preset, crf, gpu_index)

        if include_audio:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-an"]

        cmd.append(output_file)

        self.run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration_sec=expected_duration,
            job_id=job_id,
            round_idx=round_idx,
            step_name="joining",
            on_progress=on_progress,
            on_log=on_log,
            process_holder=process_holder,
            cancel_event=cancel_event
        )

        # Verification pass
        report = self.verifier.verify(
            file_path=output_file,
            expected_duration_sec=expected_duration,
            duration_tolerance_pct=35.0,
            require_audio=include_audio
        )
        return report

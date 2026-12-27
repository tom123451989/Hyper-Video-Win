"""Cumulative MP4 Auto Processor backend engine for Hyper Video Win.
Ported and enhanced for Windows multi-GPU & multi-core CPU processing
from Google_Drive_MP4_Auto_Processor_Gradio.ipynb.
"""

from __future__ import annotations
import os
import re
import json
import math
import shutil
import time
import threading
from pathlib import Path
from typing import Dict, Any, Optional, Callable, List, Tuple
from dataclasses import dataclass

from core.audio import AudioEngine
from core.hardware import HardwareManager, GPUDevice
from core.ffmpeg_engine import VideoEngine, JobProgress, FFmpegProcessController
from core.process_utils import run_silent, find_ffmpeg_binary


def parse_duration_seconds(value: Any) -> float:
    """Accept numeric seconds, MM:SS, or HH:MM:SS and return finite positive seconds."""
    if isinstance(value, (float, int)):
        seconds = float(value)
    else:
        raw = str(value).strip()
        if not raw:
            raise ValueError("Enter a target duration.")
        if re.fullmatch(r"\d+(?:\.\d+)?", raw):
            seconds = float(raw)
        else:
            parts = raw.split(":")
            if len(parts) not in (2, 3):
                raise ValueError("Duration must be seconds, MM:SS, or HH:MM:SS.")
            try:
                nums = [float(x) for x in parts]
            except ValueError:
                raise ValueError("Duration contains invalid numbers.")
            if any(x < 0 for x in nums):
                raise ValueError("Duration cannot be negative.")
            seconds = (
                nums[0] * 60.0 + nums[1]
                if len(nums) == 2
                else nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]
            )
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Target duration must be a positive number.")
    return seconds


def natural_key(path: Path | str) -> List[Any]:
    """Natural sort key by filename numbers and text."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", Path(path).name)
    ]


def suffix_number(path: Path | str, prefix: str) -> int:
    """Extract trailing numeric suffix from filename stem after prefix."""
    suffix = Path(path).stem[len(prefix):].strip()
    digits = re.findall(r"\d+", suffix)
    if not digits:
        return 0
    return int(digits[-1])


def compute_cumulative_output_target(
    folder: str | Path,
    prefix: str,
    inputs: List[Path],
) -> Tuple[int, str, Path]:
    """Compute (summed_suffix, output_filename, output_path) for cumulative MP4Auto naming."""
    folder_path = Path(str(folder).strip())
    clean_prefix = str(prefix).strip()
    output_suffix = sum(suffix_number(p, clean_prefix) for p in inputs)
    output_name = f"{clean_prefix}{output_suffix}.mp4"
    return output_suffix, output_name, folder_path / output_name


def match_mp4_files(folder: str | Path, prefix: str) -> List[Path]:
    """Find naturally-sorted .mp4 files in folder matching prefix + suffix pattern."""
    folder_str = str(folder).strip()
    if not folder_str:
        raise ValueError("Please select or enter a folder path.")
    folder_path = Path(folder_str)
    if not folder_path.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder_path}")

    prefix = str(prefix).strip()
    if not prefix:
        raise ValueError("Enter the exact filename prefix.")

    candidates: List[Path] = []
    for path in folder_path.iterdir():
        if not path.is_file() or path.suffix.lower() != ".mp4":
            continue
        name = path.stem
        if not name.lower().startswith(prefix.lower()):
            continue
        numeric_part = name[len(prefix):]
        if numeric_part.isdigit() or numeric_part == "" or re.search(r"\d+", numeric_part):
            candidates.append(path)

    candidates.sort(key=natural_key)
    return candidates


@dataclass
class MP4ScanResult:
    rows: List[List[Any]]  # [filename, duration_sec, numeric_suffix]
    valid_paths: List[Path]
    skipped_files: List[str]
    total_duration: float
    status_message: str


@dataclass
class MP4CycleResult:
    cycle: int
    files_merged: int
    output_filename: str
    output_path: str
    actual_duration: float
    speed_multiplier: float


@dataclass
class WatchPollResult:
    stable_paths: List[Path]
    skipped_unstable: List[str]
    should_trigger: bool
    signature: Tuple[Tuple[str, int, int], ...]


class MP4FolderWatcher:
    """Non-blocking cross-tick file-stability watcher for MP4Auto Auto-Pilot."""

    def __init__(self) -> None:
        self._snapshots: Dict[str, Tuple[int, int]] = {}
        self._last_triggered_items: Dict[str, Tuple[int, int]] = {}
        self._last_triggered_signature: Tuple[Tuple[str, int, int], ...] = ()

    def reset(self) -> None:
        self._snapshots.clear()
        self._last_triggered_items.clear()
        self._last_triggered_signature = ()

    def poll(
        self,
        folder: str | Path,
        prefix: str,
        ignore_names: Optional[set[str]] = None,
    ) -> WatchPollResult:
        """Scan folder once without sleeping; only files unchanged across ticks are stable."""
        try:
            candidates = match_mp4_files(folder, prefix)
        except (ValueError, FileNotFoundError, OSError):
            return WatchPollResult([], [], False, ())

        ignored = {n.lower() for n in (ignore_names or set())}
        seen_names: set[str] = set()
        stable_items: List[Tuple[Path, Tuple[int, int]]] = []
        skipped_unstable: List[str] = []

        for p in candidates:
            seen_names.add(p.name)
            try:
                st = p.stat()
            except OSError:
                self._snapshots.pop(p.name, None)
                skipped_unstable.append(p.name)
                continue

            snap = (int(st.st_size), int(st.st_mtime_ns))
            if st.st_size <= 0:
                self._snapshots[p.name] = snap
                skipped_unstable.append(p.name)
                continue

            # Guard against locked / actively held file handles
            try:
                with open(p, "rb") as fh:
                    fh.read(1)
            except OSError:
                self._snapshots.pop(p.name, None)
                skipped_unstable.append(p.name)
                continue

            prev = self._snapshots.get(p.name)
            if prev is None or prev != snap:
                self._snapshots[p.name] = snap
                skipped_unstable.append(p.name)
                continue

            stable_items.append((p, snap))

        # Prune deleted filenames from snapshot cache
        for stale in [name for name in self._snapshots if name not in seen_names]:
            self._snapshots.pop(stale, None)

        all_stable = [p for p, _ in stable_items]
        external_items = [(p, snap) for p, snap in stable_items if p.name.lower() not in ignored]
        sig = tuple(sorted((p.name, snap[0], snap[1]) for p, snap in external_items))
        has_new_external = any(
            self._last_triggered_items.get(p.name) != snap
            for p, snap in external_items
        )
        should_trigger = bool(
            has_new_external
            and len(all_stable) >= 2
            and sig != self._last_triggered_signature
        )
        if should_trigger:
            self._last_triggered_signature = sig
            self._last_triggered_items = {p.name: snap for p, snap in external_items}

        return WatchPollResult(
            stable_paths=all_stable,
            skipped_unstable=skipped_unstable,
            should_trigger=should_trigger,
            signature=sig,
        )


class MP4AutoEngine:
    """Cumulative MP4 merging and target-duration processor."""

    def __init__(
        self,
        hardware_mgr: Optional[HardwareManager] = None,
        video_engine: Optional[VideoEngine] = None,
        ffmpeg_bin: Optional[str] = None,
        ffprobe_bin: Optional[str] = None,
        db: Optional[Any] = None,
    ):
        self.ffmpeg_bin = ffmpeg_bin or find_ffmpeg_binary("ffmpeg")
        self.ffprobe_bin = ffprobe_bin or find_ffmpeg_binary("ffprobe")
        self.db = db if db is not None else getattr(video_engine, "db", None)
        self.hardware_mgr = hardware_mgr or HardwareManager(self.ffmpeg_bin, db=self.db)
        self.video_engine = video_engine or VideoEngine(self.ffmpeg_bin, self.ffprobe_bin, db=self.db)
        self.cpu_cores = max(1, os.cpu_count() or 2)

    def probe_media(self, path: Path | str) -> Optional[Dict[str, Any]]:
        """Probe video/audio metadata via VideoEngine (sharing SQLite media_probe_cache when available)."""
        try:
            p_str = str(path)
            if not p_str or not os.path.isfile(p_str):
                return None
            obj = self.video_engine.probe_media(p_str, db=self.db)
            duration = float(obj.get("format", {}).get("duration") or 0)
            video_stream = next(
                (s for s in obj.get("streams", []) if s.get("codec_type") == "video"),
                None,
            )
            if duration <= 0 or not video_stream:
                return None
            has_audio = any(s.get("codec_type") == "audio" for s in obj.get("streams", []))
            width = int(video_stream.get("width") or 1280)
            height = int(video_stream.get("height") or 720)
            return {
                "duration": duration,
                "width": width,
                "height": height,
                "has_audio": has_audio,
            }
        except Exception:
            return None

    def scan_folder(self, folder: str | Path, prefix: str) -> MP4ScanResult:
        """Scan folder for matching MP4 files and summarize durations and suffixes."""
        paths = match_mp4_files(folder, prefix)
        if not paths:
            return MP4ScanResult(
                rows=[],
                valid_paths=[],
                skipped_files=[],
                total_duration=0.0,
                status_message=f"No matching files found for prefix `{prefix}*.mp4`.",
            )

        rows: List[List[Any]] = []
        valid_paths: List[Path] = []
        skipped_files: List[str] = []

        for path in paths:
            info = self.probe_media(path)
            if info is None:
                skipped_files.append(path.name)
                continue
            valid_paths.append(path)
            rows.append([path.name, round(info["duration"], 3), suffix_number(path, prefix)])

        total = sum(row[1] for row in rows)
        status_msg = (
            f"Found {len(rows)} valid MP4 file(s). Combined duration: {total:.3f} seconds."
        )
        if skipped_files:
            status_msg += (
                f"\n⚠️ Skipped {len(skipped_files)} corrupted file(s): {', '.join(skipped_files)}"
            )

        return MP4ScanResult(
            rows=rows,
            valid_paths=valid_paths,
            skipped_files=skipped_files,
            total_duration=total,
            status_message=status_msg,
        )

    def preview_next_batch(
        self,
        folder: str | Path,
        prefix: str,
        target_duration: Any = 30,
        cycles: int = 1,
        max_keep_mp4s: Optional[int] = None,
        exclude_names: Optional[set[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Dry-run planned cumulative batch outputs without modifying files or launching FFmpeg."""
        folder_str = str(folder or "").strip()
        clean_prefix = str(prefix or "").strip()
        if not folder_str or not clean_prefix:
            return []
        folder_path = Path(folder_str)
        if not folder_path.is_dir():
            return []

        try:
            candidates = match_mp4_files(folder_path, clean_prefix)
        except (ValueError, FileNotFoundError, OSError):
            return []

        excluded = {n.lower() for n in (exclude_names or set())}
        keep_set: Optional[set[Path]] = None
        keep_limit: Optional[int] = None
        if max_keep_mp4s is not None:
            keep_limit = int(max_keep_mp4s)
            if 1 <= keep_limit <= 1000:
                keep_set = set(
                    self.plan_retention_prune(
                        folder_path,
                        keep_limit,
                        ignore_names=exclude_names,
                    )["keep"]
                )
            else:
                keep_limit = None

        cur_inputs: List[Path] = []
        durations: Dict[Path, float] = {}
        order_keys: Dict[Path, int] = {}
        for p in candidates:
            if p.name.lower() in excluded:
                continue
            if keep_set is not None and p not in keep_set:
                continue
            info = self.probe_media(p)
            if info is None:
                continue
            cur_inputs.append(p)
            durations[p] = float(info.get("duration") or 0.0)
            try:
                order_keys[p] = int(p.stat().st_mtime_ns)
            except OSError:
                order_keys[p] = 0

        if not cur_inputs:
            return []
        if len(cur_inputs) < 2:
            return [
                {
                    "cycle": 1,
                    "source_files": [p.name for p in cur_inputs],
                    "planned_output_name": "",
                    "planned_output_path": "",
                    "output_suffix": suffix_number(cur_inputs[0], clean_prefix),
                    "cumulative_seconds": round(durations[cur_inputs[0]], 3),
                    "status": "need_more_files",
                }
            ]

        try:
            target_seconds = parse_duration_seconds(target_duration)
        except ValueError:
            target_seconds = None

        next_virtual_order = max(order_keys.values(), default=0) + 1
        total_cycles = max(1, int(cycles or 1))
        plan: List[Dict[str, Any]] = []
        for cycle in range(1, total_cycles + 1):
            output_suffix, output_name, output_path = compute_cumulative_output_target(
                folder_path, clean_prefix, cur_inputs
            )
            if output_path in cur_inputs:
                status = "collision_input"
            elif output_path.exists():
                status = "collision_exists"
            else:
                status = "ready"
            cum_sec = round(sum(durations.get(p, 0.0) for p in cur_inputs), 3)
            plan.append(
                {
                    "cycle": cycle,
                    "source_files": [p.name for p in cur_inputs],
                    "planned_output_name": output_name,
                    "planned_output_path": str(output_path),
                    "output_suffix": output_suffix,
                    "cumulative_seconds": cum_sec,
                    "status": status,
                }
            )
            if status != "ready":
                break
            durations[output_path] = float(target_seconds if target_seconds is not None else cum_sec)
            order_keys[output_path] = next_virtual_order
            next_virtual_order += 1
            cur_inputs = sorted(cur_inputs + [output_path], key=natural_key)
            if keep_limit is not None and len(cur_inputs) > keep_limit:
                by_recency = sorted(cur_inputs, key=lambda p: (order_keys.get(p, 0), natural_key(p)))
                drop_set = set(by_recency[:-keep_limit])
                cur_inputs = [p for p in cur_inputs if p not in drop_set]

        return plan

    @staticmethod
    def plan_retention_prune(
        folder: str | Path,
        max_keep: int,
        ignore_names: Optional[set[str]] = None,
    ) -> Dict[str, List[Path]]:
        """Compute dry-run keep vs prune lists without modifying any files on disk."""
        if max_keep < 1 or max_keep > 1000:
            raise ValueError("Max latest MP4 count must be between 1 and 1000.")

        folder_path = Path(str(folder).strip())
        if not folder_path.is_dir():
            return {"keep": [], "prune": []}

        ignored = {n.lower() for n in (ignore_names or set())}
        all_mp4s = [
            p for p in folder_path.iterdir()
            if p.is_file() and p.suffix.lower() == ".mp4" and p.name.lower() not in ignored
        ]
        all_mp4s.sort(key=lambda p: (p.stat().st_mtime_ns, natural_key(p)))
        if len(all_mp4s) <= max_keep:
            return {"keep": all_mp4s, "prune": []}
        return {
            "keep": all_mp4s[-max_keep:],
            "prune": all_mp4s[:-max_keep],
        }

    @staticmethod
    def are_files_stable(paths: List[Path | str], settle_seconds: float = 0.5) -> bool:
        """Return True iff every file exists and retains identical size & mtime across the probe window."""
        resolved = [Path(p) for p in paths]
        if not resolved:
            return False

        def _snap() -> Optional[List[Tuple[int, int]]]:
            out: List[Tuple[int, int]] = []
            for p in resolved:
                try:
                    st = p.stat()
                    out.append((st.st_size, st.st_mtime_ns))
                except OSError:
                    return None
            return out

        snap1 = _snap()
        if snap1 is None:
            return False
        if settle_seconds > 0:
            time.sleep(settle_seconds)
        snap2 = _snap()
        return snap2 is not None and snap1 == snap2

    @staticmethod
    def prune_folder_mp4s(
        folder: str | Path,
        max_keep: int,
        on_log: Optional[Callable[[str], None]] = None,
        archive_dir: Optional[str | Path] = None,
        check_stable_seconds: float = 0.0,
        ignore_names: Optional[set[str]] = None,
    ) -> List[str]:
        """
        Keep only the latest `max_keep` .mp4 files in `folder` (ordered by modification time,
        breaking ties with natural filename order) and either archive or delete older ones.
        When `check_stable_seconds > 0`, files whose size or mtime changes during that window
        are skipped to guard against pruning active downloads/renders.
        Returns list of pruned filenames.
        """
        plan = MP4AutoEngine.plan_retention_prune(folder, max_keep, ignore_names=ignore_names)
        to_prune = plan["prune"]
        if not to_prune:
            return []

        if check_stable_seconds > 0:
            def _snap_map() -> Dict[Path, Tuple[int, int]]:
                out: Dict[Path, Tuple[int, int]] = {}
                for p in to_prune:
                    try:
                        st = p.stat()
                        out[p] = (st.st_size, st.st_mtime_ns)
                    except OSError:
                        pass
                return out

            snap1 = _snap_map()
            time.sleep(check_stable_seconds)
            snap2 = _snap_map()
            stable_prune: List[Path] = []
            for p in to_prune:
                if p in snap1 and snap2.get(p) == snap1[p]:
                    stable_prune.append(p)
                elif on_log:
                    on_log(f"[Retention] Skipping active/growing MP4: {p.name}")
            to_prune = stable_prune
            if not to_prune:
                return []

        arch_path: Optional[Path] = None
        if archive_dir is not None and str(archive_dir).strip():
            arch_path = Path(str(archive_dir).strip())
            arch_path.mkdir(parents=True, exist_ok=True)

        pruned_names: List[str] = []
        for old_file in to_prune:
            try:
                if arch_path is not None:
                    dest = arch_path / old_file.name
                    if dest.exists():
                        dest = arch_path / f"{old_file.stem}_{int(time.time())}{old_file.suffix}"
                    shutil.move(str(old_file), str(dest))
                    pruned_names.append(old_file.name)
                    if on_log:
                        on_log(f"[Retention] Archived older MP4 -> {arch_path.name}/{dest.name}")
                else:
                    old_file.unlink()
                    pruned_names.append(old_file.name)
                    if on_log:
                        on_log(f"[Retention] Auto-deleted older MP4: {old_file.name}")
            except OSError as exc:
                if on_log:
                    on_log(f"[Retention] Failed to prune {old_file.name}: {exc}")

        return pruned_names

    @staticmethod
    def build_concat_filter(
        inputs: List[Path],
        media_info: List[Dict[str, Any]],
        width: int,
        height: int,
        speed: float,
        audio_boost: float,
    ) -> str:
        """Build multi-input scale/pad + concat + speedup + audio limiter filter_complex."""
        filters: List[str] = []
        concat_inputs: List[str] = []

        for index, (path, info) in enumerate(zip(inputs, media_info)):
            filters.append(
                f"[{index}:v:0]"
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
                f"setsar=1,fps=30,setpts=PTS-STARTPTS[v{index}]"
            )
            if info["has_audio"]:
                filters.append(
                    f"[{index}:a:0]"
                    "aresample=48000,"
                    "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                    f"atrim=duration={info['duration']:.8f},asetpts=PTS-STARTPTS[a{index}]"
                )
            else:
                filters.append(
                    "anullsrc=r=48000:cl=stereo,"
                    f"atrim=duration={info['duration']:.8f},"
                    f"asetpts=PTS-STARTPTS[a{index}]"
                )
            concat_inputs.append(f"[v{index}][a{index}]")

        filters.append("".join(concat_inputs) + f"concat=n={len(inputs)}:v=1:a=1[basev][basea]")
        filters.append(f"[basev]setpts=PTS/{speed:.12f}[vout]")

        audio_filters = AudioEngine.build_audio_filter(
            speed_factor=speed,
            boost_percent=float(audio_boost) * 100.0,
            enable_limiter=True,
            enable_loudnorm=False,
            sample_rate=48000,
        )
        filters.append(f"[basea]{audio_filters}[aout]")
        return ";".join(filters)

    def resolve_encoder(self, encoder_choice: str) -> Tuple[str, Optional[int], str]:
        """Resolve user encoder selection into (codec, gpu_index, label)."""
        choice = (encoder_choice or "").strip()
        if choice.startswith("CPU"):
            return "libx264", None, f"libx264 using {self.cpu_cores} CPU cores"

        if choice.startswith("Auto"):
            dev = self.hardware_mgr.select_best_device()
            if dev.vendor == "CPU" or not dev.supported_codecs:
                return "libx264", None, f"libx264 using {self.cpu_cores} CPU cores"
            codec = dev.preferred_codec
            gpu_idx = dev.index if dev.vendor == "NVIDIA" else None
            return codec, gpu_idx, f"{dev.vendor} {codec} ({dev.name})"

        # Match specific GPU device from HardwareManager
        for dev in self.hardware_mgr.devices:
            if dev.display_name == choice:
                if dev.vendor == "CPU" or not dev.supported_codecs:
                    return "libx264", None, f"libx264 using {self.cpu_cores} CPU cores"
                codec = dev.preferred_codec
                gpu_idx = dev.index if dev.vendor == "NVIDIA" else None
                return codec, gpu_idx, f"{dev.vendor} {codec} ({dev.name})"

        # Legacy notebook option compatibility
        if "NVIDIA" in choice:
            nv = next((d for d in self.hardware_mgr.devices if d.vendor == "NVIDIA" and d.is_available), None)
            if nv:
                return nv.preferred_codec, nv.index, f"NVIDIA {nv.preferred_codec} ({nv.name})"
            return "libx264", None, f"libx264 fallback ({self.cpu_cores} CPU cores)"

        return "libx264", None, f"libx264 using {self.cpu_cores} CPU cores"

    def make_ffmpeg_command(
        self,
        inputs: List[Path],
        media_info: List[Dict[str, Any]],
        output_path: Path,
        target_seconds: float,
        audio_boost: float,
        encoder_choice: str,
        crf: int,
        preset: str,
    ) -> Tuple[List[str], float, float, str]:
        """Construct the complete FFmpeg CLI command for a single cumulative cycle."""
        first_w = int(media_info[0]["width"])
        first_h = int(media_info[0]["height"])
        width = max(2, first_w - (first_w % 2))
        height = max(2, first_h - (first_h % 2))

        total_duration = sum(x["duration"] for x in media_info)
        speed = total_duration / target_seconds

        codec, gpu_index, encoder_message = self.resolve_encoder(encoder_choice)
        filter_graph = self.build_concat_filter(
            inputs, media_info, width, height, speed, audio_boost
        )

        cmd: List[str] = [
            self.ffmpeg_bin,
            "-y",
            "-loglevel",
            "warning",
            "-threads",
            "0",
            "-filter_complex_threads",
            "0",
        ]
        for path in inputs:
            cmd += ["-i", str(path)]

        cmd += ["-filter_complex", filter_graph, "-map", "[vout]", "-map", "[aout]"]
        cmd += VideoEngine.build_encoder_options(codec, preset, int(crf), gpu_index)
        cmd += [
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-t",
            f"{target_seconds:.6f}",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        return cmd, total_duration, speed, encoder_message

    def run_cumulative_processing(
        self,
        folder: str | Path,
        prefix: str,
        target_duration: Any,
        cycles: int,
        audio_boost: float,
        encoder_choice: str,
        crf: int,
        preset: str,
        max_keep_mp4s: Optional[int] = None,
        archive_pruned: bool = False,
        on_log: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[int, int, JobProgress], None]] = None,
        on_cycle_done: Optional[Callable[[MP4CycleResult], None]] = None,
        cancel_event: Optional[threading.Event] = None,
        process_holder: Optional[List[Optional[FFmpegProcessController]]] = None,
        exclude_names: Optional[set[str]] = None,
    ) -> List[MP4CycleResult]:
        """Execute cumulative multi-cycle MP4 merging with real-time telemetry and cancellation."""
        results: List[MP4CycleResult] = []

        def log(msg: str) -> None:
            stamp = time.strftime("%H:%M:%S")
            if on_log:
                on_log(f"[{stamp}] {msg}")

        folder_path = Path(str(folder).strip())
        target_seconds = parse_duration_seconds(target_duration)
        cycles = int(cycles)
        audio_boost = float(audio_boost)
        crf = int(crf)

        if cycles < 1:
            raise ValueError("Auto Process Count must be at least 1.")
        if audio_boost <= 0 or not math.isfinite(audio_boost):
            raise ValueError("Audio boost multiplier must be a finite positive number.")
        if not 0 <= crf <= 63:
            raise ValueError("CRF/CQ must be between 0 and 63.")
        arch_dir = (folder_path / "_pruned_archive") if archive_pruned else None
        if max_keep_mp4s is not None:
            max_keep_mp4s = int(max_keep_mp4s)
            if not 1 <= max_keep_mp4s <= 1000:
                raise ValueError("Max latest MP4 limit must be between 1 and 1000.")
            deleted = self.prune_folder_mp4s(
                folder_path,
                max_keep_mp4s,
                on_log=log,
                archive_dir=arch_dir,
                check_stable_seconds=0.35,
                ignore_names=exclude_names,
            )
            if deleted:
                action_word = "archived" if archive_pruned else "deleted"
                log(
                    f"Folder retention applied (limit={max_keep_mp4s}): "
                    f"kept latest {max_keep_mp4s} MP4(s), {action_word} {len(deleted)} older file(s)."
                )

        candidates = match_mp4_files(folder_path, prefix)
        excluded = {n.lower() for n in (exclude_names or set())}
        inputs: List[Path] = []
        for p in candidates:
            if p.name.lower() in excluded:
                log(f"Skipping incomplete/unstable file: {p.name}")
                continue
            if cancel_event and cancel_event.is_set():
                raise RuntimeError("Processing cancelled by user.")
            info = self.probe_media(p)
            if info is not None:
                inputs.append(p)
            else:
                log(f"Skipping unreadable/corrupted file: {p.name}")

        if len(inputs) < 2:
            raise ValueError(
                f"Found only {len(inputs)} readable matching MP4 file(s). "
                "At least two valid files are needed for cumulative merging."
            )

        log(f"Folder scan: found {len(inputs)} valid matching MP4 file(s).")
        for p in inputs:
            log(f"  • {p.name}")
        log(
            f"Settings: target={target_seconds:g}s, cycles={cycles}, "
            f"audio boost={audio_boost:g}x, preset={preset}, crf={crf}"
        )
        log(f"Detected CPU cores: {self.cpu_cores}")

        for cycle in range(1, cycles + 1):
            if cancel_event and cancel_event.is_set():
                raise RuntimeError("Processing cancelled by user.")

            log(f"Starting cycle {cycle}/{cycles}: {len(inputs)} input file(s).")
            media_info: List[Dict[str, Any]] = []
            for index, path in enumerate(inputs, start=1):
                if cancel_event and cancel_event.is_set():
                    raise RuntimeError("Processing cancelled by user.")
                info = self.probe_media(path)
                if info is None:
                    raise RuntimeError(f"Failed to probe file during cycle {cycle}: {path.name}")
                media_info.append(info)
                if index % 10 == 0 or index == len(inputs):
                    log(f"Probed {index}/{len(inputs)} files.")

            output_suffix, output_name, output_path = compute_cumulative_output_target(
                folder_path, prefix, inputs
            )
            if output_path in inputs:
                raise FileExistsError(
                    f"Calculated output `{output_name}` is already one of the inputs. "
                    "Check the file prefix and suffix scheme."
                )
            if output_path.exists():
                raise FileExistsError(
                    f"Output already exists and is not in this cycle's input list: {output_name}. "
                    "Rename or move it before running to avoid overwriting."
                )

            cmd, total_duration, speed, encoder_message = self.make_ffmpeg_command(
                inputs=inputs,
                media_info=media_info,
                output_path=output_path,
                target_seconds=target_seconds,
                audio_boost=audio_boost,
                encoder_choice=encoder_choice,
                crf=crf,
                preset=preset,
            )

            log(f"Combined source duration: {total_duration:.3f}s")
            log(f"Target duration: {target_seconds:.3f}s; calculated speed: {speed:.6f}x")
            log(f"Video encoder: {encoder_message}")
            log(f"Output: {output_path.name}")

            def _cycle_prog(prog: JobProgress) -> None:
                if on_progress:
                    on_progress(cycle, cycles, prog)

            ok = self.video_engine.run_ffmpeg_with_progress(
                cmd=cmd,
                expected_duration_sec=target_seconds,
                job_id=f"mp4auto_cycle_{cycle}",
                round_idx=cycle,
                step_name=f"cycle {cycle}/{cycles}",
                on_progress=_cycle_prog,
                on_log=lambda line: on_log(line) if on_log else None,
                process_holder=process_holder,
                cancel_event=cancel_event,
            )

            if not ok or (cancel_event and cancel_event.is_set()):
                # Clean up partial output on cancel
                if output_path.exists():
                    try:
                        output_path.unlink()
                    except OSError:
                        pass
                raise RuntimeError("Processing cancelled by user.")

            if not output_path.exists() or output_path.stat().st_size == 0:
                raise RuntimeError(
                    "FFmpeg reported completion but the output file is missing or empty."
                )

            out_info = self.probe_media(output_path)
            actual_duration = out_info["duration"] if out_info else target_seconds
            log(
                f"Cycle {cycle} completed: {output_path.name} | "
                f"actual duration={actual_duration:.3f}s | speed={speed:.6f}x"
            )

            cycle_res = MP4CycleResult(
                cycle=cycle,
                files_merged=len(inputs),
                output_filename=output_path.name,
                output_path=str(output_path),
                actual_duration=round(actual_duration, 3),
                speed_multiplier=round(speed, 6),
            )
            results.append(cycle_res)
            if on_cycle_done:
                on_cycle_done(cycle_res)

            inputs = sorted(inputs + [output_path], key=natural_key)
            if max_keep_mp4s is not None:
                deleted_after = self.prune_folder_mp4s(
                    folder_path,
                    max_keep_mp4s,
                    on_log=log,
                    archive_dir=arch_dir,
                    check_stable_seconds=0.35,
                    ignore_names=exclude_names,
                )
                if deleted_after:
                    deleted_set = set(deleted_after)
                    inputs = [p for p in inputs if p.name not in deleted_set]
            log(f"Next cycle will merge {len(inputs)} file(s).")

        log("All cycles completed successfully.")
        return results


MP4AUTO_WATCH_PROFILES_KEY = "mp4auto_watch_profiles_json"


def load_watch_profiles(db: Any) -> List[Dict[str, Any]]:
    """Load saved MP4Auto multi-watch folder/prefix profiles from SQLite."""
    if db is None:
        return []
    try:
        raw = db.get_setting(MP4AUTO_WATCH_PROFILES_KEY, "")
        if not raw:
            return []
        data = json.loads(raw)
        if isinstance(data, list):
            return [dict(item) for item in data if isinstance(item, dict) and item.get("name")]
    except Exception:
        pass
    return []


def save_watch_profiles(db: Any, profiles: List[Dict[str, Any]]) -> None:
    """Persist MP4Auto multi-watch profiles cleanly to SQLite app_settings."""
    if db is None:
        return
    clean = [dict(item) for item in profiles if isinstance(item, dict) and item.get("name")]
    db.set_setting(MP4AUTO_WATCH_PROFILES_KEY, json.dumps(clean, ensure_ascii=False))


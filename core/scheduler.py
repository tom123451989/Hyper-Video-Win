"""Multi-queue scheduler, multi-GPU dispatcher, and pause/resume recovery manager
for Hyper Video Win.
"""

from __future__ import annotations
import json
import math
import os
import re
import shutil
import tempfile
import time
import threading
import queue
from typing import Dict, Any, Optional, Callable, List, Set, Tuple
from dataclasses import dataclass

from core.database import JobDatabase
from core.hardware import HardwareManager, GPUDevice
from core.ffmpeg_engine import VideoEngine, JobProgress, FFmpegProcessController
from core.forecaster import DiskForecaster
from core.verifier import OutputVerifier

@dataclass
class ActiveJobHandle:
    job_id: str
    thread: threading.Thread
    process_holder: List[Optional[FFmpegProcessController]]
    cancel_event: threading.Event
    pause_event: threading.Event

class JobScheduler:
    def __init__(
        self,
        db: JobDatabase,
        hardware_mgr: HardwareManager,
        video_engine: Optional[VideoEngine] = None,
        max_concurrent_jobs: int = 2
    ):
        self.db = db
        self.hardware_mgr = hardware_mgr
        self.video_engine = video_engine or VideoEngine()
        self.max_concurrent_jobs = max_concurrent_jobs

        self._active_jobs: Dict[str, ActiveJobHandle] = {}
        self._thermal_paused_job_ids: Set[str] = set()
        self._manual_paused_job_ids: Set[str] = set()
        self._lock = threading.RLock()
        self._queue: queue.Queue[str] = queue.Queue()
        self._workers: List[threading.Thread] = []
        self._stop_workers = threading.Event()

        # Thermal Guard policy state (hysteresis prevents throttling oscillation)
        self._thermal_guard_enabled: bool = False
        self._thermal_pause_temp_c: float = 85.0
        self._thermal_resume_temp_c: float = 80.0
        self._thermal_paused_active: bool = False
        self._thermal_last_temp_c: Optional[float] = None
        self._thermal_last_source: str = ""
        self._thermal_last_action: str = "idle"
        self._thermal_last_reason: str = ""

        # Heterogeneous multi-GPU encoder load-balancing sequence tracker
        self._dispatch_seq: int = 0
        self._last_dispatch_seq: Dict[Tuple[str, int, str], int] = {}

        # Callbacks for GUI event subscription
        self.on_job_started: Optional[Callable[[str], None]] = None
        self.on_job_progress: Optional[Callable[[JobProgress], None]] = None
        self.on_job_completed: Optional[Callable[[str, str], None]] = None
        self.on_job_failed: Optional[Callable[[str, str], None]] = None
        self.on_job_paused: Optional[Callable[[str], None]] = None
        self.on_job_resumed: Optional[Callable[[str], None]] = None
        self.on_log: Optional[Callable[[str, str], None]] = None
        self.on_chain_completed: Optional[Callable[[str, Dict[str, Any]], None]] = None

        self._start_worker_threads()

    def _start_worker_threads(self) -> None:
        for i in range(self.max_concurrent_jobs):
            t = threading.Thread(target=self._worker_loop, name=f"Worker-{i}", daemon=True)
            self._workers.append(t)
            t.start()

    def set_max_concurrent_jobs(self, count: int) -> None:
        """Dynamically add worker threads if concurrency limit increases."""
        count = max(1, min(8, int(count)))
        with self._lock:
            current = len(self._workers)
            self.max_concurrent_jobs = count
            for i in range(current, count):
                t = threading.Thread(target=self._worker_loop, name=f"Worker-{i}", daemon=True)
                self._workers.append(t)
                t.start()

    def shutdown(self) -> None:
        """Stop scheduler worker threads and terminate active child processes cleanly."""
        self._stop_workers.set()
        with self._lock:
            for handle in list(self._active_jobs.values()):
                handle.cancel_event.set()
                ctrl = handle.process_holder[0] if handle.process_holder else None
                if ctrl:
                    ctrl.kill()

    def _worker_loop(self) -> None:
        while not self._stop_workers.is_set():
            try:
                job_id = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue

            try:
                self._execute_job(job_id)
            except Exception as e:
                self._handle_job_error(job_id, f"Worker exception: {str(e)}")
            finally:
                self._queue.task_done()

    def _enqueue_if_absent(self, job_id: str) -> None:
        """Enqueue ``job_id`` only if it is not already pending in ``self._queue``."""
        with self._queue.mutex:
            already_queued = job_id in self._queue.queue
        if not already_queued:
            self._queue.put(job_id)

    def queue_job(self, job_id: str) -> None:
        """Queue a job for background execution."""
        with self._lock:
            self.db.update_job(job_id, status="queued")
            self._enqueue_if_absent(job_id)

    def _pause_job_impl(self, job_id: str, mark_manual: bool = True) -> bool:
        """Internal pause helper preserving manual-vs-thermal bucket isolation."""
        with self._lock:
            handle = self._active_jobs.get(job_id)
            if handle:
                controller = handle.process_holder[0]
                if controller:
                    controller.pause()
                handle.pause_event.set()
                if mark_manual:
                    self._thermal_paused_job_ids.discard(job_id)
                    self._manual_paused_job_ids.add(job_id)
                self.db.update_job(job_id, status="paused")
                if self.on_job_paused:
                    self.on_job_paused(job_id)
                return True
            else:
                job = self.db.get_job(job_id)
                if job and job["status"] in ("queued", "running", "paused"):
                    if mark_manual:
                        self._thermal_paused_job_ids.discard(job_id)
                        self._manual_paused_job_ids.add(job_id)
                    if job["status"] != "paused":
                        self.db.update_job(job_id, status="paused")
                        if self.on_job_paused:
                            self.on_job_paused(job_id)
                    return True
        return False

    def pause_job(self, job_id: str) -> bool:
        """Pause job actively in-flight or held in queue (recorded as manual pause)."""
        return self._pause_job_impl(job_id, mark_manual=True)

    def resume_job(self, job_id: str) -> bool:
        """Resume a paused job."""
        with self._lock:
            self._thermal_paused_job_ids.discard(job_id)
            self._manual_paused_job_ids.discard(job_id)
            handle = self._active_jobs.get(job_id)
            if handle:
                controller = handle.process_holder[0]
                if controller and controller.is_paused:
                    controller.resume()
                handle.pause_event.clear()
                self.db.update_job(job_id, status="running")
                if self.on_job_resumed:
                    self.on_job_resumed(job_id)
                return True
            else:
                job = self.db.get_job(job_id)
                if job and job["status"] in ("paused", "failed", "cancelled"):
                    self.db.update_job(job_id, status="queued", error_message=None)
                    self._enqueue_if_absent(job_id)
                    if self.on_job_resumed:
                        self.on_job_resumed(job_id)
                    return True
        return False

    def _pause_active_into(self, bucket: Set[str]) -> List[str]:
        """Pause all currently running (non-paused) active jobs and track them in ``bucket``."""
        is_thermal = bucket is self._thermal_paused_job_ids
        paused_ids: List[str] = []
        with self._lock:
            for job_id, handle in list(self._active_jobs.items()):
                if handle.pause_event.is_set() or handle.cancel_event.is_set():
                    continue
                if is_thermal and job_id in self._manual_paused_job_ids:
                    continue
                job = self.db.get_job(job_id)
                if job and job.get("status") == "paused":
                    continue
                if self._pause_job_impl(job_id, mark_manual=not is_thermal):
                    bucket.add(job_id)
                    paused_ids.append(job_id)
        return paused_ids

    def _resume_tracked_from(self, bucket: Set[str]) -> List[str]:
        """Resume only paused jobs currently recorded in ``bucket``."""
        is_thermal = bucket is self._thermal_paused_job_ids
        resumed_ids: List[str] = []
        with self._lock:
            targets = list(bucket)
            bucket.clear()
            for job_id in targets:
                if is_thermal and job_id in self._manual_paused_job_ids:
                    continue
                handle = self._active_jobs.get(job_id)
                if handle is not None:
                    if not handle.pause_event.is_set() or handle.cancel_event.is_set():
                        continue
                else:
                    job = self.db.get_job(job_id)
                    if not job or job.get("status") != "paused":
                        continue
                if self.resume_job(job_id):
                    resumed_ids.append(job_id)
        return resumed_ids

    def set_thermal_guard(
        self,
        enabled: bool,
        pause_temp_c: float = 85.0,
        resume_temp_c: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Configure Thermal Guard threshold and enforced cooldown hysteresis bounds."""
        try:
            pause = float(pause_temp_c)
        except (TypeError, ValueError):
            pause = 85.0
        if not math.isfinite(pause):
            pause = 85.0
        pause = round(max(50.0, min(115.0, pause)), 1)
        default_resume = round(pause - 5.0, 1)

        if resume_temp_c is None:
            resume = default_resume
        else:
            try:
                cand = float(resume_temp_c)
            except (TypeError, ValueError):
                cand = default_resume
            # Enforce positive hysteresis gap (fallback to 5.0C band on inverted/tight bounds)
            if not math.isfinite(cand) or cand >= pause - 1.0:
                resume = default_resume
            else:
                resume = round(max(20.0, cand), 1)

        with self._lock:
            self._thermal_guard_enabled = bool(enabled)
            self._thermal_pause_temp_c = pause
            self._thermal_resume_temp_c = resume
            if not self._thermal_guard_enabled and (self._thermal_paused_active or self._thermal_paused_job_ids):
                self._thermal_paused_active = False
                resumed = self.resume_thermal_paused()
                self._thermal_last_action = "disabled_resume"
                self._thermal_last_reason = f"Thermal Guard disabled; resumed {len(resumed)} job(s)"
            return self.thermal_guard_status()

    def thermal_guard_status(self) -> Dict[str, Any]:
        """Return a thread-safe snapshot of Thermal Guard policy and paused buckets."""
        with self._lock:
            return {
                "enabled": self._thermal_guard_enabled,
                "pause_temp_c": self._thermal_pause_temp_c,
                "resume_temp_c": self._thermal_resume_temp_c,
                "hysteresis_c": round(self._thermal_pause_temp_c - self._thermal_resume_temp_c, 1),
                "throttled": self._thermal_paused_active,
                "paused": self._thermal_paused_active,
                "thermal_paused_job_ids": sorted(self._thermal_paused_job_ids),
                "manual_paused_job_ids": sorted(self._manual_paused_job_ids),
                "last_temp_c": self._thermal_last_temp_c,
                "last_source": self._thermal_last_source,
                "last_action": self._thermal_last_action,
                "last_reason": self._thermal_last_reason,
            }

    def check_thermal_policy(self, telemetry: Optional[Any] = None) -> Dict[str, Any]:
        """Evaluate thermal telemetry against hysteresis bounds and pause/resume thermal jobs only."""
        sample = telemetry
        if sample is None and self.hardware_mgr is not None:
            sample = self.hardware_mgr.get_hardware_telemetry()

        max_temp, src = HardwareManager.extract_max_temperature(sample)
        with self._lock:
            self._thermal_last_temp_c = max_temp
            self._thermal_last_source = src
            paused_ids: List[str] = []
            resumed_ids: List[str] = []

            if not self._thermal_guard_enabled:
                if self._thermal_paused_active or self._thermal_paused_job_ids:
                    self._thermal_paused_active = False
                    resumed_ids = self.resume_thermal_paused()
                    action = "resumed"
                    reason = f"Thermal Guard disabled; resumed {len(resumed_ids)} job(s)"
                else:
                    action = "disabled"
                    reason = ""
            else:
                hysteresis_c = max(0.0, self._thermal_pause_temp_c - self._thermal_resume_temp_c)
                should_pause, reason = HardwareManager.evaluate_thermal_guard(
                    sample,
                    threshold_c=self._thermal_pause_temp_c,
                    hysteresis_c=hysteresis_c,
                    currently_paused=self._thermal_paused_active,
                )
                if should_pause and not self._thermal_paused_active:
                    self._thermal_paused_active = True
                    paused_ids = self.pause_all_active()
                    action = "paused"
                elif should_pause and self._thermal_paused_active:
                    paused_ids = self.pause_all_active()
                    action = "hold_paused"
                elif not should_pause and self._thermal_paused_active:
                    self._thermal_paused_active = False
                    resumed_ids = self.resume_thermal_paused()
                    action = "resumed"
                else:
                    action = "normal"

            self._thermal_last_action = action
            self._thermal_last_reason = reason
            snap = self.thermal_guard_status()
            snap.update(
                {
                    "action": action,
                    "reason": reason,
                    "temp_c": max_temp,
                    "source": src,
                    "paused_ids": paused_ids,
                    "resumed_ids": resumed_ids,
                }
            )
            return snap

    def select_balanced_encoder(
        self,
        requested_device: Optional[str] = None,
        requested_codec: str = "auto",
        reserve: bool = False,
    ) -> Dict[str, Any]:
        """Select a GPU/CPU encoder balancing active load across heterogeneous distinct GPUs.

        Queries ``nvidia-smi`` outside ``self._lock`` so slow telemetry subprocesses never
        block pause/resume/cancel or thermal policy checks.
        """
        pref = str(requested_device or "Auto").strip() or "Auto"
        req_codec = str(requested_codec or "auto").strip() or "auto"
        pref_l = pref.lower()

        def _match_explicit(dev_list: List[GPUDevice]) -> Optional[GPUDevice]:
            if pref_l == "auto":
                return None
            for d in dev_list:
                dev_tag = f"{d.vendor}:{d.index}".lower()
                gpu_tag = f"gpu {d.index}".lower()
                if (
                    pref_l == dev_tag
                    or pref_l == gpu_tag
                    or pref_l in d.display_name.lower()
                    or pref_l in d.name.lower()
                    or pref_l in d.vendor.lower()
                ):
                    return d
            return None

        # 1. Take a quick snapshot under lock to decide if subprocess probes are needed outside lock
        with self._lock:
            devices_snap = list(getattr(self.hardware_mgr, "devices", None) or ())
        need_cpu_fallback = not devices_snap
        explicit_snap = _match_explicit(devices_snap) if devices_snap else None
        hw_snap = [d for d in devices_snap if d.vendor != "CPU" and d.is_available]
        need_nv_query = (
            not need_cpu_fallback
            and explicit_snap is None
            and any(d.vendor == "NVIDIA" for d in hw_snap)
        )

        # 2. Run potentially slow subprocess queries strictly outside self._lock
        fallback_cpu: Optional[GPUDevice] = None
        if need_cpu_fallback:
            fallback_cpu = self.hardware_mgr.get_cpu_device()

        nv_util: Dict[str, float] = {}
        if need_nv_query:
            try:
                nv_metrics = self.hardware_mgr.query_nvidia_telemetry() or []
                nv_util = {
                    str(m.get("device_id")): float(m.get("enc_util", 0.0) or 0.0)
                    for m in nv_metrics
                    if isinstance(m, dict)
                }
            except Exception:
                nv_util = {}

        # 3. Select device, advance round-robin tracker, and optionally reserve slot atomically
        with self._lock:
            devices = list(getattr(self.hardware_mgr, "devices", None) or ())
            if not devices:
                device = fallback_cpu or self.hardware_mgr.get_cpu_device()
            else:
                selected = _match_explicit(devices)
                if selected is not None:
                    device = selected
                else:
                    hw_gpus = [d for d in devices if d.vendor != "CPU" and d.is_available]
                    if hw_gpus:
                        def _sort_key(d: GPUDevice) -> Tuple[int, float, int]:
                            dev_key = (d.vendor, d.index, d.name)
                            enc_load = nv_util.get(str(d.index), 0.0) if d.vendor == "NVIDIA" else 0.0
                            return (int(d.active_jobs), enc_load, self._last_dispatch_seq.get(dev_key, -1))

                        hw_gpus.sort(key=_sort_key)
                        device = hw_gpus[0]
                        self._dispatch_seq += 1
                        self._last_dispatch_seq[(device.vendor, device.index, device.name)] = self._dispatch_seq
                    else:
                        cpu_devs = [d for d in devices if d.vendor == "CPU"]
                        device = cpu_devs[0] if cpu_devs else devices[-1]

            if reserve:
                device.active_jobs += 1

            codec = device.preferred_codec if req_codec == "auto" else req_codec
            return {
                "device": device,
                "device_key": f"{device.vendor}:{device.index}",
                "vendor": device.vendor,
                "index": device.index,
                "name": device.name,
                "codec": codec,
                "gpu_index": device.index if device.vendor == "NVIDIA" else None,
                "display_name": device.display_name,
            }

    def pause_all_active(self) -> List[str]:
        """Pause all active running jobs for Thermal Guard without touching manual pauses."""
        return self._pause_active_into(self._thermal_paused_job_ids)

    def resume_thermal_paused(self) -> List[str]:
        """Resume only jobs that were paused by Thermal Guard."""
        return self._resume_tracked_from(self._thermal_paused_job_ids)

    def pause_queue_manual(self) -> List[str]:
        """Pause active running and queued jobs via manual tray/queue toggle."""
        paused = self._pause_active_into(self._manual_paused_job_ids)
        with self._lock:
            for job in self.db.get_all_jobs():
                if job.get("status") == "queued":
                    jid = job["id"]
                    if self.pause_job(jid):
                        self._manual_paused_job_ids.add(jid)
                        paused.append(jid)
        return paused

    def resume_queue_manual(self) -> List[str]:
        """Resume jobs previously paused by ``pause_queue_manual``."""
        return self._resume_tracked_from(self._manual_paused_job_ids)

    def retry_job(self, job_id: str) -> bool:
        """Retry a failed, cancelled, or paused job."""
        return self.resume_job(job_id)

    def cancel_job(self, job_id: str) -> None:
        """Cancel and terminate active job."""
        with self._lock:
            self._thermal_paused_job_ids.discard(job_id)
            self._manual_paused_job_ids.discard(job_id)
            handle = self._active_jobs.get(job_id)
            if handle:
                handle.cancel_event.set()
                controller = handle.process_holder[0]
                if controller:
                    controller.kill()
            self.db.update_job(job_id, status="cancelled", error_message="Cancelled by user")

    def recover_interrupted_jobs(self) -> List[str]:
        """Detect interrupted jobs from prior sessions and set them to paused for safe resume."""
        interrupted = self.db.get_interrupted_jobs()
        recovered_ids = []
        for j in interrupted:
            jid = j["id"]
            self.db.update_job(jid, status="paused")
            recovered_ids.append(jid)
        return recovered_ids

    def _execute_job(self, job_id: str) -> None:
        # Prepare active tracking handle
        cancel_evt = threading.Event()
        pause_evt = threading.Event()
        proc_holder: List[Optional[FFmpegProcessController]] = [None]
        active_handle = ActiveJobHandle(
            job_id=job_id,
            thread=threading.current_thread(),
            process_holder=proc_holder,
            cancel_event=cancel_evt,
            pause_event=pause_evt
        )

        with self._lock:
            if job_id in self._active_jobs:
                return
            job = self.db.get_job(job_id)
            if not job or job["status"] in ("cancelled", "paused"):
                return
            self._active_jobs[job_id] = active_handle
            self.db.update_job(job_id, status="running", started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"))

        if self.on_job_started:
            self.on_job_started(job_id)

        # 1. Device assignment & heterogeneous Multi-GPU load-balanced scheduling
        assigned_pref = job.get("assigned_gpu", "Auto")
        req_codec = job.get("codec", "auto")
        selection = self.select_balanced_encoder(assigned_pref, requested_codec=req_codec, reserve=True)
        device = selection["device"]
        gpu_idx = selection["gpu_index"]
        codec = selection["codec"]

        # 2. Setup workspace / scratch directory
        temp_dir = job.get("temp_dir")
        if not temp_dir or not os.path.exists(temp_dir):
            temp_dir = tempfile.mkdtemp(prefix=f"hv_{job_id[:8]}_")
            self.db.update_job(job_id, temp_dir=temp_dir)

        input_file = job["input_file"]
        output_dir = job["output_dir"]
        os.makedirs(output_dir, exist_ok=True)
        final_file = job["final_file"]
        if not final_file:
            base_name = os.path.splitext(os.path.basename(input_file))[0]
            final_file = os.path.join(output_dir, f"{base_name}_final_{job['full_repeats']}x.mp4")
            self.db.update_job(job_id, final_file=final_file)

        full_repeats = int(job["full_repeats"])
        join_times = int(job["join_times"])
        speed_factor = float(job["speed_factor"])
        include_audio = bool(job["include_audio"])
        audio_boost = float(job["audio_boost_percent"])
        audio_limiter = bool(job["audio_limiter"])
        audio_loudnorm = bool(job["audio_loudnorm"])
        preset = job.get("preset", "fast")
        crf = int(job.get("crf", 28))

        current_input = input_file

        try:
            # Probe input media details
            probe_info = self.video_engine.probe_video_details(input_file)
            self.db.update_job(
                job_id,
                duration_in=probe_info["duration"],
                size_in=probe_info["size_bytes"]
            )

            # Check disk space forecast
            forecast = DiskForecaster.forecast(
                input_size_bytes=probe_info["size_bytes"],
                input_duration_sec=probe_info["duration"],
                speed_factor=speed_factor,
                join_times=join_times,
                full_repeats=full_repeats,
                temp_dir=temp_dir,
                output_dir=output_dir
            )
            if forecast.status == "CRITICAL":
                raise RuntimeError(forecast.message)

            # Sequential multi-round execution loop
            job_start_timestamp = time.time()
            for round_idx in range(1, full_repeats + 1):
                if cancel_evt.is_set():
                    self.db.update_job(job_id, status="cancelled")
                    return

                # Check pause
                while pause_evt.is_set():
                    time.sleep(0.5)
                    if cancel_evt.is_set():
                        return

                self.db.update_job(job_id, current_round=round_idx)
                processed_file = os.path.join(temp_dir, f"processed_round{round_idx}.mp4")
                joined_file = os.path.join(temp_dir, f"joined_round{round_idx}.mp4")
                concat_list = os.path.join(temp_dir, f"concat_list_round{round_idx}.txt")

                # RECOVERY CHECK: If joined_round{r}.mp4 exists and is valid, skip round!
                if os.path.exists(joined_file):
                    v_report = self.video_engine.verifier.verify(joined_file)
                    if v_report.is_valid:
                        self._log(job_id, f"Round {round_idx} already verified valid from prior checkpoint, skipping.\n")
                        current_input = joined_file
                        continue

                # --- STEP 1: Speed-Up ---
                self.db.upsert_round(
                    job_id, round_idx,
                    status="speeding_up",
                    input_file=current_input,
                    started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ")
                )

                def on_sp_progress(prog: JobProgress):
                    prog.round_idx = round_idx
                    prog.step = "speedup"
                    # Overall job progress
                    round_fraction = (round_idx - 1) / full_repeats
                    step_fraction = (prog.percent / 100.0) * (0.5 / full_repeats)
                    total_pct = min(100.0, (round_fraction + step_fraction) * 100.0)
                    self.db.update_job(job_id, progress=round_pct_calc(total_pct))
                    self.db.upsert_round(job_id, round_idx, progress=prog.percent * 0.5)

                    # Calculate overall job ETA
                    job_elapsed = max(0.1, time.time() - job_start_timestamp)
                    if total_pct > 2.0:
                        prog.eta_sec = max(0.0, job_elapsed * ((100.0 - total_pct) / total_pct))

                    if self.on_job_progress:
                        self.on_job_progress(prog)

                sp_report = self.video_engine.execute_speedup_round(
                    input_file=current_input,
                    output_file=processed_file,
                    speed_factor=speed_factor,
                    codec=codec,
                    preset=preset,
                    crf=crf,
                    include_audio=include_audio,
                    audio_boost_percent=audio_boost,
                    audio_limiter=audio_limiter,
                    audio_loudnorm=audio_loudnorm,
                    gpu_index=gpu_idx,
                    job_id=job_id,
                    round_idx=round_idx,
                    on_progress=on_sp_progress,
                    on_log=lambda l: self._log(job_id, l),
                    process_holder=proc_holder,
                    cancel_event=cancel_evt,
                    job=job,
                )

                if not sp_report.is_valid:
                    raise RuntimeError(f"Round {round_idx} speedup verification failed: {sp_report.error_message}")

                # --- STEP 2: Concat / Join ---
                self.db.upsert_round(
                    job_id, round_idx,
                    status="joining",
                    speedup_file=processed_file,
                    speedup_duration=sp_report.duration_sec,
                    speedup_size=sp_report.file_size_bytes
                )

                def on_jn_progress(prog: JobProgress):
                    prog.round_idx = round_idx
                    prog.step = "joining"
                    round_fraction = (round_idx - 1) / full_repeats
                    step_fraction = (0.5 + (prog.percent / 100.0) * 0.5) / full_repeats
                    total_pct = min(100.0, (round_fraction + step_fraction) * 100.0)
                    self.db.update_job(job_id, progress=round_pct_calc(total_pct))
                    self.db.upsert_round(job_id, round_idx, progress=50.0 + (prog.percent * 0.5))

                    # Calculate overall job ETA
                    job_elapsed = max(0.1, time.time() - job_start_timestamp)
                    if total_pct > 2.0:
                        prog.eta_sec = max(0.0, job_elapsed * ((100.0 - total_pct) / total_pct))

                    if self.on_job_progress:
                        self.on_job_progress(prog)

                jn_report = self.video_engine.execute_join_round(
                    speedup_file=processed_file,
                    concat_txt_file=concat_list,
                    output_file=joined_file,
                    join_times=join_times,
                    codec=codec,
                    preset=preset,
                    crf=crf,
                    include_audio=include_audio,
                    gpu_index=gpu_idx,
                    job_id=job_id,
                    round_idx=round_idx,
                    on_progress=on_jn_progress,
                    on_log=lambda l: self._log(job_id, l),
                    process_holder=proc_holder,
                    cancel_event=cancel_evt
                )

                if not jn_report.is_valid:
                    raise RuntimeError(f"Round {round_idx} join verification failed: {jn_report.error_message}")

                self.db.upsert_round(
                    job_id, round_idx,
                    status="completed",
                    joined_file=joined_file,
                    joined_duration=jn_report.duration_sec,
                    joined_size=jn_report.file_size_bytes,
                    progress=100.0,
                    completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ")
                )

                # Next round feeds from joined output
                current_input = joined_file

            # Copy final result
            shutil.copyfile(current_input, final_file)
            final_report = self.video_engine.verifier.verify(final_file)
            if not final_report.is_valid:
                raise RuntimeError(f"Final output verification failed: {final_report.error_message}")

            # Job Completed Successfully
            self.db.update_job(
                job_id,
                status="completed",
                progress=100.0,
                final_file=final_file,
                duration_out=final_report.duration_sec,
                size_out=final_report.file_size_bytes,
                completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                error_message=None
            )

            # Cleanup temp scratch dir
            try:
                shutil.rmtree(temp_dir)
            except Exception:
                pass

            if self.on_job_completed:
                self.on_job_completed(job_id, final_file)

            try:
                chain_meta = self.execute_post_chain(job, final_file)
                if chain_meta is not None and self.on_chain_completed:
                    self.on_chain_completed(job_id, chain_meta)
            except Exception as chain_exc:
                self._log(job_id, f"[Auto-Chain] Error: {chain_exc}\n")

        except Exception as e:
            self._handle_job_error(job_id, str(e))
        finally:
            with self._lock:
                device.active_jobs = max(0, device.active_jobs - 1)
                self._active_jobs.pop(job_id, None)
                self._thermal_paused_job_ids.discard(job_id)
                self._manual_paused_job_ids.discard(job_id)

    @staticmethod
    def _parse_chain_config(raw_cfg: Any) -> Dict[str, Any]:
        if isinstance(raw_cfg, dict):
            return dict(raw_cfg)
        if isinstance(raw_cfg, str) and raw_cfg.strip():
            try:
                parsed = json.loads(raw_cfg)
                return dict(parsed) if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}
        return {}

    def execute_post_chain(self, job: Dict[str, Any], final_file: str) -> Optional[Dict[str, Any]]:
        """Execute configured per-job post-encode auto-chain headlessly without mounting UI."""
        job_dict = job or {}
        job_id = str(job_dict.get("id") or "")
        action = str(job_dict.get("chain_action") or "none").strip().lower()
        if action in ("", "none"):
            return None

        cfg = self._parse_chain_config(job_dict.get("chain_config_json"))
        if not final_file or not os.path.isfile(final_file):
            msg = f"Output file not found for auto-chain: {final_file}"
            self._log(job_id, f"[Auto-Chain] {msg}\n")
            return {
                "action": action,
                "source": final_file,
                "error": msg,
                "summary": msg,
            }

        try:
            if action == "renamer_preset":
                return self._execute_renamer_chain(job_id, final_file, cfg)
            if action == "mp4auto_drop":
                return self._execute_mp4auto_drop_chain(job_id, final_file, cfg)
            msg = f"Unsupported auto-chain action: {action}"
            self._log(job_id, f"[Auto-Chain] {msg}\n")
            return {"action": action, "source": final_file, "error": msg, "summary": msg}
        except Exception as exc:
            msg = str(exc)
            self._log(job_id, f"[Auto-Chain] Failed ({action}): {msg}\n")
            return {"action": action, "source": final_file, "error": msg, "summary": f"Auto-chain failed: {msg}"}

    def _execute_renamer_chain(
        self, job_id: str, final_file: str, cfg: Dict[str, Any]
    ) -> Dict[str, Any]:
        from core.renamer_engine import RenamerEngine

        preset_name = str(cfg.get("preset_name") or cfg.get("preset") or "").strip()
        preset: Dict[str, Any] = {}
        if preset_name:
            for item in RenamerEngine.load_presets(self.db):
                if str(item.get("name", "")).strip().lower() == preset_name.lower():
                    preset = item
                    break

        has_inline_override = any(
            cfg.get(k) not in (None, "")
            for k in ("template", "prefix", "suffix", "regex_pattern", "case_mode", "mode")
        )
        if preset_name and not preset and not has_inline_override:
            raise ValueError(f"Renamer preset '{preset_name}' not found.")

        def _pick(key: str, default: str = "") -> str:
            val = cfg.get(key)
            return str(val if val is not None else preset.get(key, default))

        template = _pick("template")
        prefix = _pick("prefix")
        suffix = _pick("suffix")
        regex_pattern = _pick("regex_pattern")
        regex_replace = _pick("regex_replace")
        case_mode = str(cfg.get("case_mode") or preset.get("case_mode") or "Preserve")
        start_num = int(cfg.get("start_index", cfg.get("start_num", preset.get("start_num", 1))))
        step_num = int(cfg.get("step_num", preset.get("step_num", 1)))
        digits = int(cfg.get("digits", preset.get("digits", 4)))

        raw_mode = str(cfg.get("mode") or preset.get("mode") or "").strip()
        if raw_mode in RenamerEngine.MODES:
            mode = raw_mode
        elif template or regex_pattern or case_mode != "Preserve":
            mode = "Custom Template"
        else:
            mode = "Sequential"

        if mode == "Custom Template" and not template:
            template = "{prefix}{name}{suffix}"

        media_tokens = ("{duration_s}", "{resolution}", "{fps}")
        meta_map = (
            {final_file: RenamerEngine.probe_media_tokens(final_file, db=self.db)}
            if any(tok in template for tok in media_tokens)
            else None
        )

        rows = RenamerEngine.build_preview(
            files=[final_file],
            mode=mode,
            prefix=prefix,
            suffix=suffix,
            start_num=start_num,
            step_num=step_num,
            digits=digits,
            template=template or "{prefix}{number}",
            regex_pattern=regex_pattern,
            regex_replace=regex_replace,
            case_mode=case_mode,
            media_meta_by_path=meta_map,
        )
        if not rows:
            raise RuntimeError("Renamer produced no preview rows.")

        row = rows[0]
        if row.status == "CONFLICT":
            raise FileExistsError(f"Target filename conflicts with existing file: {row.new_name}")
        if row.status == "UNCHANGED":
            return {
                "action": "renamer_preset",
                "source": final_file,
                "renamed_to": final_file,
                "summary": f"Output name already matches ({row.new_name})",
            }

        completed = RenamerEngine.execute_rename([(row.old_path, row.new_path)])
        new_path = completed[0][1] if completed else row.new_path

        with self._lock:
            history = RenamerEngine.load_history(self.db)
            history.append(
                {
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "pairs": completed,
                }
            )
            RenamerEngine.save_history(history, self.db)

        if job_id and self.db.get_job(job_id) is not None:
            self.db.update_job(job_id, final_file=new_path)

        summary = f"Renamed output to {os.path.basename(new_path)}"
        self._log(job_id, f"[Auto-Chain] {summary}\n")
        return {
            "action": "renamer_preset",
            "source": final_file,
            "renamed_to": new_path,
            "summary": summary,
        }

    def _execute_mp4auto_drop_chain(
        self, job_id: str, final_file: str, cfg: Dict[str, Any]
    ) -> Dict[str, Any]:
        target_folder = str(
            cfg.get("target_folder")
            or self.db.get_setting("mp4auto_source_folder", "")
            or self.db.get_setting("mp4auto_folder", "")
            or ""
        ).strip()
        if not target_folder:
            msg = "MP4Auto target folder is not configured."
            self._log(job_id, f"[Auto-Chain] {msg}\n")
            return {
                "action": "mp4auto_drop",
                "source": final_file,
                "copied_to": "",
                "cycles_merged": 0,
                "error": msg,
                "summary": msg,
            }
        if not os.path.isdir(target_folder):
            msg = f"MP4Auto target folder does not exist: {target_folder}"
            self._log(job_id, f"[Auto-Chain] {msg}\n")
            return {
                "action": "mp4auto_drop",
                "source": final_file,
                "copied_to": "",
                "cycles_merged": 0,
                "error": msg,
                "summary": msg,
            }

        base_name = os.path.basename(final_file)
        dest_path = os.path.join(target_folder, base_name)
        if os.path.normcase(os.path.abspath(dest_path)) != os.path.normcase(os.path.abspath(final_file)):
            if os.path.exists(dest_path):
                stem, ext = os.path.splitext(base_name)
                counter = 1
                while os.path.exists(dest_path):
                    dest_path = os.path.join(target_folder, f"{stem}_{counter}{ext}")
                    counter += 1
            shutil.copy2(final_file, dest_path)

        cycles_merged = 0
        if bool(cfg.get("trigger_cycle", False)):
            from core.mp4auto_engine import MP4AutoEngine

            dest_stem = os.path.splitext(os.path.basename(dest_path))[0]
            prefix = str(cfg.get("prefix") or self.db.get_setting("mp4auto_prefix", "") or "").strip()
            if not prefix:
                prefix = re.sub(r"[\d_]+$", "", dest_stem) or dest_stem

            target_duration = cfg.get("target_duration") or self.db.get_setting("mp4auto_target", "") or "60"
            audio_boost = float(cfg.get("audio_boost") or self.db.get_setting("mp4auto_audio_boost", "") or 1.0)
            encoder_choice = str(cfg.get("encoder") or self.db.get_setting("mp4auto_encoder", "") or "Auto")
            raw_crf = cfg.get("crf")
            if raw_crf is None:
                raw_crf = self.db.get_setting("mp4auto_crf", "")
            crf = int(raw_crf) if raw_crf not in (None, "") else 23
            preset = str(cfg.get("preset") or self.db.get_setting("mp4auto_preset", "") or "fast")

            mp4_engine = MP4AutoEngine(hardware_mgr=self.hardware_mgr, video_engine=self.video_engine)
            try:
                results = mp4_engine.run_cumulative_processing(
                    folder=target_folder,
                    prefix=prefix,
                    target_duration=target_duration,
                    cycles=1,
                    audio_boost=audio_boost,
                    encoder_choice=encoder_choice,
                    crf=crf,
                    preset=preset,
                    on_log=lambda line: self._log(job_id, line),
                )
                cycles_merged = len(results)
            except Exception as cycle_exc:
                err_msg = str(cycle_exc)
                self._log(job_id, f"[Auto-Chain] MP4Auto cycle skipped: {err_msg}\n")
                return {
                    "action": "mp4auto_drop",
                    "source": final_file,
                    "copied_to": dest_path,
                    "cycles_merged": 0,
                    "error": err_msg,
                    "summary": f"Copied {os.path.basename(dest_path)}; MP4Auto cycle skipped: {err_msg}",
                }

        summary = (
            f"Copied {os.path.basename(dest_path)} & merged {cycles_merged} MP4Auto cycle(s)"
            if cycles_merged > 0
            else f"Copied {os.path.basename(dest_path)} to {os.path.basename(target_folder) or target_folder}"
        )
        self._log(job_id, f"[Auto-Chain] {summary}\n")
        return {
            "action": "mp4auto_drop",
            "source": final_file,
            "copied_to": dest_path,
            "cycles_merged": cycles_merged,
            "summary": summary,
        }

    def _handle_job_error(self, job_id: str, error_msg: str) -> None:
        self.db.update_job(
            job_id,
            status="failed",
            error_message=error_msg,
            completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        if self.on_job_failed:
            self.on_job_failed(job_id, error_msg)

    def _log(self, job_id: str, line: str) -> None:
        if self.on_log:
            self.on_log(job_id, line)

def round_pct_calc(val: float) -> float:
    return round(max(0.0, min(100.0, val)), 1)

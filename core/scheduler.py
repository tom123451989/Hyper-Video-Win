"""Multi-queue scheduler, multi-GPU dispatcher, and pause/resume recovery manager
for Hyper Video Win.
"""

from __future__ import annotations
import os
import shutil
import tempfile
import time
import threading
import queue
from typing import Dict, Any, Optional, Callable, List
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
        self._lock = threading.RLock()
        self._queue: queue.Queue[str] = queue.Queue()
        self._workers: List[threading.Thread] = []
        self._stop_workers = threading.Event()

        # Callbacks for GUI event subscription
        self.on_job_started: Optional[Callable[[str], None]] = None
        self.on_job_progress: Optional[Callable[[JobProgress], None]] = None
        self.on_job_completed: Optional[Callable[[str, str], None]] = None
        self.on_job_failed: Optional[Callable[[str, str], None]] = None
        self.on_job_paused: Optional[Callable[[str], None]] = None
        self.on_job_resumed: Optional[Callable[[str], None]] = None
        self.on_log: Optional[Callable[[str, str], None]] = None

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

    def queue_job(self, job_id: str) -> None:
        """Queue a job for background execution."""
        with self._lock:
            self.db.update_job(job_id, status="queued")
            self._queue.put(job_id)

    def pause_job(self, job_id: str) -> bool:
        """Pause job actively in-flight or held in queue."""
        with self._lock:
            handle = self._active_jobs.get(job_id)
            if handle:
                controller = handle.process_holder[0]
                if controller:
                    controller.pause()
                handle.pause_event.set()
                self.db.update_job(job_id, status="paused")
                if self.on_job_paused:
                    self.on_job_paused(job_id)
                return True
            else:
                job = self.db.get_job(job_id)
                if job and job["status"] in ("queued", "running"):
                    self.db.update_job(job_id, status="paused")
                    if self.on_job_paused:
                        self.on_job_paused(job_id)
                    return True
        return False

    def resume_job(self, job_id: str) -> bool:
        """Resume a paused job."""
        with self._lock:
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
                    self._queue.put(job_id)
                    if self.on_job_resumed:
                        self.on_job_resumed(job_id)
                    return True
        return False

    def retry_job(self, job_id: str) -> bool:
        """Retry a failed, cancelled, or paused job."""
        return self.resume_job(job_id)

    def cancel_job(self, job_id: str) -> None:
        """Cancel and terminate active job."""
        with self._lock:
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
        job = self.db.get_job(job_id)
        if not job or job["status"] == "cancelled":
            return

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
            self._active_jobs[job_id] = active_handle
            self.db.update_job(job_id, status="running", started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ"))

        if self.on_job_started:
            self.on_job_started(job_id)

        # 1. Device assignment & Multi-GPU scheduling
        assigned_pref = job.get("assigned_gpu", "Auto")
        device = self.hardware_mgr.select_best_device(assigned_pref)
        device.active_jobs += 1
        gpu_idx = device.index if device.vendor == "NVIDIA" else None

        # Determine codec to use
        req_codec = job.get("codec", "auto")
        if req_codec == "auto":
            codec = device.preferred_codec
        else:
            codec = req_codec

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
                    cancel_event=cancel_evt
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

        except Exception as e:
            self._handle_job_error(job_id, str(e))
        finally:
            device.active_jobs = max(0, device.active_jobs - 1)
            with self._lock:
                self._active_jobs.pop(job_id, None)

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

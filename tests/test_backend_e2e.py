import os
import tempfile
import time
import subprocess
from core import JobDatabase, HardwareManager, VideoEngine, JobScheduler

def test_full_pipeline_e2e():
    temp_dir = tempfile.mkdtemp()
    src_vid = os.path.join(temp_dir, "sample.mp4")

    # Generate 2s test video with audio
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
        src_vid
    ]
    res = subprocess.run(cmd, capture_output=True)
    assert res.returncode == 0
    assert os.path.exists(src_vid)

    db_path = os.path.join(temp_dir, "test.db")
    db = JobDatabase(db_path)
    hw = HardwareManager()
    engine = VideoEngine()
    sched = JobScheduler(db, hw, engine, max_concurrent_jobs=1)

    out_dir = os.path.join(temp_dir, "out")
    jid = db.create_job({
        "name": "Test_Job",
        "input_file": src_vid,
        "output_dir": out_dir,
        "speed_factor": 2.0,
        "join_times": 2,
        "full_repeats": 2,
        "include_audio": True,
        "audio_boost_percent": 120.0,
        "audio_limiter": True,
        "codec": "libx264",
        "preset": "ultrafast",
    })

    sched.queue_job(jid)

    # Wait up to 30 seconds for completion
    finished = False
    for _ in range(30):
        time.sleep(1)
        j = db.get_job(jid)
        if j["status"] in ("completed", "failed"):
            finished = True
            break

    assert finished, "Job did not finish in time"
    final_j = db.get_job(jid)
    assert final_j["status"] == "completed", f"Job failed: {final_j.get('error_message')}"
    assert os.path.exists(final_j["final_file"])
    assert os.path.getsize(final_j["final_file"]) > 1000

    rounds = db.get_rounds_for_job(jid)
    assert len(rounds) == 2
    for r in rounds:
        assert r["status"] == "completed"
        assert r["speedup_size"] > 0
        assert r["joined_size"] > 0

    db.close()

def test_progress_pipe_time_and_eta_accuracy():
    temp_dir = tempfile.mkdtemp()
    src_vid = os.path.join(temp_dir, "eta_sample.mp4")
    out_vid = os.path.join(temp_dir, "eta_out.mp4")

    # Generate 3s test video
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=25",
        "-c:v", "libx264", "-preset", "ultrafast",
        src_vid
    ]
    res = subprocess.run(cmd, capture_output=True)
    assert res.returncode == 0

    engine = VideoEngine()
    progs = []

    encode_cmd = [
        "ffmpeg", "-y", "-i", src_vid,
        "-c:v", "libx264", "-preset", "ultrafast",
        out_vid
    ]

    engine.run_ffmpeg_with_progress(
        cmd=encode_cmd,
        expected_duration_sec=3.0,
        job_id="test_eta_job",
        round_idx=1,
        step_name="speedup",
        on_progress=lambda p: progs.append(p)
    )

    assert len(progs) > 0
    for p in progs:
        # Crucial check: current_time_sec must never be scaled by 1000x!
        assert p.current_time_sec <= 3.5, f"current_time_sec ({p.current_time_sec}) exceeded expected video duration (3.0s)!"
        assert p.percent <= 100.0
        assert p.eta_sec >= 0.0

def test_amd_amf_pipeline_e2e():
    hw = HardwareManager()
    amd_devs = [d for d in hw.devices if d.vendor == "AMD"]
    if not amd_devs or "h264_amf" not in amd_devs[0].supported_codecs:
        return

    temp_dir = tempfile.mkdtemp()
    src_vid = os.path.join(temp_dir, "amf_sample.mp4")

    # Generate 1s 320x240 test video with audio
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
        src_vid
    ]
    res = subprocess.run(cmd, capture_output=True)
    assert res.returncode == 0

    db_path = os.path.join(temp_dir, "amf_test.db")
    db = JobDatabase(db_path)
    engine = VideoEngine()
    sched = JobScheduler(db, hw, engine, max_concurrent_jobs=1)

    out_dir = os.path.join(temp_dir, "amf_out")
    jid = db.create_job({
        "name": "AMF_Hardware_Job",
        "input_file": src_vid,
        "output_dir": out_dir,
        "speed_factor": 2.0,
        "join_times": 2,
        "full_repeats": 1,
        "include_audio": True,
        "audio_boost_percent": 100.0,
        "codec": "h264_amf",
        "preset": "fast",
        "crf": 26,
    })

    sched.queue_job(jid)

    # Wait up to 25s for completion
    finished = False
    for _ in range(25):
        time.sleep(1)
        j = db.get_job(jid)
        if j["status"] in ("completed", "failed"):
            finished = True
            break

    assert finished, "AMF Job did not finish in time"
    final_j = db.get_job(jid)
    assert final_j["status"] == "completed", f"AMF Job failed: {final_j.get('error_message')}"
    assert os.path.exists(final_j["final_file"])
    assert os.path.getsize(final_j["final_file"]) > 500

    db.close()

import os
import tempfile
import time
import subprocess
from core import JobDatabase, HardwareManager, VideoEngine, JobScheduler

def test_checkpoint_recovery():
    temp_dir = tempfile.mkdtemp()
    src_vid = os.path.join(temp_dir, "sample.mp4")

    # Generate 1s test video
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
        src_vid
    ]
    subprocess.run(cmd, capture_output=True, check=True)

    db_path = os.path.join(temp_dir, "test_recovery.db")
    db = JobDatabase(db_path)
    hw = HardwareManager()
    engine = VideoEngine()

    out_dir = os.path.join(temp_dir, "out")
    job_temp_dir = os.path.join(temp_dir, "job_scratch")
    os.makedirs(job_temp_dir, exist_ok=True)

    jid = db.create_job({
        "name": "Recovery_Job",
        "input_file": src_vid,
        "output_dir": out_dir,
        "speed_factor": 2.0,
        "join_times": 2,
        "full_repeats": 2,
        "include_audio": True,
        "codec": "libx264",
        "preset": "ultrafast",
        "temp_dir": job_temp_dir
    })

    # Manually pre-create valid Round 1 joined file to simulate completed Round 1 checkpoint
    joined_r1 = os.path.join(job_temp_dir, "joined_round1.mp4")
    subprocess.run([
        "ffmpeg", "-y", "-i", src_vid, "-c:v", "copy", "-c:a", "copy", joined_r1
    ], capture_output=True, check=True)

    db.upsert_round(
        jid, 1,
        status="completed",
        joined_file=joined_r1,
        joined_duration=1.0,
        joined_size=os.path.getsize(joined_r1)
    )
    # Simulate that the job was interrupted mid-flight
    db.update_job(jid, status="running", current_round=2)

    sched = JobScheduler(db, hw, engine, max_concurrent_jobs=1)

    # Trigger recovery scan
    interrupted = sched.recover_interrupted_jobs()
    assert jid in interrupted

    # Check that job status changed to paused
    job_state = db.get_job(jid)
    assert job_state["status"] == "paused"

    # Resume the job
    sched.resume_job(jid)

    # Wait for completion
    finished = False
    for _ in range(30):
        time.sleep(1)
        j = db.get_job(jid)
        if j["status"] in ("completed", "failed"):
            finished = True
            break

    assert finished
    assert db.get_job(jid)["status"] == "completed"
    assert os.path.exists(db.get_job(jid)["final_file"])

    db.close()

import os
import tempfile
import subprocess
from core.verifier import OutputVerifier

def test_verifier_nonexistent():
    v = OutputVerifier()
    rep = v.verify("non_existent_file.mp4")
    assert not rep.is_valid
    assert "does not exist" in rep.error_message

def test_verifier_corrupt_file():
    temp_dir = tempfile.mkdtemp()
    bad_file = os.path.join(temp_dir, "bad.mp4")
    with open(bad_file, "wb") as f:
        f.write(b"not a valid video container file")

    v = OutputVerifier()
    rep = v.verify(bad_file)
    assert not rep.is_valid

def test_verifier_valid_video():
    temp_dir = tempfile.mkdtemp()
    good_file = os.path.join(temp_dir, "good.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=25",
        "-c:v", "libx264", "-preset", "ultrafast",
        good_file
    ]
    subprocess.run(cmd, capture_output=True, check=True)

    v = OutputVerifier()
    rep = v.verify(good_file, expected_duration_sec=1.0)
    assert rep.is_valid
    assert rep.width == 160
    assert rep.height == 120
    assert rep.duration_sec >= 0.9

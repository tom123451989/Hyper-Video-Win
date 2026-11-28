import pytest
from core.audio import AudioEngine

def test_audio_normal_speedup():
    f = AudioEngine.build_audio_filter(speed_factor=2.0, boost_percent=150.0, enable_limiter=True)
    assert "atempo=2.0" in f
    assert "volume=1.500" in f
    assert "alimiter" in f

def test_audio_extreme_speedup():
    # 500x speed
    f = AudioEngine.build_audio_filter(speed_factor=500.0, boost_percent=200.0, enable_limiter=True)
    assert "asetrate=" in f
    assert "aresample=48000" in f
    assert "atempo=" in f
    assert "alimiter" in f

def test_audio_slowdown():
    f = AudioEngine.build_audio_filter(speed_factor=0.25, boost_percent=100.0, enable_limiter=False)
    assert "atempo=0.5" in f
    assert "alimiter" not in f

def test_audio_loudnorm():
    f = AudioEngine.build_audio_filter(speed_factor=1.0, boost_percent=100.0, enable_limiter=True, enable_loudnorm=True)
    assert "loudnorm" in f

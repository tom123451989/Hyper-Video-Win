from core.forecaster import DiskForecaster

def test_forecaster_safe():
    res = DiskForecaster.forecast(
        input_size_bytes=10 * 1024 * 1024,
        input_duration_sec=30.0,
        speed_factor=10.0,
        join_times=5,
        full_repeats=2,
        temp_dir=".",
        output_dir=".",
        safety_margin_gb=1.0
    )
    assert res.estimated_peak_temp_bytes > 0
    assert res.estimated_final_size_bytes > 0
    assert res.status in ("SAFE", "WARNING")

def test_forecaster_critical():
    # Simulate unrealistic gigabyte request with large margin
    res = DiskForecaster.forecast(
        input_size_bytes=100 * 1024 * 1024 * 1024, # 100 GB
        input_duration_sec=3600.0,
        speed_factor=1.0,
        join_times=100,
        full_repeats=5,
        temp_dir=".",
        output_dir=".",
        safety_margin_gb=100000.0 # Huge margin
    )
    assert res.status in ("WARNING", "CRITICAL")

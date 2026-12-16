from core.hardware import HardwareManager, HardwareTelemetry

def test_hardware_detection():
    mgr = HardwareManager()
    assert len(mgr.devices) >= 1
    # Check that at least CPU software encoder is present
    cpu_dev = [d for d in mgr.devices if d.vendor == "CPU"]
    assert len(cpu_dev) == 1
    mgr.close()

def test_telemetry():
    mgr = HardwareManager()
    telem = mgr.get_hardware_telemetry()
    assert telem.ram_total_mb > 0
    assert 0 <= telem.ram_percent <= 100
    assert 0 <= telem.cpu_util <= 100
    assert 0 <= telem.hdd_util <= 100
    assert telem.hdd_total_gb > 0
    if telem.cpu_temp_c is not None:
        assert 5.0 <= telem.cpu_temp_c <= 125.0
    if telem.ram_temp_c is not None:
        assert 5.0 <= telem.ram_temp_c <= 125.0
    if telem.hdd_temp_c is not None:
        assert 5.0 <= telem.hdd_temp_c <= 115.0
    mgr.close()


def test_pdh_parsing_helpers():
    parsed_tz = HardwareManager.parse_pdh_thermal_zones([
        (r"\_TZ.GFXZ", 273.0),   # -0.15C inactive -> ignored
        (r"\_TZ.CPUZ", 316.15),  # 43.0C CPU
        (r"\_TZ.MEM0", 312.15),  # 39.0C RAM
    ])
    assert parsed_tz["cpu"] == 43.0
    assert parsed_tz["ram"] == 39.0
    assert parsed_tz["gpu"] is None

    parsed_gpu = HardwareManager.parse_pdh_gpu_engines([
        ("pid_100_engtype_3D", 14.2),
        ("pid_100_engtype_VideoEncode", 48.6),
        ("pid_100_engtype_VideoDecode", 9.5),
    ])
    assert parsed_gpu["gpu_util"] == 14.2
    assert parsed_gpu["enc_util"] == 48.6
    assert parsed_gpu["dec_util"] == 9.5

    # ATA SMART attribute 194 (Celsius) & 190 (Airflow fallback)
    smart_buf = bytearray(512)
    smart_buf[2 + 0] = 190
    smart_buf[2 + 5] = 31
    smart_buf[2 + 12 + 0] = 194
    smart_buf[2 + 12 + 5] = 36
    assert HardwareManager.parse_ata_smart_temp(bytes(smart_buf)) == 36.0

def test_device_selection():
    mgr = HardwareManager()
    dev = mgr.select_best_device("Auto")
    assert dev is not None
    assert dev.is_available

def test_amd_detection_and_options():
    mgr = HardwareManager()
    amd_devs = [d for d in mgr.devices if d.vendor == "AMD"]
    if amd_devs:
        d = amd_devs[0]
        assert "h264_amf" in d.supported_codecs
        assert d.preferred_codec == "h264_amf"
        assert d.vram_total_mb >= 0

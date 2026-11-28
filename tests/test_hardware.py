from core.hardware import HardwareManager

def test_hardware_detection():
    mgr = HardwareManager()
    assert len(mgr.devices) >= 1
    # Check that at least CPU software encoder is present
    cpu_dev = [d for d in mgr.devices if d.vendor == "CPU"]
    assert len(cpu_dev) == 1

def test_telemetry():
    mgr = HardwareManager()
    telem = mgr.get_hardware_telemetry()
    assert telem.ram_total_mb > 0
    assert 0 <= telem.ram_percent <= 100
    assert 0 <= telem.cpu_util <= 100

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

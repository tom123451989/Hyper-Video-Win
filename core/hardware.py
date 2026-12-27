"""Hardware detection, multi-GPU discovery, real-time telemetry, and load balancing.
Supports NVIDIA (NVENC/NVDEC via nvidia-smi / NVML), AMD (AMF), Intel (QSV),
and multi-threaded CPU fallback (libx264/libx265).
Completely silent execution with zero command prompt window flickers.
"""

from __future__ import annotations
import math
import os
import sys
import json
import shutil
import ctypes
import struct
import threading
import time
from typing import Dict, List, Optional, Any, Set, Tuple, TYPE_CHECKING
from dataclasses import dataclass, field

if TYPE_CHECKING:
    from core.database import JobDatabase

try:
    import psutil
except ImportError:
    psutil = None

from core.process_utils import run_silent, find_ffmpeg_binary

def get_windows_video_adapters() -> List[Dict[str, Any]]:
    """Query Windows registry for physical video display adapters."""
    adapters = []
    try:
        import winreg
        key_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as k:
            num_subkeys = winreg.QueryInfoKey(k)[0]
            for i in range(num_subkeys):
                subkey_name = winreg.EnumKey(k, i)
                if subkey_name.isdigit():
                    try:
                        with winreg.OpenKey(k, subkey_name) as sk:
                            desc = ""
                            driver = ""
                            vram_bytes = 0
                            try:
                                desc, _ = winreg.QueryValueEx(sk, "DriverDesc")
                            except Exception:
                                pass
                            try:
                                driver, _ = winreg.QueryValueEx(sk, "DriverVersion")
                            except Exception:
                                pass
                            try:
                                vram_bytes, _ = winreg.QueryValueEx(sk, "HardwareInformation.qwMemorySize")
                            except Exception:
                                try:
                                    vram_bytes, _ = winreg.QueryValueEx(sk, "HardwareInformation.MemorySize")
                                except Exception:
                                    vram_bytes = 0

                            if desc and "Basic Render" not in desc and "Remote Desktop" not in desc:
                                adapters.append({
                                    "name": desc,
                                    "driver": driver,
                                    "vram_mb": float(vram_bytes) / (1024 * 1024) if vram_bytes else 0.0
                                })
                    except Exception:
                        pass
    except Exception:
        pass
    return adapters

class FILETIME(ctypes.Structure):
    _fields_ = [('dwLowDateTime', ctypes.c_uint32), ('dwHighDateTime', ctypes.c_uint32)]

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ('dwLength', ctypes.c_ulong),
        ('dwMemoryLoad', ctypes.c_ulong),
        ('ullTotalPhys', ctypes.c_ulonglong),
        ('ullAvailPhys', ctypes.c_ulonglong),
        ('ullTotalPageFile', ctypes.c_ulonglong),
        ('ullAvailPageFile', ctypes.c_ulonglong),
        ('ullTotalVirtual', ctypes.c_ulonglong),
        ('ullAvailVirtual', ctypes.c_ulonglong),
        ('sullAvailExtendedVirtual', ctypes.c_ulonglong),
    ]


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [('CStatus', ctypes.c_uint32), ('doubleValue', ctypes.c_double)]


class _PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [('szName', ctypes.c_wchar_p), ('FmtValue', _PDH_FMT_COUNTERVALUE)]


_PDH_FMT_DOUBLE = 0x00000200
_IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
_IOCTL_STORAGE_PREDICT_FAILURE = 0x002D1100
_STORAGE_DEVICE_TEMP_PROPERTY = 56


def _valid_temp(val: Optional[float], low: float = 5.0, high: float = 125.0) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if low <= f <= high:
        return round(f, 1)
    return None

@dataclass
class GPUDevice:
    index: int
    name: str
    vendor: str  # 'NVIDIA', 'AMD', 'Intel', 'CPU'
    vram_total_mb: float = 0.0
    driver_version: str = "Unknown"
    supported_codecs: List[str] = field(default_factory=list)
    preferred_codec: str = "libx264"
    is_available: bool = True
    active_jobs: int = 0

    @property
    def display_name(self) -> str:
        if self.vendor == "CPU":
            return f"CPU - Software Encoding ({self.preferred_codec})"
        vram_str = f" ({self.vram_total_mb:.0f} MB)" if self.vram_total_mb > 0 else ""
        return f"[{self.vendor}] GPU {self.index}: {self.name}{vram_str} - {self.preferred_codec}"

@dataclass
class HardwareTelemetry:
    timestamp: float
    cpu_util: float = 0.0
    cpu_temp_c: Optional[float] = None
    ram_used_mb: float = 0.0
    ram_total_mb: float = 0.0
    ram_percent: float = 0.0
    ram_temp_c: Optional[float] = None
    hdd_util: float = 0.0
    hdd_used_gb: float = 0.0
    hdd_total_gb: float = 0.0
    hdd_temp_c: Optional[float] = None
    gpu_devices: List[Dict[str, Any]] = field(default_factory=list)

class HardwareManager:
    def __init__(
        self,
        ffmpeg_bin: Optional[str] = None,
        db: Optional[JobDatabase] = None,
        defer_probe: bool = False,
    ):
        self.ffmpeg_bin = ffmpeg_bin or find_ffmpeg_binary("ffmpeg")
        self.db = db
        self.nvidia_smi_path = self._find_nvidia_smi()
        self._compiled_encoders: Optional[Set[str]] = None
        self._probe_cache: Dict[str, bool] = {}
        self._cache_valid: bool = False
        self._prev_idle = 0
        self._prev_kernel = 0
        self._prev_user = 0
        self._init_cpu_times()

        self._telem_lock = threading.Lock()
        self._pdh_query = None
        self._pdh_disk_counter = None
        self._pdh_tz_counter = None
        self._pdh_gpu_counter = None
        self._pdh_failed = False
        self._pdh_primed = False
        self._adl_dll = None
        self._adl_ctx = None
        self._adl_cb = None
        self._adl_num_adapters = 0
        self._adl_failed = False
        self._hdd_temp_cached: Optional[float] = None
        self._hdd_temp_ts = 0.0
        self._prev_disk_busy_ms: Optional[float] = None
        self._prev_disk_ts: Optional[float] = None

        self.devices: List[GPUDevice] = []
        if defer_probe:
            self._load_cached_devices()
        else:
            self.refresh_devices()

    def close(self) -> None:
        """Release persistent Win32 PDH and AMD ADL telemetry handles."""
        with self._telem_lock:
            if self._pdh_query is not None and os.name == "nt":
                try:
                    ctypes.windll.pdh.PdhCloseQuery(self._pdh_query)
                except Exception:
                    pass
                self._pdh_query = None
                self._pdh_disk_counter = None
                self._pdh_tz_counter = None
                self._pdh_gpu_counter = None
                self._pdh_primed = False
            if self._adl_ctx is not None and self._adl_dll is not None:
                try:
                    if hasattr(self._adl_dll, "ADL2_Main_Control_Destroy"):
                        self._adl_dll.ADL2_Main_Control_Destroy(self._adl_ctx)
                except Exception:
                    pass
                self._adl_ctx = None
                self._adl_cb = None

    def _get_ffmpeg_mtime(self) -> float:
        """Return modification timestamp of configured FFmpeg binary (0.0 if unresolved)."""
        path = self.ffmpeg_bin
        if path and not os.path.isabs(path):
            resolved = shutil.which(path)
            if resolved:
                path = resolved
        try:
            if path and os.path.isfile(path):
                return os.path.getmtime(path)
        except OSError:
            pass
        return 0.0

    def _build_cache_key(self) -> List[Any]:
        """Build cache key scoped to platform, ffmpeg binary path, and binary mtime."""
        return [sys.platform, self.ffmpeg_bin or "", self._get_ffmpeg_mtime()]

    def is_cache_valid(self) -> bool:
        """Return True if hydrated devices match the current (platform, ffmpeg_bin, ffmpeg_mtime) key."""
        return self._cache_valid

    @staticmethod
    def _static_cpu_device() -> GPUDevice:
        """Return static CPU fallback device without spawning FFmpeg probe subprocesses."""
        return GPUDevice(
            index=0,
            name="Host CPU Processor",
            vendor="CPU",
            vram_total_mb=0.0,
            supported_codecs=["libx264"],
            preferred_codec="libx264",
            is_available=True,
        )

    def _load_cached_devices(self) -> None:
        """Hydrate devices from DB hw_profile_cache_json without running subprocess probes."""
        self._cache_valid = False
        fallback = [self._static_cpu_device()]
        if self.db is None:
            self.devices = fallback
            return
        try:
            raw = self.db.get_setting("hw_profile_cache_json")
            if not raw:
                self.devices = fallback
                return
            data = json.loads(raw)
            if not isinstance(data, dict):
                self.devices = fallback
                return
            current_key = self._build_cache_key()
            stored_key = data.get("key")
            self._cache_valid = (stored_key == current_key)
            # Invalidate automatically when a structured (platform, ffmpeg_bin, mtime) key mismatches
            if isinstance(stored_key, (list, tuple)) and list(stored_key) != current_key:
                self.devices = fallback
                return
            raw_devices = data.get("devices")
            if not isinstance(raw_devices, list) or not raw_devices:
                self.devices = fallback
                return
            devs: List[GPUDevice] = []
            for item in raw_devices:
                if not isinstance(item, dict) or not item.get("name") or not item.get("vendor"):
                    continue
                codecs = item.get("supported_codecs")
                codec_list = [str(c) for c in codecs] if isinstance(codecs, list) else []
                devs.append(
                    GPUDevice(
                        index=int(item.get("index", 0)),
                        name=str(item["name"]),
                        vendor=str(item["vendor"]),
                        vram_total_mb=float(item.get("vram_total_mb", 0.0)),
                        driver_version=str(item.get("driver_version", "Unknown")),
                        supported_codecs=codec_list,
                        preferred_codec=str(
                            item.get("preferred_codec") or (codec_list[0] if codec_list else "libx264")
                        ),
                        is_available=bool(item.get("is_available", True)),
                    )
                )
            if not devs:
                self.devices = fallback
                return
            if not any(d.vendor == "CPU" for d in devs):
                devs.append(self._static_cpu_device())
            self.devices = devs
        except Exception:
            self.devices = fallback

    def _save_cached_devices(self) -> None:
        """Persist discovered hardware profile to DB keyed by (platform, ffmpeg_bin, mtime)."""
        if self.db is None:
            return
        payload = {
            "key": self._build_cache_key(),
            "devices": [
                {
                    "index": d.index,
                    "name": d.name,
                    "vendor": d.vendor,
                    "vram_total_mb": d.vram_total_mb,
                    "driver_version": d.driver_version,
                    "supported_codecs": list(d.supported_codecs),
                    "preferred_codec": d.preferred_codec,
                    "is_available": d.is_available,
                }
                for d in self.devices
            ],
        }
        try:
            self.db.set_setting("hw_profile_cache_json", json.dumps(payload, ensure_ascii=False))
            self._cache_valid = True
        except Exception:
            pass

    def _find_nvidia_smi(self) -> Optional[str]:
        """Locate nvidia-smi binary across PATH or OS standard directories."""
        in_path = shutil.which("nvidia-smi")
        if in_path:
            return in_path
        if os.name == "nt":
            candidates = [
                r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
                r"C:\Windows\System32\nvidia-smi.exe",
                os.path.expandvars(r"%ProgramFiles%\NVIDIA Corporation\NVSMI\nvidia-smi.exe"),
            ]
        else:
            candidates = [
                "/usr/bin/nvidia-smi",
                "/usr/local/bin/nvidia-smi",
                "/usr/local/nvidia/bin/nvidia-smi",
            ]
        for p in candidates:
            if os.path.isfile(p):
                return p
        return None

    def _read_linux_proc_stat(self) -> Optional[tuple[int, int]]:
        """Read (idle, total) CPU jiffies from /proc/stat on Linux."""
        try:
            with open("/proc/stat", "r", encoding="utf-8") as f:
                first_line = f.readline()
            parts = first_line.split()
            if parts and parts[0] == "cpu" and len(parts) >= 5:
                vals = [int(x) for x in parts[1:]]
                idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
                total = sum(vals)
                return idle, total
        except Exception:
            pass
        return None

    def _init_cpu_times(self) -> None:
        """Initialize CPU counter baseline."""
        try:
            if os.name == "nt":
                idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
                if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                    self._prev_idle = (idle.dwHighDateTime << 32) + idle.dwLowDateTime
                    self._prev_kernel = (kernel.dwHighDateTime << 32) + kernel.dwLowDateTime
                    self._prev_user = (user.dwHighDateTime << 32) + user.dwLowDateTime
            elif psutil is not None:
                psutil.cpu_percent(interval=None)
            elif sys.platform.startswith("linux"):
                stat = self._read_linux_proc_stat()
                if stat:
                    self._prev_idle, self._prev_kernel = stat
        except Exception:
            pass

    def get_compiled_encoders(self) -> Set[str]:
        """Query supported encoders from FFmpeg once."""
        if self._compiled_encoders is not None:
            return self._compiled_encoders
        try:
            res = run_silent([self.ffmpeg_bin, "-hide_banner", "-encoders"], timeout=5.0)
            self._compiled_encoders = set()
            for line in res.stdout.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].startswith("V"):
                    self._compiled_encoders.add(parts[1])
        except Exception:
            self._compiled_encoders = set()
        return self._compiled_encoders

    def probe_encoder(self, codec_name: str) -> bool:
        """Run a lightweight 0.05-second test encode silently to verify if hardware encoder initializes.
        Uses 256x256 test raster to satisfy minimum hardware block requirements for AMD AMF and Intel QSV.
        """
        if codec_name in self._probe_cache:
            return self._probe_cache[codec_name]

        compiled = self.get_compiled_encoders()
        if compiled and codec_name not in compiled:
            self._probe_cache[codec_name] = False
            return False

        try:
            cmd = [
                self.ffmpeg_bin, "-hide_banner", "-loglevel", "error",
                "-y", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.05",
                "-c:v", codec_name, "-f", "null", "-"
            ]
            res = run_silent(cmd, timeout=4.0)
            success = (res.returncode == 0)
            self._probe_cache[codec_name] = success
            return success
        except Exception:
            self._probe_cache[codec_name] = False
            return False

    def detect_nvidia_gpus(self) -> List[GPUDevice]:
        """Detect NVIDIA GPUs using nvidia-smi query silently."""
        if not self.nvidia_smi_path:
            return []
        try:
            cmd = [
                self.nvidia_smi_path,
                "--query-gpu=index,name,memory.total,driver_version",
                "--format=csv,noheader,nounits"
            ]
            res = run_silent(cmd, timeout=3.0)
            if res.returncode != 0 or not res.stdout.strip():
                return []

            gpus = []
            for line in res.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 4:
                    idx = int(parts[0])
                    name = parts[1]
                    vram_mb = float(parts[2])
                    driver = parts[3]

                    codecs = []
                    # Check NVENC encoders only if nvidia-smi returned valid GPU
                    if self.probe_encoder("h264_nvenc"):
                        codecs.append("h264_nvenc")
                    if self.probe_encoder("hevc_nvenc"):
                        codecs.append("hevc_nvenc")
                    if self.probe_encoder("av1_nvenc"):
                        codecs.append("av1_nvenc")

                    preferred = codecs[0] if codecs else "libx264"
                    gpus.append(GPUDevice(
                        index=idx,
                        name=name,
                        vendor="NVIDIA",
                        vram_total_mb=vram_mb,
                        driver_version=driver,
                        supported_codecs=codecs,
                        preferred_codec=preferred,
                        is_available=bool(codecs)
                    ))
            return gpus
        except Exception:
            return []

    def detect_amd_gpus(self) -> List[GPUDevice]:
        """Detect AMD GPU capabilities via AMF encoder probe and Windows registry query."""
        compiled = self.get_compiled_encoders()
        if compiled and not any("amf" in enc for enc in compiled):
            return []

        codecs = []
        if self.probe_encoder("h264_amf"):
            codecs.append("h264_amf")
        if self.probe_encoder("hevc_amf"):
            codecs.append("hevc_amf")
        if self.probe_encoder("av1_amf"):
            codecs.append("av1_amf")

        if not codecs:
            return []

        # Find physical adapter info from Windows registry
        adapters = get_windows_video_adapters()
        amd_adapter = next(
            (a for a in adapters if any(kw in a["name"].lower() for kw in ("amd", "radeon", "advanced micro"))),
            None
        )

        name = amd_adapter["name"] if amd_adapter else "AMD Radeon Graphics"
        driver = amd_adapter["driver"] if amd_adapter else "Unknown"
        vram_mb = amd_adapter["vram_mb"] if amd_adapter else 0.0

        return [GPUDevice(
            index=0,
            name=name,
            vendor="AMD",
            vram_total_mb=vram_mb,
            driver_version=driver,
            supported_codecs=codecs,
            preferred_codec=codecs[0],
            is_available=True
        )]

    def detect_intel_gpus(self) -> List[GPUDevice]:
        """Detect Intel GPU capabilities via QSV encoder probe and Windows registry query."""
        compiled = self.get_compiled_encoders()
        if compiled and not any("qsv" in enc for enc in compiled):
            return []

        codecs = []
        if self.probe_encoder("h264_qsv"):
            codecs.append("h264_qsv")
        if self.probe_encoder("hevc_qsv"):
            codecs.append("hevc_qsv")

        if not codecs:
            return []

        adapters = get_windows_video_adapters()
        intel_adapter = next(
            (a for a in adapters if "intel" in a["name"].lower() and "basic" not in a["name"].lower()),
            None
        )

        name = intel_adapter["name"] if intel_adapter else "Intel QuickSync Graphics"
        driver = intel_adapter["driver"] if intel_adapter else "Unknown"
        vram_mb = intel_adapter["vram_mb"] if intel_adapter else 0.0

        return [GPUDevice(
            index=0,
            name=name,
            vendor="Intel",
            vram_total_mb=vram_mb,
            driver_version=driver,
            supported_codecs=codecs,
            preferred_codec=codecs[0],
            is_available=True
        )]

    def detect_apple_gpus(self) -> List[GPUDevice]:
        """Detect Apple Silicon / macOS VideoToolbox hardware acceleration."""
        if sys.platform != "darwin":
            return []
        compiled = self.get_compiled_encoders()
        if compiled and not any("videotoolbox" in enc for enc in compiled):
            return []

        codecs = []
        if self.probe_encoder("h264_videotoolbox"):
            codecs.append("h264_videotoolbox")
        if self.probe_encoder("hevc_videotoolbox"):
            codecs.append("hevc_videotoolbox")

        if not codecs:
            return []

        chip_name = "Apple VideoToolbox Hardware Encoder"
        try:
            res = run_silent(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=2.0)
            if res.returncode == 0 and res.stdout.strip():
                chip_name = f"{res.stdout.strip()} (VideoToolbox)"
        except Exception:
            pass

        return [GPUDevice(
            index=0,
            name=chip_name,
            vendor="Apple",
            vram_total_mb=0.0,
            driver_version="macOS VideoToolbox",
            supported_codecs=codecs,
            preferred_codec=codecs[0],
            is_available=True
        )]

    def get_cpu_device(self) -> GPUDevice:
        """Create CPU fallback device."""
        codecs = []
        if self.probe_encoder("libx264"):
            codecs.append("libx264")
        if self.probe_encoder("libx265"):
            codecs.append("libx265")
        if not codecs:
            codecs.append("libx264")

        return GPUDevice(
            index=0,
            name="Host CPU Processor",
            vendor="CPU",
            vram_total_mb=0.0,
            supported_codecs=codecs,
            preferred_codec=codecs[0],
            is_available=True
        )

    def refresh_devices(self) -> List[GPUDevice]:
        """Discover all GPU/CPU compute devices cleanly."""
        self._probe_cache.clear()
        devs: List[GPUDevice] = []

        # 1. NVIDIA (only probes NVENC if nvidia-smi is physically present)
        nv_devs = self.detect_nvidia_gpus()
        devs.extend([d for d in nv_devs if d.is_available])

        # 2. AMD
        amd_devs = self.detect_amd_gpus()
        devs.extend(amd_devs)

        # 3. Intel
        intel_devs = self.detect_intel_gpus()
        devs.extend(intel_devs)

        # 4. Apple VideoToolbox (macOS)
        apple_devs = self.detect_apple_gpus()
        devs.extend(apple_devs)

        # 5. CPU (reliable software fallback)
        cpu_dev = self.get_cpu_device()
        devs.append(cpu_dev)

        self.devices = devs
        self._save_cached_devices()
        return self.devices

    def get_system_memory(self) -> tuple[float, float, float]:
        """Return (used_mb, total_mb, percent) across Windows, Linux, and macOS."""
        try:
            if os.name == "nt":
                stat = MEMORYSTATUSEX()
                stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
                total_mb = stat.ullTotalPhys / (1024 * 1024)
                avail_mb = stat.ullAvailPhys / (1024 * 1024)
                used_mb = total_mb - avail_mb
                pct = float(stat.dwMemoryLoad)
                return used_mb, total_mb, pct

            if psutil is not None:
                vm = psutil.virtual_memory()
                return (vm.used / (1024 * 1024)), (vm.total / (1024 * 1024)), float(vm.percent)

            if sys.platform.startswith("linux") and os.path.isfile("/proc/meminfo"):
                meminfo: Dict[str, int] = {}
                with open("/proc/meminfo", "r", encoding="utf-8") as f:
                    for line in f:
                        if ":" in line:
                            k, v = line.split(":", 1)
                            parts = v.strip().split()
                            if parts and parts[0].isdigit():
                                meminfo[k.strip()] = int(parts[0])
                total_kb = meminfo.get("MemTotal", 0)
                avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
                if total_kb > 0:
                    used_kb = max(0, total_kb - avail_kb)
                    return used_kb / 1024.0, total_kb / 1024.0, (used_kb / total_kb) * 100.0
        except Exception:
            pass
        return 0.0, 0.0, 0.0

    def get_cpu_utilization(self) -> float:
        """Return instantaneous CPU utilization percentage across Windows, Linux, and macOS."""
        try:
            if os.name == "nt":
                idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
                if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                    cur_idle = (idle.dwHighDateTime << 32) + idle.dwLowDateTime
                    cur_kernel = (kernel.dwHighDateTime << 32) + kernel.dwLowDateTime
                    cur_user = (user.dwHighDateTime << 32) + user.dwLowDateTime

                    d_idle = cur_idle - self._prev_idle
                    d_kernel = cur_kernel - self._prev_kernel
                    d_user = cur_user - self._prev_user

                    self._prev_idle = cur_idle
                    self._prev_kernel = cur_kernel
                    self._prev_user = cur_user

                    total = d_kernel + d_user
                    if total > 0:
                        pct = 100.0 * (1.0 - (d_idle / total))
                        return max(0.0, min(100.0, pct))

            if psutil is not None:
                return float(psutil.cpu_percent(interval=None))

            if sys.platform.startswith("linux"):
                stat = self._read_linux_proc_stat()
                if stat:
                    cur_idle, cur_total = stat
                    d_idle = cur_idle - self._prev_idle
                    d_total = cur_total - self._prev_kernel
                    self._prev_idle = cur_idle
                    self._prev_kernel = cur_total
                    if d_total > 0:
                        pct = 100.0 * (1.0 - (d_idle / d_total))
                        return max(0.0, min(100.0, pct))
        except Exception:
            pass
        return 0.0

    def query_nvidia_telemetry(self) -> List[Dict[str, Any]]:
        """Query real-time metrics for NVIDIA GPUs silently."""
        if not self.nvidia_smi_path:
            return []
        try:
            cmd = [
                self.nvidia_smi_path,
                "--query-gpu=index,utilization.gpu,utilization.encoder,utilization.decoder,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits"
            ]
            res = run_silent(cmd, timeout=2.0)
            if res.returncode != 0:
                return []

            results = []
            for line in res.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 7:
                    try:
                        results.append({
                            "device_id": str(parts[0]),
                            "gpu_util": float(parts[1]) if parts[1] != "[Not Supported]" else 0.0,
                            "enc_util": float(parts[2]) if parts[2] != "[Not Supported]" else 0.0,
                            "dec_util": float(parts[3]) if parts[3] != "[Not Supported]" else 0.0,
                            "vram_used_mb": float(parts[4]),
                            "vram_total_mb": float(parts[5]),
                            "temp_c": float(parts[6]) if parts[6] != "[Not Supported]" else 0.0,
                        })
                    except ValueError:
                        continue
            return results
        except Exception:
            return []

    @staticmethod
    def parse_pdh_thermal_zones(samples: List[Tuple[str, float]]) -> Dict[str, Optional[float]]:
        """Extract CPU, RAM, and GPU temperatures (C) from ACPI thermal zone readings."""
        cpu_cands: List[Tuple[int, float]] = []
        ram_cands: List[float] = []
        gpu_cands: List[float] = []
        for name, raw_val in samples:
            temp_c = raw_val - 273.15 if raw_val > 200.0 else raw_val
            clean = _valid_temp(temp_c)
            if clean is None:
                continue
            low_name = str(name or "").lower()
            if any(tok in low_name for tok in ("mem", "dimm", "ddr", "ram")):
                ram_cands.append(clean)
            elif any(tok in low_name for tok in ("gfx", "gpu", "vga")):
                gpu_cands.append(clean)
            elif any(tok in low_name for tok in ("cpu", "pkg", "tcpu", "thm", "tz.cpu", "tz0")):
                cpu_cands.append((2, clean))
            elif not any(tok in low_name for tok in ("bat", "chg")):
                cpu_cands.append((1, clean))

        cpu_temp = max(cpu_cands, key=lambda item: (item[0], item[1]))[1] if cpu_cands else None
        ram_temp = max(ram_cands) if ram_cands else None
        gpu_temp = max(gpu_cands) if gpu_cands else None
        return {"cpu": cpu_temp, "ram": ram_temp, "gpu": gpu_temp}

    @staticmethod
    def parse_pdh_gpu_engines(samples: List[Tuple[str, float]]) -> Dict[str, float]:
        """Aggregate Windows WDDM GPU Engine percentages into 3D, encode, and decode loads."""
        util_3d = 0.0
        util_enc = 0.0
        util_dec = 0.0
        util_any = 0.0
        for name, raw_val in samples:
            val = max(0.0, float(raw_val or 0.0))
            if val <= 0.0:
                continue
            util_any += val
            low = str(name or "").lower()
            if "engtype_videoencode" in low:
                util_enc += val
            elif "engtype_videodecode" in low:
                util_dec += val
            elif "engtype_3d" in low or "engtype_compute" in low or "engtype_copy" in low:
                util_3d += val
        if util_3d == 0.0 and util_enc == 0.0 and util_dec == 0.0 and util_any > 0.0:
            util_3d = util_any
        return {
            "gpu_util": min(100.0, round(util_3d, 1)),
            "enc_util": min(100.0, round(util_enc, 1)),
            "dec_util": min(100.0, round(util_dec, 1)),
        }

    def _init_pdh_query_locked(self) -> bool:
        if os.name != "nt" or self._pdh_failed:
            return False
        if self._pdh_query is not None:
            return True
        try:
            pdh = ctypes.windll.pdh
            q = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(q)) != 0 or not q.value:
                self._pdh_failed = True
                return False

            c_disk = ctypes.c_void_p()
            c_tz = ctypes.c_void_p()
            c_gpu = ctypes.c_void_p()
            if pdh.PdhAddEnglishCounterW(q, r"\PhysicalDisk(_Total)\% Disk Time", 0, ctypes.byref(c_disk)) == 0:
                self._pdh_disk_counter = c_disk
            if pdh.PdhAddEnglishCounterW(q, r"\Thermal Zone Information(*)\Temperature", 0, ctypes.byref(c_tz)) == 0:
                self._pdh_tz_counter = c_tz
            if pdh.PdhAddEnglishCounterW(q, r"\GPU Engine(*)\Utilization Percentage", 0, ctypes.byref(c_gpu)) == 0:
                self._pdh_gpu_counter = c_gpu

            self._pdh_query = q
            pdh.PdhCollectQueryData(q)
            self._pdh_primed = False
            return True
        except Exception:
            self._pdh_failed = True
            return False

    @staticmethod
    def _read_pdh_array(pdh, counter) -> List[Tuple[str, float]]:
        if counter is None:
            return []
        buf_size = ctypes.c_uint32(0)
        item_cnt = ctypes.c_uint32(0)
        pdh.PdhGetFormattedCounterArrayW(counter, _PDH_FMT_DOUBLE, ctypes.byref(buf_size), ctypes.byref(item_cnt), None)
        if buf_size.value == 0:
            return []
        buf = ctypes.create_string_buffer(buf_size.value)
        rc = pdh.PdhGetFormattedCounterArrayW(counter, _PDH_FMT_DOUBLE, ctypes.byref(buf_size), ctypes.byref(item_cnt), buf)
        if rc != 0 or item_cnt.value == 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
        out: List[Tuple[str, float]] = []
        for i in range(item_cnt.value):
            if items[i].FmtValue.CStatus in (0, 1):
                out.append((items[i].szName or "", float(items[i].FmtValue.doubleValue)))
        return out

    def _poll_windows_pdh_metrics(self) -> Dict[str, Any]:
        metrics: Dict[str, Any] = {
            "disk_util": None,
            "cpu_temp": None,
            "ram_temp": None,
            "gpu_temp": None,
            "gpu_util": None,
            "enc_util": None,
            "dec_util": None,
        }
        with self._telem_lock:
            if not self._init_pdh_query_locked():
                return metrics
            try:
                pdh = ctypes.windll.pdh
                if not self._pdh_primed:
                    time.sleep(0.05)
                    self._pdh_primed = True
                if pdh.PdhCollectQueryData(self._pdh_query) != 0:
                    return metrics

                if self._pdh_disk_counter is not None:
                    val = _PDH_FMT_COUNTERVALUE()
                    if pdh.PdhGetFormattedCounterValue(self._pdh_disk_counter, _PDH_FMT_DOUBLE, None, ctypes.byref(val)) == 0:
                        metrics["disk_util"] = max(0.0, min(100.0, round(val.doubleValue, 1)))

                if self._pdh_tz_counter is not None:
                    tz_parsed = self.parse_pdh_thermal_zones(self._read_pdh_array(pdh, self._pdh_tz_counter))
                    metrics["cpu_temp"] = tz_parsed["cpu"]
                    metrics["ram_temp"] = tz_parsed["ram"]
                    metrics["gpu_temp"] = tz_parsed["gpu"]

                if self._pdh_gpu_counter is not None:
                    gpu_samples = self._read_pdh_array(pdh, self._pdh_gpu_counter)
                    if gpu_samples:
                        gpu_parsed = self.parse_pdh_gpu_engines(gpu_samples)
                        metrics["gpu_util"] = gpu_parsed["gpu_util"]
                        metrics["enc_util"] = gpu_parsed["enc_util"]
                        metrics["dec_util"] = gpu_parsed["dec_util"]
            except Exception:
                pass
        return metrics

    def _poll_amd_adl_temp(self) -> Optional[float]:
        """Query live AMD GPU temperature (C) via atiadlxx.dll when present."""
        if os.name != "nt":
            return None
        with self._telem_lock:
            if self._adl_failed:
                return None
            try:
                if self._adl_ctx is None:
                    adl = ctypes.WinDLL("atiadlxx.dll")
                    if not hasattr(adl, "ADL2_Main_Control_Create"):
                        self._adl_failed = True
                        return None
                    libc = ctypes.cdll.msvcrt
                    libc.malloc.restype = ctypes.c_void_p
                    malloc_cb_t = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)
                    cb = malloc_cb_t(lambda sz: libc.malloc(sz))
                    ctx = ctypes.c_void_p()
                    if adl.ADL2_Main_Control_Create(cb, 1, ctypes.byref(ctx)) != 0 or not ctx.value:
                        self._adl_failed = True
                        return None
                    num = ctypes.c_int(0)
                    adl.ADL2_Adapter_NumberOfAdapters_Get(ctx, ctypes.byref(num))
                    self._adl_dll = adl
                    self._adl_cb = cb
                    self._adl_ctx = ctx
                    self._adl_num_adapters = max(0, int(num.value))

                adl = self._adl_dll
                ctx = self._adl_ctx
                best: Optional[float] = None
                for idx in range(min(self._adl_num_adapters, 8)):
                    if hasattr(adl, "ADL2_OverdriveN_Temperature_Get"):
                        raw_milli = ctypes.c_int(0)
                        if adl.ADL2_OverdriveN_Temperature_Get(ctx, idx, 1, ctypes.byref(raw_milli)) == 0:
                            t = _valid_temp(raw_milli.value / 1000.0)
                            if t is not None:
                                best = t if best is None else max(best, t)
                    if best is None and hasattr(adl, "ADL2_Overdrive5_Temperature_Get"):
                        class _ADLTemp(ctypes.Structure):
                            _fields_ = [("iSize", ctypes.c_int), ("iTemperature", ctypes.c_int)]

                        t_struct = _ADLTemp(ctypes.sizeof(_ADLTemp), 0)
                        if adl.ADL2_Overdrive5_Temperature_Get(ctx, idx, 0, ctypes.byref(t_struct)) == 0:
                            t = _valid_temp(t_struct.iTemperature / 1000.0)
                            if t is not None:
                                best = t if best is None else max(best, t)
                return best
            except OSError:
                self._adl_failed = True
                return None
            except Exception:
                return None

    def _poll_posix_temps(self) -> Dict[str, Optional[float]]:
        """Read CPU, RAM, GPU, and HDD temperatures on Linux/macOS via psutil or sysfs."""
        temps: Dict[str, Optional[float]] = {"cpu": None, "ram": None, "gpu": None, "hdd": None}
        if os.name == "nt":
            return temps
        if psutil is not None and hasattr(psutil, "sensors_temperatures"):
            try:
                sensor_map = psutil.sensors_temperatures() or {}
                for chip, entries in sensor_map.items():
                    chip_l = str(chip).lower()
                    for entry in entries:
                        val = _valid_temp(getattr(entry, "current", None))
                        if val is None:
                            continue
                        lbl_l = str(getattr(entry, "label", "") or "").lower()
                        combined = f"{chip_l} {lbl_l}"
                        if any(k in combined for k in ("nvme", "drivetemp", "sata", "hdd", "ssd", "composite")):
                            temps["hdd"] = val if temps["hdd"] is None else max(temps["hdd"], val)
                        elif any(k in combined for k in ("jc42", "spd5118", "dimm", "ddr", "sodimm")):
                            temps["ram"] = val if temps["ram"] is None else max(temps["ram"], val)
                        elif any(k in combined for k in ("amdgpu", "radeon", "nouveau", "edge", "junction", "gpu")):
                            temps["gpu"] = val if temps["gpu"] is None else max(temps["gpu"], val)
                        elif any(k in combined for k in ("coretemp", "k10temp", "zenpower", "cpu", "tctl", "tdie", "package", "acpitz")):
                            temps["cpu"] = val if temps["cpu"] is None else max(temps["cpu"], val)
            except Exception:
                pass
        if temps["cpu"] is None and sys.platform.startswith("linux"):
            try:
                tz_root = "/sys/class/thermal"
                if os.path.isdir(tz_root):
                    for name in os.listdir(tz_root):
                        if not name.startswith("thermal_zone"):
                            continue
                        tp = os.path.join(tz_root, name, "temp")
                        if os.path.isfile(tp):
                            raw = float(open(tp, "r", encoding="utf-8").read().strip())
                            val = _valid_temp(raw / 1000.0 if raw > 200.0 else raw)
                            if val is not None:
                                temps["cpu"] = val if temps["cpu"] is None else max(temps["cpu"], val)
            except Exception:
                pass
        return temps

    @staticmethod
    def parse_ata_smart_temp(vendor_specific: bytes) -> Optional[float]:
        """Extract Celsius temperature from ATA SMART 512-byte attribute table (attr 194 / 190)."""
        if not vendor_specific or len(vendor_specific) < 362:
            return None
        preferred_194: Optional[float] = None
        fallback_190: Optional[float] = None
        for i in range(30):
            off = 2 + i * 12
            if off + 12 > len(vendor_specific):
                break
            attr_id = vendor_specific[off]
            if attr_id == 0:
                continue
            raw_temp = vendor_specific[off + 5]
            t = _valid_temp(raw_temp, low=5.0, high=115.0)
            if t is None:
                continue
            if attr_id == 194:
                preferred_194 = t
            elif attr_id == 190:
                fallback_190 = t
        return preferred_194 if preferred_194 is not None else fallback_190

    def _query_hdd_temp_windows(self, now: float) -> Optional[float]:
        """Poll Windows storage temperature via NVMe TemperatureProperty and ATA SMART PredictFailure (throttled 10s)."""
        if os.name != "nt":
            return None
        with self._telem_lock:
            if now - self._hdd_temp_ts < 10.0:
                return self._hdd_temp_cached
        k32 = ctypes.windll.kernel32
        best: Optional[float] = None
        for idx in range(4):
            h = k32.CreateFileW(rf"\\.\PhysicalDrive{idx}", 0, 3, None, 3, 0, None)
            if h in (-1, 0, 0xFFFFFFFFFFFFFFFF):
                continue
            try:
                drive_t: Optional[float] = None
                # 1. NVMe / StorPort StorageDeviceTemperatureProperty
                in_buf = (ctypes.c_uint32 * 3)(_STORAGE_DEVICE_TEMP_PROPERTY, 0, 0)
                out_buf = ctypes.create_string_buffer(256)
                br = ctypes.c_uint32(0)
                if k32.DeviceIoControl(h, _IOCTL_STORAGE_QUERY_PROPERTY, in_buf, 12, out_buf, 256, ctypes.byref(br), None):
                    raw = out_buf.raw[: br.value]
                    if len(raw) >= 32:
                        cnt = struct.unpack_from("<H", raw, 12)[0]
                        for s_idx in range(min(cnt, (len(raw) - 24) // 16)):
                            raw_t = struct.unpack_from("<h", raw, 26 + s_idx * 16)[0]
                            t = _valid_temp(raw_t, low=5.0, high=115.0)
                            if t is not None:
                                drive_t = t if drive_t is None else max(drive_t, t)

                # 2. SATA AHCI ATA SMART attributes (non-admin IOCTL_STORAGE_PREDICT_FAILURE)
                if drive_t is None:
                    smart_buf = ctypes.create_string_buffer(516)
                    br2 = ctypes.c_uint32(0)
                    if k32.DeviceIoControl(h, _IOCTL_STORAGE_PREDICT_FAILURE, None, 0, smart_buf, 516, ctypes.byref(br2), None) and br2.value >= 366:
                        drive_t = self.parse_ata_smart_temp(smart_buf.raw[4 : br2.value])

                if drive_t is not None:
                    best = drive_t if best is None else max(best, drive_t)
            except Exception:
                pass
            finally:
                k32.CloseHandle(h)
        with self._telem_lock:
            self._hdd_temp_cached = best
            self._hdd_temp_ts = now
        return best

    def _query_disk_space_and_busy(self, now: float, pdh_disk_util: Optional[float]) -> Tuple[float, float, float]:
        """Return (disk_busy_pct, used_gb, total_gb)."""
        used_gb = 0.0
        total_gb = 0.0
        try:
            anchor = os.path.splitdrive(os.getcwd())[0] + "\\" if os.name == "nt" else "/"
            du = shutil.disk_usage(anchor)
            total_gb = du.total / (1024 ** 3)
            used_gb = du.used / (1024 ** 3)
        except Exception:
            pass

        busy_pct = pdh_disk_util
        if busy_pct is None and psutil is not None:
            try:
                io = psutil.disk_io_counters()
                busy_ms = getattr(io, "busy_time", None) if io is not None else None
                if busy_ms is not None:
                    with self._telem_lock:
                        if self._prev_disk_busy_ms is not None and self._prev_disk_ts is not None:
                            dt_ms = max(1.0, (now - self._prev_disk_ts) * 1000.0)
                            busy_pct = max(0.0, min(100.0, ((float(busy_ms) - self._prev_disk_busy_ms) / dt_ms) * 100.0))
                        self._prev_disk_busy_ms = float(busy_ms)
                        self._prev_disk_ts = now
            except Exception:
                pass
        if busy_pct is None and total_gb > 0:
            busy_pct = max(0.0, min(100.0, (used_gb / total_gb) * 100.0))
        return round(float(busy_pct or 0.0), 1), round(used_gb, 1), round(total_gb, 1)

    def get_hardware_telemetry(self) -> HardwareTelemetry:
        """Poll instantaneous telemetry across CPU, RAM, HDD/SSD, and GPUs (util + temps)."""
        cpu_util = self.get_cpu_utilization()
        ram_used, ram_total, ram_pct = self.get_system_memory()
        now = time.time()

        if os.name == "nt":
            pdh_data = self._poll_windows_pdh_metrics()
            cpu_temp_c = pdh_data["cpu_temp"]
            ram_temp_c = pdh_data["ram_temp"]
            gpu_temp_fallback = self._poll_amd_adl_temp() or pdh_data["gpu_temp"]
            hdd_temp_c = self._query_hdd_temp_windows(now)
            hdd_util, hdd_used_gb, hdd_total_gb = self._query_disk_space_and_busy(now, pdh_data["disk_util"])
        else:
            pdh_data = {"gpu_util": None, "enc_util": None, "dec_util": None}
            posix_temps = self._poll_posix_temps()
            cpu_temp_c = posix_temps["cpu"]
            ram_temp_c = posix_temps["ram"]
            gpu_temp_fallback = posix_temps["gpu"]
            hdd_temp_c = posix_temps["hdd"]
            hdd_util, hdd_used_gb, hdd_total_gb = self._query_disk_space_and_busy(now, None)

        gpu_metrics = self.query_nvidia_telemetry()
        if not gpu_metrics:
            # Metrics for AMD, Intel, Apple, and CPU devices
            for dev in self.devices:
                if dev.vendor == "CPU":
                    g_util = cpu_util
                    e_util = cpu_util
                    d_util = 0.0
                    g_temp = cpu_temp_c if cpu_temp_c is not None else 0.0
                else:
                    g_util = pdh_data["gpu_util"] if pdh_data["gpu_util"] is not None else (40.0 if dev.active_jobs > 0 else 0.0)
                    e_util = pdh_data["enc_util"] if pdh_data["enc_util"] is not None else (85.0 if dev.active_jobs > 0 else 0.0)
                    d_util = pdh_data["dec_util"] if pdh_data["dec_util"] is not None else 0.0
                    g_temp = gpu_temp_fallback if gpu_temp_fallback is not None else 0.0
                vram_used = min(dev.vram_total_mb, 420.0 * dev.active_jobs) if dev.vram_total_mb > 0 else 0.0
                gpu_metrics.append({
                    "device_id": str(dev.index),
                    "device_name": dev.name,
                    "vendor": dev.vendor,
                    "gpu_util": g_util,
                    "enc_util": e_util,
                    "dec_util": d_util,
                    "vram_used_mb": vram_used,
                    "vram_total_mb": dev.vram_total_mb,
                    "temp_c": round(float(g_temp), 1) if g_temp else 0.0,
                })

        return HardwareTelemetry(
            timestamp=now,
            cpu_util=cpu_util,
            cpu_temp_c=cpu_temp_c,
            ram_used_mb=ram_used,
            ram_total_mb=ram_total,
            ram_percent=ram_pct,
            ram_temp_c=ram_temp_c,
            hdd_util=hdd_util,
            hdd_used_gb=hdd_used_gb,
            hdd_total_gb=hdd_total_gb,
            hdd_temp_c=hdd_temp_c,
            gpu_devices=gpu_metrics,
        )

    @staticmethod
    def _valid_temp(raw: Any) -> Optional[float]:
        """Return temperature in °C when finite numeric and >= 5.0°C, else None."""
        if raw is None:
            return None
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(val):
            return None
        return val if val >= 5.0 else None

    @staticmethod
    def extract_max_temperature(telem: Any) -> Tuple[Optional[float], str]:
        """Extract ``(max_temp_c, source_label)`` across HardwareTelemetry objects or telemetry dicts."""
        if telem is None:
            return None, ""

        temps: List[Tuple[str, float]] = []
        if isinstance(telem, dict):
            for key, default_lbl in (
                ("cpu_temp_c", "CPU"),
                ("cpu_temp", "CPU"),
                ("gpu_temp_c", "GPU"),
                ("gpu_temp", "GPU"),
                ("temp_c", "GPU"),
                ("max_temp_c", "Sensor"),
            ):
                val = HardwareManager._valid_temp(telem.get(key))
                if val is not None:
                    temps.append((default_lbl, val))
            gpu_list = telem.get("gpu_devices") or ()
        else:
            cpu_val = HardwareManager._valid_temp(getattr(telem, "cpu_temp_c", None))
            if cpu_val is not None:
                temps.append(("CPU", cpu_val))
            gpu_list = getattr(telem, "gpu_devices", None) or ()

        for idx, gpu in enumerate(gpu_list):
            if not isinstance(gpu, dict):
                continue
            gpu_val = HardwareManager._valid_temp(gpu.get("temp_c"))
            if gpu_val is not None:
                label = str(gpu.get("device_name") or f"GPU {gpu.get('device_id', idx)}").strip() or f"GPU {idx}"
                temps.append((label, gpu_val))

        if not temps:
            return None, ""
        hottest_src, max_temp = max(temps, key=lambda item: item[1])
        return max_temp, hottest_src

    def encoder_inventory_summary(self) -> List[Dict[str, Any]]:
        """Return a structured summary of detected multi-GPU and CPU encoders."""
        summary: List[Dict[str, Any]] = []
        for d in self.devices:
            summary.append(
                {
                    "index": d.index,
                    "name": d.name,
                    "vendor": d.vendor,
                    "preferred_codec": d.preferred_codec,
                    "supported_codecs": list(d.supported_codecs),
                    "active_jobs": int(d.active_jobs),
                    "is_available": bool(d.is_available),
                }
            )
        return summary

    @staticmethod
    def evaluate_thermal_guard(
        telem: Any,
        threshold_c: float = 85.0,
        hysteresis_c: float = 5.0,
        currently_paused: bool = False,
    ) -> Tuple[bool, str]:
        """Evaluate CPU/GPU temperature guard with hysteresis; returns ``(should_pause, reason)``."""
        if telem is None:
            return False, ""

        max_temp, hottest_src = HardwareManager.extract_max_temperature(telem)
        if max_temp is None:
            if currently_paused:
                return False, "No active thermal sensors (> 0°C); resuming"
            return False, ""

        limit = float(threshold_c)
        resume_limit = limit - max(0.0, float(hysteresis_c))

        if not currently_paused:
            if max_temp >= limit:
                return True, f"{hottest_src} temperature {max_temp:.1f}°C >= {limit:.0f}°C limit"
            return False, ""

        if max_temp > resume_limit:
            return True, f"{hottest_src} cooling ({max_temp:.1f}°C > {resume_limit:.0f}°C resume)"
        return False, f"{hottest_src} cooled to {max_temp:.1f}°C (<= {resume_limit:.0f}°C)"

    def select_best_device(self, preferred_device: str = "Auto") -> GPUDevice:
        """Select best compute device based on multi-GPU scheduling policy."""
        if not self.devices:
            return self.get_cpu_device()

        if preferred_device != "Auto":
            for d in self.devices:
                if preferred_device.lower() in d.display_name.lower():
                    return d
                if preferred_device.lower() in d.vendor.lower():
                    return d

        hw_gpus = [d for d in self.devices if d.vendor != "CPU" and d.is_available]
        if hw_gpus:
            telemetry = {m.get("device_id"): m.get("enc_util", 0.0) for m in self.query_nvidia_telemetry()}
            hw_gpus.sort(key=lambda g: (g.active_jobs, telemetry.get(str(g.index), 0.0)))
            return hw_gpus[0]

        return self.devices[-1]

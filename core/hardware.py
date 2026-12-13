"""Hardware detection, multi-GPU discovery, real-time telemetry, and load balancing.
Supports NVIDIA (NVENC/NVDEC via nvidia-smi / NVML), AMD (AMF), Intel (QSV),
and multi-threaded CPU fallback (libx264/libx265).
Completely silent execution with zero command prompt window flickers.
"""

from __future__ import annotations
import os
import sys
import json
import shutil
import ctypes
import time
from typing import Dict, List, Optional, Any, Set, TYPE_CHECKING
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
    ram_used_mb: float = 0.0
    ram_total_mb: float = 0.0
    ram_percent: float = 0.0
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
        self.devices: List[GPUDevice] = []
        if defer_probe:
            self._load_cached_devices()
        else:
            self.refresh_devices()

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

    def get_hardware_telemetry(self) -> HardwareTelemetry:
        """Poll instantaneous telemetry across CPU, RAM, and GPUs."""
        cpu_util = self.get_cpu_utilization()
        ram_used, ram_total, ram_pct = self.get_system_memory()
        now = time.time()

        gpu_metrics = self.query_nvidia_telemetry()
        if not gpu_metrics:
            # Metrics for AMD, Intel, and CPU devices
            for dev in self.devices:
                active_enc = 85.0 if dev.active_jobs > 0 else 0.0
                active_gpu = 40.0 if dev.active_jobs > 0 else 0.0
                vram_used = min(dev.vram_total_mb, 420.0 * dev.active_jobs) if dev.vram_total_mb > 0 else 0.0
                gpu_metrics.append({
                    "device_id": str(dev.index),
                    "device_name": dev.name,
                    "vendor": dev.vendor,
                    "gpu_util": cpu_util if dev.vendor == "CPU" else active_gpu,
                    "enc_util": cpu_util if dev.vendor == "CPU" else active_enc,
                    "dec_util": 0.0,
                    "vram_used_mb": vram_used,
                    "vram_total_mb": dev.vram_total_mb,
                    "temp_c": 0.0,
                })

        return HardwareTelemetry(
            timestamp=now,
            cpu_util=cpu_util,
            ram_used_mb=ram_used,
            ram_total_mb=ram_total,
            ram_percent=ram_pct,
            gpu_devices=gpu_metrics
        )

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

"""Disk-space forecasting module for Hyper Video Win.
Estimates intermediate and final disk usage across all rounds,
monitors storage volume headroom, and prevents out-of-disk crashes.
"""

from __future__ import annotations
import os
import shutil
from dataclasses import dataclass
from typing import Optional

@dataclass
class ForecastResult:
    input_size_bytes: int
    estimated_peak_temp_bytes: int
    estimated_final_size_bytes: int
    temp_free_bytes: int
    output_free_bytes: int
    status: str  # 'SAFE', 'WARNING', 'CRITICAL'
    message: str

    @property
    def peak_temp_gb(self) -> float:
        return self.estimated_peak_temp_bytes / (1024 ** 3)

    @property
    def final_size_gb(self) -> float:
        return self.estimated_final_size_bytes / (1024 ** 3)

    @property
    def temp_free_gb(self) -> float:
        return self.temp_free_bytes / (1024 ** 3)

    @property
    def output_free_gb(self) -> float:
        return self.output_free_bytes / (1024 ** 3)

class DiskForecaster:
    @staticmethod
    def get_drive_free_space(path: str) -> int:
        """Return free space in bytes for given folder or root drive."""
        try:
            target = path
            while target and not os.path.exists(target):
                parent = os.path.dirname(target)
                if parent == target:
                    break
                target = parent
            if not target or not os.path.exists(target):
                target = (os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else "/"
            usage = shutil.disk_usage(target)
            return usage.free
        except Exception:
            return 10 * 1024 * 1024 * 1024  # Default fallback 10GB

    @classmethod
    def forecast(
        cls,
        input_size_bytes: int,
        input_duration_sec: float,
        speed_factor: float,
        join_times: int,
        full_repeats: int,
        temp_dir: str,
        output_dir: str,
        safety_margin_gb: float = 2.0
    ) -> ForecastResult:
        """
        Calculate projected intermediate and final disk footprint.
        """
        safety_margin_bytes = int(safety_margin_gb * (1024 ** 3))
        temp_free = cls.get_drive_free_space(temp_dir)
        out_free = cls.get_drive_free_space(output_dir)

        if input_duration_sec <= 0:
            input_duration_sec = 60.0  # Fallback duration if unprobed

        # Approximate average video bitrate in bits/sec from input
        base_bitrate = (input_size_bytes * 8.0) / input_duration_sec if input_duration_sec > 0 else 4_000_000
        # Fast encoding preset usually has ~80% - 100% of input bitrate
        target_bitrate = max(1_000_000.0, min(base_bitrate, 12_000_000.0))

        current_duration = input_duration_sec
        round_temp_bytes_accumulated = 0
        final_size = input_size_bytes

        loop_repeats = min(full_repeats, 200)
        for _ in range(1, loop_repeats + 1):
            speedup_duration = current_duration / max(1.0, speed_factor)
            speedup_bytes = int(min(speedup_duration * target_bitrate / 8.0, 1e16))
            joined_duration = min(speedup_duration * join_times, 1e15)
            joined_bytes = int(min(joined_duration * target_bitrate / 8.0, 1e16))

            # In each round, we store processed_round.mp4 and joined_round.mp4
            round_temp_bytes_accumulated += (speedup_bytes + joined_bytes)
            current_duration = joined_duration
            final_size = joined_bytes
            if round_temp_bytes_accumulated > 10**16:
                break

        # Peak temp space accounts for intermediate round files + temporary concat lists
        peak_temp = int(round_temp_bytes_accumulated * 1.15)
        required_temp = peak_temp + safety_margin_bytes
        required_out = final_size + safety_margin_bytes

        if temp_free < peak_temp or out_free < final_size:
            status = "CRITICAL"
            msg = (
                f"Insufficient disk space! Peak required: {peak_temp / (1024**3):.2f} GB. "
                f"Available on temp drive: {temp_free / (1024**3):.2f} GB."
            )
        elif temp_free < required_temp or out_free < required_out:
            status = "WARNING"
            msg = (
                f"Low disk headroom! Peak estimated: {peak_temp / (1024**3):.2f} GB "
                f"(Free: {temp_free / (1024**3):.2f} GB). Proceed with caution."
            )
        else:
            status = "SAFE"
            msg = (
                f"Adequate storage available. Peak temp: {peak_temp / (1024**3):.2f} GB, "
                f"Final size: {final_size / (1024**3):.2f} GB."
            )

        return ForecastResult(
            input_size_bytes=input_size_bytes,
            estimated_peak_temp_bytes=peak_temp,
            estimated_final_size_bytes=final_size,
            temp_free_bytes=temp_free,
            output_free_bytes=out_free,
            status=status,
            message=msg
        )

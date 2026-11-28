"""Audio processing module with atempo chaining, True-Peak limiter,
volume boost, and dynamic audio normalization for Hyper Video Win.
"""

from __future__ import annotations
import math
from typing import List, Optional

class AudioEngine:
    @staticmethod
    def build_audio_filter(
        speed_factor: float,
        boost_percent: float = 150.0,
        enable_limiter: bool = True,
        enable_loudnorm: bool = False,
        sample_rate: int = 48000
    ) -> Optional[str]:
        """
        Build an FFmpeg complex/simple audio filter string.
        Handles cascading atempo filters, high-speed resampling,
        gain scaling, dynamic normalization, and peak limiting.
        """
        if speed_factor <= 0:
            raise ValueError(f"Speed factor must be positive, got {speed_factor}")

        filters: List[str] = []

        # 1. Speed Adjustment (atempo supports 0.5 <= factor <= 2.0)
        # For extreme speeds (> 64x), use hybrid asetrate + aresample + atempo to avoid
        # excessive chained atempo filters that degrade quality and exhaust FFmpeg buffers.
        if speed_factor > 64.0:
            # Resample pitch/speed up by up to 16x via sample rate manipulation
            rate_factor = min(16.0, math.sqrt(speed_factor))
            remaining = speed_factor / rate_factor

            # Multiply sample rate then down-resample back to target rate
            filters.append(f"asetrate={int(sample_rate * rate_factor)}")
            filters.append(f"aresample={sample_rate}")

            # Chain remaining speedup with atempo
            while remaining > 2.0:
                filters.append("atempo=2.0")
                remaining /= 2.0
            if remaining > 1.001:
                filters.append(f"atempo={remaining:.5f}")
        elif speed_factor > 1.0:
            # Normal speedup: chain atempo=2.0
            remaining = speed_factor
            while remaining > 2.0:
                filters.append("atempo=2.0")
                remaining /= 2.0
            if remaining > 1.001:
                filters.append(f"atempo={remaining:.5f}")
        elif speed_factor < 1.0:
            # Slowdown: chain atempo=0.5
            remaining = speed_factor
            while remaining < 0.5:
                filters.append("atempo=0.5")
                remaining /= 0.5
            if remaining < 0.999:
                filters.append(f"atempo={remaining:.5f}")

        # 2. Volume Boost / Gain
        boost_gain = max(0.0, boost_percent / 100.0)
        if abs(boost_gain - 1.0) > 0.01:
            filters.append(f"volume={boost_gain:.3f}")

        # 3. Dynamic Loudness Normalization (optional)
        if enable_loudnorm:
            # Broadcast EBU R128 loudness normalization
            filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")

        # 4. True-Peak Audio Limiter
        # Catches boosted peaks to prevent harsh digital clipping distortion (0 dBFS overs)
        if enable_limiter:
            # alimiter: attack=5ms, release=50ms, limit=0.95 (-0.45 dBFS)
            filters.append("alimiter=level_in=1.0:level_out=0.95:limit=0.95:attack=5:release=50:asc=0")

        # Final resample to target audio sample rate for consistency
        filters.append(f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts=stereo")

        return ",".join(filters) if filters else None

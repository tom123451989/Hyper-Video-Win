"""100x Audio Looper Engine (loop100 desktop port).

Provides HTML5 responsive multi-audio grid with Master Play/Pause/Loop/Volume controls
plus exact 10x batch-of-10 controls (Play 1-10/Pause 1-10 .. Play 91-100/Pause 91-100).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_AUDIO_COUNT = 100
MAX_AUDIO_COUNT = 200
MAX_RECENT_AUDIO = 15

BATCH_RANGES: List[Tuple[int, int]] = [(i * 10, (i + 1) * 10) for i in range(10)]


def build_loop100_html(
    media_url: str,
    player_count: int = DEFAULT_AUDIO_COUNT,
    loop_enabled: bool = True,
    volume_pct: int = 100,
    autoplay_on_load: bool = False,
    dark_mode: bool = True,
) -> str:
    """Generate clean 100-player (configurable 1..200) looping audio HTML view."""
    count = max(1, min(MAX_AUDIO_COUNT, int(player_count)))
    vol = max(0.0, min(1.0, float(volume_pct) / 100.0))

    bg = "#0d121d" if dark_mode else "#f4f6fa"
    card_bg = "#161e2e" if dark_mode else "#ffffff"
    border = "#28354d" if dark_mode else "#d5dce8"
    fg = "#f1f5f9" if dark_mode else "#111827"
    muted = "#94a3b8" if dark_mode else "#4b5563"

    cfg_json = json.dumps(
        {
            "mediaUrl": media_url,
            "count": count,
            "loopEnabled": bool(loop_enabled),
            "volume": vol,
            "autoplay": bool(autoplay_on_load),
        }
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>100x Audio Looper</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 14px;
    background: {bg}; color: {fg};
    font-family: "Segoe UI", system-ui, sans-serif;
  }}
  #players {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
    gap: 12px;
  }}
  .player-box {{
    border: 1px solid {border};
    padding: 10px;
    background: {card_bg};
    border-radius: 10px;
  }}
  .player-title {{
    margin: 0 0 8px 0;
    font-size: 13px;
    font-weight: 600;
    color: {muted};
  }}
  audio {{
    width: 100%;
    height: 36px;
  }}
</style>
</head>
<body>
<div id="players"></div>
<script>
const CFG = {cfg_json};
const audios = [];
const wrap = document.getElementById('players');
const frag = document.createDocumentFragment();
for (let i = 0; i < CFG.count; i++) {{
  const box = document.createElement('div');
  box.className = 'player-box';
  const title = document.createElement('p');
  title.className = 'player-title';
  title.textContent = 'Player #' + (i + 1);
  const a = document.createElement('audio');
  a.controls = true;
  a.loop = CFG.loopEnabled;
  a.autoplay = CFG.autoplay;
  a.volume = CFG.volume;
  a.preload = 'auto';
  a.src = CFG.mediaUrl;
  audios.push(a);
  box.appendChild(title);
  box.appendChild(a);
  frag.appendChild(box);
}}
wrap.appendChild(frag);
if (CFG.autoplay) {{
  audios.forEach((a) => {{ try {{ a.play().catch(() => {{}}); }} catch (e) {{}} }});
}}

window.loop100PlayAll = function() {{
  audios.forEach((a) => {{ a.play().catch(() => {{}}); }});
}};
window.loop100PauseAll = function() {{
  audios.forEach((a) => {{ try {{ a.pause(); }} catch (e) {{}} }});
}};
window.loop100PlayRange = function(start, end) {{
  const hi = Math.min(audios.length, end);
  for (let i = Math.max(0, start); i < hi; i++) {{
    audios[i].play().catch(() => {{}});
  }}
}};
window.loop100PauseRange = function(start, end) {{
  const hi = Math.min(audios.length, end);
  for (let i = Math.max(0, start); i < hi; i++) {{
    try {{ audios[i].pause(); }} catch (e) {{}}
  }}
}};
window.loop100SetLoop = function(on) {{
  audios.forEach((a) => {{ a.loop = !!on; }});
}};
window.loop100SetVolume = function(pct) {{
  const v = Math.max(0, Math.min(1, Number(pct) / 100.0));
  audios.forEach((a) => {{ a.volume = v; }});
}};
</script>
</body>
</html>
"""


class Loop100Engine:
    """Persistent state model for 100x Audio Looper (loop100)."""

    def __init__(self, state_dict: Optional[Dict[str, Any]] = None) -> None:
        self.last_audio_path: str = ""
        self.player_count: int = DEFAULT_AUDIO_COUNT
        self.volume_pct: int = 100
        self.loop_enabled: bool = True
        self.recent_audio_files: List[str] = []
        if state_dict:
            self.load_dict(state_dict)

    def load_dict(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        self.last_audio_path = str(data.get("last_audio_path") or "")
        try:
            self.player_count = max(1, min(MAX_AUDIO_COUNT, int(data.get("player_count") or DEFAULT_AUDIO_COUNT)))
        except Exception:
            self.player_count = DEFAULT_AUDIO_COUNT
        try:
            self.volume_pct = max(0, min(100, int(data.get("volume_pct", 100))))
        except Exception:
            self.volume_pct = 100
        self.loop_enabled = bool(data.get("loop_enabled", True))
        self.recent_audio_files = [
            str(p) for p in (data.get("recent_audio_files") or []) if p
        ][:MAX_RECENT_AUDIO]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "last_audio_path": self.last_audio_path,
            "player_count": int(self.player_count),
            "volume_pct": int(self.volume_pct),
            "loop_enabled": bool(self.loop_enabled),
            "recent_audio_files": list(self.recent_audio_files[:MAX_RECENT_AUDIO]),
        }

    def record_audio_path(self, path: str) -> None:
        self.last_audio_path = path
        cleaned = [p for p in self.recent_audio_files if p != path]
        cleaned.insert(0, path)
        self.recent_audio_files = cleaned[:MAX_RECENT_AUDIO]

"""100x Audio Looper Engine (loop100 desktop port).

Provides HTML5 responsive multi-audio grid with Master Play/Pause/Loop/Volume controls
plus exact 10x batch-of-10 controls (Play 1-10/Pause 1-10 .. Play 91-100/Pause 91-100).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import math
from typing import Any, Dict, List, Optional, Tuple, Union

DEFAULT_AUDIO_COUNT = 100
MAX_AUDIO_COUNT = 200
MAX_RECENT_AUDIO = 15
DEFAULT_DUCK_RATIO = 0.35
LOOP100_SCENES_SETTING_KEY = "loop100_scenes_json"

BATCH_RANGES: List[Tuple[int, int]] = [(i * 10, (i + 1) * 10) for i in range(10)]


def compute_effective_gain(
    base_volume_pct: int,
    fade_factor: float = 1.0,
    duck_active: bool = False,
    duck_ratio: float = DEFAULT_DUCK_RATIO,
) -> int:
    """Compute effective integer volume (0..100) after fade ramp and optional auto-ducking."""
    try:
        base = max(0.0, min(100.0, float(base_volume_pct)))
        if not math.isfinite(base):
            base = 100.0
    except Exception:
        base = 100.0
    try:
        fade = max(0.0, min(1.0, float(fade_factor)))
        if not math.isfinite(fade):
            fade = 1.0
    except Exception:
        fade = 1.0
    try:
        duck = max(0.05, min(1.0, float(duck_ratio)))
        if not math.isfinite(duck):
            duck = DEFAULT_DUCK_RATIO
    except Exception:
        duck = DEFAULT_DUCK_RATIO
    eff = base * fade * (duck if duck_active else 1.0)
    return max(0, min(100, int(round(eff))))


@dataclass
class Loop100Scene:
    """Soundscape mixer preset aligned with WorkflowPipeline's ``loop100_scene`` step."""

    name: str
    audio_path: str = ""
    player_count: int = DEFAULT_AUDIO_COUNT
    volume_pct: int = 100
    loop_enabled: bool = True
    auto_duck: bool = False
    duck_ratio: float = DEFAULT_DUCK_RATIO
    fade_ms: int = 1000
    ab_enabled: bool = False
    ab_a: float = 0.0
    ab_b: float = 0.0
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["name"] = str(self.name or "").strip() or "Soundscape Scene"
        d["audio_path"] = str(self.audio_path or "").strip()
        d["player_count"] = max(1, min(MAX_AUDIO_COUNT, int(self.player_count or DEFAULT_AUDIO_COUNT)))
        d["volume_pct"] = max(0, min(100, int(self.volume_pct if self.volume_pct is not None else 100)))
        d["loop_enabled"] = bool(self.loop_enabled)
        d["auto_duck"] = bool(self.auto_duck)
        d["duck_ratio"] = max(0.05, min(1.0, float(self.duck_ratio or DEFAULT_DUCK_RATIO)))
        d["fade_ms"] = max(100, min(10000, int(self.fade_ms or 1000)))
        d["ab_a"] = max(0.0, float(self.ab_a or 0.0))
        d["ab_b"] = max(0.0, float(self.ab_b or 0.0))
        if not d["updated_at"]:
            d["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Loop100Scene":
        return cls(
            name=str(data.get("name") or "").strip() or "Soundscape Scene",
            audio_path=str(data.get("audio_path") or "").strip(),
            player_count=max(1, min(MAX_AUDIO_COUNT, int(data.get("player_count") or DEFAULT_AUDIO_COUNT))),
            volume_pct=max(0, min(100, int(data.get("volume_pct", 100)))),
            loop_enabled=bool(data.get("loop_enabled", True)),
            auto_duck=bool(data.get("auto_duck", False)),
            duck_ratio=float(data.get("duck_ratio", DEFAULT_DUCK_RATIO) or DEFAULT_DUCK_RATIO),
            fade_ms=int(data.get("fade_ms", 1000) or 1000),
            ab_enabled=bool(data.get("ab_enabled", False)),
            ab_a=float(data.get("ab_a") or 0.0),
            ab_b=float(data.get("ab_b") or 0.0),
            updated_at=str(data.get("updated_at") or ""),
        )


def load_loop100_scenes(db: Any) -> List[Dict[str, Any]]:
    """Load saved Loop100 soundscape mixer presets from ``loop100_scenes_json``."""
    if db is None:
        return []
    rows = db.read_json_list_setting(LOOP100_SCENES_SETTING_KEY) if hasattr(db, "read_json_list_setting") else []
    return [Loop100Scene.from_dict(r).to_dict() for r in rows if str(r.get("name") or "").strip()]


def save_loop100_scene(db: Any, scene: Union[Loop100Scene, Dict[str, Any]]) -> Dict[str, Any]:
    """Upsert a named Loop100 soundscape scene into ``loop100_scenes_json``."""
    model = scene if isinstance(scene, Loop100Scene) else Loop100Scene.from_dict(dict(scene or {}))
    record = model.to_dict()
    record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    existing = [s for s in load_loop100_scenes(db) if s.get("name") != record["name"]]
    existing.insert(0, record)
    if db is not None and hasattr(db, "write_json_list_setting"):
        db.write_json_list_setting(LOOP100_SCENES_SETTING_KEY, existing)
    return dict(record)


def delete_loop100_scene(db: Any, name: str) -> bool:
    """Delete a saved Loop100 soundscape scene by name; returns True if removed."""
    target = str(name or "").strip()
    if not target or db is None:
        return False
    scenes = load_loop100_scenes(db)
    kept = [s for s in scenes if s.get("name") != target]
    if len(kept) == len(scenes):
        return False
    if hasattr(db, "write_json_list_setting"):
        db.write_json_list_setting(LOOP100_SCENES_SETTING_KEY, kept)
    return True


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
        self.auto_duck: bool = False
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
        self.auto_duck = bool(data.get("auto_duck", False))
        self.recent_audio_files = [
            str(p) for p in (data.get("recent_audio_files") or []) if p
        ][:MAX_RECENT_AUDIO]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "last_audio_path": self.last_audio_path,
            "player_count": int(self.player_count),
            "volume_pct": int(self.volume_pct),
            "loop_enabled": bool(self.loop_enabled),
            "auto_duck": bool(self.auto_duck),
            "recent_audio_files": list(self.recent_audio_files[:MAX_RECENT_AUDIO]),
        }

    def record_audio_path(self, path: str) -> None:
        self.last_audio_path = path
        cleaned = [p for p in self.recent_audio_files if p != path]
        cleaned.insert(0, path)
        self.recent_audio_files = cleaned[:MAX_RECENT_AUDIO]

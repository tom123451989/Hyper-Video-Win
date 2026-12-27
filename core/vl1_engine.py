"""MP4 Grid Player Engine (vl1 desktop port, 1..10,000 Players).

Handles YouTube/Shorts/Direct URL + start-time parsing, theme-aware responsive grid
HTML generation with a 48-tile active decoder pool for large grids (49..10,000),
smart audio mute defaults, and SQLite state persistence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import html
import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import parse_qs, urlparse

ACTIVE_POOL_CAP = 48
MAX_PLAYER_COUNT = 10000
MAX_RECENT_SOURCES = 15
MIN_PLAYBACK_RATE = 0.25
MAX_PLAYBACK_RATE = 4.0
VL1_SPEED_PRESETS: Tuple[float, ...] = (0.25, 0.5, 1.0, 1.25, 1.5, 2.0, 4.0)
VL1_SCENES_SETTING_KEY = "vl1_scenes_json"


def clamp_playback_rate(rate: Any) -> float:
    """Clamp global VL1 playback speed safely into [0.25, 4.0]."""
    try:
        val = float(rate)
        if not math.isfinite(val):
            return 1.0
    except Exception:
        return 1.0
    return round(max(MIN_PLAYBACK_RATE, min(MAX_PLAYBACK_RATE, val)), 2)


def clamp_sync_position_pct(pct: Any) -> float:
    """Clamp synchronized scrub target percentage safely into [0.0, 100.0]."""
    try:
        val = float(pct)
        if not math.isfinite(val):
            return 0.0
    except Exception:
        return 0.0
    return round(max(0.0, min(100.0, val)), 2)


@dataclass
class Vl1Scene:
    """Multi-tile synced scene preset for VL1 Grid Player."""

    name: str
    source_type: str = "none"
    source_value: str = ""
    player_count: int = 4
    playback_rate: float = 1.0
    sync_position_pct: float = 0.0
    repeat_all: bool = False
    muted_all: bool = False
    ab_enabled: bool = False
    ab_a: float = 0.0
    ab_b: float = 0.0
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["name"] = str(self.name or "").strip() or "VL1 Scene"
        d["player_count"] = max(1, min(MAX_PLAYER_COUNT, int(self.player_count or 4)))
        d["playback_rate"] = clamp_playback_rate(self.playback_rate)
        d["sync_position_pct"] = clamp_sync_position_pct(self.sync_position_pct)
        d["ab_a"] = max(0.0, float(self.ab_a or 0.0))
        d["ab_b"] = max(0.0, float(self.ab_b or 0.0))
        if not d["updated_at"]:
            d["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Vl1Scene":
        return cls(
            name=str(data.get("name") or "").strip() or "VL1 Scene",
            source_type=str(data.get("source_type") or "none"),
            source_value=str(data.get("source_value") or ""),
            player_count=max(1, min(MAX_PLAYER_COUNT, int(data.get("player_count") or 4))),
            playback_rate=clamp_playback_rate(data.get("playback_rate", 1.0)),
            sync_position_pct=clamp_sync_position_pct(data.get("sync_position_pct", 0.0)),
            repeat_all=bool(data.get("repeat_all", False)),
            muted_all=bool(data.get("muted_all", False)),
            ab_enabled=bool(data.get("ab_enabled", False)),
            ab_a=float(data.get("ab_a") or 0.0),
            ab_b=float(data.get("ab_b") or 0.0),
            updated_at=str(data.get("updated_at") or ""),
        )


def _read_scenes_raw(db: Any, key: str) -> List[Dict[str, Any]]:
    if db is None:
        return []
    if hasattr(db, "read_json_list_setting"):
        return db.read_json_list_setting(key)
    raw = db.get_setting(key, "") or ""
    try:
        parsed = json.loads(raw)
        return [dict(item) for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []
    except Exception:
        return []


def _write_scenes_raw(db: Any, key: str, items: List[Dict[str, Any]]) -> None:
    if db is None:
        return
    if hasattr(db, "write_json_list_setting"):
        db.write_json_list_setting(key, items)
    else:
        db.set_setting(key, json.dumps(items, ensure_ascii=False))


def load_vl1_scenes(db: Any) -> List[Dict[str, Any]]:
    """Load saved VL1 multi-tile synced scene presets from SQLite app_settings."""
    out: List[Dict[str, Any]] = []
    for row in _read_scenes_raw(db, VL1_SCENES_SETTING_KEY):
        if str(row.get("name") or "").strip():
            out.append(Vl1Scene.from_dict(row).to_dict())
    return out


def save_vl1_scene(db: Any, scene: Union[Vl1Scene, Dict[str, Any]]) -> Dict[str, Any]:
    """Upsert a named VL1 scene preset into ``vl1_scenes_json`` and return the saved dict."""
    model = scene if isinstance(scene, Vl1Scene) else Vl1Scene.from_dict(dict(scene or {}))
    record = model.to_dict()
    record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    existing = [s for s in load_vl1_scenes(db) if s.get("name") != record["name"]]
    existing.insert(0, record)
    _write_scenes_raw(db, VL1_SCENES_SETTING_KEY, existing)
    return dict(record)


def delete_vl1_scene(db: Any, name: str) -> bool:
    """Delete a saved VL1 scene preset by name; returns True if removed."""
    target = str(name or "").strip()
    if not target:
        return False
    scenes = load_vl1_scenes(db)
    kept = [s for s in scenes if s.get("name") != target]
    if len(kept) == len(scenes):
        return False
    _write_scenes_raw(db, VL1_SCENES_SETTING_KEY, kept)
    return True

_YT_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{11}$")
_YT_TIME_RE = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", re.IGNORECASE)


def parse_youtube_time_param(raw: str) -> int:
    if not raw:
        return 0
    s = str(raw).strip()
    if s.isdigit():
        return max(0, int(s))
    m = _YT_TIME_RE.match(s)
    if not m:
        return 0
    hours = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    secs = int(m.group(3) or 0)
    return hours * 3600 + mins * 60 + secs


def extract_youtube_info(url: str) -> Optional[Dict[str, Any]]:
    """Parse standard, youtu.be, shorts, embed, live, and /v/ URLs + t=/start= seconds."""
    if not url:
        return None
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if "youtube.com" not in host and "youtu.be" not in host:
        return None

    parts = [p for p in parsed.path.split("/") if p]
    qs = parse_qs(parsed.query)
    vid: Optional[str] = None

    if "youtu.be" in host and parts:
        vid = parts[0]
    elif parts[:1] == ["watch"] and "v" in qs:
        vid = qs["v"][0]
    elif parts[:1] in (["shorts"], ["embed"], ["live"], ["v"]) and len(parts) >= 2:
        vid = parts[1]
    elif "v" in qs:
        vid = qs["v"][0]

    if not vid or not _YT_ID_RE.match(vid):
        return None

    t_param = (qs.get("t") or qs.get("start") or [""])[0]
    start_sec = parse_youtube_time_param(t_param)
    return {"id": vid, "start_seconds": start_sec}


def classify_video_url(raw_url: str) -> Optional[Dict[str, Any]]:
    s = (raw_url or "").strip()
    if not s:
        return None
    yt = extract_youtube_info(s)
    if yt:
        return {"kind": "youtube", "id": yt["id"], "start_seconds": yt["start_seconds"], "url": s}
    try:
        parsed = urlparse(s)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return {"kind": "direct", "url": s}
    except Exception:
        pass
    return None


def build_vl1_grid_html(
    source_kind: str,
    media_url: str,
    player_count: int,
    repeat_all: bool = False,
    muted_all: Optional[bool] = None,
    youtube_id: str = "",
    start_seconds: int = 0,
    dark_mode: bool = True,
    playback_rate: float = 1.0,
    sync_position_pct: float = 0.0,
) -> str:
    """Generate virtualized Chromium grid HTML supporting 1..10,000 video tiles cleanly."""
    count = max(1, min(MAX_PLAYER_COUNT, int(player_count)))
    if muted_all is None:
        muted_all = count > 4
    rate = clamp_playback_rate(playback_rate)
    scrub_pct = clamp_sync_position_pct(sync_position_pct)

    bg = "#0d121d" if dark_mode else "#f4f6fa"
    card_bg = "#161e2e" if dark_mode else "#ffffff"
    border = "#28354d" if dark_mode else "#d5dce8"
    fg = "#f1f5f9" if dark_mode else "#111827"
    muted_fg = "#94a3b8" if dark_mode else "#4b5563"

    cfg_json = json.dumps(
        {
            "sourceKind": source_kind,
            "mediaUrl": media_url,
            "count": count,
            "repeatAll": bool(repeat_all),
            "mutedAll": bool(muted_all),
            "youtubeId": youtube_id,
            "startSeconds": int(start_seconds),
            "poolCap": ACTIVE_POOL_CAP,
            "playbackRate": rate,
            "syncPositionPct": scrub_pct,
        }
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>VL1 Grid</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 14px;
    background: {bg}; color: {fg};
    font-family: "Segoe UI", system-ui, sans-serif;
  }}
  #statusBar {{
    font-size: 12px; color: {muted_fg}; margin-bottom: 10px;
    display: flex; gap: 14px; align-items: center;
  }}
  #grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
    gap: 12px;
  }}
  .tile {{
    background: {card_bg};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-height: 210px;
  }}
  .slot {{
    position: relative;
    width: 100%;
    height: 165px;
    background: #05080f;
    border-radius: 6px;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    color: {muted_fg};
    font-size: 12px;
  }}
  video, iframe {{
    width: 100%; height: 100%; border: 0; border-radius: 6px; object-fit: contain;
  }}
  .tile-foot {{
    display: flex; justify-content: space-between; align-items: center; font-size: 12px;
  }}
  .rm-btn {{
    background: #dc2626; color: #fff; border: none; border-radius: 6px;
    padding: 4px 10px; font-size: 11px; cursor: pointer;
  }}
  .rm-btn:hover {{ background: #b91c1c; }}
</style>
</head>
<body>
<div id="statusBar">
  <span id="tileStats">Tiles: {count}</span>
  <span id="poolNote"></span>
</div>
<div id="grid"></div>
<script>
const CFG = {cfg_json};
let globalPlay = false;
let globalRepeat = !!CFG.repeatAll;
let globalMuted = !!CFG.mutedAll;
let globalPlaybackRate = CFG.playbackRate || 1.0;
let globalSyncPct = CFG.syncPositionPct || 0.0;
const activeSlots = new Set();
const hydratedOrder = [];
const tileSlots = new Map();
const ytPlayers = new Map();
let ytReady = false;
let ytRequested = false;

function updateStats() {{
  const total = document.querySelectorAll('.tile').length;
  document.getElementById('tileStats').textContent = 'Tiles: ' + total;
  if (CFG.count > CFG.poolCap) {{
    document.getElementById('poolNote').textContent =
      '• Smart Viewport Pool active (max ' + CFG.poolCap + ' live decoders at once)';
  }} else {{
    document.getElementById('poolNote').textContent = '• All tiles live';
  }}
}}

function dehydrateSlot(idx) {{
  const slot = tileSlots.get(idx);
  if (!slot) return;
  if (ytPlayers.has(idx)) {{
    try {{ ytPlayers.get(idx).destroy(); }} catch (e) {{}}
    ytPlayers.delete(idx);
  }}
  const vid = slot.querySelector('video');
  if (vid) {{
    try {{ vid.pause(); vid.removeAttribute('src'); vid.load(); }} catch (e) {{}}
  }}
  slot.innerHTML = '<span>Tile #' + (idx + 1) + ' (Scroll to load)</span>';
  activeSlots.delete(idx);
}}

function enforcePoolCap() {{
  if (CFG.count <= CFG.poolCap) return;
  while (hydratedOrder.length > CFG.poolCap) {{
    const oldest = hydratedOrder.shift();
    if (oldest !== undefined && activeSlots.has(oldest)) {{
      dehydrateSlot(oldest);
    }}
  }}
}}

function hydrateSlot(idx) {{
  const slot = tileSlots.get(idx);
  if (!slot || activeSlots.has(idx)) return;
  activeSlots.add(idx);
  hydratedOrder.push(idx);
  enforcePoolCap();

  slot.innerHTML = '';
  if (CFG.sourceKind === 'youtube') {{
    if (!ytRequested) {{
      ytRequested = true;
      const tag = document.createElement('script');
      tag.src = 'https://www.youtube.com/iframe_api';
      document.head.appendChild(tag);
    }}
    const divId = 'yt-player-' + idx;
    const holder = document.createElement('div');
    holder.id = divId;
    holder.style.width = '100%';
    holder.style.height = '100%';
    slot.appendChild(holder);
    const makeYT = () => {{
      if (!window.YT || !window.YT.Player || !document.getElementById(divId)) return;
      const player = new YT.Player(divId, {{
        videoId: CFG.youtubeId,
        playerVars: {{
          playsinline: 1,
          rel: 0,
          start: CFG.startSeconds || 0,
          loop: globalRepeat ? 1 : 0,
          playlist: globalRepeat ? CFG.youtubeId : undefined,
          mute: globalMuted ? 1 : 0,
          origin: window.location.origin
        }},
        events: {{
          onReady: (ev) => {{
            if (globalMuted) ev.target.mute();
            else ev.target.unMute();
            try {{ ev.target.setPlaybackRate(globalPlaybackRate); }} catch (e) {{}}
            if (globalPlay) ev.target.playVideo();
          }},
          onStateChange: (ev) => {{
            if (ev.data === YT.PlayerState.ENDED && globalRepeat) {{
              ev.target.seekTo(CFG.startSeconds || 0);
              ev.target.playVideo();
            }}
          }}
        }}
      }});
      ytPlayers.set(idx, player);
    }};
    if (ytReady) makeYT();
    else slot.dataset.pendingYt = '1';
  }} else {{
    const v = document.createElement('video');
    v.controls = true;
    v.playsInline = true;
    v.loop = globalRepeat;
    v.muted = globalMuted;
    v.playbackRate = globalPlaybackRate;
    v.src = CFG.mediaUrl;
    v.addEventListener('loadedmetadata', () => {{
      try {{
        v.playbackRate = globalPlaybackRate;
        if (globalSyncPct > 0 && v.duration && isFinite(v.duration)) {{
          v.currentTime = (globalSyncPct / 100.0) * v.duration;
        }}
      }} catch (e) {{}}
    }});
    v.onerror = () => {{
      window.__vl1LastMediaError = 'Media decode failed — remote link may require local FFmpeg cache.';
    }};
    slot.appendChild(v);
    if (globalPlay) {{
      v.play().catch(() => {{}});
    }}
  }}
}}

window.onYouTubeIframeAPIReady = function() {{
  ytReady = true;
  tileSlots.forEach((slot, idx) => {{
    if (slot.dataset.pendingYt === '1') {{
      slot.dataset.pendingYt = '';
      activeSlots.delete(idx);
      hydrateSlot(idx);
    }}
  }});
}};

let io = null;
if (CFG.count > CFG.poolCap && 'IntersectionObserver' in window) {{
  io = new IntersectionObserver((entries) => {{
    entries.forEach((ent) => {{
      const idx = parseInt(ent.target.dataset.idx, 10);
      if (ent.isIntersecting) hydrateSlot(idx);
    }});
  }}, {{ rootMargin: '250px' }});
}}

const gridEl = document.getElementById('grid');
let built = 0;
function buildBatch() {{
  const end = Math.min(CFG.count, built + 100);
  const frag = document.createDocumentFragment();
  for (let i = built; i < end; i++) {{
    const card = document.createElement('div');
    card.className = 'tile';
    const slot = document.createElement('div');
    slot.className = 'slot';
    slot.dataset.idx = String(i);
    slot.innerHTML = '<span>Tile #' + (i + 1) + '</span>';
    const foot = document.createElement('div');
    foot.className = 'tile-foot';
    const lbl = document.createElement('span');
    lbl.textContent = '#' + (i + 1);
    const btn = document.createElement('button');
    btn.className = 'rm-btn';
    btn.textContent = 'Remove';
    btn.onclick = () => {{
      dehydrateSlot(i);
      tileSlots.delete(i);
      card.remove();
      updateStats();
    }};
    foot.appendChild(lbl);
    foot.appendChild(btn);
    card.appendChild(slot);
    card.appendChild(foot);
    frag.appendChild(card);
    tileSlots.set(i, slot);
  }}
  gridEl.appendChild(frag);
  for (let i = built; i < end; i++) {{
    const slot = tileSlots.get(i);
    if (CFG.count <= CFG.poolCap) hydrateSlot(i);
    else if (io && slot) io.observe(slot);
  }}
  built = end;
  updateStats();
  if (built < CFG.count) requestAnimationFrame(buildBatch);
}}
requestAnimationFrame(buildBatch);

window.vl1PlayAll = function() {{
  globalPlay = true;
  document.querySelectorAll('video').forEach((v) => {{
    v.muted = globalMuted;
    v.play().catch(() => {{}});
  }});
  ytPlayers.forEach((p) => {{ try {{ p.playVideo(); }} catch (e) {{}} }});
}};

window.vl1PauseAll = function() {{
  globalPlay = false;
  document.querySelectorAll('video').forEach((v) => {{ try {{ v.pause(); }} catch (e) {{}} }});
  ytPlayers.forEach((p) => {{ try {{ p.pauseVideo(); }} catch (e) {{}} }});
}};

window.vl1SetRepeatAll = function(on) {{
  globalRepeat = !!on;
  document.querySelectorAll('video').forEach((v) => {{ v.loop = globalRepeat; }});
}};

window.vl1SetMutedAll = function(on) {{
  globalMuted = !!on;
  document.querySelectorAll('video').forEach((v) => {{ v.muted = globalMuted; }});
  ytPlayers.forEach((p) => {{
    try {{ if (globalMuted) p.mute(); else p.unMute(); }} catch (e) {{}}
  }});
}};

window.vl1SetPlaybackRate = function(rate) {{
  globalPlaybackRate = Math.max(0.25, Math.min(4.0, Number(rate) || 1.0));
  document.querySelectorAll('video').forEach((v) => {{
    try {{ v.playbackRate = globalPlaybackRate; }} catch (e) {{}}
  }});
  ytPlayers.forEach((p) => {{
    try {{ p.setPlaybackRate(globalPlaybackRate); }} catch (e) {{}}
  }});
}};

window.vl1SyncScrub = function(pct) {{
  globalSyncPct = Math.max(0, Math.min(100, Number(pct) || 0));
  document.querySelectorAll('video').forEach((v) => {{
    try {{
      if (v.duration && isFinite(v.duration)) {{
        v.currentTime = (globalSyncPct / 100.0) * v.duration;
      }}
    }} catch (e) {{}}
  }});
  ytPlayers.forEach((p) => {{
    try {{
      const d = p.getDuration && p.getDuration();
      if (d && isFinite(d)) p.seekTo((globalSyncPct / 100.0) * d, true);
    }} catch (e) {{}}
  }});
}};
</script>
</body>
</html>
"""


class Vl1Engine:
    """Persistent state model for MP4 Grid Player (vl1)."""

    def __init__(self, state_dict: Optional[Dict[str, Any]] = None) -> None:
        self.source_type: str = "none"  # none | local | url
        self.source_value: str = ""
        self.player_count: int = 4
        self.repeat_all: bool = False
        self.muted_all: bool = False
        self.playback_rate: float = 1.0
        self.sync_position_pct: float = 0.0
        self.recent_sources: List[Dict[str, str]] = []
        if state_dict:
            self.load_dict(state_dict)

    def load_dict(self, data: Dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        self.source_type = str(data.get("source_type") or "none")
        self.source_value = str(data.get("source_value") or "")
        try:
            self.player_count = max(1, min(MAX_PLAYER_COUNT, int(data.get("player_count") or 4)))
        except Exception:
            self.player_count = 4
        self.repeat_all = bool(data.get("repeat_all", False))
        self.muted_all = bool(data.get("muted_all", self.player_count > 4))
        self.playback_rate = clamp_playback_rate(data.get("playback_rate", 1.0))
        self.sync_position_pct = clamp_sync_position_pct(data.get("sync_position_pct", 0.0))
        self.recent_sources = [
            {"type": str(r.get("type", "local")), "value": str(r.get("value", ""))}
            for r in (data.get("recent_sources") or [])
            if isinstance(r, dict) and r.get("value")
        ][:MAX_RECENT_SOURCES]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_type": self.source_type,
            "source_value": self.source_value,
            "player_count": int(self.player_count),
            "repeat_all": bool(self.repeat_all),
            "muted_all": bool(self.muted_all),
            "playback_rate": float(self.playback_rate),
            "sync_position_pct": float(self.sync_position_pct),
            "recent_sources": list(self.recent_sources[:MAX_RECENT_SOURCES]),
        }

    def record_source(self, source_type: str, source_value: str) -> None:
        self.source_type = source_type
        self.source_value = source_value
        cleaned = [r for r in self.recent_sources if r.get("value") != source_value]
        cleaned.insert(0, {"type": source_type, "value": source_value})
        self.recent_sources = cleaned[:MAX_RECENT_SOURCES]

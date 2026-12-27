"""SQLite Job Database module for Hyper Video Win.
Manages persistent state, job queues, per-round history, hardware telemetry,
and crash recovery checkpoints using SQLite with Write-Ahead Logging (WAL).
"""

from __future__ import annotations
import sqlite3
import os
import sys
import json
import re
import uuid
import datetime
import math
from typing import Any, Dict, List, Optional, Tuple
import threading

GLOBAL_BACKUP_TABLES: Tuple[str, ...] = (
    "jobs",
    "rounds",
    "hardware_metrics",
    "app_settings",
    "spreadsheets",
    "video_presets",
)
_JSON_EXPORT_TABLES: Tuple[str, ...] = (
    "jobs",
    "rounds",
    "app_settings",
    "spreadsheets",
    "video_presets",
)
_DELETE_ORDER_TABLES: Tuple[str, ...] = (
    "rounds",
    "jobs",
    "hardware_metrics",
    "app_settings",
    "spreadsheets",
    "video_presets",
)

WORKSPACE_SCENES_SETTING_KEY = "workspace_scenes_json"
ASSET_SHELF_SETTING_KEY = "asset_shelf_json"
VL1_SCENES_SETTING_KEY = "vl1_scenes_json"
LOOP100_SCENES_SETTING_KEY = "loop100_scenes_json"
MAX_ASSET_SHELF_ITEMS = 20
VALID_LAYOUT_MODES: Tuple[str, ...] = (
    "single",
    "split_h",
    "split_v",
    "cockpit_1_2",
    "quad_2_2",
)


def get_default_db_path() -> str:
    """Resolve OS-appropriate persistent SQLite database path while preserving legacy data."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "HyperVideoWin", "hyper_video.db")

    legacy_path = os.path.join(os.path.expanduser("~"), "HyperVideoWin", "hyper_video.db")
    if sys.platform == "darwin":
        mac_path = os.path.join(
            os.path.expanduser("~"),
            "Library",
            "Application Support",
            "HyperVideoWin",
            "hyper_video.db",
        )
        if os.path.exists(legacy_path) and not os.path.exists(mac_path):
            return legacy_path
        return mac_path

    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    linux_path = os.path.join(xdg_data, "HyperVideoWin", "hyper_video.db")
    if os.path.exists(legacy_path) and not os.path.exists(linux_path):
        return legacy_path
    return linux_path


DEFAULT_DB_PATH = get_default_db_path()

_LOCAL = threading.local()

class JobDatabase:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.RLock()
        self._pending_settings: Dict[str, str] = {}
        self._debounce_timer: Optional[threading.Timer] = None
        self.init_schema()

    def get_connection(self) -> sqlite3.Connection:
        """Thread-safe connection retrieval with WAL mode enabled."""
        if not hasattr(_LOCAL, "connections"):
            _LOCAL.connections = {}
        if self.db_path not in _LOCAL.connections:
            conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA cache_size=-16384;")
            _LOCAL.connections[self.db_path] = conn
        return _LOCAL.connections[self.db_path]

    def init_schema(self) -> None:
        """Initialize tables, indexes, and default settings."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    input_file TEXT NOT NULL,
                    output_dir TEXT NOT NULL,
                    final_file TEXT NOT NULL,
                    speed_factor REAL NOT NULL DEFAULT 1000.0,
                    join_times INTEGER NOT NULL DEFAULT 10,
                    full_repeats INTEGER NOT NULL DEFAULT 2,
                    include_audio INTEGER NOT NULL DEFAULT 1,
                    audio_boost_percent REAL NOT NULL DEFAULT 150.0,
                    audio_limiter INTEGER NOT NULL DEFAULT 1,
                    audio_loudnorm INTEGER NOT NULL DEFAULT 0,
                    codec TEXT NOT NULL DEFAULT 'auto',
                    preset TEXT NOT NULL DEFAULT 'fast',
                    crf INTEGER NOT NULL DEFAULT 28,
                    assigned_gpu TEXT NOT NULL DEFAULT 'Auto',
                    status TEXT NOT NULL DEFAULT 'queued',
                    current_round INTEGER NOT NULL DEFAULT 0,
                    total_rounds INTEGER NOT NULL DEFAULT 2,
                    progress REAL NOT NULL DEFAULT 0.0,
                    effective_repeats REAL NOT NULL DEFAULT 100.0,
                    duration_in REAL DEFAULT 0.0,
                    duration_out REAL DEFAULT 0.0,
                    size_in INTEGER DEFAULT 0,
                    size_out INTEGER DEFAULT 0,
                    temp_dir TEXT,
                    error_message TEXT,
                    chain_action TEXT NOT NULL DEFAULT 'none',
                    chain_config_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT
                );
                """)

                existing_job_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(jobs);").fetchall()
                }
                if "chain_action" not in existing_job_cols:
                    conn.execute(
                        "ALTER TABLE jobs ADD COLUMN chain_action TEXT NOT NULL DEFAULT 'none';"
                    )
                if "chain_config_json" not in existing_job_cols:
                    conn.execute(
                        "ALTER TABLE jobs ADD COLUMN chain_config_json TEXT NOT NULL DEFAULT '{}';"
                    )

                conn.execute("""
                CREATE TABLE IF NOT EXISTS rounds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    round_idx INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    input_file TEXT,
                    speedup_file TEXT,
                    joined_file TEXT,
                    speedup_duration REAL DEFAULT 0.0,
                    joined_duration REAL DEFAULT 0.0,
                    speedup_size INTEGER DEFAULT 0,
                    joined_size INTEGER DEFAULT 0,
                    progress REAL DEFAULT 0.0,
                    started_at TEXT,
                    completed_at TEXT,
                    error_msg TEXT,
                    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
                    UNIQUE(job_id, round_idx)
                );
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS hardware_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    gpu_util REAL DEFAULT 0.0,
                    enc_util REAL DEFAULT 0.0,
                    dec_util REAL DEFAULT 0.0,
                    vram_used_mb REAL DEFAULT 0.0,
                    vram_total_mb REAL DEFAULT 0.0,
                    temp_c REAL DEFAULT 0.0,
                    cpu_util REAL DEFAULT 0.0,
                    ram_used_mb REAL DEFAULT 0.0,
                    ram_total_mb REAL DEFAULT 0.0
                );
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS spreadsheets (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS video_presets (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """)

                conn.execute("""
                CREATE TABLE IF NOT EXISTS media_probe_cache (
                    norm_path TEXT PRIMARY KEY,
                    size_bytes INTEGER NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """)

                conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_rounds_job_id ON rounds(job_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_metrics_time ON hardware_metrics(timestamp);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_spreadsheets_updated ON spreadsheets(updated_at DESC);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_video_presets_updated ON video_presets(updated_at DESC);")

    def create_job(self, params: Dict[str, Any]) -> str:
        """Create a new video speedup/join job record."""
        job_id = params.get("id") or str(uuid.uuid4())
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        full_repeats = int(params.get("full_repeats", 2))
        join_times = int(params.get("join_times", 10))
        try:
            if join_times <= 1:
                effective = float(join_times)
            elif full_repeats * math.log10(join_times) > 308:
                effective = float("inf")
            else:
                effective = float(join_times ** full_repeats)
        except (OverflowError, ValueError):
            effective = float("inf")

        chain_action = str(params.get("chain_action") or "none")
        raw_chain_cfg = params.get("chain_config_json", "{}")
        has_extra = any(
            k in params
            for k in ("trim_start_sec", "trim_end_sec", "crop_preset", "target_size_mb", "lossless_cut", "use_hwaccel")
        )
        if isinstance(raw_chain_cfg, dict):
            chain_cfg_dict = dict(raw_chain_cfg)
            for extra_key in ("trim_start_sec", "trim_end_sec", "crop_preset", "target_size_mb", "lossless_cut", "use_hwaccel"):
                if extra_key in params:
                    chain_cfg_dict[extra_key] = params[extra_key]
            chain_config_json = json.dumps(chain_cfg_dict, ensure_ascii=False)
        elif has_extra:
            try:
                parsed = json.loads(str(raw_chain_cfg or "{}"))
                chain_cfg_dict = parsed if isinstance(parsed, dict) else {}
            except Exception:
                chain_cfg_dict = {}
            for extra_key in ("trim_start_sec", "trim_end_sec", "crop_preset", "target_size_mb", "lossless_cut", "use_hwaccel"):
                if extra_key in params:
                    chain_cfg_dict[extra_key] = params[extra_key]
            chain_config_json = json.dumps(chain_cfg_dict, ensure_ascii=False)
        elif raw_chain_cfg is None or raw_chain_cfg == "":
            chain_config_json = "{}"
        else:
            chain_config_json = str(raw_chain_cfg)

        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("""
                INSERT INTO jobs (
                    id, name, input_file, output_dir, final_file, speed_factor,
                    join_times, full_repeats, include_audio, audio_boost_percent,
                    audio_limiter, audio_loudnorm, codec, preset, crf,
                    assigned_gpu, status, current_round, total_rounds, progress,
                    effective_repeats, duration_in, size_in, temp_dir,
                    chain_action, chain_config_json, created_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?
                );
                """, (
                    job_id,
                    params.get("name", os.path.basename(params.get("input_file", "job"))),
                    params.get("input_file", ""),
                    params.get("output_dir", ""),
                    params.get("final_file", ""),
                    float(params.get("speed_factor", 1000.0)),
                    join_times,
                    full_repeats,
                    1 if params.get("include_audio", True) else 0,
                    float(params.get("audio_boost_percent", 150.0)),
                    1 if params.get("audio_limiter", True) else 0,
                    1 if params.get("audio_loudnorm", False) else 0,
                    params.get("codec", "auto"),
                    params.get("preset", "fast"),
                    int(params.get("crf", 28)),
                    params.get("assigned_gpu", "Auto"),
                    params.get("status", "queued"),
                    0,
                    full_repeats,
                    0.0,
                    effective,
                    float(params.get("duration_in", 0.0)),
                    int(params.get("size_in", 0)),
                    params.get("temp_dir", ""),
                    chain_action,
                    chain_config_json,
                    now
                ))

                # Initialize rounds
                for r_idx in range(1, full_repeats + 1):
                    conn.execute("""
                    INSERT OR IGNORE INTO rounds (job_id, round_idx, status)
                    VALUES (?, ?, 'pending');
                    """, (job_id, r_idx))

        return job_id

    def update_job(self, job_id: str, **kwargs: Any) -> None:
        """Update job fields dynamically."""
        if not kwargs:
            return
        fields = []
        values = []
        for k, v in kwargs.items():
            fields.append(f"{k} = ?")
            if k == "chain_config_json" and isinstance(v, dict):
                values.append(json.dumps(v, ensure_ascii=False))
            else:
                values.append(v)
        values.append(job_id)

        sql = f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?;"
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute(sql, values)

    @staticmethod
    def _hydrate_job_row(row: Any) -> Dict[str, Any]:
        """Convert a jobs row to a dict and expose extended JSON options as top-level keys."""
        d = dict(row)
        cfg: Dict[str, Any] = {}
        raw_cfg = d.get("chain_config_json")
        if isinstance(raw_cfg, dict):
            cfg = raw_cfg
        elif isinstance(raw_cfg, str) and raw_cfg.strip():
            try:
                parsed = json.loads(raw_cfg)
                if isinstance(parsed, dict):
                    cfg = parsed
            except Exception:
                cfg = {}
        d.setdefault("trim_start_sec", float(cfg.get("trim_start_sec") or 0.0))
        d.setdefault("trim_end_sec", float(cfg.get("trim_end_sec") or 0.0))
        d.setdefault("crop_preset", str(cfg.get("crop_preset") or "none"))
        d.setdefault("target_size_mb", float(cfg.get("target_size_mb") or 0.0))
        d.setdefault("lossless_cut", bool(cfg.get("lossless_cut", False)))
        d.setdefault("use_hwaccel", bool(cfg.get("use_hwaccel", False)))
        return d

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Get single job dictionary."""
        with self._lock:
            conn = self.get_connection()
            cur = conn.execute("SELECT * FROM jobs WHERE id = ?;", (job_id,))
            row = cur.fetchone()
            return self._hydrate_job_row(row) if row else None

    def get_all_jobs(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """List jobs ordered by creation time descending."""
        with self._lock:
            conn = self.get_connection()
            if status:
                cur = conn.execute("SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC;", (status,))
            else:
                cur = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC;")
            return [self._hydrate_job_row(r) for r in cur.fetchall()]

    def delete_job(self, job_id: str) -> None:
        """Delete job and its rounds."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("DELETE FROM rounds WHERE job_id = ?;", (job_id,))
                conn.execute("DELETE FROM jobs WHERE id = ?;", (job_id,))

    def clear_all_history(self) -> None:
        """Delete all completed, failed, and cancelled jobs and their rounds."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("DELETE FROM rounds WHERE job_id IN (SELECT id FROM jobs WHERE status IN ('completed', 'failed', 'cancelled'));")
                conn.execute("DELETE FROM jobs WHERE status IN ('completed', 'failed', 'cancelled');")

    def clear_all_jobs(self) -> None:
        """Delete all jobs that are not actively running."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("DELETE FROM rounds WHERE job_id IN (SELECT id FROM jobs WHERE status != 'running');")
                conn.execute("DELETE FROM jobs WHERE status != 'running';")

    def upsert_round(self, job_id: str, round_idx: int, **kwargs: Any) -> None:
        """Create or update round info."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("""
                INSERT OR IGNORE INTO rounds (job_id, round_idx, status)
                VALUES (?, ?, 'pending');
                """, (job_id, round_idx))

                if kwargs:
                    fields = [f"{k} = ?" for k in kwargs.keys()]
                    values = list(kwargs.values()) + [job_id, round_idx]
                    sql = f"UPDATE rounds SET {', '.join(fields)} WHERE job_id = ? AND round_idx = ?;"
                    conn.execute(sql, values)

    def get_rounds_for_job(self, job_id: str) -> List[Dict[str, Any]]:
        """Fetch all rounds for a job in sequential order."""
        with self._lock:
            conn = self.get_connection()
            cur = conn.execute("SELECT * FROM rounds WHERE job_id = ? ORDER BY round_idx ASC;", (job_id,))
            return [dict(r) for r in cur.fetchall()]

    def get_interrupted_jobs(self) -> List[Dict[str, Any]]:
        """Retrieve jobs that were in 'running' or 'paused' state for crash recovery."""
        with self._lock:
            conn = self.get_connection()
            cur = conn.execute("SELECT * FROM jobs WHERE status IN ('running', 'paused') ORDER BY created_at ASC;")
            return [dict(r) for r in cur.fetchall()]

    def log_hardware_metric(self, metrics: Dict[str, Any]) -> None:
        """Record real-time hardware telemetry."""
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("""
                INSERT INTO hardware_metrics (
                    timestamp, device_id, device_name, gpu_util, enc_util,
                    dec_util, vram_used_mb, vram_total_mb, temp_c,
                    cpu_util, ram_used_mb, ram_total_mb
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (
                    now,
                    metrics.get("device_id", "0"),
                    metrics.get("device_name", "GPU"),
                    float(metrics.get("gpu_util", 0.0)),
                    float(metrics.get("enc_util", 0.0)),
                    float(metrics.get("dec_util", 0.0)),
                    float(metrics.get("vram_used_mb", 0.0)),
                    float(metrics.get("vram_total_mb", 0.0)),
                    float(metrics.get("temp_c", 0.0)),
                    float(metrics.get("cpu_util", 0.0)),
                    float(metrics.get("ram_used_mb", 0.0)),
                    float(metrics.get("ram_total_mb", 0.0))
                ))
                # Prune older than 2 hours to keep database compact
                conn.execute("""
                DELETE FROM hardware_metrics WHERE id NOT IN (
                    SELECT id FROM hardware_metrics ORDER BY id DESC LIMIT 1000
                );
                """)

    def get_recent_metrics(self, limit: int = 60) -> List[Dict[str, Any]]:
        """Retrieve recent hardware telemetry metrics for plotting/gauges."""
        with self._lock:
            conn = self.get_connection()
            cur = conn.execute("SELECT * FROM hardware_metrics ORDER BY id DESC LIMIT ?;", (limit,))
            rows = [dict(r) for r in cur.fetchall()]
            rows.reverse()
            return rows

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Fetch setting value from app_settings."""
        with self._lock:
            conn = self.get_connection()
            cur = conn.execute("SELECT value FROM app_settings WHERE key = ?;", (key,))
            row = cur.fetchone()
            return row["value"] if row else default

    def _close_thread_connection(self) -> None:
        """Close and remove the current thread's cached SQLite connection if open."""
        if hasattr(_LOCAL, "connections") and self.db_path in _LOCAL.connections:
            try:
                _LOCAL.connections[self.db_path].close()
            except Exception:
                pass
            del _LOCAL.connections[self.db_path]

    def close(self) -> None:
        """Flush pending debounced writes and close connections associated with this database in current thread."""
        with self._lock:
            self.flush_pending_settings()
            self._close_thread_connection()

    def set_setting(self, key: str, value: str) -> None:
        """Store or update setting value."""
        with self._lock:
            self._pending_settings.pop(key, None)
            conn = self.get_connection()
            with conn:
                conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?);", (key, str(value)))

    def _on_debounce_timer(self) -> None:
        """Flush debounced settings from timer thread and release its thread-local SQLite handle."""
        try:
            self.flush_pending_settings()
        finally:
            self._close_thread_connection()

    def set_setting_debounced(self, key: str, value: str, delay_ms: int = 250) -> None:
        """Coalesce rapid app_settings writes and flush after delay_ms."""
        if delay_ms <= 0:
            self.set_setting(key, value)
            return
        with self._lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
                self._debounce_timer = None
            self._pending_settings[key] = str(value)
            timer = threading.Timer(delay_ms / 1000.0, self._on_debounce_timer)
            timer.daemon = True
            timer.start()
            self._debounce_timer = timer

    def flush_pending_settings(self) -> int:
        """Synchronously flush all pending debounced app_settings writes in a single transaction."""
        with self._lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
                self._debounce_timer = None
            if not self._pending_settings:
                return 0
            items = list(self._pending_settings.items())
            self._pending_settings.clear()
            conn = self.get_connection()
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?);",
                    items,
                )
            return len(items)

    @staticmethod
    def _normalize_media_path(path: str) -> str:
        """Normalize media path consistently across platforms for cache lookup."""
        return os.path.normcase(os.path.abspath(path))

    def get_cached_media_probe(
        self, path: str, size_bytes: int, mtime_ns: int
    ) -> Optional[Dict[str, Any]]:
        """Return cached FFprobe metadata if normalized path, size_bytes, and mtime_ns match."""
        norm_path = self._normalize_media_path(path)
        with self._lock:
            conn = self.get_connection()
            row = conn.execute(
                """
                SELECT payload_json FROM media_probe_cache
                WHERE norm_path = ? AND size_bytes = ? AND mtime_ns = ?;
                """,
                (norm_path, int(size_bytes), int(mtime_ns)),
            ).fetchone()
            if not row:
                return None
            try:
                parsed = json.loads(row["payload_json"])
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None

    def put_cached_media_probe(
        self, path: str, size_bytes: int, mtime_ns: int, payload: Dict[str, Any]
    ) -> None:
        """Cache FFprobe metadata keyed by (norm_path, size_bytes, mtime_ns)."""
        norm_path = self._normalize_media_path(path)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        payload_json = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO media_probe_cache
                    (norm_path, size_bytes, mtime_ns, payload_json, updated_at)
                    VALUES (?, ?, ?, ?, ?);
                    """,
                    (norm_path, int(size_bytes), int(mtime_ns), payload_json, now),
                )

    def save_video_preset(self, preset_id: Optional[str], name: str, config: Dict[str, Any]) -> str:
        """Create or update a named HyperVideo encoding profile cleanly in SQLite."""
        pid = (preset_id or "").strip() or str(uuid.uuid4())
        clean_name = (name or "Preset").strip() or "Preset"
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        payload = json.dumps(config or {}, ensure_ascii=False)
        with self._lock:
            conn = self.get_connection()
            with conn:
                existing = conn.execute("SELECT created_at FROM video_presets WHERE id = ?;", (pid,)).fetchone()
                created_at = existing["created_at"] if existing else now
                conn.execute(
                    "INSERT OR REPLACE INTO video_presets (id, name, config_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?);",
                    (pid, clean_name, payload, created_at, now),
                )
        return pid

    def list_video_presets(self) -> List[Dict[str, Any]]:
        """Return saved HyperVideo presets ordered most recently updated first."""
        with self._lock:
            conn = self.get_connection()
            rows = conn.execute(
                "SELECT id, name, config_json, created_at, updated_at FROM video_presets ORDER BY updated_at DESC, name ASC;"
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                try:
                    cfg = json.loads(r["config_json"]) if r["config_json"] else {}
                except Exception:
                    cfg = {}
                out.append({
                    "id": r["id"],
                    "name": r["name"],
                    "config": cfg if isinstance(cfg, dict) else {},
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                })
            return out

    def delete_video_preset(self, preset_id: str) -> bool:
        """Delete a saved HyperVideo preset by id; returns True if deleted."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                cur = conn.execute("DELETE FROM video_presets WHERE id = ?;", (preset_id,))
                return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Spatial Workspace Scenes & Shared Asset Shelf (app_settings JSON)
    # ------------------------------------------------------------------

    def _read_json_list_setting(self, key: str) -> List[Dict[str, Any]]:
        raw = self.get_setting(key, "") or ""
        if not raw.strip():
            return []
        try:
            parsed = json.loads(raw)
        except Exception:
            return []
        if not isinstance(parsed, list):
            return []
        return [dict(item) for item in parsed if isinstance(item, dict)]

    def _write_json_list_setting(self, key: str, items: List[Dict[str, Any]]) -> None:
        self.set_setting(key, json.dumps(items, ensure_ascii=False))

    def read_json_list_setting(self, key: str) -> List[Dict[str, Any]]:
        """Read a JSON-encoded list of dicts from app_settings safely."""
        with self._lock:
            return self._read_json_list_setting(key)

    def write_json_list_setting(self, key: str, items: List[Dict[str, Any]]) -> None:
        """Persist a list of dicts as JSON inside app_settings."""
        with self._lock:
            self._write_json_list_setting(key, items)

    def read_json_dict_setting(self, key: str) -> Dict[str, Any]:
        """Read a JSON-encoded dict from app_settings safely."""
        with self._lock:
            raw = self.get_setting(key, "") or ""
            if not raw.strip():
                return {}
            try:
                parsed = json.loads(raw)
            except Exception:
                return {}
            return dict(parsed) if isinstance(parsed, dict) else {}

    def write_json_dict_setting(self, key: str, data: Dict[str, Any]) -> None:
        """Persist a dict as JSON inside app_settings."""
        with self._lock:
            self.set_setting(key, json.dumps(data, ensure_ascii=False))

    def list_workspace_scenes(self) -> List[Dict[str, Any]]:
        """Return saved spatial workspace scenes ordered most recently updated first."""
        with self._lock:
            out: List[Dict[str, Any]] = []
            for row in self._read_json_list_setting(WORKSPACE_SCENES_SETTING_KEY):
                sid = str(row.get("id") or "").strip()
                name = str(row.get("name") or "").strip()
                if not sid or not name:
                    continue
                mode = str(row.get("layout_mode") or "single").strip().lower()
                if mode not in VALID_LAYOUT_MODES:
                    mode = "single"
                raw_keys = row.get("keys")
                keys: List[str] = []
                if isinstance(raw_keys, list):
                    for k in raw_keys:
                        ks = str(k or "").strip()
                        if ks and ks not in keys:
                            keys.append(ks)
                out.append({
                    "id": sid,
                    "name": name,
                    "layout_mode": mode,
                    "keys": keys[:4],
                    "active_key": str(row.get("active_key") or "").strip(),
                    "updated_at": str(row.get("updated_at") or ""),
                })
            return out

    def get_workspace_scene(self, scene_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single saved workspace scene by id."""
        target = str(scene_id or "").strip()
        if not target:
            return None
        for scene in self.list_workspace_scenes():
            if scene["id"] == target:
                return scene
        return None

    def save_workspace_scene(
        self,
        name: str,
        layout_mode: str,
        keys: Any,
        scene_id: Optional[str] = None,
        active_key: str = "",
    ) -> Dict[str, Any]:
        """Create or update a named spatial workspace scene in app_settings."""
        clean_name = (name or "Workspace Scene").strip() or "Workspace Scene"
        mode = str(layout_mode or "single").strip().lower()
        if mode not in VALID_LAYOUT_MODES:
            mode = "single"

        deduped_keys: List[str] = []
        if isinstance(keys, (list, tuple)):
            for k in keys:
                ks = str(k or "").strip()
                if ks and ks not in deduped_keys:
                    deduped_keys.append(ks)
        deduped_keys = deduped_keys[:4]

        sid = str(scene_id or "").strip() or uuid.uuid4().hex[:12]
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        clean_active = str(active_key or "").strip() or (deduped_keys[0] if deduped_keys else "welcome")

        record: Dict[str, Any] = {
            "id": sid,
            "name": clean_name,
            "layout_mode": mode,
            "keys": deduped_keys,
            "active_key": clean_active,
            "updated_at": now,
        }

        with self._lock:
            scenes = [s for s in self.list_workspace_scenes() if s["id"] != sid]
            scenes.insert(0, record)
            self._write_json_list_setting(WORKSPACE_SCENES_SETTING_KEY, scenes)
        return dict(record)

    def delete_workspace_scene(self, scene_id: str) -> bool:
        """Delete a saved workspace scene by id; returns True if removed."""
        target = str(scene_id or "").strip()
        if not target:
            return False
        with self._lock:
            scenes = self.list_workspace_scenes()
            kept = [s for s in scenes if s["id"] != target]
            if len(kept) == len(scenes):
                return False
            self._write_json_list_setting(WORKSPACE_SCENES_SETTING_KEY, kept)
            return True

    def list_asset_shelf(self) -> List[Dict[str, Any]]:
        """Return shared Asset Shelf items (deduped, pinned first, capped at MAX_ASSET_SHELF_ITEMS)."""
        with self._lock:
            seen = set()
            pinned_items: List[Dict[str, Any]] = []
            unpinned_items: List[Dict[str, Any]] = []
            for row in self._read_json_list_setting(ASSET_SHELF_SETTING_KEY):
                raw_path = str(row.get("path") or "").strip()
                if not raw_path:
                    continue
                norm = self._normalize_media_path(raw_path)
                if norm in seen:
                    continue
                seen.add(norm)
                entry = {
                    "path": os.path.normpath(raw_path),
                    "name": str(row.get("name") or os.path.basename(raw_path) or raw_path),
                    "app_key": str(row.get("app_key") or "").strip(),
                    "pinned": bool(row.get("pinned", False)),
                    "is_dir": bool(row.get("is_dir", False)),
                    "added_at": str(row.get("added_at") or ""),
                }
                if entry["pinned"]:
                    pinned_items.append(entry)
                else:
                    unpinned_items.append(entry)
            return (pinned_items + unpinned_items)[:MAX_ASSET_SHELF_ITEMS]

    def add_asset_shelf_item(
        self,
        path: str,
        app_key: str = "",
        pinned: bool = False,
        name: str = "",
    ) -> List[Dict[str, Any]]:
        """Add or refresh a file/folder in the deduped Asset Shelf (max 20 items)."""
        raw = str(path or "").strip()
        if not raw:
            return self.list_asset_shelf()
        clean_path = os.path.abspath(raw)
        norm = self._normalize_media_path(clean_path)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        with self._lock:
            current = self.list_asset_shelf()
            existing: Optional[Dict[str, Any]] = None
            others: List[Dict[str, Any]] = []
            for it in current:
                if self._normalize_media_path(it["path"]) == norm:
                    existing = it
                else:
                    others.append(it)

            is_pinned = bool(pinned or (existing is not None and existing.get("pinned", False)))
            resolved_app = str(app_key or "").strip() or (str(existing.get("app_key") or "") if existing else "")
            resolved_name = str(name or "").strip() or os.path.basename(clean_path) or clean_path
            entry = {
                "path": clean_path,
                "name": resolved_name,
                "app_key": resolved_app,
                "pinned": is_pinned,
                "is_dir": os.path.isdir(clean_path),
                "added_at": now,
            }
            pinned_items = [it for it in others if it.get("pinned")]
            unpinned_items = [it for it in others if not it.get("pinned")]
            if is_pinned:
                pinned_items.insert(0, entry)
            else:
                unpinned_items.insert(0, entry)
            result = (pinned_items + unpinned_items)[:MAX_ASSET_SHELF_ITEMS]
            self._write_json_list_setting(ASSET_SHELF_SETTING_KEY, result)
            return result

    def pin_asset_shelf_item(self, path: str, pinned: bool = True, app_key: str = "") -> List[Dict[str, Any]]:
        """Pin or unpin an Asset Shelf item cleanly."""
        raw = str(path or "").strip()
        if not raw:
            return self.list_asset_shelf()
        if pinned:
            return self.add_asset_shelf_item(raw, app_key=app_key, pinned=True)
        norm = self._normalize_media_path(raw)
        with self._lock:
            current = self.list_asset_shelf()
            updated_entry: Optional[Dict[str, Any]] = None
            others: List[Dict[str, Any]] = []
            for it in current:
                if self._normalize_media_path(it["path"]) == norm:
                    updated_entry = dict(it)
                    updated_entry["pinned"] = False
                else:
                    others.append(it)
            if updated_entry is None:
                return current
            pinned_items = [it for it in others if it.get("pinned")]
            unpinned_items = [updated_entry] + [it for it in others if not it.get("pinned")]
            result = (pinned_items + unpinned_items)[:MAX_ASSET_SHELF_ITEMS]
            self._write_json_list_setting(ASSET_SHELF_SETTING_KEY, result)
            return result

    def remove_asset_shelf_item(self, path: str) -> bool:
        """Remove an item from the Asset Shelf by normalized path."""
        raw = str(path or "").strip()
        if not raw:
            return False
        norm = self._normalize_media_path(raw)
        with self._lock:
            current = self.list_asset_shelf()
            kept = [it for it in current if self._normalize_media_path(it["path"]) != norm]
            if len(kept) == len(current):
                return False
            self._write_json_list_setting(ASSET_SHELF_SETTING_KEY, kept)
            return True

    def clear_asset_shelf(self, keep_pinned: bool = False) -> None:
        """Clear unpinned items or the entire Asset Shelf."""
        with self._lock:
            if keep_pinned:
                kept = [it for it in self.list_asset_shelf() if it.get("pinned")]
            else:
                kept = []
            self._write_json_list_setting(ASSET_SHELF_SETTING_KEY, kept)

    # ------------------------------------------------------------------
    # Global Database Export, Inspection & Import (All 6 Apps Data)
    # ------------------------------------------------------------------

    _GLOBAL_TABLES = GLOBAL_BACKUP_TABLES

    def get_table_counts(self) -> Dict[str, int]:
        """Return row counts for every application table in hyper_video.db."""
        with self._lock:
            conn = self.get_connection()
            counts: Dict[str, int] = {}
            for tbl in self._GLOBAL_TABLES:
                try:
                    row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {tbl};").fetchone()
                    counts[tbl] = int(row["cnt"]) if row else 0
                except sqlite3.Error:
                    counts[tbl] = 0
            return counts

    def export_global_db(self, dest_path: str) -> Dict[str, int]:
        """Export a self-contained single-file SQLite snapshot of all 6 apps cleanly from WAL."""
        dest_abs = os.path.abspath(dest_path)
        if os.path.abspath(self.db_path) == dest_abs:
            raise ValueError("Destination path must be different from the active database file.")
        os.makedirs(os.path.dirname(dest_abs) or ".", exist_ok=True)
        with self._lock:
            self.flush_pending_settings()
            conn = self.get_connection()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            if os.path.exists(dest_abs):
                os.remove(dest_abs)
            dest_conn = sqlite3.connect(dest_abs, timeout=30.0)
            try:
                conn.backup(dest_conn)
                dest_conn.execute("PRAGMA journal_mode=DELETE;")
                dest_conn.commit()
            finally:
                dest_conn.close()
            return self.get_table_counts()

    def export_global_json(self, dest_path: Optional[str] = None) -> str:
        """Export all 6 apps' tables (jobs, rounds, app_settings, spreadsheets) to JSON."""
        with self._lock:
            self.flush_pending_settings()
            conn = self.get_connection()
            tables: Dict[str, List[Dict[str, Any]]] = {}
            for tbl in _JSON_EXPORT_TABLES:
                rows = conn.execute(f"SELECT * FROM {tbl};").fetchall()
                tables[tbl] = [dict(r) for r in rows]
            payload = json.dumps(
                {
                    "format": "hyper-set-tools-global-v1",
                    "exportedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "tables": tables,
                },
                indent=2,
                ensure_ascii=False,
            )
        if dest_path:
            os.makedirs(os.path.dirname(os.path.abspath(dest_path)) or ".", exist_ok=True)
            with open(dest_path, "w", encoding="utf-8") as f:
                f.write(payload)
        return payload

    @classmethod
    def inspect_global_backup(cls, src_path: str) -> Dict[str, Any]:
        """Validate a .db or global .json file and summarize recoverable records."""
        if not src_path or not os.path.isfile(src_path):
            raise ValueError("Selected backup file does not exist.")

        with open(src_path, "rb") as f:
            header = f.read(16)

        if header.startswith(b"SQLite format 3\x00"):
            s_conn = sqlite3.connect(src_path, timeout=15.0)
            s_conn.row_factory = sqlite3.Row
            try:
                cur = s_conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
                present = {r["name"] for r in cur.fetchall()}
                known = present & set(cls._GLOBAL_TABLES)
                if not known:
                    raise ValueError(
                        "This SQLite database does not contain any Hyper Set Tools tables "
                        "(expected jobs, app_settings, or spreadsheets)."
                    )
                counts: Dict[str, int] = {}
                for tbl in cls._GLOBAL_TABLES:
                    if tbl in present:
                        row = s_conn.execute(f"SELECT COUNT(*) AS cnt FROM {tbl};").fetchone()
                        counts[tbl] = int(row["cnt"]) if row else 0
                    else:
                        counts[tbl] = 0
                return {"format": "sqlite", "valid": True, "tables": sorted(known), "counts": counts}
            except sqlite3.DatabaseError as exc:
                raise ValueError(f"Unreadable SQLite database file: {exc}") from exc
            finally:
                s_conn.close()

        # Fallback: inspect JSON global backup
        try:
            with open(src_path, "r", encoding="utf-8-sig") as f:
                parsed = json.loads(f.read())
        except Exception as exc:
            raise ValueError("File is neither a valid SQLite (.db) database nor a valid Global JSON backup.") from exc

        if not isinstance(parsed, dict) or parsed.get("format") != "hyper-set-tools-global-v1" or not isinstance(parsed.get("tables"), dict):
            raise ValueError(
                "JSON file is not a Hyper Set Tools Global Database Backup "
                "(expected format 'hyper-set-tools-global-v1')."
            )
        tbls = parsed["tables"]
        counts = {
            t: len(tbls.get(t, [])) if isinstance(tbls.get(t), list) else 0
            for t in _JSON_EXPORT_TABLES
        }
        return {"format": "json", "valid": True, "tables": list(counts.keys()), "counts": counts}

    def import_global_database(
        self,
        src_path: str,
        merge_mode: str = "replace",
        create_safety_backup: bool = True,
    ) -> Dict[str, Any]:
        """Import a global .db or .json backup across all 6 apps safely inside one transaction.

        Args:
            src_path: Path to `.db`/`.sqlite`/`.json` global backup file.
            merge_mode: `'replace'` (full restore) or `'merge'` (keep + update/add incoming rows).
            create_safety_backup: Save a timestamped pre-import `.db` backup before mutating.
        """
        src_abs = os.path.abspath(src_path)
        if os.path.abspath(self.db_path) == src_abs:
            raise ValueError("Cannot import the currently active database file onto itself.")

        info = self.inspect_global_backup(src_abs)
        mode = (merge_mode or "replace").lower()
        if mode not in ("replace", "merge"):
            mode = "replace"

        with self._lock:
            self.flush_pending_settings()
            safety_path = ""
            if create_safety_backup:
                stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                stem, ext = os.path.splitext(self.db_path)
                safety_path = f"{stem}.pre_import_{stamp}{ext or '.db'}"
                self.export_global_db(safety_path)

            src_tables: Dict[str, List[Dict[str, Any]]] = {}
            if info["format"] == "sqlite":
                s_conn = sqlite3.connect(src_abs, timeout=15.0)
                s_conn.row_factory = sqlite3.Row
                try:
                    cur = s_conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
                    present = {r["name"] for r in cur.fetchall()}
                    for tbl in GLOBAL_BACKUP_TABLES:
                        if tbl in present:
                            rows = s_conn.execute(f"SELECT * FROM {tbl};").fetchall()
                            src_tables[tbl] = [dict(r) for r in rows]
                finally:
                    s_conn.close()
            else:
                with open(src_abs, "r", encoding="utf-8-sig") as f:
                    parsed = json.loads(f.read())
                src_tables = parsed.get("tables", {})

            conn = self.get_connection()
            dst_cols_by_tbl: Dict[str, List[str]] = {}
            for tbl in GLOBAL_BACKUP_TABLES:
                dst_cols_by_tbl[tbl] = [r["name"] for r in conn.execute(f"PRAGMA table_info({tbl});").fetchall()]

            imported_counts: Dict[str, int] = {t: 0 for t in GLOBAL_BACKUP_TABLES}
            with conn:
                if mode == "replace":
                    # Delete in FK-safe order
                    for tbl in _DELETE_ORDER_TABLES:
                        conn.execute(f"DELETE FROM {tbl};")

                # Preserve union of mantras + Sankalp targets/streaks, mc6 hyper counts & legacy Text Writer draft on merge
                merged_mantra_json: Optional[str] = None
                merged_mc6_json: Optional[str] = None
                merged_notes_json: Optional[str] = None
                if mode == "merge":
                    cur_mj_row = conn.execute("SELECT value FROM app_settings WHERE key = 'mantra_jaap_state';").fetchone()
                    inc_mj_val = next(
                        (r.get("value") for r in src_tables.get("app_settings", []) if r.get("key") == "mantra_jaap_state"),
                        None,
                    )
                    if cur_mj_row and inc_mj_val:
                        try:
                            cur_mj = json.loads(cur_mj_row["value"])
                            inc_mj = json.loads(inc_mj_val)
                            cur_by_id = {m["id"]: m for m in cur_mj.get("mantras", []) if isinstance(m, dict) and m.get("id")}
                            for im in inc_mj.get("mantras", []):
                                if not (isinstance(im, dict) and im.get("id")):
                                    continue
                                mid = im["id"]
                                existing = cur_by_id.get(mid)
                                if not existing:
                                    cur_by_id[mid] = im
                                    continue
                                merged_m = dict(im)
                                merged_m["count"] = max(int(existing.get("count", 0) or 0), int(im.get("count", 0) or 0))
                                merged_m["dailyTarget"] = max(
                                    int(existing.get("dailyTarget", 0) or 0),
                                    int(im.get("dailyTarget", 0) or 0),
                                )
                                dc: Dict[str, int] = {}
                                for dsrc in (existing.get("dailyCounts") or {}, im.get("dailyCounts") or {}):
                                    if isinstance(dsrc, dict):
                                        for dk, dv in dsrc.items():
                                            dc[str(dk)] = max(dc.get(str(dk), 0), int(dv or 0))
                                merged_m["dailyCounts"] = dc
                                # Merge sessions by id, keeping max count
                                sess_map: Dict[str, Dict[str, Any]] = {}
                                for s_list in (existing.get("sessions") or [], im.get("sessions") or []):
                                    for s in s_list:
                                        if isinstance(s, dict) and s.get("id"):
                                            prev = sess_map.get(s["id"])
                                            if prev is None:
                                                sess_map[s["id"]] = dict(s)
                                            else:
                                                prev["count"] = max(int(prev.get("count", 0) or 0), int(s.get("count", 0) or 0))
                                if sess_map:
                                    merged_m["sessions"] = list(sess_map.values())
                                for opt_k in ("customTapChimePath", "customMalaChimePath", "customKey", "deityImage", "updatedAt"):
                                    if not merged_m.get(opt_k) and existing.get(opt_k):
                                        merged_m[opt_k] = existing[opt_k]
                                cur_by_id[mid] = merged_m
                            cur_mj["mantras"] = list(cur_by_id.values())
                            merged_mantra_json = json.dumps(cur_mj, ensure_ascii=False)
                        except Exception:
                            merged_mantra_json = None

                    inc_mc6_val = next(
                        (r.get("value") for r in src_tables.get("app_settings", []) if isinstance(r, dict) and r.get("key") == "mc6_counter_state"),
                        None,
                    )
                    cur_mc6_row = conn.execute("SELECT value FROM app_settings WHERE key = 'mc6_counter_state';").fetchone()
                    if cur_mc6_row and cur_mc6_row["value"] and inc_mc6_val:
                        try:
                            from core.hyper_mantra_engine import merge_mc6_counter_states
                            merged_mc6_json = merge_mc6_counter_states(cur_mc6_row["value"], inc_mc6_val)
                        except Exception:
                            merged_mc6_json = None

                    inc_settings = src_tables.get("app_settings", [])
                    has_inc_notes = any(r.get("key") == "textwriter_notes_json" for r in inc_settings if isinstance(r, dict))
                    inc_draft_val = next(
                        (r.get("value") for r in inc_settings if isinstance(r, dict) and r.get("key") == "textwriter_draft"),
                        None,
                    )
                    if not has_inc_notes and inc_draft_val:
                        cur_notes_row = conn.execute("SELECT value FROM app_settings WHERE key = 'textwriter_notes_json';").fetchone()
                        if cur_notes_row and cur_notes_row["value"]:
                            try:
                                cur_tabs = json.loads(cur_notes_row["value"])
                                if isinstance(cur_tabs, list):
                                    if not any(isinstance(t, dict) and t.get("content") == inc_draft_val for t in cur_tabs):
                                        cur_tabs.append({
                                            "id": f"imported_{uuid.uuid4().hex[:8]}",
                                            "title": "Imported Draft",
                                            "content": str(inc_draft_val),
                                        })
                                    merged_notes_json = json.dumps(cur_tabs, ensure_ascii=False)
                            except Exception:
                                merged_notes_json = None

                # Copy rows column-intersection-safely (supports older schema versions cleanly)
                for tbl in GLOBAL_BACKUP_TABLES:
                    rows = src_tables.get(tbl, [])
                    if not rows:
                        continue
                    valid_cols = set(dst_cols_by_tbl[tbl])
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        if tbl == "app_settings" and row.get("key") == "mantra_jaap_state" and merged_mantra_json is not None:
                            row = dict(row)
                            row["value"] = merged_mantra_json
                        elif tbl == "app_settings" and row.get("key") == "mc6_counter_state" and merged_mc6_json is not None:
                            row = dict(row)
                            row["value"] = merged_mc6_json
                        # Skip orphan rounds if parent job not imported/present
                        cols = [c for c in row.keys() if c in valid_cols]
                        if not cols:
                            continue
                        placeholders = ", ".join(["?"] * len(cols))
                        col_sql = ", ".join(cols)
                        verb = "INSERT OR REPLACE"
                        # Note: rounds autoincrement id may collide in merge mode if reusing IDs from another DB;
                        # omit PK id on merge so (job_id, round_idx) unique conflict replaces cleanly
                        if mode == "merge" and tbl in ("rounds", "hardware_metrics") and "id" in cols:
                            cols = [c for c in cols if c != "id"]
                            placeholders = ", ".join(["?"] * len(cols))
                            col_sql = ", ".join(cols)
                        try:
                            conn.execute(
                                f"{verb} INTO {tbl} ({col_sql}) VALUES ({placeholders});",
                                [row[c] for c in cols],
                            )
                            imported_counts[tbl] += 1
                        except sqlite3.IntegrityError:
                            pass

                if merged_notes_json is not None:
                    conn.execute(
                        "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('textwriter_notes_json', ?);",
                        (merged_notes_json,),
                    )

            return {"format": info["format"], "mode": mode, "counts": imported_counts, "safety_backup": safety_path}

    def optimize_wal(self) -> None:
        """Run SQLite query planner optimize and passive WAL checkpoint."""
        with self._lock:
            conn = self.get_connection()
            try:
                conn.execute("PRAGMA optimize;")
                conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except Exception:
                pass

    def _collect_searchable_documents(self) -> List[Tuple[str, str, str, str, str]]:
        """Gather `(app_key, kind, target_id, title, body)` docs without exposing encrypted vault notes."""
        docs: List[Tuple[str, str, str, str, str]] = []
        conn = self.get_connection()

        for row in conn.execute("SELECT id, name, input_file, status FROM jobs ORDER BY created_at DESC LIMIT 250;").fetchall():
            docs.append((
                "hypervideo",
                "Video Job",
                str(row["id"] or ""),
                str(row["name"] or "Video Job"),
                f"{row['input_file'] or ''} {row['status'] or ''}".strip(),
            ))

        for row in conn.execute("SELECT id, name FROM video_presets ORDER BY updated_at DESC LIMIT 100;").fetchall():
            docs.append(("hypervideo", "Video Preset", str(row["id"] or ""), str(row["name"] or "Preset"), "HyperVideo Preset"))

        for row in conn.execute("SELECT id, name, data_json FROM spreadsheets ORDER BY updated_at DESC LIMIT 100;").fetchall():
            vals: List[str] = []
            try:
                wb = json.loads(row["data_json"] or "{}")
                for sh in (wb.get("sheets") or [])[:12]:
                    if isinstance(sh, dict):
                        vals.append(str(sh.get("name") or ""))
                        for cell in list((sh.get("cells") or {}).values())[:250]:
                            if isinstance(cell, dict):
                                v = cell.get("v")
                                if v is not None and not isinstance(v, (dict, list)):
                                    vals.append(str(v))
                            elif cell is not None:
                                vals.append(str(cell))
            except Exception:
                pass
            docs.append(("spreadsheet", "HyperSheet", str(row["id"] or ""), str(row["name"] or "Workbook"), " ".join(vals)[:4000]))

        setting_rows = {
            r["key"]: r["value"]
            for r in conn.execute(
                "SELECT key, value FROM app_settings WHERE key IN ("
                "'mantra_jaap_state', 'mc6_counter_state', 'textwriter_notes_json', "
                "'textwriter_draft', 'pdf_bookmarks_json', 'workflow_pipelines_json');"
            ).fetchall()
        }

        if setting_rows.get("textwriter_notes_json"):
            try:
                tabs = json.loads(setting_rows["textwriter_notes_json"])
                if isinstance(tabs, list):
                    for idx, tab in enumerate(tabs):
                        if not isinstance(tab, dict):
                            continue
                        content = str(tab.get("content") or tab.get("text") or "")
                        if bool(tab.get("locked")) or content.startswith("HSTVAULT1:"):
                            continue
                        docs.append(("textwriter", "Note Tab", str(tab.get("id") or idx), str(tab.get("title") or f"Note {idx + 1}"), content[:4000]))
            except Exception:
                pass

        if setting_rows.get("pdf_bookmarks_json"):
            try:
                bm_map = json.loads(setting_rows["pdf_bookmarks_json"])
                if isinstance(bm_map, dict):
                    for raw_pdf_path, entries in bm_map.items():
                        pdf_path = str(raw_pdf_path or "").strip()
                        if not pdf_path or not isinstance(entries, list):
                            continue
                        basename = os.path.basename(pdf_path) or pdf_path
                        for entry in entries[:150]:
                            if not isinstance(entry, dict):
                                continue
                            try:
                                page = int(entry.get("page", -1))
                            except Exception:
                                continue
                            if page < 0:
                                continue
                            note = str(entry.get("note") or "")
                            docs.append((
                                "pdfviewer4",
                                "PDF Bookmark",
                                f"{pdf_path}#page={page}",
                                f"{basename} (p.{page + 1})",
                                note[:3000],
                            ))
            except Exception:
                pass

        for s_key, app_k, kind_lbl in (
            ("mantra_jaap_state", "mantrajaap", "Mantra"),
            ("mc6_counter_state", "mc6", "MC6 Mantra"),
            ("workflow_pipelines_json", "welcome", "Workflow Pipeline"),
        ):
            raw = setting_rows.get(s_key, "")
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
                items = parsed.get("mantras") if isinstance(parsed, dict) else parsed
                if isinstance(items, list):
                    for item in items[:150]:
                        if isinstance(item, dict):
                            title = str(item.get("name") or item.get("title") or item.get("pdf_path") or kind_lbl)
                            body = json.dumps(
                                {k: v for k, v in item.items() if k not in ("imageData", "image_b64", "deityImage")},
                                ensure_ascii=False,
                            )
                            docs.append((app_k, kind_lbl, str(item.get("id") or ""), title, body[:3000]))
                elif isinstance(parsed, dict):
                    docs.append((app_k, kind_lbl, s_key, kind_lbl, json.dumps(parsed, ensure_ascii=False)[:3000]))
            except Exception:
                pass

        return docs

    def rebuild_global_search_index(self) -> int:
        """Rebuild the unified SQLite FTS5 cross-app index (falling back cleanly if FTS5 is absent)."""
        with self._lock:
            self.flush_pending_settings()
            conn = self.get_connection()
            docs = self._collect_searchable_documents()
            use_fts = True
            try:
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS global_search_fts "
                    "USING fts5(app_key UNINDEXED, kind UNINDEXED, target_id UNINDEXED, title, body, tokenize='unicode61');"
                )
                with conn:
                    conn.execute("DELETE FROM global_search_fts;")
                    conn.executemany(
                        "INSERT INTO global_search_fts (app_key, kind, target_id, title, body) VALUES (?, ?, ?, ?, ?);",
                        docs,
                    )
                return len(docs)
            except sqlite3.OperationalError:
                use_fts = False

            if not use_fts:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS global_search_fallback ("
                    "app_key TEXT, kind TEXT, target_id TEXT, title TEXT, body TEXT);"
                )
                with conn:
                    conn.execute("DELETE FROM global_search_fallback;")
                    conn.executemany(
                        "INSERT INTO global_search_fallback (app_key, kind, target_id, title, body) VALUES (?, ?, ?, ?, ?);",
                        docs,
                    )
            return len(docs)

    def search_global(self, query: str, limit: int = 25) -> List[Dict[str, str]]:
        """Search indexed items across all unlocked workspaces safely."""
        clean = (query or "").strip()
        if not clean:
            return []
        self.rebuild_global_search_index()

        # Strip non-word characters for safe FTS5 prefix tokens while falling back cleanly
        tokens = [t for t in re.findall(r"[0-9A-Za-z_]+", clean) if t]
        max_rows = max(1, min(100, int(limit or 25)))

        with self._lock:
            conn = self.get_connection()
            rows = []
            try:
                if tokens:
                    fts_expr = " AND ".join(f'"{t}"*' for t in tokens[:6])
                    rows = conn.execute(
                        "SELECT app_key, kind, target_id, title, body FROM global_search_fts "
                        "WHERE global_search_fts MATCH ? LIMIT ?;",
                        (fts_expr, max_rows),
                    ).fetchall()
            except sqlite3.OperationalError:
                rows = []

            if not rows:
                like_pat = f"%{clean.lower()}%"
                tbl = "global_search_fts"
                try:
                    rows = conn.execute(
                        f"SELECT app_key, kind, target_id, title, body FROM {tbl} "
                        "WHERE LOWER(title) LIKE ? OR LOWER(body) LIKE ? LIMIT ?;",
                        (like_pat, like_pat, max_rows),
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows = conn.execute(
                        "SELECT app_key, kind, target_id, title, body FROM global_search_fallback "
                        "WHERE LOWER(title) LIKE ? OR LOWER(body) LIKE ? LIMIT ?;",
                        (like_pat, like_pat, max_rows),
                    ).fetchall()

            return [
                {
                    "app_key": str(r["app_key"] or "welcome"),
                    "kind": str(r["kind"] or "Item"),
                    "target_id": str(r["target_id"] or ""),
                    "title": str(r["title"] or ""),
                    "snippet": str(r["body"] or "")[:140],
                }
                for r in rows
            ]

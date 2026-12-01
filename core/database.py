"""SQLite Job Database module for Hyper Video Win.
Manages persistent state, job queues, per-round history, hardware telemetry,
and crash recovery checkpoints using SQLite with Write-Ahead Logging (WAL).
"""

from __future__ import annotations
import sqlite3
import os
import sys
import json
import uuid
import datetime
import math
from typing import Any, Dict, List, Optional
import threading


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
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT
                );
                """)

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

                conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_rounds_job_id ON rounds(job_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_metrics_time ON hardware_metrics(timestamp);")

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

        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("""
                INSERT INTO jobs (
                    id, name, input_file, output_dir, final_file, speed_factor,
                    join_times, full_repeats, include_audio, audio_boost_percent,
                    audio_limiter, audio_loudnorm, codec, preset, crf,
                    assigned_gpu, status, current_round, total_rounds, progress,
                    effective_repeats, duration_in, size_in, temp_dir, created_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?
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
            values.append(v)
        values.append(job_id)

        sql = f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?;"
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute(sql, values)

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Get single job dictionary."""
        with self._lock:
            conn = self.get_connection()
            cur = conn.execute("SELECT * FROM jobs WHERE id = ?;", (job_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def get_all_jobs(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """List jobs ordered by creation time descending."""
        with self._lock:
            conn = self.get_connection()
            if status:
                cur = conn.execute("SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC;", (status,))
            else:
                cur = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC;")
            return [dict(r) for r in cur.fetchall()]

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

    def close(self) -> None:
        """Close connections associated with this database in current thread."""
        with self._lock:
            if hasattr(_LOCAL, "connections") and self.db_path in _LOCAL.connections:
                try:
                    _LOCAL.connections[self.db_path].close()
                except Exception:
                    pass
                del _LOCAL.connections[self.db_path]

    def set_setting(self, key: str, value: str) -> None:
        """Store or update setting value."""
        with self._lock:
            conn = self.get_connection()
            with conn:
                conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?);", (key, str(value)))

"""Local loopback HTTP Media Server & Cached WebM/Ogg FFmpeg Transcoder.

Powers VL1 (MP4 Grid Player) and Loop100 (100x Audio Looper) inside PySide6
QWebEngineView using a strict 127.0.0.1 ephemeral-port origin so:
  - YouTube IFrame Player embeds never fail with missing-origin Error 150/153
  - Only explicitly registered files are exposed behind opaque UUID tokens
  - HTTP Range (206 Partial Content) works smoothly for seeking & looping
  - Proprietary H.264/AAC local files can be cached once to open VP8/Opus WebM/Ogg
    for standard PyPI PySide6 QtWebEngine builds
"""

from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import re
import subprocess
import tempfile
import threading
import uuid
from typing import Dict, Optional, Tuple

from core.process_utils import find_ffmpeg_binary, run_silent

OPEN_VIDEO_EXTS = {".webm"}
OPEN_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".opus"}

_MIME_TYPES: Dict[str, str] = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def get_webcache_dir() -> str:
    d = os.path.join(tempfile.gettempdir(), "HyperSetTools", "webcache")
    os.makedirs(d, exist_ok=True)
    return d


def compute_media_cache_key(src_path: str, kind: str) -> str:
    st = os.stat(src_path)
    payload = f"{os.path.abspath(src_path)}|{st.st_size}|{st.st_mtime_ns}|{kind}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def get_cached_transcode_path(src_path: str, kind: str) -> str:
    ext = ".webm" if kind == "video" else ".ogg"
    return os.path.join(get_webcache_dir(), f"{compute_media_cache_key(src_path, kind)}{ext}")


def needs_webengine_transcode(src_path: str, kind: str) -> bool:
    ext = os.path.splitext(src_path)[1].lower()
    if kind == "video":
        return ext not in OPEN_VIDEO_EXTS
    return ext not in OPEN_AUDIO_EXTS


def _is_open_codec_set(codecs: set[str]) -> bool:
    if not codecs:
        return False
    video_open = bool(codecs & {"vp8", "vp9", "av1"})
    bad_audio = bool(codecs & {"aac", "ac3", "eac3", "alac"})
    return video_open and not bad_audio


def probe_video_already_open_codec(src_path: str, db=None) -> bool:
    """Return True when ffprobe reports VP8/VP9/AV1 video & Vorbis/Opus audio inside any container."""
    cached = None
    st = None
    if db is not None and src_path and os.path.isfile(src_path):
        try:
            st = os.stat(src_path)
            cached = db.get_cached_media_probe(src_path, st.st_size, st.st_mtime_ns)
            if isinstance(cached, dict):
                if isinstance(cached.get("codecs"), list):
                    return _is_open_codec_set({str(c).strip().lower() for c in cached["codecs"] if c})
                if isinstance(cached.get("streams"), list):
                    stream_codecs = {
                        str(s.get("codec_name", "")).strip().lower()
                        for s in cached["streams"]
                        if s.get("codec_name")
                    }
                    if stream_codecs:
                        return _is_open_codec_set(stream_codecs)
        except Exception:
            cached = None

    ffmpeg_bin = find_ffmpeg_binary()
    ffprobe_bin = ffmpeg_bin.replace("ffmpeg", "ffprobe") if ffmpeg_bin else ""
    if not ffprobe_bin or not os.path.exists(ffprobe_bin):
        return os.path.splitext(src_path)[1].lower() in OPEN_VIDEO_EXTS
    try:
        res = run_silent(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                src_path,
            ],
            timeout=8,
        )
        codecs = {line.strip().lower() for line in (res.stdout or "").splitlines() if line.strip()}
        if db is not None and src_path and os.path.isfile(src_path):
            try:
                if st is None:
                    st = os.stat(src_path)
                payload = dict(cached) if isinstance(cached, dict) else {}
                payload["codecs"] = sorted(codecs)
                db.put_cached_media_probe(src_path, st.st_size, st.st_mtime_ns, payload)
            except Exception:
                pass
        return _is_open_codec_set(codecs)
    except Exception:
        return False


def ensure_webengine_playable_file(
    src_path: str,
    kind: str = "video",
    progress_cb=None,
    db=None,
) -> Tuple[str, bool]:
    """Ensure local media is playable in PyPI PySide6 QtWebEngine.

    Returns ``(playable_path, was_cached_or_transcoded)``.
    Falls back cleanly to ``(src_path, False)`` if FFmpeg is missing or fails.
    """
    if not os.path.isfile(src_path):
        raise FileNotFoundError(src_path)

    if not needs_webengine_transcode(src_path, kind):
        return src_path, False

    if kind == "video" and probe_video_already_open_codec(src_path, db=db):
        return src_path, False

    cache_path = get_cached_transcode_path(src_path, kind)
    if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 1024:
        return cache_path, True

    ffmpeg_bin = find_ffmpeg_binary()
    if not ffmpeg_bin:
        return src_path, False

    if progress_cb:
        progress_cb(f"Preparing WebEngine cache for {os.path.basename(src_path)}...")

    tmp_out = f"{cache_path}.part{uuid.uuid4().hex[:6]}{os.path.splitext(cache_path)[1]}"
    if kind == "video":
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            src_path,
            "-c:v",
            "libvpx",
            "-deadline",
            "realtime",
            "-cpu-used",
            "8",
            "-crf",
            "26",
            "-b:v",
            "0",
            "-c:a",
            "libopus",
            "-b:a",
            "96k",
            "-threads",
            "4",
            tmp_out,
        ]
    else:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            src_path,
            "-vn",
            "-c:a",
            "libvorbis",
            "-q:a",
            "4",
            tmp_out,
        ]

    try:
        proc = run_silent(cmd, timeout=600)
        if proc.returncode == 0 and os.path.isfile(tmp_out) and os.path.getsize(tmp_out) > 256:
            os.replace(tmp_out, cache_path)
            return cache_path, True
    except Exception:
        pass
    finally:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass

    return src_path, False


class LocalMediaServer:
    """Thread-safe loopback HTTP server for QtWebEngine HTML pages & tokenized media streams."""

    def __init__(self, db=None) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._media_map: Dict[str, str] = {}
        self._html_map: Dict[str, str] = {}
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        self.start()
        assert self._httpd is not None
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        with self._lock:
            if self._httpd is not None:
                return
            owner = self

            class _Handler(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, format: str, *args) -> None:  # noqa: A002
                    return

                def do_HEAD(self) -> None:
                    self._serve(send_body=False)

                def do_GET(self) -> None:
                    self._serve(send_body=True)

                def _serve(self, send_body: bool) -> None:
                    path = self.path.split("?", 1)[0]
                    if path.startswith("/pages/"):
                        token = path[len("/pages/") :]
                        html_doc = owner._get_html(token)
                        if html_doc is None:
                            self.send_response(404)
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        data = html_doc.encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        if send_body:
                            self.wfile.write(data)
                        return

                    if path.startswith("/media/"):
                        token = path[len("/media/") :]
                        file_path = owner._get_media_path(token)
                        if not file_path or not os.path.isfile(file_path):
                            self.send_response(403 if path.startswith("/media/") and token else 404)
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        self._stream_file(file_path, send_body=send_body)
                        return

                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def _stream_file(self, file_path: str, send_body: bool) -> None:
                    ext = os.path.splitext(file_path)[1].lower()
                    ctype = _MIME_TYPES.get(ext, "application/octet-stream")
                    total = os.path.getsize(file_path)
                    rng_hdr = self.headers.get("Range")
                    start = 0
                    end = total - 1
                    status = 200
                    if rng_hdr:
                        m = _RANGE_RE.match(rng_hdr.strip())
                        if m:
                            s_g, e_g = m.group(1), m.group(2)
                            if s_g:
                                start = int(s_g)
                            if e_g:
                                end = min(int(e_g), total - 1)
                            elif not s_g and e_g:
                                suffix = int(e_g)
                                start = max(0, total - suffix)
                                end = total - 1
                            if start >= total or start > end:
                                self.send_response(416)
                                self.send_header("Content-Range", f"bytes */{total}")
                                self.send_header("Content-Length", "0")
                                self.end_headers()
                                return
                            status = 206

                    length = max(0, end - start + 1)
                    self.send_response(status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(length))
                    self.send_header("Cache-Control", "no-store")
                    if status == 206:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                    self.end_headers()

                    if not send_body or length == 0:
                        return
                    try:
                        with open(file_path, "rb") as f:
                            f.seek(start)
                            rem = length
                            while rem > 0:
                                chunk = f.read(min(65536, rem))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                                rem -= len(chunk)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        pass

            self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            self._httpd.daemon_threads = True
            self._thread = threading.Thread(target=self._httpd.serve_forever, name="LocalMediaServer", daemon=True)
            self._thread.start()

    def register_media(self, file_path: str) -> str:
        abs_p = os.path.abspath(file_path)
        with self._lock:
            for tok, existing in self._media_map.items():
                if existing == abs_p:
                    return f"{self.base_url}/media/{tok}"
            tok = uuid.uuid4().hex
            self._media_map[tok] = abs_p
            return f"{self.base_url}/media/{tok}"

    def register_html(self, slot_key: str, html_doc: str) -> str:
        safe_slot = re.sub(r"[^a-zA-Z0-9_.-]", "_", slot_key) or "page.html"
        with self._lock:
            self._html_map[safe_slot] = html_doc
        return f"{self.base_url}/pages/{safe_slot}"

    def _get_media_path(self, token: str) -> Optional[str]:
        with self._lock:
            return self._media_map.get(token)

    def _get_html(self, token: str) -> Optional[str]:
        with self._lock:
            return self._html_map.get(token)

    def shutdown(self) -> None:
        with self._lock:
            httpd = self._httpd
            self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass

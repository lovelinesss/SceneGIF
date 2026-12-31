from backend.utils import get_subprocess_kwargs, get_report_filename
import os
import re
import sys
import subprocess
import threading
import time
import uuid
import json
import shutil
import logging
logger = logging.getLogger("scenegif.server")
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
import urllib.parse

# Fix for Windows embedded Python lacking current directory in sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
# Add vendor directory for bundled dependencies
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "vendor")))

from backend.job_manager import (
    create_job,
    get_job,
    start_job_thread,
    update_scene_text,
    merge_scenes,
    delete_single_scene,
    auto_tag_job_scenes,
    batch_delete_jobs,
    batch_auto_tag_jobs,
    get_storage_summary,
    cleanup_downloads_cache,
    save_job_to_disk,
    JobStatus,
)
from backend.utils import open_folder, check_ffmpeg, select_folder
from backend.video_meta import read_video_social_metrics, embed_video_social_metrics, normalize_social_metrics
from backend.favorites_db import (
    add_favorite,
    list_favorites,
    delete_favorite,
    update_favorite,
    export_favorites_to_excel,
    export_favorites_to_txt,
    get_favorite_count,
    auto_tag_all_favorites
)
from backend.visual_tagger import (
    get_tag_dictionary,
    add_custom_tag,
    delete_custom_tag,
    tag_scenes_batch
)

# Setup Paths
_ENV_APP_ROOT = os.environ.get("SCENEGIF_APP_ROOT")
if getattr(sys, "frozen", False):
    _BUNDLE_DIR = Path(sys._MEIPASS)
    BASE_DIR = Path(_ENV_APP_ROOT) if _ENV_APP_ROOT else Path(sys.executable).parent
else:
    _BUNDLE_DIR = Path(_ENV_APP_ROOT) if _ENV_APP_ROOT else Path(__file__).parent
    BASE_DIR = _BUNDLE_DIR

_window_opener_callback = None

def register_window_opener(cb):
    global _window_opener_callback
    _window_opener_callback = cb

UPLOADS_DIR = BASE_DIR / "data" / "uploads"
OUTPUTS_DIR = BASE_DIR / "data" / "outputs"
JOBS_DIR    = BASE_DIR / "data" / "jobs"
PREFERENCES_FILE = BASE_DIR / "data" / "preferences.json"
_PREFS_LOCK = threading.Lock()
_HOTFIX_FRONTEND = BASE_DIR / "updates" / "frontend"
if (_HOTFIX_FRONTEND / "index.html").is_file():
    FRONTEND_DIR = _HOTFIX_FRONTEND
elif (Path(__file__).resolve().parent / "frontend" / "index.html").is_file():
    FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"
else:
    FRONTEND_DIR = _BUNDLE_DIR / "frontend"

for d in [UPLOADS_DIR, OUTPUTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# Browser extension push inbox (thread-safe in-memory queue for one-click Chrome/Edge push)
_EXT_PUSH_LOCK = threading.Lock()
_EXT_PUSH_ITEMS = []  # Most recent items (max 30)
_EXT_DOWNLOAD_ONLY_SEQ = 0
_SERVER_STARTED_AT = time.time()
_LAST_UI_HEARTBEAT_TS = 0.0


def _touch_ui_heartbeat():
    global _LAST_UI_HEARTBEAT_TS
    _LAST_UI_HEARTBEAT_TS = time.time()


def _bump_download_only_seq():
    global _EXT_DOWNLOAD_ONLY_SEQ
    _EXT_DOWNLOAD_ONLY_SEQ += 1


def _start_extension_push_worker(
    push_id: str,
    page_url: str,
    media_url: str,
    title: str,
    referer: str,
    auto_process: bool,
    social_metrics: dict = None,
):
    def _worker():
        try:
            from backend.url_downloader import download_from_browser_push
            res = download_from_browser_push(
                page_url=page_url,
                uploads_dir=UPLOADS_DIR,
                media_url=media_url,
                title=title,
                referer=referer,
                task_id=push_id,
                social_metrics=social_metrics,
            )
            with _EXT_PUSH_LOCK:
                for it in _EXT_PUSH_ITEMS:
                    if it["push_id"] == push_id:
                        it["status"] = "ready"
                        it["video_id"] = res.get("video_id", "")
                        it["filename"] = res.get("filename") or title or "浏览器推送视频.mp4"
                        it["file_size"] = int(res.get("file_size") or 0)
                        it["playable_path"] = res.get("playable_path") or res.get("save_path") or ""
                        it["downloads_dir"] = res.get("downloads_dir") or ""
                        it["social_metrics"] = res.get("social_metrics") or social_metrics or {}
                        if res.get("mtime"):
                            it["created_ts"] = float(res["mtime"])
                        it["error"] = ""
                        break
                _bump_download_only_seq()
        except Exception as e:
            logger.warning(f"Browser extension push download failed ({push_id}): {e}")
            with _EXT_PUSH_LOCK:
                for it in _EXT_PUSH_ITEMS:
                    if it["push_id"] == push_id:
                        it["status"] = "failed"
                        it["error"] = str(e)
                        break
                _bump_download_only_seq()

    threading.Thread(target=_worker, daemon=True).start()


def _start_extension_download_only_worker(
    push_id: str,
    page_url: str,
    media_url: str,
    image_urls: list,
    title: str,
    referer: str,
    social_metrics: dict = None,
):
    def _worker():
        try:
            from backend.url_downloader import download_only_from_browser
            res = download_only_from_browser(
                page_url=page_url,
                media_url=media_url,
                image_urls=image_urls,
                title=title,
                referer=referer,
                task_id=push_id,
                fallback_downloads_dir=UPLOADS_DIR.parent / "downloads",
                social_metrics=social_metrics,
            )
            with _EXT_PUSH_LOCK:
                for it in _EXT_PUSH_ITEMS:
                    if it["push_id"] == push_id:
                        it["status"] = "ready"
                        it["media_kind"] = res.get("media_kind", "video")
                        it["item_count"] = int(res.get("item_count") or 1)
                        it["filename"] = res.get("filename") or title or "下载素材"
                        it["file_size"] = int(res.get("file_size") or 0)
                        it["saved_path"] = res.get("saved_path") or ""
                        it["downloads_dir"] = res.get("downloads_dir") or ""
                        it["social_metrics"] = res.get("social_metrics") or social_metrics or {}
                        it["error"] = ""
                        break
                _bump_download_only_seq()
        except Exception as e:
            logger.warning(f"Browser extension download-only failed ({push_id}): {e}")
            with _EXT_PUSH_LOCK:
                for it in _EXT_PUSH_ITEMS:
                    if it["push_id"] == push_id:
                        it["status"] = "failed"
                        it["error"] = str(e)
                        break
                _bump_download_only_seq()

    threading.Thread(target=_worker, daemon=True).start()


def _resolve_job_video_path(job: dict, video_filename: str = "") -> str:
    """Locate the original playable video file for inline workbench hover playback."""
    video_exts = (".mp4", ".mov", ".m4v", ".webm", ".mkv")
    output_dir = job.get("output_dir") or ""
    stem_hint = Path(video_filename).stem if video_filename else ""

    if output_dir and os.path.isdir(output_dir):
        candidates = []
        for entry in Path(output_dir).iterdir():
            if entry.is_file() and entry.suffix.lower() in video_exts:
                candidates.append(entry)
        if candidates:
            if stem_hint:
                for c in candidates:
                    if stem_hint in c.stem or c.stem in stem_hint:
                        return str(c)
            candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
            return str(candidates[0])

    vp = job.get("video_path") or ""
    if vp and os.path.isfile(vp):
        return str(vp)

    downloads_dir = UPLOADS_DIR.parent / "downloads"
    if stem_hint and downloads_dir.exists():
        for entry in downloads_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() in video_exts and (stem_hint in entry.stem or entry.stem in stem_hint):
                return str(entry)
    return ""


class RequestHandler(BaseHTTPRequestHandler):
    def address_string(self):
        # Prevent slow reverse DNS lookups on macOS / offline environments
        return str(self.client_address[0])

    def log_message(self, format, *args):
        # Suppress noisy default console logging
        pass

    def send_json(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/":
            path = "/frontend/index.html"
            
        if path.startswith("/frontend/"):
            rel_frontend = path[len("/frontend/"):].lstrip("/")
            file_path = (FRONTEND_DIR / rel_frontend).resolve()
            if not str(file_path).startswith(str(FRONTEND_DIR.resolve())) or not file_path.is_file():
                fallback_path = (_BUNDLE_DIR / "frontend" / rel_frontend).resolve()
                if str(fallback_path).startswith(str((_BUNDLE_DIR / "frontend").resolve())) and fallback_path.is_file():
                    file_path = fallback_path
            if file_path.is_file():
                self.send_response(200)
                if path.endswith(".html"):
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                elif path.endswith(".css"):
                    self.send_header("Content-Type", "text/css; charset=utf-8")
                elif path.endswith(".js"):
                    self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                self.end_headers()
                with open(file_path, "rb") as f:
                    self.wfile.write(f.read())
                return
            
        if path == "/api/select-folder":
            folder = select_folder()
            self.send_json(200, {"folder": folder})
            return

        if path == "/api/tags/presets":
            self.send_json(200, {"tags": get_tag_dictionary()})
            return

        if path == "/api/favorites":
            query = urllib.parse.parse_qs(parsed.query)
            search = query.get("search", [None])[0]
            tag = query.get("tag", [None])[0]
            fav_type = query.get("fav_type", [None])[0]
            favs = list_favorites(search=search, tag=tag, fav_type=fav_type)
            self.send_json(200, {
                "favorites": favs,
                "count": get_favorite_count()
            })
            return

        if path == "/api/media":
            query = urllib.parse.parse_qs(parsed.query)
            media_path = query.get("path", [""])[0]
            if media_path and os.path.exists(media_path):
                ext = Path(media_path).suffix.lower()
                mime_map = {
                    ".gif": "image/gif",
                    ".webp": "image/webp",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".jxl": "image/jxl",
                    ".mp4": "video/mp4",
                    ".mov": "video/quicktime",
                    ".m4v": "video/mp4",
                    ".webm": "video/webm"
                }
                mime_type = mime_map.get(ext, "application/octet-stream")
                st = os.stat(media_path)
                file_size = st.st_size
                etag = f'"{int(st.st_mtime)}-{file_size}"'
                if self.headers.get("If-None-Match") == etag and not self.headers.get("Range"):
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    return
                range_header = self.headers.get("Range")
                if range_header and range_header.startswith("bytes="):
                    try:
                        byte_range = range_header.split("=")[1].split("-")
                        start_byte = int(byte_range[0]) if byte_range[0] else 0
                        end_byte = int(byte_range[1]) if len(byte_range) > 1 and byte_range[1] else file_size - 1
                        end_byte = min(end_byte, file_size - 1)
                        chunk_len = max(0, end_byte - start_byte + 1)
                        self.send_response(206)
                        self.send_header("Content-Type", mime_type)
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Content-Range", f"bytes {start_byte}-{end_byte}/{file_size}")
                        self.send_header("Content-Length", str(chunk_len))
                        self.end_headers()
                        with open(media_path, "rb") as f:
                            f.seek(start_byte)
                            remaining = chunk_len
                            while remaining > 0:
                                data = f.read(min(65536, remaining))
                                if not data:
                                    break
                                self.wfile.write(data)
                                remaining -= len(data)
                        return
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        return
                    except Exception:
                        pass
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", mime_type)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(file_size))
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    with open(media_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile, length=65536)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                return
            self.send_json(404, {"detail": "Media file not found"})
            return

        if path == "/api/extension/ping":
            now_ts = time.time()
            self.send_json(200, {
                "ok": True,
                "app": "SceneGIF",
                "version": "1.0",
                "pid": os.getpid(),
                "started_at": _SERVER_STARTED_AT,
                "ui_active": (now_ts - _LAST_UI_HEARTBEAT_TS) < 15.0,
                "ui_heartbeat_ts": _LAST_UI_HEARTBEAT_TS,
            })
            return

        if path == "/api/extension/status":
            from backend.url_downloader import get_download_progress
            with _EXT_PUSH_LOCK:
                items = [dict(it) for it in _EXT_PUSH_ITEMS[:15]]
            for it in items:
                if it.get("status") == "downloading":
                    prog = get_download_progress(it["push_id"])
                    it["percent"] = prog.get("percent", 10)
                    it["status_text"] = prog.get("status_text", "正在下载...")
            self.send_json(200, {"ok": True, "items": items})
            return

        if path == "/api/extension/inbox":
            _touch_ui_heartbeat()
            from backend.url_downloader import get_download_progress
            with _EXT_PUSH_LOCK:
                pending = [
                    dict(it) for it in _EXT_PUSH_ITEMS
                    if it.get("mode") != "download_only"
                    and not it.get("consumed")
                    and it.get("status") in ("ready", "failed")
                ]
                downloading_items = [
                    dict(it) for it in _EXT_PUSH_ITEMS
                    if it.get("mode") != "download_only" and it.get("status") == "downloading"
                ]
                dl_only_active = sum(
                    1 for it in _EXT_PUSH_ITEMS
                    if it.get("mode") == "download_only" and it.get("status") == "downloading"
                )
                dl_only_seq = _EXT_DOWNLOAD_ONLY_SEQ
            for it in downloading_items:
                prog = get_download_progress(it["push_id"])
                it["percent"] = prog.get("percent", 12)
                it["status_text"] = prog.get("status_text", "正在下载视频...")
            self.send_json(200, {
                "ok": True,
                "items": pending,
                "downloading": len(downloading_items),
                "downloading_items": downloading_items,
                "download_only_active": dl_only_active,
                "download_only_seq": dl_only_seq,
            })
            return

        if path == "/api/extension/settings":
            from backend.url_downloader import get_standalone_downloads_dir, get_custom_downloads_dir
            dl_dir = str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))
            self.send_json(200, {
                "ok": True,
                "download_dir": dl_dir,
                "custom_download_dir": get_custom_downloads_dir(),
            })
            return

        if path == "/api/downloads/thumb":
            query = urllib.parse.parse_qs(parsed.query)
            raw_path = query.get("path", [""])[0]
            vid_path = Path(raw_path) if raw_path else None
            if not vid_path or not vid_path.is_file():
                self.send_json(404, {"detail": "Video not found"})
                return
            try:
                import hashlib
                from backend.utils import get_ffmpeg_path
                st = vid_path.stat()
                cache_key = hashlib.md5(f"{vid_path}:{st.st_mtime_ns}:{st.st_size}".encode("utf-8", errors="ignore")).hexdigest()
                thumb_dir = UPLOADS_DIR.parent / "cache" / "dl_thumbs"
                thumb_dir.mkdir(parents=True, exist_ok=True)
                thumb_path = thumb_dir / f"{cache_key}.jpg"
                if not thumb_path.is_file() or thumb_path.stat().st_size < 256:
                    ffmpeg = get_ffmpeg_path()
                    tmp_thumb = thumb_dir / f"{cache_key}.tmp.jpg"
                    for ss_arg in ("0.35", "0"):
                        cmd = [
                            ffmpeg, "-y", "-ss", ss_arg, "-i", str(vid_path),
                            "-frames:v", "1", "-vf", "scale=360:-2:flags=lanczos",
                            "-q:v", "4", str(tmp_thumb)
                        ]
                        subprocess.run(
                            cmd,
                            capture_output=True,
                            timeout=8,
                            **get_subprocess_kwargs()
                        )
                        if tmp_thumb.is_file() and tmp_thumb.stat().st_size >= 256:
                            try:
                                os.replace(str(tmp_thumb), str(thumb_path))
                            except Exception:
                                shutil.copy2(str(tmp_thumb), str(thumb_path))
                            break
                    if tmp_thumb.is_file():
                        try:
                            tmp_thumb.unlink()
                        except Exception:
                            pass
                if thumb_path.is_file():
                    data = thumb_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "public, max-age=604800")
                    self.end_headers()
                    self.wfile.write(data)
                    return
            except Exception as e:
                logger.warning(f"Download thumbnail generation failed for {raw_path}: {e}")
            self.send_json(404, {"detail": "Thumbnail unavailable"})
            return

        if path == "/api/downloads/list":
            _touch_ui_heartbeat()
            from backend.url_downloader import get_standalone_downloads_dir, get_download_progress
            from backend.job_manager import list_completed_jobs
            dl_dir_path = Path(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))
            dl_dir_str = str(dl_dir_path)
            video_exts = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
            img_exts = {".jpg", ".jpeg", ".png", ".webp"}

            def _norm_stem(name: str) -> str:
                s = Path(name or "").stem.strip().lower()
                s = s.rstrip("._… ")
                return s

            # Index completed jobs by normalized stem for instant 2-way linkage
            jobs = list_completed_jobs()
            job_by_norm = {}
            job_list_norm = []
            for j in jobs:
                ns = _norm_stem(j.get("video_filename", ""))
                if not ns:
                    continue
                if ns not in job_by_norm:
                    job_by_norm[ns] = j
                job_list_norm.append((ns, j))

            def _find_matched_job(fname: str):
                ns = _norm_stem(fname)
                if not ns:
                    return None
                if ns in job_by_norm:
                    return job_by_norm[ns]
                if len(ns) >= 8:
                    for jns, j in job_list_norm:
                        if len(jns) >= 8 and (ns.startswith(jns[:12]) or jns.startswith(ns[:12])):
                            return j
                return None

            items = []
            # 1. Active in-memory download_only items
            with _EXT_PUSH_LOCK:
                active_dls = [
                    dict(it) for it in _EXT_PUSH_ITEMS
                    if it.get("status") == "downloading"
                ]
            for ad in active_dls:
                prog = get_download_progress(ad["push_id"])
                items.append({
                    "id": ad["push_id"],
                    "kind": ad.get("media_kind") or "video",
                    "status": "downloading",
                    "filename": ad.get("filename") or ad.get("title") or "正在下载...",
                    "title": ad.get("title") or ad.get("filename") or "正在下载...",
                    "file_path": "",
                    "cover_path": "",
                    "file_size": 0,
                    "duration": 0,
                    "mtime": ad.get("created_ts") or time.time(),
                    "created_at": ad.get("created_at") or time.strftime("%m-%d %H:%M"),
                    "percent": prog.get("percent", 15),
                    "status_text": prog.get("status_text", "正在下载无水印原片..."),
                    "source_url": ad.get("page_url") or "",
                    "platform": "douyin" if "douyin" in (ad.get("page_url") or "").lower() else ("xhs" if "xiaohongshu" in (ad.get("page_url") or "").lower() else "web"),
                    "analyzed": False,
                    "job_id": "",
                    "scene_count": 0,
                    "social_metrics": {},
                })

            # 2. Local downloaded videos & image folders on disk
            disk_entries = []
            if dl_dir_path.exists() and dl_dir_path.is_dir():
                try:
                    for entry in dl_dir_path.iterdir():
                        if entry.name.startswith("."):
                            continue
                        if entry.is_file() and entry.suffix.lower() in video_exts:
                            st = entry.stat()
                            disk_entries.append(("video", entry, st.st_mtime, st.st_size))
                        elif entry.is_dir():
                            imgs = sorted(
                                [p for p in entry.iterdir() if p.is_file() and p.suffix.lower() in img_exts],
                                key=lambda p: p.name,
                            )
                            if imgs:
                                st = entry.stat()
                                total_sz = sum(p.stat().st_size for p in imgs[:30])
                                disk_entries.append(("images", entry, st.st_mtime, total_sz, imgs))
                except Exception as e:
                    logger.warning(f"Scan downloads dir failed: {e}")

            def _resolve_true_dl_mtime(file_mtime: float, sm: dict) -> float:
                rec_str = str((sm or {}).get("recorded_at") or "").strip()
                if rec_str:
                    try:
                        from datetime import datetime as _dt
                        norm_s = rec_str.replace("/", "-").replace(" ", "T")
                        rec_ts = _dt.fromisoformat(norm_s).timestamp()
                        # If file mtime drifted >2 min AFTER original recorded download time
                        # (e.g. from Windows copy/cloud sync/older metadata rewrite), trust recorded_at.
                        if rec_ts > 0 and (file_mtime - rec_ts) > 120:
                            return rec_ts
                    except Exception:
                        pass
                return float(file_mtime or 0)

            disk_entries.sort(key=lambda x: x[2], reverse=True)
            disk_items = []
            for rec in disk_entries[:500]:
                kind = rec[0]
                entry = rec[1]
                mtime = rec[2]
                size_bytes = rec[3]
                if kind == "video":
                    matched = _find_matched_job(entry.name)
                    job_id = ""
                    scene_count = 0
                    cover_path = ""
                    duration = 0.0
                    embedded_sm = read_video_social_metrics(entry)
                    social_metrics = dict(embedded_sm)
                    if matched:
                        job_id = matched.get("job_id") or ""
                        scene_count = int(matched.get("scene_count") or 0)
                        try:
                            full = get_job(job_id) if job_id else None
                            if full:
                                scenes = full.get("scenes") or []
                                if scenes:
                                    fp = scenes[0].get("frame_path") or ""
                                    if fp and os.path.isfile(fp):
                                        cover_path = fp
                                    duration = round(sum(float(s.get("duration") or 0) for s in scenes), 1)
                                sm = full.get("social_metrics")
                                if isinstance(sm, dict):
                                    for mk, mv in sm.items():
                                        if mv and str(mv).strip():
                                            social_metrics[mk] = mv
                        except Exception:
                            pass
                    eff_mtime = _resolve_true_dl_mtime(mtime, social_metrics)
                    disk_items.append({
                        "id": f"file_{abs(hash(str(entry))) & 0xffffffff:08x}",
                        "kind": "video",
                        "status": "analyzed" if job_id else "pending",
                        "filename": entry.name,
                        "title": entry.stem,
                        "file_path": str(entry),
                        "cover_path": cover_path,
                        "file_size": size_bytes,
                        "duration": duration,
                        "mtime": eff_mtime,
                        "created_at": time.strftime("%m-%d %H:%M", time.localtime(eff_mtime)),
                        "source_url": social_metrics.get("source_url", ""),
                        "author": social_metrics.get("author", ""),
                        "platform": social_metrics.get("platform") or "local",
                        "analyzed": bool(job_id),
                        "job_id": job_id,
                        "scene_count": scene_count,
                        "social_metrics": social_metrics,
                    })
                else:
                    imgs = rec[4]
                    embedded_sm = read_video_social_metrics(entry)
                    eff_mtime = _resolve_true_dl_mtime(mtime, embedded_sm)
                    disk_items.append({
                        "id": f"imgdir_{abs(hash(str(entry))) & 0xffffffff:08x}",
                        "kind": "images",
                        "status": "images",
                        "filename": entry.name,
                        "title": entry.name,
                        "file_path": str(entry),
                        "cover_path": str(imgs[0]),
                        "image_paths": [str(p) for p in imgs[:12]],
                        "image_count": len(imgs),
                        "file_size": size_bytes,
                        "duration": 0,
                        "mtime": eff_mtime,
                        "created_at": time.strftime("%m-%d %H:%M", time.localtime(eff_mtime)),
                        "source_url": embedded_sm.get("source_url", ""),
                        "author": embedded_sm.get("author", ""),
                        "platform": embedded_sm.get("platform") or "local",
                        "analyzed": False,
                        "job_id": "",
                        "scene_count": 0,
                        "social_metrics": embedded_sm,
                    })
            disk_items.sort(key=lambda x: float(x.get("mtime") or 0), reverse=True)
            items.extend(disk_items)

            counts = {
                "total": len(items),
                "downloading": sum(1 for x in items if x["status"] == "downloading"),
                "pending": sum(1 for x in items if x["status"] == "pending"),
                "analyzed": sum(1 for x in items if x["status"] == "analyzed"),
                "images": sum(1 for x in items if x["kind"] == "images"),
            }
            self.send_json(200, {
                "ok": True,
                "downloads_dir": dl_dir_str,
                "items": items,
                "counts": counts,
            })
            return

        if path == "/api/download-url/progress":
            query = urllib.parse.parse_qs(parsed.query)
            task_id = query.get("task_id", [""])[0]
            from backend.url_downloader import get_download_progress
            self.send_json(200, get_download_progress(task_id))
            return

        if path == "/api/pending-downloads":
            from backend.url_downloader import get_standalone_downloads_dir
            from backend.job_manager import list_completed_jobs
            from backend.job_store import compute_file_fingerprint

            video_exts = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
            internal_dl_dir = UPLOADS_DIR.parent / "downloads"
            standalone_dl_dir = Path(get_standalone_downloads_dir(internal_dl_dir))

            def _norm_pending_stem(name: str) -> str:
                return Path(name or "").stem.strip().lower().rstrip("._… ")

            # Build lookup sets for already-analyzed jobs so stale uploads never resurface as pending
            completed_jobs = list_completed_jobs()
            completed_fps = {str(j.get("video_fingerprint") or "") for j in completed_jobs if j.get("video_fingerprint")}
            completed_stems = {_norm_pending_stem(j.get("video_filename") or "") for j in completed_jobs if j.get("video_filename")}
            completed_stems.discard("")

            # Index named videos from BOTH standalone downloads folder and internal data/downloads folder
            dl_by_size = {}
            standalone_paths_norm = set()
            for scan_dir in (standalone_dl_dir, internal_dl_dir):
                if not scan_dir.exists() or not scan_dir.is_dir():
                    continue
                try:
                    for df in scan_dir.iterdir():
                        if df.is_file() and df.suffix.lower() in video_exts and not df.name.startswith("."):
                            try:
                                st_df = df.stat()
                                if scan_dir == standalone_dl_dir:
                                    standalone_paths_norm.add(str(df.resolve()).lower())
                                # Prefer standalone dir match when same size exists
                                if st_df.st_size not in dl_by_size or scan_dir == standalone_dl_dir:
                                    dl_by_size[st_df.st_size] = (df, st_df.st_mtime)
                            except Exception:
                                pass
                except Exception:
                    pass

            items = []
            if UPLOADS_DIR.exists():
                upload_files = []
                for uf in UPLOADS_DIR.iterdir():
                    if uf.is_file() and uf.suffix.lower() in video_exts and not uf.name.startswith("."):
                        try:
                            upload_files.append((uf, uf.stat()))
                        except Exception:
                            pass
                # Strictly newest -> oldest by true file mtime
                upload_files.sort(key=lambda pair: pair[1].st_mtime, reverse=True)

                for uf, st_uf in upload_files:
                    try:
                        sz = st_uf.st_size
                        matched_pair = dl_by_size.get(sz)
                        matched_dl = matched_pair[0] if matched_pair else None
                        matched_mtime = matched_pair[1] if matched_pair else None

                        # Check if this uploaded temp file already corresponds to a completed job -> prune silently
                        fp = compute_file_fingerprint(str(uf))
                        display_name = matched_dl.name if matched_dl else uf.name
                        if (fp and fp in completed_fps) or (_norm_pending_stem(display_name) in completed_stems):
                            try:
                                uf.unlink(missing_ok=True)
                            except Exception:
                                pass
                            continue

                        # If this file is ALREADY visible in standalone downloads_dir (/api/downloads/list),
                        # avoid creating a duplicate staged card on startup.
                        if matched_dl and str(matched_dl.resolve()).lower() in standalone_paths_norm:
                            continue

                        # Use real file download/modification time (never current software-open time!)
                        real_mtime = float(matched_mtime if matched_mtime is not None else st_uf.st_mtime)
                        emb_sm = read_video_social_metrics(matched_dl if matched_dl else uf)
                        items.append({
                            "video_id": uf.stem,
                            "filename": display_name,
                            "file_size": sz,
                            "save_path": str(uf),
                            "playable_path": str(matched_dl) if matched_dl else str(uf),
                            "downloads_dir": str(matched_dl.parent) if matched_dl else str(UPLOADS_DIR),
                            "mtime": real_mtime,
                            "created_at": time.strftime("%m-%d %H:%M", time.localtime(real_mtime)),
                            "social_metrics": emb_sm,
                            "platform": emb_sm.get("platform") or "local",
                            "source_url": emb_sm.get("source_url") or "",
                        })
                    except Exception:
                        pass
            items.sort(key=lambda x: float(x.get("mtime") or 0), reverse=True)
            self.send_json(200, {"items": items})
            return

        if path == "/api/storage/summary":
            self.send_json(200, get_storage_summary())
            return

        if path == "/api/system-theme":
            from backend.utils import detect_system_dark_mode
            is_dark = detect_system_dark_mode()
            self.send_json(200, {"ok": True, "is_dark": is_dark, "theme": "dark" if is_dark else "light"})
            return

        if path == "/api/preferences":
            with _PREFS_LOCK:
                prefs = {}
                try:
                    if PREFERENCES_FILE.is_file():
                        loaded = json.loads(PREFERENCES_FILE.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            prefs = loaded
                except Exception:
                    prefs = {}
            self.send_json(200, {"ok": True, "preferences": prefs})
            return

        if path == "/api/update/info":
            from backend.updater import get_update_status
            self.send_json(200, get_update_status())
            return

        if path == "/api/update/check":
            from backend.updater import check_for_updates
            qs = urllib.parse.parse_qs(parsed.query)
            source = (qs.get("source", ["auto"])[0] or "auto").strip()
            self.send_json(200, check_for_updates(source=source))
            return

        if path == "/api/models/status":
            from backend.model_manager import get_models_status
            from backend.local_qwen35_gpu import get_active_vision_model_label
            payload = get_models_status()
            payload["active_vision_model"] = get_active_vision_model_label()
            self.send_json(200, payload)
            return

        if path == "/api/mcp/status":
            from backend.mcp_server import get_mcp_status
            self.send_json(200, get_mcp_status())
            return

        if path == "/api/mcp/products":
            from backend.mcp_server import list_product_profiles
            qs = urllib.parse.parse_qs(parsed.query)
            q = (qs.get("q", [""])[0] or "").strip()
            cat = (qs.get("category", [""])[0] or "").strip()
            self.send_json(200, {"ok": True, **list_product_profiles(query=q, category=cat)})
            return

        if path == "/api/mcp/scripts":
            from backend.mcp_server import list_saved_scripts
            qs = urllib.parse.parse_qs(parsed.query)
            q = (qs.get("q", [""])[0] or "").strip()
            prod = (qs.get("product", [""])[0] or "").strip()
            self.send_json(200, {"ok": True, **list_saved_scripts(product_name=prod, query=q, limit=300)})
            return

        if path == "/api/jobs/history":
            from backend.job_manager import list_completed_jobs
            history_jobs = list_completed_jobs()
            self.send_json(200, {"jobs": history_jobs, "count": len(history_jobs)})
            return

        if path.startswith("/api/jobs/"):
            parts = path.rstrip("/").split("/")
            job_id = parts[3] if len(parts) > 3 else None
            if not job_id:
                self.send_json(404, {"detail": "Job not found"})
                return
            job = get_job(job_id)

            if len(parts) == 5 and parts[4] == "workbench":
                if not job:
                    self.send_json(404, {"detail": "Job not found"})
                    return
                # Automatically backfill AI visual & script tags if scenes have not been tagged yet
                scenes = job.get("scenes", [])
                if scenes and not any(s.get("tags") for s in scenes):
                    try:
                        if tag_scenes_batch(scenes, force=False) > 0:
                            save_job_to_disk(job_id, job_data=job)
                    except Exception:
                        pass
                video_filename = (
                    job.get("video_filename")
                    or (job.get("params", {}).get("videos", [{}])[0].get("video_filename") if job.get("params", {}).get("videos") else None)
                    or job.get("params", {}).get("video_filename")
                    or (Path(job.get("video_path")).name if job.get("video_path") else "视频分镜")
                )
                video_path_resolved = _resolve_job_video_path(job, video_filename)
                wb_metrics = dict(job.get("social_metrics") or {})
                candidate_meta_paths = []
                if video_path_resolved:
                    candidate_meta_paths.append(video_path_resolved)
                try:
                    from backend.url_downloader import get_standalone_downloads_dir
                    dl_cand = get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads") / video_filename
                    if dl_cand.is_file() and str(dl_cand) not in candidate_meta_paths:
                        candidate_meta_paths.append(str(dl_cand))
                except Exception:
                    pass
                for mp in candidate_meta_paths:
                    emb = read_video_social_metrics(mp)
                    if emb:
                        for mk, mv in emb.items():
                            if mv and not wb_metrics.get(mk):
                                wb_metrics[mk] = mv

                # Fallback snapshot timestamp: recorded_at -> video file mtime -> job created_at
                recorded_at = str(wb_metrics.get("recorded_at") or "").strip()
                if not recorded_at:
                    from backend.video_meta import format_recorded_at_ts
                    for mp in candidate_meta_paths:
                        try:
                            if mp and os.path.isfile(mp):
                                recorded_at = format_recorded_at_ts(os.path.getmtime(mp))
                                if recorded_at:
                                    break
                        except Exception:
                            pass
                if not recorded_at:
                    raw_created = str(job.get("created_at") or "").strip()
                    if len(raw_created) >= 16:
                        recorded_at = raw_created[:16].replace("T", " ")
                if recorded_at:
                    wb_metrics["recorded_at"] = recorded_at

                self.send_json(200, {
                    "job_id": job_id,
                    "video_filename": video_filename,
                    "video_path": video_path_resolved,
                    "output_dir": job.get("output_dir", ""),
                    "scenes": scenes,
                    "scene_count": len(scenes),
                    "social_metrics": wb_metrics,
                    "created_at": job.get("created_at") or "",
                    "status": job.get("status")
                })
                return
            
            if len(parts) == 4:
                if not job:
                    self.send_json(404, {"detail": "Job not found"})
                    return
                self.send_json(200, job)
                return
                
            if len(parts) == 5 and parts[4] == "report":
                report_path = job.get("report_url")
                output_dir = job.get("output_dir", "")
                actual_path = Path(output_dir) / "分镜报告.html"
                if actual_path.exists():
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    with open(actual_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile)
                    return
                self.send_json(404, {"detail": "Report not found"})
                return

            if len(parts) == 5 and parts[4] == "excel":
                output_dir = job.get("output_dir", "")
                actual_path = Path(output_dir) / "分镜报告.xlsx"
                if actual_path.exists():
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    self.send_header("Content-Disposition", f'attachment; filename="report.xlsx"')
                    self.end_headers()
                    with open(actual_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile)
                    return
                self.send_json(404, {"detail": "Excel not found"})
                return

            if len(parts) == 5 and parts[4] == "webp":
                output_dir = job.get("output_dir", "")
                actual_path = Path(output_dir) / "分镜拼图.webp"
                if actual_path.exists():
                    self.send_response(200)
                    self.send_header("Content-Type", "image/webp")
                    self.end_headers()
                    with open(actual_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile)
                    return
                self.send_json(404, {"detail": "WebP not found"})
                return

            if len(parts) == 5 and parts[4] == "grid":
                output_dir = job.get("output_dir", "")
                actual_path = Path(output_dir) / get_report_filename(job.get("video_filename", "video.mp4"), "动态九宫格.html")
                if actual_path.exists():
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    with open(actual_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile)
                    return
                self.send_json(404, {"detail": "Grid not found"})
                return

            if len(parts) == 6 and parts[4] == "gifs":
                gif_filename = urllib.parse.unquote(parts[5])
                gif_path = Path(job.get("output_dir", "")) / gif_filename
                if gif_path.exists():
                    self.send_response(200)
                    ext = gif_path.suffix.lower()
                    if ext == ".jxl":
                        mime_type = "image/jxl"
                    elif ext == ".webp":
                        mime_type = "image/webp"
                    else:
                        mime_type = "image/gif"
                    self.send_header("Content-Type", mime_type)
                    self.end_headers()
                    with open(gif_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile)
                    return
                self.send_json(404, {"detail": "GIF not found"})
                return

        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        try:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/upload":
                query = urllib.parse.parse_qs(parsed.query)
                filename = query.get("filename", ["video.mp4"])[0]
                ext = Path(filename).suffix.lower()
                if ext not in [".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"]:
                    self.send_json(400, {"detail": "Unsupported format"})
                    return
                    
                video_id = str(uuid.uuid4())
                save_path = UPLOADS_DIR / f"{video_id}{ext}"
                
                length = int(self.headers.get("Content-Length", 0))
                if length == 0:
                    self.send_json(400, {"detail": "Empty file"})
                    return
                    
                with open(save_path, "wb") as f:
                    bytes_read = 0
                    while bytes_read < length:
                        chunk = self.rfile.read(min(8192, length - bytes_read))
                        if not chunk: break
                        f.write(chunk)
                        bytes_read += len(chunk)
                        
                self.send_json(200, {
                    "video_id": video_id,
                    "filename": filename,
                    "file_size": length,
                    "save_path": str(save_path),
                    "mtime": float(save_path.stat().st_mtime) if save_path.is_file() else time.time(),
                })
                return

            if path == "/api/pending-downloads/clear":
                if UPLOADS_DIR.exists():
                    for uf in UPLOADS_DIR.iterdir():
                        if uf.is_file():
                            try:
                                uf.unlink(missing_ok=True)
                            except Exception:
                                pass
                with _EXT_PUSH_LOCK:
                    for it in _EXT_PUSH_ITEMS:
                        it["consumed"] = True
                self.send_json(200, {"status": "ok"})
                return

            if path == "/api/pending-downloads/delete":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req = json.loads(body.decode("utf-8")) if body else {}
                except Exception:
                    req = {}
                raw_ids = []
                if req.get("video_id"):
                    raw_ids.append(str(req.get("video_id")).strip())
                if isinstance(req.get("video_ids"), list):
                    raw_ids.extend(str(x).strip() for x in req.get("video_ids") if x)
                deleted_count = 0
                valid_ids = set()
                uploads_root = UPLOADS_DIR.resolve()
                for vid in raw_ids:
                    if not vid or not re.fullmatch(r"[A-Za-z0-9_-]+", vid):
                        continue
                    valid_ids.add(vid)
                    if UPLOADS_DIR.exists():
                        candidates = list(UPLOADS_DIR.glob(f"{vid}.*"))
                        exact = UPLOADS_DIR / vid
                        if exact.is_file():
                            candidates.append(exact)
                        for uf in candidates:
                            try:
                                if uf.is_file() and uf.resolve().parent == uploads_root:
                                    uf.unlink(missing_ok=True)
                                    deleted_count += 1
                            except Exception:
                                pass
                if valid_ids:
                    with _EXT_PUSH_LOCK:
                        for it in _EXT_PUSH_ITEMS:
                            if it.get("video_id") in valid_ids:
                                it["consumed"] = True
                self.send_json(200, {"status": "ok", "deleted": deleted_count})
                return

            if path == "/api/update/apply":
                from backend.updater import apply_online_update
                source = "auto"
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if length > 0:
                        req_body = json.loads(self.rfile.read(length).decode("utf-8"))
                        if isinstance(req_body, dict) and req_body.get("source"):
                            source = str(req_body["source"]).strip()
                except Exception:
                    pass
                res = apply_online_update(source=source)
                self.send_json(200 if res.get("ok") else 400, res)
                return

            if path == "/api/update/import-zip":
                from backend.updater import apply_local_patch_bytes
                length = int(self.headers.get("Content-Length", 0))
                if length <= 0 or length > 50 * 1024 * 1024:
                    self.send_json(400, {"ok": False, "error": "补丁文件大小无效（需小于 50MB）"})
                    return
                raw_bytes = self.rfile.read(length)
                res = apply_local_patch_bytes(raw_bytes)
                self.send_json(200 if res.get("ok") else 400, res)
                return

            if path == "/api/update/restart":
                from backend.updater import trigger_app_restart
                self.send_json(200, {"ok": True, "message": "正在重启 SceneGIF..."})
                trigger_app_restart(delay_sec=0.6)
                return

            if path == "/api/update/open-extension-dir":
                from backend.updater import get_active_extension_dir
                from backend.utils import reveal_in_file_manager
                ext_dir = get_active_extension_dir()
                if not ext_dir.exists():
                    self.send_json(404, {"ok": False, "error": "未找到 browser_extension 目录"})
                    return
                reveal_in_file_manager(str(ext_dir))
                self.send_json(200, {"ok": True, "extension_dir": str(ext_dir)})
                return

            if path == "/api/models/download":
                from backend.model_manager import start_model_download
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length)) if length > 0 else {}
                res = start_model_download(str(req.get("model_id") or ""))
                self.send_json(200 if res.get("ok") else 400, res)
                return

            if path == "/api/models/download-all":
                from backend.model_manager import start_download_all_missing
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length)) if length > 0 else {}
                only_rec = bool(req.get("only_recommended", True))
                res = start_download_all_missing(only_recommended=only_rec)
                self.send_json(200, res)
                return

            if path == "/api/models/cancel":
                from backend.model_manager import cancel_model_download
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length)) if length > 0 else {}
                res = cancel_model_download(str(req.get("model_id") or ""))
                self.send_json(200, res)
                return

            if path == "/api/models/delete":
                from backend.model_manager import delete_model
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length)) if length > 0 else {}
                res = delete_model(str(req.get("model_id") or ""))
                self.send_json(200 if res.get("ok") else 400, res)
                return

            if path == "/api/models/clean-legacy":
                from backend.model_manager import clean_legacy_models
                self.send_json(200, clean_legacy_models())
                return

            if path == "/api/models/open-dir":
                from backend.model_manager import get_models_root
                root = get_models_root()
                open_folder(str(root))
                self.send_json(200, {"ok": True, "models_dir": str(root)})
                return

            if path == "/api/mcp/config":
                from backend.mcp_server import configure_mcp
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                try:
                    enabled = req.get("enabled") if "enabled" in req else None
                    port = req.get("port") if ("port" in req and req.get("port") not in ("", None)) else None
                    status = configure_mcp(enabled=enabled, port=port)
                    self.send_json(200, status)
                except Exception as mcp_err:
                    self.send_json(400, {"ok": False, "error": str(mcp_err)})
                return

            if path == "/api/mcp/products/save":
                from backend.mcp_server import save_product_profile
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                try:
                    res = save_product_profile(
                        name=str(req.get("name") or ""),
                        category=str(req.get("category") or ""),
                        aliases=str(req.get("aliases") or ""),
                        audience=str(req.get("audience") or ""),
                        points=str(req.get("points") or ""),
                        price=str(req.get("price") or ""),
                        forbidden=str(req.get("forbidden") or ""),
                        set_as_default=bool(req.get("set_as_default", False)),
                        original_name=str(req.get("original_name") or ""),
                    )
                    self.send_json(200, res)
                except Exception as p_err:
                    self.send_json(400, {"ok": False, "error": str(p_err)})
                return

            if path == "/api/mcp/products/delete":
                from backend.mcp_server import delete_product_profile
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                try:
                    res = delete_product_profile(str(req.get("name") or ""))
                    self.send_json(200, res)
                except Exception as p_err:
                    self.send_json(400, {"ok": False, "error": str(p_err)})
                return

            if path == "/api/mcp/products/set-default":
                from backend.mcp_server import _write_preferences
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                pname = str(req.get("name") or "").strip()
                if not pname:
                    self.send_json(400, {"ok": False, "error": "产品名称不能为空"})
                    return
                _write_preferences({"rewrite_last_product": pname})
                self.send_json(200, {"ok": True, "default_product": pname})
                return

            if path == "/api/mcp/scripts/update":
                from backend.mcp_server import update_saved_script
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                try:
                    res = update_saved_script(
                        script_id=str(req.get("script_id") or ""),
                        title=req.get("title"),
                        spoken_script=req.get("spoken_script"),
                        hook_strategy=req.get("hook_strategy"),
                        save_as_new=bool(req.get("save_as_new", False)),
                    )
                    self.send_json(200, res)
                except Exception as upd_err:
                    self.send_json(400, {"ok": False, "error": str(upd_err)})
                return

            if path == "/api/mcp/scripts/export":
                from backend.mcp_server import (
                    export_ai_script_to_excel,
                    export_ai_script_to_txt,
                    get_saved_script_by_id,
                )
                from backend.utils import reveal_in_file_manager
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                sid = str(req.get("script_id") or "").strip()
                fmt = str(req.get("format") or "excel").strip().lower()
                target = get_saved_script_by_id(sid)
                if not target:
                    self.send_json(404, {"ok": False, "error": "未找到对应的 AI 脚本记录"})
                    return
                out_path = export_ai_script_to_txt(target) if fmt == "txt" else export_ai_script_to_excel(target)
                reveal_in_file_manager(str(out_path))
                self.send_json(200, {"ok": True, "path": str(out_path), "filename": out_path.name})
                return

            if path == "/api/mcp/scripts/delete":
                from backend.mcp_server import delete_saved_script
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                try:
                    self.send_json(200, delete_saved_script(str(req.get("script_id") or "")))
                except Exception as s_err:
                    self.send_json(400, {"ok": False, "error": str(s_err)})
                return

            if path == "/api/mcp/scripts/open-dir":
                from backend.mcp_server import AI_SCRIPTS_EXPORT_DIR
                from backend.utils import open_in_file_manager
                AI_SCRIPTS_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
                open_in_file_manager(str(AI_SCRIPTS_EXPORT_DIR))
                self.send_json(200, {"ok": True, "dir": str(AI_SCRIPTS_EXPORT_DIR)})
                return

            if path == "/api/script/rewrite":
                from backend.script_rewriter import rewrite_full_script
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                try:
                    product = req.get("product") or {
                        "name": str(req.get("product_name") or ""),
                        "points": str(req.get("selling_points") or ""),
                    }
                    res = rewrite_full_script(
                        original_text=str(req.get("original_text") or ""),
                        product=product,
                        style=str(req.get("style") or "light"),
                        base_url=str(req.get("base_url") or ""),
                        api_key=str(req.get("api_key") or ""),
                        model=str(req.get("model") or ""),
                    )
                    self.send_json(200, res)
                except Exception as rw_err:
                    self.send_json(400, {"ok": False, "error": str(rw_err)})
                return

            if path == "/api/script/export-excel":
                from backend.script_rewriter import export_rewrite_comparison_excel
                from backend.url_downloader import get_standalone_downloads_dir
                from backend.utils import reveal_in_file_manager
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                orig_t = str(req.get("original_text") or "").strip()
                new_t = str(req.get("rewritten_text") or "").strip()
                if not new_t:
                    self.send_json(400, {"ok": False, "error": "没有可导出的仿写文案"})
                    return
                out_dir = get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads")
                excel_path = export_rewrite_comparison_excel(
                    video_name=str(req.get("video_name") or ""),
                    product=req.get("product") or {"name": str(req.get("product_name") or "")},
                    original_text=orig_t,
                    rewritten_text=new_t,
                    out_dir=out_dir,
                )
                reveal_in_file_manager(str(excel_path))
                self.send_json(200, {"ok": True, "path": str(excel_path), "filename": excel_path.name})
                return

            if path == "/api/preferences":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req = json.loads(body.decode("utf-8")) if body else {}
                except Exception:
                    req = {}
                if not isinstance(req, dict):
                    self.send_json(400, {"ok": False, "detail": "Invalid preferences payload"})
                    return
                with _PREFS_LOCK:
                    current = {}
                    try:
                        if PREFERENCES_FILE.is_file():
                            loaded = json.loads(PREFERENCES_FILE.read_text(encoding="utf-8"))
                            if isinstance(loaded, dict):
                                current = loaded
                    except Exception:
                        current = {}
                    current.update(req)
                    PREFERENCES_FILE.parent.mkdir(parents=True, exist_ok=True)
                    tmp_file = PREFERENCES_FILE.with_suffix(".json.tmp")
                    tmp_file.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
                    tmp_file.replace(PREFERENCES_FILE)
                self.send_json(200, {"ok": True, "preferences": current})
                return

            if path == "/api/extension/push":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                page_url = (req.get("page_url") or req.get("url") or "").strip()
                media_url = (req.get("media_url") or "").strip()
                title = (req.get("title") or "").strip()
                referer = (req.get("referer") or page_url).strip()
                auto_process = bool(req.get("auto_process", True))
                social_metrics = normalize_social_metrics(req.get("social_metrics"), fallback_url=page_url)
                if not page_url and not media_url:
                    self.send_json(400, {"ok": False, "detail": "未提供视频链接"})
                    return
                push_id = "ext_" + uuid.uuid4().hex[:10]
                entry = {
                    "push_id": push_id,
                    "status": "downloading",
                    "consumed": False,
                    "title": title or "网页视频",
                    "page_url": page_url,
                    "media_url": media_url,
                    "auto_process": auto_process,
                    "video_id": "",
                    "filename": "",
                    "file_size": 0,
                    "playable_path": "",
                    "downloads_dir": "",
                    "social_metrics": social_metrics,
                    "error": "",
                    "created_ts": time.time(),
                    "created_at": time.strftime("%m-%d %H:%M"),
                }
                with _EXT_PUSH_LOCK:
                    _EXT_PUSH_ITEMS.insert(0, entry)
                    del _EXT_PUSH_ITEMS[30:]
                    _bump_download_only_seq()
                _start_extension_push_worker(push_id, page_url, media_url, title, referer, auto_process, social_metrics=social_metrics)
                self.send_json(200, {"ok": True, "push_id": push_id, "status": "downloading"})
                return

            if path == "/api/extension/download-only":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                page_url = (req.get("page_url") or req.get("url") or "").strip()
                media_url = (req.get("media_url") or "").strip()
                image_urls = req.get("image_urls") if isinstance(req.get("image_urls"), list) else []
                title = (req.get("title") or "").strip()
                referer = (req.get("referer") or page_url).strip()
                social_metrics = normalize_social_metrics(req.get("social_metrics"), fallback_url=page_url)
                if not page_url and not media_url and not image_urls:
                    self.send_json(400, {"ok": False, "detail": "未提供可下载的视频或图片链接"})
                    return
                from backend.url_downloader import get_standalone_downloads_dir
                dl_dir = str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))
                push_id = "dl_" + uuid.uuid4().hex[:10]
                entry = {
                    "push_id": push_id,
                    "mode": "download_only",
                    "status": "downloading",
                    "consumed": True,
                    "media_kind": "images" if (image_urls and not media_url) else "video",
                    "item_count": len(image_urls) if (image_urls and not media_url) else 1,
                    "title": title or "下载素材",
                    "page_url": page_url,
                    "media_url": media_url,
                    "auto_process": False,
                    "video_id": "",
                    "filename": "",
                    "file_size": 0,
                    "saved_path": "",
                    "downloads_dir": dl_dir,
                    "social_metrics": social_metrics,
                    "error": "",
                    "created_ts": time.time(),
                    "created_at": time.strftime("%m-%d %H:%M"),
                }
                with _EXT_PUSH_LOCK:
                    _EXT_PUSH_ITEMS.insert(0, entry)
                    del _EXT_PUSH_ITEMS[30:]
                    _bump_download_only_seq()
                _start_extension_download_only_worker(push_id, page_url, media_url, image_urls, title, referer, social_metrics=social_metrics)
                self.send_json(200, {"ok": True, "push_id": push_id, "status": "downloading", "downloads_dir": dl_dir})
                return

            if path == "/api/extension/open-downloads":
                from backend.url_downloader import get_standalone_downloads_dir
                dl_dir = str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))
                open_folder(dl_dir)
                self.send_json(200, {"ok": True, "downloads_dir": dl_dir})
                return

            if path == "/api/extension/download-dir":
                from backend.url_downloader import (
                    get_standalone_downloads_dir,
                    get_custom_downloads_dir,
                    set_custom_downloads_dir,
                )
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                action = str(req.get("action") or "").strip().lower()
                if action == "pick":
                    chosen = select_folder(title="选择插件默认下载文件夹")
                    if not chosen:
                        self.send_json(200, {
                            "ok": True,
                            "cancelled": True,
                            "download_dir": str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads")),
                            "custom_download_dir": get_custom_downloads_dir(),
                        })
                        return
                    try:
                        saved = set_custom_downloads_dir(chosen)
                        self.send_json(200, {
                            "ok": True,
                            "cancelled": False,
                            "download_dir": saved,
                            "custom_download_dir": saved,
                        })
                    except Exception as e:
                        self.send_json(400, {"ok": False, "detail": f"无法设置该目录: {e}"})
                    return
                elif action == "reset":
                    set_custom_downloads_dir("")
                    eff = str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))
                    self.send_json(200, {"ok": True, "download_dir": eff, "custom_download_dir": ""})
                    return
                else:
                    raw_dir = str(req.get("download_dir") or "").strip()
                    try:
                        saved = set_custom_downloads_dir(raw_dir)
                        eff = saved or str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))
                        self.send_json(200, {"ok": True, "download_dir": eff, "custom_download_dir": saved})
                    except Exception as e:
                        self.send_json(400, {"ok": False, "detail": f"目录无效或无写入权限: {e}"})
                    return

            if path == "/api/extension/ack":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                ids = set(req.get("push_ids") or [])
                with _EXT_PUSH_LOCK:
                    for it in _EXT_PUSH_ITEMS:
                        if it["push_id"] in ids:
                            it["consumed"] = True
                self.send_json(200, {"ok": True})
                return

            if path == "/api/extension/clear-history":
                with _EXT_PUSH_LOCK:
                    _EXT_PUSH_ITEMS[:] = [
                        it for it in _EXT_PUSH_ITEMS
                        if it.get("status") == "downloading"
                    ]
                self.send_json(200, {"ok": True})
                return

            if path == "/api/downloads/send-to-queue":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                raw_paths = req.get("file_paths") or []
                if isinstance(raw_paths, str):
                    raw_paths = [raw_paths]
                queued = []
                for fp in raw_paths:
                    p = Path(str(fp or "").strip())
                    if not p.is_file():
                        continue
                    video_id = uuid.uuid4().hex[:12]
                    safe_ext = p.suffix.lower() or ".mp4"
                    dst = UPLOADS_DIR / f"{video_id}{safe_ext}"
                    try:
                        os.link(str(p), str(dst))
                    except Exception:
                        shutil.copy2(str(p), str(dst))
                    queued.append({
                        "video_id": video_id,
                        "filename": p.name,
                        "file_size": p.stat().st_size,
                        "playable_path": str(p),
                        "downloads_dir": str(p.parent),
                    })
                self.send_json(200, {"ok": True, "queued": queued})
                return

            if path == "/api/downloads/delete":
                from backend.url_downloader import get_standalone_downloads_dir
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                raw_paths = req.get("file_paths") or []
                if isinstance(raw_paths, str):
                    raw_paths = [raw_paths]
                raw_vids = req.get("video_ids") or []
                if isinstance(raw_vids, str):
                    raw_vids = [raw_vids]

                standalone_dir = Path(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads")).resolve()
                internal_dl_dir = (UPLOADS_DIR.parent / "downloads").resolve()
                uploads_dir = UPLOADS_DIR.resolve()
                allowed_roots = [standalone_dir, internal_dl_dir, uploads_dir]

                def _is_under_root(candidate: Path, root: Path) -> bool:
                    try:
                        return candidate != root and candidate.is_relative_to(root)
                    except Exception:
                        return False

                deleted = 0
                errors = []
                seen_resolved = set()
                for fp in raw_paths:
                    raw_s = str(fp or "").strip()
                    if not raw_s:
                        continue
                    try:
                        p = Path(raw_s).resolve()
                    except Exception:
                        continue
                    p_key = str(p)
                    if p_key in seen_resolved:
                        continue
                    seen_resolved.add(p_key)

                    if not any(_is_under_root(p, r) for r in allowed_roots):
                        errors.append(f"禁止删除目录外路径: {raw_s}")
                        continue
                    if not p.exists():
                        continue
                    try:
                        if p.is_file() or p.is_symlink():
                            p.unlink()
                            deleted += 1
                        elif p.is_dir() and p.parent == standalone_dir:
                            shutil.rmtree(p)
                            deleted += 1
                    except Exception as ex:
                        logger.warning(f"Failed to delete pending media {p}: {ex}")
                        errors.append(str(ex))

                for vid in raw_vids:
                    v = str(vid or "").strip()
                    if not v or "/" in v or "\\" in v or ".." in v:
                        continue
                    for cand in uploads_dir.glob(f"{v}.*"):
                        try:
                            rc = cand.resolve()
                            rc_key = str(rc)
                            if rc_key not in seen_resolved and _is_under_root(rc, uploads_dir) and rc.is_file():
                                seen_resolved.add(rc_key)
                                rc.unlink()
                                deleted += 1
                        except Exception as ex:
                            logger.warning(f"Failed to delete staged upload {cand}: {ex}")

                self.send_json(200, {"ok": True, "deleted": deleted, "errors": errors})
                return

            if path == "/api/download-url":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                raw_url = (req.get("url") or "").strip()
                task_id = (req.get("task_id") or "").strip()
                if not raw_url:
                    self.send_json(400, {"detail": "请输入视频分享链接"})
                    return
                try:
                    from backend.url_downloader import download_video_from_url
                    result = download_video_from_url(raw_url, UPLOADS_DIR, task_id=task_id)
                    try:
                        p_ref = Path(result.get("playable_path") or result.get("save_path") or "")
                        if p_ref.is_file():
                            result["mtime"] = float(p_ref.stat().st_mtime)
                    except Exception:
                        pass
                    self.send_json(200, result)
                except ValueError as ve:
                    self.send_json(400, {"detail": str(ve)})
                except Exception as ex:
                    logger.error(f"URL download error: {ex}")
                    self.send_json(500, {"detail": f"链接解析或下载失败: {ex}"})
                return

            if path == "/api/process":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                
                videos = req.get("videos")
                if not videos:
                    videos = [{"video_id": req.get("video_id"), "video_filename": req.get("video_filename")}]
                
                valid_videos = []
                for v in videos:
                    video_id = v.get("video_id")
                    video_path = None
                    for ext in [".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"]:
                        candidate = UPLOADS_DIR / f"{video_id}{ext}"
                        if candidate.exists():
                            video_path = str(candidate)
                            break
                    if video_path:
                        valid_videos.append({
                            "video_id": video_id,
                            "video_path": video_path,
                            "video_filename": v.get("video_filename") or candidate.name
                        })
                        
                if not valid_videos:
                    self.send_json(404, {"detail": "Video not found"})
                    return
                    
                if not check_ffmpeg():
                    self.send_json(500, {"detail": "FFmpeg not found"})
                    return

                req["videos"] = valid_videos
                req["video_filename"] = valid_videos[0]["video_filename"]
                # Pass the first video_id/path to create_job just for compatibility, the rest are in req["videos"]
                job_id = create_job(valid_videos[0]["video_id"], valid_videos[0]["video_path"], req)
                start_job_thread(job_id)
                self.send_json(200, {"job_id": job_id})
                return

            if path.startswith("/api/jobs/") and path.endswith("/delete"):
                parts = path.rstrip("/").split("/")
                del_job_id = parts[3]
                from backend.job_manager import delete_job
                delete_job(del_job_id)
                self.send_json(200, {"success": True})
                return

            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                parts = path.rstrip("/").split("/")
                cancel_job_id = parts[3]
                from backend.job_manager import cancel_job
                cancel_job(cancel_job_id)
                self.send_json(200, {"success": True})
                return

            if path == "/api/open-workbench-window":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job_id = req.get("job_id", "")
                title = req.get("title", "分镜工作台")
                opened = False
                global _window_opener_callback
                if _window_opener_callback:
                    try:
                        opened = _window_opener_callback(job_id, title)
                    except Exception as e:
                        logger.error(f"Error opening window: {e}")
                self.send_json(200, {"success": True, "opened_natively": bool(opened), "url": f"/?job_id={job_id}&standalone=1"})
                return
                
            if path == "/api/open-path":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                target_path = req.get("path")
                if target_path in ["library_media", "favorites"]:
                    from backend.favorites_db import LIBRARY_MEDIA_DIR
                    LIBRARY_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
                    target_path = str(LIBRARY_MEDIA_DIR)
                if target_path and os.path.exists(target_path):
                    if sys.platform == "win32":
                        os.startfile(target_path)
                    elif sys.platform == "darwin":
                        subprocess.run(["open", target_path])
                    else:
                        subprocess.run(["xdg-open", target_path])
                    self.send_json(200, {"status": "ok"})
                else:
                    self.send_json(400, {"detail": "Path not found"})
                return

            if path == "/api/favorites/add":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                fav = add_favorite(
                    source_video=req.get("source_video", ""),
                    scene_index=int(req.get("scene_index", 0)),
                    start_time=float(req.get("start_time", 0.0)),
                    end_time=float(req.get("end_time", 0.0)),
                    duration=float(req.get("duration", 0.0)),
                    gif_path=req.get("gif_path"),
                    frame_path=req.get("frame_path"),
                    text=req.get("text", ""),
                    golden_quote=req.get("golden_quote", ""),
                    fav_type=req.get("fav_type", "all"),
                    tags=req.get("tags", ""),
                    notes=req.get("notes", ""),
                    video_path=req.get("video_path"),
                    video_quality=req.get("video_quality", "480p")
                )
                self.send_json(200, fav)
                return

            if path == "/api/favorites/delete":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                fav_id = int(req.get("id", 0))
                success = delete_favorite(fav_id)
                self.send_json(200, {"success": success, "count": get_favorite_count()})
                return

            if path == "/api/favorites/update":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                fav_id = int(req.get("id", 0))
                updated = update_favorite(
                    fav_id,
                    text=req.get("text"),
                    golden_quote=req.get("golden_quote"),
                    fav_type=req.get("fav_type"),
                    tags=req.get("tags"),
                    notes=req.get("notes")
                )
                self.send_json(200, updated or {})
                return

            if path == "/api/favorites/export":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                fmt = req.get("format", "excel").lower()
                export_dir = req.get("export_dir")
                tag = req.get("tag")
                fav_type = req.get("fav_type")
                open_after = req.get("open", True)
                
                if fmt == "excel":
                    out_path = export_favorites_to_excel(export_dir, tag=tag, fav_type=fav_type)
                else:
                    out_path = export_favorites_to_txt(export_dir, tag=tag, fav_type=fav_type)
                    
                if open_after and os.path.exists(out_path):
                    if sys.platform == "win32":
                        os.startfile(out_path)
                    elif sys.platform == "darwin":
                        subprocess.run(["open", out_path])
                    else:
                        subprocess.run(["xdg-open", out_path])
                        
                self.send_json(200, {
                    "path": out_path,
                    "filename": os.path.basename(out_path)
                })
                return

            if path == "/api/scenes/update":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                job_id = req.get("job_id")
                scene_index = int(req.get("scene_index", 0))
                new_text = req.get("text")
                golden_quote = req.get("golden_quote")
                notes = req.get("notes")
                tags = req.get("tags")
                visual_desc = req.get("visual_desc")
                success = update_scene_text(
                    job_id,
                    scene_index,
                    new_text=new_text,
                    golden_quote=golden_quote,
                    notes=notes,
                    tags=tags,
                    visual_desc=visual_desc,
                )
                self.send_json(200, {"success": success})
                return

            if path == "/api/jobs/visual-analysis":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body)
                job_id = str(req.get("job_id") or "").strip()
                force = bool(req.get("force", True))
                if not job_id:
                    self.send_json(400, {"success": False, "detail": "缺少 job_id"})
                    return
                job = get_job(job_id)
                if not job or not job.get("scenes"):
                    self.send_json(404, {"success": False, "detail": "未找到对应任务或分镜数据"})
                    return
                try:
                    from backend.local_qwen35 import is_qwen35_available
                    from backend.local_qwen35_gpu import is_qwen35_gpu_available, get_active_vision_model_label
                    use_gpu = is_qwen35_gpu_available()
                    if not use_gpu and not is_qwen35_available():
                        self.send_json(400, {"success": False, "detail": "本地视觉模型未就绪，请先在「模型管理」中下载 VisionPsy2-850M 或 Qwen3.5-0.8B"})
                        return
                    from backend.visual_tagger import analyze_scenes_visual_batch
                    from backend.job_manager import _schedule_bg_report_sync
                    scenes = job["scenes"]
                    updated = analyze_scenes_visual_batch(scenes, force=force)
                    # Persist directly into SQLite so historical jobs save permanently
                    try:
                        save_job_to_disk(job_id, job_data=job)
                        _schedule_bg_report_sync(job_id)
                    except Exception as save_err:
                        logger.warning(f"Failed to persist visual analysis for {job_id}: {save_err}")
                    model_label = get_active_vision_model_label()
                    self.send_json(200, {
                        "success": True,
                        "updated": updated,
                        "engine": "visionpsy2-850m-gpu" if "VisionPsy2" in model_label else ("qwen3.5-0.8b-gpu" if use_gpu else "qwen3.5-0.8b"),
                        "model_name": model_label,
                        "scenes": [
                            {"index": s.get("index"), "visual_desc": s.get("visual_desc", "")}
                            for s in scenes
                        ],
                    })
                except Exception as va_err:
                    logger.error(f"Visual analysis error for {job_id}: {va_err}")
                    self.send_json(500, {"success": False, "detail": str(va_err)})
                return

            if path == "/api/open-url":
                import webbrowser
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                target_url = str(req.get("url") or "").strip()
                parsed_target = urllib.parse.urlparse(target_url)
                if parsed_target.scheme not in ("http", "https") or not parsed_target.netloc:
                    self.send_json(400, {"ok": False, "detail": "无效的原视频链接"})
                    return
                try:
                    webbrowser.open(target_url, new=2)
                    self.send_json(200, {"ok": True, "url": target_url})
                except Exception as open_err:
                    self.send_json(500, {"ok": False, "detail": f"无法打开浏览器: {open_err}"})
                return

            if path.startswith("/api/jobs/") and path.endswith("/metrics/refresh"):
                parts = path.split("/")
                job_id = parts[3] if len(parts) >= 6 else ""
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job = get_job(job_id)
                if not job:
                    self.send_json(404, {"success": False, "detail": "未找到对应视频记录"})
                    return
                prev = dict(job.get("social_metrics") or {})
                video_filename = str(job.get("video_filename") or "")
                vpath = _resolve_job_video_path(job, video_filename)
                dl_vpath = ""
                try:
                    from backend.url_downloader import get_standalone_downloads_dir, fetch_live_social_metrics
                    cand = get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads") / video_filename
                    if cand.is_file():
                        dl_vpath = str(cand)
                except Exception:
                    from backend.url_downloader import fetch_live_social_metrics

                for p_chk in (vpath, dl_vpath):
                    if p_chk and os.path.isfile(p_chk):
                        emb = read_video_social_metrics(p_chk)
                        for mk, mv in emb.items():
                            if mv and not prev.get(mk):
                                prev[mk] = mv

                source_url = str(req.get("source_url") or prev.get("source_url") or "").strip()
                if not source_url:
                    self.send_json(400, {"success": False, "detail": "该视频暂无来源链接，无法在线更新实时数据"})
                    return

                fresh = fetch_live_social_metrics(source_url)
                if not fresh or not any(fresh.get(k) for k in ("likes", "comments", "collects", "shares")):
                    self.send_json(400, {"success": False, "detail": "暂未能拉取到最新互动数据（该平台可能需要浏览器登录态或原视频已删除）"})
                    return

                from backend.video_meta import now_recorded_at
                updated = {**prev, **fresh, "source_url": fresh.get("source_url") or source_url, "recorded_at": now_recorded_at()}
                job["social_metrics"] = updated
                save_job_to_disk(job_id, job_data=job)

                # Background-sync refreshed metrics + new recorded_at into video MP4(s)
                sync_paths = []
                for sp in (vpath, dl_vpath):
                    if sp and os.path.isfile(sp) and sp not in sync_paths:
                        sync_paths.append(sp)
                if sync_paths:
                    def _sync_mp4s(paths_to_sync, payload_m):
                        for sp_item in paths_to_sync:
                            try:
                                embed_video_social_metrics(sp_item, payload_m)
                            except Exception:
                                pass
                    threading.Thread(target=_sync_mp4s, args=(sync_paths, updated), daemon=True).start()

                self.send_json(200, {"success": True, "social_metrics": updated, "recorded_at": updated["recorded_at"]})
                return

            if path.startswith("/api/jobs/") and path.endswith("/metrics"):
                parts = path.split("/")
                job_id = parts[3] if len(parts) >= 5 else ""
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job = get_job(job_id)
                if not job:
                    self.send_json(404, {"success": False, "detail": "未找到对应视频记录"})
                    return
                prev = job.get("social_metrics") if isinstance(job.get("social_metrics"), dict) else {}
                metrics = {
                    **prev,
                    "likes": str(req.get("likes") or "").strip()[:32],
                    "comments": str(req.get("comments") or "").strip()[:32],
                    "collects": str(req.get("collects") or "").strip()[:32],
                    "shares": str(req.get("shares") or "").strip()[:32],
                    "source": str(req.get("source") or prev.get("source") or "").strip()[:32] or "manual",
                }
                job["social_metrics"] = metrics
                save_job_to_disk(job_id, job_data=job)
                # Also sync-embed updated metrics into the video file in the background
                vpath = _resolve_job_video_path(job, job.get("video_filename") or "")
                if vpath and os.path.isfile(vpath):
                    threading.Thread(
                        target=embed_video_social_metrics,
                        args=(vpath, metrics),
                        daemon=True,
                    ).start()
                self.send_json(200, {"success": True, "social_metrics": metrics})
                return

            if path == "/api/scenes/merge":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                job_id = req.get("job_id")
                scene_index_a = int(req.get("scene_index_a", 0))
                scene_index_b = int(req.get("scene_index_b", 0))
                updated_job = merge_scenes(job_id, scene_index_a, scene_index_b)
                if updated_job:
                    self.send_json(200, {"success": True, "job": updated_job})
                else:
                    self.send_json(400, {"success": False, "detail": "合并分镜失败"})
                return

            if path == "/api/scenes/delete":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                job_id = req.get("job_id")
                scene_index = int(req.get("scene_index", 0))
                updated_job = delete_single_scene(job_id, scene_index)
                if updated_job:
                    self.send_json(200, {"success": True, "job": updated_job})
                else:
                    self.send_json(400, {"success": False, "detail": "删除分镜失败（至少需保留1个分镜）"})
                return

            if path == "/api/tags/presets/add":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                updated_tags = add_custom_tag(
                    tag_name=req.get("tag", ""),
                    prompt=req.get("prompt", ""),
                    keywords=req.get("keywords", ""),
                    category=req.get("category", "visual")
                )
                self.send_json(200, {"success": True, "tags": updated_tags})
                return

            if path == "/api/tags/presets/delete":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                updated_tags = delete_custom_tag(req.get("tag", ""))
                self.send_json(200, {"success": True, "tags": updated_tags})
                return

            if path == "/api/favorites/auto-tag":
                updated_cnt = auto_tag_all_favorites()
                self.send_json(200, {
                    "success": True,
                    "updated": updated_cnt,
                    "favorites": list_favorites(),
                    "count": get_favorite_count()
                })
                return

            if path == "/api/jobs/auto-tag":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                req = json.loads(body)
                job_id = req.get("job_id")
                # 100% local combined image + script tagging (VisionPsy2-850M GPU preferred, Qwen3.5 fallback)
                updated_job = auto_tag_job_scenes(job_id, force=True)
                if updated_job:
                    from backend.local_qwen35_gpu import is_qwen35_gpu_available, get_active_vision_model_label
                    model_label = get_active_vision_model_label()
                    self.send_json(200, {
                        "success": True,
                        "engine": "visionpsy2-850m-gpu" if "VisionPsy2" in model_label else ("qwen3.5-gpu" if is_qwen35_gpu_available() else "qwen3.5-local"),
                        "model_name": model_label,
                        "job": updated_job,
                    })
                else:
                    self.send_json(400, {"success": False, "detail": "自动打标失败"})
                return

            if path == "/api/jobs/script-analysis":
                from backend.vlm_analyzer import vlm_analyze_viral_script, DEFAULT_FREE_RELAY_URL
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job_id = req.get("job_id")
                base_url = str(req.get("base_url") or DEFAULT_FREE_RELAY_URL).strip()
                api_key = str(req.get("api_key") or "").strip()
                text_model = str(req.get("model") or "").strip()
                force = bool(req.get("force", False))

                job_obj = get_job(job_id)
                if not job_obj or not job_obj.get("scenes"):
                    self.send_json(400, {"ok": False, "error": "未找到该视频的分镜数据"})
                    return
                if not force and isinstance(job_obj.get("script_analysis"), dict) and job_obj["script_analysis"].get("formula"):
                    self.send_json(200, {"ok": True, "cached": True, "report": job_obj["script_analysis"]})
                    return
                is_no_key_ok = any(h in base_url.lower() for h in ("127.0.0.1", "localhost", "scenegif-ai.tcylike.workers.dev"))
                if not base_url or (not api_key and not is_no_key_ok):
                    self.send_json(400, {"ok": False, "error": "请先在「✨ 1:1 仿写 → ⚙️ 模型接口」中填入 API Key"})
                    return
                try:
                    res = vlm_analyze_viral_script(
                        job_id=job_id,
                        scenes=job_obj["scenes"],
                        video_name=str(job_obj.get("video_filename") or ""),
                        outputs_root=OUTPUTS_DIR,
                        base_url=base_url,
                        api_key=api_key,
                        text_model=text_model,
                    )
                    job_obj["script_analysis"] = res["report"]
                    save_job_to_disk(job_id, job_data=job_obj)
                    self.send_json(200, res)
                except Exception as sa_err:
                    self.send_json(400, {"ok": False, "error": str(sa_err)})
                return

            if path == "/api/jobs/batch-delete":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job_ids = req.get("job_ids") or []
                deleted_cnt = batch_delete_jobs(job_ids, delete_files=True)
                self.send_json(200, {"success": True, "deleted": deleted_cnt})
                return

            if path == "/api/jobs/batch-auto-tag":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job_ids = req.get("job_ids") or []
                summary = batch_auto_tag_jobs(job_ids)
                from backend.local_qwen35_gpu import get_active_vision_model_label
                self.send_json(200, {"success": True, "model_name": get_active_vision_model_label(), **summary})
                return

            if path == "/api/jobs/viral-patterns":
                from backend.viral_patterns import analyze_viral_patterns
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job_ids = req.get("job_ids") if isinstance(req.get("job_ids"), list) else None
                query = str(req.get("query") or "")
                limit = int(req.get("limit") or 50)
                report = analyze_viral_patterns(job_ids=job_ids, query=query, limit=limit)
                self.send_json(200, report)
                return

            if path == "/api/jobs/script-export/preview":
                from backend.excel_report import build_script_export_rows
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                job_ids = [str(x).strip() for x in (req.get("job_ids") or []) if str(x).strip()]
                if not job_ids:
                    self.send_json(400, {"ok": False, "detail": "请先选择至少一个历史视频"})
                    return
                jobs_loaded = []
                for jid in job_ids:
                    j = get_job(jid)
                    if j:
                        jobs_loaded.append(j)
                if not jobs_loaded:
                    self.send_json(404, {"ok": False, "detail": "未找到所选视频的历史记录"})
                    return
                rows = build_script_export_rows(jobs_loaded)
                self.send_json(200, {"ok": True, "rows": rows, "count": len(rows)})
                return

            if path == "/api/jobs/script-export/excel":
                from backend.excel_report import (
                    build_script_export_rows,
                    generate_batch_script_excel,
                    generate_multi_video_storyboard_excel,
                )
                from backend.url_downloader import get_standalone_downloads_dir
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length) if length > 0 else b"{}"
                req = json.loads(body.decode("utf-8")) if body else {}
                export_kind = str(req.get("export_kind") or "script").strip().lower()
                rows = req.get("rows")
                out_dir = str(get_standalone_downloads_dir(UPLOADS_DIR.parent / "downloads"))

                if export_kind == "storyboard":
                    ordered_rows = rows if isinstance(rows, list) and len(rows) > 0 else [
                        {"job_id": str(x).strip()} for x in (req.get("job_ids") or []) if str(x).strip()
                    ]
                    jobs_ordered = []
                    matched_overrides = []
                    for r in ordered_rows:
                        jid = str((r.get("job_id") if isinstance(r, dict) else r) or "").strip()
                        if not jid:
                            continue
                        j = get_job(jid)
                        if j:
                            jobs_ordered.append(j)
                            matched_overrides.append(r if isinstance(r, dict) else {})
                    if not jobs_ordered:
                        self.send_json(400, {"ok": False, "detail": "没有可导出的分镜视频记录"})
                        return
                    out_path, sheet_count, exported_scenes = generate_multi_video_storyboard_excel(
                        jobs_ordered,
                        out_dir,
                        row_overrides=matched_overrides,
                    )
                    exported_count = sheet_count
                else:
                    if not rows and req.get("job_ids"):
                        jobs_loaded = [j for j in (get_job(str(x).strip()) for x in req.get("job_ids")) if j]
                        rows = build_script_export_rows(jobs_loaded)
                    if not isinstance(rows, list) or len(rows) == 0:
                        self.send_json(400, {"ok": False, "detail": "没有可导出的视频脚本"})
                        return
                    out_path = generate_batch_script_excel(rows, out_dir)
                    exported_count = len(rows)
                    sheet_count = 1
                    exported_scenes = 0

                open_after = req.get("open", True)
                if open_after and os.path.exists(out_path):
                    try:
                        if sys.platform == "win32":
                            os.startfile(out_path)
                        elif sys.platform == "darwin":
                            subprocess.run(["open", out_path], check=False)
                        else:
                            subprocess.run(["xdg-open", out_path], check=False)
                    except Exception:
                        pass
                self.send_json(200, {
                    "ok": True,
                    "export_kind": export_kind,
                    "path": out_path,
                    "dir": os.path.dirname(out_path),
                    "filename": os.path.basename(out_path),
                    "count": exported_count,
                    "sheet_count": sheet_count,
                    "scene_count": exported_scenes,
                })
                return

            if path == "/api/storage/cleanup-downloads":
                res = cleanup_downloads_cache()
                self.send_json(200, {"success": True, **res, "summary": get_storage_summary()})
                return

            self.send_json(404, {"detail": "Not found"})
        except Exception as e:
            import traceback
            try:
                logs_dir = UPLOADS_DIR.parent / "logs"
                logs_dir.mkdir(parents=True, exist_ok=True)
                with open(logs_dir / "server_error.log", "a", encoding="utf-8") as f:
                    f.write(traceback.format_exc() + "\n")
            except Exception:
                pass
            try:
                self.send_json(500, {"success": False, "detail": f"服务器内部错误: {e}"})
            except Exception:
                pass
def get_free_port(start_port=8000, end_port=8080):
    import socket
    for port in range(start_port, end_port):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', port))
                return port
        except OSError:
            continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]

import socketserver

class FastThreadingHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # Override to avoid slow socket.getfqdn(host) on macOS / offline networks
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port

def run_server(port=None):
    try:
        from backend.utils import disable_process_power_throttling
        disable_process_power_throttling()
    except Exception:
        pass
    if port is None:
        port = get_free_port()
        
    try:
        from backend.mcp_server import ensure_mcp_started_from_prefs
        mcp_info = ensure_mcp_started_from_prefs()
        if mcp_info.get("running"):
            print(f"SceneGIF MCP ready at {mcp_info.get('endpoint_url')}", flush=True)
    except Exception as mcp_boot_err:
        print(f"[WARN] MCP startup skipped: {mcp_boot_err}", flush=True)

    try:
        server = FastThreadingHTTPServer(("127.0.0.1", port), RequestHandler)
        print(f"Serving on http://127.0.0.1:{port}", flush=True)
        server.serve_forever()
    except Exception as e:
        print("\n[Fatal Error] Server crashed:")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    import threading
    import time
    import webbrowser
    import sys
    
    port = get_free_port()
    
    if len(sys.argv) > 1 and sys.argv[1] == "--no-browser":
        pass
    else:
        def open_browser():
            time.sleep(1)
            webbrowser.open(f"http://127.0.0.1:{port}")
        threading.Thread(target=open_browser, daemon=True).start()
        
    run_server(port)

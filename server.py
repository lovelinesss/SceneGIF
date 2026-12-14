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

for d in [UPLOADS_DIR, OUTPUTS_DIR, JOBS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# Browser extension push inbox (thread-safe in-memory queue for one-click Chrome/Edge push)
_EXT_PUSH_LOCK = threading.Lock()
_EXT_PUSH_ITEMS = []  # Most recent items (max 30)


def _start_extension_push_worker(push_id: str, page_url: str, media_url: str, title: str, referer: str, auto_process: bool):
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
                        it["error"] = ""
                        break
        except Exception as e:
            logger.warning(f"Browser extension push download failed ({push_id}): {e}")
            with _EXT_PUSH_LOCK:
                for it in _EXT_PUSH_ITEMS:
                    if it["push_id"] == push_id:
                        it["status"] = "failed"
                        it["error"] = str(e)
                        break

    threading.Thread(target=_worker, daemon=True).start()


def _start_extension_download_only_worker(
    push_id: str,
    page_url: str,
    media_url: str,
    image_urls: list,
    title: str,
    referer: str,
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
                        it["error"] = ""
                        break
        except Exception as e:
            logger.warning(f"Browser extension download-only failed ({push_id}): {e}")
            with _EXT_PUSH_LOCK:
                for it in _EXT_PUSH_ITEMS:
                    if it["push_id"] == push_id:
                        it["status"] = "failed"
                        it["error"] = str(e)
                        break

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
            self.send_json(200, {"ok": True, "app": "SceneGIF", "version": "1.0"})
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
            for it in downloading_items:
                prog = get_download_progress(it["push_id"])
                it["percent"] = prog.get("percent", 12)
                it["status_text"] = prog.get("status_text", "正在下载视频...")
            self.send_json(200, {
                "ok": True,
                "items": pending,
                "downloading": len(downloading_items),
                "downloading_items": downloading_items,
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

        if path == "/api/download-url/progress":
            query = urllib.parse.parse_qs(parsed.query)
            task_id = query.get("task_id", [""])[0]
            from backend.url_downloader import get_download_progress
            self.send_json(200, get_download_progress(task_id))
            return

        if path == "/api/pending-downloads":
            downloads_dir = UPLOADS_DIR.parent / "downloads"
            items = []
            if UPLOADS_DIR.exists():
                dl_by_size = {}
                if downloads_dir.exists():
                    for df in downloads_dir.glob("*.mp4"):
                        try:
                            dl_by_size[df.stat().st_size] = df
                        except Exception:
                            pass
                for uf in sorted(UPLOADS_DIR.glob("*.mp4"), key=lambda p: p.stat().st_mtime):
                    try:
                        sz = uf.stat().st_size
                        matched_dl = dl_by_size.get(sz)
                        items.append({
                            "video_id": uf.stem,
                            "filename": matched_dl.name if matched_dl else uf.name,
                            "file_size": sz,
                            "save_path": str(uf),
                            "playable_path": str(matched_dl) if matched_dl else str(uf),
                            "downloads_dir": str(downloads_dir) if matched_dl else str(UPLOADS_DIR)
                        })
                    except Exception:
                        pass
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
            self.send_json(200, get_models_status())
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
                            save_job_to_disk(job_id)
                    except Exception:
                        pass
                video_filename = (
                    job.get("video_filename")
                    or (job.get("params", {}).get("videos", [{}])[0].get("video_filename") if job.get("params", {}).get("videos") else None)
                    or job.get("params", {}).get("video_filename")
                    or (Path(job.get("video_path")).name if job.get("video_path") else "视频分镜")
                )
                video_path_resolved = _resolve_job_video_path(job, video_filename)
                self.send_json(200, {
                    "job_id": job_id,
                    "video_filename": video_filename,
                    "video_path": video_path_resolved,
                    "output_dir": job.get("output_dir", ""),
                    "scenes": scenes,
                    "scene_count": len(scenes),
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
                    "save_path": str(save_path)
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
                    "error": "",
                    "created_at": time.strftime("%H:%M:%S"),
                }
                with _EXT_PUSH_LOCK:
                    _EXT_PUSH_ITEMS.insert(0, entry)
                    del _EXT_PUSH_ITEMS[30:]
                _start_extension_push_worker(push_id, page_url, media_url, title, referer, auto_process)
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
                    "error": "",
                    "created_at": time.strftime("%H:%M:%S"),
                }
                with _EXT_PUSH_LOCK:
                    _EXT_PUSH_ITEMS.insert(0, entry)
                    del _EXT_PUSH_ITEMS[30:]
                _start_extension_download_only_worker(push_id, page_url, media_url, image_urls, title, referer)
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
                    if not is_qwen35_available():
                        self.send_json(400, {"success": False, "detail": "本地 Qwen3.5-0.8B 视觉模型未就绪"})
                        return
                    from backend.visual_tagger import analyze_scenes_visual_batch
                    from backend.job_manager import JOBS_DIR, _schedule_bg_report_sync
                    scenes = job["scenes"]
                    updated = analyze_scenes_visual_batch(scenes, force=force)
                    # Persist directly so historical jobs not in _jobs memory also save permanently
                    try:
                        job_file = JOBS_DIR / f"{job_id}.json"
                        if job_file.exists():
                            with open(job_file, "w", encoding="utf-8") as jf:
                                json.dump(job, jf, ensure_ascii=False, indent=2)
                        _schedule_bg_report_sync(job_id)
                    except Exception as save_err:
                        logger.warning(f"Failed to persist visual analysis for {job_id}: {save_err}")
                    self.send_json(200, {
                        "success": True,
                        "updated": updated,
                        "engine": "qwen3.5-0.8b",
                        "scenes": [
                            {"index": s.get("index"), "visual_desc": s.get("visual_desc", "")}
                            for s in scenes
                        ],
                    })
                except Exception as va_err:
                    logger.error(f"Visual analysis error for {job_id}: {va_err}")
                    self.send_json(500, {"success": False, "detail": str(va_err)})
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
                # 100% local Qwen3.5-0.8B combined image + script tagging (offline, zero cloud dependency)
                updated_job = auto_tag_job_scenes(job_id, force=True)
                if updated_job:
                    try:
                        from backend.job_manager import JOBS_DIR
                        jf = JOBS_DIR / f"{job_id}.json"
                        if jf.is_file():
                            jf.write_text(json.dumps(updated_job, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass
                    self.send_json(200, {"success": True, "engine": "qwen3.5-local", "job": updated_job})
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
                    save_job_to_disk(job_id)
                    try:
                        from backend.job_manager import JOBS_DIR
                        jf = JOBS_DIR / f"{job_id}.json"
                        if jf.is_file():
                            jf.write_text(json.dumps(job_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass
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
                self.send_json(200, {"success": True, **summary})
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

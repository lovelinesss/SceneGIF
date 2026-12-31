"""
Job manager: tracks background processing jobs in memory.
"""
import gc
import os
import sys
import time
import uuid
import json
import subprocess
import threading
import logging
import shutil
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# Determine Base Directory (respects SCENEGIF_APP_ROOT when loaded via hot-update overlay)
_ENV_APP_ROOT = os.environ.get("SCENEGIF_APP_ROOT")
if _ENV_APP_ROOT:
    BASE_DIR = Path(_ENV_APP_ROOT)
elif getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent.parent

from . import job_store

DATA_DIR = BASE_DIR / "data"
JOBS_DIR = DATA_DIR / "jobs"  # Legacy directory kept as constant for compatibility only
OUTPUTS_DIR = DATA_DIR / "outputs"
DOWNLOADS_DIR = DATA_DIR / "downloads"
LOGS_DIR = DATA_DIR / "logs"
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
job_store.init_job_store()

_idle_unload_timer: Optional[threading.Timer] = None
_idle_unload_lock = threading.Lock()


def _has_active_jobs() -> bool:
    with _lock:
        return any(
            j.get("status") in (JobStatus.PENDING, JobStatus.RUNNING)
            for j in _jobs.values()
        )


def _cancel_idle_model_unload():
    global _idle_unload_timer
    with _idle_unload_lock:
        if _idle_unload_timer is not None:
            try:
                _idle_unload_timer.cancel()
            except Exception:
                pass
            _idle_unload_timer = None


def unload_idle_models() -> List[str]:
    """Release cached heavy AI models when no processing job is active."""
    if _has_active_jobs():
        return []
    released: List[str] = []
    try:
        from .text_referee import unload_referee_model
        if unload_referee_model():
            released.append("text_referee")
    except Exception:
        pass
    try:
        from .subtitle_ocr import unload_ocr_engine
        if unload_ocr_engine():
            released.append("subtitle_ocr")
    except Exception:
        pass
    try:
        from .visual_tagger import _ClipEngine
        if _ClipEngine.unload():
            released.append("visual_tagger")
    except Exception:
        pass
    if released:
        gc.collect()
        logger.info(f"Idle RAM cleanup released models: {', '.join(released)}")
    return released


def _stagger_release_before_heavy_asr(stagger_mode: str) -> List[str]:
    """
    Release cached AI models right before loading heavy Qwen3-ASR (~1.6 GB) according to RAM tier:
      - 'aggressive' (<= 9 GB RAM): release OCR + text_referee + visual_tagger
      - 'balanced' (10-20 GB RAM): release stale text_referee + visual_tagger from prior jobs
      - 'warm' (>= 21 GB RAM): keep models warm in RAM for fastest batch throughput
    """
    if stagger_mode == "warm":
        return []
    released: List[str] = []
    try:
        from .text_referee import unload_referee_model
        if unload_referee_model():
            released.append("text_referee")
    except Exception:
        pass
    try:
        from .visual_tagger import _ClipEngine
        if _ClipEngine.unload():
            released.append("visual_tagger")
    except Exception:
        pass
    if stagger_mode == "aggressive":
        try:
            from .subtitle_ocr import unload_ocr_engine
            if unload_ocr_engine():
                released.append("subtitle_ocr")
        except Exception:
            pass
    if released:
        gc.collect()
        logger.info(f"Staggered RAM cleanup ({stagger_mode}) before ASR released: {', '.join(released)}")
    return released


def _schedule_idle_model_unload(delay_sec: Optional[float] = None):
    """Schedule automatic unloading of cached ONNX/LLM models after hardware-tiered idle period."""
    global _idle_unload_timer
    if delay_sec is None:
        try:
            from .utils import get_system_hardware_profile
            delay_sec = get_system_hardware_profile()["idle_unload_sec"]
        except Exception:
            delay_sec = 180.0
    with _idle_unload_lock:
        if _idle_unload_timer is not None:
            try:
                _idle_unload_timer.cancel()
            except Exception:
                pass
        t = threading.Timer(delay_sec, unload_idle_models)
        t.daemon = True
        t.start()
        _idle_unload_timer = t

# In-memory job store for active/cached jobs: job_id -> job_dict
_jobs: Dict[str, Dict] = {}
_lock = threading.Lock()


class JobStatus:
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


def save_job_to_disk(job_id: str, job_data: Optional[Dict] = None):
    """Persist job metadata and scenes atomically into SQLite (`data/jobs.db`)."""
    with _lock:
        if job_data is not None:
            payload = dict(job_data)
            payload.setdefault("job_id", job_id)
            _jobs[job_id] = payload
        else:
            job = _jobs.get(job_id)
            if not job:
                return
            payload = dict(job)

    try:
        job_store.save_job(payload)
    except Exception as e:
        logger.error(f"Failed to save job {job_id} to SQLite: {e}")

    global _history_cache
    _history_cache = None


def get_job(job_id: str) -> Optional[Dict]:
    """Get job by ID from active memory cache or SQLite (`data/jobs.db`)."""
    if not job_id:
        return None
    with _lock:
        if job_id in _jobs:
            return dict(_jobs[job_id])

    job_data = job_store.get_job(job_id)
    if job_data:
        with _lock:
            _jobs[job_id] = job_data
        return dict(job_data)
    return None


_history_cache: Optional[List[Dict]] = None


def _build_job_search_text(scenes: List[Dict]) -> str:
    """Build a compact searchable snippet from scene texts and tags for history filtering."""
    parts: List[str] = []
    seen_tags = set()
    total_len = 0
    for sc in scenes or []:
        t = (sc.get("tags") or "").strip()
        if t:
            for tag in t.split(","):
                tag = tag.strip()
                if tag and tag not in seen_tags:
                    seen_tags.add(tag)
                    parts.append(tag)
        txt = (sc.get("text") or "").replace("\n", " ").strip()
        if txt and total_len < 320:
            parts.append(txt)
            total_len += len(txt)
    return " ".join(parts)[:420]


def list_completed_jobs() -> List[Dict]:
    """Return all completed jobs summary from SQLite (`data/jobs.db`) sorted by created_at desc."""
    global _history_cache
    if _history_cache is not None:
        return list(_history_cache)

    rows = job_store.list_completed_jobs()
    _history_cache = rows
    return list(rows)


def _norm_media_stem(name: str) -> str:
    s = Path(name or "").stem.strip().lower()
    if s.endswith("_分镜gif"):
        s = s[:-6]
    return s.rstrip("._… ")


def _stems_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 8 and len(b) >= 8:
        return a.startswith(b[:12]) or b.startswith(a[:12])
    return False


def _cleanup_job_source_downloads(job_data: Optional[Dict]) -> int:
    """
    Remove matching source video copies inside SceneGIF's managed downloads/uploads directories
    when deleting an analyzed job, so the deleted video never resurrects as a pending card.
    Strictly scoped to SceneGIF-managed directories (never touches user Desktop/Documents files).
    """
    if not job_data:
        return 0
    try:
        from .url_downloader import get_standalone_downloads_dir
        standalone_dir = Path(get_standalone_downloads_dir(DOWNLOADS_DIR)).resolve()
    except Exception:
        standalone_dir = DOWNLOADS_DIR.resolve()

    internal_dl_dir = DOWNLOADS_DIR.resolve()
    uploads_dir = (DATA_DIR / "uploads").resolve()
    allowed_roots = []
    for r in (standalone_dir, internal_dl_dir, uploads_dir):
        if r not in allowed_roots:
            allowed_roots.append(r)

    def _is_under_allowed(candidate: Path) -> bool:
        for root in allowed_roots:
            try:
                if candidate != root and candidate.is_relative_to(root):
                    return True
            except Exception:
                pass
        return False

    # Collect target stems, exact video_path, video_id, and fingerprint
    target_stems = set()
    for raw_name in (
        job_data.get("video_filename") or "",
        Path(job_data.get("video_path") or "").name,
        Path(job_data.get("output_dir") or "").name,
    ):
        ns = _norm_media_stem(raw_name)
        if ns:
            target_stems.add(ns)
    target_fp = str(job_data.get("file_fingerprint") or "").strip()

    # Check remaining completed jobs so we never delete a source file still linked to another job
    remaining_stems = set()
    remaining_fps = set()
    try:
        for rj in job_store.list_completed_jobs():
            rns = _norm_media_stem(rj.get("video_filename") or "")
            if rns:
                remaining_stems.add(rns)
            rfp = str(rj.get("file_fingerprint") or "").strip()
            if rfp:
                remaining_fps.add(rfp)
    except Exception:
        pass

    video_exts = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
    candidates: List[Path] = []
    seen = set()

    def _add_cand(p: Path):
        try:
            rp = p.resolve()
        except Exception:
            return
        key = str(rp)
        if key not in seen and rp.exists() and rp.is_file() and _is_under_allowed(rp):
            seen.add(key)
            candidates.append(rp)

    # 1. Exact stored video_path (only if inside managed downloads/uploads)
    raw_vp = str(job_data.get("video_path") or "").strip()
    if raw_vp:
        _add_cand(Path(raw_vp))

    # 2. Exact staged upload by video_id
    vid = str(job_data.get("video_id") or "").strip()
    if vid and "/" not in vid and "\\" not in vid and ".." not in vid and uploads_dir.exists():
        for cand in uploads_dir.glob(f"{vid}.*"):
            _add_cand(cand)

    # 3. Matching files in managed downloads & uploads directories (same matching logic as /api/downloads/list)
    for scan_dir in allowed_roots:
        if not scan_dir.exists() or not scan_dir.is_dir():
            continue
        try:
            for entry in scan_dir.iterdir():
                if not entry.is_file() or entry.name.startswith(".") or entry.suffix.lower() not in video_exts:
                    continue
                ens = _norm_media_stem(entry.name)
                matched = any(_stems_match(ens, ts) for ts in target_stems)
                if not matched and target_fp:
                    try:
                        efp = job_store.compute_file_fingerprint(str(entry))
                        if efp and efp == target_fp:
                            matched = True
                    except Exception:
                        pass
                if not matched:
                    continue
                # Guard: keep if another remaining completed job still owns this file
                if any(_stems_match(ens, rs) for rs in remaining_stems):
                    continue
                if remaining_fps:
                    try:
                        efp = job_store.compute_file_fingerprint(str(entry))
                        if efp and efp in remaining_fps:
                            continue
                    except Exception:
                        pass
                _add_cand(entry)
        except Exception as e:
            logger.debug(f"Scan {scan_dir} during delete cleanup failed: {e}")

    removed = 0
    for rp in candidates:
        try:
            rp.unlink()
            removed += 1
        except Exception as e:
            logger.warning(f"Failed to unlink source download {rp}: {e}")
    return removed


def delete_job(job_id: str, delete_files: bool = True) -> bool:
    """Delete a job record from memory, SQLite (`data/jobs.db`), output dir, and managed download copy."""
    global _history_cache
    _history_cache = None
    job_data = get_job(job_id)
    out_dir = job_data.get("output_dir") if job_data else None
    norm_out = str(Path(out_dir).resolve()) if out_dir else ""

    # 1. Remove job (and any sibling cached entry sharing the same output_dir) from memory
    with _lock:
        _jobs.pop(job_id, None)
        if norm_out:
            stale_ids = [
                jid for jid, j in _jobs.items()
                if j.get("output_dir") and str(Path(j["output_dir"]).resolve()) == norm_out
            ]
            for jid in stale_ids:
                _jobs.pop(jid, None)

    # 2. Remove from SQLite (cascades scenes + cleans sibling rows for the same output_dir)
    job_store.delete_job_record(job_id, output_dir=out_dir)

    # 3. Clean up any legacy JSON file if it still exists on disk
    legacy_file = JOBS_DIR / f"{job_id}.json"
    if legacy_file.exists():
        try:
            legacy_file.unlink()
        except Exception:
            pass

    # 4. Output directory & media files
    if out_dir:
        out_p = Path(out_dir).resolve()
        if out_p.exists() and out_p.is_dir() and delete_files:
            try:
                shutil.rmtree(out_p)
            except Exception as e:
                logger.error(f"Failed to rmtree {out_p}: {e}")

    # 5. Also clean up matching source video in managed downloads/uploads so it won't resurrect as pending
    if delete_files and job_data:
        _cleanup_job_source_downloads(job_data)

    return True


def _resolve_video_origin_iso(video_path: str, embedded_metrics: Optional[Dict], video_filename: str = "") -> str:
    """
    Resolve the video's true original download / file timestamp so analyzing an older video
    never jumps it to the top of the library ahead of newer downloads.
    Follows the same never-jump-forward rule as `/api/downloads/list`:
      1. Resolve original file mtime (matching Downloads dir if `video_path` is a staged upload copy).
      2. Parse embedded `recorded_at` (if valid >= 2020).
      3. If both exist, only trust `recorded_at` when it is >2 min EARLIER than `file_mtime`
         (protects against Windows copy drift while preventing later likes-refreshes from moving it forward).
      4. Otherwise fall back to `file_mtime` -> `recorded_at` -> `datetime.now()`.
    """
    rec_ts: Optional[float] = None
    rec_str = str((embedded_metrics or {}).get("recorded_at") or "").strip()
    if not rec_str and video_path and os.path.isfile(str(video_path)):
        try:
            from backend.video_meta import read_video_social_metrics
            emb = read_video_social_metrics(str(video_path))
            rec_str = str((emb or {}).get("recorded_at") or "").strip()
        except Exception:
            pass
    if rec_str:
        try:
            norm_s = rec_str.replace("/", "-").replace(" ", "T")
            dt = datetime.fromisoformat(norm_s)
            if dt.year >= 2020:
                rec_ts = dt.timestamp()
        except Exception:
            rec_ts = None

    file_mtime: Optional[float] = None
    vp = Path(video_path) if video_path else None
    uploads_dir = (DATA_DIR / "uploads").resolve()
    is_staged_upload = False
    if vp and vp.exists():
        try:
            is_staged_upload = vp.resolve().is_relative_to(uploads_dir)
        except Exception:
            pass

    if is_staged_upload:
        try:
            from .url_downloader import get_standalone_downloads_dir
            dl_dirs = [Path(get_standalone_downloads_dir(DOWNLOADS_DIR)).resolve(), DOWNLOADS_DIR.resolve()]
            target_stem = _norm_media_stem(video_filename or vp.name)
            vp_size = vp.stat().st_size
            for ddir in dl_dirs:
                if not ddir.is_dir():
                    continue
                for entry in ddir.iterdir():
                    if not entry.is_file():
                        continue
                    if entry.stat().st_size == vp_size or (target_stem and _stems_match(_norm_media_stem(entry.name), target_stem)):
                        file_mtime = float(entry.stat().st_mtime)
                        break
                if file_mtime is not None:
                    break
        except Exception:
            pass
    elif vp and vp.exists():
        try:
            file_mtime = float(vp.stat().st_mtime)
        except Exception:
            pass

    if file_mtime is not None:
        eff_ts = rec_ts if (rec_ts is not None and (file_mtime - rec_ts) > 120) else file_mtime
        return datetime.fromtimestamp(eff_ts).isoformat()
    if rec_ts is not None:
        return datetime.fromtimestamp(rec_ts).isoformat()
    return datetime.now().isoformat()


def create_job(video_id: str, video_path: str, params: Dict) -> str:
    """Create a new job and return job_id."""
    job_id = str(uuid.uuid4())
    video_filename = params.get("video_filename")
    if not video_filename and params.get("videos"):
        video_filename = params["videos"][0].get("video_filename")
    if not video_filename:
        video_filename = Path(video_path).name

    embedded_metrics = {}
    try:
        from backend.video_meta import read_video_social_metrics
        embedded_metrics = read_video_social_metrics(video_path)
    except Exception:
        embedded_metrics = {}

    origin_iso = _resolve_video_origin_iso(video_path, embedded_metrics, video_filename or "")
    if embedded_metrics and not embedded_metrics.get("recorded_at") and len(origin_iso) >= 16:
        embedded_metrics["recorded_at"] = origin_iso[:16].replace("T", " ")

    with _lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "video_id": video_id,
            "video_path": video_path,
            "video_fingerprint": job_store.compute_file_fingerprint(video_path),
            "video_filename": video_filename,
            "params": params,
            "status": JobStatus.PENDING,
            "progress": 0,
            "message": "等待处理...",
            "logs": [],
            "scene_count": 0,
            "output_dir": None,
            "scenes": [],
            "zip_url": None,
            "created_at": origin_iso,
            "error": None,
            "social_metrics": embedded_metrics if embedded_metrics else {},
        }
    return job_id


def update_job(job_id: str, **kwargs):
    """Update job fields."""
    with _lock:
        if job_id in _jobs:
            _jobs[job_id].update(kwargs)


def cancel_job(job_id: str) -> bool:
    """Mark a running/pending job as cancelled and clean up partial artifacts."""
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return False
        job["cancelled"] = True
        job["status"] = JobStatus.FAILED
        job["message"] = "已中止"
        job["error"] = "已中止"
    return True


def is_job_cancelled(job_id: str) -> bool:
    """Check if a job has been requested to cancel."""
    with _lock:
        job = _jobs.get(job_id)
        return bool(job and job.get("cancelled"))


def _sync_job_reports_and_disk(job_id: str, regenerate_grid: bool = False):
    """Synchronize scenes.json, TXT script, and Excel report on disk."""
    with _lock:
        job = _jobs.get(job_id)
    if not job or "scenes" not in job:
        return

    scenes = job["scenes"]
    job["scene_count"] = len(scenes)
    output_dir = job.get("output_dir")
    video_filename = job.get("video_filename") or job.get("params", {}).get("video_filename") or Path(job.get("video_path", "video")).name
    from .utils import sanitize_filename
    safe_name = sanitize_filename(Path(video_filename).stem)

    if output_dir and os.path.exists(output_dir):
        # 1. Update TXT script file
        try:
            txt_files = [f for f in os.listdir(output_dir) if f.startswith("文案_") and f.endswith(".txt")]
            txt_path = os.path.join(output_dir, txt_files[0]) if txt_files else os.path.join(output_dir, f"文案_{safe_name}.txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(f"视频名称: {video_filename}\n")
                f.write(f"更新时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
                f.write("=" * 50 + "\n\n")
                f.write("【带时间轴版本】\n\n")
                for s in scenes:
                    start = s.get("start", 0)
                    end = s.get("end", 0)
                    text = (s.get("text") or s.get("golden_quote") or "").strip()
                    if text:
                        mins_s = int(start) // 60
                        secs_s = int(start) % 60
                        mins_e = int(end) // 60
                        secs_e = int(end) % 60
                        f.write(f"[{mins_s:02d}:{secs_s:02d} - {mins_e:02d}:{secs_e:02d}] {text}\n")
                f.write("\n" + "=" * 50 + "\n\n")
                f.write("【完整文案（去时间轴）】\n\n")
                full_text = " ".join((s.get("text") or s.get("golden_quote") or "").strip() for s in scenes if (s.get("text") or s.get("golden_quote") or "").strip())
                f.write(full_text + "\n")
        except Exception as e:
            logger.error(f"Failed to update txt file: {e}")

        # 2. Regenerate Excel report so tables stay 100% synced
        try:
            from backend.excel_report import generate_excel_report
            is_merged = any(s.get("_video_name") for s in scenes) and len(set(s.get("_video_name") for s in scenes if s.get("_video_name"))) > 1
            generate_excel_report(safe_name, scenes, output_dir, is_merged=is_merged)
        except Exception as e:
            logger.error(f"Failed to sync Excel report: {e}")

        # 3. Optionally regenerate animated WebP grid if scene list changed
        if regenerate_grid:
            try:
                from backend.gif_exporter import generate_webp_grid
                valid_gif_paths = [s.get("gif_path") for s in scenes if s.get("gif_path") and os.path.exists(s["gif_path"])]
                if valid_gif_paths:
                    grids_dir = os.path.join(output_dir, "grids")
                    target_dir = grids_dir if os.path.exists(grids_dir) else output_dir
                    webp_grid = generate_webp_grid(valid_gif_paths, output_dir, duration=5, fps=8)
                    if webp_grid and os.path.exists(webp_grid) and os.path.exists(grids_dir):
                        shutil.move(webp_grid, os.path.join(grids_dir, os.path.basename(webp_grid)))
            except Exception as e:
                logger.warning(f"Failed to update WebP grid after scene change: {e}")

    save_job_to_disk(job_id)


def _reindex_and_rename_scenes(scenes: List[Dict], output_dir: str, safe_name: str):
    """Sequentially re-index scenes (1..N) and rename their media files safely via two-pass rename."""
    import time
    now_ts = int(time.time() * 1000)

    # Pass 1: rename physical files that need index changes to unique temporary names
    temp_moves = []
    moved_srcs = set()
    webp_sync_scenes = []

    for new_idx, s in enumerate(scenes, start=1):
        old_idx = s.get("index", new_idx)
        s["index"] = new_idx
        s["updated_at"] = now_ts

        gif_p = s.get("gif_path") or (
            os.path.join(output_dir, "gifs", s["gif_filename"])
            if output_dir and s.get("gif_filename")
            else ""
        )
        webp_p = s.get("webp_path") or ""
        webp_aliases_gif = bool(
            gif_p
            and (
                not webp_p
                or os.path.abspath(webp_p) == os.path.abspath(gif_p)
                or Path(webp_p).suffix.lower() == ".gif"
            )
        )
        if webp_aliases_gif:
            webp_sync_scenes.append(s)

        if old_idx != new_idx and output_dir and os.path.exists(output_dir):
            media_specs = [
                ("gif_path", "gif_filename", "gifs", ".gif"),
                ("frame_path", "frame_filename", "frames", ".jpg"),
            ]
            if not webp_aliases_gif:
                media_specs.append(("webp_path", "webp_filename", "webps", ".webp"))

            for key, filename_key, subdir, ext in media_specs:
                old_p = s.get(key) or (
                    os.path.join(output_dir, subdir, s[filename_key])
                    if s.get(filename_key)
                    else ""
                )
                if not old_p or not os.path.exists(old_p):
                    continue
                abs_old = os.path.abspath(old_p)
                if abs_old in moved_srcs:
                    continue
                old_path_obj = Path(old_p)
                actual_ext = old_path_obj.suffix or ext
                stem_prefix = s.get("_video_name") or safe_name
                new_filename = f"{stem_prefix}_{new_idx:03d}{actual_ext}"
                new_path_obj = old_path_obj.parent / new_filename
                if old_path_obj != new_path_obj:
                    tmp_path_obj = old_path_obj.parent / f"_renaming_{now_ts}_{key}_{new_idx:03d}{actual_ext}"
                    try:
                        os.rename(old_path_obj, tmp_path_obj)
                        moved_srcs.add(abs_old)
                        temp_moves.append((s, key, filename_key, tmp_path_obj, new_path_obj, new_filename))
                    except Exception as e:
                        logger.warning(f"Failed temp rename {old_path_obj}: {e}")

    # Pass 2: move temporary files to their final sequential names
    for s, key, filename_key, tmp_path_obj, new_path_obj, new_filename in temp_moves:
        try:
            os.rename(tmp_path_obj, new_path_obj)
            s[key] = str(new_path_obj)
            s[filename_key] = new_filename
        except Exception as e:
            logger.warning(f"Failed final rename {tmp_path_obj} -> {new_path_obj}: {e}")

    # Keep aliased webp_path / webp_filename strictly synced with gif_path / gif_filename
    for s in webp_sync_scenes:
        if s.get("gif_path"):
            s["webp_path"] = s["gif_path"]
        if s.get("gif_filename"):
            s["webp_filename"] = s["gif_filename"]


_bg_sync_timers: Dict[str, threading.Timer] = {}


def _schedule_bg_report_sync(job_id: str):
    """Save JSON immediately and debounce heavy Excel/HTML report generation in background."""
    save_job_to_disk(job_id)
    old_timer = _bg_sync_timers.get(job_id)
    if old_timer:
        try:
            old_timer.cancel()
        except Exception:
            pass
    t = threading.Timer(1.2, _sync_job_reports_and_disk, args=(job_id, False))
    t.daemon = True
    _bg_sync_timers[job_id] = t
    t.start()


def update_scene_text(
    job_id: str,
    scene_index: int,
    new_text: Optional[str] = None,
    golden_quote: Optional[str] = None,
    notes: Optional[str] = None,
    tags: Optional[str] = None,
    visual_desc: Optional[str] = None,
) -> bool:
    """Update text, golden quote, notes, tags, or visual_desc for a scene and immediately sync reports."""
    job = get_job(job_id)
    if not job or "scenes" not in job:
        return False

    with _lock:
        job = _jobs.get(job_id, job)
        found = False
        for s in job["scenes"]:
            if s.get("index") == scene_index:
                if new_text is not None:
                    s["text"] = new_text
                if golden_quote is not None:
                    s["golden_quote"] = golden_quote
                if notes is not None:
                    s["notes"] = notes
                if tags is not None:
                    s["tags"] = tags
                    s["tags_manual"] = True
                if visual_desc is not None:
                    s["visual_desc"] = visual_desc
                found = True
                break
        if not found:
            return False

    _schedule_bg_report_sync(job_id)
    return True


def merge_scenes(job_id: str, scene_index_a: int, scene_index_b: int) -> Optional[Dict]:
    """
    Merge two scenes (e.g. scene_index_a and scene_index_b) into a single combined scene:
    - Concatenates their GIF and WebP animations seamlessly using FFmpeg
    - Combines start/end time, duration, speech text, golden quote, and notes
    - Deletes redundant files of the second scene and re-indexes remaining scenes (1..N)
    - Automatically updates scenes.json, TXT script, Excel report, and HTML report
    """
    import tempfile
    from .utils import get_ffmpeg_path, get_subprocess_kwargs

    job = get_job(job_id)
    if not job or "scenes" not in job:
        return None

    with _lock:
        job = _jobs.get(job_id, job)
        scenes = job.get("scenes", [])
        idx_a = next((i for i, s in enumerate(scenes) if s.get("index") == scene_index_a), None)
        idx_b = next((i for i, s in enumerate(scenes) if s.get("index") == scene_index_b), None)
        if idx_a is None or idx_b is None or idx_a == idx_b:
            return None
        if idx_a > idx_b:
            idx_a, idx_b = idx_b, idx_a

        scene_a = scenes[idx_a]
        scene_b = scenes[idx_b]

        # 1. Concatenate GIF (and separate WebP if present) animations using FFmpeg
        gif_a = scene_a.get("gif_path")
        gif_b = scene_b.get("gif_path")
        webp_a = scene_a.get("webp_path") or ""
        has_separate_webp = bool(
            webp_a
            and gif_a
            and os.path.abspath(webp_a) != os.path.abspath(gif_a)
            and str(webp_a).lower().endswith(".webp")
        )

        if gif_a and gif_b and os.path.exists(gif_a) and os.path.exists(gif_b):
            try:
                ffmpeg = get_ffmpeg_path()
                with tempfile.TemporaryDirectory() as tmp_dir:
                    tmp_gif = os.path.join(tmp_dir, "merged.gif")
                    tmp_webp = os.path.join(tmp_dir, "merged.webp")
                    if has_separate_webp:
                        fc = "[0:v][1:v]concat=n=2:v=1:a=0,split=3[v1][v2][v3];[v1]palettegen[pal];[v2][pal]paletteuse[out_gif]"
                        cmd = [
                            ffmpeg, "-y",
                            "-i", str(gif_a),
                            "-i", str(gif_b),
                            "-filter_complex", fc,
                            "-map", "[out_gif]", str(tmp_gif),
                            "-map", "[v3]", "-vcodec", "libwebp", "-lossless", "0", "-qscale", "75", "-loop", "0", "-an", str(tmp_webp),
                        ]
                    else:
                        fc = "[0:v][1:v]concat=n=2:v=1:a=0,split[v1][v2];[v1]palettegen[pal];[v2][pal]paletteuse[out_gif]"
                        cmd = [
                            ffmpeg, "-y",
                            "-i", str(gif_a),
                            "-i", str(gif_b),
                            "-filter_complex", fc,
                            "-map", "[out_gif]", str(tmp_gif),
                        ]
                    res = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=120,
                        **get_subprocess_kwargs(),
                    )
                    if res.returncode != 0 or not os.path.exists(tmp_gif) or os.path.getsize(tmp_gif) <= 0:
                        logger.warning(f"FFmpeg concat failed when merging scenes (rc={res.returncode}): {res.stderr}")
                        return None
                    shutil.copy2(tmp_gif, gif_a)
                    if has_separate_webp:
                        if os.path.exists(tmp_webp) and os.path.getsize(tmp_webp) > 0:
                            shutil.copy2(tmp_webp, webp_a)
                        else:
                            scene_a["webp_path"] = gif_a
                            scene_a["webp_filename"] = scene_a.get("gif_filename") or Path(gif_a).name
            except Exception as e:
                logger.error(f"Error concatenating scene GIFs: {e}")
                return None

        # 2. Merge time range & duration
        start_a = float(scene_a.get("start", 0.0))
        end_b = float(scene_b.get("end", start_a))
        dur_combined = round(max(end_b - start_a, float(scene_a.get("duration", 0)) + float(scene_b.get("duration", 0))), 2)
        scene_a["start"] = round(start_a, 2)
        scene_a["end"] = round(end_b, 2)
        scene_a["duration"] = dur_combined

        # 3. Merge text, golden_quote, and notes without losing content
        text_a = (scene_a.get("text") or scene_a.get("golden_quote") or "").strip()
        text_b = (scene_b.get("text") or scene_b.get("golden_quote") or "").strip()
        if text_a and text_b and text_b not in text_a:
            merged_text = f"{text_a} {text_b}".strip()
        else:
            merged_text = text_a or text_b
        scene_a["text"] = merged_text
        scene_a["golden_quote"] = merged_text

        notes_a = (scene_a.get("notes") or "").strip()
        notes_b = (scene_b.get("notes") or "").strip()
        if notes_a and notes_b and notes_b not in notes_a:
            scene_a["notes"] = f"{notes_a}；{notes_b}"
        else:
            scene_a["notes"] = notes_a or notes_b

        # 4. Remove scene_b from list and clean up only unreferenced media files
        scenes.pop(idx_b)
        surviving_paths = {
            os.path.abspath(p)
            for sc in scenes
            for k in ("gif_path", "webp_path", "frame_path")
            for p in (sc.get(k),)
            if p
        }
        for fkey in ("gif_path", "webp_path", "frame_path"):
            fp = scene_b.get(fkey)
            if fp and os.path.exists(fp) and os.path.abspath(fp) not in surviving_paths:
                try:
                    os.remove(fp)
                except Exception:
                    pass

        # 5. Re-index and rename remaining scenes sequentially
        output_dir = job.get("output_dir", "")
        video_filename = job.get("video_filename") or "video"
        safe_name = Path(video_filename).stem.replace(" ", "_")
        _reindex_and_rename_scenes(scenes, output_dir, safe_name)
        job["scene_count"] = len(scenes)

    _sync_job_reports_and_disk(job_id, regenerate_grid=False)
    return get_job(job_id)


def delete_single_scene(job_id: str, scene_index: int) -> Optional[Dict]:
    """Delete a single erroneous scene, clean up its files, re-index 1..N, and sync reports."""
    job = get_job(job_id)
    if not job or "scenes" not in job:
        return None

    with _lock:
        job = _jobs.get(job_id, job)
        scenes = job.get("scenes", [])
        if len(scenes) <= 1:
            return None
        target_idx = next((i for i, s in enumerate(scenes) if s.get("index") == scene_index), None)
        if target_idx is None:
            return None

        removed_scene = scenes.pop(target_idx)
        surviving_paths = {
            os.path.abspath(p)
            for sc in scenes
            for k in ("gif_path", "webp_path", "frame_path")
            for p in (sc.get(k),)
            if p
        }
        for fkey in ("gif_path", "webp_path", "frame_path"):
            fp = removed_scene.get(fkey)
            if fp and os.path.exists(fp) and os.path.abspath(fp) not in surviving_paths:
                try:
                    os.remove(fp)
                except Exception:
                    pass

        output_dir = job.get("output_dir", "")
        video_filename = job.get("video_filename") or "video"
        safe_name = Path(video_filename).stem.replace(" ", "_")
        _reindex_and_rename_scenes(scenes, output_dir, safe_name)
        job["scene_count"] = len(scenes)

    _sync_job_reports_and_disk(job_id, regenerate_grid=False)
    return get_job(job_id)


def _run_retag_unlocked(job_id: str, force: bool = True, preserve_manual: bool = False):
    """
    Snapshot scenes under `_lock`, run AI tagging completely OUTSIDE `_lock` so concurrent
    API reads/edits never freeze, then safely merge only tag/vfx fields back under `_lock`.
    """
    from .visual_tagger import tag_scenes_batch

    job = get_job(job_id)
    if not job or "scenes" not in job:
        return None, 0

    with _lock:
        live_job = _jobs.get(job_id, job)
        video_path = live_job.get("video_path")
        scenes_snapshot = [dict(sc) for sc in (live_job.get("scenes") or [])]

    if not scenes_snapshot:
        return job, 0

    cnt = tag_scenes_batch(
        scenes_snapshot,
        force=force,
        video_path=video_path,
        preserve_manual=preserve_manual,
    )

    by_idx = {int(sc.get("index") or (i + 1)): sc for i, sc in enumerate(scenes_snapshot)}
    with _lock:
        live_job = _jobs.get(job_id, job)
        for i, sc in enumerate(live_job.get("scenes") or []):
            s_idx = int(sc.get("index") or (i + 1))
            upd = by_idx.get(s_idx)
            if not upd:
                continue
            if preserve_manual and sc.get("tags_manual") and (sc.get("tags") or "").strip():
                pass
            else:
                sc["tags"] = upd.get("tags", "")
                if not preserve_manual:
                    sc.pop("tags_manual", None)
            if upd.get("vfx_tag"):
                sc["vfx_tag"] = upd["vfx_tag"]
                if upd.get("vfx_peak_time") is not None:
                    sc["vfx_peak_time"] = upd["vfx_peak_time"]
            elif force and not (preserve_manual and sc.get("tags_manual")):
                sc.pop("vfx_tag", None)
                sc.pop("vfx_peak_time", None)
        _jobs[job_id] = live_job

    _sync_job_reports_and_disk(job_id, regenerate_grid=False)
    return get_job(job_id), cnt


def auto_tag_job_scenes(job_id: str, force: bool = True, preserve_manual: bool = False) -> Optional[Dict]:
    """Run local AI visual + script + VFX auto-tagging on all scenes of a job without holding `_lock`."""
    _cancel_idle_model_unload()
    updated_job, _ = _run_retag_unlocked(job_id, force=force, preserve_manual=preserve_manual)
    _schedule_idle_model_unload()
    return updated_job


def batch_delete_jobs(job_ids: List[str], delete_files: bool = True) -> int:
    """Delete multiple history jobs and return number of deleted records."""
    deleted = 0
    for jid in job_ids or []:
        if jid and delete_job(str(jid), delete_files=delete_files):
            deleted += 1
    return deleted


def batch_auto_tag_jobs(job_ids: List[str], preserve_manual: bool = True) -> Dict[str, int]:
    """Re-run calibrated AI visual + script + VFX auto-tagging across multiple saved jobs (preserving manual tags by default)."""
    _cancel_idle_model_unload()
    updated_jobs = 0
    updated_scenes = 0
    for jid in job_ids or []:
        res_job, cnt = _run_retag_unlocked(str(jid), force=True, preserve_manual=preserve_manual)
        if not res_job:
            continue
        updated_jobs += 1
        updated_scenes += cnt
    _schedule_idle_model_unload()
    return {"updated_jobs": updated_jobs, "updated_scenes": updated_scenes}


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def get_storage_summary() -> Dict[str, Any]:
    """Return disk footprint for outputs and link-download cache."""
    outputs_bytes = _dir_size_bytes(OUTPUTS_DIR)
    downloads_bytes = _dir_size_bytes(DOWNLOADS_DIR)
    download_count = sum(1 for p in DOWNLOADS_DIR.glob("*") if p.is_file()) if DOWNLOADS_DIR.exists() else 0
    return {
        "outputs_bytes": outputs_bytes,
        "downloads_bytes": downloads_bytes,
        "download_files": download_count,
    }


def cleanup_downloads_cache() -> Dict[str, Any]:
    """Remove cached original videos in data/downloads (processed outputs & library are unaffected)."""
    removed_files = 0
    freed_bytes = 0
    if DOWNLOADS_DIR.exists():
        for p in list(DOWNLOADS_DIR.iterdir()):
            if p.is_file():
                try:
                    sz = p.stat().st_size
                    p.unlink()
                    removed_files += 1
                    freed_bytes += sz
                except Exception as e:
                    logger.warning(f"Failed to remove cached download {p}: {e}")
    return {"removed_files": removed_files, "freed_bytes": freed_bytes}


def append_log(job_id: str, message: str):
    """Append a log message to the job."""
    with _lock:
        if job_id in _jobs:
            timestamp = datetime.now().strftime("%H:%M:%S")
            _jobs[job_id]["logs"].append(f"[{timestamp}] {message}")


def run_job(job_id: str):
    from .scene_detector import detect_scenes
    from .gif_exporter import export_all_scenes
    from .utils import (
        make_output_dir,
        get_report_filename,
        check_ffmpeg,
        sanitize_filename,
        begin_active_job_guard,
        end_active_job_guard,
    )
    from .speech_recognition import extract_audio, transcribe_audio, align_text_to_scenes, get_model_path, sherpa_onnx, clean_asr_text
    import traceback
    
    job = get_job(job_id)
    if not job:
        return
    job_guard = begin_active_job_guard()

    params = job["params"]
    videos = params.get("videos", [])
    if not videos:
        videos = [{"video_id": job["video_id"], "video_path": job["video_path"], "video_filename": params.get("video_filename", "video")}]

    gif_height = int(params.get("gif_height", 240))
    gif_fps = int(params.get("gif_fps", 8))
    threshold = float(params.get("threshold", 27.0))
    min_scene_len = float(params.get("min_scene_len", 0.5))
    detector_type = params.get("detector_type", "content")
    output_root = params.get("output_root", "")
    merge_reports = params.get("merge_reports", False)
    enable_asr = params.get("enable_asr", False)
    enable_visual_tagging = bool(params.get("enable_visual_tagging", True))
    asr_prompt = params.get("asr_prompt", "")
    asr_model = params.get("asr_model", "sensevoice")
    ocr_mode = params.get("ocr_mode", "phonetic")

    def log(msg):
        if is_job_cancelled(job_id):
            raise InterruptedError("已中止")
        append_log(job_id, msg)
        logger.info(f"[Job {job_id[:8]}] {msg}")
        try:
            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            with open(LOGS_DIR / "scenegif_runtime.log", "a", encoding="utf-8") as lf:
                lf.write(f"{datetime.now().strftime('%H:%M:%S')} [Job {job_id[:8]}] {msg}\n")
        except Exception:
            pass

    _last_pct = -1

    def set_progress(progress, message, stage_text=None, video_idx=0, quiet_log=False):
        nonlocal _last_pct
        if is_job_cancelled(job_id):
            raise InterruptedError("已中止")
        pct = max(_last_pct, min(100, int(progress)))
        _last_pct = pct
        clean_stage = stage_text or message
        update_job(
            job_id,
            progress=pct,
            message=message,
            progress_message=clean_stage,
            current_video_index=video_idx,
        )
        if not quiet_log:
            log(message)

    try:
        update_job(
            job_id,
            status=JobStatus.RUNNING,
            progress=0,
            message="🚀 引擎热身中，马上开剪...",
            progress_message="🚀 引擎热身中，马上开剪...",
            current_video_index=0,
        )
        if not check_ffmpeg():
            raise RuntimeError("FFmpeg 未找到，请安装 FFmpeg。")

        batch_output_dir = None
        if merge_reports and len(videos) > 0:
            batch_name = "合并报告_" + sanitize_filename(Path(videos[0]["video_filename"]).stem)
            batch_output_dir = make_output_dir(batch_name, output_root)
            update_job(job_id, output_dir=batch_output_dir)

        all_scenes_master = []
        total_scenes_count = 0
        video_jobs_map = {}

        for v_idx, v in enumerate(videos):
            video_path = v["video_path"]
            video_filename = v["video_filename"]
            safe_name = sanitize_filename(Path(video_filename).stem)
            
            if not Path(video_path).exists():
                log(f"⚠️ 视频文件不存在: {video_path}")
                continue

            # Determine collision-safe output directory
            v_uid = str(v.get("video_id") or job_id or "")
            output_dir = batch_output_dir if merge_reports else make_output_dir(video_filename, output_root, unique_hint=v_uid)
            if not merge_reports:
                update_job(job_id, output_dir=output_dir)
                
            # Create subfolders
            gifs_dir = os.path.join(output_dir, "gifs")
            frames_dir = os.path.join(output_dir, "frames")
            grids_dir = os.path.join(output_dir, "grids")
            os.makedirs(gifs_dir, exist_ok=True)
            os.makedirs(frames_dir, exist_ok=True)
            os.makedirs(grids_dir, exist_ok=True)

            log(f"正在处理视频 ({v_idx+1}/{len(videos)}): {safe_name}")

            n_videos = max(len(videos), 1)
            v_start = (v_idx / n_videos) * 100.0
            v_span = 100.0 / n_videos

            def set_video_pct(local_pct, stage_msg, quiet_log=True):
                pct = v_start + (max(0.0, min(99.0, float(local_pct))) / 100.0) * v_span
                set_progress(int(round(pct)), f"[{safe_name}] {stage_msg}", stage_text=stage_msg, video_idx=v_idx, quiet_log=quiet_log)

            # 1. Detect scenes (0% -> 12%)
            set_video_pct(1, "🎬 正在顺着画面找切点，定位分镜边界...", quiet_log=False)

            def scene_progress(current, total, msg):
                local_pct = (current / max(total, 1)) * 12.0
                set_video_pct(local_pct, f"🎬 拿放大镜逐帧找镜头切点 ({current}/{max(total, 1)})...", quiet_log=True)

            scenes = detect_scenes(
                video_path=video_path,
                threshold=threshold,
                min_scene_len_seconds=min_scene_len,
                detector_type=detector_type,
                progress_callback=scene_progress,
            )
            total_scenes_count += len(scenes)

            # 2. Export GIFs (12% -> 50%)
            set_video_pct(12, f"✂️ 检测到 {len(scenes)} 个分镜，开始切分镜 GIF (0/{max(len(scenes), 1)})...", quiet_log=False)

            def export_progress_msg(msg):
                log(f"[{safe_name}] {msg}")

            def export_overall_progress(current, total):
                local_pct = 12.0 + (current / max(total, 1)) * 38.0
                set_video_pct(local_pct, f"✂️ 手起刀落切分镜 GIF ({current}/{max(total, 1)})...", quiet_log=True)

            scene_results = export_all_scenes(
                video_path=video_path,
                scenes=scenes,
                output_dir=output_dir,  # We will update gif_exporter to use gifs_dir
                gif_height=gif_height,
                gif_fps=gif_fps,
                video_name=safe_name,
                progress_callback=export_progress_msg,
                overall_progress_callback=export_overall_progress,
                cancel_check=lambda: is_job_cancelled(job_id),
            )
            # Carry intra-shot VFX burst timestamps & non-destructive montage tags into scene_results
            for _src_sc, _dst_sc in zip(scenes, scene_results):
                if _src_sc.get("_vfx_peak_time") is not None:
                    _dst_sc["_vfx_peak_time"] = _src_sc["_vfx_peak_time"]
                    _dst_sc["_vfx_burst_score"] = _src_sc.get("_vfx_burst_score", 0.0)
                if _src_sc.get("montage_group"):
                    _dst_sc["is_montage"] = True
                    _dst_sc["montage_group"] = _src_sc["montage_group"]
                    _dst_sc["montage_run_len"] = _src_sc.get("montage_run_len", 0)
                    _dst_sc["montage_group_dur"] = _src_sc.get("montage_group_dur", 0.0)
                    _dst_sc["montage_pos"] = _src_sc.get("montage_pos", 0)

            # 3. Audio Event Classification + OCR Hotword Extraction + ASR + Fusion (50% -> 86%)
            audio_type = "unknown"
            audio_cls_info = None
            if enable_asr and sherpa_onnx is not None:
                ocr_map = {}
                aux_ocr_texts = []
                effective_hotwords = asr_prompt
                audio_path = os.path.join(output_dir, f"audio_{safe_name}.wav")
                from .utils import get_ffmpeg_path as get_ffmpeg, get_system_hardware_profile

                set_video_pct(51, "正在提取音轨并检测是否包含口播人声...", quiet_log=False)
                has_audio = extract_audio(video_path, audio_path, get_ffmpeg())
                skip_asr_and_fast_ocr = False
                if has_audio:
                    try:
                        from .audio_classifier import classify_audio_wav, is_audio_classifier_available
                        if is_audio_classifier_available():
                            cls_res = classify_audio_wav(audio_path)
                            audio_type = cls_res.get("audio_type", "unknown")
                            audio_cls_info = {
                                "audio_type": audio_type,
                                "is_music_only": bool(cls_res.get("is_music_only", False)),
                                "speech_score": cls_res.get("speech_score", 0.0),
                                "music_score": cls_res.get("music_score", 0.0),
                                "singing_score": cls_res.get("singing_score", 0.0),
                                "speech_frame_ratio": cls_res.get("speech_frame_ratio", 0.0),
                                "top_events": cls_res.get("top_events", [])[:3],
                            }
                            if cls_res.get("is_music_only"):
                                skip_asr_and_fast_ocr = True
                                log(
                                    f"[{safe_name}] 检测到纯音乐/唱歌音轨（音乐分 {cls_res.get('music_score', 0):.2f} / "
                                    f"口播分 {cls_res.get('speech_score', 0):.2f}），跳过语音口播识别并启用快速字幕探针"
                                )
                            elif audio_type == "silence":
                                skip_asr_and_fast_ocr = True
                                log(f"[{safe_name}] 检测到静音/环境音音轨（无明显口播），跳过语音识别并启用快速字幕探针")
                            else:
                                log(
                                    f"[{safe_name}] 音轨检测: {audio_type} "
                                    f"(口播 {cls_res.get('speech_score', 0):.2f} / 音乐 {cls_res.get('music_score', 0):.2f})"
                                )
                    except Exception as cls_err:
                        logger.warning(f"Audio event classification skipped: {cls_err}")

                try:
                    try:
                        from .subtitle_ocr import extract_subtitles_for_scenes, extract_hotwords_from_ocr
                        if skip_asr_and_fast_ocr:
                            set_video_pct(53, "纯音乐/无口播音轨，正在快速抽检画面是否存在内嵌字幕...", quiet_log=False)
                        else:
                            set_video_pct(52, "放大镜上线，开始检测画面字幕并提取热词...", quiet_log=False)

                        def ocr_progress(done, total):
                            local_pct = 52.0 + (done / max(total, 1)) * 15.0
                            is_milestone = (done == 1) or (done == total) or (done % 5 == 0)
                            set_video_pct(local_pct, f"逐帧提取字幕 & 热词 ({done}/{max(total, 1)})...", quiet_log=not is_milestone)

                        ocr_map = extract_subtitles_for_scenes(
                            video_path,
                            scene_results,
                            log_callback=log,
                            progress_callback=ocr_progress,
                            aux_out=aux_ocr_texts,
                            cancel_check=lambda: is_job_cancelled(job_id),
                            fast_probe_only=skip_asr_and_fast_ocr,
                        ) or {}
                        if not skip_asr_and_fast_ocr:
                            effective_hotwords = extract_hotwords_from_ocr(
                                ocr_map,
                                user_hotwords=asr_prompt,
                                aux_texts=aux_ocr_texts,
                            )
                            if effective_hotwords and effective_hotwords != (asr_prompt or "").strip():
                                log(f"[{safe_name}] 已提取画面高频词喂给语音识别热词: {effective_hotwords}")
                    except Exception as ocr_pre_err:
                        logger.warning(f"Pre-ASR OCR extraction skipped: {ocr_pre_err}")

                    if has_audio and skip_asr_and_fast_ocr:
                        # Pure singing / BGM / silence: do not run ASR (prevents garbled lyrics),
                        # but if the fast OCR probe found baked-in on-screen captions, apply them cleanly.
                        if ocr_map:
                            try:
                                from .subtitle_ocr import fuse_asr_and_ocr_for_scenes
                                improved_cnt = fuse_asr_and_ocr_for_scenes(
                                    scene_results,
                                    ocr_map,
                                    log_callback=log,
                                    hotwords=effective_hotwords,
                                    ocr_mode=ocr_mode,
                                    aux_texts=aux_ocr_texts,
                                )
                                log(f"[{safe_name}] 纯音乐视频检测到 {len(ocr_map)} 处画面字幕，已写入 {improved_cnt} 个分镜")
                            except Exception as ocr_music_err:
                                logger.warning(f"Music-only OCR apply failed: {ocr_music_err}")
                        else:
                            log(f"[{safe_name}] 纯音乐/唱歌视频且无内嵌字幕，已自动跳过口播识别与冗余 OCR（耗时极短）")
                        set_video_pct(85, "纯音乐/无口播视频处理完成，进入下一步...", quiet_log=True)
                    elif has_audio:
                        set_video_pct(68, "正在检测语音停顿切点并准备识别口播...", quiet_log=False)
                        try:
                            hw_profile = get_system_hardware_profile()
                            if asr_model == "qwen3_asr":
                                _stagger_release_before_heavy_asr(hw_profile["stagger_mode"])
                            model_path = get_model_path(model_type=asr_model)

                            def asr_progress(step, total_steps, hint=""):
                                if step <= 0:
                                    set_video_pct(69, "正在检测语音停顿切点...", quiet_log=True)
                                else:
                                    local_pct = 70.0 + (step / max(total_steps, 1)) * 13.0
                                    detail = f" ({hint})" if hint else ""
                                    set_video_pct(local_pct, f"正在逐句识别口播台词{detail}...", quiet_log=True)

                            asr_result = transcribe_audio(
                                audio_path,
                                model_path,
                                asr_model,
                                initial_prompt=effective_hotwords,
                                progress_callback=asr_progress,
                            )

                            # Unpack the result dict (new format) or fall back to list (legacy)
                            if isinstance(asr_result, dict):
                                segments = asr_result.get("segments", [])
                            else:
                                segments = asr_result

                            # Detailed diagnostic: log every segment the ASR returned
                            log(f"[{safe_name}] AI 共识别出 {len(segments)} 段文字：")
                            for si, seg in enumerate(segments):
                                log(f"  第{si+1}段 [{seg['start']:.1f}s-{seg['end']:.1f}s]: {seg['text']}")

                            set_video_pct(84, "正在对齐语音与画面字幕并互相纠错...", quiet_log=False)
                            align_text_to_scenes(asr_result, scene_results)

                            # === 3.5 Baidu PP-OCRv5 字幕对齐与纠错融合（无字幕时亦走双ASR+LLM校验） ===
                            try:
                                from .subtitle_ocr import fuse_asr_and_ocr_for_scenes
                                improved_cnt = fuse_asr_and_ocr_for_scenes(
                                    scene_results,
                                    ocr_map or {},
                                    log_callback=log,
                                    hotwords=effective_hotwords,
                                    ocr_mode=ocr_mode,
                                    aux_texts=aux_ocr_texts,
                                )
                                if ocr_map:
                                    log(f"[{safe_name}] 百度 PP-OCRv5 字幕校准完成（提取 {len(ocr_map)} 处有效字幕，优化/纠错 {improved_cnt} 个分镜）")
                                elif improved_cnt > 0:
                                    log(f"[{safe_name}] 无屏幕字幕，已启用双语音模型与本地文本模型协同校验（优化 {improved_cnt} 个分镜）")
                            except Exception as ocr_err:
                                logger.warning(f"Subtitle OCR fusion skipped or failed: {ocr_err}")
                                try:
                                    from .subtitle_ocr import dedup_cross_scene_text
                                    dedup_cross_scene_text(scene_results, log_callback=log)
                                except Exception:
                                    pass

                            # Refresh precise word-level golden-3s hook text after OCR/ASR polish
                            try:
                                from .speech_recognition import slice_text_by_ratio
                                for _sc in scene_results:
                                    _st = float(_sc.get("start") or 0.0)
                                    _et = float(_sc.get("end") or (_st + float(_sc.get("duration") or 0.0)))
                                    if _st < 3.0 and (_sc.get("text") or "").strip():
                                        if _et <= 3.1:
                                            _sc["hook_3s_text"] = (_sc.get("text") or "").strip()
                                        else:
                                            _r = _sc.get("hook_3s_ratio")
                                            if _r is None:
                                                _r = (3.0 - _st) / max(0.2, _et - _st)
                                            _sc["hook_3s_text"] = "" if float(_r) <= 0.0 else slice_text_by_ratio(_sc.get("text") or "", float(_r))
                            except Exception:
                                pass

                            # === 生成独立文案文本文件 ===
                            try:
                                txt_path = os.path.join(output_dir, f"文案_{safe_name}.txt")
                                with open(txt_path, "w", encoding="utf-8") as f:
                                    f.write(f"视频名称: {video_filename}\n")
                                    f.write(f"识别时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
                                    f.write(f"识别模型: {asr_model} + 百度 PP-OCRv5 字幕校准\n")
                                    f.write("=" * 50 + "\n\n")

                                    f.write("【带时间轴版本】\n\n")
                                    for s_item in scene_results:
                                        start = s_item.get("start", 0)
                                        end = s_item.get("end", 0)
                                        text = clean_asr_text(s_item.get("text", ""))
                                        if text:
                                            mins_s = int(start) // 60
                                            secs_s = int(start) % 60
                                            mins_e = int(end) // 60
                                            secs_e = int(end) % 60
                                            f.write(f"[{mins_s:02d}:{secs_s:02d} - {mins_e:02d}:{secs_e:02d}] {text}\n")

                                    f.write("\n" + "=" * 50 + "\n\n")
                                    f.write("【完整文案（去时间轴）】\n\n")
                                    full_text = " ".join(
                                        clean_asr_text(s_item.get("text", ""))
                                        for s_item in scene_results
                                        if clean_asr_text(s_item.get("text", ""))
                                    )
                                    f.write(full_text + "\n")
                                log(f"[{safe_name}] 文案文件已生成: 文案_{safe_name}.txt")
                            except Exception as txt_err:
                                log(f"[{safe_name}] 文案文件生成失败: {str(txt_err)}")
                            # === END 文案文件 ===

                            # Log how text was distributed to scenes
                            scenes_with_text = sum(1 for s in scene_results if s.get('text', '').strip())
                            log(f"[{safe_name}] {len(segments)} 段台词已分配到 {scenes_with_text}/{len(scene_results)} 个分镜中。")

                            if not segments:
                                log(f"[{safe_name}] 语音识别完成，但未能提取到任何有效台词（可能视频太短、无清晰人声或全为背景音）。")
                        except Exception as e:
                            err_details = traceback.format_exc()
                            log(f"[{safe_name}] 语音识别失败: {str(e)}")
                            try:
                                LOGS_DIR.mkdir(parents=True, exist_ok=True)
                                with open(LOGS_DIR / f"scenegif_asr_error_{safe_name}.log", "w", encoding="utf-8") as f:
                                    f.write(err_details)
                            except Exception:
                                pass
                    else:
                        audio_type = "no_audio"
                        log(f"[{safe_name}] 视频未检测到音轨，直接使用画面字幕提取结果...")
                        if ocr_map:
                            try:
                                from .subtitle_ocr import fuse_asr_and_ocr_for_scenes
                                fuse_asr_and_ocr_for_scenes(scene_results, ocr_map, log_callback=log)
                            except Exception as ocr_err:
                                logger.warning(f"No-audio OCR fusion failed: {ocr_err}")
                finally:
                    if os.path.exists(audio_path):
                        try:
                            os.remove(audio_path)
                        except Exception:
                            pass
            elif enable_asr and sherpa_onnx is None:
                log(f"[{safe_name}] 严重错误: AI 语音引擎未安装或加载失败！请检查运行库。")
            else:
                log(f"[{safe_name}] 未启用语音文案提取。")

            # 3.8 Local AI Visual + Script Auto-Tagging (86% -> 92%, GPU Metal/Vulkan preferred -> ONNX CPU fallback)
            try:
                from .visual_tagger import tag_scenes_batch

                if not enable_visual_tagging:
                    log(f"[{safe_name}] 已关闭「画面智能打标」，跳过本地 AI 画面标签识别（后续可在首页随时一键重打标）")
                    if enable_asr:
                        tagged_cnt = tag_scenes_batch(scene_results, force=True, enable_visual=False)
                        if tagged_cnt > 0:
                            log(f"[{safe_name}] 已零耗时补充纯文案标签（{tagged_cnt}/{len(scene_results)} 个分镜）")
                else:
                    from .local_qwen35_gpu import (
                        get_qwen35_gpu_engine,
                        get_qwen35_gpu_load_error,
                        is_qwen35_gpu_available,
                    )

                    active_engine_label = ""
                    qwen35_ready = False
                    qwen35_err = ""

                    if is_qwen35_gpu_available():
                        gpu_eng = get_qwen35_gpu_engine()
                        if gpu_eng is not None and gpu_eng.has_vision():
                            qwen35_ready = True
                            active_engine_label = f"本地 {gpu_eng.model_display_name} GPU ({gpu_eng.backend_label})"
                        else:
                            qwen35_err = get_qwen35_gpu_load_error()
                            if qwen35_err:
                                log(f"[{safe_name}] GPU 视觉引擎启动未就绪（{qwen35_err}），自动回退至本地 CPU 模式")

                    if not qwen35_ready:
                        from .local_qwen35 import get_qwen35_engine, get_qwen35_load_error
                        qwen35_eng = get_qwen35_engine()
                        qwen35_err = get_qwen35_load_error() or qwen35_err
                        if qwen35_eng is not None:
                            qwen35_ready = True
                            active_engine_label = "本地 Qwen3.5 (CPU)"

                    if not qwen35_ready:
                        err_hint = f"（原因: {qwen35_err}）" if qwen35_err else ""
                        log(f"[{safe_name}] 警告：本地 Qwen3.5-0.8B 加载失败{err_hint}，已降级为关键词规则打标")
                        set_video_pct(86, "本地 Qwen3.5 未就绪，已降级为关键词规则打标...", quiet_log=True)
                    else:
                        set_video_pct(86, f"{active_engine_label} 正在结合画面与文案打标...", quiet_log=False)

                    def tag_progress(done, total):
                        local_pct = 86.0 + (done / max(total, 1)) * 4.0
                        label = f"{active_engine_label} 正在打标" if qwen35_ready else "关键词规则打标"
                        set_video_pct(local_pct, f"{label} ({done}/{max(total, 1)})...", quiet_log=True)

                    tagged_cnt = tag_scenes_batch(
                        scene_results,
                        force=True,
                        progress_callback=tag_progress,
                        enable_visual=True,
                        video_path=video_path,
                    )
                    vfx_found = [f"#{s.get('index')} {s.get('vfx_tag')}" for s in scene_results if s.get("vfx_tag")]
                    if qwen35_ready:
                        if tagged_cnt > 0:
                            vfx_hint = f"，并识别到 {len(vfx_found)} 处镜头特效（{'、'.join(vfx_found[:4])}）" if vfx_found else ""
                            log(f"[{safe_name}] {active_engine_label} 自动打标完成（已为 {tagged_cnt}/{len(scene_results)} 个分镜结合画面与文案贴上标签{vfx_hint}）")
                    else:
                        log(f"[{safe_name}] 已降级为关键词规则打标（仅匹配 {tagged_cnt}/{len(scene_results)} 个分镜，请检查 Qwen3.5 模型或运行库）")
            except InterruptedError:
                raise
            except Exception as tag_err:
                logger.warning(f"Visual auto-tagging skipped: {tag_err}")

            # 4. Generate WebP Grid (93%)
            set_video_pct(93, "🖼️ 给全部分镜拍一张动态九宫格大合照...", quiet_log=False)
            from backend.gif_exporter import generate_webp_grid
            valid_gif_paths = []
            seen = set()
            for s in scene_results:
                p = s.get("gif_path")
                if p and p not in seen and os.path.exists(p):
                    seen.add(p)
                    valid_gif_paths.append(p)
            
            webp_path = generate_webp_grid(valid_gif_paths, output_dir, duration=5, fps=gif_fps)
            if webp_path:
                # Move to grids_dir
                new_webp_path = os.path.join(grids_dir, os.path.basename(webp_path))
                if os.path.exists(webp_path):
                    shutil.move(webp_path, new_webp_path)
            
            # Inject video name & per-video scene index for multi-sheet merging
            for local_si, s in enumerate(scene_results, start=1):
                s["_video_name"] = safe_name
                s["_video_scene_index"] = s.get("index") or local_si
                
            all_scenes_master.extend(scene_results)

            # 5. 将原视频保留一份到输出目录，确认拷贝完整一致后再清理 uploads 临时文件
            saved_video_copy = ""
            try:
                if os.path.exists(video_path):
                    ext = Path(video_path).suffix or ".mp4"
                    target_video_copy = os.path.join(output_dir, f"{safe_name}{ext}")
                    src_abs = os.path.abspath(video_path)
                    dst_abs = os.path.abspath(target_video_copy)
                    src_size = os.path.getsize(video_path)
                    if src_abs != dst_abs:
                        if os.path.exists(target_video_copy) and os.path.getsize(target_video_copy) != src_size:
                            short_tag = str(v.get("video_id") or job_id or uuid.uuid4().hex)[:6]
                            target_video_copy = os.path.join(output_dir, f"{safe_name}_{short_tag}{ext}")
                        if not os.path.exists(target_video_copy):
                            shutil.copy2(video_path, target_video_copy)
                    if os.path.exists(target_video_copy) and os.path.getsize(target_video_copy) == src_size:
                        saved_video_copy = target_video_copy
                        if src_abs != os.path.abspath(target_video_copy):
                            # Windows WebView2 / AV scanners can briefly hold a handle; retry unlink cleanly
                            for _rm_try in range(4):
                                try:
                                    os.remove(video_path)
                                    break
                                except PermissionError:
                                    if _rm_try < 3:
                                        time.sleep(0.18)
                                    else:
                                        raise
                        log(f"[{safe_name}] 🎬 已保存原视频至结果目录并清理临时缓存")
            except Exception as clean_err:
                logger.warning(f"Failed to copy/remove temp uploaded video {video_path}: {clean_err}")

            # If NOT merging, generate Excel report individually
            if not merge_reports:
                set_video_pct(96, "📊 正在装订 Excel 分镜表格...", quiet_log=False)
                from backend.excel_report import generate_excel_report
                generate_excel_report(safe_name, scene_results, output_dir)
                
                v_job_id = job_id if len(videos) == 1 else str(uuid.uuid4())
                video_jobs_map[v.get("video_id", f"v_{v_idx}")] = v_job_id

                final_v_path = saved_video_copy or video_path
                v_origin_iso = _resolve_video_origin_iso(
                    final_v_path,
                    v.get("social_metrics") or {},
                    video_filename or "",
                )
                v_job_payload = {
                    "job_id": v_job_id,
                    "parent_job_id": job_id,
                    "video_id": v.get("video_id"),
                    "video_filename": video_filename,
                    "video_path": final_v_path,
                    "video_fingerprint": job_store.compute_file_fingerprint(final_v_path),
                    "output_dir": output_dir,
                    "scenes": scene_results,
                    "scene_count": len(scene_results),
                    "audio_type": audio_type,
                    "audio_info": audio_cls_info,
                    "social_metrics": v.get("social_metrics") or {},
                    "status": JobStatus.COMPLETED,
                    "progress": 100,
                    "progress_message": "完成",
                    "created_at": v_origin_iso,
                }
                with _lock:
                    _jobs[v_job_id] = v_job_payload
                save_job_to_disk(v_job_id)

        # After all videos finish
        if not merge_reports:
            if is_job_cancelled(job_id):
                raise InterruptedError("已中止")
            update_job(job_id,
                       status=JobStatus.COMPLETED,
                       progress=100,
                       message="🎉 全部分镜拆解完毕，可以开冲工作台啦！",
                       progress_message="🎉 全部分镜拆解完毕，可以开冲工作台啦！",
                       video_jobs=video_jobs_map,
                       scenes=scene_results if len(videos) == 1 else all_scenes_master,
                       audio_type=audio_type if len(videos) == 1 else None,
                       audio_info=audio_cls_info if len(videos) == 1 else None,
                       output_dir=output_dir if len(videos) == 1 else (batch_output_dir or output_dir),
                       video_filename=video_filename if len(videos) == 1 else "全部视频合并报告"
            )
            save_job_to_disk(job_id)

        # If Merging, generate one master multi-sheet Excel report at the end (1 video = 1 worksheet)
        if merge_reports and all_scenes_master:
            set_progress(96, "📊 正在装订多工作表总分镜表格（每视频独立子表）...", stage_text="📊 正在装订多工作表总分镜表格（每视频独立子表）...")
            from backend.excel_report import generate_excel_report
            generate_excel_report("全部视频合并报告", all_scenes_master, batch_output_dir, is_merged=True)
            
            update_payload = {
                "status": JobStatus.COMPLETED,
                "progress": 100,
                "message": "🎉 全部分镜拆解完毕，可以开冲工作台啦！",
                "progress_message": "🎉 全部分镜拆解完毕，可以开冲工作台啦！",
                "output_dir": batch_output_dir,
                "scenes": all_scenes_master,
                "scene_count": total_scenes_count,
                "video_filename": "全部视频合并报告",
                "video_jobs": video_jobs_map
            }
            update_job(job_id, **update_payload)
            save_job_to_disk(job_id)
            
        elif merge_reports:
            # Merging, but no valid scenes?
            update_job(
                job_id,
                status=JobStatus.COMPLETED,
                progress=100,
                message="🎉 处理完成！",
                progress_message="🎉 处理完成！",
                video_jobs=video_jobs_map,
            )
            save_job_to_disk(job_id)

    except InterruptedError:
        logger.info(f"Job {job_id} was cancelled by user.")
        # Clean up incomplete output directory and remove job record so it never pollutes history
        with _lock:
            out_dir = _jobs.get(job_id, {}).get("output_dir")
            if job_id in _jobs:
                del _jobs[job_id]
        if out_dir and os.path.exists(out_dir):
            try:
                shutil.rmtree(out_dir, ignore_errors=True)
            except Exception:
                pass
    except Exception as e:
        err_msg = str(e)
        err_details = traceback.format_exc()
        logger.error(f"Job {job_id} failed: {err_details}")
        update_job(job_id, status=JobStatus.FAILED, error=err_msg, message=f"失败: {err_msg}")
        try:
            append_log(job_id, f"任务失败: {err_msg}")
        except Exception:
            pass
    finally:
        end_active_job_guard(job_guard)
        # 确保任何遗留的上传临时文件均被清理（即使任务异常中止）
        for v in videos:
            vp = v.get("video_path")
            if vp and os.path.exists(vp):
                try:
                    os.remove(vp)
                except Exception:
                    pass
        _schedule_idle_model_unload()

def start_job_thread(job_id: str):
    _cancel_idle_model_unload()
    threading.Thread(target=run_job, args=(job_id,), daemon=True).start()

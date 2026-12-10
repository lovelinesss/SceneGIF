"""
Job manager: tracks background processing jobs in memory.
"""
import gc
import os
import sys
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

DATA_DIR = BASE_DIR / "data"
JOBS_DIR = DATA_DIR / "jobs"
OUTPUTS_DIR = DATA_DIR / "outputs"
DOWNLOADS_DIR = DATA_DIR / "downloads"
LOGS_DIR = DATA_DIR / "logs"
DELETED_JOBS_FILE = DATA_DIR / "deleted_jobs.json"
JOBS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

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

def _load_deleted_keys() -> set:
    """Load blacklist of deleted job IDs and folder names."""
    if not DELETED_JOBS_FILE.exists():
        return set()
    try:
        with open(DELETED_JOBS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return set(data)
    except Exception:
        pass
    return set()

def _add_deleted_keys(keys: List[str]):
    """Add job IDs and folder paths to persistent blacklist."""
    existing = _load_deleted_keys()
    for k in keys:
        if k:
            existing.add(str(k).strip())
    try:
        with open(DELETED_JOBS_FILE, "w", encoding="utf-8") as f:
            json.dump(list(existing), f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save deleted jobs: {e}")


def _remove_deleted_keys(keys: List[str]):
    """Remove folder paths/names from blacklist when a video with the same name is re-analyzed."""
    existing = _load_deleted_keys()
    changed = False
    for k in keys:
        s = str(k).strip()
        if s in existing:
            existing.discard(s)
            changed = True
    if changed:
        try:
            with open(DELETED_JOBS_FILE, "w", encoding="utf-8") as f:
                json.dump(list(existing), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Failed to update deleted jobs: {e}")


# In-memory job store: job_id -> job_dict
_jobs: Dict[str, Dict] = {}
_lock = threading.Lock()


class JobStatus:
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


def save_job_to_disk(job_id: str):
    """Save job data to disk in data/jobs/ and output_dir/scenes.json."""
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return
        job_data = dict(job)

    # 1. Save to data/jobs/{job_id}.json
    try:
        job_file = JOBS_DIR / f"{job_id}.json"
        with open(job_file, "w", encoding="utf-8") as f:
            json.dump(job_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save job {job_id} to disk: {e}")

    # 2. Save scenes.json inside output_dir
    output_dir = job_data.get("output_dir")
    if output_dir:
        out_p = Path(output_dir).resolve()
        _remove_deleted_keys([job_id, str(output_dir), str(out_p), out_p.name])
    if output_dir and os.path.exists(output_dir):
        try:
            scenes_file = Path(output_dir) / "scenes.json"
            with open(scenes_file, "w", encoding="utf-8") as f:
                json.dump({
                    "job_id": job_id,
                    "video_filename": job_data.get("video_filename", ""),
                    "output_dir": output_dir,
                    "scene_count": job_data.get("scene_count", len(job_data.get("scenes", []))),
                    "scenes": job_data.get("scenes", []),
                    "created_at": job_data.get("created_at", datetime.now().isoformat())
                }, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Failed to save scenes.json in {output_dir}: {e}")
    global _history_cache
    _history_cache = None


def scan_output_folder_to_job(folder_path: Path) -> Optional[Dict]:
    """Reconstruct a job from an existing output folder if scenes.json is missing."""
    scenes_json_path = folder_path / "scenes.json"
    if scenes_json_path.exists():
        try:
            with open(scenes_json_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    gifs_dir = folder_path / "gifs"
    frames_dir = folder_path / "frames"
    
    gif_files = sorted(list(gifs_dir.glob("*.gif"))) if gifs_dir.exists() else sorted(list(folder_path.glob("*.gif")))
    if not gif_files:
        return None

    video_name = folder_path.name.replace("_分镜GIF", "")
    scenes = []
    for idx, gif_p in enumerate(gif_files):
        scene_idx = idx + 1
        frame_p = ""
        for ext in [".jpg", ".png", ".jpeg"]:
            if frames_dir.exists():
                candidate = frames_dir / f"{gif_p.stem}{ext}"
                if candidate.exists():
                    frame_p = str(candidate)
                    break
            if not frame_p:
                candidate = folder_path / f"{gif_p.stem}{ext}"
                if candidate.exists():
                    frame_p = str(candidate)
                    break

        webp_p = ""
        if gifs_dir.exists():
            candidate_webp = gifs_dir / f"{gif_p.stem}.webp"
            if candidate_webp.exists():
                webp_p = str(candidate_webp)
        if not webp_p:
            candidate_webp = folder_path / f"{gif_p.stem}.webp"
            if candidate_webp.exists():
                webp_p = str(candidate_webp)

        scenes.append({
            "index": scene_idx,
            "start": round(idx * 3.0, 1),
            "end": round((idx + 1) * 3.0, 1),
            "duration": 3.0,
            "gif_path": str(gif_p),
            "webp_path": webp_p or str(gif_p),
            "frame_path": frame_p or str(gif_p),
            "text": "",
            "golden_quote": ""
        })

    job_id = f"hist_{abs(hash(str(folder_path)))}"
    created_time = datetime.fromtimestamp(folder_path.stat().st_mtime).isoformat()
    
    job_data = {
        "job_id": job_id,
        "video_filename": video_name + ".mp4",
        "output_dir": str(folder_path),
        "scene_count": len(scenes),
        "scenes": scenes,
        "status": JobStatus.COMPLETED,
        "progress": 100,
        "progress_message": "完成",
        "created_at": created_time
    }
    
    try:
        with open(scenes_json_path, "w", encoding="utf-8") as f:
            json.dump(job_data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    return job_data


def get_job(job_id: str) -> Optional[Dict]:
    """Get job by ID, falling back to disk or output scan."""
    with _lock:
        if job_id in _jobs:
            return dict(_jobs[job_id])
    
    # Try data/jobs/{job_id}.json
    job_file = JOBS_DIR / f"{job_id}.json"
    if job_file.exists():
        try:
            with open(job_file, "r", encoding="utf-8") as f:
                job_data = json.load(f)
                with _lock:
                    _jobs[job_id] = job_data
                return dict(job_data)
        except Exception as e:
            logger.error(f"Failed to read {job_file}: {e}")

    # Try scanning output directories
    if OUTPUTS_DIR.exists():
        for d in OUTPUTS_DIR.iterdir():
            if d.is_dir():
                sj = d / "scenes.json"
                if sj.exists():
                    try:
                        with open(sj, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            if data.get("job_id") == job_id:
                                with _lock:
                                    _jobs[job_id] = data
                                return dict(data)
                    except Exception:
                        pass
                elif f"hist_{abs(hash(str(d)))}" == job_id:
                    data = scan_output_folder_to_job(d)
                    if data:
                        with _lock:
                            _jobs[job_id] = data
                        return dict(data)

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
    """Return all completed jobs summary sorted by created_at desc."""
    global _history_cache
    if _history_cache is not None:
        return list(_history_cache)
    deleted_keys = _load_deleted_keys()
    jobs_map = {}

    # 1. Memory jobs
    with _lock:
        for jid, job in _jobs.items():
            if jid in deleted_keys:
                continue
            if job.get("status") == JobStatus.COMPLETED and job.get("scenes"):
                out_dir = job.get("output_dir", "")
                if out_dir in deleted_keys or Path(out_dir).name in deleted_keys:
                    continue
                jobs_map[jid] = {
                    "job_id": jid,
                    "video_filename": job.get("video_filename") or "视频",
                    "scene_count": job.get("scene_count", len(job.get("scenes", []))),
                    "output_dir": out_dir,
                    "created_at": job.get("created_at", ""),
                    "search_text": _build_job_search_text(job.get("scenes", [])),
                }

    # 2. Disk jobs in data/jobs/
    if JOBS_DIR.exists():
        for f in JOBS_DIR.glob("*.json"):
            try:
                jid = f.stem
                if jid in deleted_keys:
                    continue
                with open(f, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    actual_jid = data.get("job_id") or jid
                    if actual_jid in deleted_keys:
                        continue
                    out_dir = data.get("output_dir", "")
                    if out_dir in deleted_keys or Path(out_dir).name in deleted_keys:
                        continue
                    if data.get("status") == JobStatus.COMPLETED and data.get("scenes"):
                        if actual_jid not in jobs_map:
                            jobs_map[actual_jid] = {
                                "job_id": actual_jid,
                                "video_filename": data.get("video_filename") or "视频",
                                "scene_count": data.get("scene_count", len(data.get("scenes", []))),
                                "output_dir": out_dir,
                                "created_at": data.get("created_at", ""),
                                "search_text": _build_job_search_text(data.get("scenes", [])),
                            }
            except Exception:
                pass

    # 3. Output directories scan
    if OUTPUTS_DIR.exists():
        for d in OUTPUTS_DIR.iterdir():
            if not d.is_dir():
                continue
            if str(d) in deleted_keys or d.name in deleted_keys:
                continue
            sj = d / "scenes.json"
            if sj.exists():
                try:
                    with open(sj, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                        jid = data.get("job_id")
                        if jid and jid in deleted_keys:
                            continue
                        if jid and jid not in jobs_map and data.get("scenes"):
                            jobs_map[jid] = {
                                "job_id": jid,
                                "video_filename": data.get("video_filename") or d.name.replace("_分镜GIF", ""),
                                "scene_count": data.get("scene_count", len(data.get("scenes", []))),
                                "output_dir": str(d),
                                "created_at": data.get("created_at", ""),
                                "search_text": _build_job_search_text(data.get("scenes", [])),
                            }
                except Exception:
                    pass
            else:
                data = scan_output_folder_to_job(d)
                if data:
                    jid = data.get("job_id")
                    if jid and jid not in deleted_keys and jid not in jobs_map:
                        jobs_map[jid] = {
                            "job_id": jid,
                            "video_filename": data.get("video_filename", ""),
                            "scene_count": data.get("scene_count", 0),
                            "output_dir": str(d),
                            "created_at": data.get("created_at", ""),
                            "search_text": _build_job_search_text(data.get("scenes", [])),
                        }

    # Sort by created_at desc and deduplicate by output_dir (keep newest run when same video is re-analyzed)
    sorted_jobs = sorted(jobs_map.values(), key=lambda x: x.get("created_at", ""), reverse=True)
    deduped_jobs = []
    seen_dirs = set()
    for j in sorted_jobs:
        od = j.get("output_dir", "")
        if od:
            if not os.path.exists(od):
                continue
            norm_od = str(Path(od).resolve())
            if norm_od in seen_dirs:
                continue
            seen_dirs.add(norm_od)
        deduped_jobs.append(j)
    _history_cache = deduped_jobs
    return list(deduped_jobs)


def delete_job(job_id: str, delete_files: bool = True) -> bool:
    """Delete a job record from memory, disk, and output directory."""
    global _history_cache
    _history_cache = None
    job_data = get_job(job_id)
    out_dir = job_data.get("output_dir") if job_data else None

    deleted_keys = [str(job_id)]

    # 1. Remove from in-memory cache
    with _lock:
        if job_id in _jobs:
            del _jobs[job_id]

    # 2. Delete job JSON in data/jobs/
    job_file = JOBS_DIR / f"{job_id}.json"
    if job_file.exists():
        try:
            job_file.unlink()
        except Exception as e:
            logger.error(f"Failed to delete job file {job_file}: {e}")

    # 3. Output directory & files
    if out_dir:
        out_p = Path(out_dir).resolve()
        deleted_keys.append(out_p.name)
        deleted_keys.append(str(out_p))
        if out_p.exists() and out_p.is_dir():
            if delete_files:
                try:
                    shutil.rmtree(out_p)
                except Exception as e:
                    logger.error(f"Failed to rmtree {out_p}: {e}")
                    # Fallback: at least remove scenes.json
                    sj = out_p / "scenes.json"
                    if sj.exists():
                        try:
                            sj.unlink()
                        except Exception:
                            pass
            else:
                sj = out_p / "scenes.json"
                if sj.exists():
                    try:
                        sj.unlink()
                    except Exception:
                        pass

    # 4. Record to persistent deleted blacklist
    _add_deleted_keys(deleted_keys)
    return True


def create_job(video_id: str, video_path: str, params: Dict) -> str:
    """Create a new job and return job_id."""
    job_id = str(uuid.uuid4())
    video_filename = params.get("video_filename")
    if not video_filename and params.get("videos"):
        video_filename = params["videos"][0].get("video_filename")
    if not video_filename:
        video_filename = Path(video_path).name

    with _lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "video_id": video_id,
            "video_path": video_path,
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
            "created_at": datetime.now().isoformat(),
            "error": None,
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

    # Pass 1: rename files that need index changes to temporary names to avoid collisions
    temp_moves = []
    for new_idx, s in enumerate(scenes, start=1):
        old_idx = s.get("index", new_idx)
        s["index"] = new_idx
        s["updated_at"] = now_ts

        if old_idx != new_idx and output_dir and os.path.exists(output_dir):
            for key, filename_key, subdir, ext in [
                ("gif_path", "gif_filename", "gifs", ".gif"),
                ("webp_path", "webp_filename", "gifs", ".webp"),
                ("frame_path", "frame_filename", "frames", ".jpg"),
            ]:
                old_p = s.get(key)
                if old_p and os.path.exists(old_p):
                    old_path_obj = Path(old_p)
                    actual_ext = old_path_obj.suffix or ext
                    stem_prefix = s.get("_video_name") or safe_name
                    new_filename = f"{stem_prefix}_{new_idx:03d}{actual_ext}"
                    new_path_obj = old_path_obj.parent / new_filename
                    if old_path_obj != new_path_obj:
                        tmp_path_obj = old_path_obj.parent / f"_renaming_{now_ts}_{new_idx:03d}{actual_ext}"
                        try:
                            os.rename(old_path_obj, tmp_path_obj)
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

        # 1. Concatenate GIF & WebP animations using FFmpeg
        gif_a = scene_a.get("gif_path")
        gif_b = scene_b.get("gif_path")
        webp_a = scene_a.get("webp_path") or gif_a
        webp_b = scene_b.get("webp_path") or gif_b

        if gif_a and gif_b and os.path.exists(gif_a) and os.path.exists(gif_b):
            try:
                ffmpeg = get_ffmpeg_path()
                with tempfile.TemporaryDirectory() as tmp_dir:
                    tmp_gif = os.path.join(tmp_dir, "merged.gif")
                    tmp_webp = os.path.join(tmp_dir, "merged.webp")
                    fc = "[0:v][1:v]concat=n=2:v=1:a=0,split=3[v1][v2][v3];[v1]palettegen[pal];[v2][pal]paletteuse[out_gif]"
                    cmd = [
                        ffmpeg, "-y",
                        "-i", str(gif_a),
                        "-i", str(gif_b),
                        "-filter_complex", fc,
                        "-map", "[out_gif]", str(tmp_gif),
                        "-map", "[v3]", "-vcodec", "libwebp", "-lossless", "0", "-qscale", "75", "-loop", "0", "-an", str(tmp_webp)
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
                    if res.returncode == 0 and os.path.exists(tmp_gif):
                        shutil.copy2(tmp_gif, gif_a)
                        if scene_a.get("webp_path") and os.path.exists(tmp_webp):
                            shutil.copy2(tmp_webp, scene_a["webp_path"])
                    else:
                        logger.warning(f"FFmpeg concat failed when merging scenes: {res.stderr}")
            except Exception as e:
                logger.error(f"Error concatenating scene GIFs: {e}")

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

        # 4. Remove scene_b's redundant media files from disk
        for fkey in ("gif_path", "webp_path", "frame_path"):
            fp = scene_b.get(fkey)
            if fp and os.path.exists(fp) and fp != scene_a.get(fkey):
                try:
                    os.remove(fp)
                except Exception:
                    pass

        # 5. Remove scene_b from list and re-index/rename sequentially
        scenes.pop(idx_b)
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
        for fkey in ("gif_path", "webp_path", "frame_path"):
            fp = removed_scene.get(fkey)
            if fp and os.path.exists(fp):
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


def auto_tag_job_scenes(job_id: str, force: bool = True) -> Optional[Dict]:
    """Run Chinese-CLIP visual + script auto-tagging on all scenes of a job and persist."""
    from .visual_tagger import tag_scenes_batch
    _cancel_idle_model_unload()
    job = get_job(job_id)
    if not job or "scenes" not in job:
        return None
    with _lock:
        job = _jobs.get(job_id, job)
        scenes = job.get("scenes", [])
        tag_scenes_batch(scenes, force=force)
        _jobs[job_id] = job
    _sync_job_reports_and_disk(job_id, regenerate_grid=False)
    _schedule_idle_model_unload()
    return get_job(job_id)


def batch_delete_jobs(job_ids: List[str], delete_files: bool = True) -> int:
    """Delete multiple history jobs and return number of deleted records."""
    deleted = 0
    for jid in job_ids or []:
        if jid and delete_job(str(jid), delete_files=delete_files):
            deleted += 1
    return deleted


def batch_auto_tag_jobs(job_ids: List[str]) -> Dict[str, int]:
    """Re-run calibrated AI visual + script auto-tagging across multiple saved jobs."""
    from .visual_tagger import tag_scenes_batch
    _cancel_idle_model_unload()
    updated_jobs = 0
    updated_scenes = 0
    for jid in job_ids or []:
        job = get_job(str(jid))
        if not job or not job.get("scenes"):
            continue
        with _lock:
            job = _jobs.get(str(jid), job)
            cnt = tag_scenes_batch(job.get("scenes", []), force=True)
            _jobs[str(jid)] = job
        _sync_job_reports_and_disk(str(jid), regenerate_grid=False)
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

            # Determine output directory
            output_dir = batch_output_dir if merge_reports else make_output_dir(video_filename, output_root)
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

            # 3.8 Local AI Visual + Script Auto-Tagging (86% -> 92%, 100% local Qwen3.5-0.8B)
            try:
                from .local_qwen35 import get_qwen35_engine, get_qwen35_load_error
                from .visual_tagger import tag_scenes_batch

                qwen35_eng = get_qwen35_engine()
                qwen35_err = get_qwen35_load_error()
                if qwen35_eng is None:
                    err_hint = f"（原因: {qwen35_err}）" if qwen35_err else ""
                    log(f"[{safe_name}] 警告：本地 Qwen3.5-0.8B 加载失败{err_hint}，已降级为关键词规则打标")
                    set_video_pct(86, "本地 Qwen3.5 未就绪，已降级为关键词规则打标...", quiet_log=True)
                else:
                    set_video_pct(86, "本地 Qwen3.5 正在结合画面与文案打标...", quiet_log=False)

                def tag_progress(done, total):
                    local_pct = 86.0 + (done / max(total, 1)) * 4.0
                    label = "本地 Qwen3.5 正在打标" if qwen35_eng is not None else "关键词规则打标"
                    set_video_pct(local_pct, f"{label} ({done}/{max(total, 1)})...", quiet_log=True)

                tagged_cnt = tag_scenes_batch(scene_results, force=True, progress_callback=tag_progress)
                if qwen35_eng is not None:
                    if tagged_cnt > 0:
                        log(f"[{safe_name}] 本地 Qwen3.5 自动打标完成（已为 {tagged_cnt}/{len(scene_results)} 个分镜结合画面与文案贴上标签）")
                else:
                    log(f"[{safe_name}] 已降级为关键词规则打标（仅匹配 {tagged_cnt}/{len(scene_results)} 个分镜，请检查 Qwen3.5 模型或 onnxruntime 版本）")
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
            
            # Inject video name for merging
            for s in scene_results:
                s["_video_name"] = safe_name
                
            all_scenes_master.extend(scene_results)

            # 5. 将原视频保留一份到输出目录，随后清理 uploads 临时文件
            saved_video_copy = ""
            try:
                if os.path.exists(video_path):
                    ext = Path(video_path).suffix or ".mp4"
                    target_video_copy = os.path.join(output_dir, f"{safe_name}{ext}")
                    if not os.path.exists(target_video_copy):
                        shutil.copy2(video_path, target_video_copy)
                    saved_video_copy = target_video_copy
                    os.remove(video_path)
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

                v_job_payload = {
                    "job_id": v_job_id,
                    "parent_job_id": job_id,
                    "video_id": v.get("video_id"),
                    "video_filename": video_filename,
                    "output_dir": output_dir,
                    "scenes": scene_results,
                    "scene_count": len(scene_results),
                    "audio_type": audio_type,
                    "audio_info": audio_cls_info,
                    "status": JobStatus.COMPLETED,
                    "progress": 100,
                    "progress_message": "完成",
                    "created_at": datetime.now().isoformat()
                }
                with _lock:
                    _jobs[v_job_id] = v_job_payload
                save_job_to_disk(v_job_id)

        # After all videos finish
        if not merge_reports:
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

        # If Merging, generate one master Excel report at the end
        if merge_reports and all_scenes_master:
            set_progress(96, "📊 正在把全部视频装订成一份总分镜表格...", stage_text="📊 正在把全部视频装订成一份总分镜表格...")
            from backend.excel_report import generate_excel_report
            # generate_excel_report needs to handle the "_video_name" key to add a title row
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

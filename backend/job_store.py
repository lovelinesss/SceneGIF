"""
SQLite-backed persistent store for SceneGIF processing jobs and scenes (`data/jobs.db`).

Design goals:
- Single source of truth for completed jobs & scenes (replaces scattered `data/jobs/*.json`,
  `outputs/*/scenes.json` folder scans, and `deleted_jobs.json`).
- WAL mode + busy_timeout + serialized write lock to eliminate Windows `database is locked` errors.
- Portable relative `output_rel` + scene filenames so moving the SceneGIF folder across disks/machines
  never breaks thumbnails or GIFs.
- Automatic one-time idempotent migration from legacy `data/jobs/*.json` on first creation.
- Built-in `video_fingerprint`, `product_name`, and indexed `scenes` table for fast cross-video search.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import logging
import os
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Resolve application root identically to job_manager.py / favorites_db.py
_ENV_APP_ROOT = os.environ.get("SCENEGIF_APP_ROOT")
if _ENV_APP_ROOT:
    BASE_DIR = Path(_ENV_APP_ROOT)
elif getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent.parent

DATA_DIR = BASE_DIR / "data"
OUTPUTS_DIR = DATA_DIR / "outputs"
LEGACY_JOBS_DIR = DATA_DIR / "jobs"
LEGACY_DELETED_FILE = DATA_DIR / "deleted_jobs.json"
DB_PATH = DATA_DIR / "jobs.db"

_db_lock = threading.RLock()
_initialized = False

_JOB_COLUMN_KEYS = {
    "job_id",
    "parent_job_id",
    "video_id",
    "video_filename",
    "video_path",
    "video_fingerprint",
    "product_name",
    "output_dir",
    "output_rel",
    "scene_count",
    "audio_type",
    "audio_info",
    "status",
    "created_at",
    "updated_at",
    "search_text",
    "scenes",
}

_SCENE_COLUMN_KEYS = {
    "index",
    "start",
    "end",
    "duration",
    "text",
    "para_text",
    "ocr_subtitle",
    "golden_quote",
    "notes",
    "tags",
    "visual_desc",
    "gif_filename",
    "webp_filename",
    "frame_filename",
    "gif_path",
    "webp_path",
    "frame_path",
}


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def checkpoint_and_close() -> None:
    """Flush WAL frames cleanly on process exit so Windows/Mac never leave stale -wal files."""
    if not DB_PATH.exists():
        return
    try:
        with _db_lock:
            conn = _connect()
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            finally:
                conn.close()
    except Exception:
        pass


atexit.register(checkpoint_and_close)


def compute_file_fingerprint(file_path: Optional[str]) -> str:
    """Compute a fast (<1ms) content fingerprint from file size + head/mid/tail 64KB slices."""
    if not file_path or not os.path.isfile(file_path):
        return ""
    try:
        size = os.path.getsize(file_path)
        h = hashlib.sha256()
        h.update(str(size).encode("ascii"))
        chunk = 65536
        with open(file_path, "rb") as f:
            h.update(f.read(chunk))
            if size > chunk * 2:
                f.seek(size // 2)
                h.update(f.read(chunk))
            if size > chunk:
                f.seek(max(0, size - chunk))
                h.update(f.read(chunk))
        return h.hexdigest()[:32]
    except Exception:
        return ""


def _to_output_rel(output_dir: Optional[str]) -> str:
    """Convert an output_dir inside DATA_DIR/outputs into a portable relative path."""
    if not output_dir:
        return ""
    try:
        out_p = Path(output_dir).resolve()
        root_p = OUTPUTS_DIR.resolve()
        rel = out_p.relative_to(root_p)
        return rel.as_posix()
    except Exception:
        return ""


def _resolve_output_dir(output_dir: str, output_rel: str) -> str:
    """Resolve stored output directory cleanly, preferring current OUTPUTS_DIR/output_rel."""
    if output_rel:
        candidate = OUTPUTS_DIR / Path(*output_rel.split("/"))
        if candidate.exists():
            return str(candidate)
    if output_dir and os.path.exists(output_dir):
        return output_dir
    if output_rel:
        return str(OUTPUTS_DIR / Path(*output_rel.split("/")))
    return output_dir or ""


def _build_search_text(scenes: List[Dict[str, Any]]) -> str:
    """Build compact searchable text across scene dialogue, OCR, quotes, notes, and tags."""
    if not scenes:
        return ""
    parts: List[str] = []
    seen = set()
    for s in scenes:
        for key in ("text", "golden_quote", "ocr_subtitle", "tags", "notes", "visual_desc", "vfx_tag"):
            val = (s.get(key) or "").strip()
            if val and val not in seen:
                seen.add(val)
                parts.append(val)
    return " ".join(parts)[:12000]


def _resolve_scene_media_path(
    resolved_out_dir: str,
    subdir: str,
    filename: str,
    stored_path: str,
) -> str:
    if filename and resolved_out_dir:
        cand = Path(resolved_out_dir) / subdir / filename
        if cand.exists():
            return str(cand)
        cand_flat = Path(resolved_out_dir) / filename
        if cand_flat.exists():
            return str(cand_flat)
    if stored_path and os.path.exists(stored_path):
        return stored_path
    if filename and resolved_out_dir:
        return str(Path(resolved_out_dir) / subdir / filename)
    return stored_path or ""


def _save_job_with_conn(conn: sqlite3.Connection, job_data: Dict[str, Any]) -> bool:
    job_id = str(job_data.get("job_id") or "").strip()
    if not job_id:
        return False

    scenes = job_data.get("scenes") or []
    output_dir = str(job_data.get("output_dir") or "")
    output_rel = str(job_data.get("output_rel") or "") or _to_output_rel(output_dir)
    created_at = str(job_data.get("created_at") or datetime.now().isoformat())
    updated_at = datetime.now().isoformat()
    video_path = str(job_data.get("video_path") or "")
    fingerprint = str(job_data.get("video_fingerprint") or "")
    if not fingerprint and video_path and os.path.isfile(video_path):
        fingerprint = compute_file_fingerprint(video_path)

    audio_info = job_data.get("audio_info")
    audio_info_json = json.dumps(audio_info, ensure_ascii=False) if audio_info is not None else ""

    extra_job = {
        k: v
        for k, v in job_data.items()
        if k not in _JOB_COLUMN_KEYS and k != "logs"
    }
    extra_job_json = json.dumps(extra_job, ensure_ascii=False)
    search_text = _build_search_text(scenes)
    scene_count = int(job_data.get("scene_count") or len(scenes))

    conn.execute(
        """
        INSERT INTO jobs (
            job_id, parent_job_id, video_id, video_filename, video_path,
            video_fingerprint, product_name, output_dir, output_rel,
            scene_count, audio_type, audio_info_json, status,
            created_at, updated_at, search_text, extra_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(job_id) DO UPDATE SET
            parent_job_id = excluded.parent_job_id,
            video_id = excluded.video_id,
            video_filename = excluded.video_filename,
            video_path = excluded.video_path,
            video_fingerprint = CASE WHEN excluded.video_fingerprint != '' THEN excluded.video_fingerprint ELSE jobs.video_fingerprint END,
            product_name = CASE WHEN excluded.product_name != '' THEN excluded.product_name ELSE jobs.product_name END,
            output_dir = excluded.output_dir,
            output_rel = excluded.output_rel,
            scene_count = excluded.scene_count,
            audio_type = excluded.audio_type,
            audio_info_json = excluded.audio_info_json,
            status = excluded.status,
            created_at = CASE WHEN jobs.created_at != '' THEN jobs.created_at ELSE excluded.created_at END,
            updated_at = excluded.updated_at,
            search_text = excluded.search_text,
            extra_json = excluded.extra_json
        """,
        (
            job_id,
            str(job_data.get("parent_job_id") or ""),
            str(job_data.get("video_id") or ""),
            str(job_data.get("video_filename") or "视频"),
            video_path,
            fingerprint,
            str(job_data.get("product_name") or ""),
            output_dir,
            output_rel,
            scene_count,
            str(job_data.get("audio_type") or ""),
            audio_info_json,
            str(job_data.get("status") or "completed"),
            created_at,
            updated_at,
            search_text,
            extra_job_json,
        ),
    )

    conn.execute("DELETE FROM scenes WHERE job_id = ?", (job_id,))
    scene_rows: List[Tuple[Any, ...]] = []
    # Check if scenes contain duplicate `index` values (e.g. multi-video merged job where each video starts at 1)
    raw_indices = [int(sc.get("index") or pos) for pos, sc in enumerate(scenes, 1) if isinstance(sc, dict)]
    has_dup_scene_index = len(raw_indices) != len(set(raw_indices))
    used_db_indices = set()
    for idx_pos, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            continue
        orig_idx = int(sc.get("index") or idx_pos)
        s_idx = idx_pos if has_dup_scene_index else orig_idx
        while s_idx in used_db_indices:
            s_idx += 1
        used_db_indices.add(s_idx)

        gif_path = str(sc.get("gif_path") or "")
        webp_path = str(sc.get("webp_path") or "")
        frame_path = str(sc.get("frame_path") or "")
        gif_fn = str(sc.get("gif_filename") or (Path(gif_path).name if gif_path else ""))
        webp_fn = str(sc.get("webp_filename") or (Path(webp_path).name if webp_path else ""))
        frame_fn = str(sc.get("frame_filename") or (Path(frame_path).name if frame_path else ""))

        extra_sc = {k: v for k, v in sc.items() if k not in _SCENE_COLUMN_KEYS}
        if has_dup_scene_index and "_video_scene_index" not in extra_sc:
            extra_sc["_video_scene_index"] = orig_idx
        # Preserve stored paths in extra only if they lie outside standard subdirs
        if gif_path and not output_rel:
            extra_sc["_gif_path"] = gif_path
        if webp_path and not output_rel:
            extra_sc["_webp_path"] = webp_path
        if frame_path and not output_rel:
            extra_sc["_frame_path"] = frame_path

        scene_rows.append(
            (
                job_id,
                s_idx,
                float(sc.get("start") or 0.0),
                float(sc.get("end") or 0.0),
                float(sc.get("duration") or 0.0),
                str(sc.get("text") or ""),
                str(sc.get("para_text") or ""),
                str(sc.get("ocr_subtitle") or ""),
                str(sc.get("golden_quote") or ""),
                str(sc.get("notes") or ""),
                str(sc.get("tags") or ""),
                str(sc.get("visual_desc") or ""),
                gif_fn,
                webp_fn,
                frame_fn,
                json.dumps(extra_sc, ensure_ascii=False) if extra_sc else "{}",
            )
        )

    if scene_rows:
        conn.executemany(
            """
            INSERT INTO scenes (
                job_id, scene_index, start_time, end_time, duration,
                text, para_text, ocr_subtitle, golden_quote, notes,
                tags, visual_desc, gif_filename, webp_filename, frame_filename, extra_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            scene_rows,
        )
    return True


def _load_legacy_deleted_keys() -> set:
    if not LEGACY_DELETED_FILE.exists():
        return set()
    try:
        data = json.loads(LEGACY_DELETED_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(x).strip() for x in data if x}
    except Exception:
        pass
    return set()


def _migrate_legacy_json_once(conn: sqlite3.Connection) -> int:
    """
    One-time clean import from legacy `data/jobs/*.json` into `jobs.db`.
    Respects `deleted_jobs.json`, skips entries whose output folder no longer exists,
    and deduplicates by output directory (newest run wins). Never runs again once marked.
    """
    row = conn.execute("SELECT value FROM meta WHERE key = 'migrated_legacy_json'").fetchone()
    if row is not None:
        return 0

    imported = 0
    if LEGACY_JOBS_DIR.exists():
        deleted_keys = _load_legacy_deleted_keys()
        candidates: List[Dict[str, Any]] = []
        for jf in LEGACY_JOBS_DIR.glob("*.json"):
            try:
                jid = jf.stem
                if jid in deleted_keys:
                    continue
                data = json.loads(jf.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    continue
                actual_jid = str(data.get("job_id") or jid).strip()
                if not actual_jid or actual_jid in deleted_keys:
                    continue
                if data.get("status") != "completed" or not data.get("scenes"):
                    continue
                out_dir = str(data.get("output_dir") or "")
                if out_dir:
                    if out_dir in deleted_keys or Path(out_dir).name in deleted_keys:
                        continue
                    if not os.path.exists(out_dir):
                        continue
                data["job_id"] = actual_jid
                candidates.append(data)
            except Exception as e:
                logger.debug(f"Skipping unreadable legacy job JSON {jf.name}: {e}")

        # Keep newest run per resolved output_dir so migrated SQLite starts completely clean
        candidates.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        seen_dirs = set()
        for item in candidates:
            od = str(item.get("output_dir") or "")
            if od:
                norm_od = str(Path(od).resolve())
                if norm_od in seen_dirs:
                    continue
                seen_dirs.add(norm_od)
            if _save_job_with_conn(conn, item):
                imported += 1

    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated_legacy_json', ?)",
        (datetime.now().isoformat(),),
    )
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '1')")
    if imported > 0:
        logger.info(f"Migrated {imported} historical jobs from legacy JSON into {DB_PATH}")
    return imported


def init_job_store() -> None:
    """Initialize SQLite schema & indexes and perform one-time legacy JSON import."""
    global _initialized
    if _initialized:
        return
    with _db_lock:
        if _initialized:
            return
        conn = _connect()
        try:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS jobs (
                        job_id TEXT PRIMARY KEY,
                        parent_job_id TEXT DEFAULT '',
                        video_id TEXT DEFAULT '',
                        video_filename TEXT NOT NULL DEFAULT '',
                        video_path TEXT DEFAULT '',
                        video_fingerprint TEXT DEFAULT '',
                        product_name TEXT DEFAULT '',
                        output_dir TEXT DEFAULT '',
                        output_rel TEXT DEFAULT '',
                        scene_count INTEGER DEFAULT 0,
                        audio_type TEXT DEFAULT '',
                        audio_info_json TEXT DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'completed',
                        created_at TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL DEFAULT '',
                        search_text TEXT DEFAULT '',
                        extra_json TEXT DEFAULT '{}'
                    );

                    CREATE TABLE IF NOT EXISTS scenes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        job_id TEXT NOT NULL,
                        scene_index INTEGER NOT NULL,
                        start_time REAL DEFAULT 0,
                        end_time REAL DEFAULT 0,
                        duration REAL DEFAULT 0,
                        text TEXT DEFAULT '',
                        para_text TEXT DEFAULT '',
                        ocr_subtitle TEXT DEFAULT '',
                        golden_quote TEXT DEFAULT '',
                        notes TEXT DEFAULT '',
                        tags TEXT DEFAULT '',
                        visual_desc TEXT DEFAULT '',
                        gif_filename TEXT DEFAULT '',
                        webp_filename TEXT DEFAULT '',
                        frame_filename TEXT DEFAULT '',
                        extra_json TEXT DEFAULT '{}',
                        FOREIGN KEY (job_id) REFERENCES jobs(job_id) ON DELETE CASCADE,
                        UNIQUE(job_id, scene_index)
                    );

                    CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
                    CREATE INDEX IF NOT EXISTS idx_jobs_output_rel ON jobs(output_rel);
                    CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs(video_fingerprint);
                    CREATE INDEX IF NOT EXISTS idx_scenes_job_idx ON scenes(job_id, scene_index);
                    CREATE INDEX IF NOT EXISTS idx_scenes_tags ON scenes(tags);
                    """
                )
                _migrate_legacy_json_once(conn)
            _initialized = True
        finally:
            conn.close()


def save_job(job_data: Dict[str, Any]) -> bool:
    """Persist a job and all its scenes atomically into `data/jobs.db`."""
    init_job_store()
    with _db_lock:
        conn = _connect()
        try:
            with conn:
                return _save_job_with_conn(conn, job_data)
        except Exception as e:
            logger.error(f"SQLite save_job failed for {job_data.get('job_id')}: {e}")
            return False
        finally:
            conn.close()


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Load a full job dict (including ordered scenes with portable resolved media paths)."""
    if not job_id:
        return None
    init_job_store()
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (str(job_id),)).fetchone()
        if row is None:
            return None

        resolved_out_dir = _resolve_output_dir(row["output_dir"] or "", row["output_rel"] or "")
        extra_job: Dict[str, Any] = {}
        try:
            if row["extra_json"]:
                parsed = json.loads(row["extra_json"])
                if isinstance(parsed, dict):
                    extra_job = parsed
        except Exception:
            pass

        audio_info = None
        if row["audio_info_json"]:
            try:
                audio_info = json.loads(row["audio_info_json"])
            except Exception:
                audio_info = None

        scene_rows = conn.execute(
            "SELECT * FROM scenes WHERE job_id = ? ORDER BY scene_index ASC",
            (str(job_id),),
        ).fetchall()

        scenes: List[Dict[str, Any]] = []
        for sr in scene_rows:
            sc_extra: Dict[str, Any] = {}
            try:
                if sr["extra_json"]:
                    parsed_sc = json.loads(sr["extra_json"])
                    if isinstance(parsed_sc, dict):
                        sc_extra = parsed_sc
            except Exception:
                pass

            stored_gif = sc_extra.pop("_gif_path", "")
            stored_webp = sc_extra.pop("_webp_path", "")
            stored_frame = sc_extra.pop("_frame_path", "")

            gif_fn = sr["gif_filename"] or ""
            webp_fn = sr["webp_filename"] or ""
            frame_fn = sr["frame_filename"] or ""

            gif_path = _resolve_scene_media_path(resolved_out_dir, "gifs", gif_fn, stored_gif)
            webp_subdir = "gifs" if webp_fn.lower().endswith(".gif") else "webps"
            webp_path = _resolve_scene_media_path(resolved_out_dir, webp_subdir, webp_fn, stored_webp)
            if not webp_path and gif_path:
                webp_path = gif_path
            frame_path = _resolve_scene_media_path(resolved_out_dir, "frames", frame_fn, stored_frame)

            scene_dict: Dict[str, Any] = {
                "index": int(sr["scene_index"]),
                "start": float(sr["start_time"] or 0.0),
                "end": float(sr["end_time"] or 0.0),
                "duration": float(sr["duration"] or 0.0),
                "gif_path": gif_path,
                "webp_path": webp_path,
                "frame_path": frame_path,
                "gif_filename": gif_fn,
                "webp_filename": webp_fn,
                "frame_filename": frame_fn,
                "text": sr["text"] or "",
                "para_text": sr["para_text"] or "",
                "ocr_subtitle": sr["ocr_subtitle"] or "",
                "golden_quote": sr["golden_quote"] or "",
                "notes": sr["notes"] or "",
                "tags": sr["tags"] or "",
                "visual_desc": sr["visual_desc"] or "",
            }
            scene_dict.update(sc_extra)
            scenes.append(scene_dict)

        job_dict: Dict[str, Any] = dict(extra_job)
        job_dict.update(
            {
                "job_id": row["job_id"],
                "parent_job_id": row["parent_job_id"] or None,
                "video_id": row["video_id"] or None,
                "video_filename": row["video_filename"] or "视频",
                "video_path": row["video_path"] or "",
                "video_fingerprint": row["video_fingerprint"] or "",
                "product_name": row["product_name"] or "",
                "output_dir": resolved_out_dir,
                "output_rel": row["output_rel"] or "",
                "scenes": scenes,
                "scene_count": len(scenes) if scenes else int(row["scene_count"] or 0),
                "audio_type": row["audio_type"] or None,
                "audio_info": audio_info,
                "status": row["status"] or "completed",
                "created_at": row["created_at"] or "",
            }
        )
        return job_dict
    except Exception as e:
        logger.error(f"SQLite get_job failed for {job_id}: {e}")
        return None
    finally:
        conn.close()


def list_completed_jobs(limit: int = 5000) -> List[Dict[str, Any]]:
    """
    List completed jobs sorted by `created_at DESC`, deduplicated by output directory
    (newest run wins when the same video is re-analyzed).
    Includes lightweight cover frame path, playable video path, total duration, and social metrics
    so the unified Home video gallery can render poster cards and hover playback in <5ms.
    """
    init_job_store()
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT job_id, video_filename, video_path, scene_count, output_dir, output_rel,
                   created_at, search_text, product_name, video_fingerprint, extra_json
            FROM jobs
            WHERE status = 'completed' AND scene_count > 0
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()

        # Single fast aggregate query for first frame filename and total duration per job
        scene_stats: Dict[str, Tuple[str, float]] = {}
        try:
            for sr in conn.execute(
                """
                SELECT s.job_id,
                       (SELECT s2.frame_filename FROM scenes s2
                        WHERE s2.job_id = s.job_id AND s2.frame_filename != ''
                        ORDER BY s2.scene_index ASC LIMIT 1) AS first_frame,
                       ROUND(SUM(COALESCE(s.duration, 0)), 1) AS total_dur
                FROM scenes s
                GROUP BY s.job_id
                """
            ).fetchall():
                scene_stats[sr["job_id"]] = (sr["first_frame"] or "", float(sr["total_dur"] or 0.0))
        except Exception as agg_err:
            logger.debug(f"Scene stats aggregate skipped: {agg_err}")

        deduped: List[Dict[str, Any]] = []
        seen_dirs = set()
        for r in rows:
            resolved_od = _resolve_output_dir(r["output_dir"] or "", r["output_rel"] or "")
            if resolved_od:
                if not os.path.exists(resolved_od):
                    continue
                norm_od = str(Path(resolved_od).resolve())
                if norm_od in seen_dirs:
                    continue
                seen_dirs.add(norm_od)

            jid = r["job_id"]
            first_frame, total_dur = scene_stats.get(jid, ("", 0.0))
            cover_path = ""
            if first_frame and resolved_od:
                cand_frame = os.path.join(resolved_od, "frames", first_frame)
                if os.path.isfile(cand_frame):
                    cover_path = cand_frame

            video_path = r["video_path"] or ""
            if video_path and not os.path.isfile(video_path):
                video_path = ""
            if not video_path and resolved_od:
                v_stem = Path(r["video_filename"] or "").stem.replace(" ", "_")
                for ext in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
                    cand_v = os.path.join(resolved_od, f"{v_stem}{ext}")
                    if os.path.isfile(cand_v):
                        video_path = cand_v
                        break
                if not video_path:
                    try:
                        for fn in os.listdir(resolved_od):
                            if Path(fn).suffix.lower() in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
                                cand_v = os.path.join(resolved_od, fn)
                                if os.path.isfile(cand_v):
                                    video_path = cand_v
                                    break
                    except Exception:
                        pass

            social_metrics: Dict[str, Any] = {}
            try:
                if r["extra_json"]:
                    ex = json.loads(r["extra_json"])
                    if isinstance(ex, dict) and isinstance(ex.get("social_metrics"), dict):
                        social_metrics = ex["social_metrics"]
            except Exception:
                social_metrics = {}

            deduped.append(
                {
                    "job_id": jid,
                    "video_filename": r["video_filename"] or "视频",
                    "video_path": video_path,
                    "cover_path": cover_path,
                    "duration": total_dur,
                    "scene_count": int(r["scene_count"] or 0),
                    "output_dir": resolved_od,
                    "created_at": r["created_at"] or "",
                    "search_text": r["search_text"] or "",
                    "product_name": r["product_name"] or "",
                    "video_fingerprint": r["video_fingerprint"] or "",
                    "social_metrics": social_metrics,
                }
            )

        def _created_sort_key(item: Dict[str, Any]) -> float:
            raw = str(item.get("created_at") or "").strip()
            if not raw:
                return 0.0
            try:
                norm = raw.replace("/", "-").replace(" ", "T")
                return datetime.fromisoformat(norm).timestamp()
            except Exception:
                return 0.0

        deduped.sort(key=_created_sort_key, reverse=True)
        return deduped
    except Exception as e:
        logger.error(f"SQLite list_completed_jobs failed: {e}")
        return []
    finally:
        conn.close()


def delete_job_record(job_id: str, output_dir: Optional[str] = None) -> int:
    """
    Delete a job (and any sibling parent/child/stale rows referencing the exact same output folder)
    from `jobs.db`. Foreign-key ON DELETE CASCADE removes associated `scenes` automatically.
    """
    init_job_store()
    out_rel = _to_output_rel(output_dir) if output_dir else ""
    with _db_lock:
        conn = _connect()
        try:
            with conn:
                if not out_rel and not output_dir:
                    r = conn.execute(
                        "SELECT output_dir, output_rel FROM jobs WHERE job_id = ?",
                        (str(job_id),),
                    ).fetchone()
                    if r is not None:
                        output_dir = r["output_dir"] or ""
                        out_rel = r["output_rel"] or _to_output_rel(output_dir)

                cur = conn.execute("DELETE FROM jobs WHERE job_id = ?", (str(job_id),))
                deleted = cur.rowcount or 0
                if out_rel:
                    cur2 = conn.execute("DELETE FROM jobs WHERE output_rel = ?", (out_rel,))
                    deleted += cur2.rowcount or 0
                elif output_dir:
                    cur2 = conn.execute("DELETE FROM jobs WHERE output_dir = ?", (str(output_dir),))
                    deleted += cur2.rowcount or 0
                return deleted
        except Exception as e:
            logger.error(f"SQLite delete_job_record failed for {job_id}: {e}")
            return 0
        finally:
            conn.close()


def find_job_by_fingerprint(fingerprint: str) -> Optional[Dict[str, Any]]:
    """Find the most recent completed job matching a video file fingerprint."""
    if not fingerprint:
        return None
    init_job_store()
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT job_id FROM jobs
            WHERE video_fingerprint = ? AND status = 'completed' AND scene_count > 0
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (str(fingerprint),),
        ).fetchone()
        if row is None:
            return None
        return get_job(row["job_id"])
    finally:
        conn.close()


def search_scenes(tag: str = "", query: str = "", limit: int = 200) -> List[Dict[str, Any]]:
    """Cross-video indexed scene search by tag and/or text query (ready for library/workbench search)."""
    init_job_store()
    conn = _connect()
    try:
        sql = """
            SELECT s.*, j.video_filename, j.output_dir, j.output_rel, j.created_at
            FROM scenes s
            JOIN jobs j ON j.job_id = s.job_id
            WHERE j.status = 'completed'
        """
        params: List[Any] = []
        if tag and tag.strip() not in ("", "全部"):
            sql += " AND s.tags LIKE ?"
            params.append(f"%{tag.strip()}%")
        if query and query.strip():
            q = f"%{query.strip()}%"
            sql += " AND (s.text LIKE ? OR s.ocr_subtitle LIKE ? OR s.golden_quote LIKE ? OR s.notes LIKE ? OR j.video_filename LIKE ?)"
            params.extend([q, q, q, q, q])
        sql += " ORDER BY j.created_at DESC, s.scene_index ASC LIMIT ?"
        params.append(int(limit))
        rows = conn.execute(sql, params).fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            od = _resolve_output_dir(r["output_dir"] or "", r["output_rel"] or "")
            if od and not os.path.exists(od):
                continue
            results.append(
                {
                    "job_id": r["job_id"],
                    "video_filename": r["video_filename"] or "",
                    "index": int(r["scene_index"]),
                    "start": float(r["start_time"] or 0.0),
                    "end": float(r["end_time"] or 0.0),
                    "duration": float(r["duration"] or 0.0),
                    "text": r["text"] or "",
                    "tags": r["tags"] or "",
                    "visual_desc": r["visual_desc"] or "",
                    "gif_path": _resolve_scene_media_path(od, "gifs", r["gif_filename"] or "", ""),
                    "frame_path": _resolve_scene_media_path(od, "frames", r["frame_filename"] or "", ""),
                    "created_at": r["created_at"] or "",
                }
            )
        return results
    finally:
        conn.close()


def get_store_stats() -> Dict[str, Any]:
    """Return quick diagnostics for the SQLite job store."""
    init_job_store()
    conn = _connect()
    try:
        j_cnt = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'completed'").fetchone()[0]
        s_cnt = conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]
        db_bytes = DB_PATH.stat().st_size if DB_PATH.exists() else 0
        return {
            "db_path": str(DB_PATH),
            "db_bytes": db_bytes,
            "completed_jobs": int(j_cnt),
            "total_scenes": int(s_cnt),
        }
    finally:
        conn.close()

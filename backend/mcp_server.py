"""
SceneGIF Local MCP Server (`scenegif-mcp`) — Streamable HTTP (JSON-RPC 2.0).

Zero third-party dependencies (pure Python stdlib + existing SceneGIF backend modules),
100% compatible with hot-updates on both macOS and Windows.

Design Highlights:
- Dedicated local dual-stack listener (IPv4 127.0.0.1 + IPv6 ::1 on fixed port 18765)
  so `http://localhost:18765/scenegif-mcp` responds instantly on both macOS & Windows.
- Strict localhost-only binding + Host header guard (DNS-rebinding protection).
- Read-only access to disassembled videos, storyboards, on-demand resized keyframes,
  Favorites Inspiration Library, and Multi-Product Profiles; safe write tools ONLY for
  saving/updating product profiles and saving/exporting AI-generated new scripts
  (NEVER exposes any video/job/favorite deletion tools).
"""
from __future__ import annotations

import atexit
import base64
import io
import json
import logging
import os
import re
import socket
import socketserver
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("scenegif.mcp")

# Resolve application root identically to job_store.py / server.py
_ENV_APP_ROOT = os.environ.get("SCENEGIF_APP_ROOT")
if _ENV_APP_ROOT:
    BASE_DIR = Path(_ENV_APP_ROOT)
elif getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent.parent

DATA_DIR = BASE_DIR / "data"
PREFERENCES_FILE = DATA_DIR / "preferences.json"
AI_SCRIPTS_FILE = DATA_DIR / "ai_scripts.json"
AI_SCRIPTS_EXPORT_DIR = DATA_DIR / "ai_scripts_exports"

MCP_SERVER_NAME = "scenegif-mcp"
MCP_DEFAULT_PORT = 18765
MCP_ENDPOINT_PATH = "/scenegif-mcp"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

_PREFS_IO_LOCK = threading.RLock()
_SCRIPTS_IO_LOCK = threading.RLock()
_STATE_LOCK = threading.RLock()


# =============================================================================
# Data Helpers: Preferences / Multi-Product Profiles / AI Scripts / Video Store
# =============================================================================

def _read_preferences() -> Dict[str, Any]:
    with _PREFS_IO_LOCK:
        try:
            if PREFERENCES_FILE.is_file():
                loaded = json.loads(PREFERENCES_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
        except Exception as e:
            logger.warning("Failed to read preferences.json: %s", e)
        return {}


def _write_preferences(updates: Dict[str, Any]) -> Dict[str, Any]:
    with _PREFS_IO_LOCK:
        current = _read_preferences()
        current.update(updates)
        PREFERENCES_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PREFERENCES_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(PREFERENCES_FILE)
        return current


def _read_app_version() -> str:
    try:
        vf = BASE_DIR / "version.json"
        if vf.is_file():
            return str(json.loads(vf.read_text(encoding="utf-8")).get("version") or "1.2.2")
    except Exception:
        pass
    return "1.2.2"


def _normalize_product(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": str(raw.get("name") or "").strip(),
        "category": str(raw.get("category") or "").strip(),
        "aliases": str(raw.get("aliases") or "").strip(),
        "price": str(raw.get("price") or "").strip(),
        "audience": str(raw.get("audience") or "").strip(),
        "points": str(raw.get("points") or "").strip(),
        "forbidden": str(raw.get("forbidden") or "").strip(),
        "updated_at": int(raw.get("updated_at") or int(time.time() * 1000)),
    }


def list_product_profiles(query: str = "", category: str = "") -> Dict[str, Any]:
    prefs = _read_preferences()
    raw_list = prefs.get("rewrite_products") or []
    products = [_normalize_product(p) for p in raw_list if isinstance(p, dict) and str(p.get("name") or "").strip()]
    default_name = str(prefs.get("rewrite_last_product") or "").strip()
    if not default_name and products:
        default_name = products[0]["name"]

    categories = sorted({p["category"] for p in products if p["category"]})

    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()
    filtered = []
    for p in products:
        if cat and p["category"].lower() != cat:
            continue
        if q:
            hay = " ".join([p["name"], p["category"], p["aliases"], p["audience"], p["points"], p["price"]]).lower()
            if q not in hay:
                continue
        item = dict(p)
        item["is_default"] = (p["name"] == default_name)
        filtered.append(item)

    return {
        "default_product": default_name,
        "total_count": len(products),
        "matched_count": len(filtered),
        "categories": categories,
        "products": filtered,
    }


def save_product_profile(
    name: str,
    category: str = "",
    aliases: str = "",
    audience: str = "",
    points: str = "",
    price: str = "",
    forbidden: str = "",
    set_as_default: bool = False,
    original_name: str = "",
) -> Dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("产品名称 (name) 不能为空")

    with _PREFS_IO_LOCK:
        prefs = _read_preferences()
        raw_list = prefs.get("rewrite_products") or []
        products = [_normalize_product(p) for p in raw_list if isinstance(p, dict) and str(p.get("name") or "").strip()]

        match_key = (original_name or clean_name).strip()
        existing = None
        remaining = []
        for p in products:
            if p["name"] == match_key or p["name"] == clean_name:
                if existing is None:
                    existing = p
                continue
            remaining.append(p)

        # Preserve unmodified optional fields when updating an existing profile with empty strings
        is_update = existing is not None
        new_entry = _normalize_product({
            "name": clean_name,
            "category": category if category != "" else (existing["category"] if existing else ""),
            "aliases": aliases if aliases != "" else (existing["aliases"] if existing else ""),
            "audience": audience if audience != "" else (existing["audience"] if existing else ""),
            "points": points if points != "" else (existing["points"] if existing else ""),
            "price": price if price != "" else (existing["price"] if existing else ""),
            "forbidden": forbidden if forbidden != "" else (existing["forbidden"] if existing else ""),
            "updated_at": int(time.time() * 1000),
        })
        updated_list = [new_entry] + remaining
        updates: Dict[str, Any] = {"rewrite_products": updated_list}
        if set_as_default or not prefs.get("rewrite_last_product") or prefs.get("rewrite_last_product") == match_key:
            updates["rewrite_last_product"] = clean_name
        _write_preferences(updates)

    return {
        "ok": True,
        "action": "updated" if is_update else "created",
        "product": new_entry,
        "total_count": len(updated_list),
    }


def delete_product_profile(name: str) -> Dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("产品名称不能为空")
    with _PREFS_IO_LOCK:
        prefs = _read_preferences()
        raw_list = prefs.get("rewrite_products") or []
        products = [_normalize_product(p) for p in raw_list if isinstance(p, dict) and str(p.get("name") or "").strip()]
        remaining = [p for p in products if p["name"] != clean_name]
        updates: Dict[str, Any] = {"rewrite_products": remaining}
        if prefs.get("rewrite_last_product") == clean_name:
            updates["rewrite_last_product"] = remaining[0]["name"] if remaining else ""
        _write_preferences(updates)
    return {"ok": True, "deleted": clean_name, "total_count": len(remaining)}


def _parse_forbidden_words(raw: str) -> List[str]:
    if not raw:
        return []
    return [p.strip() for p in re.split(r"[,，、;；\n\s]+", str(raw).strip()) if p.strip()]


def _check_forbidden_hits(text: str, forbidden_raw: str) -> List[str]:
    words = _parse_forbidden_words(forbidden_raw)
    if not words or not text:
        return []
    low = text.lower()
    return [w for w in words if w.lower() in low]


def _parse_metric_number(val: Any) -> float:
    """Convert formatted Chinese/English engagement counts like '12.4万', '3,280', '1.5k' into sortable numbers."""
    if val is None or isinstance(val, bool):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = re.sub(r"[\s,]+", "", str(val or "").strip()).lower()
    if not s:
        return 0.0
    m = re.match(r"^(\d+(?:\.\d+)?)(亿|万|w|k|m)?$", s)
    if not m:
        digits = re.findall(r"\d+(?:\.\d+)?", s)
        return float(digits[0]) if digits else 0.0
    num = float(m.group(1))
    unit = m.group(2) or ""
    if unit == "亿":
        return num * 100_000_000
    if unit in ("万", "w"):
        return num * 10_000
    if unit == "m":
        return num * 1_000_000
    if unit == "k":
        return num * 1_000
    return num


def _split_visual_and_text_tags(tags_raw: Any) -> Tuple[List[str], List[str]]:
    """Split scene tags into visual_tags vs text_tags while preserving raw tags cleanly."""
    if isinstance(tags_raw, list):
        items = [str(x).strip() for x in tags_raw if str(x).strip()]
    else:
        items = [x.strip() for x in re.split(r"[,，、;；|]+", str(tags_raw or "")) if x.strip()]
    visual: List[str] = []
    text_t: List[str] = []
    for item in items:
        if item.startswith("画面:") or item.startswith("画面："):
            val = item.split(":", 1)[-1].split("：", 1)[-1].strip()
            if val:
                visual.append(val)
        elif item.startswith("文案:") or item.startswith("文案："):
            val = item.split(":", 1)[-1].split("：", 1)[-1].strip()
            if val:
                text_t.append(val)
        else:
            visual.append(item)
    return visual, text_t


def _pace_label(duration_sec: float) -> str:
    d = float(duration_sec or 0)
    if d <= 1.2:
        return "快切"
    if d <= 2.4:
        return "偏快"
    if d <= 4.5:
        return "中速"
    return "慢镜"


def _extract_job_metrics(job: Dict[str, Any]) -> Dict[str, str]:
    from .video_meta import has_meaningful_metrics, normalize_social_metrics, read_video_social_metrics

    raw = dict(job.get("social_metrics") or {})
    if not has_meaningful_metrics(raw):
        vp = job.get("video_path") or ""
        if vp and os.path.isfile(vp):
            try:
                raw = read_video_social_metrics(vp)
            except Exception:
                pass
    return normalize_social_metrics(raw, fallback_url=str(raw.get("source_url") or ""))


def _load_all_completed_jobs() -> List[Dict[str, Any]]:
    from .job_store import init_job_store, list_completed_jobs
    init_job_store()
    return list_completed_jobs(limit=500)


def _resolve_job_by_id_or_name(job_id: str = "", video_name: str = "") -> Optional[Dict[str, Any]]:
    from .job_store import get_job, init_job_store
    init_job_store()
    jid = (job_id or "").strip()
    if jid:
        job = get_job(jid)
        if job:
            return job
    hint = (video_name or jid).strip().lower()
    if not hint:
        return None
    jobs = _load_all_completed_jobs()
    # Exact filename or stem match first
    for j in jobs:
        fname = str(j.get("video_filename") or "").lower()
        if fname == hint or Path(fname).stem == hint:
            return get_job(j["job_id"]) or j
    # Substring match (newest first)
    for j in jobs:
        fname = str(j.get("video_filename") or "").lower()
        if hint in fname:
            return get_job(j["job_id"]) or j
    return None


def tool_list_videos(query: str = "", limit: int = 20, sort_by: str = "newest") -> Dict[str, Any]:
    limit = max(1, min(100, int(limit or 20)))
    q = (query or "").strip().lower()
    sort_by = (sort_by or "newest").strip().lower()

    jobs = _load_all_completed_jobs()
    rows = []
    for j in jobs:
        fname = str(j.get("video_filename") or "未命名视频")
        scenes = j.get("scenes") or []
        search_blob = (fname + " " + str(j.get("search_text") or "")).lower()
        if q and q not in search_blob:
            continue

        total_dur = 0.0
        if scenes:
            total_dur = max(
                float(scenes[-1].get("end") or 0),
                sum(float(s.get("duration") or 0) for s in scenes),
            )

        # Golden 3s preview + full spoken length + top tags
        hook_parts: List[str] = []
        all_spoken: List[str] = []
        tag_counts: Dict[str, int] = {}
        for s in scenes:
            st = float(s.get("start") or 0)
            txt = str(s.get("text") or "").strip()
            if txt:
                all_spoken.append(txt)
                if st < 3.5:
                    hook_parts.append(txt)
            vt, tt = _split_visual_and_text_tags(s.get("tags"))
            for t in vt + tt:
                tag_counts[t] = tag_counts.get(t, 0) + 1

        full_text = "".join(all_spoken)
        metrics = _extract_job_metrics(j)
        top_tags = [k for k, _ in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]

        rows.append({
            "job_id": j.get("job_id") or "",
            "video_filename": fname,
            "created_at": j.get("created_at") or "",
            "scene_count": len(scenes) or int(j.get("scene_count") or 0),
            "total_duration_sec": round(total_dur, 1),
            "spoken_char_count": len(re.sub(r"\s+", "", full_text)),
            "hook_3s_preview": " ".join(hook_parts)[:120],
            "top_tags": top_tags,
            "social_metrics": {k: v for k, v in metrics.items() if v},
            "_likes_num": _parse_metric_number(metrics.get("likes")),
        })

    if sort_by == "likes":
        rows.sort(key=lambda r: (r["_likes_num"], r["created_at"]), reverse=True)
    elif sort_by == "scenes":
        rows.sort(key=lambda r: (r["scene_count"], r["created_at"]), reverse=True)
    else:
        rows.sort(key=lambda r: r["created_at"], reverse=True)

    result_items = []
    for r in rows[:limit]:
        r.pop("_likes_num", None)
        result_items.append(r)

    return {
        "total_completed_videos": len(jobs),
        "matched_count": len(rows),
        "returned_count": len(result_items),
        "videos": result_items,
    }


def tool_get_video_storyboard(
    job_id: str = "",
    video_name: str = "",
    include_scene_paths: bool = False,
) -> Dict[str, Any]:
    job = _resolve_job_by_id_or_name(job_id=job_id, video_name=video_name)
    if not job:
        raise ValueError(f"未找到视频记录（job_id={job_id!r}, video_name={video_name!r}），请先调用 list_videos 查看可用视频。")

    scenes = job.get("scenes") or []
    metrics = _extract_job_metrics(job)
    total_dur = 0.0
    if scenes:
        total_dur = max(
            float(scenes[-1].get("end") or 0),
            sum(float(s.get("duration") or 0) for s in scenes),
        )

    spoken_lines: List[str] = []
    golden_3s: List[Dict[str, Any]] = []
    formatted_scenes: List[Dict[str, Any]] = []
    fast_cuts = 0

    for idx_i, s in enumerate(scenes, start=1):
        s_idx = int(s.get("index") or idx_i)
        start = round(float(s.get("start") or 0), 2)
        end = round(float(s.get("end") or 0), 2)
        dur = round(float(s.get("duration") or max(0.0, end - start)), 2)
        pace = _pace_label(dur)
        if dur <= 1.2:
            fast_cuts += 1

        spoken = str(s.get("text") or "").strip()
        ocr = str(s.get("ocr_subtitle") or "").strip()
        notes = str(s.get("notes") or "").strip()
        visual_tags, text_tags = _split_visual_and_text_tags(s.get("tags"))
        frame_p = str(s.get("frame_path") or "")
        gif_p = str(s.get("gif_path") or "")

        if spoken:
            spoken_lines.append(spoken)
        if start < 3.5:
            golden_3s.append({
                "index": s_idx,
                "start": start,
                "end": end,
                "duration": dur,
                "spoken_text": spoken,
                "ocr_subtitle": ocr,
                "visual_tags": visual_tags,
            })

        item: Dict[str, Any] = {
            "index": s_idx,
            "start": start,
            "end": end,
            "duration": dur,
            "pace": pace,
            "spoken_text": spoken,
            "ocr_subtitle": ocr,
            "visual_tags": visual_tags,
            "text_tags": text_tags,
            "notes": notes,
            "has_frame": bool(frame_p and os.path.isfile(frame_p)),
            "has_gif": bool(gif_p and os.path.isfile(gif_p)),
        }
        if include_scene_paths:
            item["frame_path"] = frame_p
            item["gif_path"] = gif_p
        formatted_scenes.append(item)

    full_spoken = "\n".join(spoken_lines)
    spoken_chars = len(re.sub(r"\s+", "", full_spoken))
    avg_dur = round(total_dur / len(scenes), 2) if scenes else 0.0
    speech_cpm = round(spoken_chars / (total_dur / 60.0)) if total_dur > 1.0 and spoken_chars > 0 else 0

    return {
        "job_id": job.get("job_id") or "",
        "video_filename": job.get("video_filename") or "",
        "created_at": job.get("created_at") or "",
        "audio_type": job.get("audio_type") or "",
        "social_metrics": {k: v for k, v in metrics.items() if v},
        "rhythm_summary": {
            "scene_count": len(formatted_scenes),
            "total_duration_sec": round(total_dur, 2),
            "avg_scene_duration_sec": avg_dur,
            "fast_cut_count": fast_cuts,
            "spoken_char_count": spoken_chars,
            "estimated_chars_per_min": speech_cpm,
        },
        "golden_3s_scenes": golden_3s,
        "full_spoken_script": full_spoken,
        "scenes": formatted_scenes,
    }


def tool_get_scene_frames(
    job_id: str = "",
    video_name: str = "",
    scene_indices: Optional[List[int]] = None,
    max_dimension: int = 640,
) -> List[Dict[str, Any]]:
    """Return MCP content blocks (TextContent + ImageContent) for up to 6 scene keyframes."""
    from PIL import Image

    job = _resolve_job_by_id_or_name(job_id=job_id, video_name=video_name)
    if not job:
        raise ValueError("未找到对应视频记录，请先调用 list_videos 确认 job_id。")

    scenes = job.get("scenes") or []
    by_idx = {int(s.get("index") or (i + 1)): s for i, s in enumerate(scenes)}

    if not scene_indices:
        # Default to first 3 scenes (golden 3s hook)
        requested = [int(s.get("index") or (i + 1)) for i, s in enumerate(scenes[:3])]
    else:
        requested = []
        for x in scene_indices:
            try:
                xi = int(x)
                if xi not in requested:
                    requested.append(xi)
            except Exception:
                continue
        requested = requested[:6]

    max_dim = max(240, min(1024, int(max_dimension or 640)))
    blocks: List[Dict[str, Any]] = []
    loaded_count = 0

    for s_idx in requested:
        s = by_idx.get(s_idx)
        if not s:
            blocks.append({"type": "text", "text": f"[镜头 #{s_idx:02d}] 未找到该镜号。"})
            continue

        img_path = ""
        for key in ("frame_path", "gif_path", "webp_path"):
            cand = str(s.get(key) or "")
            if cand and os.path.isfile(cand):
                img_path = cand
                break

        vt, tt = _split_visual_and_text_tags(s.get("tags"))
        meta_line = (
            f"镜头 #{s_idx:02d} [{round(float(s.get('start') or 0), 2)}s - {round(float(s.get('end') or 0), 2)}s | "
            f"{round(float(s.get('duration') or 0), 2)}s]\n"
            f"口播：{(s.get('text') or '（无）').strip()}\n"
            f"花字：{(s.get('ocr_subtitle') or '（无）').strip()}\n"
            f"标签：画面[{', '.join(vt) or '无'}] / 文案[{', '.join(tt) or '无'}]"
        )
        blocks.append({"type": "text", "text": meta_line})

        if not img_path:
            blocks.append({"type": "text", "text": f"（镜头 #{s_idx:02d} 本地无可用静图/动图文件）"})
            continue

        try:
            with Image.open(img_path) as im:
                im = im.convert("RGB")
                w, h = im.size
                if max(w, h) > max_dim:
                    scale = max_dim / float(max(w, h))
                    im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=82, optimize=True)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            blocks.append({
                "type": "image",
                "data": b64,
                "mimeType": "image/jpeg",
            })
            loaded_count += 1
        except Exception as e:
            blocks.append({"type": "text", "text": f"（镜头 #{s_idx:02d} 图片读取失败：{e}）"})

    if not blocks:
        blocks.append({"type": "text", "text": "未匹配到可展示的镜头关键帧。"})
    else:
        blocks.insert(0, {
            "type": "text",
            "text": f"视频：{job.get('video_filename') or job.get('job_id')} ｜ 已载入 {loaded_count}/{len(requested)} 张镜头关键帧（<= {max_dim}px JPEG）",
        })
    return blocks


def tool_search_favorites(query: str = "", tag: str = "", limit: int = 20) -> Dict[str, Any]:
    from .favorites_db import init_db, list_favorites

    init_db()
    limit = max(1, min(100, int(limit or 20)))
    items = list_favorites(tag=(tag or "").strip() or None, search=(query or "").strip() or None)
    compact = []
    for it in items[:limit]:
        compact.append({
            "id": it.get("id"),
            "source_video": it.get("source_video") or "",
            "scene_index": it.get("scene_index"),
            "start_time": round(float(it.get("start_time") or 0), 2),
            "end_time": round(float(it.get("end_time") or 0), 2),
            "duration": round(float(it.get("duration") or 0), 2),
            "tags": it.get("tags") or "",
            "spoken_text": it.get("text") or "",
            "golden_quote": it.get("golden_quote") or "",
            "notes": it.get("notes") or "",
            "created_at": it.get("created_at") or "",
        })
    return {
        "total_matched": len(items),
        "returned_count": len(compact),
        "favorites": compact,
    }


# =============================================================================
# AI Saved Scripts Library (`data/ai_scripts.json`) + Shooting Excel/TXT Export
# =============================================================================

def _load_saved_scripts_raw() -> List[Dict[str, Any]]:
    with _SCRIPTS_IO_LOCK:
        try:
            if AI_SCRIPTS_FILE.is_file():
                data = json.loads(AI_SCRIPTS_FILE.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
        except Exception as e:
            logger.warning("Failed to read ai_scripts.json: %s", e)
        return []


def _write_saved_scripts_raw(items: List[Dict[str, Any]]) -> None:
    with _SCRIPTS_IO_LOCK:
        AI_SCRIPTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = AI_SCRIPTS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(AI_SCRIPTS_FILE)


def list_saved_scripts(product_name: str = "", query: str = "", limit: int = 30) -> Dict[str, Any]:
    limit = max(1, min(100, int(limit or 30)))
    items = _load_saved_scripts_raw()
    pn = (product_name or "").strip().lower()
    q = (query or "").strip().lower()
    matched = []
    for it in items:
        if pn and pn not in str(it.get("product_name") or "").lower():
            continue
        if q:
            hay = " ".join([
                str(it.get("title") or ""),
                str(it.get("product_name") or ""),
                str(it.get("hook_strategy") or ""),
                str(it.get("spoken_script") or ""),
            ]).lower()
            if q not in hay:
                continue
        matched.append(it)
    return {
        "total_count": len(items),
        "matched_count": len(matched),
        "scripts": matched[:limit],
    }


def delete_saved_script(script_id: str) -> Dict[str, Any]:
    sid = (script_id or "").strip()
    if not sid:
        raise ValueError("script_id 不能为空")
    with _SCRIPTS_IO_LOCK:
        items = _load_saved_scripts_raw()
        next_items = [it for it in items if str(it.get("id") or "") != sid]
        _write_saved_scripts_raw(next_items)
    return {"ok": True, "deleted": sid, "remaining": len(next_items)}


def _sanitize_export_stem(title: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (title or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._ ")
    return (s or "AI新脚本")[:50]


def _resolve_ref_media_for_shot(ref_job_id: str, ref_scene_index: Any) -> Tuple[str, str]:
    """Return (gif_path, frame_path) from a referenced disassembled scene if present."""
    if not ref_job_id or not ref_scene_index:
        return "", ""
    try:
        idx = int(ref_scene_index)
    except Exception:
        return "", ""
    job = _resolve_job_by_id_or_name(job_id=str(ref_job_id))
    if not job:
        return "", ""
    for i, sc in enumerate(job.get("scenes") or [], start=1):
        if int(sc.get("index") or i) == idx:
            gp = str(sc.get("gif_path") or "")
            fp = str(sc.get("frame_path") or "")
            return (gp if gp and os.path.isfile(gp) else ""), (fp if fp and os.path.isfile(fp) else "")
    return "", ""


def export_ai_script_to_txt(script: Dict[str, Any], out_dir: Optional[Path] = None) -> Path:
    target_dir = out_dir or AI_SCRIPTS_EXPORT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = _sanitize_export_stem(script.get("title") or script.get("product_name") or "AI新脚本")
    out_path = target_dir / f"{stem}_{ts}.txt"

    lines = [
        f"标题：{script.get('title') or '未命名脚本'}",
        f"关联产品：{script.get('product_name') or '未指定'}",
        f"钩子/思路：{script.get('hook_strategy') or '—'}",
        f"口播字数：{script.get('char_count') or 0} 字（预估 {script.get('est_duration_sec') or 0} 秒）",
        f"生成时间：{script.get('created_at') or ''}",
    ]
    if script.get("forbidden_hits"):
        lines.append(f"⚠️ 禁用词提醒：{', '.join(script['forbidden_hits'])}")
    lines.extend(["", "================ 纯口播提词版 ================", "", str(script.get("spoken_script") or "").strip()])

    scenes = script.get("scenes") or []
    if scenes:
        lines.extend(["", "", "================ 逐镜拍摄分镜表 ================", ""])
        for i, sc in enumerate(scenes, start=1):
            no = sc.get("shot_no") or i
            dur = sc.get("duration_sec") or ""
            dur_txt = f" ({dur}s)" if dur != "" else ""
            lines.append(f"【镜 {no:02d}{dur_txt}】")
            if sc.get("visual_guide"):
                lines.append(f"  画面拍摄：{sc['visual_guide']}")
            if sc.get("spoken_text"):
                lines.append(f"  口播台词：{sc['spoken_text']}")
            if sc.get("overlay_text"):
                lines.append(f"  屏幕花字：{sc['overlay_text']}")
            if sc.get("notes"):
                lines.append(f"  编导备注：{sc['notes']}")
            lines.append("")

    out_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return out_path


def export_ai_script_to_excel(script: Dict[str, Any], out_dir: Optional[Path] = None) -> Path:
    import xlsxwriter
    from PIL import Image

    target_dir = out_dir or AI_SCRIPTS_EXPORT_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = _sanitize_export_stem(script.get("title") or script.get("product_name") or "AI新脚本")
    out_path = target_dir / f"{stem}_拍摄分镜表_{ts}.xlsx"

    wb = xlsxwriter.Workbook(str(out_path))
    fmt_banner = wb.add_format({
        "bold": True, "font_size": 13, "font_color": "#111827", "bg_color": "#F3F4F6",
        "align": "left", "valign": "vcenter", "border": 1, "border_color": "#E5E7EB",
    })
    fmt_meta = wb.add_format({
        "font_size": 10, "font_color": "#4B5563", "bg_color": "#FAFAFA",
        "align": "left", "valign": "vcenter", "text_wrap": True, "border": 1, "border_color": "#E5E7EB",
    })
    fmt_head = wb.add_format({
        "bold": True, "font_size": 10.5, "font_color": "#FFFFFF", "bg_color": "#18181B",
        "align": "center", "valign": "vcenter", "border": 1, "border_color": "#27272A",
    })
    fmt_cell = wb.add_format({
        "font_size": 10, "font_color": "#111827", "align": "left", "valign": "vcenter",
        "text_wrap": True, "border": 1, "border_color": "#E5E7EB",
    })
    fmt_center = wb.add_format({
        "font_size": 10, "font_color": "#111827", "align": "center", "valign": "vcenter",
        "text_wrap": True, "border": 1, "border_color": "#E5E7EB",
    })
    fmt_warn = wb.add_format({
        "bold": True, "font_size": 10, "font_color": "#B45309", "bg_color": "#FEF3C7",
        "align": "left", "valign": "vcenter", "text_wrap": True, "border": 1, "border_color": "#F59E0B",
    })

    scenes = script.get("scenes") or []
    temp_thumbs: List[Path] = []

    try:
        if scenes:
            ws = wb.add_worksheet("拍摄分镜表")
            ws.set_column("A:A", 8)
            ws.set_column("B:B", 24)
            ws.set_column("C:C", 10)
            ws.set_column("D:D", 34)
            ws.set_column("E:E", 42)
            ws.set_column("F:F", 24)
            ws.set_column("G:G", 24)

            ws.set_row(0, 30)
            ws.merge_range(0, 0, 0, 6, f"SceneGIF AI 新脚本 · {script.get('title') or '未命名'}", fmt_banner)
            meta_str = (
                f"关联产品：{script.get('product_name') or '未指定'}  ｜  "
                f"字数：{script.get('char_count') or 0} 字（预估 {script.get('est_duration_sec') or 0}s）  ｜  "
                f"思路：{script.get('hook_strategy') or '—'}"
            )
            ws.set_row(1, 24)
            ws.merge_range(1, 0, 1, 6, meta_str, fmt_meta)

            headers = ["镜号", "参考原片画面", "时长(秒)", "新画面拍摄指导", "新口播台词", "屏幕花字", "编导备注"]
            ws.set_row(2, 26)
            for col_i, h in enumerate(headers):
                ws.write(2, col_i, h, fmt_head)
            ws.freeze_panes(3, 0)

            for row_i, sc in enumerate(scenes, start=3):
                shot_no = sc.get("shot_no") or (row_i - 2)
                dur = sc.get("duration_sec")
                dur_val = round(float(dur), 2) if dur not in (None, "") else ""
                ws.write(row_i, 0, int(shot_no) if str(shot_no).isdigit() else str(shot_no), fmt_center)
                ws.write(row_i, 1, "", fmt_center)
                ws.write(row_i, 2, dur_val, fmt_center)
                ws.write(row_i, 3, str(sc.get("visual_guide") or ""), fmt_cell)
                ws.write(row_i, 4, str(sc.get("spoken_text") or ""), fmt_cell)
                ws.write(row_i, 5, str(sc.get("overlay_text") or ""), fmt_cell)
                ws.write(row_i, 6, str(sc.get("notes") or ""), fmt_cell)

                gif_p, frame_p = _resolve_ref_media_for_shot(
                    str(sc.get("ref_job_id") or ""),
                    sc.get("ref_scene_index"),
                )
                media_p = gif_p or frame_p
                if media_p:
                    try:
                        with Image.open(media_p) as im:
                            w, h = im.size
                        max_w, max_h = 148, 168
                        scale = min(max_w / max(1, w), max_h / max(1, h), 1.0)
                        disp_h = max(60, int(h * scale))
                        ws.set_row(row_i, max(62, int(disp_h * 0.78) + 10))
                        ws.insert_image(
                            row_i, 1, media_p,
                            {"x_scale": scale, "y_scale": scale, "x_offset": 6, "y_offset": 4, "object_position": 1},
                        )
                    except Exception:
                        ws.set_row(row_i, 48)
                        ws.write(row_i, 1, f"参考镜 #{sc.get('ref_scene_index')}", fmt_center)
                else:
                    text_lines = max(
                        len(str(sc.get("spoken_text") or "")) // 22 + 1,
                        len(str(sc.get("visual_guide") or "")) // 18 + 1,
                        2,
                    )
                    ws.set_row(row_i, min(140, max(36, text_lines * 18)))

        # Spoken teleprompter sheet (always included)
        ws_txt = wb.add_worksheet("纯口播提词版")
        ws_txt.set_column("A:A", 18)
        ws_txt.set_column("B:B", 78)
        ws_txt.set_row(0, 30)
        ws_txt.merge_range(0, 0, 0, 1, f"纯口播提词版 · {script.get('title') or '未命名'}", fmt_banner)

        rows_meta = [
            ("关联产品", script.get("product_name") or "未指定"),
            ("钩子 / 创作思路", script.get("hook_strategy") or "—"),
            ("口播字数 / 预估时长", f"{script.get('char_count') or 0} 字 · 约 {script.get('est_duration_sec') or 0} 秒"),
            ("参考爆款视频", ", ".join(script.get("source_video_names") or script.get("source_job_ids") or []) or "—"),
            ("生成时间", script.get("created_at") or ""),
        ]
        r_cursor = 1
        for k, v in rows_meta:
            ws_txt.set_row(r_cursor, 24)
            ws_txt.write(r_cursor, 0, k, fmt_head)
            ws_txt.write(r_cursor, 1, str(v), fmt_cell)
            r_cursor += 1

        if script.get("forbidden_hits"):
            ws_txt.set_row(r_cursor, 26)
            ws_txt.write(r_cursor, 0, "禁用词预警", fmt_head)
            ws_txt.write(r_cursor, 1, "命中禁用词：" + "、".join(script["forbidden_hits"]), fmt_warn)
            r_cursor += 1

        spoken_full = str(script.get("spoken_script") or "").strip()
        line_cnt = max(6, len(spoken_full.splitlines()) + len(spoken_full) // 42 + 2)
        ws_txt.set_row(r_cursor, min(400, max(120, line_cnt * 19)))
        ws_txt.write(r_cursor, 0, "完整口播文案", fmt_head)
        ws_txt.write(r_cursor, 1, spoken_full, fmt_cell)
    finally:
        wb.close()
        for tp in temp_thumbs:
            try:
                tp.unlink(missing_ok=True)
            except Exception:
                pass

    return out_path


def save_new_script(
    title: str,
    spoken_script: str = "",
    product_name: str = "",
    scenes: Optional[List[Dict[str, Any]]] = None,
    source_job_ids: Optional[List[str]] = None,
    hook_strategy: str = "",
    export_format: str = "excel",
) -> Dict[str, Any]:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("新脚本标题 (title) 不能为空")

    clean_scenes: List[Dict[str, Any]] = []
    if isinstance(scenes, list):
        for i, sc in enumerate(scenes, start=1):
            if not isinstance(sc, dict):
                continue
            clean_scenes.append({
                "shot_no": sc.get("shot_no") or i,
                "duration_sec": sc.get("duration_sec", ""),
                "visual_guide": str(sc.get("visual_guide") or "").strip(),
                "spoken_text": str(sc.get("spoken_text") or "").strip(),
                "overlay_text": str(sc.get("overlay_text") or "").strip(),
                "ref_job_id": str(sc.get("ref_job_id") or "").strip(),
                "ref_scene_index": sc.get("ref_scene_index"),
                "notes": str(sc.get("notes") or "").strip(),
            })

    clean_spoken = (spoken_script or "").strip()
    if not clean_spoken and clean_scenes:
        clean_spoken = "\n".join(s["spoken_text"] for s in clean_scenes if s["spoken_text"])
    if not clean_spoken and not clean_scenes:
        raise ValueError("spoken_script 和 scenes 不能同时为空")

    # Automatic forbidden-word audit against matching Product Profile
    clean_prod = (product_name or "").strip()
    forbidden_raw = ""
    if clean_prod:
        prof = list_product_profiles(query=clean_prod)
        for p in prof.get("products") or []:
            if p["name"].lower() == clean_prod.lower():
                forbidden_raw = p.get("forbidden") or ""
                break
        if not forbidden_raw and prof.get("products"):
            forbidden_raw = prof["products"][0].get("forbidden") or ""

    audit_blob = clean_spoken + "\n" + "\n".join(
        f"{s['spoken_text']} {s['overlay_text']}" for s in clean_scenes
    )
    forbidden_hits = _check_forbidden_hits(audit_blob, forbidden_raw)

    char_count = len(re.sub(r"\s+", "", clean_spoken))
    est_dur = round(char_count / 4.2, 1) if char_count > 0 else round(
        sum(float(s.get("duration_sec") or 0) for s in clean_scenes if str(s.get("duration_sec") or "").replace(".", "", 1).isdigit()),
        1,
    )

    src_ids = [str(x).strip() for x in (source_job_ids or []) if str(x).strip()]
    src_names: List[str] = []
    for jid in src_ids:
        job = _resolve_job_by_id_or_name(job_id=jid)
        if job and job.get("video_filename"):
            src_names.append(str(job["video_filename"]))

    record: Dict[str, Any] = {
        "id": f"script_{int(time.time())}_{uuid.uuid4().hex[:6]}",
        "title": clean_title,
        "product_name": clean_prod,
        "hook_strategy": (hook_strategy or "").strip(),
        "spoken_script": clean_spoken,
        "scenes": clean_scenes,
        "source_job_ids": src_ids,
        "source_video_names": src_names,
        "char_count": char_count,
        "est_duration_sec": est_dur,
        "scene_count": len(clean_scenes),
        "forbidden_hits": forbidden_hits,
        "export_paths": {},
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    fmt = (export_format or "none").strip().lower()
    export_paths: Dict[str, str] = {}
    if fmt in ("txt", "both"):
        export_paths["txt"] = str(export_ai_script_to_txt(record))
    if fmt in ("excel", "xlsx", "both"):
        export_paths["excel"] = str(export_ai_script_to_excel(record))
    record["export_paths"] = export_paths

    with _SCRIPTS_IO_LOCK:
        items = _load_saved_scripts_raw()
        items.insert(0, record)
        _write_saved_scripts_raw(items[:300])

    return {
        "ok": True,
        "script_id": record["id"],
        "title": record["title"],
        "product_name": record["product_name"],
        "char_count": char_count,
        "est_duration_sec": est_dur,
        "scene_count": len(clean_scenes),
        "forbidden_hits": forbidden_hits,
        "compliance_passed": len(forbidden_hits) == 0,
        "export_paths": export_paths,
        "message": (
            f"已保存新脚本「{clean_title}」"
            + (f"（⚠️ 注意命中禁用词：{', '.join(forbidden_hits)}）" if forbidden_hits else "（已通过禁用词合规检查）")
        ),
    }


# =============================================================================
# MCP Tool, Resource, and Prompt Definitions
# =============================================================================

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_videos",
        "description": (
            "浏览或搜索 SceneGIF 本地已拆解的爆款视频库。返回每条视频的 job_id、文件名、时长、镜数、"
            "前3秒钩子预览、高频画面/文案标签及抖音/小红书点赞评论收藏等互动数据。"
            "写新脚本前请优先调用此工具挑选参考爆款。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "可选，按视频名、口播台词或标签模糊搜索"},
                "limit": {"type": "integer", "description": "返回条数（默认 20，最大 100）", "default": 20},
                "sort_by": {
                    "type": "string",
                    "enum": ["newest", "likes", "scenes"],
                    "description": "排序方式：newest(最新)、likes(点赞最高)、scenes(镜头最多)",
                    "default": "newest",
                },
            },
        },
    },
    {
        "name": "get_video_storyboard",
        "description": (
            "获取某条已拆解视频的完整结构化分镜数据：包含节奏指标（总时长/镜数/平均镜长/语速）、"
            "黄金前3秒镜头、连贯完整口播稿、以及逐镜起止时间/快慢切节奏/口播台词/画面花字/画面标签/文案标签。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "视频任务 ID（来自 list_videos）"},
                "video_name": {"type": "string", "description": "可选，若不知道 job_id 可传视频名关键词模糊匹配"},
                "include_scene_paths": {"type": "boolean", "description": "是否附带本地静图/GIF路径（默认 false）", "default": False},
            },
        },
    },
    {
        "name": "get_scene_frames",
        "description": (
            "按镜头编号拉取高清压缩关键帧图片（每次最多 6 镜），让你直接看到前3秒钩子、产品特写、涂抹质地等具体画面构图与字幕排版，"
            "写出画文严丝合缝的高转化新脚本。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "视频任务 ID"},
                "video_name": {"type": "string", "description": "可选，视频名模糊匹配"},
                "scene_indices": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "要查看的镜号列表（1-based，如 [1, 2, 5]，不填默认返回前3镜）",
                },
                "max_dimension": {"type": "integer", "description": "图片最大边长像素（默认 640）", "default": 640},
            },
        },
    },
    {
        "name": "search_favorites",
        "description": (
            "检索 SceneGIF「爆款灵感库」中用户手工收藏的高转化分镜、爆款金句与编导笔记，"
            "支持按标签（如「痛点引入」「产品特写」「成分展示」）和关键词筛选。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "按台词、金句、笔记或来源视频名搜索"},
                "tag": {"type": "string", "description": "按标签精准筛选"},
                "limit": {"type": "integer", "description": "返回条数（默认 20）", "default": 20},
            },
        },
    },
    {
        "name": "list_product_profiles",
        "description": (
            "读取 SceneGIF 本地多产品档案库，获取全部（或指定品类/关键词）产品的核心卖点、目标人群/痛点、"
            "价格与活动机制、以及必须严格遵守的禁用词红线。写新文案前请先调用此工具核对目标产品档案。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "可选，按产品名、简称、品类或卖点模糊匹配"},
                "category": {"type": "string", "description": "可选，按品类精准筛选"},
            },
        },
    },
    {
        "name": "save_product_profile",
        "description": (
            "在 SceneGIF 本地产品档案库中新建或更新一个产品档案（支持多产品共存）。"
            "当用户把产品详情页文字、PDF 卖点资料发给你时，可直接提炼结构化 5 字段调用此工具入库，软件界面实时同步显示。"
        ),
        "inputSchema": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "description": "产品名称（必填，如「绿瓶抗老精华油」）"},
                "category": {"type": "string", "description": "品牌或品类标签（如「护肤-精华油」）"},
                "aliases": {"type": "string", "description": "常用简称/别称（逗号分隔，如「绿瓶,小绿瓶」）"},
                "audience": {"type": "string", "description": "目标人群与核心痛点"},
                "points": {"type": "string", "description": "核心卖点、成分与差异化优势"},
                "price": {"type": "string", "description": "价格与活动优惠机制"},
                "forbidden": {"type": "string", "description": "禁用词/避坑红线（逗号分隔，含竞品名与违禁词）"},
                "set_as_default": {"type": "boolean", "description": "是否设为当前默认产品", "default": False},
            },
        },
    },
    {
        "name": "save_new_script",
        "description": (
            "将写好的新口播文案或逐镜拍摄分镜脚本保存到 SceneGIF「AI 新脚本」库中，自动执行关联产品禁用词合规体检，"
            "并可一键导出带原爆款参考动图的拍摄分镜 Excel (.xlsx) 或纯口播 TXT 文件。"
        ),
        "inputSchema": {
            "type": "object",
            "required": ["title"],
            "properties": {
                "title": {"type": "string", "description": "新脚本标题（如「精华油-熬夜痛点反差版」）"},
                "product_name": {"type": "string", "description": "关联的产品档案名称（用于自动做禁用词检查和归类）"},
                "hook_strategy": {"type": "string", "description": "前3秒钩子策略与创作思路简述"},
                "spoken_script": {"type": "string", "description": "完整的纯口播提词版文案（自然换行，一句一行）"},
                "scenes": {
                    "type": "array",
                    "description": "可选，逐镜新拍摄分镜列表；填写 ref_job_id 与 ref_scene_index 后导出 Excel 会自动嵌入原爆款参考动图",
                    "items": {
                        "type": "object",
                        "properties": {
                            "shot_no": {"type": "integer", "description": "镜号（1, 2, 3...）"},
                            "duration_sec": {"type": "number", "description": "建议时长（秒）"},
                            "visual_guide": {"type": "string", "description": "新画面拍摄与动作指导"},
                            "spoken_text": {"type": "string", "description": "本镜对应的口播台词"},
                            "overlay_text": {"type": "string", "description": "建议屏幕花字/贴片文案"},
                            "ref_job_id": {"type": "string", "description": "可选，参考的原爆款视频 job_id"},
                            "ref_scene_index": {"type": "integer", "description": "可选，参考的原爆款镜号（用于自动贴参考动图）"},
                            "notes": {"type": "string", "description": "编导备注/音效/灯光提示"},
                        },
                    },
                },
                "source_job_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "参考的原爆款视频 job_id 列表",
                },
                "export_format": {
                    "type": "string",
                    "enum": ["none", "txt", "excel", "both"],
                    "description": "是否同时导出本地文件（默认 excel，推荐导出带参考动图的拍摄分镜表）",
                    "default": "excel",
                },
            },
        },
    },
    {
        "name": "list_saved_scripts",
        "description": "查看历史通过 AI 生成并保存在 SceneGIF 中的新脚本列表，方便按产品名检索或基于旧版继续精修。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_name": {"type": "string", "description": "按关联产品名筛选"},
                "query": {"type": "string", "description": "按标题或台词关键词搜索"},
                "limit": {"type": "integer", "description": "返回条数（默认 20）", "default": 20},
            },
        },
    },
]

MCP_PROMPTS: List[Dict[str, Any]] = [
    {
        "name": "rewrite_single_viral",
        "description": "单条 1:1 爆款换品仿写：卡原片节奏与字数、保留钩子结构、替换卖点并严守禁用词红线。",
        "arguments": [
            {"name": "video_query", "description": "参考爆款视频名关键词或 job_id", "required": True},
            {"name": "product_name", "description": "目标产品档案名称（不填则自动查产品库）", "required": False},
        ],
    },
    {
        "name": "fuse_multi_virals",
        "description": "多条爆款融梗写新片：横向对比 3~5 条高赞视频，融合最优前3秒钩子、实测中段与转化结尾输出 3 版新脚本。",
        "arguments": [
            {"name": "topic", "description": "赛道或视频关键词（如 卸妆油 / 精华 / 抗老）", "required": False},
            {"name": "product_name", "description": "目标产品档案名称", "required": False},
        ],
    },
    {
        "name": "assemble_from_favorites",
        "description": "爆款灵感库拼镜成片：从用户收藏的高转化镜头中挑选 6~8 镜，拼装成带参考动图的新片拍摄分镜表。",
        "arguments": [
            {"name": "tag", "description": "可选，重点标签或关键词", "required": False},
            {"name": "product_name", "description": "目标产品档案名称", "required": False},
        ],
    },
]

MCP_RESOURCES: List[Dict[str, Any]] = [
    {
        "uri": "scenegif://products",
        "name": "SceneGIF 多产品档案库",
        "description": "本地保存的全部产品名称、品类、卖点、受众、价格机制与禁用词红线",
        "mimeType": "application/json",
    },
    {
        "uri": "scenegif://videos/recent",
        "name": "SceneGIF 最近拆解的爆款视频库",
        "description": "最近 20 条已拆解视频概览（含前3秒钩子与点赞评论收藏数据）",
        "mimeType": "application/json",
    },
    {
        "uri": "scenegif://scripts/recent",
        "name": "SceneGIF AI 新脚本库",
        "description": "最近保存的 20 条 AI 新生成脚本记录",
        "mimeType": "application/json",
    },
]


def _get_prompt_messages(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    args = arguments or {}
    prod = str(args.get("product_name") or "").strip()
    prod_hint = f"目标产品为「{prod}」，请先调用 list_product_profiles 读取其完整卖点与禁用词红线。" if prod else "请先调用 list_product_profiles 查看本地产品档案库；若存在多个产品且未指明，请先询问确认后再动笔。"

    if name == "rewrite_single_viral":
        vq = str(args.get("video_query") or "").strip()
        text = (
            f"请作为资深短视频爆款编导，调用 SceneGIF MCP 工具完成单条爆款 1:1 换品仿写：\n"
            f"1. 调用 list_videos(query={vq!r}) 找到目标视频，再用 get_video_storyboard 读取完整分镜骨架与节奏；\n"
            f"2. 调用 get_scene_frames 查看前 3 秒钩子镜头（如 [1, 2, 3]）确认真实画面构图；\n"
            f"3. {prod_hint}\n"
            f"4. 严格保留原片的钩子逻辑、情绪转折和总字数（±10% 以内），严禁残留原竞品品牌名与专利成分，严格避开禁用词；\n"
            f"5. 同时输出「纯口播提词版」与「逐镜新拍摄分镜表」（标注 ref_job_id 与 ref_scene_index 以便关联参考动图），确认满意后可调用 save_new_script 保存并导出 Excel。"
        )
        return {"description": "单条 1:1 爆款换品仿写", "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}

    if name == "fuse_multi_virals":
        topic = str(args.get("topic") or "").strip()
        text = (
            f"请作为年消耗千万级短视频编导总监，调用 SceneGIF MCP 工具做多条爆款融梗创作：\n"
            f"1. 调用 list_videos(query={topic!r}, sort_by='likes', limit=8) 挑选 3~5 条高赞爆款，逐条调用 get_video_storyboard 拉取分镜骨架；\n"
            f"2. {prod_hint}\n"
            f"3. 先用简洁表格对比这几条爆款的前 3 秒钩子、中段信任/实测与结尾转化共性；\n"
            f"4. 融梗输出 3 版不同切入点的新脚本（每版包含：钩子策略 + 纯口播提词版 + 逐镜拍摄分镜），严守禁用词红线；\n"
            f"5. 询问用户偏好哪一版，并支持一键调用 save_new_script 导出带参考动图的拍摄 Excel。"
        )
        return {"description": "多条爆款融梗写新片", "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}

    if name == "assemble_from_favorites":
        tag = str(args.get("tag") or "").strip()
        text = (
            f"请调用 SceneGIF MCP 的 search_favorites(tag={tag!r}) 检索用户「爆款灵感库」收藏的高转化镜头与金句。\n"
            f"{prod_hint}\n"
            f"请从中挑选 6~8 个互补镜头，按「前3秒视觉/痛点钩子 → 场景代入 → 产品卖点实测 → 机制促单收口」顺序，"
            f"拼装成一条 25~40 秒的新片分镜脚本（同时给出纯口播提词版与逐镜拍摄指导），确认后调用 save_new_script 保存并导出。"
        )
        return {"description": "爆款灵感库拼镜成片", "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}

    raise KeyError(f"Unknown prompt: {name}")


def _read_resource(uri: str) -> Dict[str, Any]:
    if uri == "scenegif://products":
        payload = list_product_profiles()
    elif uri == "scenegif://videos/recent":
        payload = tool_list_videos(limit=20, sort_by="newest")
    elif uri == "scenegif://scripts/recent":
        payload = list_saved_scripts(limit=20)
    else:
        raise KeyError(f"Unknown resource URI: {uri}")
    return {
        "contents": [{
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(payload, ensure_ascii=False, indent=2),
        }]
    }


def _dispatch_tool_call(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    a = args if isinstance(args, dict) else {}
    if tool_name == "list_videos":
        res = tool_list_videos(
            query=str(a.get("query") or ""),
            limit=int(a.get("limit") or 20),
            sort_by=str(a.get("sort_by") or "newest"),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "get_video_storyboard":
        res = tool_get_video_storyboard(
            job_id=str(a.get("job_id") or ""),
            video_name=str(a.get("video_name") or ""),
            include_scene_paths=bool(a.get("include_scene_paths", False)),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "get_scene_frames":
        blocks = tool_get_scene_frames(
            job_id=str(a.get("job_id") or ""),
            video_name=str(a.get("video_name") or ""),
            scene_indices=a.get("scene_indices"),
            max_dimension=int(a.get("max_dimension") or 640),
        )
        return {"content": blocks, "isError": False}

    if tool_name == "search_favorites":
        res = tool_search_favorites(
            query=str(a.get("query") or ""),
            tag=str(a.get("tag") or ""),
            limit=int(a.get("limit") or 20),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "list_product_profiles":
        res = list_product_profiles(
            query=str(a.get("query") or ""),
            category=str(a.get("category") or ""),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "save_product_profile":
        res = save_product_profile(
            name=str(a.get("name") or ""),
            category=str(a.get("category") or ""),
            aliases=str(a.get("aliases") or ""),
            audience=str(a.get("audience") or ""),
            points=str(a.get("points") or ""),
            price=str(a.get("price") or ""),
            forbidden=str(a.get("forbidden") or ""),
            set_as_default=bool(a.get("set_as_default", False)),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "save_new_script":
        res = save_new_script(
            title=str(a.get("title") or ""),
            spoken_script=str(a.get("spoken_script") or ""),
            product_name=str(a.get("product_name") or ""),
            scenes=a.get("scenes"),
            source_job_ids=a.get("source_job_ids"),
            hook_strategy=str(a.get("hook_strategy") or ""),
            export_format=str(a.get("export_format") or "excel"),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "list_saved_scripts":
        res = list_saved_scripts(
            product_name=str(a.get("product_name") or ""),
            query=str(a.get("query") or ""),
            limit=int(a.get("limit") or 20),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    raise KeyError(f"Unknown tool: {tool_name}")


# =============================================================================
# Streamable HTTP JSON-RPC 2.0 Server Manager (Dual-Stack IPv4 + IPv6 Localhost)
# =============================================================================

class _MCPManager:
    def __init__(self) -> None:
        self._servers: List[ThreadingHTTPServer] = []
        self._threads: List[threading.Thread] = []
        self.running: bool = False
        self.port: int = MCP_DEFAULT_PORT
        self.started_at: str = ""
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.request_count: int = 0
        self.last_call_at: str = ""
        self.last_tool_name: str = ""
        self.last_client_name: str = ""
        self.last_error: str = ""

    def endpoint_url(self) -> str:
        return f"http://localhost:{self.port}{MCP_ENDPOINT_PATH}"

    def status_dict(self) -> Dict[str, Any]:
        with _STATE_LOCK:
            prefs = _read_preferences()
            enabled = bool(prefs.get("mcp_enabled", True))
            desired_port = int(prefs.get("mcp_port") or MCP_DEFAULT_PORT)
            url = self.endpoint_url()
            return {
                "ok": True,
                "server_name": MCP_SERVER_NAME,
                "enabled": enabled,
                "running": self.running,
                "port": self.port,
                "desired_port": desired_port,
                "endpoint_url": url,
                "alt_url": f"http://127.0.0.1:{self.port}{MCP_ENDPOINT_PATH}",
                "started_at": self.started_at,
                "request_count": self.request_count,
                "last_call_at": self.last_call_at,
                "last_tool_name": self.last_tool_name,
                "last_client_name": self.last_client_name,
                "active_sessions": len(self.sessions),
                "tool_count": len(MCP_TOOLS),
                "prompt_count": len(MCP_PROMPTS),
                "tools": [{"name": t["name"], "description": t["description"]} for t in MCP_TOOLS],
                "last_error": self.last_error,
            }

    def record_call(self, method: str, tool_name: str = "", client_name: str = "") -> None:
        with _STATE_LOCK:
            self.request_count += 1
            self.last_call_at = datetime.now().strftime("%H:%M:%S")
            if tool_name:
                self.last_tool_name = tool_name
            elif method and method != "ping":
                self.last_tool_name = method
            if client_name:
                self.last_client_name = client_name

    def _find_available_port(self, preferred: int) -> int:
        for cand in [preferred] + list(range(MCP_DEFAULT_PORT, MCP_DEFAULT_PORT + 25)):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    s.bind(("127.0.0.1", cand))
                    return cand
            except OSError:
                continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def start(self, preferred_port: Optional[int] = None) -> Dict[str, Any]:
        with _STATE_LOCK:
            prefs = _read_preferences()
            target_port = int(preferred_port or prefs.get("mcp_port") or MCP_DEFAULT_PORT)
            if self.running and self.port == target_port:
                return self.status_dict()
            if self.running:
                self.stop()

            self.last_error = ""
            chosen_port = self._find_available_port(target_port)

            class _FastIPv4Server(ThreadingHTTPServer):
                allow_reuse_address = True
                daemon_threads = True

                def server_bind(self_srv):
                    socketserver.TCPServer.server_bind(self_srv)
                    h, p = self_srv.server_address[:2]
                    self_srv.server_name = h
                    self_srv.server_port = p

            class _FastIPv6Server(ThreadingHTTPServer):
                address_family = socket.AF_INET6
                allow_reuse_address = True
                daemon_threads = True

                def server_bind(self_srv):
                    try:
                        self_srv.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    except Exception:
                        pass
                    socketserver.TCPServer.server_bind(self_srv)
                    h, p = self_srv.server_address[:2]
                    self_srv.server_name = h
                    self_srv.server_port = p

            servers: List[ThreadingHTTPServer] = []
            threads: List[threading.Thread] = []

            try:
                srv4 = _FastIPv4Server(("127.0.0.1", chosen_port), _MCPHTTPHandler)
                servers.append(srv4)
            except Exception as e:
                self.last_error = f"绑定 127.0.0.1:{chosen_port} 失败：{e}"
                self.running = False
                return self.status_dict()

            # Best-effort IPv6 ::1 listener on the exact same port so `localhost` on macOS connects with 0ms delay
            try:
                srv6 = _FastIPv6Server(("::1", chosen_port), _MCPHTTPHandler)
                servers.append(srv6)
            except Exception:
                pass

            for idx, srv in enumerate(servers):
                t = threading.Thread(
                    target=srv.serve_forever,
                    name=f"scenegif-mcp-{idx}",
                    daemon=True,
                )
                t.start()
                threads.append(t)

            self._servers = servers
            self._threads = threads
            self.port = chosen_port
            self.running = True
            self.started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            logger.info("SceneGIF MCP Server listening on %s (%d stack(s))", self.endpoint_url(), len(servers))
            return self.status_dict()

    def stop(self) -> Dict[str, Any]:
        with _STATE_LOCK:
            servers = list(self._servers)
            self._servers = []
            self._threads = []
            self.running = False
        for srv in servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        return self.status_dict()


_MCP_MANAGER = _MCPManager()
atexit.register(_MCP_MANAGER.stop)


def _is_localhost_host(host_header: str) -> bool:
    if not host_header:
        return True
    h = host_header.strip().lower()
    if h.startswith("[::1]"):
        return True
    host_only = h.split(":", 1)[0]
    return host_only in ("localhost", "127.0.0.1", "::1")


def _jsonrpc_ok(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_err(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_mcp_jsonrpc_message(
    msg: Dict[str, Any],
    session_id: str = "",
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Process a single MCP JSON-RPC 2.0 request/notification. Returns (response_or_None, session_id)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _jsonrpc_err(None, -32600, "Invalid JSON-RPC 2.0 request"), session_id

    method = str(msg.get("method") or "").strip()
    has_id = "id" in msg and msg.get("id") is not None
    req_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications (no id) -> acknowledge with HTTP 202 and no body
    if not has_id:
        if method == "notifications/initialized":
            _MCP_MANAGER.record_call("initialized")
        return None, session_id

    try:
        if method == "initialize":
            client_proto = str(params.get("protocolVersion") or SUPPORTED_PROTOCOL_VERSIONS[0])
            negotiated = client_proto if client_proto in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[1]
            client_info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
            client_name = str(client_info.get("name") or "外部 AI 客户端")
            new_sid = session_id or uuid.uuid4().hex
            with _STATE_LOCK:
                _MCP_MANAGER.sessions[new_sid] = {
                    "client_name": client_name,
                    "created_at": time.time(),
                }
            _MCP_MANAGER.record_call("initialize", client_name=client_name)
            return _jsonrpc_ok(req_id, {
                "protocolVersion": negotiated,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {
                    "name": MCP_SERVER_NAME,
                    "title": "SceneGIF 智能分镜与爆款脚本库",
                    "version": _read_app_version(),
                },
                "instructions": (
                    "你已连接到用户的本地 SceneGIF 爆款视频拆解与产品档案库。"
                    "写新文案时建议先调用 list_videos / get_video_storyboard（必要时用 get_scene_frames 查看关键帧）"
                    "和 list_product_profiles 读取对应产品的卖点与禁用词红线；定稿后可调用 save_new_script 保存并导出拍摄分镜 Excel。"
                ),
            }), new_sid

        if method == "ping":
            return _jsonrpc_ok(req_id, {}), session_id

        if method == "tools/list":
            _MCP_MANAGER.record_call("tools/list")
            return _jsonrpc_ok(req_id, {"tools": MCP_TOOLS}), session_id

        if method == "tools/call":
            tool_name = str(params.get("name") or "").strip()
            tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            _MCP_MANAGER.record_call("tools/call", tool_name=tool_name)
            try:
                res = _dispatch_tool_call(tool_name, tool_args)
                return _jsonrpc_ok(req_id, res), session_id
            except KeyError as ke:
                return _jsonrpc_err(req_id, -32601, str(ke)), session_id
            except Exception as te:
                return _jsonrpc_ok(req_id, {
                    "content": [{"type": "text", "text": f"工具执行失败：{te}"}],
                    "isError": True,
                }), session_id

        if method == "prompts/list":
            _MCP_MANAGER.record_call("prompts/list")
            return _jsonrpc_ok(req_id, {"prompts": MCP_PROMPTS}), session_id

        if method == "prompts/get":
            pname = str(params.get("name") or "").strip()
            pargs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            _MCP_MANAGER.record_call("prompts/get", tool_name=pname)
            try:
                res = _get_prompt_messages(pname, pargs)
                return _jsonrpc_ok(req_id, res), session_id
            except KeyError as ke:
                return _jsonrpc_err(req_id, -32602, str(ke)), session_id

        if method == "resources/list":
            _MCP_MANAGER.record_call("resources/list")
            return _jsonrpc_ok(req_id, {"resources": MCP_RESOURCES}), session_id

        if method == "resources/read":
            uri = str(params.get("uri") or "").strip()
            _MCP_MANAGER.record_call("resources/read", tool_name=uri)
            try:
                res = _read_resource(uri)
                return _jsonrpc_ok(req_id, res), session_id
            except KeyError as ke:
                return _jsonrpc_err(req_id, -32602, str(ke)), session_id

        return _jsonrpc_err(req_id, -32601, f"Method not found: {method}"), session_id
    except Exception as e:
        logger.exception("MCP JSON-RPC error on %s", method)
        return _jsonrpc_err(req_id, -32603, f"Internal error: {e}"), session_id


class _MCPHTTPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy per-request stderr logs
        pass

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, Authorization")
        self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id, MCP-Protocol-Version")

    def _send_json(self, status: int, payload: Any, session_id: str = "") -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        if session_id:
            self.send_header("Mcp-Session-Id", session_id)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_origin_guard(self) -> bool:
        if not _is_localhost_host(self.headers.get("Host", "")):
            self._send_json(403, {"error": "Forbidden: localhost only"})
            return False
        return True

    def _is_mcp_path(self, path: str) -> bool:
        p = path.rstrip("/") or "/"
        return p in ("/scenegif-mcp", "/mcp", "/")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if not self._check_origin_guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        p = parsed.path.rstrip("/") or "/"
        if p == "/health":
            self._send_json(200, _MCP_MANAGER.status_dict())
            return
        if self._is_mcp_path(p):
            accept = (self.headers.get("Accept") or "").lower()
            if "text/event-stream" in accept:
                # Streamable HTTP optional GET SSE stream — return 405 per spec when server does not push server-initiated events
                self.send_response(405)
                self._send_cors_headers()
                self.send_header("Allow", "POST, DELETE, OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(200, {
                "server": MCP_SERVER_NAME,
                "status": "ready",
                "endpoint": _MCP_MANAGER.endpoint_url(),
                "protocol": "MCP Streamable HTTP (JSON-RPC 2.0)",
                "tools": len(MCP_TOOLS),
            })
            return
        self._send_json(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        if not self._check_origin_guard():
            return
        sid = (self.headers.get("Mcp-Session-Id") or "").strip()
        if sid:
            with _STATE_LOCK:
                _MCP_MANAGER.sessions.pop(sid, None)
        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        if not self._check_origin_guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        if not self._is_mcp_path(parsed.path):
            self._send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception as e:
            self._send_json(400, _jsonrpc_err(None, -32700, f"Parse error: {e}"))
            return

        sid = (self.headers.get("Mcp-Session-Id") or "").strip()

        if isinstance(payload, list):
            responses = []
            for item in payload:
                resp, sid = handle_mcp_jsonrpc_message(item, session_id=sid)
                if resp is not None:
                    responses.append(resp)
            if not responses:
                self.send_response(202)
                self._send_cors_headers()
                if sid:
                    self.send_header("Mcp-Session-Id", sid)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(200, responses, session_id=sid)
            return

        resp, sid = handle_mcp_jsonrpc_message(payload, session_id=sid)
        if resp is None:
            self.send_response(202)
            self._send_cors_headers()
            if sid:
                self.send_header("Mcp-Session-Id", sid)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_json(200, resp, session_id=sid)


# =============================================================================
# Public Lifecycle API (called from server.py)
# =============================================================================

def ensure_mcp_started_from_prefs() -> Dict[str, Any]:
    prefs = _read_preferences()
    if bool(prefs.get("mcp_enabled", True)):
        return _MCP_MANAGER.start(preferred_port=int(prefs.get("mcp_port") or MCP_DEFAULT_PORT))
    return _MCP_MANAGER.status_dict()


def get_mcp_status() -> Dict[str, Any]:
    return _MCP_MANAGER.status_dict()


def configure_mcp(enabled: Optional[bool] = None, port: Optional[int] = None) -> Dict[str, Any]:
    updates: Dict[str, Any] = {}
    if enabled is not None:
        updates["mcp_enabled"] = bool(enabled)
    if port is not None:
        p = int(port)
        if p < 1024 or p > 65535:
            raise ValueError("端口必须在 1024 ~ 65535 之间")
        updates["mcp_port"] = p
    prefs = _write_preferences(updates) if updates else _read_preferences()
    if bool(prefs.get("mcp_enabled", True)):
        return _MCP_MANAGER.start(preferred_port=int(prefs.get("mcp_port") or MCP_DEFAULT_PORT))
    return _MCP_MANAGER.stop()

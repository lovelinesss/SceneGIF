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

        orig_key = (original_name or "").strip()
        if orig_key and orig_key != clean_name:
            if any(p["name"] == clean_name for p in products):
                raise ValueError(f"已存在名为「{clean_name}」的产品档案，请更换名称或直接编辑该档案")

        match_key = (orig_key or clean_name).strip()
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
    """Split scene tags into (visual_tags, text_tags) using SceneGIF's tag dictionary categories."""
    if isinstance(tags_raw, list):
        raw_str = ", ".join(str(x).strip() for x in tags_raw if str(x).strip())
    else:
        raw_str = str(tags_raw or "").strip()
    if not raw_str:
        return [], []
    # Normalize ASCII colon prefixes to full-width so visual_tagger's splitter handles both
    norm_str = raw_str.replace("画面:", "画面：").replace("文案:", "文案：")
    try:
        from .visual_tagger import split_tags_by_category
        return split_tags_by_category(norm_str)
    except Exception:
        visual: List[str] = []
        text_t: List[str] = []
        for item in [x.strip() for x in re.split(r"[,，、;；|]+", raw_str) if x.strip()]:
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
    """Unified 4-tier shot pacing taxonomy matching the Workbench rhythm track."""
    d = float(duration_sec or 0)
    if d < 1.5:
        return "快切"
    if d < 3.0:
        return "偏快"
    if d <= 5.0:
        return "常规"
    return "长镜头"


def _fmt_timecode(sec: float, fps: int = 30) -> str:
    s = max(0.0, float(sec or 0.0))
    safe_fps = max(1, min(120, int(fps or 30)))
    total_frames = int(round(s * safe_fps))
    ff = total_frames % safe_fps
    total_secs = total_frames // safe_fps
    hh = total_secs // 3600
    mm = (total_secs % 3600) // 60
    ss = total_secs % 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def _build_editing_rhythm_data(scenes: List[Dict[str, Any]], total_dur: float, fps: int = 30) -> Dict[str, Any]:
    """Compute a machine-exact editing rhythm blueprint (decoupled from script copywriting)."""
    tier_counts = {"快切": 0, "偏快": 0, "常规": 0, "长镜头": 0}
    durations: List[float] = []
    cut_timestamps: List[float] = []
    cuts: List[Dict[str, Any]] = []
    opening_durs: List[float] = []
    first_half_durs: List[float] = []
    second_half_durs: List[float] = []
    half_point = total_dur / 2.0 if total_dur > 0 else 0.0
    n_scenes = len(scenes)

    for idx_i, s in enumerate(scenes, start=1):
        s_idx = int(s.get("index") or idx_i)
        start = round(float(s.get("start") or 0), 2)
        end = round(float(s.get("end") or 0), 2)
        dur = round(float(s.get("duration") or max(0.0, end - start)), 2)
        pace = _pace_label(dur)
        tier_counts[pace] += 1
        durations.append(dur)
        cut_timestamps.append(start)

        if start < 3.5:
            opening_durs.append(dur)
        mid_t = start + dur / 2.0
        if mid_t <= half_point or half_point <= 0:
            first_half_durs.append(dur)
        else:
            second_half_durs.append(dur)

        visual_tags, _ = _split_visual_and_text_tags(s.get("tags"))
        spoken = str(s.get("text") or "").strip()

        role_hints: List[str] = []
        if start < 3.5:
            role_hints.append("前3秒起势")
        if idx_i == n_scenes:
            role_hints.append("结尾收束")
        if dur < 1.5:
            role_hints.append("快切冲击")
        elif dur > 5.0:
            role_hints.append("长镜停留")
        role_hint = " / ".join(role_hints) if role_hints else "常规推进"

        vfx_tag = str(s.get("vfx_tag") or "").strip()
        cut_entry: Dict[str, Any] = {
            "index": s_idx,
            "start": start,
            "end": end,
            "duration": dur,
            "timecode_start": _fmt_timecode(start, fps),
            "timecode_end": _fmt_timecode(end, fps),
            "pace": pace,
            "visual_tags": visual_tags,
            "has_speech": bool(spoken),
            "role_hint": role_hint,
        }
        if vfx_tag:
            cut_entry["vfx_tag"] = vfx_tag
        cuts.append(cut_entry)

    sorted_durs = sorted(durations)
    if sorted_durs:
        mid = len(sorted_durs) // 2
        median_dur = (
            sorted_durs[mid]
            if len(sorted_durs) % 2 == 1
            else (sorted_durs[mid - 1] + sorted_durs[mid]) / 2.0
        )
        min_dur = sorted_durs[0]
        max_dur = sorted_durs[-1]
    else:
        median_dur = min_dur = max_dur = 0.0

    avg_dur = round(total_dur / n_scenes, 2) if n_scenes else 0.0
    cuts_per_min = round(n_scenes / (total_dur / 60.0), 1) if total_dur > 0.5 and n_scenes else 0.0

    speed_distribution = {
        k: {
            "count": v,
            "ratio_pct": round((v / n_scenes) * 100.0, 1) if n_scenes else 0.0,
        }
        for k, v in tier_counts.items()
    }

    open_avg = round(sum(opening_durs) / len(opening_durs), 2) if opening_durs else 0.0
    first_avg = round(sum(first_half_durs) / len(first_half_durs), 2) if first_half_durs else 0.0
    second_avg = round(sum(second_half_durs) / len(second_half_durs), 2) if second_half_durs else 0.0

    # Detect clear tempo shift pivots between consecutive shots
    rhythm_shifts: List[Dict[str, Any]] = []
    for i in range(1, len(cuts)):
        prev_c, cur_c = cuts[i - 1], cuts[i]
        pd, cd = prev_c["duration"], cur_c["duration"]
        if (pd < 1.5 and cd >= 3.5) or (pd >= 3.5 and cd < 1.5) or (pd > 0 and (cd / pd >= 3.0 or pd / max(cd, 0.1) >= 3.0)):
            direction = "减速停留" if cd > pd else "骤然加速"
            rhythm_shifts.append({
                "at_sec": cur_c["start"],
                "from_scene": prev_c["index"],
                "to_scene": cur_c["index"],
                "change": f"{prev_c['pace']}({pd}s) → {cur_c['pace']}({cd}s)",
                "effect": direction,
            })

    arc_parts: List[str] = []
    if opening_durs:
        arc_parts.append(f"前3秒 {len(opening_durs)} 镜({_pace_label(open_avg)} {open_avg}s/镜)")
    if first_half_durs:
        arc_parts.append(f"前半段 {_pace_label(first_avg)}({first_avg}s/镜)")
    if second_half_durs:
        arc_parts.append(f"后半段 {_pace_label(second_avg)}({second_avg}s/镜)")
    pattern_summary = " → ".join(arc_parts) if arc_parts else "单镜平推"

    return {
        "fps_reference": max(1, min(120, int(fps or 30))),
        "summary": {
            "scene_count": n_scenes,
            "total_duration_sec": round(total_dur, 2),
            "avg_cut_sec": avg_dur,
            "median_cut_sec": round(median_dur, 2),
            "min_cut_sec": round(min_dur, 2),
            "max_cut_sec": round(max_dur, 2),
            "cuts_per_min": cuts_per_min,
            "fast_cut_count": tier_counts["快切"],
            "speed_distribution": speed_distribution,
        },
        "pacing_arc": {
            "opening_3s_scenes": len(opening_durs),
            "opening_3s_avg_sec": open_avg,
            "first_half_avg_sec": first_avg,
            "second_half_avg_sec": second_avg,
            "pattern_summary": pattern_summary,
            "rhythm_shifts": rhythm_shifts[:8],
        },
        "cut_timestamps_sec": cut_timestamps,
        "cut_durations_sec": durations,
        "cuts": cuts,
    }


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


def _batch_load_scene_summaries(job_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Load lightweight scene rows for a batch of job_ids in a single fast SQLite query."""
    result: Dict[str, List[Dict[str, Any]]] = {}
    clean_ids = [str(jid).strip() for jid in (job_ids or []) if str(jid).strip()]
    if not clean_ids:
        return result
    try:
        from .job_store import _connect
        conn = _connect()
        try:
            # Query in chunks of 400 to stay well within SQLite variable limits
            for offset in range(0, len(clean_ids), 400):
                chunk = clean_ids[offset : offset + 400]
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT job_id, scene_index, start_time, end_time, duration, text, golden_quote, tags, extra_json
                    FROM scenes
                    WHERE job_id IN ({ph})
                    ORDER BY job_id, scene_index ASC
                    """,
                    chunk,
                ).fetchall()
                for r in rows:
                    jid = r["job_id"]
                    vfx_tag = ""
                    hook_3s_text = ""
                    hook_3s_ratio = None
                    if r["extra_json"]:
                        try:
                            ex_sc = json.loads(r["extra_json"])
                            vfx_tag = str(ex_sc.get("vfx_tag") or "").strip()
                            hook_3s_text = str(ex_sc.get("hook_3s_text") or "").strip()
                            hook_3s_ratio = ex_sc.get("hook_3s_ratio")
                        except Exception:
                            pass
                    result.setdefault(jid, []).append({
                        "index": r["scene_index"],
                        "start": float(r["start_time"] or 0.0),
                        "end": float(r["end_time"] or 0.0),
                        "duration": float(r["duration"] or 0.0),
                        "text": r["text"] or "",
                        "golden_quote": r["golden_quote"] or "",
                        "tags": r["tags"] or "",
                        "vfx_tag": vfx_tag,
                        "hook_3s_text": hook_3s_text,
                        "hook_3s_ratio": hook_3s_ratio,
                    })
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"Batch scene summary load fallback: {e}")
    return result


# Strong-evidence category rules (strictly concrete product nouns; weak words like 干皮/服帖/细纹/上妆 are excluded)
_STRONG_CATEGORY_RULES: List[Tuple[str, str, Tuple[str, ...]]] = [
    # (major_domain, sub_category_label, strong_keywords)
    ("护肤", "护肤-精华油", ("精华油", "面部护理油", "以油养肤", "轮廓油", "抗皱油", "山茶花油", "雪松精华油", "养肤油", "胶原油", "参油")),
    ("护肤", "护肤-眼部护理", ("眼油霜", "眼霜", "眼油", "眼部精华", "眼膜", "眼部护理")),
    ("护肤", "护肤-面膜", ("贴片面膜", "涂抹面膜", "冻干面膜", "补水面膜", "抗皱面膜", "泥膜", "面膜")),
    ("护肤", "护肤-水乳精华", ("冰敷水", "爽肤水", "精华水", "柔肤水", "精华液", "次抛", "安瓶", "肌底液", "冻干粉", "水乳", "胶原棒", "淡纹棒")),
    ("护肤", "护肤-面霜乳液", ("抗皱面霜", "多肽面霜", "面霜", "保湿霜", "修护霜", "乳液")),
    ("护肤", "护肤-洁面卸妆", ("洗面奶", "洁面乳", "洁面慕斯", "洁面", "卸妆油", "卸妆膏", "卸妆水")),
    ("护肤", "护肤-防晒", ("防晒霜", "防晒乳", "防晒喷雾", "防晒液")),
    ("护肤", "护肤-身体护手", ("身体乳", "护手霜", "身体磨砂膏", "沐浴露")),
    ("彩妆", "彩妆-底妆", ("粉底液", "粉底霜", "粉霜", "气垫", "粉底", "底妆", "bb霜", "cc霜", "隔离霜", "妆前乳", "素颜霜")),
    ("彩妆", "彩妆-遮瑕", ("遮瑕膏", "遮瑕液", "遮瑕盘", "遮瑕笔")),
    ("彩妆", "彩妆-定妆", ("定妆喷雾", "定妆粉", "散粉", "蜜粉", "粉饼")),
    ("彩妆", "彩妆-唇妆", ("口红", "唇釉", "唇泥", "唇蜜", "唇膏", "唇颊两用")),
    ("彩妆", "彩妆-眼妆眉妆", ("眼影", "睫毛膏", "眼线笔", "眼线液", "眉笔", "染眉膏", "卧蚕笔")),
    ("彩妆", "彩妆-腮红修容", ("腮红", "高光", "修容盘", "修容棒", "修容粉")),
]


def _infer_video_category_and_preview(video_filename: str, full_text: str) -> Tuple[str, str]:
    """
    Infer a lightweight strong-evidence category_hint ('护肤-精华油', '彩妆-底妆', '待核验', '未知')
    and a 90~120 char spoken_preview centered on explicit product mentions (0ms, no LLM call).
    """
    fname = str(video_filename or "")
    spoken = re.sub(r"\s+", " ", str(full_text or "")).strip()
    fname_l = fname.lower()
    # Strip simile mentions like "像口红一样" so skincare sticks aren't misclassified as lip makeup
    spoken_clean = re.sub(r"像(?:口红|粉底|散粉|眼影|面霜|精华)一样", "", spoken)
    spoken_l = spoken_clean.lower()

    major_scores: Dict[str, int] = {"护肤": 0, "彩妆": 0}
    sub_scores: Dict[str, int] = {}
    first_hit_pos: Optional[int] = None

    for major, sub_label, kws in _STRONG_CATEGORY_RULES:
        score = 0
        for kw in kws:
            kw_l = kw.lower()
            c_name = fname_l.count(kw_l)
            c_txt = spoken_l.count(kw_l)
            if c_name > 0:
                score += c_name * 3
            if c_txt > 0:
                score += c_txt * 2
                pos = spoken_l.find(kw_l)
                if pos >= 0 and (first_hit_pos is None or pos < first_hit_pos):
                    first_hit_pos = pos
        if score > 0:
            major_scores[major] = major_scores.get(major, 0) + score
            sub_scores[sub_label] = sub_scores.get(sub_label, 0) + score

    sk = major_scores.get("护肤", 0)
    mk = major_scores.get("彩妆", 0)
    if sk == 0 and mk == 0:
        cat_hint = "未知"
    elif sk > 0 and mk > 0 and max(sk, mk) < min(sk, mk) * 2.5:
        cat_hint = "待核验"
    else:
        win_major = "护肤" if sk >= mk else "彩妆"
        best_sub = max(
            ((lbl, sc) for lbl, sc in sub_scores.items() if lbl.startswith(win_major)),
            key=lambda kv: kv[1],
            default=(win_major, 0),
        )[0]
        cat_hint = best_sub

    if not spoken:
        preview = ""
    elif first_hit_pos is not None:
        start = max(0, first_hit_pos - 24)
        end = min(len(spoken), start + 115)
        chunk = spoken[start:end].strip()
        preview = (("…" if start > 0 else "") + chunk + ("…" if end < len(spoken) else ""))
    else:
        preview = (spoken[:110] + "…") if len(spoken) > 110 else spoken

    return cat_hint, preview


def tool_list_videos(query: str = "", limit: int = 20, sort_by: str = "newest", category: str = "") -> Dict[str, Any]:
    limit = max(1, min(100, int(limit or 20)))
    q = (query or "").strip().lower()
    cat_filter = (category or "").strip().lower()
    sort_by = (sort_by or "newest").strip().lower()

    jobs = _load_all_completed_jobs()
    matched_jobs = []
    for j in jobs:
        fname = str(j.get("video_filename") or "未命名视频")
        search_blob = (fname + " " + str(j.get("search_text") or "")).lower()
        if q and q not in search_blob:
            continue
        matched_jobs.append(j)

    scenes_by_job = _batch_load_scene_summaries([str(j.get("job_id") or "") for j in matched_jobs])

    rows = []
    for j in matched_jobs:
        jid = str(j.get("job_id") or "")
        fname = str(j.get("video_filename") or "未命名视频")
        scenes = j.get("scenes") or scenes_by_job.get(jid) or []

        total_dur = 0.0
        if scenes:
            total_dur = max(
                float(scenes[-1].get("end") or 0),
                sum(float(s.get("duration") or 0) for s in scenes),
            )

        # Golden 3s precise preview (strictly 0~3.0s) + full spoken length + top visual/script/vfx tags
        from .speech_recognition import extract_precise_hook_3s_text
        precise_hook_3s = extract_precise_hook_3s_text(scenes, cutoff_sec=3.0)
        all_spoken: List[str] = []
        visual_counts: Dict[str, int] = {}
        text_counts: Dict[str, int] = {}
        vfx_list: List[str] = []
        for s in scenes:
            txt = str(s.get("text") or s.get("golden_quote") or "").strip()
            if txt:
                all_spoken.append(txt)
            vt, tt = _split_visual_and_text_tags(s.get("tags"))
            for t in vt:
                visual_counts[t] = visual_counts.get(t, 0) + 1
            for t in tt:
                text_counts[t] = text_counts.get(t, 0) + 1
            vfx = str(s.get("vfx_tag") or "").strip()
            if vfx and vfx not in vfx_list:
                vfx_list.append(vfx)

        full_text = "".join(all_spoken)
        category_hint, spoken_preview = _infer_video_category_and_preview(fname, full_text)
        if cat_filter:
            cat_l = category_hint.lower()
            if cat_filter.startswith("护肤") or cat_filter.startswith("彩妆"):
                if cat_filter not in cat_l:
                    continue
            elif cat_filter not in cat_l and cat_filter not in (fname + " " + full_text).lower():
                continue

        metrics = _extract_job_metrics(j)
        merged_counts: Dict[str, int] = dict(visual_counts)
        for k, v in text_counts.items():
            merged_counts[k] = merged_counts.get(k, 0) + v
        top_tags = [k for k, _ in sorted(merged_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
        top_visual_tags = [k for k, _ in sorted(visual_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]
        top_text_tags = [k for k, _ in sorted(text_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]

        row_item: Dict[str, Any] = {
            "job_id": jid,
            "video_filename": fname,
            "category_hint": category_hint,
            "spoken_preview": spoken_preview,
            "created_at": j.get("created_at") or "",
            "scene_count": len(scenes) or int(j.get("scene_count") or 0),
            "total_duration_sec": round(total_dur, 1),
            "spoken_char_count": len(re.sub(r"\s+", "", full_text)),
            "hook_3s_preview": precise_hook_3s[:120],
            "top_tags": top_tags,
            "top_visual_tags": top_visual_tags,
            "top_text_tags": top_text_tags,
            "social_metrics": {k: v for k, v in metrics.items() if v},
            "_likes_num": _parse_metric_number(metrics.get("likes")),
        }
        if vfx_list:
            row_item["vfx_tags"] = vfx_list
        rows.append(row_item)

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


def _join_natural_spoken_paragraphs(scenes: List[Dict[str, Any]]) -> str:
    """
    Merge per-scene ASR lines into smooth, human-readable natural spoken paragraphs
    (avoiding shot-by-shot telegraphic line breaks that bias AI into writing choppy fragments).
    """
    buf: List[str] = []
    paras: List[str] = []
    cur_len = 0
    for sc in scenes or []:
        t = re.sub(r"\s+", " ", str(sc.get("text") or sc.get("golden_quote") or "")).strip()
        if not t:
            continue
        buf.append(t)
        cur_len += len(t)
        # Start a new paragraph roughly every 70~110 chars at a sentence ending
        if cur_len >= 72 and t[-1:] in "。！？!?":
            paras.append("".join(buf))
            buf = []
            cur_len = 0
    if buf:
        paras.append("".join(buf))
    return "\n\n".join(paras).strip()


def tool_get_spoken_scripts(
    job_ids: Optional[List[str]] = None,
    query: str = "",
    limit: int = 6,
    sort_by: str = "newest",
) -> Dict[str, Any]:
    """
    Batch-fetch clean, natural-paragraph spoken scripts for 1..15 videos in ONE call
    (defaulting to pure copywriting view with zero shot-table noise).
    """
    from .job_store import get_job, init_job_store
    from .speech_recognition import extract_precise_hook_3s_text
    from .viral_patterns import _build_stage_formula

    init_job_store()
    limit = max(1, min(15, int(limit or 6)))
    clean_ids = [str(x).strip() for x in (job_ids or []) if str(x).strip()]
    q = str(query or "").strip().lower()
    sort_mode = str(sort_by or "newest").strip().lower()

    full_jobs: List[Dict[str, Any]] = []
    if clean_ids:
        seen = set()
        for jid in clean_ids[:limit]:
            if jid in seen:
                continue
            seen.add(jid)
            j = get_job(jid)
            if j and j.get("scenes"):
                full_jobs.append(j)
    else:
        candidates = []
        for s in _load_all_completed_jobs():
            if q:
                hay = f"{s.get('video_filename') or ''} {s.get('search_text') or ''}".lower()
                if q not in hay:
                    continue
            metrics = _extract_job_metrics(s)
            likes_num = _parse_metric_number(metrics.get("likes") or "")
            candidates.append((likes_num, s))
        if sort_mode == "likes":
            candidates.sort(key=lambda pair: pair[0], reverse=True)
        for _, s in candidates:
            j = get_job(str(s.get("job_id") or ""))
            if j and j.get("scenes"):
                full_jobs.append(j)
            if len(full_jobs) >= limit:
                break

    items: List[Dict[str, Any]] = []
    for job in full_jobs:
        scenes = job.get("scenes") or []
        total_dur = max(
            float(scenes[-1].get("end") or 0),
            sum(float(s.get("duration") or 0) for s in scenes),
        ) if scenes else 0.0
        spoken = _join_natural_spoken_paragraphs(scenes)
        chars = len(re.sub(r"\s+", "", spoken))
        cps = round(chars / total_dur, 2) if total_dur >= 1.5 and chars > 0 else 0.0
        metrics = _extract_job_metrics(job)
        hook_3s = extract_precise_hook_3s_text(scenes, cutoff_sec=3.0)
        stage_outline = _build_stage_formula(scenes, _split_visual_and_text_tags)
        cat_hint, _ = _infer_video_category_and_preview(str(job.get("video_filename") or ""), spoken)

        items.append({
            "job_id": job.get("job_id") or "",
            "video_filename": job.get("video_filename") or "",
            "category_hint": cat_hint,
            "duration_sec": round(total_dur, 1),
            "char_count": chars,
            "speech_cps": cps,
            "likes": metrics.get("likes") or "",
            "collects": metrics.get("collects") or "",
            "hook_3s": hook_3s,
            "stage_outline": stage_outline,
            "spoken_script": spoken,
        })

    return {
        "returned_count": len(items),
        "scripts": items,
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

    rhythm_data = _build_editing_rhythm_data(scenes, total_dur)
    for idx_i, s in enumerate(scenes, start=1):
        s_idx = int(s.get("index") or idx_i)
        start = round(float(s.get("start") or 0), 2)
        end = round(float(s.get("end") or 0), 2)
        dur = round(float(s.get("duration") or max(0.0, end - start)), 2)
        pace = _pace_label(dur)
        if dur < 1.5:
            fast_cuts += 1

        spoken = str(s.get("text") or "").strip()
        ocr = str(s.get("ocr_subtitle") or "").strip()
        notes = str(s.get("notes") or "").strip()
        visual_tags, text_tags = _split_visual_and_text_tags(s.get("tags"))
        frame_p = str(s.get("frame_path") or "")
        gif_p = str(s.get("gif_path") or "")

        if spoken:
            spoken_lines.append(spoken)
        if start < 3.0:
            from .speech_recognition import extract_precise_hook_3s_text
            golden_3s.append({
                "index": s_idx,
                "start": start,
                "end": end,
                "duration": dur,
                "spoken_text": spoken,
                "hook_3s_exact_text": extract_precise_hook_3s_text([s], cutoff_sec=3.0),
                "ocr_subtitle": ocr,
                "visual_tags": visual_tags,
            })

        vfx_tag = str(s.get("vfx_tag") or "").strip()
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
        if vfx_tag:
            item["vfx_tag"] = vfx_tag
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
            "median_scene_duration_sec": rhythm_data["summary"]["median_cut_sec"],
            "cuts_per_min": rhythm_data["summary"]["cuts_per_min"],
            "fast_cut_count": fast_cuts,
            "speed_distribution": rhythm_data["summary"]["speed_distribution"],
            "pacing_pattern": rhythm_data["pacing_arc"]["pattern_summary"],
            "spoken_char_count": spoken_chars,
            "estimated_chars_per_min": speech_cpm,
        },
        "golden_3s_scenes": golden_3s,
        "full_spoken_script": full_spoken,
        "scenes": formatted_scenes,
    }


def tool_get_editing_rhythm(
    job_id: str = "",
    video_name: str = "",
    fps: int = 30,
) -> Dict[str, Any]:
    """Return a pure editing-rhythm blueprint for editing AIs (Jianying / CapCut / FFmpeg), decoupled from script copy."""
    job = _resolve_job_by_id_or_name(job_id=job_id, video_name=video_name)
    if not job:
        raise ValueError(f"未找到视频记录（job_id={job_id!r}, video_name={video_name!r}），请先调用 list_videos 查看可用视频。")

    scenes = job.get("scenes") or []
    total_dur = 0.0
    if scenes:
        total_dur = max(
            float(scenes[-1].get("end") or 0),
            sum(float(s.get("duration") or 0) for s in scenes),
        )
    blueprint = _build_editing_rhythm_data(scenes, total_dur, fps=fps)
    return {
        "job_id": job.get("job_id") or "",
        "video_filename": job.get("video_filename") or "",
        "usage_note": "纯剪辑节奏参考蓝图（精确下刀时间码、4档快慢切分布、三段节奏曲线与画面动作标签），可直接指导剪映/剪辑 AI 按节拍粗剪卡点，与口播文案完全解耦。",
        **blueprint,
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


def get_saved_script_by_id(script_id: str) -> Optional[Dict[str, Any]]:
    sid = (script_id or "").strip()
    if not sid:
        return None
    for it in _load_saved_scripts_raw():
        if str(it.get("id") or "") == sid:
            return it
    return None


def list_saved_scripts(product_name: str = "", query: str = "", limit: int = 30) -> Dict[str, Any]:
    limit = max(1, min(300, int(limit or 30)))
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
                audit_tip = str((sc.get("audit") or {}).get("tip") or "").strip()
                raw_note = str(sc.get("notes") or "").strip()
                merged_note = f"{audit_tip}\n{raw_note}".strip() if (audit_tip and (sc.get("audit") or {}).get("status") in ("over", "tight")) else (raw_note or audit_tip)
                note_fmt = fmt_warn if (sc.get("audit") or {}).get("status") == "over" else fmt_cell
                ws.write(row_i, 6, merged_note, note_fmt)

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


def _audit_script_shootability(
    clean_scenes: List[Dict[str, Any]],
    clean_spoken: str,
    forbidden_raw: str = "",
    source_jobs: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Audit per-shot spoken duration vs planned shot length, missing visual directions,
    and per-shot forbidden words so AI scripts are genuinely shootable on set.
    """
    # Derive realistic speech rate (chars/sec) from reference video(s) when available
    ref_cps_list: List[float] = []
    for job in (source_jobs or []):
        sc_list = job.get("scenes") or []
        if not sc_list:
            continue
        tot_d = max(
            float(sc_list[-1].get("end") or 0),
            sum(float(s.get("duration") or 0) for s in sc_list),
        )
        tot_c = sum(
            len(re.sub(r"[\s，,。！？!?；;、:：\"'“”‘’()（）\-—]+", "", str(s.get("text") or "")))
            for s in sc_list
        )
        if tot_d >= 3.0 and tot_c >= 15:
            ref_cps_list.append(tot_c / tot_d)

    if ref_cps_list:
        avg_ref = sum(ref_cps_list) / len(ref_cps_list)
        target_cps = round(max(3.8, min(5.5, avg_ref)), 2)
    else:
        target_cps = 4.4

    ok_cnt = 0
    tight_cnt = 0
    over_cnt = 0
    missing_vis_cnt = 0
    issues: List[str] = []

    for idx, sc in enumerate(clean_scenes, start=1):
        shot_no = sc.get("shot_no") or idx
        spoken = str(sc.get("spoken_text") or "").strip()
        vis = str(sc.get("visual_guide") or "").strip()
        overlay = str(sc.get("overlay_text") or "").strip()
        chars = len(re.sub(r"[\s，,。！？!?；;、:：\"'“”‘’()（）\-—]+", "", spoken))
        est_sec = round(chars / target_cps, 1) if chars > 0 else 0.0

        dur_sec = 0.0
        try:
            dur_val = sc.get("duration_sec")
            if dur_val not in (None, ""):
                dur_sec = float(str(dur_val).lower().replace("s", "").replace("秒", "").strip())
        except Exception:
            dur_sec = 0.0

        shot_hits = _check_forbidden_hits(f"{spoken} {overlay}", forbidden_raw) if forbidden_raw else []
        missing_vis = not bool(vis)
        if missing_vis:
            missing_vis_cnt += 1

        status = "ok"
        over_sec = 0.0
        cut_chars = 0
        tip = "🟢 时长刚好"

        if dur_sec > 0 and chars > 0:
            diff = est_sec - dur_sec
            if est_sec > dur_sec * 1.25 and diff >= 0.6:
                status = "over"
                over_sec = round(diff, 1)
                cut_chars = max(2, int(round(over_sec * target_cps)))
                tip = f"🔴 超时 +{over_sec}s（{chars}字需约{est_sec}s），建议精简 {cut_chars} 字"
                over_cnt += 1
                issues.append(f"#{shot_no} 规划 {dur_sec:.1f}s 但写了 {chars} 字（约需 {est_sec}s），超长 +{over_sec}s，建议精简 {cut_chars} 字")
            elif est_sec > dur_sec * 1.08 and diff >= 0.3:
                status = "tight"
                over_sec = round(diff, 1)
                cut_chars = max(1, int(round(over_sec * target_cps)))
                tip = f"🟡 略紧（{chars}字需约{est_sec}s），建议加快语速或减 {cut_chars} 字"
                tight_cnt += 1
            else:
                ok_cnt += 1
        else:
            ok_cnt += 1
            if chars == 0:
                tip = "🟢 无口播空镜"

        if missing_vis:
            issues.append(f"#{shot_no} 缺少画面拍摄指导（visual_guide）")
        if shot_hits:
            issues.append(f"#{shot_no} 命中产品禁用词：{'、'.join(shot_hits)}")

        sc["audit"] = {
            "status": status,
            "chars": chars,
            "est_read_sec": est_sec,
            "planned_sec": round(dur_sec, 1) if dur_sec > 0 else 0.0,
            "over_sec": over_sec,
            "suggest_cut_chars": cut_chars,
            "missing_visual": missing_vis,
            "forbidden_hits": shot_hits,
            "tip": tip,
        }

    total_shots = len(clean_scenes)
    passed = (over_cnt == 0 and missing_vis_cnt == 0)
    revision_hint = ""
    if over_cnt > 0:
        revision_hint = (
            f"检测到 {over_cnt} 个分镜口播超长（按 {target_cps} 字/秒核算演员念不完），"
            "建议精简对应分镜字数或拉长镜头时长后再保存一版定稿。"
        )
    elif missing_vis_cnt > 0:
        revision_hint = f"有 {missing_vis_cnt} 个分镜缺少画面拍摄指导，建议补齐以方便进棚拍摄。"

    return {
        "passed": passed,
        "target_cps": target_cps,
        "total_shots": total_shots,
        "ok_count": ok_cnt,
        "tight_count": tight_cnt,
        "over_count": over_cnt,
        "missing_visual_count": missing_vis_cnt,
        "issues": issues[:12],
        "revision_hint": revision_hint,
    }


def _resolve_forbidden_words(product_name: str) -> str:
    """Resolve forbidden words for a product: prefer exact name match (even if empty); only fall back to fuzzy if no exact match exists."""
    clean_prod = (product_name or "").strip()
    if not clean_prod:
        return ""
    prof = list_product_profiles(query=clean_prod)
    prods = prof.get("products") or []
    for p in prods:
        if str(p.get("name") or "").strip().lower() == clean_prod.lower():
            return str(p.get("forbidden") or "")
    if prods:
        return str(prods[0].get("forbidden") or "")
    return ""


def save_new_script(
    title: str,
    spoken_script: str = "",
    product_name: str = "",
    scenes: Optional[List[Dict[str, Any]]] = None,
    source_job_ids: Optional[List[str]] = None,
    hook_strategy: str = "",
    export_format: str = "none",
    mimic_pct: Optional[int] = None,
    primary_job_id: str = "",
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
                "shot_no": sc.get("shot_no") or sc.get("scene_no") or i,
                "duration_sec": sc.get("duration_sec", ""),
                "visual_guide": str(sc.get("visual_guide") or sc.get("visual_action") or "").strip(),
                "spoken_text": str(sc.get("spoken_text") or sc.get("text") or "").strip(),
                "overlay_text": str(sc.get("overlay_text") or "").strip(),
                "ref_job_id": str(sc.get("ref_job_id") or "").strip(),
                "ref_scene_index": sc.get("ref_scene_index"),
                "notes": str(sc.get("notes") or "").strip(),
            })

    clean_spoken = (spoken_script or "").strip()
    if not clean_spoken and clean_scenes:
        clean_spoken = "\n".join(s["spoken_text"] for s in clean_scenes if s["spoken_text"])
    if not clean_spoken and not clean_scenes:
        raise ValueError("spoken_script 不能为空")

    # Automatic forbidden-word audit against matching Product Profile
    clean_prod = (product_name or "").strip()
    forbidden_raw = _resolve_forbidden_words(clean_prod)

    audit_blob = clean_spoken + "\n" + "\n".join(
        f"{s['spoken_text']} {s['overlay_text']}" for s in clean_scenes
    )
    forbidden_hits = _check_forbidden_hits(audit_blob, forbidden_raw)

    src_ids = [str(x).strip() for x in (source_job_ids or []) if str(x).strip()]
    clean_primary_id = str(primary_job_id or "").strip()
    if clean_primary_id and clean_primary_id not in src_ids:
        src_ids.insert(0, clean_primary_id)
    src_jobs: List[Dict[str, Any]] = []
    src_names: List[str] = []
    for jid in src_ids:
        job = _resolve_job_by_id_or_name(job_id=jid)
        if job:
            src_jobs.append(job)
            if job.get("video_filename"):
                src_names.append(str(job["video_filename"]))

    # Only run per-shot shootability audit when explicit shooting scenes are provided;
    # keep pure spoken-script saves crisp and distraction-free.
    shootability_audit = None
    target_cps = 4.5
    if clean_scenes:
        shootability_audit = _audit_script_shootability(
            clean_scenes,
            clean_spoken,
            forbidden_raw=forbidden_raw,
            source_jobs=src_jobs,
        )
        target_cps = float(shootability_audit.get("target_cps") or 4.5)
    elif src_jobs:
        cps_list = []
        for job in src_jobs:
            sl = job.get("scenes") or []
            if not sl:
                continue
            td = max(float(sl[-1].get("end") or 0), sum(float(s.get("duration") or 0) for s in sl))
            tc = sum(len(re.sub(r"\s+", "", str(s.get("text") or ""))) for s in sl)
            if td >= 3.0 and tc >= 15:
                cps_list.append(tc / td)
        if cps_list:
            target_cps = round(max(3.8, min(5.5, sum(cps_list) / len(cps_list))), 2)

    char_count = len(re.sub(r"\s+", "", clean_spoken))
    est_dur = round(char_count / target_cps, 1) if char_count > 0 else round(
        sum(float(s.get("duration_sec") or 0) for s in clean_scenes if str(s.get("duration_sec") or "").replace(".", "", 1).isdigit()),
        1,
    )

    clean_mimic: Optional[int] = None
    if mimic_pct is not None and str(mimic_pct).strip() != "":
        try:
            clean_mimic = max(0, min(100, int(round(float(mimic_pct)))))
        except Exception:
            clean_mimic = None

    record: Dict[str, Any] = {
        "id": f"script_{int(time.time())}_{uuid.uuid4().hex[:6]}",
        "title": clean_title,
        "product_name": clean_prod,
        "mimic_pct": clean_mimic,
        "primary_job_id": clean_primary_id,
        "hook_strategy": (hook_strategy or "").strip(),
        "spoken_script": clean_spoken,
        "scenes": clean_scenes,
        "source_job_ids": src_ids,
        "source_video_names": src_names,
        "char_count": char_count,
        "est_duration_sec": est_dur,
        "scene_count": len(clean_scenes),
        "forbidden_hits": forbidden_hits,
        "shootability_audit": shootability_audit,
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

    resp_payload: Dict[str, Any] = {
        "ok": True,
        "script_id": record["id"],
        "title": record["title"],
        "product_name": record["product_name"],
        "char_count": char_count,
        "est_duration_sec": est_dur,
        "forbidden_hits": forbidden_hits,
        "compliance_passed": len(forbidden_hits) == 0,
        "message": (
            f"已保存纯口播脚本「{clean_title}」（{char_count} 字 · 约 {est_dur}s）"
            + (f"，⚠️ 注意命中禁用词：{', '.join(forbidden_hits)}" if forbidden_hits else "，已通过禁用词合规检查")
        ),
    }
    if clean_mimic is not None:
        resp_payload["mimic_pct"] = clean_mimic
    if shootability_audit is not None:
        resp_payload["scene_count"] = len(clean_scenes)
        resp_payload["shootability_audit"] = shootability_audit
    if export_paths:
        resp_payload["export_paths"] = export_paths
    return resp_payload


def update_saved_script(
    script_id: str,
    title: Optional[str] = None,
    spoken_script: Optional[str] = None,
    hook_strategy: Optional[str] = None,
    save_as_new: bool = False,
) -> Dict[str, Any]:
    """Update an existing AI script in-place or save a tweaked copy as a new script."""
    sid = str(script_id or "").strip()
    if not sid:
        raise ValueError("缺少 script_id")
    with _SCRIPTS_IO_LOCK:
        items = _load_saved_scripts_raw()
        target_idx = next((i for i, it in enumerate(items) if it.get("id") == sid), -1)
        if target_idx < 0:
            raise ValueError("未找到对应脚本记录")
        base = dict(items[target_idx])
        new_title = (title if title is not None else base.get("title") or "").strip() or "未命名脚本"
        new_spoken = (spoken_script if spoken_script is not None else base.get("spoken_script") or "").strip()
        new_strategy = (hook_strategy if hook_strategy is not None else base.get("hook_strategy") or "").strip()

        prod_name = str(base.get("product_name") or "").strip()
        forbidden_raw = _resolve_forbidden_words(prod_name)
        legacy_scenes = [dict(sc) for sc in (base.get("scenes") or []) if isinstance(sc, dict)]
        check_blob = new_spoken + "\n" + "\n".join(
            f"{sc.get('spoken_text') or ''} {sc.get('overlay_text') or ''}" for sc in legacy_scenes
        )
        hits = _check_forbidden_hits(check_blob, forbidden_raw)
        chars = len(re.sub(r"\s+", "", new_spoken))
        est_dur = round(chars / 4.5, 1) if chars > 0 else 0.0

        updated = dict(base)
        updated["title"] = new_title
        updated["spoken_script"] = new_spoken
        updated["hook_strategy"] = new_strategy
        updated["char_count"] = chars
        updated["est_duration_sec"] = est_dur
        updated["forbidden_hits"] = hits
        updated["export_paths"] = {}
        updated.pop("exported_files", None)
        if legacy_scenes:
            src_jobs = [
                j for jid in (base.get("source_job_ids") or [])
                for j in [_resolve_job_by_id_or_name(job_id=str(jid))]
                if j
            ]
            audit_summary = _audit_script_shootability(
                legacy_scenes,
                new_spoken,
                forbidden_raw=forbidden_raw,
                source_jobs=src_jobs,
            )
            updated["scenes"] = legacy_scenes
            updated["shootability_audit"] = audit_summary
        else:
            updated.pop("shootability_audit", None)

        if save_as_new:
            updated["id"] = f"script_{int(time.time())}_{uuid.uuid4().hex[:6]}"
            updated["created_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            items.insert(0, updated)
        else:
            items[target_idx] = updated
        _write_saved_scripts_raw(items[:300])
        return {"ok": True, "script": updated}


# =============================================================================
# MCP Tool, Resource, and Prompt Definitions
# =============================================================================

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_videos",
        "description": (
            "浏览或按品类筛选 SceneGIF 本地已拆解的视频库。返回每条视频的 job_id、文件名、强证据品类线索（category_hint，如 护肤-精华油 / 彩妆-底妆 / 待核验 / 未知）、"
            "含产品词的口播摘要（spoken_preview）、时长、镜数、前3秒钩子与互动数据。写稿选参考前先用此工具按品类初筛，避免护肤与彩妆混串。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "推荐，按品类初筛（如 '护肤'、'护肤-精华油'、'护肤-眼部护理'、'彩妆-底妆'、'彩妆-定妆'）",
                },
                "query": {"type": "string", "description": "可选，按视频名、口播台词或标签模糊搜索"},
                "limit": {"type": "integer", "description": "返回条数（默认 20，最大 100）", "default": 20},
                "sort_by": {
                    "type": "string",
                    "enum": ["newest", "likes", "scenes"],
                    "description": "排序方式：newest(最新，默认)、likes(点赞最高)、scenes(镜头最多)",
                    "default": "newest",
                },
            },
        },
    },
    {
        "name": "get_spoken_scripts",
        "description": (
            "【写口播文案首选】一次批量读取 1~15 条爆款视频的完整自然段口播正文（spoken_script）、时长、字数、语速、点赞数、"
            "精准前3秒钩子与宏观结构大纲，默认不含逐镜碎片数据，最适合通读原片口吻与网感、进行「一主多辅」口播创作。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选，指定要批量读取全文的视频 job_id 列表（推荐传 1~5 个）",
                },
                "query": {"type": "string", "description": "可选，按关键词批量检索同类视频完整口播"},
                "limit": {"type": "integer", "description": "最多返回条数（1~15，默认 6）", "default": 6},
                "sort_by": {
                    "type": "string",
                    "enum": ["newest", "likes"],
                    "description": "未传 job_ids 时的排序方式：newest(最近拆解优先，默认) 或 likes(点赞优先)",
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
        "name": "get_editing_rhythm",
        "description": (
            "导出某条视频的「纯剪辑节奏蓝图」（专为剪映 / 剪辑 AI 卡点与粗剪参考设计，不含冗长原文案，与写文案完全解耦）："
            "包含 4 档快慢切分布（快切<1.5s / 偏快1.5~3s / 常规3~5s / 长镜头>5s）、中位与平均镜长、每分钟切镜频率、"
            "前/中/后三段节奏曲线、快慢切拐点、机器可直接读取的 cut_timestamps_sec / cut_durations_sec 数组及逐刀时间码。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "视频任务 ID（来自 list_videos）"},
                "video_name": {"type": "string", "description": "可选，视频名关键词模糊匹配"},
                "fps": {"type": "integer", "description": "时间码换算参考帧率（默认 30，可选 24/25/30/60）", "default": 30},
            },
        },
    },
    {
        "name": "analyze_viral_patterns",
        "description": (
            "批量聚合分析多条【同品类已核验】爆款视频的共同规律（2~50条），返回前3秒钩子、结构公式、关键节点秒数、剪辑节奏、语速密度与口播语感样本。"
            "写稿调用时务必仅传入已复核同品类的 job_ids，严禁跨大类（如护肤混彩妆）聚合。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选，指定要聚合分析的视频 job_id 列表；留空则按 query 筛选全库",
                },
                "query": {"type": "string", "description": "可选，按关键词筛选同品类/同品牌视频（如 '林清轩'、'眼霜'、'精华油'）"},
                "limit": {"type": "integer", "description": "最多分析条数（默认 30，最大 100）", "default": 30},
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
            "当用户把产品详情页文字、截图、抖音商品卡链接（先调 fetch_douyin_product_card）发给你时，"
            "可直接提炼结构化字段调用此工具入库，软件界面实时同步显示。"
        ),
        "inputSchema": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "description": "产品名称（必填，如「绿瓶抗老精华油」）"},
                "category": {"type": "string", "description": "精准细分品类（如「护肤-精华油」「护肤-眼部护理」「彩妆-底妆」「彩妆-定妆」）"},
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
        "name": "fetch_douyin_product_card",
        "description": (
            "解析用户发来的抖音商品卡链接或商品分享口令：提取公开商品标题、价格、参数与详情页图片，并自动调用本地 OCR 识别详情图中的成分卖点。"
            "拿到返回内容后，请立即提炼结构化字段并调用 save_product_profile 写入产品档案。"
            "若链接因登录墙/风控受限（blocked_by_login=true），请如实提示用户直接把商品详情页截图或卖点文字发给你即可写入。"
        ),
        "inputSchema": {
            "type": "object",
            "required": ["url_or_text"],
            "properties": {
                "url_or_text": {"type": "string", "description": "抖音商品卡链接（haohuo.jinritemai.com / v.douyin.com）或完整商品分享口令"},
                "run_ocr": {"type": "boolean", "description": "是否对详情页图片跑本地 OCR 提炼图内卖点（默认 true）", "default": True},
                "max_images": {"type": "integer", "description": "最多识别几张详情图（默认 5，最大 8）", "default": 5},
            },
        },
    },
    {
        "name": "save_new_script",
        "description": (
            "保存写好的自然段纯口播新脚本到 SceneGIF「AI 新脚本」库中，自动完成字数/预计时长统计与关联产品禁用词体检。"
            "默认只保存纯正文（spoken_script，自然分段，不要拆成碎句、不要画表、不要导出 Excel）；仅在用户明确要求拍摄分镜表时才传 scenes。"
        ),
        "inputSchema": {
            "type": "object",
            "required": ["title", "spoken_script"],
            "properties": {
                "title": {"type": "string", "description": "简短归档标题标签（如「谷雨精华油｜秋冬反常识养肤版」），不要照搬正文第一句台词当标题"},
                "spoken_script": {"type": "string", "description": "完整、自然分段的口播正文（像真人面对镜头流畅讲完，不要一句一行硬拆碎句，不要加镜号和表格，不要在正文里重复标题）"},
                "product_name": {"type": "string", "description": "关联的产品档案名称（用于自动做禁用词检查和归类）"},
                "mimic_pct": {"type": "integer", "description": "可选，本次创作使用的模仿度（0~100）"},
                "primary_job_id": {"type": "string", "description": "可选，本次参考的主稿视频 job_id"},
                "hook_strategy": {"type": "string", "description": "推荐必填：用 1 句话写明「主稿《原片名》｜沿用前3秒「原句」+ 核心改写思路」，方便用户在软件里对照核验"},
                "source_job_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选，参考的原爆款视频 job_id 列表",
                },
                "export_format": {
                    "type": "string",
                    "enum": ["none", "txt", "excel", "both"],
                    "description": "默认 none（只保存纯脚本到软件，不自动生成表格）；仅用户明确要求导出文件时使用",
                    "default": "none",
                },
                "scenes": {
                    "type": "array",
                    "description": "可选，仅当用户明确要求拍摄分镜表时才填写；纯口播写稿请留空",
                    "items": {"type": "object"},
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

# Attach standard MCP 2025-03-26 tool annotations so clients (ChatGPT / Claude / Codex)
# can auto-approve safe read-only tools without nagging the user on every lookup.
_MCP_WRITE_TOOLS = {"save_product_profile", "save_new_script"}
_MCP_NETWORK_TOOLS = {"fetch_douyin_product_card"}
for _t in MCP_TOOLS:
    _tname = _t.get("name") or ""
    _is_write = _tname in _MCP_WRITE_TOOLS
    _t["annotations"] = {
        "readOnlyHint": not _is_write,
        "destructiveHint": False,
        "idempotentHint": not _is_write,
        "openWorldHint": _tname in _MCP_NETWORK_TOOLS,
    }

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
        is_job_id = bool(re.match(r"^[0-9a-f]{8}-[0-9a-f-]{27}$", vq, re.I))
        step2 = (
            f"2. 调用 get_spoken_scripts(job_ids=[{vq!r}]) 通读该视频完整口播正文，核验其主推产品是否与目标产品同大类且同细分赛道（跨类、混类或无法判断请直接提醒换稿，不要硬写）；\n"
            if is_job_id else
            f"2. 调用 list_videos(query={vq!r}, limit=20) 按同大类与细分赛道初筛，再调 get_spoken_scripts(job_ids=[...]) 通读复核主推产品，剔除跨类或不明参考；\n"
        )
        text = (
            f"请作为资深带货编导，调用 SceneGIF MCP 完成单条同品类口播重写：\n"
            f"1. {prod_hint}先锁定大类（护肤/彩妆）及细分剂型或赛道；\n"
            f"{step2}"
            f"3. 保持同品类主稿的口语网感、情绪转折和节奏，用目标产品卖点重写，严禁混入跨类话术、严禁残留竞品词与违禁词；\n"
            f"4. 只输出自然分段的口播正文（不标镜头、不制表），复核品类后调用 save_new_script(..., export_format='none') 保存纯正文。"
        )
        return {"description": "单条同品类换品写口播", "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}

    if name == "fuse_multi_virals":
        topic = str(args.get("topic") or "").strip()
        text = (
            f"请作为资深带货编导，调用 SceneGIF MCP 做同品类「一主多辅」口播创作：\n"
            f"1. {prod_hint}先锁定大类（护肤/彩妆）及细分剂型或赛道；\n"
            f"2. 调用 list_videos(category={topic!r}, limit=20) 按同品类初筛，再用 get_spoken_scripts(job_ids=[...]) 通读复核每条主推产品，仅保留大类和细分赛道均一致的参考，跨类、混类或无法判断的一律剔除，无合格参考先询问；\n"
            f"3. 选 1 条最契合的合格稿作【主稿】定整篇口吻与节奏，其余合格稿仅借说服角度（严禁分段硬拼），正文严禁混入跨类痛点/场景/功效/转化话术；\n"
            f"4. 只输出自然分段的完整口播正文（不标镜头、不制表、写完默读润色），保存调用 save_new_script(..., export_format='none')，仅记录实际合格参考 ID。"
        )
        return {"description": "同品类多条一主多辅写口播", "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}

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
            category=str(a.get("category") or ""),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "get_spoken_scripts":
        res = tool_get_spoken_scripts(
            job_ids=a.get("job_ids") if isinstance(a.get("job_ids"), list) else None,
            query=str(a.get("query") or ""),
            limit=int(a.get("limit") or 6),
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

    if tool_name == "get_editing_rhythm":
        res = tool_get_editing_rhythm(
            job_id=str(a.get("job_id") or ""),
            video_name=str(a.get("video_name") or ""),
            fps=int(a.get("fps") or 30),
        )
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], "isError": False}

    if tool_name == "analyze_viral_patterns":
        from .viral_patterns import analyze_viral_patterns
        res = analyze_viral_patterns(
            job_ids=a.get("job_ids") if isinstance(a.get("job_ids"), list) else None,
            query=str(a.get("query") or ""),
            limit=int(a.get("limit") or 30),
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

    if tool_name == "fetch_douyin_product_card":
        from .product_card_parser import fetch_douyin_product_card
        res = fetch_douyin_product_card(
            url_or_text=str(a.get("url_or_text") or ""),
            run_ocr=bool(a.get("run_ocr", True)),
            max_images=int(a.get("max_images") or 5),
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
            export_format=str(a.get("export_format") or "none"),
            mimic_pct=a.get("mimic_pct"),
            primary_job_id=str(a.get("primary_job_id") or ""),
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
                    "你已连接到用户的本地 SceneGIF 爆款视频与产品档案库，请严格区分「口播文案创作」与「拍摄分镜执行」两条线："
                    "①【默认：同品类纯口播创作】写稿先调 list_product_profiles 读目标产品档案，锁定大类（护肤/彩妆）及细分剂型或赛道。用 list_videos(category=..., limit=20) 按品类初筛，再用 get_spoken_scripts(job_ids=[...]) 通读原稿逐条复核主推产品，仅保留大类和细分赛道均一致的参考，跨类、混类或无法判断的一律剔除（指定参考同样适用，无合格参考先询问）。多条参考采用“一主多辅”，前3秒严格沿用主稿留人钩子句式（禁止前3秒硬塞品牌参数或自编算术设问），严禁分段硬拼；品类隔离优先于模仿度，正文严禁混入跨类话术。写完复核品类并默读润色后，调用 save_new_script(title, spoken_script, product_name, hook_strategy, export_format='none') 保存自然分段纯正文（title写简短归档标签不照搬首句，hook_strategy标明主稿名与借鉴的前3秒原句，只填实际合格参考ID），不要主动画表格或导 Excel。"
                    "②【品类规律洞察】调用 analyze_viral_patterns 时仅传入已复核同品类的 job_ids，严禁跨类混查。"
                    "③【仅当用户明确要求拆镜头/做拍摄表/导出剪辑节奏时】再调用 get_video_storyboard、get_scene_frames 或 get_editing_rhythm，或传 scenes 给 save_new_script。"
                    "④【商品卡自动建产品档案】用户发来抖音商品卡链接/口令时调 fetch_douyin_product_card；拿到商品参数与详情图 OCR 卖点后立即提炼字段（含精准细分品类如 护肤-精华油 / 彩妆-底妆）并调 save_product_profile 入库；若链接受登录限制，提示用户发详情页截图或文字即可直接入库。"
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

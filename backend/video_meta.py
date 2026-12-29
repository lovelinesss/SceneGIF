"""
Lossless MP4 embedded social-metrics metadata reader & writer for SceneGIF.

Embeds structured engagement data (likes / comments / collects / shares / author /
platform / source_url) directly inside the MP4 ISO-BMFF `comment` metadata atom
via FFmpeg stream copy (`-c copy`, ~15ms, zero re-encoding, zero quality loss).
Because metadata travels INSIDE the `.mp4` file itself, moving the file or dragging
it into SceneGIF later automatically restores all metrics into Downloads Inbox & Workbench.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger("scenegif.video_meta")


def now_recorded_at() -> str:
    """Return compact local timestamp for metrics snapshot (YYYY-MM-DD HH:MM)."""
    return time.strftime("%Y-%m-%d %H:%M")


def format_recorded_at_ts(ts: float) -> str:
    """Format a POSIX timestamp as YYYY-MM-DD HH:MM."""
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ""

META_PREFIX = "SCENEGIF_META:"
META_PREFIX_BYTES = META_PREFIX.encode("utf-8")

_CACHE_LOCK = threading.Lock()
_READ_CACHE: Dict[tuple, Dict[str, str]] = {}
_CACHE_MAX = 512

_PLACEHOLDER_WORDS = {
    "赞", "点赞", "喜欢", "评论", "抢首评", "收藏", "转发", "分享",
    "like", "likes", "comment", "comments", "share", "shares", "save",
    "—", "-", "--", "none", "null", "undefined", "nan",
}


def format_metric_count(val: Any) -> str:
    """Format numeric or string engagement counts into clean compact display strings."""
    if val is None or isinstance(val, bool):
        return ""
    if isinstance(val, (int, float)):
        n = int(round(val))
        if n <= 0:
            return ""
        if n >= 100000000:
            yi = n / 100000000.0
            s = f"{yi:.1f}"
            if s.endswith(".0"):
                s = s[:-2]
            return f"{s}亿"
        if n >= 10000:
            w = n / 10000.0
            s = f"{w:.1f}" if w < 100 else f"{w:.0f}"
            if s.endswith(".0"):
                s = s[:-2]
            return f"{s}万"
        if n >= 1000:
            return f"{n:,}"
        return str(n)

    s = re.sub(r"\s+", "", str(val or "")).strip()
    if not s:
        return ""
    if s.lower() in _PLACEHOLDER_WORDS:
        return ""
    # Pure digits string -> format cleanly
    if re.fullmatch(r"\d+", s):
        return format_metric_count(int(s))
    # Normalized w/W suffix -> 万
    m_w = re.fullmatch(r"(\d+(?:\.\d+)?)[wW]", s)
    if m_w:
        return f"{m_w.group(1)}万"
    # Keep already-formatted counts like 12.4万, 3,280, 1.5k, 2.3M
    if re.search(r"\d", s):
        return s[:24]
    return ""


def infer_platform(platform: str = "", source_url: str = "") -> str:
    p = (platform or "").strip().lower()
    if p in ("douyin", "xhs", "tiktok", "bilibili", "oceanengine", "chanmama", "kaogujia", "web"):
        return p
    u = (source_url or "").lower()
    if "douyin.com" in u or "iesdouyin.com" in u:
        return "douyin"
    if "xiaohongshu.com" in u or "xhslink" in u or "xhscdn" in u:
        return "xhs"
    if "tiktok.com" in u:
        return "tiktok"
    if "bilibili.com" in u or "b23.tv" in u:
        return "bilibili"
    if "oceanengine.com" in u:
        return "oceanengine"
    if "chanmama.com" in u:
        return "chanmama"
    if "kaogujia.com" in u:
        return "kaogujia"
    return p or ""


def normalize_social_metrics(raw: Optional[Dict[str, Any]], fallback_url: str = "") -> Dict[str, str]:
    """Sanitize and normalize a raw metrics dictionary from browser extension, SSR, or yt-dlp."""
    if not isinstance(raw, dict):
        raw = {}
    source_url = str(raw.get("source_url") or raw.get("page_url") or fallback_url or "").strip()[:512]
    platform = infer_platform(str(raw.get("platform") or ""), source_url)
    author = re.sub(r"\s+", " ", str(raw.get("author") or raw.get("nickname") or "")).strip()[:64]
    likes = format_metric_count(raw.get("likes") if "likes" in raw else raw.get("digg_count"))
    comments = format_metric_count(raw.get("comments") if "comments" in raw else raw.get("comment_count"))
    collects = format_metric_count(raw.get("collects") if "collects" in raw else raw.get("collect_count"))
    shares = format_metric_count(raw.get("shares") if "shares" in raw else raw.get("share_count"))
    source = str(raw.get("source") or "").strip()[:32]
    if not source and platform:
        source = platform
    recorded_at = str(raw.get("recorded_at") or raw.get("updated_at") or "").strip()[:32]

    out: Dict[str, str] = {}
    if likes:
        out["likes"] = likes
    if comments:
        out["comments"] = comments
    if collects:
        out["collects"] = collects
    if shares:
        out["shares"] = shares
    if author:
        out["author"] = author
    if platform:
        out["platform"] = platform
    if source_url:
        out["source_url"] = source_url
    if source:
        out["source"] = source
    if recorded_at:
        out["recorded_at"] = recorded_at
    return out


def has_meaningful_metrics(metrics: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(metrics, dict):
        return False
    return any(bool(str(metrics.get(k) or "").strip()) for k in ("likes", "comments", "collects", "shares", "author", "platform", "source_url"))


def _extract_json_from_chunk(chunk: bytes) -> Optional[Dict[str, Any]]:
    idx = chunk.find(META_PREFIX_BYTES)
    if idx < 0:
        return None
    start = idx + len(META_PREFIX_BYTES)
    snippet = chunk[start:start + 4096].decode("utf-8", errors="ignore")
    if not snippet.startswith("{"):
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(snippet)
        if isinstance(obj, dict):
            return obj
    except Exception:
        return None
    return None


def read_video_social_metrics(video_path: Any) -> Dict[str, str]:
    """
    Ultra-fast (~0.08ms) reader for SceneGIF metadata embedded inside an MP4 file
    (or sidecar `.scenegif_meta.json` inside an image folder). Cached by (path, mtime, size).
    """
    if not video_path:
        return {}
    p = Path(str(video_path))
    try:
        if p.is_dir():
            sidecar = p / ".scenegif_meta.json"
            if sidecar.is_file():
                st = sidecar.stat()
                ck = (str(sidecar), st.st_mtime_ns, st.st_size)
                with _CACHE_LOCK:
                    if ck in _READ_CACHE:
                        return dict(_READ_CACHE[ck])
                raw = json.loads(sidecar.read_text(encoding="utf-8"))
                norm = normalize_social_metrics(raw)
                with _CACHE_LOCK:
                    if len(_READ_CACHE) >= _CACHE_MAX:
                        _READ_CACHE.clear()
                    _READ_CACHE[ck] = norm
                return dict(norm)
            return {}

        if not p.is_file():
            return {}
        st = p.stat()
        ck = (str(p), st.st_mtime_ns, st.st_size)
        with _CACHE_LOCK:
            if ck in _READ_CACHE:
                return dict(_READ_CACHE[ck])

        found = None
        fsize = st.st_size
        scan_len = min(fsize, 262144)  # 256 KB head + 256 KB tail covers moov atom faststart or EOF
        with open(p, "rb") as f:
            head = f.read(scan_len)
            found = _extract_json_from_chunk(head)
            if found is None and fsize > scan_len:
                tail_pos = max(0, fsize - 262144)
                f.seek(tail_pos)
                tail = f.read(262144)
                found = _extract_json_from_chunk(tail)

        norm = normalize_social_metrics(found) if found else {}
        with _CACHE_LOCK:
            if len(_READ_CACHE) >= _CACHE_MAX:
                _READ_CACHE.clear()
            _READ_CACHE[ck] = norm
        return dict(norm)
    except Exception:
        return {}


def embed_video_social_metrics(video_path: Any, metrics: Optional[Dict[str, Any]], fallback_url: str = "") -> bool:
    """
    Embed social metrics directly into an MP4 file's `comment` metadata atom using lossless
    FFmpeg stream copy (`-c copy`, ~15ms). For image folders, writes `.scenegif_meta.json`.
    """
    if not video_path:
        return False
    p = Path(str(video_path))
    incoming = normalize_social_metrics(metrics, fallback_url=fallback_url)
    if not has_meaningful_metrics(incoming):
        return False

    try:
        if p.is_dir():
            sidecar = p / ".scenegif_meta.json"
            existing = read_video_social_metrics(p)
            merged = {**existing, **incoming}
            if not merged.get("recorded_at") and any(merged.get(k) for k in ("likes", "comments", "collects", "shares")):
                merged["recorded_at"] = now_recorded_at()
            sidecar.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
            with _CACHE_LOCK:
                _READ_CACHE.clear()
            return True

        if not p.is_file() or p.suffix.lower() not in (".mp4", ".mov", ".m4v"):
            return False

        existing = read_video_social_metrics(p)
        merged = {**existing, **incoming}
        if not merged.get("recorded_at") and any(merged.get(k) for k in ("likes", "comments", "collects", "shares")):
            merged["recorded_at"] = now_recorded_at()
        marker = META_PREFIX + json.dumps(merged, ensure_ascii=False, separators=(",", ":"))

        from backend.utils import get_ffmpeg_path, get_subprocess_kwargs
        ffmpeg = get_ffmpeg_path()
        orig_stat = p.stat()
        orig_size = orig_stat.st_size
        tmp_out = p.with_name(f".{p.stem}_sgmeta{p.suffix}")

        cmd = [
            ffmpeg,
            "-y",
            "-v", "error",
            "-i", str(p),
            "-map", "0",
            "-c", "copy",
            "-movflags", "+faststart+use_metadata_tags",
            "-metadata", f"comment={marker}",
            str(tmp_out),
        ]
        res = subprocess.run(cmd, capture_output=True, timeout=15, **get_subprocess_kwargs())
        if res.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size >= int(orig_size * 0.75):
            try:
                os.replace(str(tmp_out), str(p))
            except Exception:
                shutil.copy2(str(tmp_out), str(p))
                tmp_out.unlink(missing_ok=True)
            # Preserve the original file download/modification timestamp across metadata re-muxing
            try:
                os.utime(str(p), (orig_stat.st_atime, orig_stat.st_mtime))
            except Exception:
                pass
            with _CACHE_LOCK:
                # Invalidate cached entry for this path
                for k in list(_READ_CACHE.keys()):
                    if k[0] == str(p):
                        _READ_CACHE.pop(k, None)
            return True
        tmp_out.unlink(missing_ok=True)
        return False
    except Exception as e:
        logger.warning(f"Failed to embed social metrics into {p}: {e}")
        try:
            tmp_out = p.with_name(f".{p.stem}_sgmeta{p.suffix}")
            tmp_out.unlink(missing_ok=True)
        except Exception:
            pass
        return False

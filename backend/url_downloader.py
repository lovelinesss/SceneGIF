import os
import re
import sys
import ssl
import time
import uuid
import html
import json
import shutil
import logging
import subprocess
import threading
import urllib.request
import urllib.parse
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

from .utils import sanitize_filename, get_subprocess_kwargs

logger = logging.getLogger(__name__)

# Ignore SSL certificate errors and OpenSSL 3 unexpected EOF for CDN redirects on macOS/Windows
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE
if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
    _SSL_CTX.options |= ssl.OP_IGNORE_UNEXPECTED_EOF

_DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

_download_progress: Dict[str, Dict[str, Any]] = {}


def set_download_progress(task_id: Optional[str], percent: int, status_text: str, downloaded_bytes: int = 0, total_bytes: int = 0):
    if not task_id:
        return
    _download_progress[task_id] = {
        "percent": max(0, min(100, int(percent))),
        "status_text": status_text,
        "downloaded_bytes": downloaded_bytes,
        "total_bytes": total_bytes,
    }


def get_download_progress(task_id: str) -> Dict[str, Any]:
    return _download_progress.get(task_id, {
        "percent": 5,
        "status_text": "正在初始化解析...",
        "downloaded_bytes": 0,
        "total_bytes": 0,
    })


def extract_url_from_text(raw_text: str) -> Optional[str]:
    """
    Extract the first valid HTTP/HTTPS URL from messy share text
    (e.g. Douyin / Xiaohongshu mobile share copy).
    """
    if not raw_text:
        return None
    m = re.search(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", raw_text.strip())
    if not m:
        return None
    url = m.group(0).rstrip(".,;!?，。；！？、)】」』\"'")
    return url


def _resolve_redirect_url(url: str) -> str:
    """Follow HTTP 301/302 redirects (e.g. v.douyin.com / xhslink.com / b23.tv) to get final URL."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _DESKTOP_UA})
        with urllib.request.urlopen(req, timeout=8, context=_SSL_CTX) as resp:
            return resp.geturl() or url
    except urllib.error.HTTPError as e:
        return e.geturl() or url
    except Exception:
        return url


def _normalize_douyin_url(url: str) -> str:
    """Normalize any Douyin share/modal/iesdouyin URL to https://www.douyin.com/video/{id}."""
    resolved = _resolve_redirect_url(url)
    # Check modal_id query parameter first
    parsed = urllib.parse.urlparse(resolved)
    qs = urllib.parse.parse_qs(parsed.query)
    if "modal_id" in qs and qs["modal_id"]:
        aid = qs["modal_id"][0]
        if aid.isdigit():
            return f"https://www.douyin.com/video/{aid}"

    # Check /video/{id} or /share/video/{id} or /note/{id}
    m = re.search(r"/(?:video|note)/(\d{15,22})", resolved)
    if m:
        return f"https://www.douyin.com/video/{m.group(1)}"

    return resolved


def _normalize_tiktok_url(url: str) -> str:
    """Resolve TikTok short links (vm/vt.tiktok.com, /t/...) and strip tracking query params."""
    raw = (url or "").strip()
    lower = raw.lower()
    if any(k in lower for k in ("vm.tiktok.com", "vt.tiktok.com", "/t/", "m.tiktok.com")):
        raw = _resolve_redirect_url(raw)
    try:
        parsed = urllib.parse.urlparse(raw)
        if "tiktok.com" in (parsed.netloc or "").lower():
            m = re.search(r"/@([^/]+)/(video|photo)/(\d{15,22})", parsed.path)
            if m:
                return f"https://www.tiktok.com/@{m.group(1)}/{m.group(2)}/{m.group(3)}"
            m2 = re.search(r"/(video|photo)/(\d{15,22})", parsed.path)
            if m2:
                return f"https://www.tiktok.com/@_/{m2.group(1)}/{m2.group(2)}"
    except Exception:
        pass
    return raw


_XHS_CDN_HOSTS = (
    "https://sns-video-bd.xhscdn.com/",
    "https://sns-video-hw.xhscdn.com/",
    "https://sns-video-al.xhscdn.com/",
    "https://sns-video-qc.xhscdn.com/",
)


def _build_xhs_origin_urls(origin_key: str) -> list:
    """Build watermark-free Xiaohongshu original MP4 URLs across CDN mirrors."""
    key = html.unescape(str(origin_key or "").replace("\\u002F", "/").replace("\\/", "/")).strip().lstrip("/")
    if not key or key.startswith("http"):
        return [key] if key.startswith("http") else []
    return [f"{base}{key}" for base in _XHS_CDN_HOSTS]


def _is_xhs_watermarked_stream(url: str) -> bool:
    u = (url or "").lower()
    return "xhscdn.com" in u and "/stream/" in u


def _normalize_xhs_url(url: str) -> str:
    """Rewrite /user/profile/<uid>/<noteId> or /search_result/<noteId> to canonical /explore/<noteId> keeping xsec_token."""
    try:
        parsed = urllib.parse.urlparse(url)
        if "xiaohongshu.com" not in (parsed.netloc or "").lower():
            return url
        m = (
            re.search(r"/user/profile/[^/]+/([0-9a-f]{16,})", parsed.path, re.I)
            or re.search(r"/search_result/([0-9a-f]{16,})", parsed.path, re.I)
        )
        if m:
            qs = f"?{parsed.query}" if parsed.query else ""
            return f"https://www.xiaohongshu.com/explore/{m.group(1)}{qs}"
    except Exception:
        pass
    return url


def _is_xhs_junk_image_url(url: str) -> bool:
    """Filter out Xiaohongshu UI logos, placeholders, avatars, and comment attachments."""
    u = (url or "").lower()
    return any(
        bad in u
        for bad in (
            "avatar",
            "sns-avatar",
            "picasso-static",
            "fe-platform",
            "fe-video-qc",
            "/comment/",
        )
    )


def _extract_xhs_image_token(url: str) -> str:
    """
    Extract canonical Xiaohongshu image token from any xhscdn / ci.xiaohongshu.com URL:
    Handles /<timestamp>/<hex_sig>/<prefix>/<fileId> (e.g. note_pre_post_uhdr/..., notes_pre_post/...,
    spectrum/..., or bare 1040g...) automatically for all current and future XHS prefixes.
    """
    u = html.unescape(str(url or "").replace("\\u002F", "/").replace("\\/", "/")).strip()
    if not u:
        return ""
    try:
        parsed = urllib.parse.urlparse(u)
        path = parsed.path.split("!", 1)[0].strip("/")
        if not path:
            return ""
        segs = [s for s in path.split("/") if s]
        # Standard signed sns-webpic path: /<10-14 digit ts>/<24-40 hex sig>/<token...>
        if len(segs) >= 3 and re.fullmatch(r"\d{10,14}", segs[0]) and re.fullmatch(r"[0-9a-f]{24,40}", segs[1], re.I):
            return "/".join(segs[2:])
        for idx, seg in enumerate(segs):
            if seg in ("spectrum", "notes_pre_post", "note_pre_post_uhdr", "notes_pre_post_uhdr", "notes_uhdr") and idx + 1 < len(segs):
                return "/".join(segs[idx:])
        return segs[-1] if segs else ""
    except Exception:
        return ""


def _xhs_image_dedupe_key(url: str) -> str:
    """Extract canonical file identifier from an XHS image URL so WB_PRV and WB_DFT dedupe cleanly."""
    tok = _extract_xhs_image_token(url)
    return tok.lower() if tok else str(url or "").strip().lower()


def _build_xhs_image_candidates(raw_url: str) -> list:
    """
    Build ordered watermark-free HD candidates for a Xiaohongshu image URL:
    1. ci.xiaohongshu.com/<token>?imageView2/format/jpeg (proven watermark-free HD JPEG)
    2. sns-img-bd.xhscdn.com/<token> (raw uncompressed watermark-free original)
    3. Upgraded sns-webpic URL (!nd_dft_..., Pillow converts WebP -> crisp JPG)
    4. Original URL as last resort
    """
    u = html.unescape(str(raw_url or "").replace("\\u002F", "/").replace("\\/", "/")).strip()
    if u.startswith("//"):
        u = "https:" + u
    elif u.startswith("http://"):
        u = "https://" + u[7:]
    if not u.startswith("https://"):
        return []

    cands = []

    def _add(x: str):
        if x and x not in cands:
            cands.append(x)

    lower_u = u.lower()
    if "xhscdn.com" in lower_u or "xiaohongshu.com" in lower_u:
        tok = _extract_xhs_image_token(u)
        if tok and len(tok) >= 12:
            _add(f"https://ci.xiaohongshu.com/{tok}?imageView2/format/jpeg")
            _add(f"https://sns-img-bd.xhscdn.com/{tok}")

    # Upgrade preview token to default no-watermark HD token
    upgraded = re.sub(r"!nd_prv_", "!nd_dft_", u)
    _add(upgraded)
    if u != upgraded:
        _add(u)

    return cands


def _parse_xhs_initial_state_json(page: str) -> Optional[dict]:
    """Extract and parse window.__INITIAL_STATE__ JSON object from Xiaohongshu HTML safely."""
    idx = page.find("window.__INITIAL_STATE__")
    if idx < 0:
        return None
    eq_idx = page.find("=", idx)
    if eq_idx < 0:
        return None
    brace_idx = page.find("{", eq_idx)
    if brace_idx < 0:
        return None
    end_script = page.find("</script>", brace_idx)
    raw = (page[brace_idx:end_script] if end_script > brace_idx else page[brace_idx:]).strip()
    raw = raw.rstrip(";").strip()
    if not raw.startswith("{"):
        return None
    # Replace JS `undefined` literals (both object values and array elements) with JSON `null`
    sanitized = re.sub(r"(?<=[:\[,])\s*undefined\b", " null", raw)
    try:
        return json.loads(sanitized)
    except Exception:
        try:
            obj, _ = json.JSONDecoder().raw_decode(sanitized)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None


def _extract_xhs_note_obj(state: dict, target_note_id: str = "") -> Optional[dict]:
    """Locate the exact target Xiaohongshu note dict inside parsed __INITIAL_STATE__."""
    if not isinstance(state, dict):
        return None
    note_map = (state.get("note") or {}).get("noteDetailMap") or {}
    if isinstance(note_map, dict) and note_map:
        keys = [target_note_id] if (target_note_id and target_note_id in note_map) else list(note_map.keys())
        for k in keys:
            entry = note_map.get(k) or {}
            note = entry.get("note") if isinstance(entry, dict) else None
            if isinstance(note, dict) and (note.get("imageList") or note.get("video") or note.get("type")):
                return note
    # Mobile SSR layout: noteData.data.noteData
    note_data = ((state.get("noteData") or {}).get("data") or {}).get("noteData") or {}
    if isinstance(note_data, dict) and (note_data.get("imageList") or note_data.get("video") or note_data.get("type")):
        return note_data
    return None


def _extract_images_from_xhs_note(note: dict) -> list:
    """Extract ordered, deduplicated HD image URLs from a single XHS note object."""
    images = []
    seen_keys = set()
    img_list = note.get("imageList") or []
    if not isinstance(img_list, list):
        return images
    for item in img_list:
        if not isinstance(item, dict):
            continue
        picked = ""
        info_list = item.get("infoList") or []
        if isinstance(info_list, list):
            for info in info_list:
                if isinstance(info, dict) and info.get("imageScene") == "WB_DFT" and info.get("url"):
                    picked = info["url"]
                    break
            if not picked:
                for info in info_list:
                    if isinstance(info, dict) and info.get("url"):
                        picked = info["url"]
                        break
        if not picked:
            picked = item.get("urlDefault") or item.get("urlPre") or item.get("url") or ""
        if not picked:
            continue
        u = html.unescape(str(picked).replace("\\u002F", "/").replace("\\/", "/")).strip()
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("http://"):
            u = "https://" + u[7:]
        if not u.startswith("https://") or _is_xhs_junk_image_url(u):
            continue
        k = _xhs_image_dedupe_key(u)
        if k and k not in seen_keys:
            seen_keys.add(k)
            images.append(u)
    return images


def _extract_videos_from_xhs_note(note: dict) -> list:
    """Extract watermark-free video URLs STRICTLY from note['video'] (never from live-photo imageList)."""
    if not isinstance(note, dict):
        return []
    note_type = str(note.get("type") or "").lower()
    if note_type == "normal":
        return []
    v_obj = note.get("video")
    if not isinstance(v_obj, dict) or not v_obj:
        return []

    cands = []
    # 1. PRIORITY: watermark-free originVideoKey
    consumer = v_obj.get("consumer") if isinstance(v_obj.get("consumer"), dict) else {}
    origin_key = consumer.get("originVideoKey") or v_obj.get("originVideoKey") or ""
    if isinstance(origin_key, str) and origin_key.strip():
        for u in _build_xhs_origin_urls(origin_key):
            if u not in cands:
                cands.append(u)

    # 2. FALLBACK: video.media.stream (H.264 first)
    stream = ((v_obj.get("media") or {}).get("stream") or {}) if isinstance(v_obj.get("media"), dict) else {}
    if isinstance(stream, dict):
        for codec in ("h264", "h265", "av1"):
            arr = stream.get(codec)
            if isinstance(arr, list):
                for entry in arr:
                    if isinstance(entry, dict):
                        mu = entry.get("masterUrl") or ""
                        if isinstance(mu, str) and mu.strip().startswith("http"):
                            u = html.unescape(mu.replace("\\u002F", "/").replace("\\/", "/").strip())
                            if u not in cands:
                                cands.append(u)
    return cands


def _extract_xhs_images_from_page(page: str, target_note_id: str = "") -> list:
    """
    Extract ordered, deduplicated, watermark-free HD image URLs from Xiaohongshu HTML.
    """
    state = _parse_xhs_initial_state_json(page)
    if isinstance(state, dict):
        note = _extract_xhs_note_obj(state, target_note_id=target_note_id)
        if note:
            imgs = _extract_images_from_xhs_note(note)
            if imgs:
                return imgs

    # Regex fallback only when JSON parse failed
    images = []
    seen_keys = set()

    def _push(raw_u: str):
        u = html.unescape(str(raw_u or "").replace("\\u002F", "/").replace("\\/", "/")).strip()
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("http://"):
            u = "https://" + u[7:]
        if not u.startswith("https://") or _is_xhs_junk_image_url(u):
            return
        k = _xhs_image_dedupe_key(u)
        if k and k not in seen_keys:
            seen_keys.add(k)
            images.append(u)

    for pat in (
        r'"urlDefault"\s*:\s*"([^"]+)"',
        r'"imageScene"\s*:\s*"WB_DFT"\s*,\s*"url"\s*:\s*"([^"]+)"',
    ):
        for m in re.findall(pat, page):
            _push(m)
        if images:
            return images

    for og in re.findall(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', page, re.I):
        _push(og)
    return images


def _fetch_xhs_html_with_ua(url: str, ua: str) -> str:
    headers = {
        "User-Agent": ua,
        "Referer": "https://www.xiaohongshu.com/",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception:
        try:
            curl_bin = shutil.which("curl") or "curl"
            res = subprocess.run(
                [curl_bin, "-sL", "-k", "--max-time", "10", "-A", ua, "-e", "https://www.xiaohongshu.com/", url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=12,
                **get_subprocess_kwargs()
            )
            return res.stdout or ""
        except Exception:
            return ""


def _extract_xhs_media_package(url: str) -> Tuple[list, list, str]:
    """
    Fetch Xiaohongshu note HTML (trying Mobile SSR & Desktop SSR) and return:
    (video_candidates, image_urls, title)
    Strictly respects note.type: 'normal' (photo / live-photo) NEVER gets hijacked by live-photo masterUrl!
    """
    url = _normalize_xhs_url(url)
    note_id_m = re.search(r"/(?:explore|item)/([0-9a-f]{16,})", url, re.I)
    target_note_id = note_id_m.group(1) if note_id_m else ""

    best_videos, best_images, best_title = [], [], ""

    for ua in (_MOBILE_UA, _MOBILE_UA, _DESKTOP_UA):
        page = _fetch_xhs_html_with_ua(url, ua)
        if not page:
            continue

        # 1. Preferred structured JSON extraction (immune to live-photo/recommended-feed bleed!)
        state = _parse_xhs_initial_state_json(page)
        if isinstance(state, dict):
            note = _extract_xhs_note_obj(state, target_note_id=target_note_id)
            if isinstance(note, dict):
                v_cands = _extract_videos_from_xhs_note(note)
                i_urls = _extract_images_from_xhs_note(note)
                n_title = str(note.get("title") or note.get("desc") or "").strip()
                if v_cands or i_urls:
                    return v_cands, i_urls, n_title

        # 2. Regex fallback (only if JSON state couldn't be parsed)
        try:
            is_normal_type = bool(re.search(r'"type"\s*:\s*"normal"', page))
            i_urls = _extract_xhs_images_from_page(page, target_note_id=target_note_id)
            v_cands = []
            if not is_normal_type:
                for ok in re.findall(r'"originVideoKey"\s*:\s*"([^"]+)"', page):
                    for u in _build_xhs_origin_urls(ok):
                        if u not in v_cands:
                            v_cands.append(u)
                if not i_urls:
                    masters = re.findall(r'"masterUrl"\s*:\s*"([^"]+)"', page)
                    h264_m, other_m = [], []
                    for m in masters:
                        u = html.unescape(m.replace("\\u002F", "/").replace("\\/", "/").strip())
                        if u.startswith("http"):
                            (h264_m if "_259.mp4" in u else other_m).append(u)
                    for u in h264_m + other_m:
                        if u not in v_cands:
                            v_cands.append(u)

            n_title = ""
            t_m = re.search(r'"title"\s*:\s*"([^"]+)"', page)
            if t_m and t_m.group(1).strip():
                n_title = t_m.group(1).strip()
            if not n_title:
                d_m = re.search(r'"desc"\s*:\s*"([^"]+)"', page)
                if d_m and d_m.group(1).strip():
                    n_title = d_m.group(1).strip()

            if v_cands or i_urls:
                return v_cands, i_urls, n_title
        except Exception as e:
            logger.warning(f"XHS regex parse fallback failed: {e}")

    return best_videos, best_images, best_title


def _extract_xhs_direct_candidates(url: str) -> Tuple[list, str]:
    """
    Fast path for Xiaohongshu (xhslink.cn / xhslink.com / xiaohongshu.com):
    Request with iPhone Mobile UA so Xiaohongshu SSR returns __INITIAL_STATE__
    with originVideoKey (WATERMARK-FREE original MP4!) and masterUrl fallback.
    Returns (ordered_candidate_urls, title).
    """
    video_candidates, _, title = _extract_xhs_media_package(url)
    return video_candidates, title


def _extract_xhs_direct_http(url: str) -> Tuple[Optional[str], str]:
    cands, title = _extract_xhs_direct_candidates(url)
    return (cands[0] if cands else None), title


_HIDDEN_PARSER_WIN = None
_HIDDEN_PARSER_LOCK = threading.Lock()


def _get_or_create_hidden_webview(target_url: str):
    import webview
    global _HIDDEN_PARSER_WIN
    if _HIDDEN_PARSER_WIN is not None:
        try:
            _HIDDEN_PARSER_WIN.load_url(target_url)
            return _HIDDEN_PARSER_WIN
        except Exception:
            _HIDDEN_PARSER_WIN = None
    _HIDDEN_PARSER_WIN = webview.create_window(
        "SceneGIF Link Parser",
        target_url,
        width=900,
        height=640,
        hidden=True
    )
    return _HIDDEN_PARSER_WIN


def _extract_via_hidden_webview(target_url: str, platform_type: str, timeout_sec: int = 13, task_id: Optional[str] = None) -> Tuple[Optional[str], str]:
    """
    Use a hidden native pywebview window to execute JS challenges (Douyin a_bogus / XHS web_session)
    and extract the direct watermark-free MP4 stream URL and title.
    """
    set_download_progress(task_id, 12, "正在启动安全网页环境解析无水印地址...")
    w = _get_or_create_hidden_webview(target_url)
    stream_url = None
    title = ""

    try:
        steps = int(max(6, timeout_sec / 0.7))
        for step_idx in range(steps):
            pct = min(38, 15 + step_idx * 4)
            set_download_progress(task_id, pct, "正在提取无水印视频源...")
            time.sleep(0.7)
            try:
                if platform_type == "douyin":
                    m_id = re.search(r"/video/(\d+)", target_url)
                    target_aweme_id = m_id.group(1) if m_id else ""
                    res = w.evaluate_js(f"""
                        (function() {{
                            const targetId = "{target_aweme_id}";
                            const root = document.querySelector('#root') || document.body;
                            if (!root) return null;
                            const fk = Object.keys(root).find(k => k.startsWith('__reactContainer') || k.startsWith('__reactFiber'));
                            if (!fk) return null;

                            function findAwemeObj(obj, depth, seen) {{
                                if (!obj || typeof obj !== 'object' || depth > 7 || seen.has(obj)) return null;
                                seen.add(obj);
                                const id = String(obj.awemeId || obj.aweme_id || '');
                                const playArr = (obj.video && obj.video.playAddr) || obj.playAddr;
                                if (Array.isArray(playArr) && playArr.length > 0 && playArr[0] && playArr[0].src) {{
                                    if (!targetId || !id || id === targetId) {{
                                        return {{
                                            url: playArr[0].src,
                                            title: (typeof obj.desc === 'string' && obj.desc.trim()) ? obj.desc.trim() : document.title,
                                            exactId: id === targetId
                                        }};
                                    }}
                                }}
                                for (const k of Object.keys(obj)) {{
                                    if (k.startsWith('_') || k === 'deps' || k === 'return' || k === 'stateNode') continue;
                                    try {{
                                        const sub = findAwemeObj(obj[k], depth + 1, seen);
                                        if (sub && sub.exactId) return sub;
                                        if (sub && ! targetId) return sub;
                                    }} catch(e) {{}}
                                }}
                                return null;
                            }}

                            const visited = new Set();
                            const objSeen = new Set();
                            const stack = [root[fk]];
                            let fallbackMatch = null;
                            while (stack.length > 0) {{
                                const node = stack.pop();
                                if (!node || visited.has(node)) continue;
                                visited.add(node);
                                for (const propObj of [node.memoizedProps, node.memoizedState]) {{
                                    const found = findAwemeObj(propObj, 0, objSeen);
                                    if (found) {{
                                        let u = found.url;
                                        if (u.startsWith('//')) u = 'https:' + u;
                                        const pageTitle = (document.title || '').replace(/\\s*-\\s*抖音$/, '').trim();
                                        const finalTitle = found.title || pageTitle;
                                        if (found.exactId) {{
                                            return {{ title: finalTitle, url: u }};
                                        }}
                                        if (!fallbackMatch) {{
                                            fallbackMatch = {{ title: pageTitle || finalTitle, url: u }};
                                        }}
                                    }}
                                }}
                                if (node.child) stack.push(node.child);
                                if (node.sibling) stack.push(node.sibling);
                            }}
                            return fallbackMatch;
                        }})()
                    """)
                else:
                    # Xiaohongshu or generic HTML5 video page
                    res = w.evaluate_js(r"""
                        (function() {
                            const html = document.documentElement ? document.documentElement.innerHTML : '';
                            // 0. PRIORITY for XHS: watermark-free originVideoKey from __INITIAL_STATE__ or HTML
                            try {
                                const st = window.__INITIAL_STATE__;
                                const map = st && st.note && st.note.noteDetailMap;
                                if (map && typeof map === 'object') {
                                    for (const k of Object.keys(map)) {
                                        const note = map[k] && map[k].note;
                                        const ok = note && note.video && note.video.consumer && note.video.consumer.originVideoKey;
                                        if (typeof ok === 'string' && ok.trim()) {
                                            const cleanKey = ok.replace(/\\u002F/g, '/').replace(/\\\//g, '/').replace(/^\/+/, '');
                                            return {
                                                title: (note.title || note.desc || document.title || '').trim(),
                                                url: 'https://sns-video-bd.xhscdn.com/' + cleanKey
                                            };
                                        }
                                    }
                                }
                            } catch (e) {}
                            const okMatch = html.match(/"originVideoKey"\s*:\s*"([^"]+)"/);
                            if (okMatch && okMatch[1]) {
                                const cleanKey = okMatch[1].replace(/\\u002F/g, '/').replace(/\\\//g, '/').replace(/^\/+/, '');
                                return {
                                    title: document.title || '',
                                    url: 'https://sns-video-bd.xhscdn.com/' + cleanKey
                                };
                            }
                            // 1. Fallback: Check XHS sns-video CDN mp4
                            const m = html.match(/https?:\\?\/\\?\/sns-video[^"'\s\\]+\.mp4[^"'\s\\]*/);
                            if (m && m[0]) {
                                return {
                                    title: document.title || '',
                                    url: m[0].replace(/\\u002F/g, '/').replace(/\\\//g, '/')
                                };
                            }
                            // 2. Check direct <video> src if http(s)
                            const vids = Array.from(document.querySelectorAll('video'));
                            for (const v of vids) {
                                const s = v.currentSrc || v.src || '';
                                if (s.startsWith('http') && !s.includes('uuu_265.mp4')) {
                                    return { title: document.title || '', url: s };
                                }
                            }
                            return null;
                        })()
                    """)

                if res and isinstance(res, dict) and res.get("url"):
                    stream_url = html.unescape(res["url"].strip())
                    title = (res.get("title") or "").strip()
                    break
            except Exception:
                pass
    finally:
        try:
            w.load_url("about:blank")
        except Exception:
            pass

    return stream_url, title


def _download_stream_to_file(stream_url: str, dest_path: Path, referer: str = "", task_id: Optional[str] = None) -> int:
    """Download an HTTP video stream to dest_path using fast native curl (IPv4 + HTTP/2) with urllib Range-resume fallback."""
    headers = {
        "User-Agent": _DESKTOP_UA,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Sec-Fetch-Dest": "video",
        "Sec-Fetch-Mode": "no-cors",
        "Sec-Fetch-Site": "cross-site",
    }
    origin = ""
    if referer:
        headers["Referer"] = referer
        try:
            rp = urllib.parse.urlparse(referer)
            if rp.scheme and rp.netloc:
                origin = f"{rp.scheme}://{rp.netloc}"
                headers["Origin"] = origin
        except Exception:
            pass

    set_download_progress(task_id, 42, "已获取无水印源，正在 HTTP/2 高速下载...")

    # 1. Primary fast path: OS-native curl with IPv4 (-4) + HTTP/2 + browser video headers
    #    Avoids Python urllib IPv6 stalls under TUN VPNs and Douyin HTTP/1.1 1MB throttling.
    curl_bin = shutil.which("curl.exe" if sys.platform == "win32" else "curl") or shutil.which("curl")
    if curl_bin:
        cmd = [
            curl_bin,
            "-4",
            "-fsSL",
            "-k",
            "--retry", "2",
            "--retry-delay", "1",
            "--connect-timeout", "8",
            "--speed-time", "10",
            "--speed-limit", "8192",
            "--max-time", "45",
            "-A", _DESKTOP_UA,
            "-H", "Accept: */*",
            "-H", "Accept-Encoding: identity",
            "-H", "Sec-Fetch-Dest: video",
            "-H", "Sec-Fetch-Mode: no-cors",
        ]
        if referer:
            cmd.extend(["-e", referer])
        if origin:
            cmd.extend(["-H", f"Origin: {origin}"])
        cmd.extend(["-o", str(dest_path), stream_url])
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **get_subprocess_kwargs())
            t_start = time.time()
            while proc.poll() is None:
                if time.time() - t_start > 50:
                    proc.kill()
                    raise TimeoutError("curl download timeout")
                if dest_path.exists():
                    try:
                        dl_b = dest_path.stat().st_size
                        dl_mb = dl_b / (1024 * 1024)
                        pct = min(94, 42 + int(dl_mb * 9))
                        set_download_progress(
                            task_id,
                            pct,
                            f"正在高速下载视频... {dl_mb:.1f} MB",
                            dl_b,
                            0,
                        )
                    except Exception:
                        pass
                time.sleep(0.25)
            if proc.returncode == 0 and dest_path.exists():
                total_bytes = dest_path.stat().st_size
                if total_bytes >= 10000 and not _looks_like_html_file(dest_path):
                    set_download_progress(task_id, 98, "正在校验并保存视频文件...", total_bytes, total_bytes)
                    return total_bytes
                dest_path.unlink(missing_ok=True)
        except Exception as curl_err:
            logger.warning(f"Fast curl HTTP/2 download failed ({curl_err}), falling back to urllib...")
            dest_path.unlink(missing_ok=True)

    # 2. Fallback: urllib with Content-Length verification + Range auto-resume
    set_download_progress(task_id, 50, "正在切换备用通道下载视频...")
    req = urllib.request.Request(stream_url, headers=headers)
    total_bytes = 0
    content_len = 0
    try:
        with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as resp:
            content_len = int(resp.headers.get("Content-Length") or 0)
            with open(dest_path, "wb") as f:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    f.write(chunk)
                    total_bytes += len(chunk)
                    dl_mb = total_bytes / (1024 * 1024)
                    if content_len > 0:
                        tot_mb = content_len / (1024 * 1024)
                        pct = 50 + int((total_bytes / content_len) * 46)
                        set_download_progress(
                            task_id,
                            min(96, pct),
                            f"正在高速下载视频... {dl_mb:.1f} MB / {tot_mb:.1f} MB",
                            total_bytes,
                            content_len
                        )
                    else:
                        pct = min(94, 52 + int(dl_mb * 3))
                        set_download_progress(
                            task_id,
                            pct,
                            f"正在高速下载视频... 已下载 {dl_mb:.1f} MB",
                            total_bytes,
                            0
                        )

        resume_attempts = 0
        while content_len > 0 and total_bytes < content_len and resume_attempts < 6:
            resume_attempts += 1
            r_headers = dict(headers)
            r_headers["Range"] = f"bytes={total_bytes}-{content_len - 1}"
            r_req = urllib.request.Request(stream_url, headers=r_headers)
            before_bytes = total_bytes
            with urllib.request.urlopen(r_req, timeout=30, context=_SSL_CTX) as r_resp:
                if getattr(r_resp, "status", 200) != 206:
                    break
                with open(dest_path, "ab") as f:
                    while True:
                        chunk = r_resp.read(262144)
                        if not chunk:
                            break
                        f.write(chunk)
                        total_bytes += len(chunk)
            if total_bytes <= before_bytes:
                break
    except Exception as dl_err:
        logger.warning(f"urllib fallback download failed ({dl_err})")
        total_bytes = dest_path.stat().st_size if dest_path.exists() else 0

    set_download_progress(task_id, 98, "正在校验并保存视频文件...", total_bytes, total_bytes)
    return total_bytes


def _find_ytdlp_bin() -> Optional[str]:
    found = shutil.which("yt-dlp")
    if found:
        return found
    for cand in ("/opt/homebrew/bin/yt-dlp", "/usr/local/bin/yt-dlp"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _download_with_ytdlp(url: str, uploads_dir: Path, video_id: str, prefer_tiktok_no_wm: bool = False) -> Optional[Dict[str, Any]]:
    """Use yt-dlp for TikTok / Bilibili / YouTube / standard video sites."""
    ytdlp_bin = _find_ytdlp_bin()
    if not ytdlp_bin:
        return None

    out_template = str(uploads_dir / f"{video_id}.%(ext)s")
    fmt_selector = (
        "b[ext=mp4][format_id!=download][height>=720][vcodec^=avc]/"
        "b[ext=mp4][format_id!=download]/"
        "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b"
        if prefer_tiktok_no_wm
        else "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
    )
    cmd = [
        ytdlp_bin,
        "--no-playlist",
        "--no-warnings",
        "--merge-output-format", "mp4",
        "-f", fmt_selector,
        "--print", "after_move:filepath",
        "--print", "title",
        "-o", out_template,
        url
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
    if res.returncode != 0:
        logger.warning(f"yt-dlp failed on {url}: {res.stderr[:250]}")
        return None

    lines = [l.strip() for l in res.stdout.strip().splitlines() if l.strip()]
    title = lines[0] if len(lines) >= 2 else "在线视频"
    final_path = Path(lines[-1]) if lines else (uploads_dir / f"{video_id}.mp4")
    if not final_path.exists():
        # Search for any matching video_id.* file
        matches = list(uploads_dir.glob(f"{video_id}.*"))
        if matches:
            final_path = matches[0]
        else:
            return None

    clean_title = sanitize_filename(title)[:45] or "在线视频"
    ext = final_path.suffix or ".mp4"
    return {
        "video_id": video_id,
        "filename": f"{clean_title}{ext}",
        "file_size": final_path.stat().st_size,
        "save_path": str(final_path),
    }


def _finalize_download_result(res: Dict[str, Any], uploads_dir: Path) -> Dict[str, Any]:
    """
    Save a human-readable named copy into the unified user Downloads folder
    (`~/Downloads/SceneGIF下载` or custom download_dir, falling back to `data/downloads`)
    so pushed & URL-imported videos ALWAYS appear in the unified Home video wall alongside
    download-only videos and preserve exact download timestamps.
    """
    try:
        import filecmp
        fallback_dl_dir = (uploads_dir.resolve().parent / "downloads").resolve()
        downloads_dir = get_standalone_downloads_dir(fallback_dl_dir)
        downloads_dir.mkdir(parents=True, exist_ok=True)
        raw_filename = res.get("filename") or "下载视频.mp4"
        ext = Path(raw_filename).suffix or ".mp4"
        safe_stem = _safe_download_name(Path(raw_filename).stem, max_len=42, default="下载视频")
        named_path = (downloads_dir / f"{safe_stem}{ext}").resolve()
        src_path = Path(res["save_path"]).resolve()
        if src_path.exists():
            src_stat = src_path.stat()
            src_size = src_stat.st_size
            # Reuse existing identical file if already downloaded; avoid clobbering a different video with same stem
            matched_same = None
            for existing in downloads_dir.glob(f"*{ext}"):
                try:
                    if existing.is_file() and existing.stat().st_size == src_size:
                        if filecmp.cmp(str(src_path), str(existing), shallow=False):
                            matched_same = existing
                            break
                except Exception:
                    pass
            if matched_same is not None:
                # Refresh mtime to the new push/import time so re-pushed video surfaces at the top
                try:
                    os.utime(str(matched_same), (src_stat.st_atime, src_stat.st_mtime))
                except Exception:
                    pass
                named_path = matched_same.resolve()
            else:
                if named_path.exists():
                    named_path = _unique_path(downloads_dir, safe_stem, ext).resolve()
                shutil.copy2(src_path, named_path)
            res["filename"] = named_path.name
            res["playable_path"] = str(named_path)
            res["downloads_dir"] = str(downloads_dir)
            res["mtime"] = float(named_path.stat().st_mtime)
    except Exception as e:
        logger.warning(f"Failed to copy to downloads_dir: {e}")
        res["playable_path"] = res.get("save_path", "")
        res["downloads_dir"] = str(uploads_dir)
    return res


def download_video_from_url(raw_input: str, uploads_dir: Path, task_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Parse a share text or URL (Douyin, Xiaohongshu, Bilibili, YouTube, or direct MP4),
    download the video into uploads_dir, and return {video_id, filename, file_size, save_path, playable_path, downloads_dir}.
    Raises ValueError with user-friendly message on unsupported/invalid links.
    """
    uploads_dir.mkdir(parents=True, exist_ok=True)
    set_download_progress(task_id, 6, "正在识别分享口令与链接...")
    url = extract_url_from_text(raw_input)
    if not url:
        raise ValueError("未能从输入内容中识别出有效的网址链接（需包含 http:// 或 https://）")

    lower_url = url.lower()
    if "weixin.qq.com" in lower_url or "channels.weixin" in lower_url:
        raise ValueError("微信视频号采用私有加密流，不支持通过链接直接下载，请先保存视频文件再拖入软件。")

    video_id = str(uuid.uuid4())
    dest_path = uploads_dir / f"{video_id}.mp4"

    # 1. Direct .mp4 / .mov link
    parsed_path = urllib.parse.urlparse(url).path.lower()
    if parsed_path.endswith((".mp4", ".mov", ".m4v", ".webm")):
        size = _download_stream_to_file(url, dest_path, task_id=task_id)
        if size < 1024:
            dest_path.unlink(missing_ok=True)
            raise ValueError("下载到的视频文件过小或链接已失效。")
        base_name = sanitize_filename(Path(parsed_path).stem)[:45] or "直链视频"
        res = _finalize_download_result({
            "video_id": video_id,
            "filename": f"{base_name}.mp4",
            "file_size": size,
            "save_path": str(dest_path),
        }, uploads_dir)
        set_download_progress(task_id, 100, "下载完成！", size, size)
        return res

    # 2. Douyin (v.douyin.com / douyin.com / iesdouyin.com)
    if any(k in lower_url for k in ("douyin.com", "iesdouyin.com")):
        set_download_progress(task_id, 10, "正在解析抖音短链...")
        norm_url = _normalize_douyin_url(url)
        if "/video/" not in norm_url and any(seg in norm_url.lower() for seg in ("/search/", "/discover", "/channel/", "/follow")):
            raise ValueError("当前推送的是抖音搜索/列表页而非具体视频，请先点开一条视频播放后再推送。")
        with _HIDDEN_PARSER_LOCK:
            stream_url, title = _extract_via_hidden_webview(norm_url, platform_type="douyin", task_id=task_id)
        if not stream_url:
            raise ValueError("未能从该抖音链接提取到视频流（可能为图文笔记、链接已失效或触发验证码）。")
        size = _download_stream_to_file(stream_url, dest_path, referer="https://www.douyin.com/", task_id=task_id)
        if size < 10000:
            dest_path.unlink(missing_ok=True)
            raise ValueError("抖音视频流下载不完整，请稍后重试。")
        clean_title = sanitize_filename(title.replace("- 抖音", "").strip())[:42] or "抖音视频"
        res = _finalize_download_result({
            "video_id": video_id,
            "filename": f"{clean_title}.mp4",
            "file_size": size,
            "save_path": str(dest_path),
        }, uploads_dir)
        res = _embed_result_metrics(res, page_url=norm_url)
        set_download_progress(task_id, 100, "下载完成！", size, size)
        return res

    # 3. Xiaohongshu (xhslink.cn / xhslink.com / xiaohongshu.com)
    if any(k in lower_url for k in ("xiaohongshu.com", "xhslink.com", "xhslink.cn")):
        set_download_progress(task_id, 15, "正在解析小红书无水印原片...")
        candidates, title = _extract_xhs_direct_candidates(url)
        if not candidates:
            resolved_url = _resolve_redirect_url(url)
            wv_url, wv_title = _extract_via_hidden_webview(resolved_url, platform_type="xhs", task_id=task_id)
            if wv_url:
                candidates = [wv_url]
                if not title:
                    title = wv_title
        if not candidates:
            raise ValueError("未能从该小红书链接提取到视频（请确认该笔记是视频笔记而非纯图文笔记，且分享链接包含有效 token）。")

        size = 0
        for idx, cand_url in enumerate(candidates):
            try:
                is_wm_free = not _is_xhs_watermarked_stream(cand_url)
                if idx == 0 and is_wm_free:
                    set_download_progress(task_id, 25, "已锁定无水印原片，正在高速下载...")
                size = _download_stream_to_file(cand_url, dest_path, referer="https://www.xiaohongshu.com/", task_id=task_id)
                if size >= 10000 and not _looks_like_html_file(dest_path):
                    logger.info(f"XHS downloaded successfully ({'watermark-free origin' if is_wm_free else 'stream fallback'}): {size} bytes")
                    break
                dest_path.unlink(missing_ok=True)
                size = 0
            except Exception as dl_err:
                logger.warning(f"XHS candidate {idx + 1}/{len(candidates)} failed ({dl_err}), trying next...")
                dest_path.unlink(missing_ok=True)
                size = 0

        if size < 10000:
            dest_path.unlink(missing_ok=True)
            raise ValueError("小红书视频下载不完整，请稍后重试。")
        clean_title = sanitize_filename(title.replace("- 小红书", "").strip())[:42] or "小红书视频"
        res = _finalize_download_result({
            "video_id": video_id,
            "filename": f"{clean_title}.mp4",
            "file_size": size,
            "save_path": str(dest_path),
        }, uploads_dir)
        res = _embed_result_metrics(res, page_url=url)
        set_download_progress(task_id, 100, "下载完成！", size, size)
        return res

    # 3.5 TikTok (tiktok.com / vm.tiktok.com / vt.tiktok.com)
    if "tiktok.com" in lower_url:
        set_download_progress(task_id, 12, "正在解析 TikTok 无水印视频...")
        norm_tk = _normalize_tiktok_url(url)
        if not re.search(r"/(?:video|photo)/\d{15,22}", norm_tk):
            raise ValueError("当前推送的是 TikTok 列表页或直播页而非具体视频，请点击视频卡片上的按钮或点开单条视频后再推送。")
        set_download_progress(task_id, 28, "正在高速下载 TikTok 无水印原片...")
        ytdlp_res = _download_with_ytdlp(norm_tk, uploads_dir, video_id, prefer_tiktok_no_wm=True)
        if ytdlp_res:
            raw_fname = str(ytdlp_res.get("filename") or "TikTok视频.mp4")
            stem = Path(raw_fname).stem
            clean_tk_title = sanitize_filename(re.sub(r"\s*[-|]\s*TikTok.*$", "", stem, flags=re.I).strip())[:42] or "TikTok视频"
            ytdlp_res["filename"] = f"{clean_tk_title}{Path(raw_fname).suffix or '.mp4'}"
            res = _finalize_download_result(ytdlp_res, uploads_dir)
            set_download_progress(task_id, 100, "下载完成！", res.get("file_size", 0), res.get("file_size", 0))
            return res
        raise ValueError("未能从该 TikTok 链接提取到无水印视频（请确认网络可访问 TikTok，且已安装 yt-dlp）。")

    # 4. Bilibili / YouTube / Other platforms -> Try yt-dlp first, then fallback to hidden webview
    set_download_progress(task_id, 25, "正在调用视频引擎解析下载...")
    ytdlp_res = _download_with_ytdlp(url, uploads_dir, video_id)
    if ytdlp_res:
        res = _finalize_download_result(ytdlp_res, uploads_dir)
        set_download_progress(task_id, 100, "下载完成！", res.get("file_size", 0), res.get("file_size", 0))
        return res

    resolved_url = _resolve_redirect_url(url)
    stream_url, title = _extract_via_hidden_webview(resolved_url, platform_type="generic", task_id=task_id)
    if stream_url:
        size = _download_stream_to_file(stream_url, dest_path, referer=resolved_url, task_id=task_id)
        if size >= 10000:
            clean_title = sanitize_filename(title)[:42] or "网页视频"
            res = _finalize_download_result({
                "video_id": video_id,
                "filename": f"{clean_title}.mp4",
                "file_size": size,
                "save_path": str(dest_path),
            }, uploads_dir)
            set_download_progress(task_id, 100, "下载完成！", size, size)
            return res

    raise ValueError("暂不支持该链接或未能解析出视频流（目前支持：抖音分享链接、TikTok、小红书视频链接、B站链接及 .mp4 直链）。")


def _looks_like_html_file(path: Path) -> bool:
    """Return True if downloaded file starts with HTML/JSON error text instead of binary video."""
    try:
        with open(path, "rb") as f:
            head = f.read(64).lstrip().lower()
        return head.startswith((b"<!doctype", b"<html", b"<head", b"<?xml", b'{"code":', b'{"error"'))
    except Exception:
        return False


def _fetch_douyin_metrics_fallback(page_url: str) -> Dict[str, Any]:
    """
    Lightweight ~0.5s backend safety net for Douyin videos when browser metrics were empty
    (e.g. direct URL paste inside SceneGIF or an unrefreshed tab):
    Fetches mobile share SSR https://www.iesdouyin.com/share/video/{aweme_id}/ and extracts
    digg_count / comment_count / collect_count / share_count / author.nickname from _ROUTER_DATA.
    """
    raw_url = str(page_url or "").strip()
    if not raw_url or ("douyin.com" not in raw_url.lower() and "iesdouyin.com" not in raw_url.lower()):
        return {}
    m = re.search(r"/(?:video|note)/(\d{15,22})", raw_url) or re.search(r"[?&]modal_id=(\d{15,22})", raw_url)
    if not m and "v.douyin.com" in raw_url.lower():
        resolved = _resolve_redirect_url(raw_url)
        m = re.search(r"/(?:video|note)/(\d{15,22})", resolved) or re.search(r"[?&]modal_id=(\d{15,22})", resolved)
    if not m:
        return {}
    aweme_id = m.group(1)
    share_url = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
    try:
        req = urllib.request.Request(
            share_url,
            headers={
                "User-Agent": _MOBILE_UA,
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=4.5, context=_SSL_CTX) as resp:
            html_text = resp.read().decode("utf-8", errors="ignore")
        if not html_text or "digg_count" not in html_text:
            return {}
        rm = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", html_text, re.S)
        if rm:
            data = json.loads(rm.group(1))
            def _find_aweme(o, depth=0):
                if depth > 8 or not isinstance(o, (dict, list)):
                    return None
                if isinstance(o, dict):
                    st = o.get("statistics")
                    if isinstance(st, dict) and ("digg_count" in st or "comment_count" in st):
                        return o
                    for v in o.values():
                        hit = _find_aweme(v, depth + 1)
                        if hit:
                            return hit
                else:
                    for v in o[:10]:
                        hit = _find_aweme(v, depth + 1)
                        if hit:
                            return hit
                return None

            aw = _find_aweme(data)
            if isinstance(aw, dict):
                st = aw.get("statistics") or {}
                au = aw.get("author") or {}
                out: Dict[str, Any] = {
                    "platform": "douyin",
                    "source_url": f"https://www.douyin.com/video/{aweme_id}",
                }
                if st.get("digg_count"):
                    out["likes"] = st["digg_count"]
                if st.get("comment_count"):
                    out["comments"] = st["comment_count"]
                if st.get("collect_count"):
                    out["collects"] = st["collect_count"]
                if st.get("share_count"):
                    out["shares"] = st["share_count"]
                nick = str(au.get("nickname") or "").strip()
                if nick:
                    out["author"] = nick[:48]
                out["recorded_at"] = time.strftime("%Y-%m-%d %H:%M")
                return out
    except Exception as e:
        logger.debug(f"Douyin metrics fallback skipped for {aweme_id}: {e}")
    return {}


def _fetch_xhs_metrics_fallback(page_url: str) -> Dict[str, Any]:
    """Fetch live Xiaohongshu note engagement metrics via Mobile SSR __INITIAL_STATE__."""
    raw_url = str(page_url or "").strip()
    if not raw_url or not any(k in raw_url.lower() for k in ("xiaohongshu.com", "xhslink.com", "xhslink.cn")):
        return {}
    try:
        url = _normalize_xhs_url(raw_url)
        note_id_m = re.search(r"/(?:explore|item)/([0-9a-f]{16,})", url, re.I)
        target_note_id = note_id_m.group(1) if note_id_m else ""
        page = _fetch_xhs_html_with_ua(url, _MOBILE_UA)
        if not page:
            return {}
        state = _parse_xhs_initial_state_json(page)
        if not isinstance(state, dict):
            return {}
        note = _extract_xhs_note_obj(state, target_note_id=target_note_id)
        if not isinstance(note, dict):
            return {}
        ii = note.get("interactInfo") or note.get("interact_info") or {}
        if not isinstance(ii, dict):
            return {}
        out: Dict[str, Any] = {
            "platform": "xhs",
            "source_url": url,
            "recorded_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        likes = ii.get("likedCount") if "likedCount" in ii else ii.get("liked_count")
        comments = ii.get("commentCount") if "commentCount" in ii else ii.get("comment_count")
        collects = ii.get("collectedCount") if "collectedCount" in ii else ii.get("collected_count")
        shares = ii.get("shareCount") if "shareCount" in ii else ii.get("share_count")
        if likes:
            out["likes"] = likes
        if comments:
            out["comments"] = comments
        if collects:
            out["collects"] = collects
        if shares:
            out["shares"] = shares
        user = note.get("user") or {}
        if isinstance(user, dict):
            nick = str(user.get("nickname") or user.get("nickName") or "").strip()
            if nick:
                out["author"] = nick[:48]
        return out if any(out.get(k) for k in ("likes", "comments", "collects", "shares")) else {}
    except Exception as e:
        logger.debug(f"XHS metrics fallback skipped: {e}")
    return {}


def _fetch_bilibili_metrics_fallback(page_url: str) -> Dict[str, Any]:
    """Fetch live Bilibili video engagement metrics from official public view API."""
    raw_url = str(page_url or "").strip()
    if not raw_url or ("bilibili.com" not in raw_url.lower() and "b23.tv" not in raw_url.lower()):
        return {}
    try:
        target = _resolve_redirect_url(raw_url) if "b23.tv" in raw_url.lower() else raw_url
        m = re.search(r"\b(BV[0-9A-Za-z]{8,14})\b", target)
        if not m:
            return {}
        bvid = m.group(1)
        api_url = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"
        req = urllib.request.Request(api_url, headers={"User-Agent": _DESKTOP_UA, "Referer": "https://www.bilibili.com/"})
        with urllib.request.urlopen(req, timeout=5, context=_SSL_CTX) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return {}
        st = data.get("stat") or {}
        owner = data.get("owner") or {}
        out: Dict[str, Any] = {
            "platform": "bilibili",
            "source_url": f"https://www.bilibili.com/video/{bvid}",
            "recorded_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        if st.get("like"):
            out["likes"] = st["like"]
        if st.get("reply"):
            out["comments"] = st["reply"]
        if st.get("favorite"):
            out["collects"] = st["favorite"]
        if st.get("share"):
            out["shares"] = st["share"]
        nick = str(owner.get("name") or "").strip()
        if nick:
            out["author"] = nick[:48]
        return out if any(out.get(k) for k in ("likes", "comments", "collects", "shares")) else {}
    except Exception as e:
        logger.debug(f"Bilibili metrics fallback skipped: {e}")
    return {}


def fetch_live_social_metrics(page_url: str) -> Dict[str, Any]:
    """
    Fetch live engagement metrics (likes / comments / collects / shares / author / recorded_at)
    for supported platforms (Douyin, Xiaohongshu, Bilibili). Returns normalized dict or {}.
    """
    raw = str(page_url or "").strip()
    if not raw:
        return {}
    low = raw.lower()
    fetched: Dict[str, Any] = {}
    if "douyin.com" in low or "iesdouyin.com" in low:
        fetched = _fetch_douyin_metrics_fallback(raw)
    elif any(k in low for k in ("xiaohongshu.com", "xhslink.com", "xhslink.cn")):
        fetched = _fetch_xhs_metrics_fallback(raw)
    elif "bilibili.com" in low or "b23.tv" in low:
        fetched = _fetch_bilibili_metrics_fallback(raw)
    if not fetched:
        return {}
    from backend.video_meta import normalize_social_metrics
    return normalize_social_metrics(fetched, fallback_url=raw)


def _embed_result_metrics(res: Dict[str, Any], social_metrics: Optional[Dict[str, Any]] = None, page_url: str = "") -> Dict[str, Any]:
    """Losslessly embed social metrics into downloaded MP4(s) or image folder sidecar."""
    if not isinstance(res, dict):
        return res
    try:
        from backend.video_meta import embed_video_social_metrics, normalize_social_metrics, has_meaningful_metrics, now_recorded_at
        merged_in = dict(res.get("social_metrics") or {})
        if isinstance(social_metrics, dict):
            for k, v in social_metrics.items():
                if v is not None and str(v).strip():
                    merged_in[k] = v

        # Safety net: if engagement counts are still all empty, try fast ~0.5s platform lookup
        has_any_count = any(
            str(merged_in.get(k) or "").strip() not in ("", "0")
            for k in ("likes", "comments", "collects", "shares")
        )
        effective_url = str(merged_in.get("source_url") or page_url or "").strip()
        if not has_any_count and effective_url:
            fb_metrics = fetch_live_social_metrics(effective_url)
            for k, v in fb_metrics.items():
                if v is not None and str(v).strip() and not str(merged_in.get(k) or "").strip():
                    merged_in[k] = v

        if not str(merged_in.get("recorded_at") or "").strip():
            merged_in["recorded_at"] = now_recorded_at()

        norm = normalize_social_metrics(merged_in, fallback_url=effective_url)
        if not has_meaningful_metrics(norm):
            return res
        seen_paths = set()
        for key in ("saved_path", "save_path", "playable_path"):
            p = res.get(key)
            if not p:
                continue
            rp = str(Path(p).resolve()) if Path(p).exists() else str(p)
            if rp in seen_paths:
                continue
            seen_paths.add(rp)
            embed_video_social_metrics(p, norm, fallback_url=effective_url)
        for key in ("saved_path", "save_path"):
            p = res.get(key)
            if p and Path(p).is_file():
                res["file_size"] = Path(p).stat().st_size
                break
        res["social_metrics"] = norm
    except Exception as e:
        logger.warning(f"Embedding metrics into download result skipped: {e}")
    return res


def download_from_browser_push(
    page_url: str,
    uploads_dir: Path,
    media_url: str = "",
    title: str = "",
    referer: str = "",
    task_id: Optional[str] = None,
    social_metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Download a video pushed by the SceneGIF browser extension and losslessly embed
    social engagement metrics (likes/comments/collects/shares/author/platform) into the MP4.
    """
    res = _download_from_browser_push_core(
        page_url=page_url,
        uploads_dir=uploads_dir,
        media_url=media_url,
        title=title,
        referer=referer,
        task_id=task_id,
    )
    return _embed_result_metrics(res, social_metrics=social_metrics, page_url=page_url)


def _download_from_browser_push_core(
    page_url: str,
    uploads_dir: Path,
    media_url: str = "",
    title: str = "",
    referer: str = "",
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Download a video pushed by the SceneGIF browser extension.
    Prefers direct HTTP(S) <video> stream URL captured from the user's logged-in browser tab
    (works on OceanEngine / Chanmama / Douyin / XHS / any HTML5 video site),
    and falls back seamlessly to page URL parsing if media_url is missing or blob:.
    """
    uploads_dir = Path(uploads_dir)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    clean_media = (media_url or "").strip()
    clean_page = (page_url or "").strip()
    clean_title = sanitize_filename(re.sub(r"\s*[-|]\s*TikTok.*$", "", (title or "").replace("- 抖音", "").replace("- 小红书", ""), flags=re.I).strip())[:42]

    # If browser pushed a watermarked XHS /stream/ URL alongside an XHS note page_url,
    # automatically upgrade to the watermark-free originVideoKey original MP4 first!
    is_xhs_page = any(k in clean_page.lower() for k in ("xiaohongshu.com", "xhslink.com", "xhslink.cn"))
    if is_xhs_page and (not clean_media or _is_xhs_watermarked_stream(clean_media)):
        try:
            origin_cands, xhs_title = _extract_xhs_direct_candidates(clean_page)
            wm_free_cands = [u for u in origin_cands if not _is_xhs_watermarked_stream(u)]
            if wm_free_cands:
                video_id = str(uuid.uuid4())
                dest_path = uploads_dir / f"{video_id}.mp4"
                for cand in wm_free_cands:
                    try:
                        size = _download_stream_to_file(cand, dest_path, referer="https://www.xiaohongshu.com/", task_id=task_id)
                        if size >= 10000 and not _looks_like_html_file(dest_path):
                            final_title = clean_title or sanitize_filename(xhs_title.replace("- 小红书", "").strip())[:42] or "小红书视频"
                            res = _finalize_download_result({
                                "video_id": video_id,
                                "filename": f"{final_title}.mp4",
                                "file_size": size,
                                "save_path": str(dest_path),
                            }, uploads_dir)
                            set_download_progress(task_id, 100, "下载完成（无水印原片）！", size, size)
                            return res
                        dest_path.unlink(missing_ok=True)
                    except Exception:
                        dest_path.unlink(missing_ok=True)
        except Exception as e:
            logger.warning(f"XHS watermark-free upgrade skipped ({e}), falling back to pushed stream...")

    if clean_media.lower().startswith(("http://", "https://")) and not clean_media.lower().startswith("blob:"):
        video_id = str(uuid.uuid4())
        dest_path = uploads_dir / f"{video_id}.mp4"
        media_cands = [clean_media]
        # If browser pushed an XHS originVideoKey URL on sns-video-bd, also add hw/al/qc mirrors
        if "xhscdn.com/" in clean_media.lower() and "/stream/" not in clean_media.lower():
            m_key = re.search(r"xhscdn\.com/(.+)$", clean_media)
            if m_key:
                for u in _build_xhs_origin_urls(m_key.group(1)):
                    if u not in media_cands:
                        media_cands.append(u)
        for cand_media in media_cands:
            try:
                ref = referer or clean_page
                size = _download_stream_to_file(cand_media, dest_path, referer=ref, task_id=task_id)
                if size >= 10000 and not _looks_like_html_file(dest_path):
                    fname = f"{clean_title or '浏览器推送视频'}.mp4"
                    res = _finalize_download_result({
                        "video_id": video_id,
                        "filename": fname,
                        "file_size": size,
                        "save_path": str(dest_path),
                    }, uploads_dir)
                    set_download_progress(task_id, 100, "下载完成！", size, size)
                    return res
                dest_path.unlink(missing_ok=True)
            except Exception as e:
                logger.warning(f"Direct browser media_url download failed ({e}), trying next...")
                dest_path.unlink(missing_ok=True)

    if clean_page:
        res = download_video_from_url(clean_page, uploads_dir, task_id=task_id)
        if clean_title and res.get("filename") in ("网页视频.mp4", "抖音视频.mp4", "小红书视频.mp4", "直链视频.mp4"):
            res["filename"] = f"{clean_title}.mp4"
        return res

    raise ValueError("未检测到可下载的视频地址，请确保当前网页正在播放或包含视频。")


def _get_extension_settings_path() -> Path:
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        base = Path(env_root) / "data"
    elif getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent / "data"
    else:
        base = Path(__file__).resolve().parent.parent / "data"
    base.mkdir(parents=True, exist_ok=True)
    return base / "extension_settings.json"


def get_custom_downloads_dir() -> str:
    """Return user-configured custom download folder from data/extension_settings.json, or ''."""
    try:
        p = _get_extension_settings_path()
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            val = str(data.get("download_dir") or "").strip()
            if val:
                return val
    except Exception:
        pass
    return ""


def set_custom_downloads_dir(custom_dir: str) -> str:
    """Persist custom download folder (pass '' to reset to default ~/Downloads/SceneGIF下载)."""
    val = str(custom_dir or "").strip()
    if val:
        target = Path(val).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        val = str(target.resolve())
    p = _get_extension_settings_path()
    data: Dict[str, Any] = {}
    try:
        if p.is_file():
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}
    data["download_dir"] = val
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return val


def get_standalone_downloads_dir(fallback_root: Optional[Path] = None) -> Path:
    """
    Return the user-facing download-only folder:
    1) User-configured custom folder (data/extension_settings.json -> download_dir) if set;
    2) Otherwise default ~/Downloads/SceneGIF下载 (never pollutes SceneGIF uploads/splitting queue).
    """
    custom = get_custom_downloads_dir()
    if custom:
        try:
            target = Path(custom).expanduser()
            target.mkdir(parents=True, exist_ok=True)
            return target.resolve()
        except Exception as e:
            logger.warning(f"Custom download_dir '{custom}' unusable, falling back to default: {e}")

    try:
        user_dl = Path.home() / "Downloads"
        if user_dl.exists() and user_dl.is_dir():
            target = user_dl / "SceneGIF下载"
            target.mkdir(parents=True, exist_ok=True)
            return target.resolve()
    except Exception:
        pass
    base = Path(fallback_root) if fallback_root else (Path.cwd() / "data" / "downloads")
    base.mkdir(parents=True, exist_ok=True)
    return base.resolve()


_WIN_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


def _safe_download_name(name: str, max_len: int = 42, default: str = "下载素材") -> str:
    """
    Cross-platform Windows/macOS safe filename or folder name.
    CRITICAL: NEVER appends trailing '...' (trailing dots on folder names break Windows NTFS WinError 3!),
    and preserves short numeric stems like '图_01' cleanly.
    """
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\r\n\t]+', " ", str(name or ""))
    s = re.sub(r"\s+", " ", s).strip(" .")
    if len(s) > max_len:
        s = s[:max_len].strip(" .")
    if not s or s.upper() in _WIN_RESERVED_NAMES:
        return default
    return s


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    """Return a non-colliding Windows/macOS-safe file path inside directory."""
    base = _safe_download_name(stem, max_len=46, default="下载素材")
    cand = directory / f"{base}{suffix}"
    if not cand.exists():
        return cand
    for idx in range(2, 100):
        c2 = directory / f"{base}_{idx}{suffix}"
        if not c2.exists():
            return c2
    return directory / f"{base}_{uuid.uuid4().hex[:4]}{suffix}"


def _unique_dir(parent: Path, name: str) -> Path:
    """Return a non-colliding Windows/macOS-safe directory path (never ends with dots or spaces)."""
    base = _safe_download_name(name, max_len=46, default="小红书图文")
    cand = parent / base
    if not cand.exists():
        cand.mkdir(parents=True, exist_ok=True)
        return cand
    for idx in range(2, 100):
        c2 = parent / f"{base}_{idx}"
        if not c2.exists():
            c2.mkdir(parents=True, exist_ok=True)
            return c2
    c3 = parent / f"{base}_{uuid.uuid4().hex[:4]}"
    c3.mkdir(parents=True, exist_ok=True)
    return c3


def _fetch_raw_bytes(url: str, referer: str = "", timeout: int = 18) -> bytes:
    headers = {
        "User-Agent": _DESKTOP_UA,
        "Accept": "image/jpeg,image/png,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
            return resp.read()
    except Exception as e:
        logger.debug(f"urllib image fetch failed ({e}), trying curl fallback for {url[:80]}")
        curl_bin = shutil.which("curl") or "curl"
        cmd = [
            curl_bin, "-sL", "-k", "--max-time", str(timeout),
            "-A", _DESKTOP_UA,
            "-H", "Accept: image/jpeg,image/png,image/webp,*/*;q=0.8",
        ]
        if referer:
            cmd.extend(["-e", referer])
        cmd.append(url)
        res = subprocess.run(cmd, capture_output=True, timeout=timeout + 3, **get_subprocess_kwargs())
        if res.returncode == 0 and res.stdout:
            return res.stdout
        raise e


def _save_normalized_image_bytes(raw: bytes, dest_dir: Path, stem: str) -> Path:
    """
    Validate image bytes and save as universally compatible .jpg (or .png if transparent).
    Fixes Xiaohongshu WebP / HEIF / missing-extension / JFIF issues completely.
    """
    if not raw or len(raw) < 256:
        raise ValueError("图片数据过小或已失效")
    head = raw[:64].lstrip().lower()
    if head.startswith((b"<!doctype", b"<html", b"<head", b"<?xml", b'{"code":', b'{"error"')):
        raise ValueError("返回内容非图片数据")

    # Fast lossless path: already a clean JPEG
    if raw[:3] == b"\xff\xd8\xff":
        out_path = _unique_path(dest_dir, stem, ".jpg")
        out_path.write_bytes(raw)
        return out_path

    # Decode via Pillow (converts WebP / MPO / GIF / opaque PNG -> crisp .jpg; keeps transparent PNG as .png)
    try:
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
            if fmt == "PNG" and has_alpha:
                out_path = _unique_path(dest_dir, stem, ".png")
                out_path.write_bytes(raw)
                return out_path
            rgb = img.convert("RGB")
            out_path = _unique_path(dest_dir, stem, ".jpg")
            rgb.save(str(out_path), format="JPEG", quality=95, subsampling=0)
            return out_path
    except Exception as pil_err:
        # OpenCV fallback if Pillow lacks codec
        try:
            import cv2
            import numpy as np
            arr = np.frombuffer(raw, dtype=np.uint8)
            mat = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if mat is not None and mat.size > 0:
                ok, encoded = cv2.imencode(".jpg", mat, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                if ok:
                    out_path = _unique_path(dest_dir, stem, ".jpg")
                    out_path.write_bytes(encoded.tobytes())
                    return out_path
        except Exception:
            pass
        raise ValueError(f"图片格式解码失败: {pil_err}")


def _download_single_image_clean(url: str, dest_dir: Path, stem: str, referer: str = "") -> Path:
    """Download one image with watermark-free XHS upgrades + universal JPG/PNG normalization."""
    is_xhs = "xhscdn.com" in (url or "").lower() or "xiaohongshu.com" in (url or "").lower()
    candidates = _build_xhs_image_candidates(url) if is_xhs else [url]
    ref = "https://www.xiaohongshu.com/" if is_xhs else referer
    last_err = None
    for cand in candidates:
        try:
            raw = _fetch_raw_bytes(cand, referer=ref)
            return _save_normalized_image_bytes(raw, dest_dir, stem)
        except Exception as e:
            last_err = e
            continue
    raise ValueError(f"图片下载失败: {last_err}")


def _download_image_batch(
    img_urls: list,
    out_root: Path,
    final_title: str,
    referer: str = "",
    task_id: Optional[str] = None,
    is_xhs: bool = False,
) -> Dict[str, Any]:
    deduped = []
    seen_k = set()
    for u in img_urls:
        k = _xhs_image_dedupe_key(u) if is_xhs else str(u).strip()
        if k and k not in seen_k:
            seen_k.add(k)
            deduped.append(u)

    total = len(deduped)
    if total == 0:
        raise ValueError("未找到可下载的图片链接。")

    target_dir = _unique_dir(out_root, f"{final_title}_{total}图") if total > 1 else out_root
    saved_paths = []
    total_bytes = 0
    last_err = None
    for i, img_url in enumerate(deduped, 1):
        pct = min(95, 15 + int((i - 1) / max(1, total) * 80))
        set_download_progress(task_id, pct, f"正在下载无水印原图 ({i}/{total})...")
        stem = f"图_{i:02d}" if total > 1 else final_title
        try:
            p = _download_single_image_clean(
                img_url,
                target_dir,
                stem,
                referer="https://www.xiaohongshu.com/" if is_xhs else referer,
            )
            saved_paths.append(p)
            total_bytes += p.stat().st_size
        except Exception as img_err:
            last_err = img_err
            logger.warning(f"Image {i}/{total} failed ({img_err})")

    if saved_paths:
        set_download_progress(task_id, 100, f"已下载 {len(saved_paths)} 张无水印原图！", total_bytes, total_bytes)
        display_name = f"{final_title} ({len(saved_paths)}图)" if len(saved_paths) > 1 else saved_paths[0].name
        return {
            "media_kind": "images",
            "item_count": len(saved_paths),
            "filename": display_name,
            "saved_path": str(target_dir if len(saved_paths) > 1 else saved_paths[0]),
            "downloads_dir": str(out_root),
            "file_size": total_bytes,
        }
    # Clean up empty created subfolder on total failure
    if total > 1 and target_dir != out_root:
        shutil.rmtree(target_dir, ignore_errors=True)
    raise ValueError(f"图片下载失败（{last_err or '链接可能已过期，请刷新网页后重试'}）。")


def download_only_from_browser(
    page_url: str,
    media_url: str = "",
    image_urls: Optional[list] = None,
    title: str = "",
    referer: str = "",
    task_id: Optional[str] = None,
    fallback_downloads_dir: Optional[Path] = None,
    social_metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Download-only mode triggered from browser extension (does NOT enter SceneGIF splitting queue).
    Saves watermark-free original video (.mp4) or full HD watermark-free image set (.jpg/.png)
    directly to ~/Downloads/SceneGIF下载/ and embeds social metrics right inside the MP4 / folder.
    """
    res = _download_only_from_browser_core(
        page_url=page_url,
        media_url=media_url,
        image_urls=image_urls,
        title=title,
        referer=referer,
        task_id=task_id,
        fallback_downloads_dir=fallback_downloads_dir,
    )
    return _embed_result_metrics(res, social_metrics=social_metrics, page_url=page_url)


def _download_only_from_browser_core(
    page_url: str,
    media_url: str = "",
    image_urls: Optional[list] = None,
    title: str = "",
    referer: str = "",
    task_id: Optional[str] = None,
    fallback_downloads_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Download-only mode triggered from browser extension (does NOT enter SceneGIF splitting queue).
    Saves watermark-free original video (.mp4) or full HD watermark-free image set (.jpg/.png)
    directly to ~/Downloads/SceneGIF下载/.
    """
    out_root = get_standalone_downloads_dir(fallback_downloads_dir)
    clean_page = (page_url or "").strip()
    clean_media = (media_url or "").strip()
    clean_title = _safe_download_name(re.sub(r"\s*[-|]\s*TikTok.*$", "", (title or "").replace("- 抖音", "").replace("- 小红书", ""), flags=re.I).strip(), max_len=40, default="")
    supplied_images = [
        str(u).strip()
        for u in (image_urls or [])
        if isinstance(u, str) and str(u).strip().startswith(("http://", "https://", "//"))
    ]

    is_xhs = any(
        k in (clean_page + " " + clean_media + " " + " ".join(supplied_images[:2])).lower()
        for k in ("xiaohongshu.com", "xhslink.com", "xhslink.cn", "xhscdn.com")
    )

    # 1. PRIORITY: Browser-verified image set (captured inside user's logged-in browser tab!)
    # Never let unauthenticated SSR overwrite or hijack a verified photo carousel.
    if supplied_images and not clean_media:
        final_title = clean_title or ("小红书图文" if is_xhs else "网页图片")
        return _download_image_batch(
            supplied_images,
            out_root=out_root,
            final_title=final_title,
            referer=referer or clean_page,
            task_id=task_id,
            is_xhs=is_xhs,
        )

    # 2. Xiaohongshu SSR fallback path (when clicked without in-tab extraction)
    if is_xhs and clean_page:
        set_download_progress(task_id, 12, "正在解析小红书无水印原片/原图...")
        video_cands, ssr_images, xhs_title = _extract_xhs_media_package(clean_page)
        final_title = clean_title or _safe_download_name((xhs_title or "").replace("- 小红书", "").strip(), max_len=40, default="小红书素材")

        # 2a. Video note -> download watermark-free originVideoKey MP4
        if video_cands:
            dest_path = _unique_path(out_root, final_title, ".mp4")
            for idx, cand in enumerate(video_cands):
                try:
                    is_wm_free = not _is_xhs_watermarked_stream(cand)
                    if idx == 0 and is_wm_free:
                        set_download_progress(task_id, 25, "已锁定无水印原片，正在下载...")
                    size = _download_stream_to_file(cand, dest_path, referer="https://www.xiaohongshu.com/", task_id=task_id)
                    if size >= 10000 and not _looks_like_html_file(dest_path):
                        set_download_progress(task_id, 100, "无水印视频下载完成！", size, size)
                        return {
                            "media_kind": "video",
                            "item_count": 1,
                            "filename": dest_path.name,
                            "saved_path": str(dest_path),
                            "downloads_dir": str(out_root),
                            "file_size": size,
                        }
                    dest_path.unlink(missing_ok=True)
                except Exception as e:
                    logger.warning(f"XHS download-only video candidate failed: {e}")
                    dest_path.unlink(missing_ok=True)

        # 2b. Photo / Carousel note
        if ssr_images:
            return _download_image_batch(
                ssr_images,
                out_root=out_root,
                final_title=final_title,
                referer="https://www.xiaohongshu.com/",
                task_id=task_id,
                is_xhs=True,
            )

    # 3. Direct video URL or general platform video (Douyin / Bilibili / XHS stream / MP4)
    if clean_media.lower().startswith(("http://", "https://")) and not clean_media.lower().startswith("blob:"):
        final_title = clean_title or "下载视频"
        dest_path = _unique_path(out_root, final_title, ".mp4")
        media_cands = [clean_media]
        if "xhscdn.com/" in clean_media.lower() and "/stream/" not in clean_media.lower():
            m_key = re.search(r"xhscdn\.com/(.+)$", clean_media)
            if m_key:
                for u in _build_xhs_origin_urls(m_key.group(1)):
                    if u not in media_cands:
                        media_cands.append(u)
        for cand in media_cands:
            try:
                size = _download_stream_to_file(cand, dest_path, referer=referer or clean_page, task_id=task_id)
                if size >= 10000 and not _looks_like_html_file(dest_path):
                    set_download_progress(task_id, 100, "下载完成！", size, size)
                    return {
                        "media_kind": "video",
                        "item_count": 1,
                        "filename": dest_path.name,
                        "saved_path": str(dest_path),
                        "downloads_dir": str(out_root),
                        "file_size": size,
                    }
                dest_path.unlink(missing_ok=True)
            except Exception as e:
                logger.warning(f"Download-only direct media failed ({e}), trying fallback...")
                dest_path.unlink(missing_ok=True)

    # 4. General platform URL fallback via isolated temporary dir -> move into ~/Downloads/SceneGIF下载/
    if clean_page:
        tmp_dir = out_root / f".tmp_{uuid.uuid4().hex[:8]}"
        tmp_uploads = tmp_dir / "uploads"
        tmp_uploads.mkdir(parents=True, exist_ok=True)
        try:
            res = download_video_from_url(clean_page, tmp_uploads, task_id=task_id)
            src = Path(res.get("save_path") or "")
            if src.exists():
                stem = clean_title or Path(res.get("filename") or "下载视频.mp4").stem
                dest_path = _unique_path(out_root, stem, src.suffix or ".mp4")
                shutil.move(str(src), str(dest_path))
                size = dest_path.stat().st_size
                return {
                    "media_kind": "video",
                    "item_count": 1,
                    "filename": dest_path.name,
                    "saved_path": str(dest_path),
                    "downloads_dir": str(out_root),
                    "file_size": size,
                }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    raise ValueError("未能解析出可下载的视频或图片，请点开详情页或刷新后重试。")

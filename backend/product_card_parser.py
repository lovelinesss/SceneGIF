"""
Douyin / E-commerce Product Card Parser & Local Detail-Image OCR
================================================================
Pure read-only MCP helper (`fetch_douyin_product_card`) for extracting publicly
accessible title, price, specs, visible text, and detail-poster OCR text from a
Douyin product link or share copy (never bypasses login/CAPTCHA).
"""

import html
import json
import logging
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .url_downloader import extract_url_from_text

logger = logging.getLogger(__name__)


def _resolve_data_dir() -> Path:
    env_data = os.environ.get("SCENEGIF_DATA_DIR")
    if env_data:
        return Path(env_data)
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        return Path(env_root) / "data"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "data"
    return Path(__file__).resolve().parent.parent / "data"


DATA_DIR = _resolve_data_dir()

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE
if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
    _SSL_CTX.options |= ssl.OP_IGNORE_UNEXPECTED_EOF

_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
_DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _decode_json_string_literal(raw_str: str) -> str:
    """Safely unescape a JSON string literal while preserving native UTF-8 Chinese characters."""
    try:
        return str(json.loads(f'"{raw_str}"'))
    except Exception:
        return html.unescape(raw_str)


def _ocr_single_np_image(engine: Any, img_bgr: Any) -> List[str]:
    """Run local RapidOCR on one BGR numpy image and return cleaned text lines."""
    lines: List[str] = []
    try:
        res = engine(img_bgr)
        if isinstance(res, tuple):
            rows = res[0]
            if rows:
                for row in rows:
                    if isinstance(row, (list, tuple)) and len(row) >= 2:
                        txt = str(row[1] or "").strip()
                        score = float(row[2]) if len(row) >= 3 and row[2] is not None else 1.0
                        if txt and score >= 0.48:
                            lines.append(txt)
        elif hasattr(res, "txts") and res.txts:
            scores = getattr(res, "scores", None) or []
            for i, t in enumerate(res.txts):
                txt = str(t or "").strip()
                sc = float(scores[i]) if i < len(scores) and scores[i] is not None else 1.0
                if txt and sc >= 0.48:
                    lines.append(txt)
    except Exception as e:
        logger.debug(f"Product card OCR slice failed: {e}")
    return lines


def ocr_image_bytes(img_bytes: bytes) -> str:
    """Decode image bytes and extract text using SceneGIF's local OCR engine (handles tall posters)."""
    if not img_bytes or len(img_bytes) < 2048:
        return ""
    try:
        import cv2
        import numpy as np
        from .subtitle_ocr import get_ocr_engine

        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return ""
        h, w = img.shape[:2]
        if w < 180 or h < 120:
            return ""

        if w > 1100:
            scale = 1100.0 / w
            img = cv2.resize(img, (1100, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
            h, w = img.shape[:2]

        engine = get_ocr_engine()
        if engine is None:
            return ""

        all_lines: List[str] = []
        if h > 1900:
            y = 0
            slice_h = 1500
            step = 1380
            slices_done = 0
            while y < h and slices_done < 8:
                crop = img[y : min(h, y + slice_h), :]
                all_lines.extend(_ocr_single_np_image(engine, crop))
                if y + slice_h >= h:
                    break
                y += step
                slices_done += 1
        else:
            all_lines.extend(_ocr_single_np_image(engine, img))

        deduped: List[str] = []
        seen = set()
        for ln in all_lines:
            clean = re.sub(r"\s+", " ", ln).strip()
            if len(clean) < 2:
                continue
            key = clean.lower()
            if key in seen:
                continue
            seen.add(key)
            deduped.append(clean)
        return " | ".join(deduped)
    except Exception as e:
        logger.warning(f"ocr_image_bytes failed: {e}")
        return ""


def _download_image_bytes(url: str, referer: str = "", timeout: int = 8) -> Optional[bytes]:
    u = str(url or "").strip()
    if u.startswith("//"):
        u = "https:" + u
    if not u.startswith(("http://", "https://")):
        return None
    headers = {"User-Agent": _DESKTOP_UA, "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"}
    if referer:
        headers["Referer"] = referer
    try:
        req = urllib.request.Request(u, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if ctype and not ("image" in ctype or "octet-stream" in ctype):
                return None
            data = resp.read(6 * 1024 * 1024)
            return data if len(data) >= 4096 else None
    except Exception:
        return None


def _run_ocr_on_image_urls(image_urls: List[str], referer: str = "", max_images: int = 6) -> Tuple[str, int]:
    clean_urls: List[str] = []
    seen = set()
    for raw_u in (image_urls or []):
        u = str(raw_u or "").strip()
        if u.startswith("//"):
            u = "https:" + u
        if not u.startswith(("http://", "https://")):
            continue
        low = u.lower()
        if any(skip in low for skip in (".svg", ".gif", "avatar", "favicon", "logo_icon", "emoji")):
            continue
        if u in seen:
            continue
        seen.add(u)
        clean_urls.append(u)

    ocr_chunks: List[str] = []
    used = 0
    total_chars = 0
    for u in clean_urls[: max(1, min(8, int(max_images or 5)))]:
        b = _download_image_bytes(u, referer=referer)
        if not b:
            continue
        txt = ocr_image_bytes(b)
        if txt:
            used += 1
            ocr_chunks.append(f"【图{used}】{txt}")
            total_chars += len(txt)
            if total_chars >= 3800:
                break
    return "\n".join(ocr_chunks), used


def _strip_html_to_text(raw_html: str) -> str:
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw_html, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", "\n", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 2]
    return "\n".join(lines)


def _extract_meta_and_json_fields(raw_html: str) -> Dict[str, Any]:
    title = ""
    desc = ""
    prices: List[str] = []
    img_urls: List[str] = []

    m_og = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', raw_html, re.I)
    if m_og:
        title = html.unescape(m_og.group(1)).strip()
    if not title:
        m_t = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.S | re.I)
        if m_t:
            title = html.unescape(re.sub(r"\s+", " ", m_t.group(1))).strip()

    m_desc = re.search(r'<meta[^>]+(?:name|property)=["\'](?:og:description|description)["\'][^>]+content=["\']([^"\']+)["\']', raw_html, re.I)
    if m_desc:
        desc = html.unescape(m_desc.group(1)).strip()

    for pat in (
        r'"(?:product_name|productTitle|goods_name|goodsTitle|title)"\s*:\s*"((?:\\.|[^"\\]){4,160})"',
        r'"name"\s*:\s*"((?:\\.|[^"\\]){6,160})"',
    ):
        for m in re.finditer(pat, raw_html):
            cand = html.unescape(_decode_json_string_literal(m.group(1))).strip()
            if cand and not any(bad in cand for bad in ("登录", "验证", "抖音商城", "精选联盟")):
                if not title or len(cand) > len(title):
                    title = cand
                break

    for pat in (
        r'"(?:discount_price|min_price|sale_price|price|coupon_price)"\s*:\s*["]?(\d+(?:\.\d{1,2})?)["]?',
        r"(?:¥|￥)\s*(\d+(?:\.\d{1,2})?)",
    ):
        for m in re.finditer(pat, raw_html):
            val = m.group(1)
            if val and val not in prices:
                prices.append(val)
            if len(prices) >= 4:
                break

    for m in re.finditer(r'https?:\\?/\\?/[A-Za-z0-9\-._]+(?:ecombdimg|byteimg|douyinpic)\.com\\?/[^"\'\\\s<>]+', raw_html):
        u = m.group(0).replace("\\/", "/").replace("\\u002F", "/")
        if u not in img_urls:
            img_urls.append(u)
        if len(img_urls) >= 12:
            break

    visible_text = _strip_html_to_text(raw_html)
    return {
        "title": title,
        "desc": desc,
        "prices": prices,
        "img_urls": img_urls,
        "visible_text": visible_text[:3500],
    }


def _looks_blocked_or_login_wall(final_url: str, raw_html: str, extracted: Dict[str, Any]) -> bool:
    low_url = (final_url or "").lower()
    low_html = (raw_html or "").lower()
    title = (extracted.get("title") or "").strip()
    vis = (extracted.get("visible_text") or "").strip()

    if any(k in low_url for k in ("/login", "passport.", "verify", "captcha")):
        return True
    if any(k in low_html for k in ("验证码", "滑块", "captcha", "verify_center", "ttwid_verify", "请先登录")):
        if len(vis) < 180 and not extracted.get("img_urls"):
            return True
    generic_titles = {"抖音商城", "抖音", "精选联盟", "抖店", "商品详情", "验证", "安全验证", ""}
    if title in generic_titles and len(vis) < 120 and not extracted.get("img_urls"):
        return True
    return False


def fetch_douyin_product_card(
    url_or_text: str,
    run_ocr: bool = True,
    max_images: int = 5,
) -> Dict[str, Any]:
    """
    Pure read-only parser for a Douyin product card URL or share copy (never bypasses login/CAPTCHA).
    Extracts publicly available title, price, visible text, and runs local OCR on accessible detail posters.
    """
    raw_input = str(url_or_text or "").strip()
    if not raw_input:
        raise ValueError("请提供抖音商品卡链接或商品分享口令")

    url = extract_url_from_text(raw_input)
    share_copy_clean = re.sub(r"https?://\S+", "", raw_input).strip()

    if not url:
        return {
            "ok": True,
            "blocked_by_login": False,
            "network_error": False,
            "source_url": "",
            "final_url": "",
            "share_text": share_copy_clean,
            "title": share_copy_clean[:80],
            "price_text": "",
            "ocr_image_count": 0,
            "combined_material_text": share_copy_clean,
            "guidance": "未检测到链接，已保留原文文本，可直接提炼产品档案并调用 save_product_profile。",
        }

    final_url = url
    raw_html = ""
    fetch_error = ""
    for ua in (_MOBILE_UA, _DESKTOP_UA):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": ua,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                },
            )
            with urllib.request.urlopen(req, timeout=10, context=_SSL_CTX) as resp:
                final_url = resp.geturl() or url
                raw_bytes = resp.read(2 * 1024 * 1024)
                raw_html = raw_bytes.decode("utf-8", errors="ignore")
            if raw_html:
                break
        except urllib.error.HTTPError as he:
            final_url = he.geturl() or final_url
            fetch_error = f"HTTP {he.code}"
        except Exception as e:
            fetch_error = str(e)

    if not raw_html:
        return {
            "ok": False,
            "blocked_by_login": False,
            "network_error": True,
            "source_url": url,
            "final_url": final_url,
            "fetch_error": fetch_error or "空响应",
            "share_text": share_copy_clean,
            "guidance": (
                f"网络请求未能拉取商品页（{fetch_error or '空响应'}）。"
                "可稍后重试，或直接把商品详情截图/卖点文字发给我，我立即调用 save_product_profile 写入软件。"
            ),
        }

    extracted = _extract_meta_and_json_fields(raw_html)
    if _looks_blocked_or_login_wall(final_url, raw_html, extracted):
        return {
            "ok": False,
            "blocked_by_login": True,
            "network_error": False,
            "source_url": url,
            "final_url": final_url,
            "fetch_error": fetch_error,
            "share_text": share_copy_clean,
            "guidance": (
                "该抖音商品卡受登录态或风控校验保护，后台无法直接完整抓取（不绕过验证）。"
                "请直接把该商品详情页的截图或卖点文字发给我，我立即提炼产品名、细分品类、核心卖点、价格机制和禁用词，并调用 save_product_profile 写入软件。"
            ),
        }

    ocr_text = ""
    ocr_count = 0
    if run_ocr and extracted.get("img_urls"):
        ocr_text, ocr_count = _run_ocr_on_image_urls(
            extracted["img_urls"],
            referer=final_url,
            max_images=max_images,
        )

    title = extracted.get("title") or share_copy_clean[:80] or "未命名商品"
    price_text = " / ".join(extracted.get("prices") or [])
    parts = [f"商品标题：{title}"]
    if share_copy_clean and share_copy_clean not in title:
        parts.append(f"分享口令信息：{share_copy_clean}")
    if price_text:
        parts.append(f"提取价格线索：{price_text}")
    if extracted.get("desc"):
        parts.append(f"页面摘要：{extracted['desc']}")
    if extracted.get("visible_text"):
        parts.append(f"页面可见文字：\n{extracted['visible_text'][:2200]}")
    if ocr_text:
        parts.append(f"详情图 OCR 提取卖点（共识别 {ocr_count} 张图）：\n{ocr_text}")

    combined = "\n\n".join(parts)[:7000]
    return {
        "ok": True,
        "blocked_by_login": False,
        "network_error": False,
        "source_url": url,
        "final_url": final_url,
        "title": title,
        "price_text": price_text,
        "ocr_image_count": ocr_count,
        "combined_material_text": combined,
        "guidance": (
            "已提取商品卡信息与详情图 OCR 卖点。请据此提炼结构化字段（name、category 如 '护肤-精华油'/'彩妆-底妆'、"
            "aliases、audience、points、price、forbidden），并立即调用 save_product_profile 写入产品档案。"
        ),
    }

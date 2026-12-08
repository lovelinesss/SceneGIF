"""
SceneGIF Full-Text Viral Script Rewriter (v2).

Clean, whole-script rewriting (no fragmented shot-by-shot JSON chopping):
1. Accepts full original script + rich Product Profile (name, audience, selling_points, price_promo, forbidden_words).
2. Calls free/custom OpenAI-compatible chat API (Zhipu glm-4-flash, SiliconFlow Qwen2.5-7B, DeepSeek, Ollama, or custom relay).
3. Returns natural, cohesive spoken copy matching original pacing & word count, plus automatic forbidden-word check.
4. Supports clean side-by-side TXT / Excel export.
"""
import json
import re
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_FREE_RELAY_URL = "https://scenegif-ai.tcylike.workers.dev/v1"

PROVIDER_PRESETS: Dict[str, Dict[str, str]] = {
    "builtin_free": {
        "label": "SceneGIF 内置免费通道",
        "base_url": DEFAULT_FREE_RELAY_URL,
        "model": "glm-4-flash",
    },
    "zhipu": {
        "label": "智谱 BigModel（免费）",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
    },
    "siliconflow": {
        "label": "硅基流动（免费）",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-7B-Instruct",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "ollama": {
        "label": "本地 Ollama（离线免费）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:3b",
    },
}


def _parse_forbidden_words(raw: str) -> List[str]:
    if not raw:
        return []
    parts = re.split(r"[,，、;；\n\s]+", str(raw).strip())
    return [p.strip() for p in parts if p.strip()]


def _build_full_text_prompts(
    original_text: str,
    product: Dict[str, Any],
    style: str = "light",
) -> tuple[str, str]:
    style = (style or "light").strip().lower()
    orig_len = len(re.sub(r"\s+", "", original_text or ""))

    name = str(product.get("name") or "").strip()
    audience = str(product.get("audience") or "").strip()
    points = str(product.get("points") or "").strip()
    price = str(product.get("price") or "").strip()
    forbidden = str(product.get("forbidden") or "").strip()

    if style == "en_tiktok":
        sys_prompt = (
            "You are a top TikTok UGC scriptwriter. Rewrite the provided viral script into natural, "
            "high-converting spoken English for the user's new product.\n"
            "Rules:\n"
            "1. Keep the exact hook structure, emotional pacing, and spoken flow of the original script.\n"
            "2. NEVER mention the original competitor brand or copy competitor proprietary ingredients.\n"
            "3. Strictly obey any forbidden words listed by the user.\n"
            "4. Output ONLY the clean spoken script with natural line breaks (one sentence/beat per line). "
            "No markdown, no titles, no explanations, no quotes."
        )
    elif style == "creative":
        sys_prompt = (
            "你是年消耗千万级的短视频爆款编导。请保留原爆款文案的「前3秒钩子逻辑、情绪转折节奏与转化结构」，"
            "结合用户提供的产品档案，深度仿写出一篇真人一口气念下来极度顺口、有网感的新口播文案。\n"
            "必须严格遵守：\n"
            "1. 全篇总字数与原稿接近（控制在原稿字数的 ±15% 以内，方便卡同节奏拍摄）。\n"
            "2. 严禁出现原爆款里的竞品品牌名，也绝不能把竞品的自研专利成分安到新产品头上。\n"
            "3. 全篇新产品名自然出现 2–3 次即可，严禁每句重复堆砌品牌名。\n"
            "4. 严格避开用户填写的所有禁用词/违禁词。\n"
            "5. 只输出最终可直接给主播照念的纯口播文案（按自然语气温柔换行，一句一行），不要任何标题、序号、说明、Markdown 或引号。"
        )
    else:
        sys_prompt = (
            "你是资深短视频口播编导。请把原爆款文案做「轻改仿写」：最大程度保留原稿的口语语气、经典句式、停顿节奏和总字数（±10% 内），"
            "把里面的原品牌、原产品、原卖点和竞品专属成分，自然无缝地替换为用户的产品档案内容。\n"
            "必须严格遵守：\n"
            "1. 像真人说话一样自然连贯，全篇新产品名自然出现 2–3 次即可，绝对不要开头连续几句狂念品牌名。\n"
            "2. 遇到原稿里的竞品专属成分/专利名（如某品牌自研某某成分），严禁只换品牌名照抄原成分，必须换成用户产品档案里的卖点/成分或安全的通用表达。\n"
            "3. 顺手修正原稿里明显的语音识别错别字和奇怪断句。\n"
            "4. 严格避开用户填写的所有禁用词。\n"
            "5. 只输出改写后的纯口播文案（按自然停顿一句一行，方便照着提词器念），不要任何标题、解释、序号、JSON 或 Markdown。"
        )

    profile_lines = [f"- 产品名称：{name}"]
    if audience:
        profile_lines.append(f"- 目标人群/痛点：{audience}")
    if points:
        profile_lines.append(f"- 核心卖点/成分：{points}")
    if price:
        profile_lines.append(f"- 价格/活动机制：{price}")
    if forbidden:
        profile_lines.append(f"- 禁用词/绝对不能出现：{forbidden}")

    user_prompt = (
        "【我的产品档案】\n"
        + "\n".join(profile_lines)
        + f"\n\n【原爆款口播文案（约 {orig_len} 字）】\n"
        + original_text.strip()
        + "\n\n请直接输出改写后的完整口播文案："
    )
    return sys_prompt, user_prompt


def _clean_llm_output(raw_text: str) -> str:
    text = (raw_text or "").strip()
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.I).strip()
    fence = re.search(r"```(?:\w+)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    # Strip accidental leading label like "改写后的文案："
    text = re.sub(r"^(?:改写后的(?:完整)?口播文案|新口播文案|仿写文案|输出如下)\s*[:：]\s*", "", text).strip()
    return text


def rewrite_full_script(
    original_text: str,
    product: Dict[str, Any],
    style: str = "light",
    base_url: str = "",
    api_key: str = "",
    model: str = "",
    timeout: int = 45,
) -> Dict[str, Any]:
    original_text = (original_text or "").strip()
    product = product or {}
    product_name = str(product.get("name") or "").strip()

    if not original_text:
        raise ValueError("左侧原爆款文案不能为空。")
    if not product_name:
        raise ValueError("请先填写产品名称（或从上方产品档案中选择一个产品）。")

    clean_base = (base_url or DEFAULT_FREE_RELAY_URL).strip().rstrip("/")
    clean_model = (model or "glm-4-flash").strip()
    clean_key = (api_key or "").strip()
    if not clean_base or not clean_model:
        raise ValueError("请先配置模型接口地址与模型名称。")
    is_no_key_allowed = any(
        h in clean_base.lower()
        for h in ("127.0.0.1", "localhost", "scenegif-ai.tcylike.workers.dev")
    )
    if not clean_key and not is_no_key_allowed:
        raise ValueError("请先在「模型接口设置」中填入 API Key。")

    endpoint = clean_base if clean_base.endswith("/chat/completions") else f"{clean_base}/chat/completions"
    sys_prompt, user_prompt = _build_full_text_prompts(original_text, product, style=style)

    body = {
        "model": clean_model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.55 if style == "light" else 0.78,
    }
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "SceneGIF/1.0",
    }
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    ssl_ctx = ssl.create_default_context()
    try:
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
                raw_resp = resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                unverified = ssl._create_unverified_context()
                with urllib.request.urlopen(req, timeout=timeout, context=unverified) as resp:
                    raw_resp = resp.read().decode("utf-8", errors="replace")
            else:
                raise
    except urllib.error.HTTPError as he:
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="replace")[:260]
        except Exception:
            pass
        if he.code in (401, 403):
            raise ValueError(f"API Key 无效或未开通权限（HTTP {he.code}）。")
        if he.code == 429:
            raise ValueError("接口触发限流（HTTP 429），请稍等几秒再试。")
        raise ValueError(f"模型接口请求失败（HTTP {he.code}）：{err_body or he.reason}")
    except Exception as e:
        raise ValueError(f"无法连接模型接口：{e}")

    resp_json = json.loads(raw_resp)
    content = ""
    choices = resp_json.get("choices") or []
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        content = str(msg.get("content") or "")
    rewritten = _clean_llm_output(content)
    if not rewritten:
        raise ValueError("模型未返回有效文案，请重试。")

    forbidden_list = _parse_forbidden_words(product.get("forbidden") or "")
    hit_forbidden = [w for w in forbidden_list if w and w.lower() in rewritten.lower()]

    return {
        "ok": True,
        "model": clean_model,
        "product_name": product_name,
        "rewritten_text": rewritten,
        "hit_forbidden": hit_forbidden,
    }


def export_rewrite_comparison_excel(
    video_name: str,
    product: Dict[str, Any],
    original_text: str,
    rewritten_text: str,
    out_dir: Path,
) -> Path:
    import xlsxwriter

    out_dir.mkdir(parents=True, exist_ok=True)
    prod_name = str((product or {}).get("name") or "新产品").strip()
    safe_prod = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", prod_name).strip(" .")[:28] or "新产品"
    safe_vid = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", Path(video_name or "爆款").stem).strip(" .")[:20] or "爆款"
    base_name = f"爆款仿写_{safe_prod}_{safe_vid}"
    out_path = out_dir / f"{base_name}.xlsx"
    counter = 2
    while out_path.exists() and counter < 100:
        out_path = out_dir / f"{base_name}_{counter}.xlsx"
        counter += 1

    wb = xlsxwriter.Workbook(str(out_path))
    ws = wb.add_worksheet("爆款文案仿写对照")

    title_fmt = wb.add_format({
        "bold": True, "font_size": 13, "font_color": "#0F172A",
        "bg_color": "#EFF6FF", "valign": "vcenter", "border": 1, "border_color": "#CBD5E1",
    })
    meta_fmt = wb.add_format({
        "font_size": 10, "font_color": "#334155", "bg_color": "#F8FAFC",
        "valign": "vcenter", "text_wrap": True, "border": 1, "border_color": "#E2E8F0",
    })
    hdr_fmt = wb.add_format({
        "bold": True, "font_size": 11, "font_color": "#FFFFFF",
        "bg_color": "#1E293B", "align": "center", "valign": "vcenter",
        "border": 1, "border_color": "#334155",
    })
    orig_fmt = wb.add_format({
        "font_size": 10.5, "font_color": "#475569", "text_wrap": True, "valign": "top",
        "border": 1, "border_color": "#E2E8F0",
    })
    new_fmt = wb.add_format({
        "font_size": 11, "font_color": "#0F172A", "bg_color": "#F0FDF4",
        "text_wrap": True, "valign": "top", "border": 1, "border_color": "#BBF7D0",
    })

    ws.set_column(0, 0, 48)
    ws.set_column(1, 1, 52)

    ws.set_row(0, 28)
    ws.merge_range(0, 0, 0, 1, f"SceneGIF 爆款文案仿写对照表 — {prod_name}", title_fmt)

    meta_parts = [f"参考视频：{video_name or '未命名'}"]
    if product.get("audience"):
        meta_parts.append(f"目标人群：{product['audience']}")
    if product.get("points"):
        meta_parts.append(f"核心卖点：{product['points']}")
    if product.get("price"):
        meta_parts.append(f"价格机制：{product['price']}")
    ws.set_row(1, 36)
    ws.merge_range(1, 0, 1, 1, "   |   ".join(meta_parts), meta_fmt)

    ws.set_row(2, 26)
    ws.write(2, 0, "原爆款口播文案", hdr_fmt)
    ws.write(2, 1, f"仿写新口播文案（{prod_name}）", hdr_fmt)

    max_lines = max(original_text.count("\n") + 1, rewritten_text.count("\n") + 1, 12)
    ws.set_row(3, min(420, max(160, max_lines * 20)))
    ws.write(3, 0, original_text, orig_fmt)
    ws.write(3, 1, rewritten_text, new_fmt)

    wb.close()
    return out_path

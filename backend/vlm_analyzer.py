"""
SceneGIF Free VLM Storyboard Tagger & Viral Script Analyzer.

Uses a single numbered storyboard contact sheet (~35 KB JPEG) + spoken script
in ONE OpenAI-compatible Vision API call (e.g. Zhipu free `glm-4v-flash` or
SiliconFlow `Qwen/Qwen2.5-VL-7B-Instruct`).
Strictly focuses on marketing structure & narrative function tags (NO unreliable shot-size guessing).
"""
import base64
import json
import math
import re
import ssl
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional

SHOT_SIZE_BAN = {
    "特写", "大特写", "近景", "中景", "中近景", "中远景", "远景", "全景", "大远景",
    "俯拍", "仰拍", "平拍", "跟拍", "推镜", "拉镜", "摇镜", "移镜", "空镜",
}


DEFAULT_FREE_RELAY_URL = "https://scenegif-ai.tcylike.workers.dev/v1"

def resolve_vision_model(base_url: str, text_model: str = "", explicit_vision_model: str = "") -> str:
    if explicit_vision_model and explicit_vision_model.strip():
        return explicit_vision_model.strip()
    b = (base_url or "").lower()
    m = (text_model or "").lower()
    if "bigmodel.cn" in b or "scenegif-ai.tcylike.workers.dev" in b or "glm-" in m:
        return "glm-4v-flash"
    if "siliconflow.cn" in b:
        return "Qwen/Qwen2.5-VL-7B-Instruct"
    if "127.0.0.1" in b or "localhost" in b:
        return text_model.strip() or "qwen2.5vl:3b"
    return text_model.strip() or "glm-4v-flash"


def build_storyboard_grid_b64(job_id: str, scenes: List[Dict[str, Any]], outputs_root: Path) -> str:
    """Pack all scene keyframes into one compact numbered JPEG contact sheet (~35 KB)."""
    from PIL import Image, ImageDraw

    frames = []
    job_out_dir = outputs_root / job_id
    for pos, s in enumerate(scenes):
        idx = int(s.get("index") or (pos + 1))
        gif_rel = str(s.get("gif_path") or s.get("gif_url") or "")
        cands = [
            job_out_dir / f"scene_{idx:03d}.gif",
            job_out_dir / f"scene_{idx}.gif",
        ]
        if gif_rel:
            cands.append(job_out_dir / Path(gif_rel).name)
        im_rgb = None
        for cp in cands:
            if cp.is_file():
                try:
                    im = Image.open(cp)
                    im.seek(0)
                    im_rgb = im.convert("RGB")
                    break
                except Exception:
                    pass
        if im_rgb is None:
            im_rgb = Image.new("RGB", (160, 240), (28, 28, 34))
        frames.append((idx, im_rgb))

    n = len(frames)
    cols = min(6, max(2, math.ceil(math.sqrt(n * 1.4))))
    rows = max(1, math.ceil(n / cols))
    cell_w, cell_h = 176, 248
    grid = Image.new("RGB", (cols * cell_w, rows * cell_h), (18, 18, 22))
    draw = ImageDraw.Draw(grid)

    for i, (idx, im) in enumerate(frames):
        r, c = divmod(i, cols)
        x0, y0 = c * cell_w, r * cell_h
        thumb = im.copy()
        thumb.thumbnail((cell_w - 4, cell_h - 4))
        ox = x0 + (cell_w - thumb.width) // 2
        oy = y0 + (cell_h - thumb.height) // 2
        grid.paste(thumb, (ox, oy))
        draw.rectangle([x0 + 4, y0 + 4, x0 + 44, y0 + 26], fill=(220, 38, 38))
        draw.text((x0 + 10, y0 + 8), f"#{idx}", fill=(255, 255, 255))

    buf = BytesIO()
    grid.save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _call_vision_chat(
    base_url: str,
    api_key: str,
    model: str,
    image_b64: str,
    prompt_text: str,
    temperature: float = 0.3,
    timeout: int = 45,
) -> str:
    clean_base = (base_url or "").strip().rstrip("/")
    endpoint = clean_base if clean_base.endswith("/chat/completions") else f"{clean_base}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                    {"type": "text", "text": prompt_text},
                ],
            }
        ],
        "temperature": temperature,
    }
    headers = {"Content-Type": "application/json", "User-Agent": "SceneGIF/1.0"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    ctx = ssl.create_default_context()
    try:
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                with urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
            else:
                raise
    except urllib.error.HTTPError as he:
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="replace")[:240]
        except Exception:
            pass
        raise RuntimeError(f"视觉模型请求失败（HTTP {he.code}）：{err_body or he.reason}")

    data = json.loads(raw)
    choices = data.get("choices") or []
    if choices and isinstance(choices[0], dict):
        return str((choices[0].get("message") or {}).get("content") or "").strip()
    return ""


def _clean_tag(t: str) -> str:
    s = re.sub(r"[\s#\[\]【】]+", "", str(t or "")).strip()
    if not s or s in SHOT_SIZE_BAN:
        return ""
    if len(s) > 14:
        return ""
    return s


def vlm_tag_scenes(
    job_id: str,
    scenes: List[Dict[str, Any]],
    outputs_root: Path,
    base_url: str,
    api_key: str,
    text_model: str = "",
    vision_model: str = "",
) -> Dict[int, List[str]]:
    """Return {scene_index: [tag1, tag2]} using VLM grid analysis, strictly excluding shot-size labels."""
    if not scenes:
        return {}
    v_model = resolve_vision_model(base_url, text_model, vision_model)
    grid_b64 = build_storyboard_grid_b64(job_id, scenes, outputs_root)

    script_lines = "\n".join(
        f"#{int(s.get('index') or (i + 1))}: {(s.get('golden_quote') or s.get('text') or '（无口播）').strip()}"
        for i, s in enumerate(scenes)
    )
    prompt = (
        f"这是一条短视频全片 {len(scenes)} 个分镜的编号拼图（每格左上角红底白字为镜号 #1 到 #{len(scenes)}），配合下方对应口播台词。\n"
        "请作为资深短视频爆款编导，为每个镜头打上 2 个极简精准的「营销结构与内容功能」中文短标签：\n"
        "【字数要求】：每个标签必须严格控制在 2~5 个汉字（优先四字短语，如：黄金钩子、痛点共鸣、卖点强调、质感展示、成分背书、使用示范、效果对比、行动呼吁、金句收尾），绝不要写长句子！\n"
        "【硬性禁止】：绝对不要输出任何景别词或运镜词（禁止出现：特写、大特写、近景、中景、远景、全景、俯拍、仰拍、空镜等）！\n"
        '严格只输出纯 JSON 数组，不要 Markdown 代码块或任何解释，每项格式：{"index": 1, "tags": ["标签1", "标签2"]}\n\n'
        f"【各镜头口播台词】\n{script_lines}"
    )

    raw = _call_vision_chat(base_url, api_key, v_model, grid_b64, prompt, temperature=0.25)
    raw = re.sub(r"<think>[\s\S]*?</think>", "", raw, flags=re.I).strip()
    s_i, e_i = raw.find("["), raw.rfind("]")
    if s_i < 0 or e_i <= s_i:
        raise RuntimeError("视觉模型未返回标准 JSON 标签数组")
    arr = json.loads(raw[s_i : e_i + 1])

    result: Dict[int, List[str]] = {}
    for item in arr:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index"))
        except Exception:
            continue
        raw_tags = item.get("tags") or []
        if isinstance(raw_tags, str):
            raw_tags = re.split(r"[,，、]+", raw_tags)
        cleaned = []
        for t in raw_tags:
            ct = _clean_tag(t)
            if ct and ct not in cleaned:
                cleaned.append(ct)
        if cleaned:
            result[idx] = cleaned[:3]
    return result


def vlm_analyze_viral_script(
    job_id: str,
    scenes: List[Dict[str, Any]],
    video_name: str,
    outputs_root: Path,
    base_url: str,
    api_key: str,
    text_model: str = "",
    vision_model: str = "",
) -> Dict[str, Any]:
    """Generate a structured viral script breakdown report using VLM grid + full script."""
    if not scenes:
        raise ValueError("当前视频没有可分析的分镜数据。")
    v_model = resolve_vision_model(base_url, text_model, vision_model)
    grid_b64 = build_storyboard_grid_b64(job_id, scenes, outputs_root)

    script_lines = "\n".join(
        f"#{int(s.get('index') or (i + 1))}: {(s.get('golden_quote') or s.get('text') or '（无口播）').strip()}"
        for i, s in enumerate(scenes)
    )
    prompt = (
        f"你是年消耗千万级的短视频爆款拆解编导。请结合这张 {len(scenes)} 镜全片拼图与下方完整口播台词，输出一份直击本质的《爆款脚本拆解报告》。\n"
        "不要谈空泛的景别词（不要写特写/中景/远景），重点拆解「为什么能留住人、为什么能转化、换自己的产品怎么套用」。\n"
        "严格只输出一个纯 JSON 对象（不要 Markdown 代码块或任何多余文字），必须包含以下 5 个字段（值均为简洁清晰的中文字符串）：\n"
        "{\n"
        '  "formula": "用箭头串联整条片的爆款公式（如：人群点名钩子 → 痛点焦虑 → 质地反差 → 成分背书 → 价值观金句收尾）",\n'
        '  "hook_3s": "黄金前3秒留人拆解（为什么前几句能瞬间拦住目标人群）",\n'
        '  "structure": "全片情绪与转化节奏拆解（分阶段说明第几镜到第几镜分别在干什么）",\n'
        '  "selling_strategy": "核心说服力与信任背书手法（怎么打消顾虑、怎么拉高价值感）",\n'
        '  "reusable_template": "换自己产品时可直接套用的 4 步复刻公式"\n'
        "}\n\n"
        f"【视频名】{video_name}\n"
        f"【全片台词】\n{script_lines}"
    )

    raw = _call_vision_chat(base_url, api_key, v_model, grid_b64, prompt, temperature=0.35)
    raw = re.sub(r"<think>[\s\S]*?</think>", "", raw, flags=re.I).strip()
    s_i, e_i = raw.find("{"), raw.rfind("}")
    if s_i < 0 or e_i <= s_i:
        raise RuntimeError("脚本分析返回格式异常，请重试")
    report = json.loads(raw[s_i : e_i + 1])

    def _fmt_field(val: Any) -> str:
        if isinstance(val, dict):
            lines = []
            for i, v in enumerate(val.values(), 1):
                sv = str(v or "").strip()
                if sv:
                    lines.append(f"{i}. {sv}")
            return "\n".join(lines)
        if isinstance(val, list):
            lines = []
            for i, v in enumerate(val, 1):
                sv = str(v or "").strip()
                if sv:
                    lines.append(f"{i}. {sv}")
            return "\n".join(lines)
        return str(val or "").strip()

    return {
        "ok": True,
        "model": v_model,
        "report": {
            "formula": _fmt_field(report.get("formula")),
            "hook_3s": _fmt_field(report.get("hook_3s")),
            "structure": _fmt_field(report.get("structure")),
            "selling_strategy": _fmt_field(report.get("selling_strategy")),
            "reusable_template": _fmt_field(report.get("reusable_template")),
        },
    }

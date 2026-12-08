import os
import re
import sys
import json
import logging
import threading
from pathlib import Path
from typing import List, Dict, Optional, Any, Tuple
import numpy as np
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

# Determine Base Directory (respects SCENEGIF_APP_ROOT when loaded via hot-update overlay)
_ENV_APP_ROOT = os.environ.get("SCENEGIF_APP_ROOT")
if getattr(sys, "frozen", False):
    _BUNDLE_DIR = Path(sys._MEIPASS)
    BASE_DIR = Path(_ENV_APP_ROOT) if _ENV_APP_ROOT else Path(sys.executable).parent
else:
    _BUNDLE_DIR = Path(_ENV_APP_ROOT) if _ENV_APP_ROOT else Path(__file__).parent.parent
    BASE_DIR = _BUNDLE_DIR

DATA_DIR = BASE_DIR / "data"
CUSTOM_TAGS_PATH = DATA_DIR / "custom_visual_tags.json"

# Hidden negative/neutral anchors for softmax calibration so non-skincare B-roll
# (bedrooms, blurred empty frames, street scenes) doesn't get forced into visual tags.
_NEUTRAL_DISTRACTOR_GROUPS: List[Dict[str, Any]] = [
    {
        "tag": "_bg_生活空镜",
        "prompts": [
            "女人躺在卧室床上盖着被子灯光昏暗",
            "模糊不清的杂物背景空镜头",
            "街道风景室外环境没有产品的日常画面",
        ],
    }
]

# Legacy v1 visual prompt signatures (only prompts that actually changed in v2, so
# upgraded entries never re-trigger disk writes or cache invalidation).
_LEGACY_BUILTIN_PROMPTS = {
    "女生真人模特博主对着镜头说话口播脸部人像特写",
    "护肤品化妆品瓶子静物包装盒单独摆放高清特写",
    "手拿着护肤品瓶子礼盒包装袋展示开箱特写",
    "玻璃滴管滴出精华液体倒出黄色精油乳液膏体水润流动性微距特写",
    "在脸部眼周脸颊皮肤上涂抹乳液精华推开按摩吸收",
    "使用前和使用后两张照片左右分屏拼图对比",
    "穿白大褂科研人员实验室显微镜烧杯或权威检测报告专利证书数据图表文字卡",
}

# Default Preset Tag Dictionary (combines Script/Marketing tags + Visual Shot tags)
DEFAULT_PRESET_TAGS: List[Dict[str, Any]] = [
    # --- 视觉画面标签 (AI 视觉模型自动识别，支持正向多提示词 + 易混负向对比去偏) ---
    {
        "tag": "👤 真人出镜",
        "category": "visual",
        "prompt": "女性面部近景对着镜头说话自拍 | 美妆博主看着镜头讲解口播半身人像",
        "prompts": [
            "女性面部近景对着镜头说话自拍",
            "美妆博主看着镜头讲解口播半身人像",
            "女人张嘴说话表情自然面对镜头特写",
            "女人微笑看镜头没有拿产品的自拍",
            "三维卡通人物正面人像面对镜头",
        ],
        "neg_prompts": [
            "双手贴脸涂抹面霜按压护肤",
            "手持刮痧板按摩眼周",
            "手里拿着护肤品瓶子",
        ],
        "neg_weight": 0.16,
        "keywords": "",
        "builtin": True,
    },
    {
        "tag": "🧴 产品特写",
        "category": "visual",
        "prompt": "桌面上摆放着护肤品瓶子和礼盒套装 | 护肤品纸盒套装和精华瓶整齐摆放在桌面",
        "prompts": [
            "桌面上摆放着护肤品瓶子和礼盒套装",
            "打开的护肤品礼盒里面装满瓶罐静物",
            "桌面上多瓶护肤品和包装盒陈列特写",
            "护肤品纸盒套装和精华瓶整齐摆放在桌面",
        ],
        "neg_prompts": [
            "女生自拍人像",
            "手拿着瓶子对着镜头",
        ],
        "neg_weight": 0.15,
        "keywords": "",
        "builtin": True,
    },
    {
        "tag": "🤲 手持展示",
        "category": "visual",
        "prompt": "一只手拿着未开封的护肤品玻璃瓶对着镜头展示 | 双手举着两瓶或多瓶透明精华油瓶子展示",
        "prompts": [
            "一只手拿着未开封的护肤品玻璃瓶对着镜头展示",
            "双手举着两瓶或多瓶透明精华油瓶子展示",
            "手里拿着护肤品包装盒或成排面膜袋展示给镜头",
            "女生手里拿着化妆品小瓶放在脸旁边展示",
            "手指捏着瓶盖或握着护肤品瓶身近景展示",
        ],
        "neg_prompts": [
            "拔出玻璃滴管滴落油滴",
            "瓶口倾倒流动透明液体",
            "手指在手臂皮肤上涂抹擦拭",
        ],
        "neg_weight": 0.22,
        "keywords": "开箱,拆箱,拿在手里",
        "builtin": True,
    },
    {
        "tag": "💧 效果质地",
        "category": "visual",
        "prompt": "拔出来的玻璃滴管悬空往外滴出油滴特写 | 瓶口倾斜倒出透明流动液体精华水到掌心",
        "prompts": [
            "拔出来的玻璃滴管悬空往外滴出油滴特写",
            "瓶口倾斜倒出透明流动液体精华水到掌心",
            "手背或瓶口滴落流动的金黄色精油水珠微距",
            "玻璃烧杯水里漂浮着金黄色油珠质地实验",
            "瓶身表面布满流动透明水珠水花微距特写",
        ],
        "neg_prompts": [
            "双手举着未开封的整瓶化妆品展示",
            "蓝色三维护盾分子科普动画",
        ],
        "neg_weight": 0.20,
        "keywords": "滴管,流动性,油包水,乳化,水润质地,滴两滴",
        "builtin": True,
    },
    {
        "tag": "✨ 涂抹试用",
        "category": "visual",
        "prompt": "往脸颊皮肤上涂抹乳液面霜或用刷子刷精华 | 女生双手手掌紧贴双颊按压按摩水光脸部",
        "prompts": [
            "往脸颊皮肤上涂抹乳液面霜或用刷子刷精华",
            "女生双手手掌紧贴双颊按压按摩水光脸部",
            "拿着刮痧板或美容仪贴脸眼周提拉按摩",
            "手指在手臂或手背皮肤上抹开涂匀护肤品",
            "滴管紧贴脸颊正在往脸上滴油涂抹护肤",
        ],
        "neg_prompts": [
            "女人张嘴说话对着镜头口播自拍",
            "手里拿着护肤品瓶子展示给镜头",
            "手里拿着成排面膜包装袋展示",
        ],
        "neg_weight": 0.30,
        "keywords": "涂抹,推开,搓热,按压上脸,刮痧,涂擦,涂在",
        "builtin": True,
    },
    {
        "tag": "⚖️ 前后对比",
        "category": "visual",
        "prompt": "画面左右分屏两张人脸照片拼接对比效果 | 上下分屏两张脸部皮肤变化对比拼图",
        "prompts": [
            "画面左右分屏两张人脸照片拼接对比效果",
            "上下分屏两张脸部皮肤变化对比拼图",
            "使用前和使用后左右对比框照片",
        ],
        "keywords": "左右对比,分屏对比,使用前后",
        "builtin": True,
    },
    {
        "tag": "🔬 科研/背书",
        "category": "visual",
        "prompt": "皮肤表皮细胞结构三维科普动画图 | 实验室科研人员与检测报告数据图表",
        "prompts": [
            "皮肤表皮细胞结构三维科普动画图",
            "蓝色分子球防护盾牌科技感原理动画",
            "穿白大褂的医生或科研人员在实验室",
            "纸质检测报告单或专利证书数据图表",
        ],
        "keywords": "专利证书,检测报告,实验室,显微镜,临床数据",
        "builtin": True,
    },
    # --- 爆款文案/脚本结构标签 (规则词典 + 正则模式 + 本地 Qwen3-0.6B 语义兜底) ---
    {
        "tag": "🪝 黄金钩子",
        "category": "script",
        "prompt": "视频开头极具视觉冲击力引人好奇的动作或展示一堆空瓶包装袋",
        "keywords": "不要,别再,千万别,终于,没想到,揭秘,告诉你,为什么,竟然,用空,空瓶,第几次,停一下,听我说,你知道吗,原来,太懂,踩了太多坑,不流行,还在用",
        "builtin": True,
    },
    {
        "tag": "💥 痛点共鸣",
        "category": "script",
        "prompt": "焦急困扰表情展示脸部眼周干纹细纹黑眼圈眼袋松弛暗沉肌肤问题",
        "keywords": "细纹,干纹,眼袋,黑眼圈,法令纹,松弛,垮脸,暗沉,卡粉,敏感,泛红,显老,衰老,断崖式,熬夜,皱纹,凹陷,泪沟,疲惫,干巴,裂口,生疼,紧绷,油腻,油油腻腻,糊一脸,吃不进去,吸收不了,油膜感,踩坑,假油,拔干,起皮,舍不得买,没时间护肤,懒得护肤",
        "builtin": True,
    },
    {
        "tag": "🌟 效果展示",
        "category": "script",
        "prompt": "自信微笑展示水光紧致白皙细腻好皮肤状态",
        "keywords": "紧致,嘭弹,水光,细腻,提亮,淡纹,抗皱,淡化,改善,平滑,饱满,弹嫩,透亮,回春,回弹,下颌线,一抹清爽,好吸收,吸收进去,稳超同龄人,养好状态,润和嫩,多效合一,一瓶代替,皮肤好,不粘腻",
        "builtin": True,
    },
    {
        "tag": "🛒 促单转化",
        "category": "script",
        "prompt": "双手展示多个产品组合套装买赠福利促销贴纸送字标签",
        "keywords": "划算,福利,买一送,正装,送正装,到手,大促,双十一,618,送你,试用装,拍2单,拍两单,立减,优惠,链接,同款链接,拍同款,下单,囤货,赠送,活动,半价,便宜,羊毛,机制,库存不多,赶紧,快去冲,试试这个,去试试",
        "builtin": True,
    },
    {
        "tag": "🎭 趣味情节",
        "category": "script",
        "prompt": "生活化场景多人互动搞笑情景剧夸张演绎",
        "keywords": "闺蜜,老公,同事,朋友,居然,哈哈,演我",
        "builtin": True,
    },
]

# Image preprocessing constants for Chinese-CLIP (ViT-B/16)
_CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32).reshape(3, 1, 1)
_CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32).reshape(3, 1, 1)


def _find_clip_model_dir() -> Optional[Path]:
    """Locate Chinese-CLIP ONNX model directory across dev, frozen app, or user data dir."""
    candidates = [
        BASE_DIR / "models" / "chinese-clip-vit-base-patch16",
        _BUNDLE_DIR / "models" / "chinese-clip-vit-base-patch16",
        DATA_DIR / "models" / "chinese-clip-vit-base-patch16",
        Path(__file__).parent.parent / "models" / "chinese-clip-vit-base-patch16",
    ]
    for c in candidates:
        if (c / "model_quantized.onnx").exists() and (c / "vocab.txt").exists():
            return c
    return None


_BUILTIN_TAG_SCHEMA_VERSION = 4


def _sync_legacy_builtin_tags(saved: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    """Upgrade untouched legacy builtin tag prompts/keywords once while preserving user edits."""
    defaults_by_tag = {item["tag"]: item for item in DEFAULT_PRESET_TAGS}
    changed = False
    for item in saved:
        if item.get("tag") == "💧 滴管/质地":
            item["tag"] = "💧 效果质地"
            changed = True
        if not item.get("builtin", True):
            continue
        default_item = defaults_by_tag.get(item.get("tag"))
        if not default_item:
            continue
        if int(item.get("schema_v") or 1) >= _BUILTIN_TAG_SCHEMA_VERSION:
            continue
        saved_prompt = (item.get("prompt") or "").strip()
        is_legacy_or_default = (
            not saved_prompt
            or saved_prompt in _LEGACY_BUILTIN_PROMPTS
            or saved_prompt == (default_item.get("prompt") or "").strip()
            or " | " in saved_prompt
        )
        if is_legacy_or_default:
            item["prompt"] = default_item["prompt"]
            item["keywords"] = default_item.get("keywords", "")
            if "prompts" in default_item:
                item["prompts"] = list(default_item["prompts"])
            if "neg_prompts" in default_item:
                item["neg_prompts"] = list(default_item["neg_prompts"])
                item["neg_weight"] = float(default_item.get("neg_weight", 0.0))
            else:
                item.pop("neg_prompts", None)
                item.pop("neg_weight", None)
        elif default_item.get("category") == "visual" and not item.get("prompts"):
            item["prompts"] = list(default_item.get("prompts", []))
        item["schema_v"] = _BUILTIN_TAG_SCHEMA_VERSION
        changed = True
    return saved, changed


def get_tag_dictionary() -> List[Dict[str, Any]]:
    """Load preset + user-customized visual/script tags."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if CUSTOM_TAGS_PATH.exists():
        try:
            with open(CUSTOM_TAGS_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, list) and len(saved) > 0:
                    upgraded, changed = _sync_legacy_builtin_tags(saved)
                    if changed:
                        save_tag_dictionary(upgraded)
                    return upgraded
        except Exception as e:
            logger.warning(f"Failed to load custom_visual_tags.json: {e}")

    # Initialize with defaults
    defaults = [dict(t) for t in DEFAULT_PRESET_TAGS]
    save_tag_dictionary(defaults)
    return defaults


def save_tag_dictionary(tags: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Persist tag dictionary to disk and invalidate cached text embeddings."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(CUSTOM_TAGS_PATH, "w", encoding="utf-8") as f:
            json.dump(tags, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save custom_visual_tags.json: {e}")
    _ClipEngine.invalidate_cache()
    return tags


def add_custom_tag(
    tag_name: str,
    prompt: str = "",
    keywords: str = "",
    category: str = "visual"
) -> List[Dict[str, Any]]:
    """Add or update a custom tag in the preset dictionary."""
    tag_name = (tag_name or "").strip()
    if not tag_name:
        return get_tag_dictionary()

    # Add a default icon prefix if user didn't type an emoji
    has_emoji = any(ord(c) > 0x2000 for c in tag_name[:2])
    if not has_emoji:
        tag_name = f"🏷️ {tag_name}"

    clean_name = tag_name.lstrip("🏷️👤🧴🤲💧✨⚖️🔬🪝💥🌟🛒🎭🌿💡🔥🎬 ").strip() or tag_name
    if not prompt.strip():
        prompt = f"画面展示{clean_name}相关的特写镜头与场景"

    parsed_prompts = [p.strip() for p in re.split(r"[|;\n]+", prompt) if p.strip()]
    tags = get_tag_dictionary()
    for item in tags:
        if item.get("tag") == tag_name or item.get("tag", "").endswith(clean_name):
            item["tag"] = tag_name
            item["prompt"] = prompt.strip()
            item["prompts"] = parsed_prompts
            item["keywords"] = keywords.strip()
            item["category"] = category or item.get("category", "visual")
            return save_tag_dictionary(tags)

    tags.append({
        "tag": tag_name,
        "category": category or "visual",
        "prompt": prompt.strip(),
        "prompts": parsed_prompts,
        "keywords": keywords.strip(),
        "builtin": False,
    })
    return save_tag_dictionary(tags)


def delete_custom_tag(tag_name: str) -> List[Dict[str, Any]]:
    """Delete a tag by name from the preset dictionary."""
    tag_name = (tag_name or "").strip()
    tags = get_tag_dictionary()
    filtered = [t for t in tags if t.get("tag") != tag_name]
    if len(filtered) == 0:
        filtered = [dict(t) for t in DEFAULT_PRESET_TAGS]
    return save_tag_dictionary(filtered)


def reset_default_tags() -> List[Dict[str, Any]]:
    """Restore default preset tags."""
    return save_tag_dictionary([dict(t) for t in DEFAULT_PRESET_TAGS])



def _extract_tag_prompts(item: Dict[str, Any]) -> List[str]:
    """Return clean prompt variants for multi-prompt CLIP ensembling."""
    raw_list = item.get("prompts")
    if isinstance(raw_list, list):
        prompts = [str(p).strip() for p in raw_list if str(p).strip()]
        if prompts:
            return prompts
    raw_prompt = (item.get("prompt") or item.get("tag") or "").strip()
    parts = [p.strip() for p in re.split(r"[|;\n]+", raw_prompt) if p.strip()]
    return parts or [raw_prompt]


def _image_to_clip_chw(im: Image.Image) -> np.ndarray:
    """Convert a 224x224 PIL image to normalized CHW float32 array for Chinese-CLIP."""
    arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    arr = arr.transpose(2, 0, 1)
    return (arr - _CLIP_MEAN) / _CLIP_STD


def _build_aspect_preserving_crops(im: Image.Image) -> List[np.ndarray]:
    """
    Build two distortion-free 224x224 crops from one frame:
      1. Letterbox pad to preserve full vertical/horizontal composition.
      2. Active-region centered square crop skipping bottom ~10% subtitle/disclaimer band on tall portraits.
    """
    rgb = im.convert("RGB")
    w, h = rgb.size
    padded = ImageOps.pad(rgb, (224, 224), method=Image.BICUBIC, color=(0, 0, 0))

    usable_h = int(h * 0.90) if h > w * 1.15 else h
    side = max(1, min(w, usable_h))
    left = max(0, (w - side) // 2)
    top = max(0, (usable_h - side) // 2)
    centered = rgb.crop((left, top, left + side, top + side)).resize((224, 224), Image.BICUBIC)
    return [_image_to_clip_chw(padded), _image_to_clip_chw(centered)]


class _ClipEngine:
    """Thread-safe lazy singleton for Chinese-CLIP ONNX inference."""
    _lock = threading.Lock()
    _session = None
    _vocab: Dict[str, int] = {}
    _cached_tag_Signature: str = ""
    _cached_visual_tags: List[Dict[str, Any]] = []
    _cached_text_embeds: Optional[np.ndarray] = None
    _dummy_input_ids = np.array([[101, 102]], dtype=np.int64)
    _dummy_att_mask = np.array([[1, 1]], dtype=np.int64)

    @classmethod
    def invalidate_cache(cls):
        with cls._lock:
            cls._cached_tag_Signature = ""
            cls._cached_text_embeds = None

    @classmethod
    def unload(cls) -> bool:
        """Release Chinese-CLIP ONNX session and cached embeddings from RAM when idle."""
        with cls._lock:
            if cls._session is None:
                return False
            cls._session = None
            cls._cached_tag_Signature = ""
            cls._cached_visual_tags = []
            cls._cached_text_embeds = None
        logger.info("Unloaded Chinese-CLIP ONNX session from memory.")
        return True

    @classmethod
    def _ensure_loaded(cls) -> bool:
        if cls._session is not None and cls._vocab:
            return True
        with cls._lock:
            if cls._session is not None and cls._vocab:
                return True
            model_dir = _find_clip_model_dir()
            if not model_dir:
                logger.warning("Chinese-CLIP model directory not found.")
                return False
            try:
                import onnxruntime as ort
                from .utils import get_system_hardware_profile
                _ai_threads = get_system_hardware_profile()["ai_threads"]
                vocab_path = model_dir / "vocab.txt"
                vocab = {}
                with open(vocab_path, "r", encoding="utf-8") as f:
                    for idx, line in enumerate(f):
                        vocab[line.rstrip("\n")] = idx
                cls._vocab = vocab

                sess_opts = ort.SessionOptions()
                sess_opts.intra_op_num_threads = _ai_threads
                sess_opts.inter_op_num_threads = 1
                try:
                    sess_opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
                    sess_opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
                except Exception:
                    pass
                sess_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                sess_opts.enable_cpu_mem_arena = True
                sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                cls._session = ort.InferenceSession(
                    str(model_dir / "model_quantized.onnx"),
                    sess_options=sess_opts,
                    providers=["CPUExecutionProvider"]
                )
                logger.info(f"Loaded Chinese-CLIP ONNX model from {model_dir}")
                return True
            except Exception as e:
                logger.error(f"Failed to initialize Chinese-CLIP ONNX session: {e}")
                return False

    @classmethod
    def _encode_texts(cls, texts: List[str], max_len: int = 48) -> Tuple[np.ndarray, np.ndarray]:
        unk_id = cls._vocab.get("[UNK]", 100)
        cls_id = cls._vocab.get("[CLS]", 101)
        sep_id = cls._vocab.get("[SEP]", 102)
        pad_id = cls._vocab.get("[PAD]", 0)

        input_ids = []
        attention_mask = []
        for t in texts:
            tokens = [cls_id]
            for ch in t.strip().lower():
                if ch.isspace():
                    continue
                tokens.append(cls._vocab.get(ch, unk_id))
            tokens = tokens[: max_len - 1] + [sep_id]
            mask = [1] * len(tokens)
            pad_len = max_len - len(tokens)
            if pad_len > 0:
                tokens += [pad_id] * pad_len
                mask += [0] * pad_len
            input_ids.append(tokens)
            attention_mask.append(mask)
        return np.array(input_ids, dtype=np.int64), np.array(attention_mask, dtype=np.int64)

    @classmethod
    def _preprocess_image(cls, img_path: str) -> Optional[np.ndarray]:
        """Extract aspect-preserving 2-crop tensor (pad + active center square) from image/GIF."""
        if not img_path or not os.path.exists(img_path):
            return None
        try:
            with Image.open(img_path) as im:
                if getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1:
                    n = im.n_frames
                    frame_indices = sorted({min(n - 1, max(0, n // 3)), min(n - 1, max(0, (2 * n) // 3))})
                    crops: List[np.ndarray] = []
                    for fidx in frame_indices:
                        try:
                            im.seek(fidx)
                        except Exception:
                            pass
                        crops.extend(_build_aspect_preserving_crops(im))
                    return np.stack(crops, axis=0)
                return np.stack(_build_aspect_preserving_crops(im), axis=0)
        except Exception as e:
            logger.debug(f"Failed to preprocess image {img_path}: {e}")
            return None

    @classmethod
    def _get_visual_tag_embeddings(cls) -> Tuple[List[Dict[str, Any]], Optional[np.ndarray]]:
        if not cls._ensure_loaded():
            return [], None

        all_tags = get_tag_dictionary()
        visual_tags = [t for t in all_tags if t.get("category", "visual") == "visual" or not t.get("builtin", True)]
        if not visual_tags:
            visual_tags = all_tags

        eval_groups = list(visual_tags) + list(_NEUTRAL_DISTRACTOR_GROUPS)
        sig = json.dumps(
            [
                (
                    t.get("tag"),
                    _extract_tag_prompts(t),
                    t.get("neg_prompts") or [],
                    float(t.get("neg_weight") or 0.0),
                )
                for t in eval_groups
            ],
            ensure_ascii=False,
        )
        if sig == cls._cached_tag_Signature and cls._cached_text_embeds is not None:
            return cls._cached_visual_tags, cls._cached_text_embeds

        with cls._lock:
            flat_prompts: List[str] = []
            group_specs: List[Tuple[int, int, int, int, float]] = []
            for item in eval_groups:
                p_start = len(flat_prompts)
                prompts = _extract_tag_prompts(item)
                flat_prompts.extend(prompts)
                p_end = len(flat_prompts)

                neg_raw = item.get("neg_prompts")
                neg_list = [str(x).strip() for x in neg_raw if str(x).strip()] if isinstance(neg_raw, list) else []
                neg_w = float(item.get("neg_weight") or 0.0) if neg_list else 0.0
                n_start = len(flat_prompts)
                if neg_list and neg_w > 0.0:
                    flat_prompts.extend(neg_list)
                n_end = len(flat_prompts)
                group_specs.append((p_start, p_end, n_start, n_end, neg_w))

            input_ids, att_mask = cls._encode_texts(flat_prompts)
            dummy_pix = np.zeros((1, 3, 224, 224), dtype=np.float32)
            outputs = cls._session.run(
                ["text_embeds"],
                {
                    "input_ids": input_ids,
                    "attention_mask": att_mask,
                    "pixel_values": dummy_pix,
                }
            )
            flat_embeds = outputs[0]
            flat_embeds = flat_embeds / (np.linalg.norm(flat_embeds, axis=-1, keepdims=True) + 1e-8)

            # Contrastive centroid: normalized positive mean minus weighted confusable-negative mean
            grouped_embeds = []
            for p_start, p_end, n_start, n_end, neg_w in group_specs:
                centroid = flat_embeds[p_start:p_end].mean(axis=0)
                centroid = centroid / (np.linalg.norm(centroid) + 1e-8)
                if n_end > n_start and neg_w > 0.0:
                    neg_centroid = flat_embeds[n_start:n_end].mean(axis=0)
                    neg_centroid = neg_centroid / (np.linalg.norm(neg_centroid) + 1e-8)
                    centroid = centroid - neg_w * neg_centroid
                    centroid = centroid / (np.linalg.norm(centroid) + 1e-8)
                grouped_embeds.append(centroid)
            text_embeds = np.stack(grouped_embeds, axis=0)

            cls._cached_tag_Signature = sig
            cls._cached_visual_tags = eval_groups
            cls._cached_text_embeds = text_embeds
            return eval_groups, text_embeds

    @classmethod
    def predict_visual_tag(cls, image_path: str, top_k: int = 1) -> List[Tuple[str, float]]:
        """Run Chinese-CLIP on an image and return calibrated [(tag_name, probability), ...]."""
        eval_tags, text_embeds = cls._get_visual_tag_embeddings()
        if text_embeds is None or len(eval_tags) == 0:
            return []

        pix = cls._preprocess_image(image_path)
        if pix is None:
            return []

        try:
            batch_n = int(pix.shape[0])
            with cls._lock:
                outputs = cls._session.run(
                    ["image_embeds"],
                    {
                        "input_ids": np.repeat(cls._dummy_input_ids, batch_n, axis=0),
                        "attention_mask": np.repeat(cls._dummy_att_mask, batch_n, axis=0),
                        "pixel_values": pix,
                    }
                )
            crop_embeds = outputs[0]
            crop_embeds = crop_embeds / (np.linalg.norm(crop_embeds, axis=-1, keepdims=True) + 1e-8)
            img_embed = crop_embeds.mean(axis=0, keepdims=True)
            img_embed = img_embed / (np.linalg.norm(img_embed, axis=-1, keepdims=True) + 1e-8)

            logits = np.matmul(img_embed, text_embeds.T)[0] * 100.0
            exp_logits = np.exp(logits - np.max(logits))
            probs = exp_logits / np.sum(exp_logits)

            # Suppress output when hidden background/non-skincare distractor wins cleanly
            best_overall_idx = int(np.argmax(probs))
            if eval_tags[best_overall_idx].get("tag", "").startswith("_bg_") and float(probs[best_overall_idx]) >= 0.50:
                return []

            # Filter out internal distractor groups and low-confidence noise
            real_indices = [i for i, item in enumerate(eval_tags) if not item.get("tag", "").startswith("_bg_")]
            real_indices.sort(key=lambda i: -float(probs[i]))
            if not real_indices or float(probs[real_indices[0]]) < 0.25:
                return []

            return [(eval_tags[i]["tag"], float(probs[i])) for i in real_indices[:top_k]]
        except Exception as e:
            logger.warning(f"CLIP image inference failed on {image_path}: {e}")
            return []


_SCRIPT_REGEX_RULES: Tuple[Tuple[str, re.Pattern], ...] = (
    ("🛒 促单转化", re.compile(r"拍[0-9一二两三四五]+单|到手[0-9一二两三四五]+|送你?[0-9一二两三四五]+|买.{0,3}送|免费试用装|库存不多|赶紧.{0,2}冲")),
    ("💥 痛点共鸣", re.compile(r"怕.{0,4}老|断崖式.{0,2}老|贵到.{0,4}舍不得|没时间护肤|懒得护肤|分泌.{0,4}变少|踩.{0,2}太多坑")),
    ("🌟 效果展示", re.compile(r"多效合一|一瓶.{0,3}代替|一抹清爽|特别好吸收|稳超同龄人|润和嫩|饱满弹嫩")),
)


def predict_script_tag_from_text(
    text: str,
    golden_quote: str = "",
    scene_index: int = 1,
    total_scenes: int = 10
) -> Optional[str]:
    """
    Hybrid 3-tier script tagger (zero extra models):
      1. High-precision regex + keyword dictionary match.
      2. Local Qwen3-0.6B single-step semantic fallback for implicit phrasing.
      3. Conservative opening-hook positional fallback only on S01 / question S02.
    """
    combined = f"{golden_quote or ''} {text or ''}".strip()
    if not combined:
        return None

    all_tags = get_tag_dictionary()
    script_tags = [t for t in all_tags if t.get("category") == "script"]
    available_script_names = {t.get("tag") for t in script_tags}

    # Tier 1: Weighted keyword + regex scoring
    best_tag = None
    best_score = 0
    for item in script_tags:
        tag_name = item["tag"]
        kws = [k.strip() for k in (item.get("keywords") or "").split(",") if k.strip()]
        score = sum(1 for k in kws if k in combined)
        for rx_tag, rx in _SCRIPT_REGEX_RULES:
            if rx_tag == tag_name and rx.search(combined):
                score += 2
        if score > best_score:
            best_score = score
            best_tag = tag_name

    if best_tag:
        return best_tag

    # Tier 2: Local Qwen3-0.6B single-step semantic fallback for implicit ad copy
    if len(combined) >= 6:
        try:
            from .text_referee import classify_script_tag_semantic
            sem_tag = classify_script_tag_semantic(combined, min_prob=0.45)
            if sem_tag and (not available_script_names or sem_tag in available_script_names):
                return sem_tag
        except Exception:
            pass

    # Tier 3: Conservative positional hook only on opening lines when no specific rule/semantic hit
    if scene_index == 1 or (scene_index == 2 and any(p in combined for p in ("？", "?", "！", "!"))):
        return "🪝 黄金钩子"
    return None


_OFFER_HOLD_RE = re.compile(r"双十一|大促|618|到手[0-9一二两三四五]+|送你?[0-9一二两三四五]+|买正装|试用装|油敷面膜|礼盒|拍[0-9一二两三四五]+单")


def _resolve_visual_tag_with_text(
    preds: List[Tuple[str, float]],
    combined_text: str,
) -> Optional[str]:
    """
    Use spoken text cues as a cautious visual-context calibrator:
    - Prevent bundle/offer showcase lines (e.g. '双十一大促', '到手2瓶', '送你4瓶') from slipping into
      '💧 效果质地' or '⚖️ 前后对比' when '🤲 手持展示' or '🧴 产品特写' has solid visual support.
    - Break close action-vs-portrait ties when spoken text explicitly describes applying/massaging.
    """
    visual_tag = preds[0][0] if preds else None
    visual_prob = preds[0][1] if preds else 0.0
    if not combined_text or not preds:
        return visual_tag

    prob_map = {tag: prob for tag, prob in preds}
    sanitized_text = combined_text.replace("不加一滴水", "").replace("一滴水都", "")

    # Offer/bundle guard: hands holding closed bottles/boxes/masks should prefer 手持/产品 over 质地/对比
    if visual_tag in ("💧 效果质地", "⚖️ 前后对比") and _OFFER_HOLD_RE.search(sanitized_text):
        alt_hold = prob_map.get("🤲 手持展示", 0.0)
        alt_prod = prob_map.get("🧴 产品特写", 0.0)
        if max(alt_hold, alt_prod) >= 0.12:
            return "🤲 手持展示" if alt_hold >= alt_prod else "🧴 产品特写"

    # Unambiguous visual-artifact / explicit demonstration words
    strong_visual_cues = (
        ("⚖️ 前后对比", ("左右对比", "分屏对比", "使用前后"), 0.0),
        ("🔬 科研/背书", ("检测报告", "专利证书", "显微镜"), 0.0),
        ("💧 效果质地", ("玻璃滴管", "滴管"), 0.08),
        ("✨ 涂抹试用", ("涂抹", "按压上脸", "搓热", "刮痧", "按摩板", "推开"), 0.15),
    )
    for target_tag, cues, min_clip_support in strong_visual_cues:
        if any(c in sanitized_text for c in cues):
            target_prob = prob_map.get(target_tag, 0.0)
            if visual_tag == target_tag:
                return visual_tag
            if visual_prob < 0.78 and target_prob >= min_clip_support:
                return target_tag

    return visual_tag


def _strip_leading_emoji(tag: str) -> str:
    """Strip leading emoji/symbol prefix so Qwen3.5 matches clean Chinese tag names."""
    return re.sub(r"^[^\u4e00-\u9fffA-Za-z0-9]+", "", (tag or "").strip()).strip()


_QWEN35_BUILTIN_VISUAL_DESCRIPTIONS: Dict[str, str] = {
    "🤲 手持展示": "手拿着完整产品瓶子或包装盒对镜头展示（画面里没有人物正脸）",
    "🧴 产品特写": "桌面摆放产品瓶子或礼盒静物特写（没有手也没有人脸）",
    "💧 效果质地": "滴管滴出液体、膏体流动性或手背质地微距展示（无完整瓶身）",
    "✨ 涂抹试用": "真人出镜并用手指、滴管或按摩板在脸上涂抹按压护肤",
    "👤 真人出镜": "真人面对镜头纯口播或自拍展示脸部（未拿瓶子也未涂抹）",
    "⚖️ 前后对比": "左右或上下分屏展示使用前后效果对比图",
    "🔬 科研/背书": "实验室、显微镜、科研人员、专利证书或检测报告数据图",
}


def _predict_visual_tag_qwen35(image_path: str, top_k: int = 3) -> Optional[List[Tuple[str, float]]]:
    """
    Use the shared local Qwen3.5-0.8B native multimodal ONNX engine with 1-step
    letter-coded logit scoring (`classify_vision_choices`) for fast (~0.65s/frame),
    unbiased offline visual scene tagging. Returns `None` if Qwen3.5 is unavailable
    so caller can cleanly fall back to legacy Chinese-CLIP.
    """
    try:
        from .local_qwen35 import get_qwen35_engine, is_qwen35_available
    except Exception:
        return None
    if not is_qwen35_available():
        return None
    engine = get_qwen35_engine()
    if engine is None or not engine.has_vision():
        return None

    all_tags = get_tag_dictionary()
    visual_items = [t for t in all_tags if t.get("category") == "visual" and (t.get("tag") or "").strip()]
    if not visual_items:
        return []

    # Build ordered letter-coded choices (A, B, C...) with clear non-overlapping criteria
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    letter_to_tag: Dict[str, str] = {}
    prompt_lines: List[str] = ["判断这张短视频分镜截图的画面类型，选一个最符合的字母："]
    # Put builtin visual tags in a balanced order (hands/product/texture/apply/portrait/compare/lab)
    ordered_items: List[Dict[str, Any]] = []
    by_name = {t["tag"].strip(): t for t in visual_items}
    for key in _QWEN35_BUILTIN_VISUAL_DESCRIPTIONS:
        if key in by_name:
            ordered_items.append(by_name.pop(key))
    ordered_items.extend(by_name.values())

    idx = 0
    for item in ordered_items:
        if idx >= len(letters) - 1:
            break
        full_tag = item["tag"].strip()
        ch = letters[idx]
        idx += 1
        letter_to_tag[ch] = full_tag
        desc = _QWEN35_BUILTIN_VISUAL_DESCRIPTIONS.get(full_tag) or (
            (item.get("prompt") or _strip_leading_emoji(full_tag)).split("|")[0].strip()[:36]
        )
        prompt_lines.append(f"{ch}. {desc}")

    # Hidden background/empty B-roll distractor
    bg_ch = letters[idx]
    letter_to_tag[bg_ch] = "_bg_生活空镜"
    prompt_lines.append(f"{bg_ch}. 室外街景、杂乱空镜或模糊背景（无人脸无产品）")

    prompt = "\n".join(prompt_lines)
    try:
        with Image.open(image_path) as im:
            ranked = engine.classify_vision_choices(
                im, prompt, list(letter_to_tag.keys()), assistant_prefix="答案：", max_side=256
            )
    except Exception as e:
        logger.warning(f"Qwen3.5 vision classification failed on {image_path}: {e}")
        return None

    if not ranked:
        return []
    # Suppress empty B-roll when distractor wins cleanly
    if letter_to_tag.get(ranked[0][0]) == "_bg_生活空镜" and ranked[0][1] >= 0.55:
        return []

    out: List[Tuple[str, float]] = []
    for ch, prob in ranked:
        tag_name = letter_to_tag.get(ch, "")
        if not tag_name or tag_name.startswith("_bg_"):
            continue
        out.append((tag_name, prob))
        if len(out) >= max(1, top_k):
            break
    if not out or out[0][1] < 0.22:
        return []
    return out


def _clean_visual_desc_text(raw: str) -> str:
    """Strip boilerplate openings, subtitle mentions, and repetitive AI atmosphere filler."""
    desc = re.sub(r"\s+", " ", (raw or "")).strip().strip("\"'“”‘’")
    desc = re.sub(
        r"^(?:画面描述[：:\s]*|这张(?:图|图片|照片|截图|视频画面)?(?:展示了|显示了|呈现了|描绘了|里|中)?|画面(?:中|里)?(?:可以看到|展示了|呈现了)?|图中(?:展示了|显示了|可以看到)?)[：:，,\s]*",
        "",
        desc,
    ).strip()
    desc = re.sub(r"[，,]?\s*(?:画面中)?(?:文字|字幕)(?:显示)?[“\"][^”\"]+[”\"](?:清晰可见)?", "", desc)
    desc = re.sub(
        r"[，,]?\s*(?:背景虚化|背景模糊|背景为[^，。！？]*|光线柔和|整体色调偏暖|营造出[^，。！？]*氛围|画面氛围[^，。！？]*|画面呈现[^，。！？]*场景|突出产品细节|画面中可见)",
        "",
        desc,
    )
    desc = re.sub(r"[，,]{2,}", "，", desc).strip(" ，,")
    if len(desc) > 16 and desc[-1] not in "。！？.!?":
        last_punc = max(desc.rfind("。"), desc.rfind("！"), desc.rfind("？"), desc.rfind("，"))
        if last_punc >= 10:
            desc = desc[:last_punc].rstrip("，,") + "。"
    return desc


def describe_scene_visual_qwen35(image_path: str, spoken_text: str = "") -> str:
    """
    Generate a faithful raw visual observation for a single scene keyframe using
    local Qwen3.5-0.8B (native neutral prompt avoids 0.8B negative-prompt hallucinations).
    """
    if not image_path or not os.path.exists(image_path):
        return ""
    try:
        from .local_qwen35 import get_qwen35_engine, is_qwen35_available
    except Exception:
        return ""
    if not is_qwen35_available():
        return ""
    engine = get_qwen35_engine()
    if engine is None or not engine.has_vision():
        return ""

    prompt = "用简短的一句话描述这张图里的画面内容。"
    try:
        with Image.open(image_path) as im:
            raw = engine.generate_vision(im, prompt, max_new_tokens=44, max_side=320)
    except Exception as e:
        logger.warning(f"Qwen3.5 visual description failed on {image_path}: {e}")
        return ""
    return _clean_visual_desc_text(raw)


def _polish_visual_descs_with_relay(scenes: List[Dict[str, Any]]) -> bool:
    """
    Stage 2 calibration: 1 fast text-only call to free `glm-4-flash` that takes
    local Qwen3.5-0.8B visual observations + full video script, identifies the true
    main product, fixes small-model misnamings (e.g., 透明管状物->玻璃滴管,
    garbled bottle brand->actual product), and produces crisp storyboard phrasing.
    Fails silently so offline local descriptions remain intact.
    """
    items = [
        (int(s.get("index") or (i + 1)), (s.get("visual_desc") or "").strip(), (s.get("text") or s.get("golden_quote") or "").strip())
        for i, s in enumerate(scenes)
        if (s.get("visual_desc") or "").strip()
    ]
    if not items:
        return False
    try:
        import ssl
        import urllib.request
        from .vlm_analyzer import DEFAULT_FREE_RELAY_URL

        full_script = " ".join(t for _, _, t in items if t)[:600]
        rows = "\n".join(f"#{idx} | 视觉初稿：{obs}" for idx, obs, _ in items)
        prompt = (
            "你是资深短视频分镜编导。下方是整条视频的完整口播台词，以及本地视觉模型逐帧看图得到的「视觉初稿」。\n"
            "请先从完整台词中准确识别本片真正主推的产品（注意区分开头拿来做反面对比的品类，例如“面膜不能天天敷，但油敷要常做”主推的是精华油而不是面膜）。\n"
            "然后严格以「视觉初稿」里真实拍到的主体与动作为准，将每一镜润色为 1 句精炼、自然、可直接写入分镜表的「画面描述」（12~26字）：\n"
            "硬性规则：\n"
            "1. 绝不违背视觉初稿凭空编造没拍到的动作或物品；\n"
            "2. 修正小模型误称：如把“透明管状物/玻璃管”结合上下文校准为“玻璃滴管”，把瓶身看错的品牌字校准为本片真实主推产品名（没出现瓶子时不要硬塞产品名）；\n"
            "3. 删掉所有硬字幕提及、品牌错字以及“光线柔和/背景虚化/营造氛围/画面呈现”等套话。\n"
            '严格只输出纯 JSON 数组，不要 Markdown 代码块，每项格式：{"index": 1, "visual_desc": "画面描述"}\n\n'
            f"【全片完整口播】\n{full_script or '（无口播）'}\n\n"
            f"【各镜视觉初稿】\n{rows}"
        )
        payload = {
            "model": "glm-4-flash",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        }
        req = urllib.request.Request(
            f"{DEFAULT_FREE_RELAY_URL}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "SceneGIF/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25, context=ssl.create_default_context()) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as ssl_e:
            if "CERTIFICATE_VERIFY_FAILED" in str(ssl_e):
                with urllib.request.urlopen(req, timeout=25, context=ssl._create_unverified_context()) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
            else:
                raise
        content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        s_i, e_i = content.find("["), content.rfind("]")
        if s_i < 0 or e_i <= s_i:
            return False
        arr = json.loads(content[s_i : e_i + 1])
        polished_map: Dict[int, str] = {}
        for obj in arr:
            if not isinstance(obj, dict):
                continue
            try:
                k = int(obj.get("index"))
            except Exception:
                continue
            v = _clean_visual_desc_text(str(obj.get("visual_desc") or ""))
            if v:
                polished_map[k] = v
        if not polished_map:
            return False
        for i, s in enumerate(scenes):
            k = int(s.get("index") or (i + 1))
            if k in polished_map:
                s["visual_desc"] = polished_map[k]
        return True
    except Exception as e:
        logger.debug(f"Cloud visual_desc polish skipped (using local Qwen3.5 output): {e}")
        return False


def analyze_scenes_visual_batch(
    scenes: List[Dict[str, Any]],
    force: bool = False,
    progress_callback=None,
) -> int:
    """
    Populate `scene['visual_desc']` across a list of scene dicts in-place:
    Stage 1: Local Qwen3.5-0.8B inspects each full-res keyframe individually.
    Stage 2: Free cloud `glm-4-flash` calibrates product/prop terminology & removes
             small-model phrasing quirks (automatically skipped when offline).
    """
    if not scenes:
        return 0
    total = len(scenes)
    updated = 0
    for idx, sc in enumerate(scenes):
        if progress_callback:
            try:
                progress_callback(idx + 1, total)
            except Exception:
                pass
        existing = (sc.get("visual_desc") or "").strip()
        if existing and not force:
            continue
        media_candidate = sc.get("frame_path")
        if not media_candidate or not os.path.exists(media_candidate):
            media_candidate = sc.get("gif_path") or sc.get("webp_path")
        if not media_candidate or not os.path.exists(media_candidate):
            continue
        desc = describe_scene_visual_qwen35(media_candidate, spoken_text=sc.get("text", ""))
        if desc:
            sc["visual_desc"] = desc
            updated += 1
    return updated


def predict_tags_for_scene(
    frame_path: Optional[str] = None,
    gif_path: Optional[str] = None,
    text: str = "",
    golden_quote: str = "",
    scene_index: int = 1,
    total_scenes: int = 10,
    fav_type: str = "all"
) -> str:
    """
    Predict combined tags (e.g., '🪝 黄金钩子, 🤲 手持展示' or '💧 效果质地') for a scene.
    - Pure 'quote' favorites only get script tags.
    - Pure 'visual' favorites prioritize the visual tag (Qwen3.5-0.8B -> Chinese-CLIP fallback).
    - 'all' / workbench scenes get matched script tag and/or visual tag.
    """
    selected: List[str] = []

    # 1. Visual prediction: prefer unified local Qwen3.5-0.8B VLM, fallback to legacy Chinese-CLIP
    media_candidate = frame_path if (frame_path and os.path.exists(frame_path)) else gif_path
    visual_tag = None
    combined_text = f"{golden_quote or ''} {text or ''}".strip()
    if fav_type != "quote" and media_candidate and os.path.exists(media_candidate):
        preds = _predict_visual_tag_qwen35(media_candidate, top_k=2)
        if preds is None:
            preds = _ClipEngine.predict_visual_tag(media_candidate, top_k=3)
        visual_tag = _resolve_visual_tag_with_text(preds, combined_text)

    # 2. Script prediction via refined keywords (no blanket '效果展示' spam)
    script_tag = None
    if fav_type != "visual":
        script_tag = predict_script_tag_from_text(
            text=text,
            golden_quote=golden_quote,
            scene_index=scene_index,
            total_scenes=total_scenes
        )

    if fav_type == "visual":
        if visual_tag:
            selected.append(visual_tag)
        elif script_tag:
            selected.append(script_tag)
    elif fav_type == "quote":
        if script_tag:
            selected.append(script_tag)
    else:
        if script_tag:
            selected.append(script_tag)
        if visual_tag and visual_tag not in selected:
            selected.append(visual_tag)

    return ", ".join(selected)


def tag_scenes_batch(
    scenes: List[Dict[str, Any]],
    force: bool = False,
    progress_callback=None,
) -> int:
    """
    Run AI visual + script auto-tagging across a list of scene dicts in-place.
    Returns the number of scenes with non-empty assigned tags.
    """
    if not scenes:
        return 0
    total = len(scenes)
    updated = 0
    for idx, sc in enumerate(scenes):
        if progress_callback:
            try:
                progress_callback(idx + 1, total)
            except Exception:
                pass
        existing = (sc.get("tags") or "").strip()
        if existing and not force:
            continue
        s_idx = int(sc.get("index") or (idx + 1))
        pred_tags = predict_tags_for_scene(
            frame_path=sc.get("frame_path"),
            gif_path=sc.get("gif_path") or sc.get("webp_path"),
            text=sc.get("text", ""),
            golden_quote=sc.get("golden_quote", ""),
            scene_index=s_idx,
            total_scenes=total,
            fav_type="all"
        )
        if pred_tags or force:
            sc["tags"] = pred_tags
            if pred_tags:
                updated += 1
    return updated

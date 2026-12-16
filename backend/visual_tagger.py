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

# Default Preset Tag Dictionary: Exact 01~14 Elements from ecommerce-14-elements SKILL.md
DEFAULT_PRESET_TAGS: List[Dict[str, Any]] = [
    # --- 外壳与脚本要素 (8个 · 文案维度) ---
    {
        "tag": "需求",
        "category": "script",
        "prompt": "01 需求：用户大白话需求（不用粉底也能白净出门/熬夜脸不黄不垮/以油养肤）",
        "keywords": "以油养肤,以油养眼,养好状态,素颜出门,不用粉底,不黄不垮,年轻好几岁,稳超同龄人,比同龄人,变白,变嫩,好皮肤",
        "builtin": True,
    },
    {
        "tag": "人群",
        "category": "script",
        "prompt": "02 人群：精准圈定人群标签（年龄/肤质/生活方式/排比收网）",
        "keywords": "25岁,30岁,30+,35岁,40岁,40+,50岁,干皮,油皮,混油,敏皮,敏感肌,熬夜党,宝妈,黄黑皮,懒得护肤,没时间护肤,没时间遮瑕,姐妹们,同龄人,小姑娘,这个年纪",
        "builtin": True,
    },
    {
        "tag": "痛点",
        "category": "script",
        "prompt": "05 痛点：扎心痛点金句或肌肤焦虑问题（暗沉蜡黄/衰老起皮/卡粉/凹陷下垂/踩坑）",
        "keywords": "细纹,干纹,眼袋,黑眼圈,法令纹,松弛,垮脸,暗沉,蜡黄,卡粉,泛红,显老,衰老,断崖式,皱纹,凹陷,泪沟,干巴,裂口,生疼,紧绷,油腻,糊一脸,吃不进去,吸收不了,油膜感,踩坑,踩了太多坑,假油,拔干,起皮,纹纹路路,下垂,疙疙瘩瘩,瞎折腾,不会保养,疲惫",
        "builtin": True,
    },
    {
        "tag": "场景",
        "category": "script",
        "prompt": "06 场景：具体生活使用切片（冰箱冰敷/梳妆台/早八出门/暖气房/化妆间后台）",
        "keywords": "冰箱,冰敷,梳妆台,早八,上班,出门前,睡前,躺在床上,午觉,晚上,早上,洗完脸,暖气房,空调房,秋冬,换季,化妆间,后台,旅行,出差",
        "builtin": True,
    },
    {
        "tag": "品类PK",
        "category": "script",
        "prompt": "07 品类PK：跨代淘汰/跨品类替代/同品类划清界限/越级对标奢牌",
        "keywords": "不要再买,别再买,不要用眼霜,不用眼霜,眼霜留给,不能天天敷,但油敷,不是普通,可不是普通,不一样,不如一滴油,不用粉底,不用遮瑕,代替,替代,淘汰,换掉,比面霜,比水乳,奢牌,大牌平替,不流行,还在用",
        "builtin": True,
    },
    {
        "tag": "USP",
        "category": "script",
        "prompt": "08 USP：硬核成分科技、核心工艺与差异化产品卖点",
        "keywords": "成分,核心成分,添加了,含有,加入了,内含,內含,植物油,雪松,山参,皂苷,PDRN,玻色因,胶原,胜肽,烟酰胺,角鲨烷,麦角硫因,发酵原液,原液,孢子油,微肽,抗氧化,真空包装,锁鲜,高活性,亲油不亲水,水感,好吸收,吸收快,不闷痘,不粘腻,一抹清爽,温润,柔和,冰感,冰冰凉凉,滚珠,360度,三效合一,多效合一,新升级",
        "builtin": True,
    },
    {
        "tag": "机制",
        "category": "script",
        "prompt": "价格对比、买赠福利、赠品礼盒与直播间专属活动机制",
        "keywords": "买一送,送正装,送旅行装,再送你,拍1发,拍一发,拍两瓶,到手,大几百,两位数,只要,一片才,半价,礼盒礼袋,周年庆,双十一,618,宠粉,福利,专属福利,特批,立减,优惠,优惠券,机制,趁活动,直播间,赶紧冲,够用好久",
        "builtin": True,
    },
    {
        "tag": "权威背书",
        "category": "script",
        "prompt": "09 权威背书：大品牌信赖、明星同款/代言人、特证专利与权威检测报告",
        "keywords": "大品牌,值得信赖,官方旗舰店,明星,演员,推荐的,代言人,娱乐圈,同款,专利,特证,检测报告,实验室,临床,科研,博士,皮肤科,医生,国货大牌,回购率",
        "builtin": True,
    },
    {
        "tag": "情绪",
        "category": "script",
        "prompt": "14 情绪：反向凡尔赛、假缺点真反转、马后炮骂醒、年龄反差等强情绪钩子",
        "keywords": "除了贵,挑不出缺点,太白了,没人能拒绝,我就说,偏不听,后悔,真香,爱惨了,离谱,绝了,听我的,别怪我,居然,没想到,竟然,终于,千万别",
        "builtin": True,
    },
    # --- 视觉与包装要素 (6个 · 画面维度) ---
    {
        "tag": "同框",
        "category": "visual",
        "prompt": "10 同框：贵妇梳妆台大牌同框、明星切片/人形立牌同框、专业化妆师后台造型或名媛道具同框",
        "keywords": "梳妆台,大牌同框,化妆师,立牌,代言人",
        "builtin": True,
    },
    {
        "tag": "超级效果",
        "category": "visual",
        "prompt": "11 超级效果：素颜水光紧致脸蛋近景展示（反光苹果肌/眼周饱满）或左右上下前后对比图",
        "keywords": "左右对比,分屏对比,使用前后,水光肌,剥壳鸡蛋,紧致,提亮,透亮,淡纹,抗皱,饱满,弹嫩,回弹,看我现在的脸",
        "builtin": True,
    },
    {
        "tag": "符号动作",
        "category": "visual",
        "prompt": "12 符号动作：滴管上脸涂抹、刮痧板提拉按摩、滚珠打圈、冰箱拿面膜、扇形铺开晒量或砸桌开箱",
        "keywords": "涂抹,推开,搓热,按压上脸,刮痧,按摩板,滚珠,冰敷,铺开,开箱,撕开",
        "builtin": True,
    },
    {
        "tag": "实验",
        "category": "visual",
        "prompt": "13 实验：一好vs一坏同台对比实测（碎纸屑测粘腻/吸油纸/橘子皮/清水乳化/碘伏/水分仪检测）",
        "keywords": "实验,实测,测试,乳化,碎纸屑,橘子皮,吸油纸,碘伏,试纸,水分仪",
        "builtin": True,
    },
    {
        "tag": "产品展示",
        "category": "visual",
        "prompt": "手持产品瓶身/粉饼/礼盒开箱、桌面静物包装特写或满屏产品堆头展示",
        "keywords": "礼盒,套装,堆头,开箱,瓶身,包装,正装",
        "builtin": True,
    },
    {
        "tag": "效果质地",
        "category": "visual",
        "prompt": "滴管滴出精华液体、倒出精油水润流动性、膏体/粉质/泡泡泥膜微距质地特写",
        "keywords": "质地,滴管,流动性,水感,膏体,泥转泡,粉质,乳液,微距",
        "builtin": True,
    },
    {
        "tag": "特征",
        "category": "visual",
        "prompt": "04 特征：高价红圈截图、满屏金币/礼花特效、梗图打断、大字报花字或检测证书卡片",
        "keywords": "截图,金币,礼花,花字,证书,红圈",
        "builtin": True,
    },
    {
        "tag": "类型",
        "category": "visual",
        "prompt": "03 类型：真人口播讲解、达人居家实测、多人剧情或手持产品展示镜头",
        "keywords": "",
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


_BUILTIN_TAG_SCHEMA_VERSION = 10


def _sync_legacy_builtin_tags(saved: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    """Migrate legacy preset tags cleanly to the exact 14-element dictionary while preserving non-builtin custom tags."""
    has_v5 = any(int(item.get("schema_v") or 1) >= _BUILTIN_TAG_SCHEMA_VERSION for item in saved)
    if has_v5:
        return saved, False
    # Replace all legacy builtin tags with the clean 14-element set
    migrated = [dict(item, schema_v=_BUILTIN_TAG_SCHEMA_VERSION) for item in DEFAULT_PRESET_TAGS]
    existing_names = {item["tag"] for item in migrated}
    for item in saved:
        if not item.get("builtin", True) and item.get("tag") not in existing_names:
            migrated.append(item)
    return migrated, True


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
    ("品类PK", re.compile(r"不要再买|别再买|千万别用|别再用|不要用.{0,5}(?:眼霜|气垫|干?散粉|粉底|面霜|水乳|洁面|面膜|素颜霜|定妆)|不用(?:眼霜|气垫|干?散粉|粉底|遮瑕)|(?:眼霜|干?散粉|气垫)留给|不能天天敷|但油敷|不是普通|不如一滴油|和普通.{0,6}不一样")),
    ("机制", re.compile(r"拍[0-9一二两三四五]+[单瓶盒件]|拍[0-9一]发[0-9一二三四五六七八九十]+|到手[0-9一二两三四五]+|只要\s*[0-9]+|再?送你?[0-9一二两三四五]+|买.{0,3}送|两位数|大几百|一片才|折下来|礼盒礼袋|专属福利|特批|趁活动|赶紧.{0,2}冲")),
    ("USP", re.compile(r"核心成分|添加了|含有|加入了|[内內]含|进口植物油|发酵原液|麦角硫因|真空包装|锁鲜|高活性|360度|冰感滚珠|冰冰凉凉|亲油不亲水|三效合一|多效合一|一抹清爽|吸收快")),
    ("权威背书", re.compile(r"大品牌|值得信赖|明星|演员.{0,6}推荐|代言人|娱乐圈|检测报告|专利|特证")),
    ("痛点", re.compile(r"怕.{0,4}老|断崖式.{0,2}老|很显老|分泌.{0,4}变少|踩.{0,2}太多坑|瞎折腾|不会保养|起皮|暗沉|垮脸|松弛|凹陷|下垂")),
    ("情绪", re.compile(r"今年[3456]\d|除了贵|挑不出.{0,3}缺点|我就说.{0,6}偏不听|没人能拒绝|爱惨了|最勾魂")),
    ("人群", re.compile(r"[2345][05]岁|40\+|30\+|这个年纪|懒得护肤|没时间.{0,3}的用它|干皮|油皮|敏皮|熬夜党|宝妈")),
    ("需求", re.compile(r"同龄人|年轻好几岁|想要素颜|以油养肤|以油养眼|养好状态")),
)


def predict_script_tag_from_text(
    text: str,
    golden_quote: str = "",
    scene_index: int = 1,
    total_scenes: int = 10
) -> Optional[str]:
    """
    Hybrid 14-element script tagger (100% local Qwen3.5-0.8B):
      1. High-precision regex + 14-element keyword dictionary match.
      2. Local Qwen3.5-0.8B single-step semantic classification across all 8 script elements.
    """
    combined = f"{golden_quote or ''} {text or ''}".strip()
    if not combined:
        return None

    all_tags = get_tag_dictionary()
    script_tags = [t for t in all_tags if t.get("category") == "script"]
    available_script_names = {t.get("tag") for t in script_tags}

    # Tier 1: Weighted keyword + regex scoring (最小内核 & 品类PK get slight priority on ties)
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

    # Tier 2: Local Qwen3.5-0.8B single-step semantic classification
    if len(combined) >= 5:
        try:
            from .text_referee import classify_script_tag_semantic
            sem_tag = classify_script_tag_semantic(combined, min_prob=0.38)
            if sem_tag and (not available_script_names or sem_tag in available_script_names):
                return sem_tag
        except Exception:
            pass

    return None


_OFFER_HOLD_RE = re.compile(r"双十一|大促|618|周年庆|到手[0-9一二两三四五]+|送你?[0-9一二两三四五]+|买正装|试用装|礼盒|拍[0-9一二两三四五]+单")


_SUPER_EFFECT_TEXT_RE = re.compile(
    r"水光|紧致|透亮|提亮|细腻|饱满|弹嫩|回弹|淡纹|抗皱|素颜|对比|看我现在的脸|鸡蛋|白净|平滑|变嫩|年轻好几岁"
)
_EXPERIMENT_TEXT_RE = re.compile(
    r"实验|实测|测试|乳化|碎纸屑|橘子皮|吸油纸|碘伏|试纸|水分仪|粘腻度|抗氧化"
)


def _resolve_visual_tag_with_text(
    preds: List[Tuple[str, float]],
    combined_text: str,
) -> Optional[str]:
    """Calibrate visual element tag with explicit spoken visual cues and high-bar gating for rare visual elements."""
    if not preds:
        return None
    visual_tag = preds[0][0]
    visual_prob = preds[0][1]
    prob_map = {tag: prob for tag, prob in preds}
    sanitized_text = (combined_text or "").replace("不加一滴水", "").replace("一滴水都", "")

    # High-bar gate for 超级效果
    if visual_tag == "超级效果":
        has_effect_cue = bool(_SUPER_EFFECT_TEXT_RE.search(sanitized_text))
        is_pain_line = bool(re.search(r"显老|细纹|干纹|暗沉|起皮|不会保养|垮脸|凹陷|眼霜", sanitized_text))
        if is_pain_line or (not has_effect_cue and visual_prob < 0.72):
            for alt_tag, alt_prob in preds[1:]:
                if alt_tag not in ("超级效果", "实验") and alt_prob >= 0.08:
                    visual_tag = alt_tag
                    visual_prob = alt_prob
                    break

    # High-bar gate for 实验: only true A-vs-B comparison tests (not ordinary oil-pouring/ingredient visuals)
    if visual_tag == "实验":
        has_exp_cue = bool(_EXPERIMENT_TEXT_RE.search(sanitized_text))
        if not has_exp_cue and visual_prob < 0.72:
            for alt_tag, alt_prob in preds[1:]:
                if alt_tag not in ("实验", "超级效果") and alt_prob >= 0.08:
                    visual_tag = alt_tag
                    visual_prob = alt_prob
                    break

    if not sanitized_text:
        return visual_tag

    # Offer/bundle guard: hands holding closed bottles/boxes should prefer 特征 over 实验
    if visual_tag == "实验" and _OFFER_HOLD_RE.search(sanitized_text):
        if prob_map.get("特征", 0.0) >= 0.12:
            return "特征"

    strong_visual_cues = (
        ("同框", ("@明星", "明星", "演员", "梳妆台", "代言人", "大牌同框"), 0.0),
        ("实验", ("实验", "实测", "测试", "乳化", "碎纸屑", "橘子皮", "吸油纸", "碘伏", "水分仪"), 0.05),
        ("符号动作", ("涂抹", "按压上脸", "搓热", "刮痧", "按摩板", "滚珠", "推开", "冰冰凉凉", "不用复杂手法", "上眼感受", "按摩", "spa"), 0.04),
        ("超级效果", ("左右对比", "分屏对比", "使用前后", "看我现在的脸", "透亮了不少", "细腻肌肤", "提亮紧致"), 0.05),
    )
    for target_tag, cues, min_support in strong_visual_cues:
        if any(c in sanitized_text for c in cues):
            target_prob = prob_map.get(target_tag, 0.0)
            if visual_tag == target_tag:
                return visual_tag
            if visual_prob < 0.78 and target_prob >= min_support:
                return target_tag

    return visual_tag


def _strip_leading_emoji(tag: str) -> str:
    """Strip leading emoji/symbol prefix so Qwen3.5 matches clean Chinese tag names."""
    return re.sub(r"^[^\u4e00-\u9fffA-Za-z0-9]+", "", (tag or "").strip()).strip()


_QWEN35_BUILTIN_VISUAL_DESCRIPTIONS: Dict[str, str] = {
    "产品展示": "人手里拿着护肤品/化妆品瓶子、粉饼盒或礼盒对着镜头展示，或桌面产品静物/满屏产品堆头特写",
    "效果质地": "滴管滴出精华液体、倒出油液/膏体/泡沫/粉质在手背或器皿上的微距质地特写（非往脸上涂）",
    "符号动作": "人拿着眼油滚珠/滴管/粉扑/粉饼/刮痧板正在往脸上或眼周涂抹按压上妆，或手在指尖滚动滚珠头、拉开冰箱拿产品",
    "实验": "一好一坏同台对比实测实验（如碎纸屑测粘腻度、吸油纸测油腻、烧杯清水乳化对比、PH试纸或水分仪数值检测）",
    "同框": "背景梳妆台/货架摆满多瓶金色大牌化妆品，或画面左上角有明星圆形画中画/@推荐标签/多人同框",
    "特征": "电商商城价格红圈截图、满屏金币/礼花特效、大字报醒目花字卡片或专利检测证书展示",
    "超级效果": "左右或上下分屏前后效果对比图，或纯局部水光反光/无瑕磨皮皮肤微距（无手持瓶子、无皱眉）",
    "类型": "多人对话情景剧、双人访谈采访、走播街拍或有明确剧情演绎的多人互动画面",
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

    # Hidden generic talking-head / empty B-roll distractor so ordinary single-person talking-head
    # frames do NOT get spammed with a generic visual tag like "类型".
    bg_ch = letters[idx]
    letter_to_tag[bg_ch] = "_bg_生活空镜"
    prompt_lines.append(f"{bg_ch}. 普通单人面对镜头说话讲解、日常居家自拍、或无产品特写的普通生活空镜")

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
    # Suppress generic talking-head / empty B-roll when distractor wins cleanly
    if letter_to_tag.get(ranked[0][0]) == "_bg_生活空镜" and ranked[0][1] >= 0.35:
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
            # Never append low-signal generic "类型" on top of a specific script tag
            if not (script_tag and visual_tag == "类型"):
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
        raw_txt = (sc.get("text") or "").strip()
        ocr_txt = (sc.get("ocr_subtitle") or "").strip()
        merged_txt = raw_txt if (not ocr_txt or ocr_txt in raw_txt) else f"{raw_txt} {ocr_txt}".strip()
        pred_tags = predict_tags_for_scene(
            frame_path=sc.get("frame_path"),
            gif_path=sc.get("gif_path") or sc.get("webp_path"),
            text=merged_txt,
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

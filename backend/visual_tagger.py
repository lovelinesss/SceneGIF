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
        "keywords": "以油养肤,以油养眼,用油养眼,用油养肤,养好状态,素颜出门,不用粉底,不黄不垮,年轻好几岁,稳超同龄人,比同龄人,变白,变嫩,好皮肤",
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
        "prompt": "05 痛点：扎心痛点金句或肌肤焦虑问题（暗沉蜡黄/衰老起皮/卡粉/泪沟眼袋眼纹/凹陷下垂/踩坑）",
        "keywords": "细纹,干纹,眼纹,眼袋,黑眼圈,法令纹,松弛,松垮,垮脸,脸垮,垮到,暗沉,暗黄,蜡黄,卡粉,浮粉,脱妆,泛红,敏红,干痒,肿痛,显老,老态,衰老,断崖式,皱纹,凹陷,泪沟,大括号,顽固,眼周问题,干巴,裂口,生疼,紧绷,油腻,糊一脸,吃不进去,吸收不了,油膜感,踩坑,踩了太多坑,假油,拔干,起皮,纹纹路路,下垂,疙疙瘩瘩,瞎折腾,不会保养,疲惫,长斑,毛孔粗大",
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
        "prompt": "08 USP：明确讲到核心成分、独家配方或专研专利科技（无成分或独家技术不标）",
        "keywords": "核心成分,有效成分,专利成分,独家成分,大牌成分,贵妇成分,独家配方,独家技术,独家科技,独家专利,专研,自研,发酵原液,玻色因,麦角硫因,PDRN,胜肽,多肽,微肽,重组胶原,胶原蛋白,烟酰胺,角鲨烷,神经酰胺,玻尿酸,透明质酸,视黄醇,A醇,熊果苷,传明酸,虾青素,依克多因,二裂酵母,白松露,孢子油,皂苷,真空锁鲜,锁鲜工艺,高活性,微囊包裹,冷萃工艺,冻干技术,亲油不亲水",
        "builtin": True,
    },
    {
        "tag": "机制",
        "category": "script",
        "prompt": "价格对比、买赠福利、赠品礼盒与直播间专属活动机制",
        "keywords": "买一送,送正装,送旅行装,再送你,拍1发,拍一发,拍两瓶,拍1套,拍一套,到手,大几百,大几千,两位数,只要,一片才,半价,全场,一折,0元,零元,带回家,成本价,秒杀,礼盒礼袋,周年庆,双十一,双十二,618,宠粉,福利,专属福利,特批,立减,优惠,优惠券,机制,趁活动,直播间,赶紧冲,够用好久",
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
        "keywords": "除了贵,挑不出缺点,太白了,没人能拒绝,我就说,偏不听,后悔,真香,爱惨了,离谱,绝了,听我的,别怪我,居然,没想到,竟然,终于,千万别,智商税,非常惊喜,太惊喜,太惊艳,真心推荐,舍不得,太合适",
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
        "tag": "使用动作",
        "category": "visual",
        "prompt": "使用动作：上脸/眼周/手部涂抹推开、按压轻拍、滚珠打圈、刮痧提拉或冰敷等使用动作（自动细化为脸部/眼部/手部等使用动作）",
        "keywords": "涂抹,推开,搓热,按压上脸,刮痧,按摩板,滚珠,冰敷,铺开,开箱,撕开,拍打,提拉",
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


_BUILTIN_TAG_SCHEMA_VERSION = 14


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


_STRICT_USP_RE = re.compile(
    r"核心成分|有效成分|专利成分|独家成分|大牌成分|贵妇成分|"
    r"独家(?:配方|技术|科技|工艺|专利|专研)|专研(?:成分|配方|技术|科技)|自研(?:成分|技术|科技)|专利(?:技术|工艺|配方)|核心(?:技术|科技|工艺)|"
    r"(?:添加了|加入了|[内內]含|含有|复配).{0,12}(?:成分|精华|原液|精粹|提取物|胜肽|多肽|微肽|玻色因|麦角硫因|胶原|烟酰胺|角鲨烷|神经酰胺|玻尿酸|视黄醇|A醇|植物油|精油|酵母|松露|酸|肽|素)|"
    r"发酵原液|麦角硫因|玻色因|PDRN|胜肽|多肽|微肽|烟酰胺|角鲨烷|神经酰胺|重组胶原|胶原蛋白|玻尿酸|透明质酸|视黄醇|A醇|熊果苷|传明酸|虾青素|依克多因|二裂酵母|白松露|孢子油|皂苷|雪松.{0,4}(?:油|精粹|提取)|山参.{0,4}(?:油|精粹|提取)|"
    r"进口植物油|真空包装|真空锁鲜|锁鲜工艺|高活性|微囊包裹|超临界|冷萃工艺|冻干技术|亲油不亲水"
)

_SCRIPT_REGEX_RULES: Tuple[Tuple[str, re.Pattern], ...] = (
    ("品类PK", re.compile(r"不要再买|别再买|千万别用|别再用|不要用.{0,5}(?:眼霜|气垫|干?散粉|粉底|面霜|水乳|洁面|面膜|素颜霜|定妆)|不用(?:眼霜|气垫|干?散粉|粉底|遮瑕)|(?:眼霜|干?散粉|气垫)留给|不能天天敷|但油敷|不是普通|不如一滴油|和普通.{0,6}不一样")),
    ("机制", re.compile(r"拍[0-9一二两三四五]+[单瓶盒件]|拍[0-9一]发[0-9一二三四五六七八九十]+|到手[0-9一二两三四五]+|只要\s*[0-9]+|再?送你?[0-9一二两三四五]+|买.{0,3}送|两位数|大几[百千]|一片才|折下来|全场.{0,3}折|[0零]元.{0,4}带回家|第二[瓶件盒]|礼盒礼袋|专属福利|特批|趁活动|赶紧.{0,2}冲")),
    ("USP", _STRICT_USP_RE),
    ("权威背书", re.compile(r"大品牌|值得信赖|明星|演员.{0,6}推荐|代言人|娱乐圈|检测报告|专利|特证|老国货")),
    ("痛点", re.compile(r"怕.{0,4}老|断崖式.{0,2}老|很显老|分泌.{0,4}变少|踩.{0,2}太多坑|瞎折腾|不会保养|起皮|暗沉|垮脸|脸又?垮|垮到|松弛|松垮|凹陷|下垂|泪沟|眼袋|眼纹|法令纹|大括号|顽固|干痒|敏红|肿痛|眼周.{0,2}问题")),
    ("情绪", re.compile(r"今年[3456]\d|除了贵|挑不出.{0,3}缺点|我就说.{0,6}偏不听|没人能拒绝|爱惨了|最勾魂|怀疑.{0,2}智商税|非常惊喜")),
    ("人群", re.compile(r"[2345][05]岁|40\+|30\+|这个年纪|懒得护肤|没时间.{0,3}的用它|干皮|油皮|敏皮|熬夜党|宝妈")),
    ("需求", re.compile(r"同龄人|年轻好几岁|想要素颜|以油养肤|以油养眼|养好状态")),
)


_NEGATED_PAIN_RE = re.compile(
    r"(?:不那么容易|不容易|不会|不再|不|没|告别|远离|摆脱|改善|抚平|淡化)(?:显老|衰老|松垮|松弛|垮脸|脸垮|暗沉|暗黄|蜡黄|卡粉|浮粉|脱妆|起皮|下垂|眼纹|细纹|干纹|泪沟|眼袋|法令纹|油腻|拔干|敏红|干痒)"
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
    # Strip negated pain expressions (e.g. '不容易衰老', '不松不垮') before scoring 痛点
    pain_safe_text = _NEGATED_PAIN_RE.sub("", combined)
    pain_safe_text = re.sub(r"不松不垮|不黄不垮|不垮不松", "", pain_safe_text)

    all_tags = get_tag_dictionary()
    script_tags = [t for t in all_tags if t.get("category") == "script"]
    available_script_names = {t.get("tag") for t in script_tags}

    # Tier 1: Weighted keyword + regex scoring
    best_tag = None
    best_score = 0
    for item in script_tags:
        tag_name = item["tag"]
        target_text = pain_safe_text if tag_name == "痛点" else combined
        kws = [k.strip() for k in (item.get("keywords") or "").split(",") if k.strip()]
        score = sum(1 for k in kws if k in target_text)
        for rx_tag, rx in _SCRIPT_REGEX_RULES:
            if rx_tag == tag_name and rx.search(target_text):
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
            if sem_tag == "USP" and not _STRICT_USP_RE.search(combined):
                sem_tag = None
            if sem_tag and (not available_script_names or sem_tag in available_script_names):
                return sem_tag
        except Exception:
            pass

    return None


_OFFER_HOLD_RE = re.compile(r"双十一|大促|618|周年庆|到手[0-9一二两三四五]+|送你?[0-9一二两三四五]+|买正装|试用装|礼盒|拍[0-9一二两三四五]+单")


_SUPER_EFFECT_TEXT_RE = re.compile(
    r"水光|紧致|透亮|提亮|细腻|饱满|弹嫩|回弹|淡纹|抗皱|素颜|对比|看我现在的脸|鸡蛋|白净|平滑|变嫩|年轻好几岁|惊艳"
)
_PAIN_VISUAL_TEXT_RE = re.compile(
    r"显老|细纹|干纹|眼纹|泪沟|眼袋|法令纹|大括号|暗沉|起皮|不会保养|垮脸|脸又?垮|垮到|松垮|凹陷|下垂|衰老|顽固|变成这样|老态|眼周.{0,2}问题|这样的"
)
_EXPERIMENT_TEXT_RE = re.compile(
    r"实验|实测|测试|乳化|碎纸屑|橘子皮|吸油纸|碘伏|试纸|水分仪|粘腻度|抗氧化"
)


_TEXTURE_VISUAL_TEXT_RE = re.compile(
    r"质地|流动|滴管|拉丝|膏体|泡沫|粉质|浓度|融进|倒出|滴出|水感|精华液|油珠"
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

    # Pure-visual high-bar gates (ZERO text inspection!)
    if visual_tag == "痛点":
        # 痛点 belongs strictly to script category; drop if returned by legacy CLIP path
        fallback_tag = None
        for alt_tag, alt_prob in preds[1:]:
            if alt_tag not in ("痛点", "实验", "超级效果") and alt_prob >= 0.28:
                fallback_tag = alt_tag
                break
        visual_tag = fallback_tag
        if visual_tag is None:
            return None

    # High-bar pure-visual gate for 超级效果 (true split-screen before/after or radiant bare-skin closeup)
    if visual_tag == "超级效果" and visual_prob < 0.72:
        fallback_tag = None
        for alt_tag, alt_prob in preds[1:]:
            if alt_tag not in ("超级效果", "实验", "痛点") and alt_prob >= 0.30:
                fallback_tag = alt_tag
                break
        visual_tag = fallback_tag
        if visual_tag is None:
            return None

    # High-bar pure-visual gate for 实验 (true A-vs-B comparison prop test)
    if visual_tag == "实验" and visual_prob < 0.78:
        fallback_tag = None
        for alt_tag, alt_prob in preds[1:]:
            if alt_tag not in ("实验", "超级效果", "痛点") and alt_prob >= 0.32:
                fallback_tag = alt_tag
                break
        visual_tag = fallback_tag
        if visual_tag is None:
            return None

    # Guard against closed bottles / faces being labeled 效果质地 when liquid isn't clearly pouring/dripping out
    # STRICT RULE: Visual tags NEVER inspect or depend on spoken/OCR text!
    promoted_from_texture = False
    if visual_tag == "效果质地":
        prod_prob = prob_map.get("产品展示", 0.0)
        act_prob = prob_map.get("使用动作", 0.0)
        # Closed transparent/golden bottles in hand often score moderate 效果质地 + strong runner-up 产品展示
        if visual_prob < 0.72 and prod_prob >= 0.22:
            visual_tag = "产品展示"
            visual_prob = prod_prob
            promoted_from_texture = True
        elif visual_prob < 0.52:
            for alt_tag, alt_prob in preds[1:]:
                if alt_tag in ("产品展示", "使用动作") and alt_prob >= visual_prob - 0.22:
                    visual_tag = alt_tag
                    visual_prob = alt_prob
                    promoted_from_texture = True
                    break
            else:
                if prod_prob < 0.12 and act_prob < 0.25:
                    return None

    # Guard against low-confidence 产品展示 fallback on meme / cartoon / fire-text / talking-head frames
    if visual_tag == "产品展示" and visual_prob < 0.34 and not promoted_from_texture:
        return None

    return visual_tag


def _strip_leading_emoji(tag: str) -> str:
    """Strip leading emoji/symbol prefix so Qwen3.5 matches clean Chinese tag names."""
    return re.sub(r"^[^\u4e00-\u9fffA-Za-z0-9]+", "", (tag or "").strip()).strip()


_QWEN35_BUILTIN_VISUAL_DESCRIPTIONS: Dict[str, str] = {
    "产品展示": "手里拿着瓶子、礼盒开箱、试用装、按摩板或桌面产品堆头静物展示",
    "效果质地": "微距倒出或滴出流动精油、精华液、膏体、泡沫，或手臂涂开大片质地",
    "使用动作": "人正往脸上、眼周或手臂皮肤上涂抹、轻拍、滚涂或用刮痧板按摩护肤",
    "超级效果": "左右或上下分屏前后对比图，或纯水光紧致无瑕好皮肤近景",
    "实验": "明显道具对比实测实验（碎纸屑、吸油纸、烧杯清水乳化或仪器测数值）",
    "特征": "满屏金币礼花特效画面或检测报告证书原件特写",
    "同框": "梳妆台摆满多款大牌瓶罐，或明星画中画/多人拼图同框画面",
}

_USAGE_ACTION_PART_CHOICES: Tuple[Tuple[str, str, str], ...] = (
    ("A", "脸部使用动作", "人脸、脸颊、额头或下颌线出镜，正在往脸上涂抹、轻拍、滚涂、捏脸或刮痧按摩护肤"),
    ("B", "眼部使用动作", "画面局部特写眼睛、眼周、眼袋或眼角，滴管/滚珠/手指正直接接触眼周皮肤（摸脸颊或下颌线不选此项）"),
    ("C", "手部使用动作", "一只手正在往另一只手臂或手背皮肤上涂抹推开护肤品"),
    ("D", "颈部使用动作", "脖子、颈部或锁骨皮肤特写，正在涂抹或提拉颈部"),
    ("E", "唇部使用动作", "嘴唇特写，正在涂抹唇膏、唇釉或口红"),
    ("F", "产品展示", "手里只是拿着瓶子、礼盒、试用装、赠品、按摩板、礼袋展示，或双手打开礼盒/拆包装/拿瓶摇晃，没有往皮肤上涂抹"),
    ("G", "_bg_生活空镜", "人物只是面对镜头说话、比心、自拍合影或拥抱，没有拿护肤品往皮肤上涂抹"),
)


def _load_gif_video_frames(gif_path: Optional[str], num_frames: int = 3) -> Optional[List[Image.Image]]:
    """Sample evenly-spaced RGB frames (start/mid/end) from an animated GIF/WebP for lightweight video tagging."""
    if not gif_path or not os.path.exists(gif_path):
        return None
    try:
        with Image.open(gif_path) as im:
            n_frames = int(getattr(im, "n_frames", 1) or 1)
            if n_frames < 2:
                return None
            count = max(2, min(num_frames, n_frames))
            idxs = [int(round(k * (n_frames - 1) / max(1, count - 1))) for k in range(count)]
            frames: List[Image.Image] = []
            for f_idx in idxs:
                im.seek(f_idx)
                frames.append(im.convert("RGB").copy())
            return frames if len(frames) >= 2 else None
    except Exception as e:
        logger.debug(f"Failed to sample GIF frames from {gif_path}: {e}")
        return None


def _encode_scene_media_qwen35(
    engine,
    frame_path: Optional[str] = None,
    gif_path: Optional[str] = None,
    num_frames: int = 3,
) -> Optional[Tuple[np.ndarray, int, int, int, bool]]:
    """
    Encode scene media into Qwen3.5 visual features once (reused across main visual tag + body-part refinement).
    Prefers 3-frame native video from `gif_path` (`max_side=192`, lightweight ~0.9s/scene) when animated;
    falls back to static `frame_path`.
    Returns `(vid_features, grid_t, llm_h, llm_w, is_video)`.
    """
    gif_frames = _load_gif_video_frames(gif_path, num_frames=num_frames)
    if gif_frames:
        vid_feats, gt, lh, lw = engine.encode_video_frames(gif_frames, max_side=256)
        return vid_feats, gt, lh, lw, True

    candidate = frame_path if (frame_path and os.path.exists(frame_path)) else gif_path
    if not candidate or not os.path.exists(candidate):
        return None
    with Image.open(candidate) as im:
        vid_feats, gt, lh, lw = engine.encode_video_frames([im.convert("RGB")], max_side=256)
    return vid_feats, gt, lh, lw, False


def _refine_usage_action_part_qwen35(
    engine,
    encoded_media: Optional[Tuple[np.ndarray, int, int, int, bool]],
) -> Optional[str]:
    """
    Ultra-fast (~0.2s) 1-step PURE-VISUAL body-part refinement reusing already-encoded video features
    whenever a scene is tagged as `使用动作` (e.g., 脸部使用动作 / 眼部使用动作 / 手部使用动作).
    NEVER reads spoken or OCR text! Also rejects false positives (unboxing/holding -> 产品展示,
    pure talking-head/selfie/hug -> None).
    """
    if engine is None or encoded_media is None:
        return "使用动作"
    vid_feats, gt, lh, lw, _is_video = encoded_media
    choices = [ch for ch, _, _ in _USAGE_ACTION_PART_CHOICES]
    ch_to_label = {ch: label for ch, label, _ in _USAGE_ACTION_PART_CHOICES}
    prompt_lines = [
        "忽略画面文字，只看实际拍到的动作，最符合哪一项（只选最准确的一个字母）：",
        *[f"{ch}. {desc}" for ch, _, desc in _USAGE_ACTION_PART_CHOICES],
    ]
    prompt = "\n".join(prompt_lines)
    try:
        ranked = engine.classify_encoded_video_choices(
            vid_feats, gt, lh, lw, prompt, choices, assistant_prefix="答案："
        )
    except Exception as e:
        logger.debug(f"Usage action body-part refinement failed: {e}")
        return "使用动作"

    if not ranked:
        return "使用动作"
    prob_map = {ch_to_label[ch]: prob for ch, prob in ranked if ch in ch_to_label}
    best_label = ch_to_label.get(ranked[0][0], "使用动作")
    best_prob = float(ranked[0][1])

    # Pure talking-head / selfie / couple hug / finger-heart -> suppress false action tag
    bg_prob = prob_map.get("_bg_生活空镜", 0.0)
    if best_label == "_bg_生活空镜" or (bg_prob >= 0.28 and bg_prob >= best_prob - 0.12):
        return None

    # Guard against hands merely holding a bag / bottle / box / massage board or unboxing -> 产品展示
    prod_disp_prob = prob_map.get("产品展示", 0.0)
    if best_label == "产品展示":
        return "产品展示"
    if best_label in ("手部使用动作", "使用动作") and prod_disp_prob >= best_prob - 0.14:
        return "产品展示"

    # Guard against jawline / cheek touches being misclassified as 眼部使用动作 when 脸部 is close
    if best_label == "眼部使用动作":
        face_prob = prob_map.get("脸部使用动作", 0.0)
        if best_prob < 0.52 and face_prob >= 0.22:
            return "脸部使用动作"

    if best_prob < 0.25:
        return None
    return best_label


def _ask_debiased_binary_qwen35(
    engine,
    vis_cache_ctx: Tuple[int, int, Dict[str, np.ndarray]],
    yes_desc: str,
    no_desc: str,
    threshold: float = 0.50,
    low_b: Optional[float] = None,
    high_b: Optional[float] = None,
) -> Tuple[bool, float]:
    """
    Fast position-debiased pure-visual binary probe reusing prefilled visual KV/DeltaNet cache.
    Runs `(A=no, B=yes)` first so 0.8B's Option-A prior acts as a clean de-saturated filter:
    - If `p_ba` is clearly below `low_b` or above `high_b`, returns immediately in 1 short cached pass.
    - Only in the narrow borderline gray zone does it run `(A=yes, B=no)` as an exact debiased tie-breaker.
    """
    pre_len, next_pos, prefix_cache = vis_cache_ctx
    p_ba_map = dict(
        engine.classify_from_video_cache(
            pre_len,
            next_pos,
            prefix_cache,
            f"A. {no_desc}\nB. {yes_desc}",
            ["A", "B"],
            assistant_prefix="答案：",
        )
    )
    p_ba = float(p_ba_map.get("B", 0.0))
    if low_b is not None and p_ba <= low_b:
        return False, p_ba
    if high_b is not None and p_ba >= high_b:
        return True, max(p_ba, threshold)

    p_ab_map = dict(
        engine.classify_from_video_cache(
            pre_len,
            next_pos,
            prefix_cache,
            f"A. {yes_desc}\nB. {no_desc}",
            ["A", "B"],
            assistant_prefix="答案：",
        )
    )
    p_avg = 0.5 * (float(p_ab_map.get("A", 0.0)) + p_ba)
    return p_avg >= threshold, p_avg


def _refine_face_action_part_qwen35(
    engine,
    vis_cache_ctx: Tuple[int, int, Dict[str, np.ndarray]],
) -> str:
    """Position-debiased pure-visual eye vs face check once real facial application is confirmed."""
    is_eye, _ = _ask_debiased_binary_qwen35(
        engine,
        vis_cache_ctx,
        "画面局部紧贴特写眼睛、眼袋或眼下皮肤，滚珠、滴管或手指正专门涂抹眼周",
        "画面展示的是整张脸、脸颊、额头、下颌线，或双手涂抹全脸护肤（不是局部眼周特写）",
        threshold=0.72,
        low_b=0.38,
        high_b=0.58,
    )
    if is_eye:
        return "眼部使用动作"
    return "脸部使用动作"


def _ask_debiased_binary_qwen35_gpu(
    gpu_engine,
    img_b64s: List[str],
    yes_desc: str,
    no_desc: str,
    threshold: float = 0.50,
    low_b: Optional[float] = None,
    high_b: Optional[float] = None,
) -> Tuple[bool, float]:
    """
    Fast position-debiased pure-visual binary probe on `llama-server` GPU (Metal / Vulkan).
    Runs `(A=no, B=yes)` first and exits in 1 pass (~110ms) outside the narrow gray zone.
    """
    p_ba_map = dict(
        gpu_engine.classify_image_choices(
            img_b64s,
            f"A. {no_desc}\nB. {yes_desc}",
            ["A", "B"],
            shared_prefix="忽略画面文字。\n",
            assistant_prefix="答案：",
        )
    )
    p_ba = float(p_ba_map.get("B", 0.0))
    if low_b is not None and p_ba <= low_b:
        return False, p_ba
    if high_b is not None and p_ba >= high_b:
        return True, max(p_ba, threshold)

    p_ab_map = dict(
        gpu_engine.classify_image_choices(
            img_b64s,
            f"A. {yes_desc}\nB. {no_desc}",
            ["A", "B"],
            shared_prefix="忽略画面文字。\n",
            assistant_prefix="答案：",
        )
    )
    p_avg = 0.5 * (float(p_ab_map.get("A", 0.0)) + p_ba)
    return p_avg >= threshold, p_avg


def _predict_visual_tag_qwen35_gpu(
    image_path: Optional[str] = None,
    gif_path: Optional[str] = None,
) -> Optional[List[Tuple[str, float]]]:
    """
    GPU-first pure-visual hierarchical decision tree on `Qwen3.5-0.8B` GGUF (`llama-server`
    Apple Metal / Windows Vulkan). Thresholds calibrated across 68 real multi-brand scenes.
    Returns `None` if GPU backend is unavailable/failed so caller seamlessly falls back to ONNX CPU.
    """
    try:
        from .local_qwen35_gpu import (
            encode_scene_frames_b64,
            get_qwen35_gpu_engine,
            is_qwen35_gpu_available,
        )
    except Exception:
        return None
    if not is_qwen35_gpu_available():
        return None
    gpu_engine = get_qwen35_gpu_engine()
    if gpu_engine is None or not gpu_engine.has_vision():
        return None

    img_b64s = encode_scene_frames_b64(frame_path=image_path, gif_path=gif_path, num_frames=3, max_side=256)
    if not img_b64s:
        return []

    try:
        # Branch root: clear close-up real human face? (calibrated: non-face <=0.35 vs face >=0.42)
        is_face, _ = _ask_debiased_binary_qwen35_gpu(
            gpu_engine,
            img_b64s,
            "画面里有清晰近景的真人女性或人物脸部特写",
            "画面里没有真人脸部近景（例如只有手、瓶子、礼盒、奥特曼卡通、远景或纯背景特效）",
            threshold=0.42,
            low_b=0.26,
            high_b=0.46,
        )

        if is_face:
            # Real close-up face branch: actively applying skincare vs talking/holding (<=0.47 vs >=0.51)
            is_apply, p_apply = _ask_debiased_binary_qwen35_gpu(
                gpu_engine,
                img_b64s,
                "真人正用手或工具直接接触皮肤涂抹、轻拍、滚涂或刮痧护肤",
                "没有往皮肤涂抹护肤（只是手拿瓶子、开礼盒、拿按摩板、说话或无护肤动作）",
                threshold=0.49,
                low_b=0.28,
                high_b=0.45,
            )
            if is_apply:
                # Close-up eye area vs full-face applying (<=0.50 vs >=0.54)
                is_eye, _ = _ask_debiased_binary_qwen35_gpu(
                    gpu_engine,
                    img_b64s,
                    "画面局部紧贴特写眼睛、眼袋或眼下皮肤，滚珠、滴管或手指正专门涂抹眼周",
                    "画面展示的是整张脸、脸颊、额头、下颌线，或双手涂抹全脸护肤（不是局部眼周特写）",
                    threshold=0.52,
                    low_b=0.26,
                    high_b=0.46,
                )
                return [("眼部使用动作" if is_eye else "脸部使用动作", p_apply)]

            # Face visible without active application: holding/showing product vs pure talking/selfie
            is_prod, p_prod = _ask_debiased_binary_qwen35_gpu(
                gpu_engine,
                img_b64s,
                "画面里有实体护肤品瓶子、礼盒包装、试用装或白色刮痧按摩板",
                "画面里完全没有实体护肤品或包装盒（例如奥特曼卡通、纯火焰背景、纯人脸或风景）",
                threshold=0.40,
                low_b=0.25,
                high_b=0.42,
            )
            if is_prod:
                return [("产品展示", p_prod)]
            return []

        # No close-up face branch: genuine pouring/dripping oil or large smeared texture (<=0.51 vs >=0.60)
        is_tex, p_tex = _ask_debiased_binary_qwen35_gpu(
            gpu_engine,
            img_b64s,
            "清楚看到倒出流动的液体精油，或手臂皮肤上大面积抹开的白色面霜油液质地",
            "没有流出液体也没有大片涂开质地（只是闭口瓶子、礼盒或普通人物画面）",
            threshold=0.56,
            low_b=0.36,
            high_b=0.46,
        )
        if is_tex:
            return [("效果质地", p_tex)]

        # Concrete skincare product/box/unboxing/massage-board vs non-product/meme/empty B-roll (<=0.39 vs >=0.40)
        is_prod, p_prod = _ask_debiased_binary_qwen35_gpu(
            gpu_engine,
            img_b64s,
            "画面里有实体护肤品瓶子、礼盒包装、试用装或白色刮痧按摩板",
            "画面里完全没有实体护肤品或包装盒（例如奥特曼卡通、纯火焰背景、纯人脸或风景）",
            threshold=0.395,
            low_b=0.28,
            high_b=0.42,
        )
        if is_prod:
            return [("产品展示", p_prod)]
        return []
    except Exception as e:
        logger.warning(f"Qwen3.5 GPU visual tagging failed on {gif_path or image_path}, falling back to ONNX CPU: {e}")
        return None


def _predict_visual_tag_qwen35(
    image_path: Optional[str] = None,
    top_k: int = 3,
    gif_path: Optional[str] = None,
    return_encoded: bool = False,
):
    """
    Pure-local, pure-visual hierarchical decision tree on Qwen3.5-0.8B:
      - Prefers GPU (`llama-server` Apple Metal / Windows Vulkan): ~2.5-3x faster & ~18x lower CPU load.
      - Transparently falls back to ONNX Runtime CPU with KV/DeltaNet prefix cache if GPU is unavailable.
      - NEVER reads or references spoken/OCR text!
    """
    gpu_out = _predict_visual_tag_qwen35_gpu(image_path=image_path, gif_path=gif_path)
    if gpu_out is not None:
        return (gpu_out, None) if return_encoded else gpu_out

    try:
        from .local_qwen35 import get_qwen35_engine, is_qwen35_available
    except Exception:
        return (None, None) if return_encoded else None
    if not is_qwen35_available():
        return (None, None) if return_encoded else None
    engine = get_qwen35_engine()
    if engine is None or not engine.has_vision():
        return (None, None) if return_encoded else None

    try:
        encoded = _encode_scene_media_qwen35(engine, frame_path=image_path, gif_path=gif_path, num_frames=3)
    except Exception as e:
        logger.warning(f"Qwen3.5 media encoding failed on {gif_path or image_path}: {e}")
        return (None, None) if return_encoded else None
    if encoded is None:
        return ([], None) if return_encoded else []

    vid_feats, gt, lh, lw, _is_video = encoded
    try:
        vis_cache_ctx = engine.prefill_encoded_video_cache(
            vid_feats, gt, lh, lw, shared_prefix="忽略画面文字。\n"
        )

        # Branch root: Is a clear close-up real human face present? (clean B/A gap: <=0.08 vs >=0.34)
        is_face, _ = _ask_debiased_binary_qwen35(
            engine,
            vis_cache_ctx,
            "画面里有清晰近景的真人女性或人物脸部特写",
            "画面里没有真人脸部近景（例如只有手、瓶子、礼盒、奥特曼卡通、远景或纯背景特效）",
            threshold=0.45,
            low_b=0.14,
            high_b=0.32,
        )

        if is_face:
            # Real close-up face branch: actively applying skincare to skin vs talking/holding/posing
            is_apply, p_apply = _ask_debiased_binary_qwen35(
                engine,
                vis_cache_ctx,
                "真人正用手或工具直接接触皮肤涂抹、轻拍、滚涂或刮痧护肤",
                "没有往皮肤涂抹护肤（只是手拿瓶子、开礼盒、拿按摩板、说话或无护肤动作）",
                threshold=0.61,
                low_b=0.34,
                high_b=0.52,
            )
            if is_apply:
                part_tag = _refine_face_action_part_qwen35(engine, vis_cache_ctx)
                out = [(part_tag, p_apply)]
                return (out, encoded) if return_encoded else out

            # Face visible without active application: check if holding/displaying product vs pure talking/selfie
            is_prod, p_prod = _ask_debiased_binary_qwen35(
                engine,
                vis_cache_ctx,
                "画面里有实体护肤品瓶子、礼盒包装、试用装或白色刮痧按摩板",
                "画面里完全没有实体护肤品或包装盒（例如奥特曼卡通、纯火焰背景、纯人脸或风景）",
                threshold=0.54,
                low_b=0.22,
                high_b=0.42,
            )
            if is_prod:
                out = [("产品展示", p_prod)]
                return (out, encoded) if return_encoded else out
            return ([], encoded) if return_encoded else []

        # No close-up face branch: NEVER outputs face/eye/lip/neck action, and NEVER mislabels unboxing as hand action!
        # Step 2B: Genuine pouring/dripping oil or large smeared cream/oil texture on skin?
        is_tex, p_tex = _ask_debiased_binary_qwen35(
            engine,
            vis_cache_ctx,
            "清楚看到倒出流动的液体精油，或手臂皮肤上大面积抹开的白色面霜油液质地",
            "没有流出液体也没有大片涂开质地（只是闭口瓶子、礼盒或普通人物画面）",
            threshold=0.70,
            low_b=0.36,
            high_b=0.62,
        )
        if is_tex:
            out = [("效果质地", p_tex)]
            return (out, encoded) if return_encoded else out

        # Step 3B: Concrete skincare product/box/unboxing/massage-board vs meme/fire-effect/empty B-roll
        is_prod, p_prod = _ask_debiased_binary_qwen35(
            engine,
            vis_cache_ctx,
            "画面里有实体护肤品瓶子、礼盒包装、试用装或白色刮痧按摩板",
            "画面里完全没有实体护肤品或包装盒（例如奥特曼卡通、纯火焰背景、纯人脸或风景）",
            threshold=0.44,
            low_b=0.16,
            high_b=0.34,
        )
        if is_prod:
            out = [("产品展示", p_prod)]
            return (out, encoded) if return_encoded else out
        return ([], encoded) if return_encoded else []
    except Exception as e:
        logger.warning(f"Qwen3.5 debiased visual classification failed on {gif_path or image_path}: {e}")
        return (None, None) if return_encoded else None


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
    local Qwen3.5-0.8B (GPU Metal/Vulkan preferred, automatic ONNX CPU fallback).
    """
    if not image_path or not os.path.exists(image_path):
        return ""
    prompt = "用简短的一句话描述这张图里的画面内容。"

    # 1. GPU fast path (Apple Metal / Windows Vulkan)
    try:
        from .local_qwen35_gpu import get_qwen35_gpu_engine, is_qwen35_gpu_available
        if is_qwen35_gpu_available():
            gpu_eng = get_qwen35_gpu_engine()
            if gpu_eng is not None and gpu_eng.has_vision():
                raw = gpu_eng.generate_vision(image_path, prompt, max_new_tokens=44, max_side=320)
                if raw:
                    return _clean_visual_desc_text(raw)
    except Exception as e:
        logger.warning(f"Qwen3.5 GPU visual description failed on {image_path}, falling back to CPU: {e}")

    # 2. ONNX CPU fallback
    try:
        from .local_qwen35 import get_qwen35_engine, is_qwen35_available
    except Exception:
        return ""
    if not is_qwen35_available():
        return ""
    engine = get_qwen35_engine()
    if engine is None or not engine.has_vision():
        return ""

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
            except InterruptedError:
                raise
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


def split_tags_by_category(tags_str: str) -> Tuple[List[str], List[str]]:
    """
    Split a comma-separated tags string into `(visual_tags, script_tags)` strictly by tag dictionary category.
    All `*使用动作` refined labels belong to `visual_tags`; unknown custom tags default to `visual_tags`
    unless explicitly marked `category == 'script'`.
    """
    raw = str(tags_str or "").strip()
    if not raw:
        return [], []
    # Also gracefully parse already-labeled strings like "画面：产品展示\n文案：机制"
    visual_list: List[str] = []
    script_list: List[str] = []
    if "画面：" in raw or "文案：" in raw:
        for line in raw.splitlines():
            ln = line.strip()
            if ln.startswith("画面："):
                for t in re.split(r"[,，、]+", ln[3:]):
                    t = t.strip()
                    if t and t not in visual_list:
                        visual_list.append(t)
            elif ln.startswith("文案："):
                for t in re.split(r"[,，、]+", ln[3:]):
                    t = t.strip()
                    if t and t not in script_list:
                        script_list.append(t)
        return visual_list, script_list

    cat_map: Dict[str, str] = {}
    try:
        for item in get_tag_dictionary():
            name = (item.get("tag") or "").strip()
            if name:
                cat_map[name] = item.get("category") or "visual"
    except Exception:
        pass
    for item in DEFAULT_PRESET_TAGS:
        name = (item.get("tag") or "").strip()
        if name and name not in cat_map:
            cat_map[name] = item.get("category") or "visual"

    for part in re.split(r"[,，]+", raw):
        t = part.strip()
        if not t:
            continue
        clean_t = _strip_leading_emoji(t)
        cat = cat_map.get(t) or cat_map.get(clean_t)
        if not cat:
            if "使用动作" in clean_t:
                cat = "visual"
            elif clean_t in ("需求", "人群", "痛点", "场景", "品类PK", "USP", "机制", "权威背书", "情绪"):
                cat = "script"
            else:
                cat = "visual"
        if cat == "script":
            if t not in script_list:
                script_list.append(t)
        else:
            if t not in visual_list:
                visual_list.append(t)
    return visual_list, script_list


def format_tags_for_table(tags_str: str) -> str:
    """
    Format scene tags into a clean single-column labeled string for Excel/report cells:
      画面：产品展示
      文案：机制
    """
    visual_tags, script_tags = split_tags_by_category(tags_str)
    lines: List[str] = []
    if visual_tags:
        lines.append(f"画面：{'、'.join(visual_tags)}")
    if script_tags:
        lines.append(f"文案：{'、'.join(script_tags)}")
    return "\n".join(lines)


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
    Predict cleanly decoupled tags:
    - Visual tag: 100% PURE VISUAL (NEVER reads or references spoken/OCR text!).
    - Script tag: 100% PURE TEXT semantics (from ASR/OCR script only).
    """
    selected: List[str] = []

    # 1. PURE VISUAL prediction (3-frame Qwen3.5-0.8B -> static frame / CLIP fallback; ZERO text passed!)
    media_candidate = frame_path if (frame_path and os.path.exists(frame_path)) else gif_path
    has_gif = bool(gif_path and os.path.exists(gif_path))
    visual_tag = None
    if fav_type != "quote" and (has_gif or (media_candidate and os.path.exists(media_candidate))):
        preds, encoded_media = _predict_visual_tag_qwen35(
            image_path=frame_path,
            top_k=3,
            gif_path=gif_path,
            return_encoded=True,
        )
        if preds is None:
            if media_candidate and os.path.exists(media_candidate):
                preds = _ClipEngine.predict_visual_tag(media_candidate, top_k=3)
            else:
                preds = []
            visual_tag = _resolve_visual_tag_with_text(preds, "")
        else:
            # Qwen3.5 hierarchical debiased tree already returns the final calibrated visual tag
            visual_tag = preds[0][0] if preds else None
        if visual_tag == "使用动作" and encoded_media is not None:
            try:
                from .local_qwen35 import get_qwen35_engine
                visual_tag = _refine_usage_action_part_qwen35(get_qwen35_engine(), encoded_media)
            except Exception as e:
                logger.debug(f"Skip usage-action body-part refinement: {e}")

    # 2. PURE SCRIPT prediction from spoken/OCR text only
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
    elif fav_type == "quote":
        if script_tag:
            selected.append(script_tag)
    else:
        if visual_tag:
            selected.append(visual_tag)
        if script_tag and script_tag not in selected:
            selected.append(script_tag)

    return ", ".join(selected)


def tag_scenes_batch(
    scenes: List[Dict[str, Any]],
    force: bool = False,
    progress_callback=None,
    enable_visual: bool = True,
) -> int:
    """
    Run AI visual + script auto-tagging across a list of scene dicts in-place.
    When `enable_visual=False`, skips visual model inference completely and only assigns
    lightweight rule-based script tags (if spoken text exists).
    Returns the number of scenes with non-empty assigned tags.
    """
    if not scenes:
        return 0
    total = len(scenes)
    updated = 0
    fav_mode = "all" if enable_visual else "quote"
    for idx, sc in enumerate(scenes):
        if progress_callback:
            try:
                progress_callback(idx + 1, total)
            except InterruptedError:
                raise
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
            fav_type=fav_mode
        )
        if pred_tags or force:
            sc["tags"] = pred_tags
            if pred_tags:
                updated += 1
    return updated

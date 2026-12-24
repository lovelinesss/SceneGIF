"""
Baidu PP-OCRv5 Dual-Band Subtitle Extractor & ASR-OCR Homophone Corrector.
Uses rapidocr_onnxruntime (preferring bundled PP-OCRv5 det_mobile + rec_server ONNX, falling
back to built-in PP-OCRv3) to recognize both Lower Subtitle Track (62%~87%)
and Upper Subtitle Track (16%~32%) when bottom is occupied by product displays,
automatically filters out product packaging text / corner tags / persistent watermarks,
and fuses OCR subtitles with ASR speech to fix brand names and homophone errors.
"""
import os
import re
import sys
import logging
from pathlib import Path
from difflib import SequenceMatcher
from typing import List, Dict, Optional, Tuple
import numpy as np

logger = logging.getLogger(__name__)

try:
    import cv2
    from rapidocr_onnxruntime import RapidOCR
except Exception as e:
    cv2 = None
    RapidOCR = None
    logger.warning(f"RapidOCR or OpenCV not available: {e}")

try:
    from PIL import Image, ImageSequence
except Exception:
    Image = None
    ImageSequence = None

try:
    from pypinyin import lazy_pinyin, pinyin as _pypinyin_heteronym, Style as _PinyinStyle
except Exception:
    lazy_pinyin = None
    _pypinyin_heteronym = None
    _PinyinStyle = None

# Singleton OCR engine so model weights are loaded only once in memory
_ocr_engine = None


def _resolve_ocr_model_paths(prefer_mobile: bool = True) -> Tuple[Optional[str], Optional[str]]:
    """
    Locate bundled PP-OCRv6 / PP-OCRv5 ONNX models across dev and PyInstaller runtimes.
    Priority:
      1. PP-OCRv6 golden combo (`PP-OCRv6_det_tiny.onnx` + `PP-OCRv6_rec_small.onnx`, ~22 MB,
         14% faster than PP-OCRv5 mobile with significantly higher subtitle accuracy)
      2. PP-OCRv6 small pair (`PP-OCRv6_det_small.onnx` + `PP-OCRv6_rec_small.onnx`)
      3. Legacy PP-OCRv5 fallback (`ch_PP-OCRv5_det_mobile.onnx` + `rec_mobile` / `rec_server`)
    """
    candidates: List[Path] = []
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        candidates.append(Path(env_root) / "models" / "ocr")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).parent
        candidates.append(exe_dir / "models" / "ocr")
        candidates.append(exe_dir / "_internal" / "models" / "ocr")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "models" / "ocr")
    candidates.append(Path(__file__).resolve().parent.parent / "models" / "ocr")

    for ocr_dir in candidates:
        v6_rec = ocr_dir / "PP-OCRv6_rec_small.onnx"
        if v6_rec.is_file():
            for v6_det_name in ("PP-OCRv6_det_tiny.onnx", "PP-OCRv6_det_small.onnx"):
                v6_det = ocr_dir / v6_det_name
                if v6_det.is_file():
                    return str(v6_det), str(v6_rec)

    rec_order = (
        ("ch_PP-OCRv5_rec_mobile.onnx", "ch_PP-OCRv5_rec_server.onnx")
        if prefer_mobile
        else ("ch_PP-OCRv5_rec_server.onnx", "ch_PP-OCRv5_rec_mobile.onnx")
    )
    for ocr_dir in candidates:
        det_path = ocr_dir / "ch_PP-OCRv5_det_mobile.onnx"
        if not det_path.is_file():
            continue
        for rec_name in rec_order:
            rec_path = ocr_dir / rec_name
            if rec_path.is_file():
                return str(det_path), str(rec_path)
    return None, None


def get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None and RapidOCR is not None:
        try:
            det_path, rec_path = _resolve_ocr_model_paths()
            from .utils import get_system_hardware_profile
            _hw = get_system_hardware_profile()
            _ai_threads = int(_hw["ai_threads"])
            _ram_gb = float(_hw.get("ram_gb", 0.0) or 0.0)
            # On >=24GB RAM systems (e.g. 32GB/64GB Windows workstations), enabling the ONNX CPU
            # memory arena eliminates Windows heap-lock contention during PP-OCRv5 rec_server crops.
            # On 8GB/16GB laptops, keep it OFF to avoid arena ballooning & swap thrashing mid-video.
            _use_arena = _ram_gb >= 24.0

            # Auto-detect DirectML GPU acceleration if onnxruntime-directml is installed on Windows
            _use_dml = False
            try:
                import onnxruntime as _ort
                if "DmlExecutionProvider" in (_ort.get_available_providers() or []):
                    _use_dml = True
            except Exception:
                _use_dml = False

            # Enforce ONNX Runtime session options AFTER RapidOCR initializes them.
            # Critical: rapidocr_onnxruntime 1.4.x (`_init_sess_opts`) and 1.3.x (`__init__`) both
            # hardcode `sess_opt.enable_cpu_mem_arena = False` right after `SessionOptions()`, which
            # silently overwrote our earlier SessionOptions monkey-patch. Wrapping `_init_sess_opts`
            # (1.4.x) AND `InferenceSession` (1.3.x fallback) guarantees 100% enforcement on all versions.
            def _apply_ort_tuning(so):
                if so is None:
                    return so
                so.intra_op_num_threads = _ai_threads
                so.inter_op_num_threads = 1
                so.enable_cpu_mem_arena = _use_arena
                if _use_dml:
                    # DirectML requires sequential execution & disabled mem pattern
                    so.enable_mem_pattern = False
                try:
                    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
                    so.add_session_config_entry("session.inter_op.allow_spinning", "0")
                except Exception:
                    pass
                return so

            _ro_target = None
            _ort_cls = None
            _orig_init_sess_opts = None
            _orig_infer_session = None
            for _mod_name in (
                "rapidocr_onnxruntime.utils.infer_engine",
                "rapidocr_onnxruntime.utils",
            ):
                try:
                    import importlib
                    _mod = importlib.import_module(_mod_name)
                    if hasattr(_mod, "OrtInferSession"):
                        _ro_target = _mod
                        _ort_cls = _mod.OrtInferSession
                        break
                except Exception:
                    continue

            if _ort_cls is not None and hasattr(_ort_cls, "_init_sess_opts"):
                _orig_init_sess_opts = _ort_cls._init_sess_opts

                @staticmethod
                def _patched_init_sess_opts(config):
                    so = _orig_init_sess_opts(config)
                    return _apply_ort_tuning(so)

                _ort_cls._init_sess_opts = _patched_init_sess_opts

            if _ro_target is not None and hasattr(_ro_target, "InferenceSession"):
                _orig_infer_session = _ro_target.InferenceSession

                def _patched_infer_session(model_path, sess_options=None, *args, **kwargs):
                    if sess_options is not None:
                        _apply_ort_tuning(sess_options)
                    return _orig_infer_session(model_path, sess_options=sess_options, *args, **kwargs)

                _ro_target.InferenceSession = _patched_infer_session

            _extra_kwargs = {}
            if _use_dml:
                _extra_kwargs["use_dml"] = True
            else:
                _extra_kwargs["intra_op_num_threads"] = _ai_threads
                _extra_kwargs["inter_op_num_threads"] = 1

            try:
                if det_path and rec_path:
                    _ocr_engine = RapidOCR(
                        det_model_path=det_path,
                        rec_model_path=rec_path,
                        use_angle_cls=False,
                        det_limit_type="max",
                        det_limit_side_len=640,
                        **_extra_kwargs,
                    )
                    _ver_tag = "PP-OCRv6" if "PP-OCRv6" in Path(rec_path).name else "PP-OCRv5"
                    _model_desc = f"{_ver_tag} ({Path(det_path).name} + {Path(rec_path).name}) from {Path(rec_path).parent}"
                else:
                    _ocr_engine = RapidOCR(
                        use_angle_cls=False,
                        det_limit_type="max",
                        det_limit_side_len=640,
                        **_extra_kwargs,
                    )
                    _model_desc = "default bundled models"

                # Verify and log the ACTUAL live ONNX session options & providers so patches never fail silently
                _verified_info = ""
                try:
                    _tr = getattr(_ocr_engine, "text_rec", None) or getattr(_ocr_engine, "text_recognizer", None)
                    _rec_sess = (
                        getattr(getattr(_tr, "infer", None), "session", None)
                        or getattr(getattr(_tr, "session", None), "session", None)
                    )
                    if _rec_sess is not None:
                        _actual_providers = _rec_sess.get_providers()
                        _actual_so = _rec_sess.get_session_options()
                        _verified_info = (
                            f" | verified rec session: providers={_actual_providers}, "
                            f"arena={_actual_so.enable_cpu_mem_arena}, "
                            f"intra_threads={_actual_so.intra_op_num_threads}, "
                            f"inter_threads={_actual_so.inter_op_num_threads}"
                        )
                except Exception:
                    pass
                logger.info(
                    f"Initialized RapidOCR ({_model_desc}, det_limit=640, "
                    f"requested_threads={_ai_threads}, requested_arena={_use_arena}, dml={_use_dml}){_verified_info}"
                )
            finally:
                if _ort_cls is not None and _orig_init_sess_opts is not None:
                    _ort_cls._init_sess_opts = _orig_init_sess_opts
                if _ro_target is not None and _orig_infer_session is not None:
                    _ro_target.InferenceSession = _orig_infer_session
        except Exception as e:
            logger.error(f"Failed to initialize RapidOCR engine: {e}")
    return _ocr_engine


def unload_ocr_engine() -> bool:
    """Release cached RapidOCR ONNX sessions from RAM when idle."""
    global _ocr_engine
    if _ocr_engine is None:
        return False
    _ocr_engine = None
    logger.info("Unloaded RapidOCR engine from memory.")
    return True


# Patterns that indicate disclaimers, watermarks, or fixed ad banners rather than spoken subtitles
NON_SUBTITLE_PATTERNS = [
    r"因人而[异量具养]",
    r"实[际医]使用效[果集]",
    r"以直[播指][间回]为准",
    r"具体价格及赠品",
    r"仅供参考",
    r"具体以实际为准",
    r"^\*+",
    r"指的是[:：]",
    r"广告",
    r"^(产品|品名|名称|规格|净含量|型号|色号|备案号|批准文号)[:：\s]",
    r"^[¥￥+]\s*\d+",
    r"^@\S+",
]

# Number mapping for Chinese-Arabic numeral normalization in pinyin matching
_CN_NUM_MAP = {
    "0": "零", "1": "一", "2": "二", "3": "三", "4": "四",
    "5": "五", "6": "六", "7": "七", "8": "八", "9": "九",
}


def _normalize_for_dedup(text: str) -> str:
    """Normalize text for deduplication and static watermark comparison."""
    if not text:
        return ""
    return re.sub(r"[\s\W_]+", "", text).lower()


def _numeral_spoken_variants(num_str: str) -> List[str]:
    """Generate natural Chinese spoken variants for integer/decimal digits (e.g. '399' -> ['三百九十九', '三九九'])."""
    if not num_str:
        return []
    if "." in num_str:
        parts = num_str.split(".", 1)
        left_vars = _numeral_spoken_variants(parts[0]) or [_CN_NUM_MAP.get(c, c) for c in parts[0]]
        right_str = "".join(_CN_NUM_MAP.get(c, c) for c in parts[1])
        out = []
        for lv in left_vars:
            out.append(f"{lv}点{right_str}")
        return out

    digits = [int(c) for c in num_str if c.isdigit()]
    n = len(digits)
    if n == 0:
        return []
    if n == 1:
        v = _CN_NUM_MAP.get(str(digits[0]), str(digits[0]))
        return ["二", "两"] if digits[0] == 2 else [v]

    variants: List[str] = []
    if n == 2:
        d1, d2 = digits
        c1, c2 = _CN_NUM_MAP[str(d1)], _CN_NUM_MAP[str(d2)]
        if d1 == 1:
            variants.append("十" + ("" if d2 == 0 else c2))
            variants.append("一十" + ("" if d2 == 0 else c2))
        else:
            variants.append(c1 + "十" + ("" if d2 == 0 else c2))
            variants.append(c1 + c2)
    elif n == 3:
        d1, d2, d3 = digits
        heads = ["两", "二"] if d1 == 2 else [_CN_NUM_MAP[str(d1)]]
        c2, c3 = _CN_NUM_MAP[str(d2)], _CN_NUM_MAP[str(d3)]
        for h in heads:
            if d2 == 0 and d3 == 0:
                variants.append(f"{h}百")
            elif d2 == 0:
                variants.append(f"{h}百零{c3}")
                variants.append(f"{h}零{c3}")
            elif d3 == 0:
                variants.append(f"{h}百{c2}十")
                variants.append(f"{h}百{c2}")
            else:
                variants.append(f"{h}百{c2}十{c3}")
                variants.append(f"{h}百{c2}{c3}")
            # Colloquial digit-by-digit reading common in livestream pricing (e.g. '399' -> '三九九')
            variants.append(f"{h}{c2}{c3}")
    elif n == 4:
        d1, d2, d3, d4 = digits
        heads = ["两", "二"] if d1 == 2 else [_CN_NUM_MAP[str(d1)]]
        for h in heads:
            if d2 == 0 and d3 == 0 and d4 == 0:
                variants.append(f"{h}千")
            else:
                rest_3 = _numeral_spoken_variants(num_str[1:])
                if d2 == 0:
                    variants.append(f"{h}千零" + rest_3[0].lstrip("零") if rest_3 else f"{h}千")
                elif rest_3:
                    variants.append(f"{h}千{rest_3[0]}")
            variants.append(h + "".join(_CN_NUM_MAP[str(x)] for x in digits[1:]))
    else:
        variants.append("".join(_CN_NUM_MAP.get(c, c) for c in num_str))

    # Deduplicate keeping proper unit-bearing numerals (百/千/十) before digit-by-digit readings so canonical normalization picks '两百' over '两零零'
    seen = set()
    uniq = []
    for v in sorted(variants, key=lambda x: (any(u in x for u in "十百千万亿"), len(x)), reverse=True):
        if v and v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


_CN_NUM_CHAR_CLASS = "零一二两三四五六七八九十百千万亿"


def _sub_with_map(
    s: str,
    starts: List[int],
    ends: List[int],
    pattern: str,
    repl_str: str,
) -> Tuple[str, List[int], List[int]]:
    """Apply literal replacement for `pattern` in `s` while mapping each output char back to its original [start, end)."""
    matches = list(re.finditer(pattern, s))
    if not matches:
        return s, starts, ends
    out_chars: List[str] = []
    out_starts: List[int] = []
    out_ends: List[int] = []
    pos = 0
    for m in matches:
        a, b = m.span()
        if a > pos:
            out_chars.append(s[pos:a])
            out_starts.extend(starts[pos:a])
            out_ends.extend(ends[pos:a])
        orig_a = starts[a] if a < len(starts) else (ends[-1] if ends else 0)
        orig_b = ends[b - 1] if b > a and b - 1 < len(ends) else orig_a
        for ch in repl_str:
            out_chars.append(ch)
            out_starts.append(orig_a)
            out_ends.append(orig_b)
        pos = b
    if pos < len(s):
        out_chars.append(s[pos:])
        out_starts.extend(starts[pos:])
        out_ends.extend(ends[pos:])
    return "".join(out_chars), out_starts, out_ends


def _align_asr_numerals_with_map(asr_text: str, ocr_text: str) -> Tuple[str, List[int], List[int]]:
    """Replace spoken numbers in `asr_text` with `ocr_text`'s digit forms, tracking original char spans."""
    if not asr_text or not ocr_text:
        starts = list(range(len(asr_text or "")))
        ends = [i + 1 for i in starts]
        return asr_text, starts, ends
    out = asr_text
    starts = list(range(len(out)))
    ends = [i + 1 for i in starts]
    # 0. Percentage values (e.g. OCR '85.71%' vs ASR '百分之八十五点七一' or '百分之八十五点七')
    for m in re.finditer(r"(\d+(?:\.\d+)?)%", ocr_text):
        raw_num = m.group(1)
        pct_str = m.group(0)
        cand_nums = [raw_num]
        if "." in raw_num and len(raw_num.split(".", 1)[1]) >= 2:
            cand_nums.append(raw_num[:-1])
        for n_str in cand_nums:
            for cn_var in _numeral_spoken_variants(n_str):
                pat = f"百分之{cn_var}"
                if cn_var and pat in out:
                    out, starts, ends = _sub_with_map(out, starts, ends, re.escape(pat), pct_str)
    # 1. Decimals and >=2-digit numbers (e.g. 6.0, 12, 200, 399), respecting Chinese numeral boundaries
    for m in re.finditer(r"(\d+\.\d+|\d{2,})", ocr_text):
        num_str = m.group(1)
        for cn_var in _numeral_spoken_variants(num_str):
            if not cn_var or cn_var not in out:
                continue
            trail_guard = r"(?![零一二两三四五六七八九十])" if cn_var[-1] in "十百千万亿" else ""
            out, starts, ends = _sub_with_map(
                out,
                starts,
                ends,
                rf"(?<![{_CN_NUM_CHAR_CLASS}]){re.escape(cn_var)}{trail_guard}",
                num_str,
            )
    # 1b. Plus-suffix numbers (e.g. OCR '35+' vs ASR '35加' / '三十五加')
    for m in re.finditer(r"(\d+)\+", ocr_text):
        num_str = m.group(1)
        plus_str = m.group(0)
        for num_var in [num_str, *_numeral_spoken_variants(num_str)]:
            if num_var and f"{num_var}加" in out:
                out, starts, ends = _sub_with_map(
                    out,
                    starts,
                    ends,
                    rf"(?<![{_CN_NUM_CHAR_CLASS}\d]){re.escape(num_var)}加(?![\d{_CN_NUM_CHAR_CLASS}])",
                    plus_str,
                )
    # 2. Single-digit 1-9 followed by a CJK classifier/unit (e.g. OCR '2瓶' vs ASR '两瓶', '5年' vs '五年')
    for m in re.finditer(r"(?<!\d)([1-9])([年月日周天点倍代瓶盒片支袋套块元折分秒次个位款])", ocr_text):
        digit, unit = m.group(1), m.group(2)
        cn_opts = ("两", "二") if digit == "2" else (_CN_NUM_MAP[digit],)
        for cn_d in cn_opts:
            pat = f"{cn_d}{unit}"
            if pat in out:
                out, starts, ends = _sub_with_map(out, starts, ends, re.escape(pat), f"{digit}{unit}")
    return out, starts, ends


def _align_asr_numerals_to_ocr(asr_text: str, ocr_text: str) -> str:
    """Replace Chinese spoken numbers in `asr_text` with digits when `ocr_text` uses those exact digits."""
    return _align_asr_numerals_with_map(asr_text, ocr_text)[0]


def _normalize_numerals_to_cn(text: str) -> str:
    """Convert numbers like 11 -> 十一, 25 -> 二十五, 399 -> 三百九十九, 4.0 -> 四点零 for phonetic comparison."""
    if not text:
        return ""
    s = re.sub(r"(\d+\.\d+|\d{2,})", lambda m: (_numeral_spoken_variants(m.group(1)) or [m.group(1)])[0], text)
    for k, v in _CN_NUM_MAP.items():
        s = s.replace(k, v)
    return s


def _normalize_syllable(s: str) -> str:
    """Normalize a single Mandarin pinyin syllable for homophone & near-homophone comparison."""
    s = s.lower().strip()
    if s.startswith("zh"):
        s = "z" + s[2:]
    elif s.startswith("ch"):
        s = "c" + s[2:]
    elif s.startswith("sh"):
        s = "s" + s[2:]
    elif s.startswith("l"):
        s = "n" + s[1:]
    elif s.startswith("f") and s.endswith("u"):
        s = "h" + s[1:]
    if s.endswith("ing"):
        s = s[:-3] + "in"
    elif s.endswith("eng"):
        s = s[:-3] + "en"
    elif s.endswith("ang"):
        s = s[:-3] + "an"
    return s


def _char_phonetic_compatible(ch_asr: str, ch_ocr: str) -> bool:
    """
    Check if two characters at the SAME position are homophones or near-homophones.
    Prevents OCR stroke misreads (like '手' shou -> '丰' feng or '湿' shi -> '温' wen) from overwriting correct ASR audio!
    """
    if ch_asr == ch_ocr:
        return True
    if ch_asr.isascii() and ch_ocr.isascii():
        a, o = ch_asr.lower(), ch_ocr.lower()
        if a == o:
            return True
        # Common ASR letter confusions inside brand acronyms (e.g. DPTP -> DPDP)
        return (a, o) in {("t", "d"), ("d", "t")}

    if lazy_pinyin is None:
        return False

    # Support CJK <-> spoken ASCII letter equivalence (e.g. '低' di <-> 'D', '维' wei <-> 'V')
    _LETTER_SYLLABLE = {
        "b": "bi", "c": "xi", "d": "di", "g": "ji", "k": "kei",
        "m": "ai", "n": "en", "p": "pi", "t": "ti", "v": "wei", "z": "zi",
    }
    if ch_asr.isascii() or ch_ocr.isascii():
        if ch_asr.isascii() and "\u4e00" <= ch_ocr <= "\u9fff":
            l_py = _LETTER_SYLLABLE.get(ch_asr.lower())
            c_py = _normalize_syllable(lazy_pinyin(ch_ocr)[0])
            return l_py == c_py
        if ch_ocr.isascii() and "\u4e00" <= ch_asr <= "\u9fff":
            l_py = _LETTER_SYLLABLE.get(ch_ocr.lower())
            c_py = _normalize_syllable(lazy_pinyin(ch_asr)[0])
            return l_py == c_py
        return False

    raw_py1 = lazy_pinyin(ch_asr)[0].lower()
    raw_py2 = lazy_pinyin(ch_ocr)[0].lower()
    py1 = _normalize_syllable(raw_py1)
    py2 = _normalize_syllable(raw_py2)
    if py1 == py2:
        return True

    # Retroflex equivalence (zh/ch/sh only) with identical final (e.g. 妆/霜, 直/持, 时/持; avoids 层 ceng / 整 zheng)
    if (
        raw_py1[:2] in ("zh", "ch", "sh")
        and raw_py2[:2] in ("zh", "ch", "sh")
        and len(py1) > 1
        and py1[1:] == py2[1:]
    ):
        return True

    # Palatal equivalence (j/q/x only) with identical final (e.g. 静/清, 泉/轩, 洗/齐)
    if (
        raw_py1[:1] in ("j", "q", "x")
        and raw_py2[:1] in ("j", "q", "x")
        and len(py1) > 1
        and py1[1:] == py2[1:]
    ):
        return True

    # Common Mandarin near-homophone confusions in ASR
    near_pairs = {
        ("fu", "hu"), ("hu", "fu"),
        ("po", "bo"), ("bo", "po"),
        ("po", "bu"), ("bu", "po"),
        ("pe", "be"), ("be", "pe"),
        ("xi", "qi"), ("qi", "xi"),
        ("jiu", "jiao"), ("jiao", "jiu"),
        ("ni", "nin"), ("nin", "ni"),
        ("ha", "han"), ("han", "ha"),
    }
    if (py1, py2) in near_pairs:
        return True
    return False


def _to_fuzzy_pinyin(text: str) -> List[str]:
    """Convert Chinese/mixed text to normalized fuzzy pinyin syllables."""
    norm_text = _normalize_numerals_to_cn(text)
    norm_text = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", norm_text).lower()
    if not norm_text:
        return []
    if lazy_pinyin is None:
        return list(norm_text)
    return [_normalize_syllable(s) for s in lazy_pinyin(norm_text)]


def _is_non_subtitle_noise(text: str) -> bool:
    """Return True if text looks like a disclaimer, product bottle code, or watermark."""
    t = text.strip()
    if not t:
        return True
    if not re.search(r"[\u4e00-\u9fff]", t):
        return True
    clean_cjk = re.findall(r"[\u4e00-\u9fff]", t)
    if len(clean_cjk) <= 1 and len(t) <= 2:
        return True
    for pat in NON_SUBTITLE_PATTERNS:
        if re.search(pat, t, flags=re.IGNORECASE):
            return True
    return False


def _merge_same_line_boxes(raw_items: List[Dict], img_w: float, img_h: float) -> List[Dict]:
    """
    Merge horizontally adjacent text boxes that sit on the same subtitle line
    (e.g. '4.0' + '版本还加了' -> '4.0版本还加了'), then compute their combined cx, cy, bh.
    """
    if not raw_items:
        return []
    # Sort by vertical center cy, then by left x
    sorted_items = sorted(raw_items, key=lambda b: (b["cy"], b["x_min"]))
    lines: List[List[Dict]] = []
    for item in sorted_items:
        placed = False
        for line in lines:
            avg_cy = sum(x["cy"] for x in line) / len(line)
            # Same horizontal line if vertical centers are within 2.4% of frame height,
            # horizontal gap < 14% of frame width, and similar font size (blocks tiny bottle labels)
            last_x_max = max(x["x_max"] for x in line)
            bh_ratio = max(item["bh"], line[0]["bh"]) / max(1e-6, min(item["bh"], line[0]["bh"]))
            if abs(item["cy"] - avg_cy) <= 0.024 and (item["x_min"] - last_x_max) <= 0.14 and bh_ratio <= 1.65:
                line.append(item)
                placed = True
                break
        if not placed:
            lines.append([item])

    merged = []
    for line in lines:
        line.sort(key=lambda x: x["x_min"])
        combined_text = "".join(x["text"] for x in line).strip()
        x_min = min(x["x_min"] for x in line)
        x_max = max(x["x_max"] for x in line)
        y_min = min(x["y_min"] for x in line)
        y_max = max(x["y_max"] for x in line)
        cx = (x_min + x_max) / 2.0
        cy = (y_min + y_max) / 2.0
        bh = max(x["bh"] for x in line)
        conf = sum(x["conf"] for x in line) / len(line)
        merged.append({
            "text": combined_text,
            "conf": conf,
            "cx": cx,
            "cy": cy,
            "bh": bh,
        })
    return merged


def _crop_text_fingerprint(crop_img: np.ndarray) -> Optional[np.ndarray]:
    """Tiny 24x96 grayscale fingerprint of a detected subtitle box crop for rec-dedup."""
    if crop_img is None or cv2 is None or crop_img.size == 0:
        return None
    gray = cv2.cvtColor(crop_img, cv2.COLOR_BGR2GRAY) if crop_img.ndim == 3 else crop_img
    return cv2.resize(gray, (96, 24), interpolation=cv2.INTER_AREA)


def _run_ocr_prefiltered(
    ocr_engine,
    ocr_input: np.ndarray,
    full_w: int,
    full_h: int,
    x0: int,
    y0: int,
    inv_scale: float,
    max_bh: float,
    center_only: bool,
    rec_cache: Optional[List[Tuple[np.ndarray, Tuple[str, float]]]] = None,
):
    """
    Run PP-OCRv5 detector first, discard tiny/edge/out-of-range boxes BEFORE invoking
    the heavier SVTR recognizer, reuse cached rec results for identical subtitle box crops
    within the same scene (even when background video moves), and batch-recognize new crops.
    """
    if (
        hasattr(ocr_engine, "text_detector")
        and hasattr(ocr_engine, "text_recognizer")
        and hasattr(ocr_engine, "get_crop_img_list")
        and hasattr(ocr_engine, "sorted_boxes")
        and getattr(ocr_engine, "use_text_det", True)
    ):
        ih, iw = ocr_input.shape[:2]
        w_h_ratio = getattr(ocr_engine, "width_height_ratio", -1)
        use_limit_ratio = (w_h_ratio != -1) and (iw / float(max(ih, 1)) > w_h_ratio)
        if ih > getattr(ocr_engine, "min_height", 30) and not use_limit_ratio:
            dt_boxes, _ = ocr_engine.text_detector(ocr_input)
            if dt_boxes is None or len(dt_boxes) < 1:
                return []
            dt_boxes = ocr_engine.sorted_boxes(dt_boxes)

            kept_boxes = []
            for box in dt_boxes:
                bx_min = (x0 + float(min(p[0] for p in box)) * inv_scale) / float(full_w)
                bx_max = (x0 + float(max(p[0] for p in box)) * inv_scale) / float(full_w)
                bh = (abs(float(box[2][1]) - float(box[0][1])) * inv_scale) / float(full_h)
                bw = bx_max - bx_min
                if bh < 0.018 or bh > max_bh:
                    continue
                # Skip vertical sidebar watermarks (much taller than wide) and far-edge corner tags
                if center_only:
                    if bx_max < 0.24 or bx_min > 0.76:
                        continue
                    if bw > 0 and (bh * full_h) > (bw * full_w) * 1.9:
                        continue
                kept_boxes.append(box)

            if not kept_boxes:
                return []

            img_crop_list = ocr_engine.get_crop_img_list(ocr_input, kept_boxes)
            rec_res: List[Optional[Tuple[str, float]]] = [None] * len(img_crop_list)
            to_rec_indices: List[int] = []
            to_rec_crops: List[np.ndarray] = []
            crop_fps: List[Optional[np.ndarray]] = []

            for i, crop_im in enumerate(img_crop_list):
                fp = _crop_text_fingerprint(crop_im)
                crop_fps.append(fp)
                matched = None
                if rec_cache is not None and fp is not None:
                    for cached_fp, cached_rec in rec_cache:
                        if float(cached_rec[1]) < 0.90:
                            continue
                        d = cv2.absdiff(fp, cached_fp)
                        if float(np.mean(d)) < 4.5 and float(np.percentile(d, 95)) < 18.0:
                            matched = cached_rec
                            break
                if matched is not None:
                    rec_res[i] = matched
                else:
                    to_rec_indices.append(i)
                    to_rec_crops.append(crop_im)

            if to_rec_crops:
                new_recs, _ = ocr_engine.text_recognizer(to_rec_crops)
                for idx_pos, rec_pair in zip(to_rec_indices, new_recs):
                    rec_res[idx_pos] = rec_pair
                    if rec_cache is not None and crop_fps[idx_pos] is not None:
                        if len(rec_cache) >= 40:
                            rec_cache.pop(0)
                        rec_cache.append((crop_fps[idx_pos], rec_pair))

            final_recs = [r if r is not None else ("", 0.0) for r in rec_res]
            filter_boxes, filter_rec_res = ocr_engine.filter_boxes_rec_by_score(kept_boxes, final_recs)
            return [[dt.tolist(), rec[0], str(rec[1])] for dt, rec in zip(filter_boxes, filter_rec_res)]

    res, _ = ocr_engine(ocr_input)
    return res or []


def _scan_band_candidates(
    img: np.ndarray,
    ocr_engine,
    y_start_ratio: float,
    y_end_ratio: float,
    band_name: str,
    center_only: bool = True,
    x_margin: float = 0.05,
    rec_cache: Optional[List[Tuple[np.ndarray, Tuple[str, float]]]] = None,
) -> List[Dict]:
    """
    Crop a horizontal band [y_start_ratio, y_end_ratio] of `img`, run Baidu PP-OCRv5
    (with pre-recognition geometric filtering), merge split boxes on the same line,
    and return filtered text candidates.
    """
    if img is None or ocr_engine is None:
        return []
    h, w = img.shape[:2]
    if h < 60 or w < 60:
        return []

    y0, y1 = int(h * y_start_ratio), int(h * y_end_ratio)
    x0, x1 = int(w * x_margin), int(w * (1.0 - x_margin))
    crop = img[y0:y1, x0:x1]
    crop_h, crop_w = crop.shape[:2]
    if crop_h < 20 or crop_w < 20:
        return []

    # Downscale oversized HD crops (e.g. 1080p) to ~640px width for faster PP-OCRv5
    # while preserving crisp character strokes on tight/bold fonts.
    scale = 1.0
    max_crop_w = 640
    ocr_input = crop
    if crop_w > max_crop_w and cv2 is not None:
        scale = max_crop_w / float(crop_w)
        new_h = max(20, int(round(crop_h * scale)))
        ocr_input = cv2.resize(crop, (max_crop_w, new_h), interpolation=cv2.INTER_AREA)

    inv_scale = 1.0 / scale
    max_bh = 0.11 if center_only else 0.28
    try:
        res = _run_ocr_prefiltered(
            ocr_engine, ocr_input, w, h, x0, y0, inv_scale, max_bh, center_only, rec_cache=rec_cache
        )
    except Exception:
        return []

    raw_boxes = []
    for item in (res or []):
        box, raw_txt, conf = item[0], str(item[1]).strip(), float(item[2])
        if conf < 0.55:
            continue
        x_min = (x0 + min(p[0] for p in box) * inv_scale) / float(w)
        x_max = (x0 + max(p[0] for p in box) * inv_scale) / float(w)
        y_min = (y0 + min(p[1] for p in box) * inv_scale) / float(h)
        y_max = (y0 + max(p[1] for p in box) * inv_scale) / float(h)
        bh = (abs(box[2][1] - box[0][1]) * inv_scale) / float(h)
        if bh < 0.019 or bh > max_bh:
            continue
        raw_boxes.append({
            "text": raw_txt,
            "conf": conf,
            "x_min": x_min,
            "x_max": x_max,
            "y_min": y_min,
            "y_max": y_max,
            "cx": (x_min + x_max) / 2.0,
            "cy": (y_min + y_max) / 2.0,
            "bh": bh,
        })

    merged_lines = _merge_same_line_boxes(raw_boxes, float(w), float(h))
    candidates = []
    for m in merged_lines:
        txt = m["text"]
        # Strip consecutive 3x+ repeating background/bottle-label patterns (e.g. '林清轩林清轩林清轩林清')
        txt = re.sub(r"([\u4e00-\u9fffA-Za-z]{2,6})\1{2,}[\u4e00-\u9fffA-Za-z]{0,4}", "", txt).strip(" ，,、")
        if _is_non_subtitle_noise(txt):
            continue
        # Fix occasional duplicate leading char from decorative stroke fonts (e.g. "新新品上新" -> "新品上新")
        # Never strip true Chinese reduplications (AABB like '纹纹路路', AA的/地 like '轻轻地', or common AA words like '轻轻'/'满满').
        _REDUPLICABLE_CHARS = (
            "一二三四五六七八九十太好真常天天家轻慢淡悄稳满早晚紧松干软嫩透亮"
            "厚薄白清细实刚纯久长高大小多老少重香热冷快低浅深圆扁平直方正静活"
            "人年时步滴次张块瓶句段条颗粒遍纹"
        )
        if (
            len(txt) >= 4
            and txt[0] == txt[1]
            and txt[0] not in _REDUPLICABLE_CHARS
            and txt[2] != txt[3]
            and txt[2] not in "的地得了"
        ):
            txt = txt[1:]
        # Spoken subtitles (whether in lower band or upper band) are roughly horizontally centered
        if center_only and not (0.34 <= m["cx"] <= 0.66):
            continue
        if not (0.020 <= m["bh"] <= max_bh):
            continue
        candidates.append({
            "text": txt,
            "conf": m["conf"],
            "cy": m["cy"],
            "cx": m["cx"],
            "bh": m["bh"],
            "band": band_name,
        })
    return candidates


def _has_strong_spoken_subtitle(cands: List[Dict]) -> bool:
    return any(
        c["conf"] >= 0.68 and len(re.findall(r"[\u4e00-\u9fff]", c["text"])) >= 2
        for c in cands
    )


def _detect_dual_band_candidates_from_image(
    img: np.ndarray,
    ocr_engine,
    prefer_upper: bool = False,
    locked_track: Optional[Tuple[str, float]] = None,
    rec_cache: Optional[List[Tuple[np.ndarray, Tuple[str, float]]]] = None,
    strong_lock: bool = False,
) -> List[Dict]:
    """
    Detect centered subtitles across BOTH Lower (60%~90%) and Upper/Middle (4%~60%) tracks.
    Supports videos whose subtitles sit at the very top (e.g. 7%~12% white-pill captions),
    upper-middle, or bottom (or switch mid-video):
    - When `locked_track` is provided (either ('upper', cy) or ('lower', cy)), scans a tight
      17%-height strip around `cy` first (~2x faster det + avoids out-of-band bottle/disclaimer text).
    - When `strong_lock` is True (dominant track firmly established), avoids expensive opposite-band
      scans on brief empty breath frames.
    """
    if locked_track is not None:
        band_name, track_cy = locked_track
        y_lo = max(0.03, track_cy - 0.095)
        y_hi = min(0.93, track_cy + 0.095)
        fast_cands = _scan_band_candidates(img, ocr_engine, y_lo, y_hi, band_name, rec_cache=rec_cache)
        if _has_strong_spoken_subtitle(fast_cands) or strong_lock:
            return fast_cands
        if band_name == "upper":
            lower_cands = _scan_band_candidates(img, ocr_engine, 0.60, 0.90, "lower", rec_cache=rec_cache)
            if _has_strong_spoken_subtitle(lower_cands):
                return lower_cands
            return fast_cands + lower_cands
        upper_cands = _scan_band_candidates(img, ocr_engine, 0.04, 0.60, "upper", rec_cache=rec_cache)
        if _has_strong_spoken_subtitle(upper_cands):
            return upper_cands
        return fast_cands + upper_cands

    if prefer_upper:
        upper_cands = _scan_band_candidates(img, ocr_engine, 0.04, 0.60, "upper", rec_cache=rec_cache)
        if _has_strong_spoken_subtitle(upper_cands):
            return upper_cands
        lower_cands = _scan_band_candidates(img, ocr_engine, 0.60, 0.90, "lower", rec_cache=rec_cache)
        return lower_cands + upper_cands

    lower_cands = _scan_band_candidates(img, ocr_engine, 0.60, 0.90, "lower", rec_cache=rec_cache)
    if _has_strong_spoken_subtitle(lower_cands):
        return lower_cands
    upper_cands = _scan_band_candidates(img, ocr_engine, 0.04, 0.60, "upper", rec_cache=rec_cache)
    return lower_cands + upper_cands


def _frame_subtitle_fingerprint(
    img: np.ndarray,
    locked_track: Optional[Tuple[str, float]] = None,
) -> Optional[np.ndarray]:
    """Compact grayscale fingerprint focused tightly on the active subtitle strip when locked."""
    if img is None or cv2 is None:
        return None
    h, w = img.shape[:2]
    if h < 60 or w < 60:
        return None
    if locked_track is not None:
        _, cy = locked_track
        y0 = max(0, int(h * max(0.03, cy - 0.055)))
        y1 = min(h, int(h * min(0.95, cy + 0.055)))
        roi = img[y0:y1, int(w * 0.12):int(w * 0.88)]
        if roi.shape[0] < 8 or roi.shape[1] < 16:
            roi = img[int(h * 0.04):int(h * 0.90), int(w * 0.08):int(w * 0.92)]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (96, 24), interpolation=cv2.INTER_AREA)
    roi = img[int(h * 0.04):int(h * 0.90), int(w * 0.08):int(w * 0.92)]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)


def _is_unchanged_subtitle_frame(prev_fp: Optional[np.ndarray], cur_fp: Optional[np.ndarray]) -> bool:
    """Return True only when BOTH mean and 98th-percentile pixel diffs are tiny (avoids skipping text changes)."""
    if prev_fp is None or cur_fp is None or prev_fp.shape != cur_fp.shape:
        return False
    diff = cv2.absdiff(prev_fp, cur_fp)
    if float(np.mean(diff)) >= 3.2:
        return False
    return float(np.percentile(diff, 98)) < 17.0


def _read_image_unicode(path: str) -> Optional[np.ndarray]:
    """Read image safely across Windows/macOS even when path contains Chinese characters."""
    if not path or not os.path.exists(path) or cv2 is None:
        return None
    try:
        buf = np.fromfile(path, dtype=np.uint8)
        if buf.size > 0:
            img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if img is not None:
                return img
    except Exception:
        pass
    try:
        return cv2.imread(path)
    except Exception:
        return None


def _sample_frames_for_scene(cap, s: Dict, max_scene_samples: int = 28) -> List[np.ndarray]:
    """
    Sample representative frames across a scene's duration safely on both Windows & macOS:
    1. When `cap` (original video) is available, sample uniformly (~0.9s for short scenes,
       ~1.1s for long scenes, strictly capped at `max_scene_samples`) and guard against
       corrupt VFR FPS headers (>120fps) that cause OpenCV seek stalls on Windows.
    2. Downscale oversized >720p frames immediately to keep RAM low.
    3. If `cap` is unavailable or seek fails, fall back cleanly to `frame_path` (.jpg) + GIF.
    """
    frames_to_check: List[np.ndarray] = []
    start_t = float(s.get("start", 0.0))
    end_t = float(s.get("end", start_t + 1.0))
    dur = max(0.2, end_t - start_t)
    frame_path = s.get("frame_path", "")
    gif_path = s.get("gif_path", "")

    interval = 0.90 if dur <= 4.5 else 0.95
    num_samples = max(1, min(int(max_scene_samples), int(round(dur / interval))))

    def _shrink_if_huge(bgr: np.ndarray) -> np.ndarray:
        if bgr is None or cv2 is None:
            return bgr
        h, w = bgr.shape[:2]
        if w > 960 or h > 1280:
            sc = min(960.0 / max(1, w), 1280.0 / max(1, h))
            return cv2.resize(bgr, (max(2, int(round(w * sc))), max(2, int(round(h * sc)))), interpolation=cv2.INTER_AREA)
        return bgr

    if cap is not None and cap.isOpened() and (num_samples >= 2 or not (frame_path and os.path.exists(frame_path))):
        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        vid_fps = raw_fps if (1.0 < raw_fps <= 120.0) else 0.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        for k in range(num_samples):
            ratio = (k + 0.5) / float(num_samples)
            t_sec = start_t + dur * ratio
            ok = False
            frame_bgr = None
            try:
                if vid_fps > 1.0:
                    target_idx = max(0, int(round(t_sec * vid_fps)))
                    if total_frames > 0:
                        target_idx = min(target_idx, max(0, total_frames - 1))
                    cur_idx = int(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
                    delta = target_idx - cur_idx
                    if 0 <= delta <= 40:
                        for _ in range(delta):
                            if not cap.grab():
                                break
                        ok, frame_bgr = cap.read()
                    else:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, target_idx)
                        ok, frame_bgr = cap.read()
                else:
                    cap.set(cv2.CAP_PROP_POS_MSEC, t_sec * 1000.0)
                    ok, frame_bgr = cap.read()
            except Exception:
                ok = False
                frame_bgr = None
            if ok and frame_bgr is not None and frame_bgr.size > 0:
                frames_to_check.append(_shrink_if_huge(frame_bgr))
        if frames_to_check:
            return frames_to_check

    # Always include the high-clarity JPEG keyframe first (Unicode-safe for Windows Chinese paths)
    img = _read_image_unicode(frame_path)
    if img is not None:
        frames_to_check.append(img)

    # Supplement with start and end frames from GIF for longer scenes if original video was already removed
    if dur >= 1.8 and gif_path and os.path.exists(gif_path) and Image is not None:
        try:
            im = Image.open(gif_path)
            gif_frames = [f.copy() for f in ImageSequence.Iterator(im)]
            total_gf = len(gif_frames)
            if total_gf >= 4:
                for idx in (0, total_gf - 1):
                    rgb = np.array(gif_frames[idx].convert("RGB"))
                    frames_to_check.append(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        except Exception:
            pass

    return frames_to_check


def _vote_cluster_text(obs_list: List[Tuple[str, float]]) -> str:
    """
    Combine multiple frame observations of the same subtitle line using length-mode selection
    plus confidence-weighted character majority voting across aligned positions.
    Eliminates single-frame character glitches (e.g. '库' vs '枯', '叁' vs '参', '罐罐' vs '罐').
    """
    if not obs_list:
        return ""
    if len(obs_list) == 1:
        return obs_list[0][0]

    max_len = max(len(txt) for txt, _ in obs_list)
    full_obs = [(txt, conf) for txt, conf in obs_list if len(txt) >= max(2, int(0.85 * max_len))]
    if not full_obs:
        full_obs = list(obs_list)
    if len(full_obs) == 1:
        return full_obs[0][0]

    # Pick anchor text whose character length has the highest total weight (drops 1-frame extra-char stutters)
    len_weights: Dict[int, float] = {}
    for txt, conf in full_obs:
        w = max(0.1, float(conf))
        len_weights[len(txt)] = len_weights.get(len(txt), 0.0) + w
    best_len = max(len_weights.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    base_txt, _ = max((item for item in full_obs if len(item[0]) == best_len), key=lambda x: x[1])

    # Confidence-weighted character vote per position in base_txt
    slot_votes: List[Dict[str, float]] = [{ch: 0.0} for ch in base_txt]
    for txt, conf in full_obs:
        w = max(0.1, float(conf))
        if txt == base_txt:
            for idx, ch in enumerate(base_txt):
                slot_votes[idx][ch] = slot_votes[idx].get(ch, 0.0) + w
            continue
        sm = SequenceMatcher(None, base_txt, txt, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    ch = txt[j1 + k]
                    slot_votes[i1 + k][ch] = slot_votes[i1 + k].get(ch, 0.0) + w
            elif tag == "replace" and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    ch = txt[j1 + k]
                    slot_votes[i1 + k][ch] = slot_votes[i1 + k].get(ch, 0.0) + w

    voted_chars = []
    for idx, ch in enumerate(base_txt):
        winner = max(slot_votes[idx].items(), key=lambda kv: (kv[1], kv[0] == ch))[0]
        voted_chars.append(winner)
    return "".join(voted_chars)


_HOTWORD_STOP_TERMS = {
    "就是", "所以", "但是", "这个", "那个", "可以", "真的", "特别", "现在", "已经",
    "因为", "如果", "然后", "没有", "还是", "这么", "那么", "什么", "怎么", "自己",
    "时候", "大家", "每天", "一定", "不是", "都是", "只要", "而且", "或者", "甚至",
    "其实", "当然", "应该", "觉得", "知道", "看到", "一样", "一种", "一下", "一点",
    "一次", "这样", "那样", "你们", "我们", "他们", "它们", "这里", "那里", "开始",
    "直接", "完全", "简单", "平时", "分钟", "小时", "今天", "明天", "昨天", "为什么",
    "的时候", "不知道", "告诉你", "能不能", "是不是", "有没有", "好不好", "状态",
    "效果", "东西", "感觉", "问题", "办法", "机会", "年纪", "年龄", "时间", "女人",
    "男人", "女孩", "女生", "男孩", "男生", "姐妹", "姐妹们", "小姐姐", "大姐姐",
    "小姐", "姐姐", "妹妹", "姑娘", "小姑娘", "闺蜜", "老公", "老婆", "宝宝", "老铁",
    "顾客", "老顾客", "朋友", "家人", "爆款", "福利", "活动", "价格", "便宜", "划算",
    "哎呀", "哈喽", "大家好", "全程", "推荐", "品牌", "代言", "代言人", "创始人", "同款",
    "官方", "旗舰店", "直播间", "以前", "以后", "后来", "之前", "之后", "晚上", "早上",
    "最近", "半价", "双十一", "库存", "正装", "试用", "试用装", "替换装", "礼盒", "套组",
    "分享", "选品", "回购", "回购率", "含金量", "性价比", "体验", "体验感", "气色", "脸蛋",
    "不够", "大干皮", "敏感肌", "黄黑皮", "熬夜党", "晚睡星", "冻龄", "女神", "美女",
    "神器", "宝藏", "成分党", "老孙", "明哥", "内含", "含有", "包含",
}
# High-frequency glue verbs/pronouns/numerals that break n-grams into noisy sentence fragments
_HOTWORD_NOISE_CHARS = set(
    "你我他她它的是了着过有在和与把将给让对用就也都还很太更最这那哪几多些种类"
    "去来睡起说买送看想知觉懂找做按摸涂抹洗擦喊钻黏长变撑守带顺"
    "后前里外上下中大小多少好坏真假能会要可但而才并却又只一二两三四五六七八九十百千万个瓶罐片块次秒天年岁"
)
_TRAILING_GLUE_CHARS = set("啊呀呢吧嘛哦啦哇吗的了着过跟")
_PERSON_FILLER_CHARS = set("我你他她它的了这个那哪也都很太更最不没在和是啊呀呢吧")
_GENERIC_DOMAIN_TERMS = {
    "精华", "精华油", "精华水", "精华液", "精华乳", "护肤", "护肤品", "方式", "过程",
    "品牌", "产品", "面霜", "眼霜", "面膜", "原液", "乳液", "水乳", "面油",
    "抗皱", "抗衰", "紧致", "保湿", "补水", "提亮", "淡纹", "舒缓",
    "修护", "修复", "抗氧", "美白", "滋润", "养护", "成分", "质感",
    "素颜", "植萃", "油脂", "国货", "大牌", "效果", "皮肤", "肌肤",
    "普通", "名贵", "平价", "全效", "多效", "四效", "全新", "新款",
    "老牌", "天然", "高端", "平替", "专属", "专研", "正品", "明星",
    "千元大牌", "百元", "网红", "主播", "赶紧", "赶紧囤",
}
_BRAND_MARKER_RE = re.compile(
    r"(?:(?:我是|联合|创始人|认准|品牌(?:叫)?|代言人|叫|携|太太)"
    r"([\u4e00-\u9fff]{2,3}?)"
    r"(?=(?:创始人|品牌|代言人|同款|老师|医生|博士|先生|小姐|的|，|。|$))"
    r"|刷到([\u4e00-\u9fff]{2,3}?)(?=的))"
)
_BRAND_PREFIX_RE = re.compile(
    r"(?:^|(?:这|那|哪)?[个款瓶盒支罐种]|[的是用买爱拿，,\s])([\u4e00-\u9fff]{2,3}?)"
    r"(?=的?(?:山参|灵参|山茶花|红山茶|仙草|千日菊|小金珠|人参皂苷|爆款水光气垫|水光气垫|全新?一代))"
)
_PERSON_HONORIFIC_RE = re.compile(
    r"(?:^|[的是了这个那位叫跟和给让被找请向，,\s])"
    r"([\u4e00-\u9fff]{2,3}(?:姐|哥|总|老师|医生|博士))"
    r"(?=$|[的是了用推说找买爱看，。,\s])"
)
_OVERLAY_ENTITY_RE = re.compile(r"([\u4e00-\u9fff]{2,4}?)(?:同款(?!(?:正装|替换|小样|试用))|力荐|亲测|代言|专研)")
_DOMAIN_COMPOUND_RE = re.compile(
    r"((?:人参|稀有[人山]?参)?皂苷|千日菊|胶原肽|抗皱肽|胜肽|多肽|红山茶|山茶花油?|"
    r"(?:山|灵)?参(?:胶原|精华)?油|雪绒花|积雪草|玻色因|烟酰胺|视黄醇|角鲨烷|"
    r"二裂酵母|神经酰胺|依克多因|谷胱甘肽|传明酸|熊果苷|虾青素|富勒烯|"
    r"水光气垫霜|气垫霜|小金珠|刮刮板|按摩板|妈生好皮|清轩萃|长白山)"
)
_SKIP_ACRONYMS = {"SPA", "GIF", "APP", "OCR", "ASR", "CCTV", "VIP", "DIY", "LED"}


def _iter_brand_markers(cl: str) -> List[str]:
    """Return length 2-3 brand/person names following identity/endorsement cues inside a clause."""
    return [m.group(1) or m.group(2) for m in _BRAND_MARKER_RE.finditer(cl) if (m.group(1) or m.group(2))]


def _iter_brand_prefixes(cl: str) -> List[str]:
    """Return length 2-3 brand prefixes preceding distinctive product stems inside a clause."""
    return [m.group(1) for m in _BRAND_PREFIX_RE.finditer(cl)]


def _is_valid_entity_term(term: str, allow_person_chars: bool = False, max_len: int = 4) -> bool:
    if not term or not re.fullmatch(rf"[\u4e00-\u9fff]{{2,{max_len}}}", term):
        return False
    if term in _HOTWORD_STOP_TERMS or term in _GENERIC_DOMAIN_TERMS:
        return False
    if term[-1] in _TRAILING_GLUE_CHARS:
        return False
    if allow_person_chars:
        return not any(c in _PERSON_FILLER_CHARS for c in term)
    return not any(c in _HOTWORD_NOISE_CHARS for c in term)


def _is_clean_brand_term(term: str) -> bool:
    return _is_valid_entity_term(term, allow_person_chars=False, max_len=4)


def extract_hotwords_from_ocr(
    ocr_map: Dict[int, str],
    user_hotwords: str = "",
    max_terms: int = 5,
    max_total_chars: int = 20,
    aux_texts: Optional[List[str]] = None,
    require_multi_aux: bool = True,
) -> str:
    """
    Auto-extract crisp, non-overlapping brand/person/domain nouns from scene OCR and auxiliary
    overlay tags so Qwen3-ASR benefits from hotword biasing without polluting the prompt window.
    """
    user_terms = [t.strip() for t in re.split(r"[,，、;\n]+", user_hotwords or "") if len(t.strip()) >= 2]
    aux_list = [t.strip() for t in (aux_texts or []) if t and t.strip()]
    if not ocr_map and not aux_list:
        return ",".join(user_terms)

    cand_scores: Dict[str, float] = {}
    cand_scenes: Dict[str, set] = {}

    def _add_cand(term: str, src_key, weight: float, allow_person_chars: bool = False, max_len: int = 4, is_acronym: bool = False):
        term = term.strip()
        if is_acronym:
            if term in _SKIP_ACRONYMS or not re.fullmatch(r"[A-Z0-9]{2,6}", term):
                return
        elif not _is_valid_entity_term(term, allow_person_chars=allow_person_chars, max_len=max_len):
            return
        cand_scores[term] = cand_scores.get(term, 0.0) + weight
        cand_scenes.setdefault(term, set()).add(src_key)

    def _scan_text_into_pool(raw_txt: str, src_key, scale: float, from_aux: bool):
        cleaned = _clean_ocr_stroke_artifacts(raw_txt)
        clauses = [c.strip() for c in re.split(r"[，。！？、；：,\s]+", cleaned) if c.strip()]
        for cl in clauses:
            for name in _iter_brand_markers(cl):
                _add_cand(name, src_key, 3.8 * scale, allow_person_chars=True)
            for m in _PERSON_HONORIFIC_RE.finditer(cl):
                _add_cand(m.group(1), src_key, 3.6 * scale, allow_person_chars=True)
            for m in _OVERLAY_ENTITY_RE.finditer(cl):
                ent = m.group(1)
                if any(bad in ent for bad in ("大牌", "千元", "百元", "网红", "专研", "主播")):
                    continue
                _add_cand(ent, src_key, 2.8 * scale, allow_person_chars=(from_aux and len(cl) <= 6))
            for brand in _iter_brand_prefixes(cl):
                _add_cand(brand, src_key, 3.4 * scale)
            for m in _DOMAIN_COMPOUND_RE.finditer(cl):
                w = m.group(1)
                if w not in _GENERIC_DOMAIN_TERMS:
                    _add_cand(w, src_key, 2.6 * scale, allow_person_chars=True, max_len=5)
            for m in re.finditer(r"\b([A-Z]{2,6})\b", cl):
                _add_cand(m.group(1), src_key, 1.8 * scale, is_acronym=True)
            if not from_aux and 2 <= len(cl) <= 4:
                _add_cand(cl, src_key, 2.0)

    for s_idx, raw_txt in (ocr_map or {}).items():
        if raw_txt:
            _scan_text_into_pool(raw_txt, s_idx, scale=1.0, from_aux=False)

    for a_ord, raw_txt in enumerate(aux_list, 1):
        _scan_text_into_pool(raw_txt, f"aux_{a_ord}", scale=0.60, from_aux=True)

    def _eligible(term: str) -> bool:
        srcs = cand_scenes[term]
        has_spoken = any(not (isinstance(k, str) and k.startswith("aux_")) for k in srcs)
        if has_spoken:
            return len(srcs) >= 2 or cand_scores[term] >= 2.6
        if require_multi_aux:
            return len(srcs) >= 2 and cand_scores[term] >= 2.6
        return cand_scores[term] >= 1.6

    ranked = [
        (term, cand_scores[term] + 1.5 * len(cand_scenes[term]))
        for term in cand_scores
        if term not in user_terms and _eligible(term)
    ]
    ranked.sort(key=lambda kv: (kv[1], len(kv[0])), reverse=True)

    selected = list(user_terms)
    auto_chars = 0
    for term, _ in ranked:
        if len(selected) >= max_terms or (auto_chars + len(term)) > max_total_chars:
            break
        if any((term in ex or ex in term or len(set(term) & set(ex)) >= 2) for ex in selected):
            continue
        selected.append(term)
        auto_chars += len(term)

    return ",".join(selected)


def extract_subtitles_for_scenes(
    video_path: Optional[str],
    scenes: List[Dict],
    log_callback=None,
    progress_callback=None,
    aux_out: Optional[List[str]] = None,
    cancel_check=None,
    fast_probe_only: bool = False,
) -> Dict[int, str]:
    """
    Extract clean subtitles for each scene using Baidu PP-OCRv5 across both Lower and Upper subtitle tracks,
    with adaptive bidirectional track ordering, HD crop downscaling, static-frame skip,
    and cross-scene persistent product name removal.
    When `fast_probe_only=True` (e.g. for pure singing / music-only videos), probes up to 3 evenly spaced
    midpoint frames first; if none contain subtitles, exits immediately (<1s) without scanning the whole video.
    Optionally appends non-spoken overlay/corner tags and filtered banners into `aux_out` for hotwords.
    Returns a dict mapping scene_index -> cleaned OCR subtitle string.
    """
    ocr_engine = get_ocr_engine()
    if ocr_engine is None or cv2 is None or not scenes:
        return {}

    cap = None
    if video_path and os.path.exists(video_path):
        try:
            cap = cv2.VideoCapture(video_path)
        except Exception:
            cap = None

    raw_scene_samples: Dict[int, List[List[Dict]]] = {}
    lower_cys: List[float] = []
    upper_cys: List[float] = []
    lower_scene_cys: List[float] = []
    upper_scene_cys: List[float] = []
    all_bhs: List[float] = []
    total_scenes = len(scenes)
    overlay_sample_ords = (
        {1, max(1, total_scenes // 3), max(1, (2 * total_scenes) // 3), total_scenes}
        if (aux_out is not None and total_scenes > 0)
        else set()
    )

    try:
        import gc
        import time as _time

        # Fast 3-frame midpoint probe for pure-music / singing videos:
        # 1) If no baked-in subtitles exist in 3 evenly spaced scenes -> return {} immediately (<1s).
        # 2) If all probed scenes show the EXACT SAME static full-video text overlay (common in Douyin
        #    BGM + static copy videos), skip scanning every frame since there are no per-scene captions.
        # 3) If probed scenes have changing per-scene captions -> fall through to normal full OCR.
        if fast_probe_only and total_scenes > 0:
            probe_indices = sorted({0, total_scenes // 2, total_scenes - 1})
            probe_checked = 0
            probe_text_sets: List[set] = []
            t_probe = _time.perf_counter()
            for pi in probe_indices:
                if cancel_check and cancel_check():
                    raise InterruptedError("Job cancelled by user")
                probe_frames = _sample_frames_for_scene(cap, scenes[pi], max_scene_samples=1)
                if not probe_frames:
                    continue
                probe_checked += 1
                p_cands = _detect_dual_band_candidates_from_image(
                    probe_frames[0],
                    ocr_engine,
                    prefer_upper=False,
                    locked_track=None,
                    rec_cache=None,
                    strong_lock=False,
                )
                norm_lines = {
                    re.sub(r"[\s，。！？、；：~～\-—·.,!?:;\"'()（）【】\[\]]+", "", c.get("text", "")).strip()
                    for c in (p_cands or [])
                    if c.get("text", "").strip()
                }
                norm_lines.discard("")
                probe_text_sets.append(norm_lines)

            if probe_checked > 0:
                non_empty_sets = [ts for ts in probe_text_sets if ts]
                probe_dt = _time.perf_counter() - t_probe
                if not non_empty_sets:
                    logger.info(
                        f"OCR: fast music-only probe found 0 subtitles in {probe_checked} frames "
                        f"({probe_dt:.2f}s); skipping full-video OCR."
                    )
                    if log_callback:
                        try:
                            log_callback(f"纯音乐视频快速字幕探针抽检 {probe_checked} 帧无内嵌字幕（{probe_dt:.1f}s），已跳过全片 OCR")
                        except Exception:
                            pass
                    if progress_callback:
                        try:
                            progress_callback(total_scenes, total_scenes)
                        except Exception:
                            pass
                    return {}

                # Check if all probed scenes share the same static full-video overlay text (>= 80% Jaccard overlap)
                if len(probe_text_sets) >= 2 and len(non_empty_sets) == len(probe_text_sets):
                    base_set = non_empty_sets[0]
                    all_static = all(
                        (len(base_set & ts) / max(len(base_set | ts), 1)) >= 0.80
                        for ts in non_empty_sets[1:]
                    )
                    if all_static:
                        logger.info(
                            f"OCR: fast music-only probe detected identical static overlay across all "
                            f"{probe_checked} probed scenes ({probe_dt:.2f}s); skipping redundant full-video OCR."
                        )
                        if log_callback:
                            try:
                                log_callback(
                                    f"纯音乐视频抽检首/中/尾 {probe_checked} 帧为全片固定静态贴字（{probe_dt:.1f}s），已跳过逐帧重复 OCR"
                                )
                            except Exception:
                                pass
                        if progress_callback:
                            try:
                                progress_callback(total_scenes, total_scenes)
                            except Exception:
                                pass
                        return {}

        scanned_frames_total = 0
        scanned_duration_sec = 0.0
        no_subtitle_sparse_mode = False
        video_rec_cache: List[Tuple[np.ndarray, Tuple[str, float]]] = []
        consecutive_locked_misses = 0

        for s_ord, s in enumerate(scenes, 1):
            if cancel_check and cancel_check():
                raise InterruptedError("Job cancelled by user")
            if progress_callback:
                try:
                    progress_callback(s_ord, total_scenes)
                except Exception:
                    pass
            s_idx = s.get("index", 0)
            s_dur = max(0.2, float(s.get("end", 0.0)) - float(s.get("start", 0.0)))

            # Adaptive sparse mode for subtitle-free videos:
            # If >= 3 scenes (>= 4.0s & >= 5 frames) yielded zero subtitles in BOTH tracks,
            # spot-check 1 frame every 4 scenes instead of running double-band PP-OCRv5 on every frame.
            if (
                not no_subtitle_sparse_mode
                and s_ord > 3
                and scanned_duration_sec >= 4.0
                and scanned_frames_total >= 5
                and not lower_cys
                and not upper_cys
            ):
                no_subtitle_sparse_mode = True
                logger.info(
                    f"OCR: no baked-in subtitles detected in first {s_ord - 1} scenes "
                    f"({scanned_frames_total} frames); switching to fast sparse spot-check."
                )

            if no_subtitle_sparse_mode and (s_ord % 4 != 0) and (s_ord not in overlay_sample_ords):
                raw_scene_samples[s_idx] = []
                continue

            max_samples_here = 1 if no_subtitle_sparse_mode else 32
            t_scene_start = _time.perf_counter()
            frames_to_check = _sample_frames_for_scene(cap, s, max_scene_samples=max_samples_here)

            if s_ord in overlay_sample_ords and frames_to_check and aux_out is not None:
                mid_img = frames_to_check[len(frames_to_check) // 2]
                for ov in _scan_band_candidates(
                    mid_img, ocr_engine, 0.03, 0.45, "overlay", center_only=False, x_margin=0.0
                ):
                    if ov["conf"] >= 0.68 and ov["text"] and ov["text"] not in aux_out:
                        aux_out.append(ov["text"])

            scene_cand_lists: List[List[Dict]] = []
            prev_fp = None
            prev_cands: Optional[List[Dict]] = None
            prefer_upper = len(upper_cys) >= 2 and len(upper_cys) > len(lower_cys)

            # Lock a tight adaptive strip ONLY after >=4 DISTINCT scenes agree on the track baseline
            # (prevents a single long opening scene with a shifted subtitle y-position from locking out S02..S18!)
            locked_track: Optional[Tuple[str, float]] = None
            strong_lock = False
            if len(upper_scene_cys) >= 4 and len(upper_scene_cys) >= len(lower_scene_cys) * 2:
                u_std = float(np.std(upper_scene_cys))
                if u_std <= 0.04:
                    locked_track = ("upper", float(np.median(upper_scene_cys)))
                    strong_lock = len(upper_scene_cys) >= 6 and len(upper_scene_cys) >= len(lower_scene_cys) * 4 and u_std <= 0.035
            elif len(lower_scene_cys) >= 4 and len(lower_scene_cys) >= len(upper_scene_cys) * 2:
                l_std = float(np.std(lower_scene_cys))
                if l_std <= 0.04:
                    locked_track = ("lower", float(np.median(lower_scene_cys)))
                    strong_lock = len(lower_scene_cys) >= 6 and len(lower_scene_cys) >= len(upper_scene_cys) * 4 and l_std <= 0.035

            scene_lower_cys: List[float] = []
            scene_upper_cys: List[float] = []
            n_frames_here = len(frames_to_check)
            for f_i, img in enumerate(frames_to_check):
                if cancel_check and cancel_check():
                    raise InterruptedError("Job cancelled by user")
                scanned_frames_total += 1
                cur_fp = _frame_subtitle_fingerprint(img, locked_track=locked_track)
                if (
                    prev_cands
                    and f_i < n_frames_here - 1
                    and _is_unchanged_subtitle_frame(prev_fp, cur_fp)
                ):
                    cands = prev_cands
                else:
                    # On long monologue/closing scenes (>=6s), immediately probe upper band whenever
                    # the locked bottom strip is empty so top promo banners (e.g. 宠粉大狂欢/全场一折) are never missed.
                    use_strong = strong_lock and (s_dur < 6.0) and (consecutive_locked_misses < 2)
                    cands = _detect_dual_band_candidates_from_image(
                        img,
                        ocr_engine,
                        prefer_upper=prefer_upper,
                        locked_track=locked_track,
                        rec_cache=video_rec_cache,
                        strong_lock=use_strong,
                    )
                    if locked_track is not None:
                        if cands:
                            consecutive_locked_misses = 0
                        else:
                            consecutive_locked_misses = 0 if not use_strong else (consecutive_locked_misses + 1)
                    prev_fp = cur_fp
                    prev_cands = cands
                if cands:
                    if no_subtitle_sparse_mode:
                        # Late-appearing subtitles detected -> immediately resume full scanning
                        no_subtitle_sparse_mode = False
                    scene_cand_lists.append(cands)
                    for c in cands:
                        all_bhs.append(c["bh"])
                        if c["band"] == "lower":
                            lower_cys.append(c["cy"])
                            scene_lower_cys.append(c["cy"])
                        else:
                            upper_cys.append(c["cy"])
                            scene_upper_cys.append(c["cy"])
                    prefer_upper = len(upper_cys) >= 2 and len(upper_cys) > len(lower_cys)
                # Report smooth sub-progress inside long scenes so UI never looks frozen
                if progress_callback and n_frames_here >= 5 and (f_i + 1) % 3 == 0:
                    try:
                        progress_callback(s_ord, total_scenes)
                    except Exception:
                        pass

            if scene_lower_cys:
                lower_scene_cys.append(float(np.median(scene_lower_cys)))
            if scene_upper_cys:
                upper_scene_cys.append(float(np.median(scene_upper_cys)))

            scanned_duration_sec += s_dur
            raw_scene_samples[s_idx] = scene_cand_lists
            frames_to_check.clear()
            if s_ord % 10 == 0:
                gc.collect()
            scene_dt = _time.perf_counter() - t_scene_start
            if scene_dt >= 3.5:
                logger.info(f"OCR slow scene {s_ord}/{total_scenes} (idx={s_idx}, dur={s_dur:.1f}s, frames={n_frames_here}): {scene_dt:.2f}s")
    finally:
        if cap is not None:
            cap.release()

    if not lower_cys and not upper_cys:
        return {}

    # Step 2: Lock onto the video's dominant lower track baseline (and upper track baseline if present)
    med_lower_cy = float(np.median(lower_cys)) if lower_cys else None
    med_upper_cy = float(np.median(upper_cys)) if upper_cys else None
    median_bh = float(np.median(all_bhs)) if all_bhs else 0.032

    scene_lines_map: Dict[int, List[str]] = {}
    norm_freq_across_scenes: Dict[str, List[int]] = {}

    for s in scenes:
        s_idx = s.get("index", 0)
        cand_lists = raw_scene_samples.get(s_idx, [])
        accepted_clusters: List[List[Tuple[str, float]]] = []

        for cands in cand_lists:
            track_boxes = []
            for c in cands:
                if not (0.58 * median_bh <= c["bh"] <= 1.80 * median_bh):
                    continue
                if c["band"] == "lower" and med_lower_cy is not None:
                    if abs(c["cy"] - med_lower_cy) <= 0.048 and c["bh"] >= 0.60 * median_bh:
                        track_boxes.append(c)
                elif c["band"] == "upper" and med_upper_cy is not None:
                    # Upper/middle band is slightly stricter on confidence to avoid graphic callout headers
                    if c["conf"] >= 0.70 and abs(c["cy"] - med_upper_cy) <= 0.045 and c["bh"] >= 0.65 * median_bh:
                        track_boxes.append(c)

            # Fallback for vertically shifted spoken subtitles (e.g. y≈0.49 over product tables
            # or y≈0.64 when product cards push the bottom subtitle slightly upward)
            if not track_boxes:
                shifted_cands = [
                    c for c in cands
                    if (
                        0.22 <= c["cx"] <= 0.78
                        and 0.04 <= c["cy"] <= 0.78
                        and c["conf"] >= 0.78
                        and 0.72 * median_bh <= c["bh"] <= 2.80 * median_bh
                        and len(re.findall(r"[\u4e00-\u9fff]", c["text"])) >= 2
                    )
                ]
                if shifted_cands:
                    # Prefer large centered/upper promo headlines or vertically shifted spoken subtitles
                    best_c = max(shifted_cands, key=lambda c: (0.32 <= c["cx"] <= 0.68, c["bh"], c["conf"]))
                    track_boxes = [
                        c for c in shifted_cands
                        if abs(c["cy"] - best_c["cy"]) <= 0.085
                    ]

            if not track_boxes:
                continue

            # If both upper and lower matched on the same frame, prefer lower spoken subtitle unless upper is a brand name
            lower_only = [b for b in track_boxes if b["band"] == "lower"]
            upper_only = [b for b in track_boxes if b["band"] == "upper"]

            chosen_phrases: List[Tuple[str, float]] = []
            if lower_only:
                lower_only.sort(key=lambda x: x["cy"])
                avg_c = float(sum(b["conf"] for b in lower_only) / len(lower_only))
                chosen_phrases.append(("".join(b["text"] for b in lower_only).strip(), avg_c))
            if upper_only and not lower_only:
                upper_only.sort(key=lambda x: x["cy"])
                avg_c = float(sum(b["conf"] for b in upper_only) / len(upper_only))
                chosen_phrases.append(("".join(b["text"] for b in upper_only).strip(), avg_c))
            elif upper_only and lower_only:
                # If upper box is a short high-confidence brand title (2~5 chars like '珀莱雅') while lower is spoken line, keep both
                u_txt = "".join(b["text"] for b in upper_only).strip()
                if 2 <= len(u_txt) <= 5 and re.fullmatch(r"[\u4e00-\u9fffA-Za-z]+", u_txt):
                    avg_u = float(sum(b["conf"] for b in upper_only) / len(upper_only))
                    chosen_phrases.insert(0, (u_txt, avg_u))

            for raw_line, line_conf in chosen_phrases:
                line_text = _clean_ocr_stroke_artifacts(raw_line)
                if not line_text:
                    continue
                norm_cur = _normalize_for_dedup(line_text)
                if not norm_cur:
                    continue
                is_dup = False
                for cl in accepted_clusters:
                    rep_txt = cl[-1][0]
                    norm_prev = _normalize_for_dedup(rep_txt)
                    sim = SequenceMatcher(None, norm_cur, norm_prev).ratio()
                    if sim >= 0.74 or norm_cur in norm_prev or norm_prev in norm_cur:
                        cl.append((line_text, line_conf))
                        is_dup = True
                        break
                if not is_dup:
                    accepted_clusters.append([(line_text, line_conf)])

        accepted_in_scene = [_vote_cluster_text(cl) for cl in accepted_clusters if cl]
        scene_lines_map[s_idx] = accepted_in_scene
        for txt in set(accepted_in_scene):
            norm_k = _normalize_for_dedup(txt)
            if norm_k:
                norm_freq_across_scenes.setdefault(norm_k, []).append(s_idx)

    # Step 3: Cross-scene persistent product name / banner filter
    total_scenes = len(scenes)
    persistent_watermarks = set()
    for norm_k, s_indices in norm_freq_across_scenes.items():
        unique_scenes = sorted(set(s_indices))
        if len(unique_scenes) >= 4:
            persistent_watermarks.add(norm_k)
        elif total_scenes >= 5 and len(unique_scenes) >= 3:
            span = unique_scenes[-1] - unique_scenes[0]
            if span >= len(unique_scenes):
                persistent_watermarks.add(norm_k)

    final_ocr_map: Dict[int, str] = {}
    for s_idx, lines in scene_lines_map.items():
        filtered = []
        for t in lines:
            if _normalize_for_dedup(t) in persistent_watermarks:
                if aux_out is not None and t and t not in aux_out:
                    aux_out.append(t)
            else:
                filtered.append(t)
        if filtered:
            final_ocr_map[s_idx] = "，".join(filtered)

    return final_ocr_map


_TRAD_TO_SIMP_MAP = str.maketrans({
    "強": "强", "別": "别", "於": "于", "妝": "妆", "夠": "够", "裡": "里", "裏": "里",
    "條": "条", "個": "个", "這": "这", "說": "说", "還": "还", "沒": "没", "為": "为",
    "與": "与", "護": "护", "皺": "皱", "華": "华", "膚": "肤", "齡": "龄", "顏": "颜",
    "養": "养", "潔": "洁", "濕": "湿", "乾": "干", "質": "质", "細": "细", "緻": "致",
    "緊": "紧", "彈": "弹", "紋": "纹", "門": "门", "間": "间", "買": "买", "賣": "卖",
    "價": "价", "錢": "钱", "優": "优", "贈": "赠", "裝": "装", "樣": "样", "講": "讲",
    "點": "点", "萬": "万", "億": "亿", "體": "体", "業": "业", "專": "专", "嚴": "严",
    "對": "对", "將": "将", "開": "开", "關": "关", "當": "当", "經": "经", "過": "过",
    "進": "进", "現": "现", "實": "实", "際": "际", "變": "变", "讓": "让", "給": "给",
    "從": "从", "來": "来", "時": "时", "問": "问", "題": "题", "該": "该", "應": "应",
    "會": "会", "愛": "爱", "麼": "么", "嗎": "吗", "見": "见", "覺": "觉", "認": "认",
    "識": "识", "聽": "听", "話": "话", "聲": "声", "選": "选", "國": "国", "學": "学",
    "醫": "医", "療": "疗", "藥": "药", "衛": "卫", "視": "视", "節": "节", "賓": "宾",
    "邊": "边", "饋": "馈", "評": "评", "廣": "广", "議": "议", "試": "试", "機": "机",
    "隻": "只", "種": "种", "動": "动", "產": "产", "無": "无", "數": "数", "據": "据",
    "願": "愿", "態": "态", "傳": "传", "創": "创", "顧": "顾", "購": "购", "廳": "厅",
    "樂": "乐", "區": "区", "線": "线", "純": "纯", "號": "号", "網": "网", "備": "备",
    "畫": "画", "輕": "轻", "換": "换", "氣": "气", "頭": "头", "髮": "发", "臉": "脸",
    "長": "长", "寫": "写", "帶": "带", "幫": "帮", "總": "总", "終": "终", "結": "结",
    "續": "续", "維": "维", "復": "复", "溫": "温", "潤": "润", "鬆": "松", "調": "调",
    "劃": "划", "貴": "贵", "搶": "抢", "狀": "状", "參": "参",
    "淚": "泪", "貨": "货", "稅": "税", "眞": "真", "顯": "显", "溝": "沟", "歲": "岁",
    "難": "难", "歡": "欢", "禮": "礼", "屬": "属", "鮮": "鲜", "滿": "满", "錯": "错",
    "們": "们", "絕": "绝", "懷": "怀", "驚": "惊", "訝": "讶", "壓": "压", "擊": "击",
    "雙": "双", "單": "单", "藝": "艺", "寶": "宝", "廠": "厂", "檔": "档", "團": "团",
    "圍": "围", "獎": "奖", "勵": "励", "淨": "净", "補": "补", "貼": "贴", "誇": "夸",
    "壞": "坏", "爛": "烂", "癢": "痒", "腫": "肿", "紅": "红", "頸": "颈", "總": "总",
})


_KEEP_FULLWIDTH_PUNCT = set("，！？：；（）")
_FULLWIDTH_ASCII_TRANS = str.maketrans(
    {
        chr(0xFF01 + i): chr(0x21 + i)
        for i in range(94)
        if chr(0xFF01 + i) not in _KEEP_FULLWIDTH_PUNCT
    }
)


def _clean_ocr_stroke_artifacts(text: str) -> str:
    """Normalize fullwidth ASCII, Traditional glyphs to Simplified, and high-confidence font stroke misreads."""
    if not text:
        return text
    text = text.translate(_FULLWIDTH_ASCII_TRANS).translate(_TRAD_TO_SIMP_MAP)
    # '了' in stylized subtitle fonts is frequently recognized as '7' right after verbs/digits
    text = re.sub(r"(?<=[除为完加卸粉\d])7(?=[贵啊呢嘛啦吧，。！？]|$)", "了", text)
    # '参' misread as Traditional numeral '叁' in skincare terms (山参/人参/灵参)
    text = re.sub(r"(?<=[山人灵红白野丹苦])叁", "参", text)
    # '已' misread as visually near-identical '己' in temporal/aspect compounds
    text = re.sub(r"己(?=奔|经|是|有)", "已", text)
    # '皂苷' (saponin) / '千日菊' (spilanthes) common stroke misreads
    text = text.replace("皂甘", "皂苷").replace("千目菊", "千日菊")
    return text


def _span_to_phonetic_str(span: str) -> str:
    """Convert a short Chinese/ASCII/digit span into a normalized phonetic syllable string."""
    if not span:
        return ""
    norm = _normalize_numerals_to_cn(span)
    out = []
    _LETTER_SYLLABLE = {
        "b": "bi", "c": "xi", "d": "di", "g": "ji", "k": "kei",
        "m": "ai", "n": "en", "p": "pi", "t": "ti", "v": "wei", "z": "zi",
    }
    for ch in norm:
        if ch.isspace() or ch in _ALL_PUNC_STRIP:
            continue
        if ch.isascii():
            # Map standalone uppercase letter next to CJK if helpful, otherwise lowercase ASCII
            out.append(ch.lower())
        elif "\u4e00" <= ch <= "\u9fff" and lazy_pinyin is not None:
            try:
                out.append(_normalize_syllable(lazy_pinyin(ch)[0]))
            except Exception:
                out.append(ch)
        else:
            out.append(ch)
    res = "".join(out)
    # Collapse single-letter consonant swaps (d/t, b/p) lightly only inside helper comparison when needed
    if lazy_pinyin is not None and any("\u4e00" <= c <= "\u9fff" for c in norm) and any(c.isascii() and c.isupper() for c in span):
        # e.g. '低PDP' -> 'dipdp', 'DPDP' -> 'dpdp' (also emit spoken 'di' variant handled in caller)
        pass
    return res


_ALL_PUNC_STRIP = set("，。！？、；：,.!?;:·—…\"'“”‘’()（）\n\t ")
_SKIP_ONE_CHAR_REPLACE = set("了着得的地的他她它吗呢啊吧嘛啦")
_SKIP_TWO_CHAR_TERMS = {"因为", "所以", "就是", "还是", "如果", "以后", "时候", "没有", "什么", "这个", "那个", "不是", "可以"}


def _contextual_cjk_syllable(full_text: str, pos: int) -> str:
    """Get contextual pinyin syllable for the CJK character at `full_text[pos]` using its surrounding CJK word window."""
    if lazy_pinyin is None or not full_text or pos < 0 or pos >= len(full_text):
        return ""
    ch = full_text[pos]
    if not ("\u4e00" <= ch <= "\u9fff"):
        return ch.lower()
    # Expand left and right within contiguous CJK characters (up to +-3 chars)
    l_idx = pos
    while l_idx > 0 and (pos - l_idx) < 3 and "\u4e00" <= full_text[l_idx - 1] <= "\u9fff":
        l_idx -= 1
    r_idx = pos + 1
    while r_idx < len(full_text) and (r_idx - pos) <= 3 and "\u4e00" <= full_text[r_idx] <= "\u9fff":
        r_idx += 1
    cjk_win = full_text[l_idx:r_idx]
    try:
        syls = lazy_pinyin(cjk_win)
        rel = pos - l_idx
        if 0 <= rel < len(syls):
            return _normalize_syllable(syls[rel])
    except Exception:
        pass
    return _normalize_syllable(lazy_pinyin(ch)[0])


def _spans_phonetically_compatible(
    asr_sub: str,
    ocr_sub: str,
    total_anchor: int = 0,
    asr_ctx_syl: str = "",
    ocr_ctx_syl: str = "",
    left_anchor: int = 0,
    right_anchor: int = 0,
) -> bool:
    """Verify whether variable-length `asr_sub` and `ocr_sub` sound alike enough to justify context-anchored replacement."""
    if not asr_sub or not ocr_sub or asr_sub == ocr_sub:
        return False
    if lazy_pinyin is None:
        return False

    # Same length shortcut: char-by-char compatibility
    if len(asr_sub) == len(ocr_sub):
        if all(_char_phonetic_compatible(a, o) for a, o in zip(asr_sub, ocr_sub)):
            return True

    py_a = _span_to_phonetic_str(asr_sub)
    py_o = _span_to_phonetic_str(ocr_sub)
    if not py_a or not py_o:
        return False
    if py_a == py_o:
        return True

    # Also test CJK->single-ASCII-letter spoken form (e.g. '低PDP' -> 'dpdp' matching 'DPDP')
    def _cjk_to_letter_variant(s: str) -> str:
        _SYL_TO_LETTER = {"di": "d", "pi": "p", "bi": "b", "ti": "t", "wei": "v", "xi": "c", "ji": "g", "zi": "z"}
        parts = []
        for ch in s:
            if "\u4e00" <= ch <= "\u9fff":
                py = _normalize_syllable(lazy_pinyin(ch)[0])
                parts.append(_SYL_TO_LETTER.get(py, py))
            elif not ch.isspace():
                parts.append(ch.lower())
        return "".join(parts)

    if _cjk_to_letter_variant(asr_sub) == _cjk_to_letter_variant(ocr_sub):
        return True

    sim = SequenceMatcher(None, py_a, py_o).ratio()
    if len(asr_sub) == 1 and len(ocr_sub) == 1:
        if _char_phonetic_compatible(asr_sub, ocr_sub):
            return True
        # Under strong 5+ char surrounding anchor, check contextual word-level pinyin,
        # polyphone heteronyms (e.g. '森' sen vs '参' shen in 山参/人参), and Mandarin stop pairs
        if (
            total_anchor >= 5
            and "\u4e00" <= asr_sub <= "\u9fff"
            and "\u4e00" <= ocr_sub <= "\u9fff"
        ):
            p1 = asr_ctx_syl or _normalize_syllable(lazy_pinyin(asr_sub)[0])
            p2 = ocr_ctx_syl or _normalize_syllable(lazy_pinyin(ocr_sub)[0])
            if p1 == p2 or (p1[:1] == p2[:1] and SequenceMatcher(None, p1, p2).ratio() >= 0.65):
                return True
            if _pypinyin_heteronym is not None and _PinyinStyle is not None:
                alts1 = {_normalize_syllable(s) for s in _pypinyin_heteronym(asr_sub, style=_PinyinStyle.NORMAL, heteronym=True)[0]}
                alts2 = {_normalize_syllable(s) for s in _pypinyin_heteronym(ocr_sub, style=_PinyinStyle.NORMAL, heteronym=True)[0]}
                if alts1 & alts2:
                    return True
                if total_anchor >= 6 and left_anchor >= 2 and right_anchor >= 3 and any(
                    a[:1] == b[:1] and SequenceMatcher(None, a, b).ratio() >= 0.55
                    for a in alts1 for b in alts2
                ):
                    return True
            if p1[:1] in ("z", "c", "s") and p2[:1] in ("z", "c", "s") and len(p1) > 1 and p1[1:] == p2[1:]:
                return True
            # Mandarin unaspirated/aspirated stop pairs with identical final under strong anchor (e.g. 听/盯, 不/扑, 哥/科)
            _STOP_PAIRS = {("d", "t"), ("t", "d"), ("b", "p"), ("p", "b"), ("g", "k"), ("k", "g")}
            if (p1[:1], p2[:1]) in _STOP_PAIRS and len(p1) > 1 and p1[1:] == p2[1:]:
                return True
            # Two-sided strong anchor (e.g. '它上[烫/它]的大夜班'): allow same-initial 1-char swap
            if left_anchor >= 2 and right_anchor >= 3 and total_anchor >= 6 and p1[:1] == p2[:1]:
                return True
            if total_anchor >= 6 and p1[:2] == p2[:2] and SequenceMatcher(None, p1, p2).ratio() >= 0.57:
                return True
        return False

    # Strong 5+ char left anchor with short truncated/slurred tail (e.g. '用法简单到[零/离谱]')
    if left_anchor >= 5 and 1 <= len(asr_sub) <= 2 and 2 <= len(ocr_sub) <= 3:
        if py_a[:1] == py_o[:1] and (py_o.startswith(py_a[:2]) or sim >= 0.45):
            return True

    # Ultra-strong 10+ char left anchor at sentence end with slurred 1-3 char tail sharing leading consonant
    if (
        left_anchor >= 10
        and right_anchor == 0
        and 1 <= len(asr_sub) <= 3
        and 2 <= len(ocr_sub) <= 4
        and py_a[:1] == py_o[:1]
        and sim >= 0.30
    ):
        return True

    if sim >= 0.72 or (left_anchor >= 3 and right_anchor >= 3 and total_anchor >= 7 and sim >= 0.68):
        return True

    # Multi-char span under strong surrounding anchor (>= 5 chars) with compatible initials
    # e.g. 青君(qinjun)/清轩(qinxuan), 收获/说谎, 你清泉/林清轩
    if (
        total_anchor >= 5
        and len(asr_sub) == len(ocr_sub)
        and len(asr_sub) >= 2
        and (sim >= 0.58 or (left_anchor >= 2 and right_anchor >= 2 and sim >= 0.54))
    ):
        def _init_group(syll: str) -> str:
            c = syll[:1]
            if c in ("j", "q", "x"):
                return "jqx"
            if c in ("l", "n"):
                return "ln"
            if c in ("z", "c", "s"):
                return "zcs"
            return c
        a_inits = [_init_group(_normalize_syllable(lazy_pinyin(c)[0])) if "\u4e00" <= c <= "\u9fff" else c.lower() for c in asr_sub]
        o_inits = [_init_group(_normalize_syllable(lazy_pinyin(c)[0])) if "\u4e00" <= c <= "\u9fff" else c.lower() for c in ocr_sub]
        if a_inits == o_inits:
            return True
    return False


def _preserves_uppercase_acronym(orig_span: str, cand_span: str) -> bool:
    """Return True when replacing `orig_span` with `cand_span` would only downgrade uppercase ASCII letters (e.g. CK -> cK, 皂苷CK -> 皂苷cK)."""
    if not orig_span or not cand_span or orig_span == cand_span:
        return False
    norm_o = re.sub(r"[.\-]+", "", orig_span)
    norm_c = re.sub(r"[.\-]+", "", cand_span)
    if norm_o.upper() != norm_c.upper():
        return False
    o_up = sum(1 for c in norm_o if c.isascii() and c.isupper())
    c_up = sum(1 for c in norm_c if c.isascii() and c.isupper())
    return o_up > 0 and c_up < o_up


def _is_de_di_downgrade(asr_sub: str, ocr_sub: str) -> bool:
    """Return True when equal-length `ocr_sub` only swaps valid '得'/'地' in `asr_sub` into colloquial '的'."""
    if not asr_sub or not ocr_sub or len(asr_sub) != len(ocr_sub):
        return False
    has_diff = False
    for ca, co in zip(asr_sub, ocr_sub):
        if ca == co:
            continue
        if ca in ("得", "地") and co == "的":
            has_diff = True
        else:
            return False
    return has_diff


def _ocr_replacement_vetoed(prefix: str, orig_span: str, ocr_span: str, suffix: str) -> bool:
    """Consult local LLM referee veto when replacing CJK ASR text with an OCR span (guards against OCR typos like 不清水/千目菊)."""
    if not orig_span or not ocr_span:
        return False
    if not (any("\u4e00" <= c <= "\u9fff" for c in orig_span) and any("\u4e00" <= c <= "\u9fff" for c in ocr_span)):
        return False
    try:
        from .text_referee import should_veto_ocr_replacement
        return should_veto_ocr_replacement(prefix, orig_span, ocr_span, suffix)
    except Exception:
        return False


def _introduces_censored_initial(asr_sub: str, ocr_sub: str) -> bool:
    """Return True when `ocr_sub` swaps a spoken Chinese char for a self-censored initial (e.g. '浪' -> 'L')."""
    if not asr_sub or not ocr_sub or lazy_pinyin is None:
        return False
    orig_ascii = set(re.findall(r"(?<![A-Za-z0-9])[A-Z](?![A-Za-z0-9])", asr_sub))
    alt_ascii = set(re.findall(r"(?<![A-Za-z0-9])[A-Z](?![A-Za-z0-9])", ocr_sub))
    new_letters = alt_ascii - orig_ascii
    if not new_letters:
        return False
    orig_initials = {
        lazy_pinyin(ch)[0][:1].upper()
        for ch in asr_sub
        if "\u4e00" <= ch <= "\u9fff" and lazy_pinyin(ch)
    }
    return bool(new_letters & orig_initials)


def _context_anchored_replace(
    asr_text: str,
    ocr_text: str,
    ocr_mode: str = "phonetic",
    prev_scene_text: str = "",
    next_scene_text: str = "",
    product_anchor: str = "",
) -> Tuple[str, List[Tuple[str, str]]]:
    """
    Use exact left/right surrounding character anchors between same-scene ASR and OCR text
    (ignoring punctuation differences such as pauses or sentence breaks during alignment)
    to fix homophones and mixed-script errors in short or long monologue scenes.
    """
    replacements: List[Tuple[str, str]] = []
    if not asr_text or not ocr_text or lazy_pinyin is None:
        return asr_text, replacements

    cleaned_ocr = _clean_ocr_stroke_artifacts(ocr_text)
    cleaned_ocr = re.sub(r"([\u4e00-\u9fffA-Za-z]{2,6})\1{2,}[\u4e00-\u9fffA-Za-z]{0,4}", "", cleaned_ocr).strip(" ，,、")
    working_asr = _align_asr_numerals_to_ocr(asr_text, cleaned_ocr)

    # Include verified product anchor + immediate previous scene tail so sentence-initial
    # replacements (e.g. S03 '深油养肤' -> '参油养肤') are not judged in a cold vacuum.
    prev_tail = (prev_scene_text or "").strip()[-24:]
    veto_prefix_base = f"{product_anchor}{prev_tail}"

    # Strip punctuation for alignment while tracking exact character index mapping back into working_asr and cleaned_ocr
    asr_stripped_chars: List[str] = []
    asr_orig_idx: List[int] = []
    for idx, ch in enumerate(working_asr):
        if ch not in _ALL_PUNC_STRIP:
            asr_stripped_chars.append(ch)
            asr_orig_idx.append(idx)
    asr_stripped = "".join(asr_stripped_chars)

    ocr_stripped_chars: List[str] = []
    ocr_orig_idx: List[int] = []
    for idx, ch in enumerate(cleaned_ocr):
        if ch not in _ALL_PUNC_STRIP:
            ocr_stripped_chars.append(ch)
            ocr_orig_idx.append(idx)
    ocr_stripped = "".join(ocr_stripped_chars)
    if not asr_stripped or not ocr_stripped:
        return working_asr, replacements

    sm = SequenceMatcher(None, asr_stripped, ocr_stripped, autojunk=False)
    opcodes = sm.get_opcodes()

    # Collect safe (orig_start, orig_end, replacement_str, asr_sub, ocr_sub) edits
    edits: List[Tuple[int, int, str, str, str]] = []
    for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        left_anchor = (opcodes[idx - 1][2] - opcodes[idx - 1][1]) if (idx > 0 and opcodes[idx - 1][0] == "equal") else 0
        right_anchor = (opcodes[idx + 1][2] - opcodes[idx + 1][1]) if (idx + 1 < len(opcodes) and opcodes[idx + 1][0] == "equal") else 0

        if tag == "insert":
            # Rescue 1-2 char clipped CJK word at the exact scene start when immediately followed by 4+ matching chars
            # (guard against prepending characters that were already captured at the tail of the previous scene)
            ocr_sub = ocr_stripped[j1:j2]
            prev_stripped = "".join(ch for ch in (prev_scene_text or "") if ch not in _ALL_PUNC_STRIP)
            already_in_prev_tail = bool(
                ocr_sub
                and prev_stripped
                and (prev_stripped.endswith(ocr_sub) or (len(ocr_sub) == 2 and prev_stripped.endswith(ocr_sub[-1])))
            )
            if (
                i1 == 0
                and j1 == 0
                and not already_in_prev_tail
                and 1 <= len(ocr_sub) <= 2
                and right_anchor >= 4
                and len(ocr_stripped) >= 6
                and all("\u4e00" <= c <= "\u9fff" for c in ocr_sub)
                and ocr_sub not in set("啊嗯呃哦唉哎")
            ):
                ins_pos = asr_orig_idx[0]
                edits.append((ins_pos, ins_pos, ocr_sub, "", ocr_sub))
            elif (
                ocr_mode == "ocr_first"
                and i1 == i2 == len(asr_stripped)
                and j2 == len(ocr_stripped)
                and left_anchor >= 5
                and 2 <= len(ocr_sub) <= 6
                and all("\u4e00" <= c <= "\u9fff" for c in ocr_sub)
            ):
                # Rescue clipped trailing clause omitted by ASR at scene end (e.g. '衰老了', '断崖式衰老', '试一下')
                next_stripped = "".join(ch for ch in (next_scene_text or "") if ch not in _ALL_PUNC_STRIP)
                already_in_next_head = bool(
                    next_stripped and (next_stripped.startswith(ocr_sub) or next_stripped.startswith(ocr_sub[:2]))
                )
                if not already_in_next_head and asr_orig_idx:
                    ins_pos = asr_orig_idx[-1] + 1
                    if not _ocr_replacement_vetoed(
                        veto_prefix_base + working_asr[:ins_pos],
                        "",
                        ocr_sub,
                        working_asr[ins_pos:],
                    ):
                        edits.append((ins_pos, ins_pos, ocr_sub, "", ocr_sub))
            continue

        if tag != "replace":
            continue

        asr_sub = asr_stripped[i1:i2]
        ocr_sub = ocr_stripped[j1:j2]
        if not asr_sub or not ocr_sub or len(asr_sub) > 10 or len(ocr_sub) > 10:
            continue
        if len(asr_sub) == 1 and asr_sub in _SKIP_ONE_CHAR_REPLACE:
            continue

        orig_start = asr_orig_idx[i1]
        orig_end = asr_orig_idx[i2 - 1] + 1
        orig_span = working_asr[orig_start:orig_end]
        # Never collapse a sentence boundary (。！？\n) inside a replaced span
        if any(sep in orig_span for sep in ("。", "！", "？", "\n", "；", "：")):
            continue
        if _preserves_uppercase_acronym(orig_span, ocr_sub):
            continue

        strong_anchor = (left_anchor >= 2 and right_anchor >= 2) or (left_anchor >= 4) or (right_anchor >= 4)
        asr_ctx = _contextual_cjk_syllable(asr_stripped, i1) if len(asr_sub) == 1 else ""
        ocr_ctx = _contextual_cjk_syllable(ocr_stripped, j1) if len(ocr_sub) == 1 else ""
        if _is_de_di_downgrade(asr_sub, ocr_sub):
            continue
        if strong_anchor and _spans_phonetically_compatible(
            asr_sub,
            ocr_sub,
            total_anchor=left_anchor + right_anchor,
            asr_ctx_syl=asr_ctx,
            ocr_ctx_syl=ocr_ctx,
            left_anchor=left_anchor,
            right_anchor=right_anchor,
        ):
            if not _ocr_replacement_vetoed(
                veto_prefix_base + working_asr[:orig_start],
                orig_span,
                ocr_sub,
                working_asr[orig_end:],
            ):
                edits.append((orig_start, orig_end, ocr_sub, orig_span, ocr_sub))
        elif (
            ocr_mode == "ocr_first"
            and (
                (left_anchor + right_anchor >= 5 and (left_anchor >= 2 and right_anchor >= 2 or left_anchor >= 4 or right_anchor >= 4))
                or (max(left_anchor, right_anchor) >= 3 and len(asr_sub) <= 7 and len(ocr_sub) <= 7 and 0.45 <= (len(asr_sub) / max(1, len(ocr_sub))) <= 1.9)
            )
            and asr_sub not in _SKIP_ONE_CHAR_REPLACE
            and not _introduces_censored_initial(asr_sub, ocr_sub)
            and all(("\u4e00" <= c <= "\u9fff") or c.isascii() for c in ocr_sub)
            and not (asr_sub in ("囤", "和") and ocr_sub in ("围", "困", "团", "国"))
            and not (asr_sub == "甭" and ocr_sub in ("尔", "爾"))
            and not (
                orig_start > 0
                and any(c in working_asr[max(0, orig_start - 3) : orig_start] for c in ("。", "！", "？", "\n"))
            )
            and not (
                i1 == 0
                and len(ocr_sub) >= len(asr_sub) + 3
                and prev_scene_text
                and ocr_sub[:-len(asr_sub)] in _DEDUP_PUNCT_RE.sub("", prev_scene_text)[-16:]
            )
        ):
            # Guard against erasing a trailing comma-separated spoken clause when on-screen OCR ends early
            use_start, use_end, use_orig, use_asr_sub = orig_start, orig_end, orig_span, asr_sub
            if right_anchor == 0 and ("，" in orig_span or "," in orig_span) and len(asr_sub) >= len(ocr_sub) + 3:
                comma_rel = next((idx_c for idx_c, ch_c in enumerate(orig_span) if ch_c in ("，", ",")), -1)
                if comma_rel > 0:
                    use_end = orig_start + comma_rel
                    use_orig = working_asr[use_start:use_end]
                    use_asr_sub = "".join(ch for ch in use_orig if ch not in _ALL_PUNC_STRIP)
            # Preserve natural clause comma from OCR when expanding into a new clause (e.g. '下，养出那种软嫩透亮')
            rep_ocr = ocr_sub
            if len(ocr_sub) >= 4 and j2 > j1:
                raw_ocr_span = cleaned_ocr[ocr_orig_idx[j1] : ocr_orig_idx[j2 - 1] + 1].replace(",", "，")
                if (
                    raw_ocr_span != ocr_sub
                    and "，" in raw_ocr_span
                    and not re.search(r"[\u4e00-\u9fff][，、][A-Za-z]", raw_ocr_span)
                    and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9，、]+", raw_ocr_span)
                ):
                    rep_ocr = raw_ocr_span
            # In ocr_first mode, trust well-anchored on-screen subtitle wording unless LLM referee flags OCR stroke gibberish
            if use_asr_sub and not _ocr_replacement_vetoed(
                veto_prefix_base + working_asr[:use_start],
                use_orig,
                rep_ocr,
                working_asr[use_end:],
            ):
                edits.append((use_start, use_end, rep_ocr, use_orig, rep_ocr))
        elif (
            right_anchor >= 4
            and 2 <= len(ocr_sub) < len(asr_sub)
            and all("\u4e00" <= c <= "\u9fff" for c in asr_sub[-len(ocr_sub):] + ocr_sub)
        ):
            # When OCR starts mid-sentence after an unshared ASR prefix (e.g. '认准这个白桃' vs '佰草' before '集仙草油'),
            # check whether the rightmost len(ocr_sub) chars of asr_sub phonetically match ocr_sub.
            tail_k = len(ocr_sub)
            tail_asr = asr_stripped[i2 - tail_k : i2]
            t_orig_start = asr_orig_idx[i2 - tail_k]
            t_orig_span = working_asr[t_orig_start:orig_end]
            if not any(sep in t_orig_span for sep in ("。", "！", "？", "\n", "；", "：")):
                pa = [_normalize_syllable(lazy_pinyin(c)[0]) for c in tail_asr]
                po = [_normalize_syllable(lazy_pinyin(c)[0]) for c in ocr_sub]
                exact_cnt = sum(1 for x, y in zip(pa, po) if x == y)
                rhyme_ok = all(
                    (x == y) or (len(x) >= 2 and len(y) >= 2 and x[-2:] == y[-2:]) or _char_phonetic_compatible(ca, co)
                    for x, y, ca, co in zip(pa, po, tail_asr, ocr_sub)
                )
                if exact_cnt >= 1 and rhyme_ok:
                    edits.append((t_orig_start, orig_end, ocr_sub, t_orig_span, ocr_sub))
        elif (
            len(asr_sub) == len(ocr_sub) == 2
            and left_anchor + right_anchor >= 3
            and all("\u4e00" <= c <= "\u9fff" for c in asr_sub)
        ):
            # When an adjacent censored initial (e.g. OCR '之前录L姐' vs ASR '之前陆浪姐')
            # causes SequenceMatcher to merge a real CJK homophone ('陆'->'录') with a
            # pinyin-initial letter placeholder ('浪'<->'L'), fix only the CJK homophone
            # while keeping the uncensored spoken character intact.
            for k in (0, 1):
                ca, co = asr_sub[k], ocr_sub[k]
                other_a, other_o = asr_sub[1 - k], ocr_sub[1 - k]
                other_is_censor = (
                    other_o.isascii()
                    and other_o.isalpha()
                    and lazy_pinyin(other_a)[0][:1].lower() == other_o.lower()
                )
                if (
                    "\u4e00" <= co <= "\u9fff"
                    and ca != co
                    and ca not in _SKIP_ONE_CHAR_REPLACE
                    and other_is_censor
                    and _char_phonetic_compatible(ca, co)
                ):
                    c_start = asr_orig_idx[i1 + k]
                    c_end = c_start + 1
                    if not _ocr_replacement_vetoed(
                        veto_prefix_base + working_asr[:c_start],
                        ca,
                        co,
                        working_asr[c_end:],
                    ):
                        edits.append((c_start, c_end, co, ca, co))
                    break

    if not edits:
        return working_asr, replacements

    out_parts: List[str] = []
    cursor = 0
    for orig_start, orig_end, rep_text, old_span, new_span in edits:
        out_parts.append(working_asr[cursor:orig_start])
        out_parts.append(rep_text)
        cursor = orig_end
        replacements.append((old_span, new_span))
    out_parts.append(working_asr[cursor:])
    return "".join(out_parts), replacements


def _sliding_pinyin_replace(
    asr_text: str,
    ocr_clause: str,
    allow_two_char: bool = False,
    strict_unprompted: bool = False,
    protected_text: str = "",
    veto_prefix_base: str = "",
) -> Tuple[str, List[Tuple[str, str]]]:
    """
    Match `ocr_clause` (and its 2~5 char sub-terms) against `asr_text` using strict
    position-by-position syllable alignment (zero shift!).
    When `strict_unprompted=True`, sliced sub-windows out of longer OCR sentences require
    exact normalized pinyin on differing chars to prevent cross-initial word corruption
    (e.g. '特别强' sliced from '抗皱力特别强' overwriting '特别讲究' -> '特别强究').
    """
    replacements = []
    if not asr_text or not ocr_clause:
        return asr_text, replacements

    ocr_clause = _clean_ocr_stroke_artifacts(ocr_clause)
    orig_asr = asr_text
    working_asr = _align_asr_numerals_to_ocr(asr_text, ocr_clause)

    clean_clause = re.sub(r"^[-\s]+", "", ocr_clause).strip()
    if len(clean_clause) < 2:
        return (orig_asr if strict_unprompted else working_asr), replacements

    candidate_terms = [clean_clause]
    if allow_two_char:
        windows: Tuple[int, ...] = (5, 4, 3, 2)
    elif strict_unprompted and len(clean_clause) >= 7:
        # Do not slice 3-char generic glue snippets (e.g. '里特别', '认识她') out of long sentences
        windows = (5, 4)
    else:
        windows = (5, 4, 3)
    if len(clean_clause) >= 3:
        for w in windows:
            if len(clean_clause) > w:
                for k in range(len(clean_clause) - w + 1):
                    candidate_terms.append(clean_clause[k:k + w])

    new_asr = working_asr

    for term in candidate_terms:
        w_len = len(term)
        if w_len < 2:
            continue
        if w_len == 2 and term in _SKIP_TWO_CHAR_TERMS:
            continue

        spans = list(re.finditer(r"[^，。！？、；：,.!?\s]+", new_asr))
        offset = 0
        for sp in spans:
            seg_str = sp.group(0)
            if len(seg_str) < w_len:
                continue
            for i in range(len(seg_str) - w_len + 1):
                sub = seg_str[i:i + w_len]
                if sub == term:
                    continue
                if strict_unprompted and protected_text and sub in protected_text:
                    continue
                if w_len == 2 and not allow_two_char and not any(c.isascii() for c in term):
                    # Strict guard on unprompted 2-char Chinese swaps: require both chars exact pinyin
                    if not lazy_pinyin:
                        continue
                    p_sub = [_normalize_syllable(lazy_pinyin(c)[0]) if "\u4e00" <= c <= "\u9fff" else c.lower() for c in sub]
                    p_term = [_normalize_syllable(lazy_pinyin(c)[0]) if "\u4e00" <= c <= "\u9fff" else c.lower() for c in term]
                    if p_sub != p_term:
                        continue
                if w_len == 2 and any(c in "是的了着过吗呢啊吧" for c in sub):
                    continue

                if not all(_char_phonetic_compatible(ca, co) for ca, co in zip(sub, term)):
                    continue
                is_sliced_subwindow = strict_unprompted and (w_len < len(clean_clause))
                if is_sliced_subwindow and lazy_pinyin is not None:
                    # Sliced sub-windows (e.g. '特别强' out of '抗皱力特别强') must not swap differing initials like j<->q
                    sub_exact_ok = True
                    for ca, co in zip(sub, term):
                        if ca == co:
                            continue
                        if "\u4e00" <= ca <= "\u9fff" and "\u4e00" <= co <= "\u9fff":
                            if _normalize_syllable(lazy_pinyin(ca)[0]) != _normalize_syllable(lazy_pinyin(co)[0]):
                                sub_exact_ok = False
                                break
                        elif ca.lower() != co.lower():
                            sub_exact_ok = False
                            break
                    if not sub_exact_ok:
                        continue
                anchor_matches = sum(1 for ca, co in zip(sub, term) if ca.lower() == co.lower())
                exact_py_matches = sum(
                    1 for ca, co in zip(sub, term)
                    if not ca.isascii() and not co.isascii() and _normalize_syllable(lazy_pinyin(ca)[0]) == _normalize_syllable(lazy_pinyin(co)[0])
                ) if lazy_pinyin else 0

                if (
                    anchor_matches >= max(1, w_len - 2)
                    or (w_len >= 3 and exact_py_matches >= w_len - 1)
                    or (w_len == 2 and exact_py_matches == 2)
                ):
                    if _preserves_uppercase_acronym(sub, term) or _is_de_di_downgrade(sub, term):
                        continue
                    start_pos = sp.start() + offset + i
                    end_pos = start_pos + w_len
                    if strict_unprompted and _ocr_replacement_vetoed(
                        veto_prefix_base + new_asr[:start_pos],
                        sub,
                        term,
                        new_asr[end_pos:],
                    ):
                        continue
                    new_asr = new_asr[:start_pos] + term + new_asr[end_pos:]
                    offset += len(term) - w_len
                    replacements.append((sub, term))
                    break

    if strict_unprompted and not replacements:
        return orig_asr, replacements
    return new_asr, replacements


def _extract_verified_brand_terms(
    ocr_phrases: List[str],
    hotword_terms: Optional[List[str]] = None,
) -> List[str]:
    """Collect verified 2-3 char brand/entity nouns from explicit hotwords and compound product phrases across the video."""
    seen: List[str] = []

    def _add(term: str):
        term = term.strip()
        if term and len(term) in (2, 3) and _is_clean_brand_term(term) and term not in seen:
            seen.append(term)

    for hw in (hotword_terms or []):
        _add(hw)

    for raw in ocr_phrases:
        cleaned = _clean_ocr_stroke_artifacts(raw)
        for cl in re.split(r"[，。！？、；：,\s]+", cleaned):
            cl = cl.strip()
            if not cl:
                continue
            for name in _iter_brand_markers(cl):
                _add(name)
            for brand in _iter_brand_prefixes(cl):
                _add(brand)
    return seen


def _rescue_brand_homophones(
    text: str,
    brand_terms: List[str],
    protected_text: str = "",
) -> Tuple[str, List[Tuple[str, str]]]:
    """
    Rescue missed brand names across scenes when ASR outputs a same-slot homophone or
    close-rhyme near-homophone (e.g. '无语是致力于...' -> '谷雨是致力于...') and that scene's OCR dropped the brand.
    """
    if not text or not brand_terms or lazy_pinyin is None:
        return text, []

    corrected = text
    replacements: List[Tuple[str, str]] = []
    _FOLLOW_CUES = set("是的家牌这款瓶算主致专旗山精系")
    _LEAD_CUES_1 = set("用买叫选亏是")
    _LEAD_CUES_2 = ("认准", "联合", "我是", "多亏", "这款", "这个")

    for brand in brand_terms:
        w = len(brand)
        if w not in (2, 3):
            continue
        p_brand = [_normalize_syllable(lazy_pinyin(c)[0]) for c in brand]
        py_b_str = "".join(p_brand)

        i = 0
        while i <= len(corrected) - w:
            sub = corrected[i:i + w]
            if not all("\u4e00" <= c <= "\u9fff" for c in sub):
                i += 1
                continue
            if sub == brand or sub in brand_terms or sub in _HOTWORD_STOP_TERMS or sub in _GENERIC_DOMAIN_TERMS:
                i += 1
                continue
            if protected_text and sub in protected_text:
                i += 1
                continue

            p_sub = [_normalize_syllable(lazy_pinyin(c)[0]) for c in sub]
            strict_compat = all(_char_phonetic_compatible(ca, cb) for ca, cb in zip(sub, brand))

            exact_cnt = sum(1 for pa, pb in zip(p_sub, p_brand) if pa == pb)
            rhyme_ok = False
            if not strict_compat and exact_cnt >= w - 1:
                # Check remaining position shares exact final vowel/nasal & high overall syllable ratio
                finals_match = all(
                    (pa == pb)
                    or (len(pa) >= 2 and len(pb) >= 2 and pa[-2:] == pb[-2:])
                    or (pa[-1:] == pb[-1:])
                    for pa, pb in zip(p_sub, p_brand)
                )
                if finals_match and SequenceMatcher(None, "".join(p_sub), py_b_str).ratio() >= 0.72:
                    rhyme_ok = True

            if not (strict_compat or rhyme_ok):
                i += 1
                continue

            prev_ch = corrected[i - 1] if i > 0 else ""
            prev2 = corrected[max(0, i - 2):i]
            next_ch = corrected[i + w] if (i + w) < len(corrected) else ""
            at_clause_start = (i == 0) or (prev_ch in "，。！？、；：\n ")
            in_brand_slot = (
                (at_clause_start and next_ch in _FOLLOW_CUES)
                or (prev_ch in _LEAD_CUES_1)
                or (prev2 in _LEAD_CUES_2)
            )
            if rhyme_ok and not in_brand_slot:
                i += 1
                continue
            if strict_compat and w == 2 and not (exact_cnt == 2 or in_brand_slot):
                i += 1
                continue

            corrected = corrected[:i] + brand + corrected[i + w:]
            replacements.append((sub, brand))
            i += w

    return corrected, replacements


def _replace_homophones_with_ocr_phrases(
    asr_text: str,
    ocr_phrases: List[str],
    local_ocr_text: str = "",
    hotword_terms: Optional[List[str]] = None,
    ocr_mode: str = "phonetic",
    prev_scene_text: str = "",
    next_scene_text: str = "",
    product_anchor: str = "",
) -> Tuple[str, List[Tuple[str, str]]]:
    if not asr_text or lazy_pinyin is None:
        return asr_text, []

    corrected = asr_text
    replacements: List[Tuple[str, str]] = []
    veto_prefix_base = f"{product_anchor}{(prev_scene_text or '').strip()[-24:]}"

    # 1. User explicit hotwords take highest priority (support 2-char brand names cleanly)
    for hw in (hotword_terms or []):
        hw_clean = hw.strip()
        if len(hw_clean) < 2:
            continue
        corrected, reps = _sliding_pinyin_replace(corrected, hw_clean, allow_two_char=True, veto_prefix_base=veto_prefix_base)
        for r in reps:
            if r not in replacements:
                replacements.append(r)

    # 2. Same-scene OCR context-anchored replacement (fixes variable-length e.g. masen -> 妈生, 低PDP -> DPDP)
    if local_ocr_text:
        corrected, anchor_reps = _context_anchored_replace(
            corrected,
            local_ocr_text,
            ocr_mode=ocr_mode,
            prev_scene_text=prev_scene_text,
            next_scene_text=next_scene_text,
            product_anchor=product_anchor,
        )
        for r in anchor_reps:
            if r not in replacements:
                replacements.append(r)

    # 3. Global OCR clause sliding pinyin correction across scenes
    protected_local = _clean_ocr_stroke_artifacts(local_ocr_text or "")
    for ocr_raw in ocr_phrases:
        clauses = [c.strip() for c in re.split(r"[，。！？、；\s]+", ocr_raw) if len(c.strip()) >= 2]
        for clause in clauses:
            # Only explicit hotwords slice into 2-char sub-windows; OCR clauses only match 2-char if the whole clause is 2-char (e.g. '痞幼')
            is_exact_short = len(clause) == 2
            corrected, reps = _sliding_pinyin_replace(
                corrected,
                clause,
                allow_two_char=is_exact_short,
                strict_unprompted=True,
                protected_text=protected_local,
                veto_prefix_base=veto_prefix_base,
            )
            for r in reps:
                if r not in replacements:
                    replacements.append(r)

    # 4. Cross-scene verified brand-entity rescue for scenes where local OCR missed the brand name
    brand_terms = _extract_verified_brand_terms(ocr_phrases, hotword_terms=hotword_terms)
    if brand_terms:
        corrected, brand_reps = _rescue_brand_homophones(corrected, brand_terms, protected_text=protected_local)
        for r in brand_reps:
            if r not in replacements:
                replacements.append(r)

    return corrected, replacements


_DEDUP_PUNCT_RE = re.compile(r"[\s，。！？、；：:,.!?;\"'“”‘’…—\-~·]+")


def _dedup_clean(t: str) -> str:
    return _DEDUP_PUNCT_RE.sub("", t or "")


def _fuzzy_contains(big: str, small: str) -> bool:
    """small appears in big, allowing same-length homophone-compatible chars."""
    if not small or len(small) > len(big):
        return False
    if small in big:
        return True
    n = len(small)
    for i in range(len(big) - n + 1):
        if all(a == b or _char_phonetic_compatible(a, b) for a, b in zip(big[i:i + n], small)):
            return True
    return False


def _strip_leading_chars(text: str, n: int) -> str:
    """Remove the first n non-punctuation chars (and punctuation around them) from text."""
    cnt = 0
    i = 0
    while i < len(text) and cnt < n:
        if not _DEDUP_PUNCT_RE.fullmatch(text[i]):
            cnt += 1
        i += 1
    return text[i:].lstrip(" ，。！？、；：:,.!?;\n")


def _strip_trailing_chars(text: str, n: int) -> str:
    """Remove the last n non-punctuation chars (and punctuation around them) from text."""
    cnt = 0
    i = len(text)
    while i > 0 and cnt < n:
        i -= 1
        if not _DEDUP_PUNCT_RE.fullmatch(text[i]):
            cnt += 1
    return text[:i].rstrip(" ，。！？、；：:,.!?;\n")


def _homophone_prefix_len(s1: str, s2: str) -> int:
    """Return number of leading characters in s1 and s2 that are identical or homophones."""
    k = 0
    for a, b in zip(s1, s2):
        if a == b or _char_phonetic_compatible(a, b):
            k += 1
        else:
            break
    return k


def _homophone_overlap_tail_head(prev_c: str, cur_c: str, min_overlap: int = 4) -> int:
    """
    Find longest suffix of prev_c (length >= min_overlap) that matches a prefix of cur_c
    (allowing homophone-compatible characters).
    Example: prev_c = '紧致修红提亮妆前用还能让底妆更服帖', cur_c = '妆前用还能让底妆更服帖今天拍一发十'
    -> returns 11 ('妆前用还能让底妆更服帖')
    """
    max_k = min(len(prev_c), len(cur_c))
    for k in range(max_k, min_overlap - 1, -1):
        tail = prev_c[-k:]
        head = cur_c[:k]
        if tail == head or all(a == b or _char_phonetic_compatible(a, b) for a, b in zip(tail, head)):
            return k
    return 0


def _clean_final_scene_subtitles(scenes: List[Dict]) -> int:
    """Normalize stray Traditional glyphs, fixed domain typos (皂甘->皂苷), and skincare context homophones."""
    changed = 0
    _SMELL_RE = re.compile(r"(?:香味|香香|气味|臭味|异味|味道|闻着|鼻子|嗅)")
    _SKIN_RE = re.compile(r"(?:脸|眼|额|颈|皮肤|肌肤|干巴|裂口|皱纹|干纹|细纹|纹)")
    for idx, s in enumerate(scenes):
        raw = s.get("text")
        if not raw:
            continue
        cleaned = (
            raw.translate(_TRAD_TO_SIMP_MAP)
            .replace("涼", "凉")
            .replace("皂甘", "皂苷")
            .replace("冠肤", "灌肤")
            .replace("亲油不清水", "亲油不亲水")
        )
        # Collapse accidental ASR 2-char function-word stutters (e.g. "会是会是" -> "会是")
        cleaned = re.sub(r"(会是|就是|都是|还是|也是|可以|真的|这个|那个)\1", r"\1", cleaned)
        # Normalize mixed Chinese-Arabic ASR ITN artifacts (e.g. "三四10" -> "三四十", "10几岁" -> "十几岁")
        cleaned = re.sub(r"(?<=[一二三四五六七八九两])10", "十", cleaned)
        cleaned = re.sub(r"(?<![\d.])10(?=[几来余](?:岁|岁半|年|天|个|块|万)|来岁)", "十", cleaned)
        if "闻出来" in cleaned:
            prev_raw = scenes[idx - 1].get("text", "") if idx > 0 else ""
            ctx = f"{prev_raw} {cleaned}"
            if _SKIN_RE.search(ctx) and not _SMELL_RE.search(ctx):
                cleaned = cleaned.replace("闻出来", "纹出来")
        if cleaned != raw:
            s["text"] = cleaned
            changed += 1
    return changed


_DEDUP_FORBID_DIFF_CHARS = set("不没无非别莫你我他她它零一二两三四五六七八九十百千万0123456789")
_DEDUP_PARALLEL_NOUN_CHARS = set("水乳霜油膏液膜粉露胶泥皂精华洁面眼唇颈手")


def _is_parallel_distinct_pair(span_a: str, span_b: str) -> bool:
    """
    Return True when two high-similarity strings are actually distinct parallel items
    rather than fuzzy duplicates (e.g. '3瓶一模一样的乳' vs '3瓶一模一样的霜',
    '1瓶正装精粹水' vs '1瓶正装精粹乳', '第1瓶' vs '第2瓶', '早上用...' vs '晚上用...').
    """
    if not span_a or not span_b or span_a == span_b:
        return False
    sm = SequenceMatcher(None, span_a, span_b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace":
            continue
        seg_a = span_a[i1:i2]
        seg_b = span_b[j1:j2]
        if any(c in _DEDUP_FORBID_DIFF_CHARS for c in seg_a) or any(c in _DEDUP_FORBID_DIFF_CHARS for c in seg_b):
            return True
        is_phonetic = (
            len(seg_a) == len(seg_b)
            and all(x == y or _char_phonetic_compatible(x, y) for x, y in zip(seg_a, seg_b))
        )
        if not is_phonetic:
            touches_head = (i1 == 0 and j1 == 0)
            touches_tail = (i2 == len(span_a) and j2 == len(span_b))
            if touches_head or touches_tail:
                return True
            if any(c in _DEDUP_PARALLEL_NOUN_CHARS for c in seg_a) and any(
                c in _DEDUP_PARALLEL_NOUN_CHARS for c in seg_b
            ):
                return True
    return False


def _near_homophone_span_match(span_a: str, span_b: str) -> bool:
    """
    Check if two equal-length clauses (len >= 5) match everywhere except at most 1 interior
    character (e.g. '深层淡纹紧脸' vs '深层淡嫩紧脸', '但谷雨他们家' vs '但国雨他们家'),
    without flipping polarity, pronouns, or numerals.
    """
    if not span_a or len(span_a) != len(span_b) or len(span_a) < 5:
        return False
    mismatches = [
        (idx, a, b)
        for idx, (a, b) in enumerate(zip(span_a, span_b))
        if a != b and not _char_phonetic_compatible(a, b)
    ]
    if len(mismatches) != 1:
        return False
    idx, ca, cb = mismatches[0]
    if idx == 0 or idx == len(span_a) - 1:
        return False
    if ca in _DEDUP_FORBID_DIFF_CHARS or cb in _DEDUP_FORBID_DIFF_CHARS:
        return False
    return (len(span_a) - 1) / float(len(span_a)) >= 0.80


def dedup_cross_scene_text(scenes: List[Dict], log_callback=None) -> int:
    """
    Remove sentences or clauses repeated across adjacent scenes:
    1. Multi-clause internal dedup inside the same scene (e.g. '一句话\\n一句话').
    2. Forward check: Current scene text is contained in one of the previous 2 non-empty scenes -> cleared.
    3. Backward check: Previous scene is a short fragment (e.g. '因为二十五岁以后') that is repeated at the
       start of the current scene ('因为25岁以后，光补水只能解决干燥问题') -> strip the repeated prefix from
       current scene (or if current scene is identical, clear the duplicate).
    4. Tail-to-head overlap: The end of the previous scene is repeated at the beginning of the current scene
       (e.g. prev='A，B', cur='B，C') -> strip 'B' from the beginning of cur (or end of prev if cur is pure 'B').
    5. Clause-level subset: If current scene has multiple clauses and its first clause already appeared in the
       previous scene, strip that duplicate leading clause.
    Returns number of scenes modified.
    """
    if not scenes:
        return 0
    changed = _clean_final_scene_subtitles(scenes)

    # Pass 0: Intra-scene clause deduplication (remove duplicate clauses within the same scene)
    for s in scenes:
        raw = (s.get("text") or "").strip()
        if not raw:
            continue
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) > 1:
            unique_lines = []
            for ln in lines:
                ln_c = _normalize_numerals_to_cn(_dedup_clean(ln))
                if not ln_c:
                    continue
                if any(_fuzzy_contains(_normalize_numerals_to_cn(_dedup_clean(prev_ln)), ln_c) for prev_ln in unique_lines):
                    continue
                unique_lines.append(ln)
            new_raw = "\n".join(unique_lines)
            if new_raw != raw:
                s["text"] = new_raw
                changed += 1

    prev_idx: List[int] = []  # indices of previous non-empty scenes
    for i, s in enumerate(scenes):
        cur = (s.get("text") or "").strip()
        cur_c = _normalize_numerals_to_cn(_dedup_clean(cur))
        if not cur_c:
            continue

        # Rule 1: Current scene text is fully contained in (or nearly identical to) one of the recent 2 non-empty scenes
        dup = False
        if len(cur_c) >= 3:
            for j in prev_idx[-2:]:
                prev_full_c = _normalize_numerals_to_cn(_dedup_clean(scenes[j].get("text") or ""))
                if not prev_full_c:
                    continue
                if _fuzzy_contains(prev_full_c, cur_c):
                    # Only spare very short parallel rhetoric like "它很贵" vs "它更贵" (which _fuzzy_contains already distinguishes)
                    dup = True
                    break
                if (
                    j == prev_idx[-1]
                    and len(prev_full_c) >= 8
                    and len(cur_c) >= 8
                    and abs(len(prev_full_c) - len(cur_c)) <= 2
                    and (prev_full_c[:3] == cur_c[:3] or prev_full_c[-3:] == cur_c[-3:])
                    and not _is_parallel_distinct_pair(prev_full_c, cur_c)
                    and SequenceMatcher(None, prev_full_c, cur_c).ratio() >= 0.80
                ):
                    dup = True
                    break
                # Condensed/omitted duplicate (e.g. prev='还复配了能渗透...的千日菊和胶原肽', cur='还复配了千日菊和胶原肽')
                if (
                    j == prev_idx[-1]
                    and len(cur_c) >= 6
                    and len(prev_full_c) > len(cur_c) + 2
                    and cur_c[:3] in prev_full_c[:8]
                    and cur_c[-3:] in prev_full_c[-6:]
                    and sum(b.size for b in SequenceMatcher(None, prev_full_c, cur_c, autojunk=False).get_matching_blocks()) >= len(cur_c) - 1
                ):
                    dup = True
                    break
        if dup:
            # Before clearing `cur`, check if `cur` is the exact trailing clause of `prev_idx[-1]`!
            # If so, and `cur` matches its own on-screen `ocr_subtitle`, keep `cur` on its own scene and trim the tail from `prev_idx[-1]`!
            handed_over = False
            if prev_idx:
                last_i = prev_idx[-1]
                prev_raw = (scenes[last_i].get("text") or "").strip()
                raw_cur_c = _dedup_clean(cur)
                raw_prev_c = _dedup_clean(prev_raw)
                overlap_k = _homophone_overlap_tail_head(raw_prev_c, raw_cur_c, min_overlap=4)
                if overlap_k >= 4 and overlap_k == len(raw_cur_c) and len(raw_prev_c) > overlap_k:
                    trimmed_prev = _strip_trailing_chars(prev_raw, overlap_k)
                    if trimmed_prev:
                        scenes[last_i]["text"] = trimmed_prev
                        handed_over = True
                        changed += 1
                        if log_callback:
                            log_callback(f"  🧹 分镜 #{scenes[last_i].get('index')} 移交跨镜头尾部台词至 #{s.get('index')}")
            if handed_over:
                prev_idx.append(i)
                continue

            s["text"] = ""
            changed += 1
            if log_callback:
                log_callback(f"  🧹 分镜 #{s.get('index')} 与前文重复，已去重")
            continue

        # Rule 2: Previous scene is a short prefix/subset of the current longer scene!
        # Example: Scene #8 = '因为二十五岁以后', Scene #9 = '因为25岁以后，光补水只能解决干燥问题'
        if prev_idx:
            last_i = prev_idx[-1]
            prev_raw = (scenes[last_i].get("text") or "").strip()
            prev_c = _normalize_numerals_to_cn(_dedup_clean(prev_raw))

            if prev_c and len(prev_c) >= 4:
                # 2a. Check if current scene starts with previous scene (or shares >=75% prefix / 1-interior-char ASR slip of prev_c)
                aligned_cur, c_starts, c_ends = _align_asr_numerals_with_map(cur, prev_raw)
                aligned_prev = _align_asr_numerals_to_ocr(prev_raw, aligned_cur)
                al_prev_c = _dedup_clean(aligned_prev)
                al_cur_c = _dedup_clean(aligned_cur)
                pref_k = max(
                    _homophone_prefix_len(prev_c, cur_c),
                    _homophone_prefix_len(al_prev_c, al_cur_c),
                )
                eff_prev_len = min(len(prev_c), len(al_prev_c)) if al_prev_c else len(prev_c)
                raw_cur_c = _dedup_clean(cur)
                raw_prev_c = _dedup_clean(prev_raw)
                near_pref = (
                    len(raw_prev_c) >= 5
                    and len(raw_cur_c) > len(raw_prev_c)
                    and _near_homophone_span_match(raw_prev_c, raw_cur_c[:len(raw_prev_c)])
                )
                partial_prefix_ok = pref_k >= 4 and pref_k >= 0.75 * eff_prev_len and pref_k < max(len(cur_c), len(al_cur_c))
                if partial_prefix_ok:
                    if _is_parallel_distinct_pair(prev_c, cur_c):
                        partial_prefix_ok = False
                    elif pref_k < eff_prev_len:
                        # When prev_c itself has an unmatched tail (e.g. '3瓶一模一样的乳' vs '3瓶一模一样的霜'
                        # or '1瓶正装精粹水' vs '1瓶正装精粹乳液'), only strip if cur is genuinely a longer
                        # continuation and prev's trailing char is a filler or phonetic slip, never a distinct noun.
                        prev_tail = prev_c[pref_k:]
                        cur_next = cur_c[pref_k : pref_k + len(prev_tail)]
                        tail_is_filler = len(prev_tail) == 1 and prev_tail in "的了啊呢吧吗呀哇哦嘛着过"
                        tail_is_phonetic = bool(
                            prev_tail
                            and len(prev_tail) == len(cur_next)
                            and all(x == y or _char_phonetic_compatible(x, y) for x, y in zip(prev_tail, cur_next))
                        )
                        if len(cur_c) < len(prev_c) + 2 or not (tail_is_filler or tail_is_phonetic):
                            partial_prefix_ok = False
                if partial_prefix_ok or near_pref:
                    raw_k = len(al_prev_c) if near_pref else _homophone_prefix_len(al_prev_c, al_cur_c)
                    if raw_k < 3:
                        # Non-numeral prefix discrepancy: strip the first clause if cur has a comma
                        first_parts = re.split(r"[，。！？、；,]+", cur, maxsplit=1)
                        if len(first_parts) == 2 and len(_dedup_clean(first_parts[0])) <= len(prev_c) + 2:
                            new_txt = first_parts[1].strip(" ，。！？、；：:,.!?;\n")
                        else:
                            new_txt = ""
                    else:
                        stripped_aligned = _strip_leading_chars(aligned_cur, raw_k)
                        cut_aligned = len(aligned_cur) - len(stripped_aligned)
                        if cut_aligned <= 0:
                            new_txt = ""
                        elif cut_aligned < len(c_starts):
                            new_txt = cur[c_starts[cut_aligned]:].lstrip(" ，。！？、；：:,.!?;\n")
                        else:
                            new_txt = cur[c_ends[-1]:].lstrip(" ，。！？、；：:,.!?;\n")

                    if new_txt and len(_dedup_clean(new_txt)) >= 2:
                        s["text"] = new_txt
                        cur = new_txt
                        cur_c = _normalize_numerals_to_cn(_dedup_clean(cur))
                        changed += 1
                        if log_callback:
                            log_callback(f"  🧹 分镜 #{s.get('index')} 剥离与上一分镜重复的开头")

                # 2b. Check tail-to-head overlap: end of prev_raw is repeated at the start of cur
                # Example: prev = '紧致、修红，妆前用还能让底妆更服帖', cur = '妆前用还能让底妆更服帖，特别好用'
                raw_cur_c = _dedup_clean(cur)
                raw_prev_c = _dedup_clean(prev_raw)
                overlap_k = _homophone_overlap_tail_head(raw_prev_c, raw_cur_c, min_overlap=4)
                if overlap_k >= 4 and overlap_k < len(raw_cur_c):
                    new_txt = _strip_leading_chars(cur, overlap_k)
                    if new_txt and len(_dedup_clean(new_txt)) >= 2:
                        s["text"] = new_txt
                        cur = new_txt
                        cur_c = _normalize_numerals_to_cn(_dedup_clean(cur))
                        changed += 1
                        if log_callback:
                            log_callback(f"  🧹 分镜 #{s.get('index')} 剥离跨镜头重叠分句")
                elif overlap_k >= 4 and overlap_k == len(raw_cur_c) and len(raw_prev_c) > overlap_k:
                    # Current scene is 100% the tail of previous scene!
                    # Strip that tail from previous scene so current scene keeps its own on-screen subtitle!
                    trimmed_prev = _strip_trailing_chars(prev_raw, overlap_k)
                    if trimmed_prev:
                        scenes[last_i]["text"] = trimmed_prev
                        changed += 1
                        if log_callback:
                            log_callback(f"  🧹 分镜 #{scenes[last_i].get('index')} 移交跨镜头尾部台词至 #{s.get('index')}")

        if (s.get("text") or "").strip():
            prev_idx.append(i)
    return changed



def _clean_orphan_quotes(text: str) -> str:
    """Remove empty quote shells (e.g. '“。”') and unmatched curly quotes split across scenes."""
    if not text:
        return ""
    s = re.sub(r"[“‘\"']+[，。！？、；：:,.!?;…\-\s]*[”’\"']+", "", text)
    for open_q, close_q in (("“", "”"), ("‘", "’")):
        n_open, n_close = s.count(open_q), s.count(close_q)
        while n_open > n_close:
            idx = s.rfind(open_q)
            if idx == -1:
                break
            s = s[:idx] + s[idx + 1:]
            n_open -= 1
        while n_close > n_open:
            idx = s.find(close_q)
            if idx == -1:
                break
            s = s[:idx] + s[idx + 1:]
            n_close -= 1
    s = re.sub(r"^[，。！？、；,;:\s]+", "", s).strip()
    if not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", s):
        return ""
    return s


def _split_prev_overflow_at_ocr(
    prev_txt: str,
    prev_ocr: str,
    cur_ocr: str,
) -> Optional[Tuple[str, str]]:
    """
    When `prev_txt` swallowed the spoken clause belonging to an empty subsequent scene whose
    `cur_ocr` starts mid-sentence (e.g. S30 ends with '...胶原肽融入每一个眼纹、法令纹、颈纹，'
    while S31 OCR is '融进每一根'), split `prev_txt` cleanly at `cur_ocr` and return
    `(trimmed_prev_txt, cur_ocr_plus_tail)`.
    """
    edge_strip = " ，。！？、；：:,.!?;“”‘’\"'()（）[]【】《》 \t\n"
    cur_clean = (cur_ocr or "").strip(edge_strip)
    if not prev_txt or not cur_clean:
        return None
    o_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", cur_clean)
    if len(o_norm) < 4:
        return None

    nb_chars = []
    nb_pos = []
    for idx, ch in enumerate(prev_txt):
        if re.match(r"[\u4e00-\u9fffA-Za-z0-9]", ch):
            nb_chars.append(ch.lower())
            nb_pos.append(idx)
    nb_norm = "".join(nb_chars)
    w = len(o_norm)
    if len(nb_norm) < w + 6:
        return None

    o_lo = o_norm.lower()
    prev_o_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", prev_ocr or "").lower()
    best_p: Optional[int] = None
    best_score = 0.0
    for p in range(6, len(nb_norm) - w + 1):
        # Never cut inside the portion already confirmed by the previous scene's own OCR
        if prev_o_norm and prev_o_norm in nb_norm[max(0, p - 2) :]:
            continue
        sub = nb_norm[p : p + w]
        if not (sub[0] == o_lo[0] or _char_phonetic_compatible(sub[0], o_lo[0])):
            continue
        aligned_eq = sum(1 for a, b in zip(sub, o_lo) if a == b)
        has_2char_anchor = any(sub[k : k + 2] == o_lo[k : k + 2] for k in range(w - 1))
        if not has_2char_anchor or aligned_eq < max(3, int(round(w * 0.6))):
            continue
        p_ratio = SequenceMatcher(None, _to_fuzzy_pinyin(sub), _to_fuzzy_pinyin(o_lo)).ratio()
        score = aligned_eq / float(w) + 0.5 * p_ratio
        if (aligned_eq / float(w) >= 0.60 and p_ratio >= 0.60) or p_ratio >= 0.80:
            if score > best_score:
                best_score = score
                best_p = p

    if best_p is None:
        return None

    split_idx = nb_pos[best_p]
    tail_idx = nb_pos[best_p + w - 1] + 1
    trimmed_prev = prev_txt[:split_idx].rstrip(" ，、,")
    if len(re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", trimmed_prev)) < 4:
        return None
    if not trimmed_prev.endswith(("。", "！", "？")):
        trimmed_prev += "，"
    remainder_tail = prev_txt[tail_idx:].lstrip(" ，、,")
    merged_cur = cur_clean + remainder_tail
    return trimmed_prev, merged_cur


def _subtract_ocr_from_clause(part: str, ocr_txt: str) -> Tuple[bool, str, bool]:
    """
    Check if part matches or contains ocr_txt (including numeral notation differences like 200 vs 两百):
    1. If part is covered by ocr_txt (or identical), return (True, "", True) [full removal, skip separator].
    2. If part starts with ocr_txt, strip only the prefix and return (True, remainder, False) [keep remaining words like '淡纹'].
    3. If part ends with ocr_txt, strip only the suffix and return (True, remainder, False).
    """
    edge_strip = " ，。！？、；：:,.!?;“”‘’\"'()（）[]【】《》 \t\n"
    part_clean = part.strip(edge_strip)
    ocr_clean = ocr_txt.strip(edge_strip)
    if not part_clean or not ocr_clean:
        return False, part, False

    work_part, p_starts, p_ends = _align_asr_numerals_with_map(part_clean, ocr_clean)
    work_ocr = _align_asr_numerals_to_ocr(ocr_clean, work_part)

    # Case 1: Exact or phonetic full match
    if work_part == work_ocr or (len(work_part) == len(work_ocr) and all(_char_phonetic_compatible(a, b) for a, b in zip(work_part, work_ocr))):
        return True, "", True

    # Case 2: work_part is shorter and fully contained in work_ocr
    if len(work_part) < len(work_ocr):
        if work_part in work_ocr:
            return True, "", True
        if not _is_parallel_distinct_pair(work_part, work_ocr):
            sim = SequenceMatcher(None, _to_fuzzy_pinyin(work_part), _to_fuzzy_pinyin(work_ocr)).ratio()
            if sim >= 0.85:
                return True, "", True

    # Case 3: work_part is longer and starts with work_ocr
    n_ocr = len(work_ocr)
    head = work_part[:n_ocr]
    if (
        head == work_ocr
        or (len(head) == n_ocr and all(_char_phonetic_compatible(a, b) for a, b in zip(head, work_ocr)))
        or _near_homophone_span_match(head, work_ocr)
    ):
        orig_cut = p_ends[n_ocr - 1] if 0 < n_ocr <= len(p_ends) else len(part_clean)
        remainder = part_clean[orig_cut:].lstrip(" ，。！？、；：:,.!?;、”’")
        return True, remainder, not bool(remainder)

    # Case 4: work_part is longer and ends with work_ocr
    tail = work_part[-n_ocr:]
    if (
        tail == work_ocr
        or (len(tail) == n_ocr and all(_char_phonetic_compatible(a, b) for a, b in zip(tail, work_ocr)))
        or _near_homophone_span_match(tail, work_ocr)
    ):
        start_w = len(work_part) - n_ocr
        orig_end = p_starts[start_w] if 0 <= start_w < len(p_starts) else 0
        remainder = part_clean[:orig_end].rstrip(" ，。！？、；：:,.!?;、“‘")
        return True, remainder, not bool(remainder)

    # Fallback near-match for single character OCR variance
    if not _is_parallel_distinct_pair(work_part, work_ocr):
        sim = SequenceMatcher(None, _to_fuzzy_pinyin(work_part), _to_fuzzy_pinyin(work_ocr)).ratio()
        if sim >= 0.85 and abs(len(work_part) - len(work_ocr)) <= 1:
            return True, "", True

    return False, part, False


def fuse_asr_and_ocr_for_scenes(
    scenes: List[Dict],
    ocr_map: Dict[int, str],
    log_callback=None,
    hotwords: Optional[str] = None,
    ocr_mode: str = "phonetic",
    aux_texts: Optional[List[str]] = None,
) -> int:
    """
    Fuse ASR speech recognition results with Baidu PP-OCRv5 Dual-Band subtitle results:
    1. Correct homophone / brand name errors in ASR using phonetic-gated OCR subtitles & user hotwords.
    2. Re-align multi-clause ASR sentences to individual scenes using each scene's on-screen OCR subtitle,
       so no scene is left blank when a subtitle is clearly shown on screen.
    Returns number of scenes improved/corrected by OCR.
    """
    hotword_terms = [t.strip() for t in re.split(r"[,，、;\n]+", hotwords or "") if len(t.strip()) >= 2]
    if aux_texts:
        aux_hw_str = extract_hotwords_from_ocr({}, aux_texts=aux_texts, max_terms=6, max_total_chars=24, require_multi_aux=False)
        for t in aux_hw_str.split(","):
            t = t.strip()
            if len(t) >= 2 and t not in hotword_terms:
                hotword_terms.append(t)
    if not scenes:
        return 0

    ocr_map = ocr_map or {}
    has_ocr_or_hotwords = bool(ocr_map or hotword_terms)
    all_ocr_phrases = [txt for txt in ocr_map.values() if txt.strip()]
    verified_brands_pre = _extract_verified_brand_terms(
        [_clean_ocr_stroke_artifacts(t) for t in all_ocr_phrases],
        hotword_terms=hotword_terms,
    ) if has_ocr_or_hotwords else []
    product_anchor = ""
    if has_ocr_or_hotwords:
        try:
            from .text_referee import build_product_anchor
            ordered_ocrs = [
                _clean_ocr_stroke_artifacts((ocr_map.get(s.get("index", i + 1)) or "").strip())
                for i, s in enumerate(scenes)
            ]
            product_anchor = build_product_anchor(ordered_ocrs, verified_brands=verified_brands_pre)
        except Exception:
            product_anchor = ""
    improved_count = 0

    # Pass 1: Local context-anchored + global homophone & brand name correction
    if has_ocr_or_hotwords:
        for i, s in enumerate(scenes):
            asr_txt = (s.get("text") or "").strip()
            if not asr_txt:
                continue
            s_idx = s.get("index", i + 1)
            local_ocr = (ocr_map.get(s_idx) or "").strip()
            prev_txt = (scenes[i - 1].get("text") or "").strip() if i > 0 else ""
            next_txt = (scenes[i + 1].get("text") or "").strip() if i + 1 < len(scenes) else ""
            corrected_txt, reps = _replace_homophones_with_ocr_phrases(
                asr_txt,
                all_ocr_phrases,
                local_ocr_text=local_ocr,
                hotword_terms=hotword_terms,
                ocr_mode=ocr_mode,
                prev_scene_text=prev_txt,
                next_scene_text=next_txt,
                product_anchor=product_anchor,
            )
            if corrected_txt != asr_txt:
                s["text"] = corrected_txt
                improved_count += 1
                if log_callback and reps:
                    rep_str = ", ".join([f"「{old}」→「{new}」" for old, new in reps])
                    log_callback(f"  🎯 分镜 #{s.get('index')} 字幕OCR纠错: {rep_str}")

    # Pass 2: Scene-by-scene alignment & empty-scene backfill
    for i, s in enumerate(scenes):
        if not has_ocr_or_hotwords:
            break
        s_idx = s.get("index", i + 1)
        ocr_txt = _clean_ocr_stroke_artifacts((ocr_map.get(s_idx) or "").strip())
        asr_txt = (s.get("text") or "").strip()
        if not ocr_txt:
            continue

        if not asr_txt:
            # Scene was left empty by ASR, but has a verified centered subtitle on screen!
            matched_asr_sources: List[str] = []
            for nb_offset in (-1, 1, -2, 2):
                nb_i = i + nb_offset
                if 0 <= nb_i < len(scenes):
                    nb_txt = (scenes[nb_i].get("text") or "").strip()
                    if not nb_txt:
                        continue
                    nb_clauses = [c for c in re.split(r"([，。！？、；：:\n]+)", nb_txt) if c]
                    rebuilt = []
                    removed_any = False
                    matched_parts_in_nb: List[str] = []
                    skip_next_sep = False
                    removed_indices: List[int] = []
                    kept_indices: List[int] = []
                    partial_kept_after = False
                    partial_kept_before = False
                    for c_idx, part in enumerate(nb_clauses):
                        if skip_next_sep and re.fullmatch(r"[，。！？、；：:\n]+", part):
                            skip_next_sep = False
                            continue
                        skip_next_sep = False
                        part_clean = part.strip()
                        if len(part_clean) >= 2 and not re.fullmatch(r"[，。！？、；：:\n]+", part_clean):
                            matched, remainder, skip_sep = _subtract_ocr_from_clause(part, ocr_txt)
                            if matched:
                                removed_any = True
                                matched_parts_in_nb.append(part_clean)
                                if skip_sep:
                                    skip_next_sep = True
                                if remainder:
                                    p_c = part_clean.strip(" ，。！？、；：:,.!?; \t\n")
                                    if p_c.endswith(remainder) and not p_c.startswith(remainder):
                                        partial_kept_after = True
                                    elif p_c.startswith(remainder) and not p_c.endswith(remainder):
                                        partial_kept_before = True
                                    rebuilt.append(remainder)
                                else:
                                    removed_indices.append(c_idx)
                                continue
                        if not re.fullmatch(r"[，。！？、；：:\n\s]+", part_clean):
                            kept_indices.append(c_idx)
                        rebuilt.append(part)
                    if removed_any:
                        matched_asr_sources.extend(matched_parts_in_nb)
                        has_kept_after = partial_kept_after or any(k > r for k in kept_indices for r in removed_indices)
                        has_kept_before = partial_kept_before or any(k < r for k in kept_indices for r in removed_indices)
                        chronology_ok = not (
                            (nb_offset < 0 and has_kept_after)
                            or (nb_offset > 0 and has_kept_before)
                        )
                        cleaned_nb = _clean_orphan_quotes("".join(rebuilt).strip(" ，。！？、；,：:"))
                        nb_s_idx = scenes[nb_i].get("index", nb_i + 1)
                        nb_ocr = _clean_ocr_stroke_artifacts((ocr_map.get(nb_s_idx) or "").strip())
                        cleaned_nb_spoken = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", cleaned_nb)
                        if (
                            cleaned_nb
                            and len(cleaned_nb_spoken) >= 2
                            and chronology_ok
                            and not (nb_ocr and _subtract_ocr_from_clause(ocr_txt, nb_ocr)[0])
                        ):
                            scenes[nb_i]["text"] = cleaned_nb
            backfill_txt = ocr_txt
            if not matched_asr_sources and i > 0:
                prev_txt_raw = (scenes[i - 1].get("text") or "").strip()
                prev_s_idx = scenes[i - 1].get("index", i)
                prev_ocr_raw = _clean_ocr_stroke_artifacts((ocr_map.get(prev_s_idx) or "").strip())
                split_res = _split_prev_overflow_at_ocr(prev_txt_raw, prev_ocr_raw, ocr_txt)
                if split_res is not None:
                    scenes[i - 1]["text"], backfill_txt = split_res
            if matched_asr_sources and lazy_pinyin is not None:
                # Restore self-censored pinyin-initial letters (e.g. OCR '录L姐' <- spoken '陆浪姐' => '录浪姐')
                src_blob = "".join(matched_asr_sources)
                sm_bf = SequenceMatcher(None, backfill_txt, src_blob)
                restored_parts: List[str] = []
                for tag, i1, i2, j1, j2 in sm_bf.get_opcodes():
                    o_chunk = backfill_txt[i1:i2]
                    a_chunk = src_blob[j1:j2]
                    if tag == "replace" and len(o_chunk) == len(a_chunk):
                        for oc, ac in zip(o_chunk, a_chunk):
                            if (
                                oc.isascii()
                                and oc.isalpha()
                                and "\u4e00" <= ac <= "\u9fff"
                                and lazy_pinyin(ac)[0][:1].lower() == oc.lower()
                            ):
                                restored_parts.append(ac)
                            else:
                                restored_parts.append(oc)
                    elif tag != "insert":
                        restored_parts.append(o_chunk)
                if restored_parts:
                    backfill_txt = "".join(restored_parts)
            s["text"] = backfill_txt
            improved_count += 1

        s["ocr_subtitle"] = ocr_txt

    # Pass 3: Lightweight local BERT MaskedLM referee for non-homophone ASR/OCR spans,
    # cross-scene brand rescue, and contextual homophone disambiguation
    try:
        from .text_referee import refine_scenes_with_bert
        cleaned_ocr_map = {
            k: _clean_ocr_stroke_artifacts(v) for k, v in (ocr_map or {}).items() if v
        }
        verified_brands = _extract_verified_brand_terms(
            list(cleaned_ocr_map.values()),
            hotword_terms=hotword_terms,
        )
        improved_count += refine_scenes_with_bert(
            scenes,
            ocr_map=cleaned_ocr_map,
            verified_brands=verified_brands,
            ocr_mode=ocr_mode,
            log_callback=log_callback,
        )
    except Exception as e:
        logger.debug(f"Text referee pass skipped: {e}")

    improved_count += dedup_cross_scene_text(scenes, log_callback)
    for s in scenes:
        raw_t = s.get("text") or ""
        if any(q in raw_t for q in ("“", "”", "‘", "’")):
            cleaned_t = _clean_orphan_quotes(raw_t)
            if cleaned_t and cleaned_t != raw_t:
                s["text"] = cleaned_t
    return improved_count

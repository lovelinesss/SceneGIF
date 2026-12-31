"""
Local LLM Text Referee (Qwen3-0.6B INT4 KLD ONNX via onnxruntime-genai).

Acts as an unbiased contextual language model referee during ASR/OCR subtitle
fusion (`subtitle_ocr.fuse_asr_and_ocr_for_scenes`), resolving:
1. Vetoing OCR stroke artifacts / grammatical corruptions (千日菊->千目菊, 干皮->于皮,
   下颌线->下领线, 亲油不亲水->亲油不清水) when same-scene Pass-1 proposes them.
2. Evaluating non-homophone, punctuation-shifted & length-varying ASR-vs-OCR spans
   (护肤宣->贵妇圈, ，涂脸涂->糊脸，只能, 瘪的地方->干瘪的地方, 往脸上都->松垮的地方往上兜),
   partial-anchor slicing (看上->加上), compound acronym comma fixes (皂苷，CK->皂苷CK，),
   and cross-scene next-OCR head spillover (你要是不小->你要是不想).
3. Contextual confusable-character disambiguation without requiring OCR
   (e.g. 闻 vs 纹, 燥 vs 躁).
4. Context-aware brand name rescue across scenes (e.g. 无语->谷雨 when talking
   about skincare brands, while never altering valid words like 属于 or 真是无语了).
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import threading
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

try:
    import numpy as np
except Exception:
    np = None  # type: ignore

try:
    from pypinyin import lazy_pinyin
except Exception:
    lazy_pinyin = None  # type: ignore

try:
    import onnxruntime_genai as og
except Exception:
    og = None  # type: ignore

try:
    from .local_qwen35 import (
        get_qwen35_engine as _get_qwen35_engine,
        is_qwen35_available as _is_qwen35_available,
        unload_qwen35_model as _unload_qwen35_model,
    )
except Exception:
    _get_qwen35_engine = None  # type: ignore
    _is_qwen35_available = None  # type: ignore
    _unload_qwen35_model = None  # type: ignore

try:
    from .local_qwen35_gpu import (
        get_qwen35_gpu_engine as _get_qwen35_gpu_engine,
        is_qwen35_gpu_available as _is_qwen35_gpu_available,
        shutdown_qwen35_gpu_engine as _shutdown_qwen35_gpu_engine,
    )
except Exception:
    _get_qwen35_gpu_engine = None  # type: ignore
    _is_qwen35_gpu_available = None  # type: ignore
    _shutdown_qwen35_gpu_engine = None  # type: ignore

logger = logging.getLogger(__name__)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_SPOKEN_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_PUNCT_STRIP = " ，。！？、；：:,.!?;\"'“”‘’()（）[]【】\t\n"

_CONFUSABLE_CHAR_RULES: Dict[str, List[str]] = {
    "闻": ["纹"],
    "纹": ["闻"],
    "燥": ["躁"],
    "躁": ["燥"],
}


def _find_referee_model_dir() -> Optional[Path]:
    """Locate bundled text_referee_llm ONNX directory across dev and frozen builds."""
    candidates: List[Path] = []
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        candidates.append(Path(env_root) / "models" / "text_referee_llm")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "models" / "text_referee_llm")
        candidates.append(exe_dir / "_internal" / "models" / "text_referee_llm")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "models" / "text_referee_llm")
    candidates.append(Path(__file__).resolve().parent.parent / "models" / "text_referee_llm")

    for d in candidates:
        if (
            (d / "genai_config.json").exists()
            and (d / "model.onnx").exists()
            and (d / "tokenizer.json").exists()
        ):
            return d
    return None


def _count_spoken_chars(text: str) -> int:
    return len(_SPOKEN_CHAR_RE.findall(text or ""))


def _norm_with_pos(text: str) -> Tuple[str, List[int]]:
    """Return normalized alphanumeric+CJK string alongside original-string indices."""
    chars: List[str] = []
    idx_map: List[int] = []
    for idx, ch in enumerate(text or ""):
        if _SPOKEN_CHAR_RE.match(ch):
            chars.append(ch.lower())
            idx_map.append(idx)
    return "".join(chars), idx_map


def _clip_left_context(text: str, max_chars: int = 40) -> str:
    s = (text or "").strip()
    if len(s) <= max_chars:
        return s
    return s[-max_chars:]


def _clip_right_context(text: str, max_chars: int = 24, stop_at_terminal: bool = False) -> str:
    s = (text or "").strip()
    if stop_at_terminal:
        best_p: Optional[int] = None
        for sep in ("。", "！", "？"):
            p = s.find(sep)
            if p >= 0 and (best_p is None or p < best_p):
                best_p = p
        if best_p is not None and best_p + 1 <= max_chars:
            return s[: best_p + 1]
    if len(s) <= max_chars:
        return s
    cut = s[:max_chars]
    for sep in ("。", "！", "？", "，", "、"):
        p = cut.find(sep)
        if p >= 6:
            return cut[: p + 1]
    return cut


def _join_chinese_ctx(*parts: str) -> str:
    """Concatenate Chinese text fragments without introducing unnatural ASCII spaces."""
    return "".join(p for p in parts if p)


class _GenAIRefereeEngine:
    """Thread-safe lazy singleton wrapping Qwen3-0.6B INT4 ONNX via onnxruntime-genai."""

    def __init__(self, model_dir: Path):
        if og is None or np is None:
            raise RuntimeError("onnxruntime-genai and numpy are required for _GenAIRefereeEngine")
        self.model_dir = model_dir
        try:
            from .utils import get_system_hardware_profile
            _ref_threads = get_system_hardware_profile()["referee_threads"]
            cfg = og.Config(str(model_dir))
            cfg.overlay(
                json.dumps(
                    {
                        "model": {
                            "decoder": {
                                "session_options": {
                                    "intra_op_num_threads": _ref_threads,
                                    "inter_op_num_threads": 1,
                                }
                            }
                        }
                    }
                )
            )
            self._model = og.Model(cfg)
        except Exception:
            self._model = og.Model(str(model_dir))
        self._tokenizer = og.Tokenizer(self._model)
        self._infer_lock = threading.Lock()
        self._pair_cache: Dict[Tuple[str, str, str, str, int], Tuple[float, float, float, float]] = {}

    def _score_tail_sequence(self, full_ids: List[int], prefix_len: int) -> Tuple[float, int]:
        """Score `full_ids[prefix_len:]` using a fresh Generator so KV/RoPE state is exact."""
        max_len = min(512, len(full_ids) + 4)
        params = og.GeneratorParams(self._model)
        params.set_search_options(max_length=max_len, do_sample=False)
        gen = og.Generator(self._model, params)
        gen.append_tokens(full_ids[:prefix_len])
        total_lp = 0.0
        for tid in full_ids[prefix_len:]:
            logits = gen.get_logits()[0, -1, :]
            max_l = float(np.max(logits))
            lse = max_l + math.log(float(np.sum(np.exp(logits - max_l))))
            total_lp += float(logits[tid]) - lse
            gen.append_tokens([tid])
        tail_txt = self._tokenizer.decode(full_ids[prefix_len:])
        spoken_cnt = max(1, _count_spoken_chars(tail_txt))
        return total_lp, spoken_cnt

    def score_span_pair(
        self,
        prefix: str,
        orig_span: str,
        alt_span: str,
        suffix: str = "",
        back_chars: int = 3,
    ) -> Tuple[float, float, float, float]:
        """
        Compute joint causal log-likelihood of (prefix + span + suffix) for two
        competing spans on matched prefix boundaries without relying on Generator.rewind_to()
        (which skews KV-cache state on Qwen3 INT4 ONNX).

        Returns:
            (orig_per_char, alt_per_char, orig_sum, alt_sum)
            Normalized by spoken character count (CJK + alphanumeric) rather than BPE
            token count so multi-token splitting never biases single-token words.
        """
        clipped_pre = _clip_left_context(prefix, 60)
        clipped_suf = _clip_right_context(suffix, 14, stop_at_terminal=True)
        cache_key = (clipped_pre, orig_span, alt_span, clipped_suf, back_chars)
        with self._infer_lock:
            cached = self._pair_cache.get(cache_key)
            if cached is not None:
                return cached

            # Condition short prefixes with a neutral spoken header once so cold-start
            # first-word perplexity noise never distorts short Pass-1 fragments.
            if len(clipped_pre) < 12 and not clipped_pre.startswith(("短视频口播：", "护肤品牌", "品牌「")):
                scored_pre = "短视频口播：" + clipped_pre
            else:
                scored_pre = clipped_pre

            split_idx = max(1, len(scored_pre) - back_chars)
            base = scored_pre[:split_idx]
            bridge = scored_pre[split_idx:]

            base_ids = self._tokenizer.encode(base).tolist()
            a_ids = self._tokenizer.encode(f"{base}{bridge}{orig_span}{clipped_suf}").tolist()
            b_ids = self._tokenizer.encode(f"{base}{bridge}{alt_span}{clipped_suf}").tolist()

            k = 0
            limit = min(len(base_ids), len(a_ids) - 1, len(b_ids) - 1)
            while k < limit and base_ids[k] == a_ids[k] == b_ids[k]:
                k += 1
            k = max(1, k)

            orig_sum, orig_cnt = self._score_tail_sequence(a_ids, k)
            alt_sum, alt_cnt = self._score_tail_sequence(b_ids, k)

            res = (orig_sum / orig_cnt, alt_sum / alt_cnt, orig_sum, alt_sum)
            if len(self._pair_cache) > 1024:
                self._pair_cache.clear()
            self._pair_cache[cache_key] = res
            return res

    def score_span_pll(self, prefix: str, span: str, suffix: str = "") -> float:
        """Single-candidate per-character log-likelihood score (API compatibility helper)."""
        if not span:
            return -10.0
        scored_pre = _clip_left_context(prefix, 60)
        if len(scored_pre) < 12 and not scored_pre.startswith(("短视频口播：", "护肤品牌", "品牌「")):
            scored_pre = "短视频口播：" + scored_pre
        suf = _clip_right_context(suffix, 24, stop_at_terminal=True)
        with self._infer_lock:
            p_ids = self._tokenizer.encode(scored_pre).tolist()
            f_ids = self._tokenizer.encode(f"{scored_pre}{span}{suf}").tolist()
            k = 0
            limit = min(len(p_ids), len(f_ids) - 1)
            while k < limit and p_ids[k] == f_ids[k]:
                k += 1
            k = max(1, k)
            total_lp, spoken_cnt = self._score_tail_sequence(f_ids, k)
            return total_lp / spoken_cnt


class _Qwen35RefereeAdapter:
    """Adapter backed by the shared local Qwen3.5-0.8B ONNX engine (single-pass scoring)."""

    def __init__(self, engine):
        self._engine = engine
        self._pair_cache: Dict[Tuple[str, str, str, str, int], Tuple[float, float, float, float]] = {}
        self._cache_lock = threading.Lock()

    def _score_tail_sequence(self, full_ids: List[int], prefix_len: int) -> Tuple[float, int]:
        total_lp = self._engine.score_tail_logprob(full_ids, prefix_len)
        tail_txt = self._engine.tokenizer.decode(full_ids[prefix_len:])
        spoken_cnt = max(1, _count_spoken_chars(tail_txt))
        return total_lp, spoken_cnt

    def score_span_pair(
        self,
        prefix: str,
        orig_span: str,
        alt_span: str,
        suffix: str = "",
        back_chars: int = 3,
    ) -> Tuple[float, float, float, float]:
        clipped_pre = _clip_left_context(prefix, 60)
        clipped_suf = _clip_right_context(suffix, 14, stop_at_terminal=True)
        cache_key = (clipped_pre, orig_span, alt_span, clipped_suf, back_chars)
        with self._cache_lock:
            cached = self._pair_cache.get(cache_key)
            if cached is not None:
                return cached

        if len(clipped_pre) < 12 and not clipped_pre.startswith(("短视频口播：", "护肤品牌", "品牌「")):
            scored_pre = "短视频口播：" + clipped_pre
        else:
            scored_pre = clipped_pre

        split_idx = max(1, len(scored_pre) - back_chars)
        base = scored_pre[:split_idx]
        bridge = scored_pre[split_idx:]

        tok = self._engine.tokenizer
        base_ids = tok.encode(base)
        a_ids = tok.encode(f"{base}{bridge}{orig_span}{clipped_suf}")
        b_ids = tok.encode(f"{base}{bridge}{alt_span}{clipped_suf}")

        k = 0
        limit = min(len(base_ids), len(a_ids) - 1, len(b_ids) - 1)
        while k < limit and base_ids[k] == a_ids[k] == b_ids[k]:
            k += 1
        k = max(1, k)

        orig_sum, orig_cnt = self._score_tail_sequence(a_ids, k)
        alt_sum, alt_cnt = self._score_tail_sequence(b_ids, k)
        res = (orig_sum / orig_cnt, alt_sum / alt_cnt, orig_sum, alt_sum)
        with self._cache_lock:
            if len(self._pair_cache) > 1024:
                self._pair_cache.clear()
            self._pair_cache[cache_key] = res
        return res

    def score_span_pll(self, prefix: str, span: str, suffix: str = "") -> float:
        if not span:
            return -10.0
        scored_pre = _clip_left_context(prefix, 60)
        if len(scored_pre) < 12 and not scored_pre.startswith(("短视频口播：", "护肤品牌", "品牌「")):
            scored_pre = "短视频口播：" + scored_pre
        suf = _clip_right_context(suffix, 24, stop_at_terminal=True)
        tok = self._engine.tokenizer
        p_ids = tok.encode(scored_pre)
        f_ids = tok.encode(f"{scored_pre}{span}{suf}")
        k = 0
        limit = min(len(p_ids), len(f_ids) - 1)
        while k < limit and p_ids[k] == f_ids[k]:
            k += 1
        k = max(1, k)
        total_lp, spoken_cnt = self._score_tail_sequence(f_ids, k)
        return total_lp / spoken_cnt


_ENGINE = None
_ENGINE_LOCK = threading.Lock()
_ENGINE_FAILED = False


def _get_engine():
    """Lazily initialize local LLM referee (prefers Qwen3.5-0.8B GPU -> ONNX CPU -> legacy Qwen3-0.6B)."""
    global _ENGINE, _ENGINE_FAILED
    if _ENGINE is not None:
        return _ENGINE
    if _ENGINE_FAILED:
        return None
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            return _ENGINE
        if _ENGINE_FAILED:
            return None
        # 1. Prefer unified Qwen3.5-0.8B GPU (Metal / Vulkan) so users can safely delete ONNX CPU model
        if _get_qwen35_gpu_engine is not None and _is_qwen35_gpu_available and _is_qwen35_gpu_available():
            q35_gpu = _get_qwen35_gpu_engine()
            if q35_gpu is not None:
                _ENGINE = _Qwen35RefereeAdapter(q35_gpu)
                logger.info(f"Using shared local Qwen3.5-0.8B GPU ({q35_gpu.backend_label}) for text referee.")
                return _ENGINE
        # 2. Fallback: unified Qwen3.5-0.8B ONNX CPU
        if _get_qwen35_engine is not None and _is_qwen35_available and _is_qwen35_available():
            q35 = _get_qwen35_engine()
            if q35 is not None:
                _ENGINE = _Qwen35RefereeAdapter(q35)
                logger.info("Using shared local Qwen3.5-0.8B ONNX engine for text referee.")
                return _ENGINE
        # 3. Legacy fallback: Qwen3-0.6B INT4 via onnxruntime-genai
        model_dir = _find_referee_model_dir()
        if model_dir is None or og is None or np is None:
            _ENGINE_FAILED = True
            return None
        try:
            _ENGINE = _GenAIRefereeEngine(model_dir)
            logger.info(f"Loaded legacy local LLM text referee from {model_dir}")
        except Exception as e:
            logger.warning(f"Failed to load local LLM text referee: {e}")
            _ENGINE_FAILED = True
            _ENGINE = None
        return _ENGINE


def is_referee_available() -> bool:
    if _is_qwen35_gpu_available is not None and _is_qwen35_gpu_available():
        return True
    if _is_qwen35_available is not None and _is_qwen35_available():
        return True
    return _find_referee_model_dir() is not None and og is not None and np is not None


def unload_referee_model() -> bool:
    """Release the cached local referee model from RAM and clear sticky init failure flags."""
    global _ENGINE, _ENGINE_FAILED
    unloaded = False
    with _ENGINE_LOCK:
        _ENGINE_FAILED = False
        if _ENGINE is not None:
            try:
                _ENGINE._pair_cache.clear()
            except Exception:
                pass
            _ENGINE = None
            unloaded = True
    if _unload_qwen35_model is not None:
        try:
            unloaded = _unload_qwen35_model() or unloaded
        except Exception:
            pass
    if unloaded:
        logger.info("Unloaded local LLM text referee from memory.")
    return unloaded


def should_veto_ocr_replacement(
    prefix: str,
    orig_span: str,
    ocr_span: str,
    suffix: str,
    veto_margin: float = -0.45,
) -> bool:
    """
    Ask the Qwen3-0.6B referee whether replacing `orig_span` with `ocr_span` creates a
    grammatical corruption or OCR stroke artifact (e.g. 千日菊->千目菊, 干皮->于皮).

    Returns True to VETO the OCR replacement and keep `orig_span`.
    Returns False if OCR looks plausible or LLM is unavailable.
    """
    if not orig_span or not ocr_span or orig_span == ocr_span:
        return False
    orig_cjk = _CJK_RE.findall(orig_span)
    ocr_cjk = _CJK_RE.findall(ocr_span)
    if not orig_cjk or not ocr_cjk:
        return False
    if len(orig_cjk) > 10 or len(ocr_cjk) > 10:
        return False

    eng = _get_engine()
    if eng is None:
        return False

    try:
        orig_score, ocr_score, orig_sum, ocr_sum = eng.score_span_pair(
            prefix, orig_span, ocr_span, suffix, back_chars=3
        )
        diff = ocr_score - orig_score
        sum_diff = ocr_sum - orig_sum
        if (diff < veto_margin and sum_diff <= -4.8) or (ocr_score < -6.8 and diff < 0.25):
            logger.debug(
                f"LLM veto OCR {orig_span!r}->{ocr_span!r}: "
                f"orig={orig_score:.3f}, ocr={ocr_score:.3f}, diff={diff:+.3f}, sumΔ={sum_diff:+.2f}"
            )
            return True
        return False
    except Exception:
        return False


def _pinyin_similarity(a: str, b: str) -> float:
    if lazy_pinyin is None:
        return 0.0
    pa = "".join(lazy_pinyin(a))
    pb = "".join(lazy_pinyin(b))
    if not pa or not pb:
        return 0.0
    return SequenceMatcher(None, pa, pb).ratio()


def _per_char_pinyin_compatible(a: str, b: str, min_ratio: float = 0.45) -> bool:
    """Ensure every differing character between equal-length spans is phonetically close."""
    if len(a) != len(b) or lazy_pinyin is None:
        return False
    for ca, cb in zip(a, b):
        if ca == cb:
            continue
        pa = lazy_pinyin(ca)[0]
        pb = lazy_pinyin(cb)[0]
        if SequenceMatcher(None, pa, pb).ratio() < min_ratio:
            return False
    return True


def _introduces_censored_initial(orig_text: str, alt_text: str) -> bool:
    """Return True if `alt_text` introduces an isolated self-censored ASCII letter (e.g. 'L' for '浪')."""
    orig_ascii = set(re.findall(r"(?<![A-Za-z])[A-Z](?![A-Za-z])", orig_text or ""))
    alt_ascii = set(re.findall(r"(?<![A-Za-z])[A-Z](?![A-Za-z])", alt_text or ""))
    new_letters = alt_ascii - orig_ascii
    if not new_letters or lazy_pinyin is None:
        return False
    orig_cjk_initials = {
        lazy_pinyin(ch)[0][:1].upper()
        for ch in _CJK_RE.findall(orig_text or "")
        if lazy_pinyin(ch)
    }
    return bool(new_letters & orig_cjk_initials)


def _neutralize_brand_in_context(ctx: str, brands: Sequence[str]) -> str:
    """Replace literal brand repetitions in context so causal LLMs cannot cheat by copying."""
    out = ctx or ""
    for b in brands:
        if b and b in out:
            out = out.replace(b, "这款产品")
    return out


def _fix_acronym_comma(asr_text: str, local_ocr: str) -> Tuple[str, int]:
    """
    Merge spurious ASR comma inserted before an ASCII acronym inside a compound term
    when same-scene OCR shows the compound unbroken (e.g. '稀有人参皂苷，CK' -> '稀有人参皂苷CK，').
    """
    if not asr_text or not local_ocr:
        return asr_text, 0
    norm_ocr, _ = _norm_with_pos(local_ocr)
    updated = asr_text
    fixes = 0
    for m in re.finditer(r"([\u4e00-\u9fff]{2,6})[，、]([A-Za-z]{2,6})(?![A-Za-z])", asr_text):
        left_cjk, acro = m.group(1), m.group(2)
        compound = f"{left_cjk}{acro}".lower()
        if compound not in norm_ocr:
            continue
        trailing = updated[m.end() :]
        add_comma = trailing and not re.match(r"^[，。！？、；：:,.!?]", trailing)
        repl = f"{left_cjk}{acro}，" if add_comma else f"{left_cjk}{acro}"
        new_txt = updated[: m.start()] + repl + updated[m.end() :]
        if new_txt != updated:
            updated = new_txt
            fixes += 1
            break
    # Also normalize dotted uppercase acronyms like 'C.K' -> 'CK' when local OCR writes them unpunctuated
    for m in re.finditer(r"(?<![A-Za-z])([A-Za-z])\.([A-Za-z])(?![A-Za-z])", updated):
        joined = f"{m.group(1)}{m.group(2)}"
        if joined.lower() in norm_ocr and m.group(0) not in local_ocr:
            updated = updated[: m.start()] + joined + updated[m.end() :]
            fixes += 1
            break
    return updated, fixes


def _merge_nearby_opcodes(
    opcodes: List[Tuple[str, int, int, int, int]],
) -> List[Tuple[str, int, int, int, int]]:
    """
    Merge adjacent non-equal opcodes separated only by tiny (<=2 char) equal islands
    (e.g. replace('涂','糊') + equal('脸') + replace('涂','只能') => replace('涂脸涂','糊脸只能')).
    """
    if not opcodes:
        return []
    merged: List[Tuple[str, int, int, int, int]] = []
    i = 0
    while i < len(opcodes):
        tag, i1, i2, j1, j2 = opcodes[i]
        if tag != "equal":
            cur_i1, cur_i2, cur_j1, cur_j2 = i1, i2, j1, j2
            while (
                i + 2 < len(opcodes)
                and opcodes[i + 1][0] == "equal"
                and (opcodes[i + 1][2] - opcodes[i + 1][1]) <= 2
                and opcodes[i + 2][0] != "equal"
            ):
                ni2 = opcodes[i + 2][2]
                nj2 = opcodes[i + 2][4]
                if (ni2 - cur_i1) > 8 or (nj2 - cur_j1) > 8:
                    break
                cur_i2 = ni2
                cur_j2 = nj2
                i += 2
            cur_tag = "replace" if (cur_i2 > cur_i1 and cur_j2 > cur_j1) else tag
            merged.append((cur_tag, cur_i1, cur_i2, cur_j1, cur_j2))
        else:
            merged.append((tag, i1, i2, j1, j2))
        i += 1
    return merged


def _extract_anchored_candidates(
    asr_text: str,
    local_ocr_text: str,
) -> List[Tuple[int, int, str, str]]:
    """
    Align `asr_text` against same-scene `local_ocr_text` ignoring punctuation and return
    candidate edits `(start_idx, end_idx, orig_sub, ocr_sub)`:
    - Bounded/merged multi-char replacements ('涂脸涂' -> '糊脸，只能', '护肤宣' -> '贵妇圈')
    - Left-comma bridging ('，涂脸涂' -> '糊脸，只能')
    - Partial-anchor slicing ('但三十岁...看上|紧致修护的' -> '加上')
    - Bounded anchored insertions ('瘪的地方' -> '干瘪的地方')
    """
    a_norm, a_pos = _norm_with_pos(asr_text)
    o_norm, o_pos = _norm_with_pos(local_ocr_text)
    if not a_norm or not o_norm or a_norm == o_norm:
        return []

    sm = SequenceMatcher(None, a_norm, o_norm, autojunk=False)
    opcodes = _merge_nearby_opcodes(sm.get_opcodes())
    candidates: List[Tuple[int, int, str, str]] = []

    for op_i, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        has_left_eq = op_i > 0 and opcodes[op_i - 1][0] == "equal" and (opcodes[op_i - 1][2] - opcodes[op_i - 1][1]) >= 2
        has_right_eq = op_i + 1 < len(opcodes) and opcodes[op_i + 1][0] == "equal" and (opcodes[op_i + 1][2] - opcodes[op_i + 1][1]) >= 2
        if not (has_left_eq or has_right_eq):
            continue

        # Missing head/char insertion anchored to adjacent matching text (e.g. 瘪的地方 -> 干瘪的地方)
        if tag == "insert" and 1 <= (j2 - j1) <= 3 and has_right_eq:
            eq_right = opcodes[op_i + 1]
            span_end_norm = min(eq_right[2], eq_right[1] + 2)
            orig_start = a_pos[eq_right[1]]
            orig_end = a_pos[span_end_norm - 1] + 1
            o_raw_start = o_pos[j1]
            o_raw_end = o_pos[eq_right[3] + (span_end_norm - eq_right[1]) - 1] + 1
            candidates.append((orig_start, orig_end, asr_text[orig_start:orig_end], local_ocr_text[o_raw_start:o_raw_end]))
            continue

        if tag != "replace":
            continue

        a_len = i2 - i1
        o_len = j2 - j1
        if not (1 <= o_len <= 10):
            continue

        o_raw_start = o_pos[j1]
        o_raw_end = o_pos[j2 - 1] + 1
        if (
            o_raw_end < len(local_ocr_text)
            and local_ocr_text[o_raw_end] == "+"
            and o_raw_end > 0
            and local_ocr_text[o_raw_end - 1].isdigit()
        ):
            o_raw_end += 1
        # Keep internal OCR punctuation (normalizing half-width OCR commas between CJK/ASCII
        # tokens to full-width '，'), and inspect following comma for comma-shift cases.
        raw_slice = local_ocr_text[o_raw_start:o_raw_end]
        ocr_span = re.sub(r"(?<=[\u4e00-\u9fffA-Za-z0-9]),\s*(?=[\u4e00-\u9fffA-Za-z])", "，", raw_slice)
        ocr_has_internal_punc = any(c in "，、," for c in ocr_span)
        raw_after = local_ocr_text[o_raw_end] if o_raw_end < len(local_ocr_text) and local_ocr_text[o_raw_end] in "，、," else ""
        ocr_after_punc = "，" if raw_after == "," else raw_after

        slices: List[Tuple[int, int]] = []
        if a_len <= 10 and abs(a_len - o_len) <= 4:
            slices.append((i1, i2))
        elif a_len > 8:
            if has_right_equal := has_right_eq:
                slices.append((max(i1, i2 - o_len), i2))
                if o_len + 1 <= a_len:
                    slices.append((max(i1, i2 - o_len - 1), i2))
            if has_left_eq and not (has_right_equal and i1 == 0):
                slices.append((i1, min(i2, i1 + o_len)))

        for s_i1, s_i2 in slices:
            if s_i1 >= s_i2 or s_i1 < 0 or s_i2 > len(a_pos):
                continue
            orig_start = a_pos[s_i1]
            orig_end = a_pos[s_i2 - 1] + 1
            orig_span = asr_text[orig_start:orig_end]

            # If ASR had a comma immediately before orig_start and OCR either absorbed a comma
            # internally ('糊脸，只能') or placed one right after ('糊脸，' / 1-2 shared chars + '，'),
            # test the bridged edit cleanly without splitting words with a phantom comma.
            if orig_start > 0 and asr_text[orig_start - 1] in "，、":
                ext_orig = asr_text[orig_start - 1 : orig_end]
                if ocr_has_internal_punc:
                    candidates.append((orig_start - 1, orig_end, ext_orig, ocr_span))
                elif ocr_after_punc:
                    candidates.append((orig_start - 1, orig_end, ext_orig, ocr_span + ocr_after_punc))
                else:
                    shifted_added = False
                    for step in (1, 2):
                        na_idx = s_i2 + step - 1
                        no_idx = j2 + step - 1
                        if na_idx < len(a_norm) and no_idx < len(o_norm) and a_norm[s_i2 : na_idx + 1] == o_norm[j2 : no_idx + 1]:
                            p_after = o_pos[no_idx] + 1
                            ch_after = local_ocr_text[p_after] if p_after < len(local_ocr_text) else ""
                            if ch_after in "，、,":
                                s_end = a_pos[na_idx] + 1
                                ext_ocr = re.sub(r"(?<=[\u4e00-\u9fffA-Za-z0-9]),\s*(?=[\u4e00-\u9fffA-Za-z])", "，", local_ocr_text[o_raw_start : p_after + 1].rstrip(",，、") + "，")
                                candidates.append((orig_start - 1, s_end, asr_text[orig_start - 1 : s_end], ext_ocr))
                                shifted_added = True
                                break
                    if not shifted_added:
                        candidates.append((orig_start - 1, orig_end, ext_orig, ocr_span))

            candidates.append((orig_start, orig_end, orig_span, ocr_span))

    return candidates


_QUESTION_END_RE = re.compile(r"(?:怎么了|为什么|为啥|干嘛|吗|呢|啥|好不好|是不是|对不对|行不行)$")


_CONTENT_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_DE_DI_PROTECT = re.compile(r"[得地]$")
_CN_DIGITS = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")


def _digits_to_zh_num(num_str: str) -> str:
    """Convert a 1-2 digit Arabic numeral like '30' or '35' to Chinese '三十' / '三十五'."""
    if not num_str.isdigit() or len(num_str) > 2:
        return ""
    val = int(num_str)
    if val < 10:
        return _CN_DIGITS[val]
    tens, ones = divmod(val, 10)
    prefix = "" if tens == 1 else _CN_DIGITS[tens]
    return prefix + "十" + (_CN_DIGITS[ones] if ones else "")


def _is_grammar_or_case_downgrade(orig_span: str, alt_span: str) -> bool:
    """Reject downgrading 得/地->的, uppercase acronym->lowercase, or single ASCII noise."""
    o_clean = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", orig_span or "")
    a_clean = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", alt_span or "")
    if not o_clean or not a_clean:
        return True
    if _DE_DI_PROTECT.search(o_clean) and a_clean.endswith("的") and o_clean[:-1] == a_clean[:-1]:
        return True
    if a_clean.isascii() and a_clean.isalpha():
        if o_clean.isupper() and a_clean.lower() == o_clean.lower() and o_clean != a_clean:
            return True
        if a_clean.islower() and len(a_clean) <= 2 and any("\u4e00" <= c <= "\u9fff" for c in o_clean):
            return True
    return False


def _probe_anchors_match(
    target_text: str,
    full_text: str,
    start: int,
    end: int,
    span_text: str,
    expand_numerals: bool = False,
) -> bool:
    """Return True when `span_text` appears inside `target_text` anchored by adjacent left/right context."""
    if not target_text or not span_text:
        return False
    t_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", target_text).lower()
    s_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", span_text).lower()
    if not t_norm or not s_norm:
        return False
    l_anchor = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", full_text[:start])[-2:].lower()
    r_anchor = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", full_text[end:])[:2].lower()

    forms = [s_norm]
    if expand_numerals:
        zh = _digits_to_zh_num(s_norm)
        if zh:
            forms.append(zh)

    for f in forms:
        if l_anchor and r_anchor and (l_anchor + f + r_anchor) in t_norm:
            return True
        if (len(l_anchor) >= 2 or (l_anchor and len(f) >= 2)) and (l_anchor + f) in t_norm:
            return True
        if (len(r_anchor) >= 2 or (r_anchor and len(f) >= 2)) and (f + r_anchor) in t_norm:
            return True
    return False


def _para_confirms_candidate(
    para_text: str,
    full_text: str,
    start: int,
    end: int,
    orig_span: str,
    alt_span: str,
) -> bool:
    """
    Return True when independent second-ASR text (`para_text`) confirms `alt_span`
    inside the local left/right anchor window and disagrees with `orig_span`.
    """
    a_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", alt_span or "").lower()
    o_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", orig_span or "").lower()
    if not a_norm or a_norm == o_norm:
        return False
    return _probe_anchors_match(
        para_text, full_text, start, end, alt_span, expand_numerals=True
    ) and not _probe_anchors_match(
        para_text, full_text, start, end, orig_span, expand_numerals=True
    )


def _apply_span_candidate(
    eng: _GenAIRefereeEngine,
    text: str,
    start: int,
    end: int,
    orig_span: str,
    alt_span: str,
    prev_ctx: str,
    next_ctx: str,
    verified_brands: Sequence[str],
    margin_threshold: float,
    log_fn: Optional[Callable[[str], None]] = None,
    consensus_ok: bool = False,
    require_local_support: bool = False,
) -> Optional[str]:
    """Evaluate a single `(start, end, orig_span -> alt_span)` edit and return updated text if accepted."""
    if not orig_span or not alt_span or orig_span == alt_span:
        return None
    if not _CONTENT_CHAR_RE.search(orig_span) or not _CONTENT_CHAR_RE.search(alt_span):
        return None
    if _introduces_censored_initial(orig_span, alt_span):
        return None
    if _is_grammar_or_case_downgrade(orig_span, alt_span):
        return None

    left_in = text[:start]
    right_in = text[end:]
    prefix = _join_chinese_ctx(prev_ctx, left_in)
    suffix = _join_chinese_ctx(right_in, next_ctx)

    # When ASR misheard a rhetorical question as a declarative period ('必走的。' vs '弊怎么了？'),
    # score the question candidate with '？' instead of '。' so terminal punctuation aligns fairly.
    cand_orig = orig_span
    cand_alt = alt_span
    swap_terminal_q = False
    if (
        right_in.startswith("。")
        and _QUESTION_END_RE.search(alt_span.strip(_PUNCT_STRIP))
        and not _QUESTION_END_RE.search(orig_span.strip(_PUNCT_STRIP))
    ):
        cand_orig = orig_span + "。"
        cand_alt = alt_span + "？"
        suffix = _join_chinese_ctx(right_in[1:], next_ctx)
        swap_terminal_q = True

    orig_s, alt_s, _, _ = eng.score_span_pair(prefix, cand_orig, cand_alt, suffix, back_chars=3)
    diff = alt_s - orig_s

    alt_clean = alt_span.strip(_PUNCT_STRIP)
    is_brand = any(b in alt_clean for b in verified_brands)
    needed_margin = 0.08 if is_brand else margin_threshold

    accepted = diff >= needed_margin and alt_s >= -6.8
    local_diff = None
    local_alt_s = None
    local_left = re.split(r"[。！？!?]", left_in)[-1]
    local_right = _clip_right_context(right_in, 14, stop_at_terminal=True)
    if swap_terminal_q:
        local_right = ""
    has_strong_sentence_start = (
        not local_left.strip()
        and len(_CJK_RE.findall(local_right)) >= 6
        and bool(prev_ctx)
        and prev_ctx.rstrip()[-1:] in ("。", "！", "？", "!", "?")
    )
    if prev_ctx and (require_local_support or not accepted) and (
        len(_CJK_RE.findall(local_left)) >= 2 or has_strong_sentence_start
    ):
        lo, la, _, _ = eng.score_span_pair(local_left, cand_orig, cand_alt, local_right, back_chars=3)
        local_diff = la - lo
        local_alt_s = la

    if accepted and require_local_support and local_diff is not None and local_diff < 0.0:
        accepted = False
    elif not accepted:
        if consensus_ok:
            score_floor = local_alt_s if local_alt_s is not None else alt_s
            best_diff = max(diff, local_diff) if local_diff is not None else diff
            # When both independent modalities (OCR + Paraformer) agree on alt_span AND
            # Qwen3-0.6B actively prefers it (best_diff >= 0.05), don't let rare-jargon
            # cold-start perplexity (e.g. '干敏皮' = -8.81) trigger the -6.5 veto floor.
            min_floor = -11.0 if best_diff >= 0.05 else -6.5
            if best_diff >= -0.20 and score_floor >= min_floor:
                accepted = True
        elif (
            not require_local_support
            and local_diff is not None
            and local_alt_s is not None
            and local_alt_s >= -6.2
            and (
                (local_diff >= max(needed_margin, 0.30) and diff >= -0.25)
                or (
                    has_strong_sentence_start
                    and local_diff >= needed_margin
                    and diff >= -0.25
                    and (orig_span in prev_ctx or (orig_span + right_in[:1]) in prev_ctx)
                )
            )
        ):
            accepted = True

    if accepted:
        if log_fn:
            extra = " [双模共识]" if consensus_ok and diff < needed_margin else ""
            log_fn(
                f"文本裁判纠错{extra}: {cand_orig!r} -> {cand_alt!r} "
                f"(Δ/字={diff:+.3f}, 原={orig_s:.2f}, 新={alt_s:.2f})"
            )
        tail = ("？" + right_in[1:]) if swap_terminal_q else right_in
        return left_in + alt_span + tail
    return None


def _is_adjacent_duplicate(cand_clean: str, prev_ctx: str, next_ctx: str) -> bool:
    """Reject replacing a short clause with OCR if it duplicates or borrows from adjacent scenes."""
    p_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", prev_ctx or "")
    n_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", next_ctx or "")
    c_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", cand_clean or "")
    if not c_norm or len(c_norm) < 3:
        return False
    if c_norm in p_norm or c_norm in n_norm:
        return True
    # Also reject if OCR candidate ends with a multi-char chunk from next scene's start
    # (e.g. '之前录L姐我也给姐妹们' borrowing '我也给姐妹们' from next scene).
    for ov in range(min(len(c_norm), len(n_norm), 14), 3, -1):
        if c_norm.endswith(n_norm[:ov]):
            return True
    for ov in range(min(len(c_norm), len(p_norm), 14), 3, -1):
        if c_norm.startswith(p_norm[-ov:]) or p_norm.endswith(c_norm[:ov]):
            return True
    return False


def _referee_anchored_ocr_spans(
    asr_text: str,
    ocr_text: str,
    prev_ctx: str = "",
    next_ctx: str = "",
    next_ocr_text: str = "",
    verified_brands: Optional[Sequence[str]] = None,
    margin_threshold: float = 0.08,
    log_fn: Optional[Callable[[str], None]] = None,
    para_text: str = "",
) -> Tuple[str, int]:
    """
    Evaluate ASR-vs-OCR candidate spans within anchored context using Qwen3-0.6B:
    - Bounded/sliced/merged OCR replacements (护肤宣->贵妇圈, ，涂脸涂->糊脸，只能, 看上->加上, 瘪的地方->干瘪的地方)
    - Acronym comma merge (稀有人参皂苷，CK -> 稀有人参皂苷CK，)
    - Short garbled whole-clause ASR vs clean local OCR (往脸上都 -> 松垮的地方往上兜)
    - Trailing spillover into next scene's OCR head (你要是不小 -> 你要是不想)
    """
    if not asr_text:
        return asr_text, 0

    current = asr_text
    changes = 0
    brands = verified_brands or ()

    if ocr_text:
        current, ack_fixes = _fix_acronym_comma(current, ocr_text)
        changes += ack_fixes

    eng = _get_engine()
    if eng is None:
        return current, changes

    # Step 2: Anchored / merged / sliced OCR replacements
    if ocr_text:
        for _ in range(3):
            cands = _extract_anchored_candidates(current, ocr_text)
            applied = False
            for start, end, orig_span, alt_span in cands:
                if current[start:end] != orig_span:
                    continue
                consensus_ok = _para_confirms_candidate(
                    para_text, current, start, end, orig_span, alt_span
                )
                new_txt = _apply_span_candidate(
                    eng, current, start, end, orig_span, alt_span,
                    prev_ctx, next_ctx, brands, margin_threshold, log_fn,
                    consensus_ok=consensus_ok,
                )
                if new_txt is not None and new_txt != current:
                    current = new_txt
                    changes += 1
                    applied = True
                    break
            if not applied:
                break

    # Step 3: Whole-clause fallback when short garbled ASR has no shared multi-char anchor
    if ocr_text:
        cur_clean = current.strip(_PUNCT_STRIP)
        ocr_clean = ocr_text.strip(_PUNCT_STRIP)
        cur_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", cur_clean)
        ocr_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", ocr_clean)
        cur_len = _count_spoken_chars(cur_clean)
        ocr_len = _count_spoken_chars(ocr_clean)
        if (
            cur_clean
            and ocr_clean
            and cur_clean != ocr_clean
            and 2 <= cur_len <= 8
            and ocr_len >= 4
            and SequenceMatcher(None, cur_norm, ocr_norm).ratio() < 0.55
            and not _introduces_censored_initial(cur_clean, ocr_clean)
            and not _is_adjacent_duplicate(ocr_clean, prev_ctx, next_ctx)
        ):
            m_tail = re.search(r"([，。！？、；：:,.!?]+)$", current)
            tail_punc = m_tail.group(1) if m_tail else ""
            orig_clause = current
            cand_clause = ocr_clean + tail_punc
            orig_s, alt_s, _, _ = eng.score_span_pair(
                prev_ctx, orig_clause, cand_clause, next_ctx, back_chars=3
            )
            diff = alt_s - orig_s
            if diff >= max(margin_threshold, 0.25) and alt_s >= -6.3:
                if log_fn:
                    log_fn(
                        f"文本裁判整句纠错: {orig_clause!r} -> {cand_clause!r} "
                        f"(Δ/字={diff:+.3f}, 原={orig_s:.2f}, 新={alt_s:.2f})"
                    )
                current = cand_clause
                changes += 1

    # Step 4: Trailing scene spillover against next scene's OCR head
    # (e.g. S08 ends '你要是不小，' while S09 OCR starts '你要是不想这几块往下掉...')
    if next_ocr_text:
        c_norm, c_pos = _norm_with_pos(current)
        no_norm, no_pos = _norm_with_pos(next_ocr_text)
        if len(c_norm) >= 4 and len(no_norm) >= 4:
            best_score = 0.0
            best_w = 0
            for w in range(min(8, len(c_norm), len(no_norm)), 2, -1):
                c_tail = c_norm[-w:]
                n_head = no_norm[:w]
                if c_tail != n_head:
                    ratio = SequenceMatcher(None, c_tail, n_head).ratio()
                    if ratio >= 0.72 and ratio > best_score:
                        best_score = ratio
                        best_w = w
            if best_w > 0:
                c_tail = c_norm[-best_w:]
                n_head = no_norm[:best_w]
                # Trim identical prefix so only the diverging tail char(s) are compared
                pref_match = 0
                while pref_match < len(c_tail) and c_tail[pref_match] == n_head[pref_match]:
                    pref_match += 1
                suf_start_norm = len(c_norm) - best_w + pref_match
                c_start = c_pos[suf_start_norm] if suf_start_norm < len(c_pos) else c_pos[-best_w]
                n_start_norm = pref_match if pref_match < best_w else 0
                alt_seg = next_ocr_text[no_pos[n_start_norm] : no_pos[best_w - 1] + 1]

                c_end = c_pos[-1] + 1
                orig_seg = current[c_start:c_end]
                # Never let next scene's OCR override a tail span already confirmed by THIS scene's
                # own on-screen OCR (e.g. '到手1瓶正装精粹水' vs next '1瓶正装精粹乳').
                if ocr_text and _probe_anchors_match(
                    ocr_text, current, c_start, c_end, orig_seg, expand_numerals=True
                ):
                    return current, changes
                # Reject non-homophone parallel-item swaps across adjacent scenes (e.g. 水->乳, 乳->霜).
                orig_cjk = "".join(_CJK_RE.findall(orig_seg))
                alt_cjk = "".join(_CJK_RE.findall(alt_seg))
                if (
                    orig_cjk
                    and alt_cjk
                    and lazy_pinyin is not None
                    and _pinyin_similarity(orig_cjk, alt_cjk) < 0.45
                ):
                    return current, changes

                # When scene cut has a trailing comma between verb/clause and next_ocr_text continues
                # seamlessly into next_ctx without comma, score removing the boundary comma too.
                orig_with_punc = current[c_start:]
                if orig_with_punc.endswith(("，", "、")) and best_w < len(no_norm) and next_ocr_text[no_pos[best_w - 1] + 1 : no_pos[best_w - 1] + 2] not in ("，", "、", "。"):
                    new_txt = _apply_span_candidate(
                        eng, current, c_start, len(current), orig_with_punc, alt_seg,
                        prev_ctx, next_ctx, brands, 0.08, log_fn,
                    )
                    if new_txt is not None and new_txt != current:
                        current = new_txt
                        changes += 1
                        return current, changes

                new_txt = _apply_span_candidate(
                    eng, current, c_start, c_end, orig_seg, alt_seg,
                    prev_ctx, next_ctx, brands, 0.08, log_fn,
                )
                if new_txt is not None and new_txt != current:
                    current = new_txt
                    changes += 1

    return current, changes


def _referee_dual_asr_spans(
    asr_text: str,
    para_text: str,
    local_ocr_text: str = "",
    prev_ctx: str = "",
    next_ctx: str = "",
    verified_brands: Optional[Sequence[str]] = None,
    margin_threshold: float = 0.22,
    log_fn: Optional[Callable[[str], None]] = None,
    adjacent_ocr_text: str = "",
) -> Tuple[str, int]:
    """
    Cross-validate primary Qwen3-ASR text against independent Paraformer-zh text
    using Qwen3-0.6B as neural arbiter. Effective even on videos with ZERO OCR subtitles.
    Spans already confirmed by `local_ocr_text` are locked against Paraformer overrides.
    """
    if not asr_text or not para_text:
        return asr_text, 0
    eng = _get_engine()
    if eng is None:
        return asr_text, 0

    p_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", para_text)
    if len(p_norm) < 4:
        return asr_text, 0

    current = asr_text
    changes = 0
    brands = verified_brands or ()

    for _ in range(3):
        a_norm, a_pos = _norm_with_pos(current)
        if not a_norm or len(a_norm) < 4:
            break
        sm = SequenceMatcher(None, a_norm, p_norm, autojunk=False)
        opcodes = sm.get_opcodes()
        applied = False
        for op_i, (tag, i1, i2, j1, j2) in enumerate(opcodes):
            if tag != "replace":
                continue
            q_len = i2 - i1
            p_len = j2 - j1
            if not (1 <= q_len <= 3 and 1 <= p_len <= 3 and abs(q_len - p_len) <= 1):
                continue
            left_eq = (opcodes[op_i - 1][2] - opcodes[op_i - 1][1]) if (op_i > 0 and opcodes[op_i - 1][0] == "equal") else 0
            right_eq = (opcodes[op_i + 1][2] - opcodes[op_i + 1][1]) if (op_i + 1 < len(opcodes) and opcodes[op_i + 1][0] == "equal") else 0
            strong_dual_anchor = (
                (left_eq >= 2 and right_eq >= 2)
                or (left_eq >= 1 and right_eq >= 4)
                or (left_eq >= 4 and right_eq >= 1)
                or (i1 == 0 and right_eq >= 4)
                or (i2 == len(a_norm) and left_eq >= 4)
            )
            if not strong_dual_anchor:
                continue

            c_start = a_pos[i1]
            c_end = a_pos[i2 - 1] + 1
            orig_span = current[c_start:c_end]
            alt_span = p_norm[j1:j2]
            if not any("\u4e00" <= c <= "\u9fff" for c in alt_span):
                continue

            # Never let Paraformer overturn a word already confirmed by on-screen OCR + Qwen3-ASR
            # (check current scene OCR as well as adjacent scenes in case a clause straddles a cut).
            ocr_lock_pool = " ".join(x for x in (local_ocr_text, adjacent_ocr_text) if x)
            if ocr_lock_pool and _probe_anchors_match(
                ocr_lock_pool, current, c_start, c_end, orig_span, expand_numerals=True
            ):
                continue

            new_txt = _apply_span_candidate(
                eng, current, c_start, c_end, orig_span, alt_span,
                prev_ctx, next_ctx, brands, margin_threshold, log_fn,
                require_local_support=True,
            )
            if new_txt is not None and new_txt != current:
                current = new_txt
                changes += 1
                applied = True
                break
        if not applied:
            break

    # Resolve skincare plumping reduplication when primary ASR hears '该痛的痛' while
    # Paraformer hears bilabial '该碰/朋/蓬/膨' and Qwen3-0.6B prefers '该嘭的嘭'.
    if re.search(r"[皮肉脸紧肌纹胶原]", f"{prev_ctx}{current}{next_ctx}") and re.search(r"该[碰朋蓬膨]", para_text):
        for m in re.finditer(r"该([痛碰朋蓬膨])的\1", current):
            if local_ocr_text and m.group(0) in local_ocr_text:
                continue
            new_txt = _apply_span_candidate(
                eng, current, m.start(), m.end(), m.group(0), "该嘭的嘭",
                prev_ctx, next_ctx, brands, 0.03, log_fn,
                require_local_support=False,
            )
            if new_txt is not None and new_txt != current:
                current = new_txt
                changes += 1
                break

    return current, changes


_SKIN_CONFUSE_RE = re.compile(r"(?:脸|眼|额|颈|皮肤|肌肤|干巴|裂口|皱纹|干纹|细纹|淡纹|抗皱)")
_SMELL_CONFUSE_RE = re.compile(r"(?:香味|香香|气味|臭味|异味|味道|闻着|鼻子|嗅)")


def _disambiguate_confusables(
    text: str,
    prev_ctx: str = "",
    next_ctx: str = "",
    verified_brands: Sequence[str] = (),
    margin_threshold: float = 0.25,
    log_fn: Optional[Callable[[str], None]] = None,
    local_ocr: str = "",
) -> Tuple[str, int]:
    """Resolve context-dependent confusable characters (e.g. 闻 vs 纹) via Qwen3-0.6B."""
    if not text:
        return text, 0
    eng = _get_engine()
    if eng is None:
        return text, 0

    chars = list(text)
    fixes = 0
    brand_char_indices = set()
    for b in verified_brands:
        if not b:
            continue
        start = 0
        while True:
            idx = text.find(b, start)
            if idx == -1:
                break
            brand_char_indices.update(range(idx, idx + len(b)))
            start = idx + 1

    for idx, ch in enumerate(chars):
        if idx in brand_char_indices:
            continue
        cands = _CONFUSABLE_CHAR_RULES.get(ch)
        if not cands:
            continue

        cur_str = "".join(chars)
        # Skip chars already confirmed by same-scene OCR to save LLM work
        if local_ocr and _probe_anchors_match(local_ocr, cur_str, idx, idx + 1, ch):
            continue
        # Never flip '纹' -> '闻' inside '纹出来' when skin/face context is active and no smell words appear
        if ch == "纹" and "纹出来" in cur_str[max(0, idx - 1) : idx + 3]:
            ctx_blob = f"{prev_ctx}{cur_str}{next_ctx}"
            if _SKIN_CONFUSE_RE.search(ctx_blob) and not _SMELL_CONFUSE_RE.search(ctx_blob):
                continue
        left = cur_str[:idx]
        right = cur_str[idx + 1 :]
        prefix = _join_chinese_ctx(prev_ctx, left)
        suffix = _join_chinese_ctx(right, next_ctx)

        best_cand = ch
        best_diff = 0.0
        best_scores = (0.0, 0.0)
        for cand in cands:
            try:
                orig_s, alt_s, _, _ = eng.score_span_pair(prefix, ch, cand, suffix, back_chars=3)
            except Exception:
                continue
            diff = alt_s - orig_s
            if diff >= margin_threshold and diff > best_diff:
                best_diff = diff
                best_cand = cand
                best_scores = (orig_s, alt_s)

        if best_cand != ch:
            if log_fn:
                log_fn(
                    f"文本裁判同音字纠错: {ch!r} -> {best_cand!r} "
                    f"(Δ/字={best_diff:+.3f}, 原={best_scores[0]:.2f}, 新={best_scores[1]:.2f})"
                )
            chars[idx] = best_cand
            fixes += 1

    return "".join(chars), fixes


def _rescue_brand_with_context(
    text: str,
    verified_brands: Sequence[str],
    prev_ctx: str = "",
    next_ctx: str = "",
    protected_text: str = "",
    margin_threshold: float = 0.15,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Tuple[str, int]:
    """
    Rescue ASR-corrupted verified brand terms (e.g. 无语 -> 谷雨 in brand intro sentences)
    only when phonetic similarity AND unbiased LLM contextual probability agree cleanly.
    Words matching same-scene OCR (`protected_text`) and non-brand usages (属于, 无语了)
    are never altered.
    """
    if not text or not verified_brands or lazy_pinyin is None:
        return text, 0
    eng = _get_engine()
    if eng is None:
        return text, 0

    current = text
    fixes = 0
    clean_prev = _neutralize_brand_in_context(prev_ctx, verified_brands)
    clean_next = _neutralize_brand_in_context(next_ctx, verified_brands)
    protected_norm = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", protected_text or "")

    for brand in verified_brands:
        b_cjk = "".join(_CJK_RE.findall(brand))
        if len(b_cjk) < 2 or brand in current:
            continue

        b_len = len(brand)
        cjk_positions = [i for i, c in enumerate(current) if _CJK_RE.match(c)]
        for k in range(len(cjk_positions) - b_len + 1):
            start = cjk_positions[k]
            end = cjk_positions[k + b_len - 1] + 1
            if end - start != b_len:
                continue
            cand = current[start:end]
            if cand == brand:
                continue
            if protected_norm and cand in protected_norm:
                continue
            if cand[0] in "个这那的了" or _pinyin_similarity(cand, brand) < 0.72 or not _per_char_pinyin_compatible(cand, brand):
                continue

            left = current[:start]
            right = current[end:]
            prev_tail = _clip_left_context(clean_prev, 32) if clean_prev else ""
            pre_head = f"品牌「{brand}」口播：{prev_tail}" if prev_tail else f"护肤品牌「{brand}」测评口播："
            pre = f"{pre_head}{left}"
            suf = _join_chinese_ctx(right, clean_next)
            try:
                orig_s, brand_s, _, _ = eng.score_span_pair(pre, cand, brand, suf, back_chars=3)
            except Exception:
                continue
            diff = brand_s - orig_s
            if diff >= margin_threshold:
                if log_fn:
                    log_fn(
                        f"文本裁判品牌词纠错: {cand!r} -> {brand!r} "
                        f"(Δ/字={diff:+.3f}, 原={orig_s:.2f}, 品牌={brand_s:.2f})"
                    )
                current = left + brand + right
                fixes += 1
                break

    return current, fixes


_PRODUCT_ANCHOR_NOUN_RE = re.compile(
    r"(?:精华油|胶原油|山参油|灵参油|精华水|精华液|精华乳|面霜|眼霜|面膜|原液|气垫霜|参油)"
)


def build_product_anchor(
    ocr_texts: Sequence[str],
    verified_brands: Sequence[str] = (),
) -> str:
    """
    Pick a concise verified product phrase from scene OCR (e.g. '就这个谷雨山参精华油。')
    so causal scoring knows domain product names/abbreviations in surrounding scenes.
    """
    brands = tuple(b for b in (verified_brands or ()) if b)
    cleaned_lines = [t.strip() for t in (ocr_texts or ()) if t and t.strip()]
    if brands:
        for cand_ocr in cleaned_lines:
            if any(b in cand_ocr for b in brands) and 4 <= len(cand_ocr) <= 16:
                return cand_ocr.rstrip("，。！？ ") + "。"
    for cand_ocr in cleaned_lines:
        if 4 <= len(cand_ocr) <= 16 and _PRODUCT_ANCHOR_NOUN_RE.search(cand_ocr):
            return cand_ocr.rstrip("，。！？ ") + "。"
    return ""


def _insert_ocr_boundary_comma(txt: str, prev_ocr: str, local_ocr: str) -> Tuple[str, int]:
    """
    Insert a clause comma when ASR merges the tail of `prev_ocr` directly into the start of
    `local_ocr` without punctuation (e.g. '懂得都懂吧它用的...' -> '懂得都懂吧，它用的...').
    """
    if not txt or not prev_ocr or not local_ocr:
        return txt, 0
    lo_clean = re.sub(r"^[，。！？、；：,\s]+", "", local_ocr)
    lo_prefix = re.sub(r"[，。！？、；：,\s]+", "", lo_clean)[:4]
    po_clean = re.sub(r"[，。！？、；：,\s]+", "", prev_ocr)
    if len(lo_prefix) < 4 or len(po_clean) < 3:
        return txt, 0
    pos = txt.find(lo_prefix)
    if pos < 3:
        return txt, 0
    lead = txt[:pos]
    if any(ch in _PUNCT_STRIP for ch in lead[-1:]):
        return txt, 0
    lead_norm = re.sub(r"[，。！？、；：,\s]+", "", lead)
    if not lead_norm or len(lead_norm) > 10:
        return txt, 0
    po_tail = po_clean[-len(lead_norm):]
    if SequenceMatcher(None, lead_norm, po_tail).ratio() >= 0.72:
        return lead + "，" + txt[pos:], 1
    return txt, 0


def refine_scenes_with_bert(
    scenes: List[Dict],
    ocr_map: Optional[Dict[int, str]] = None,
    verified_brands: Optional[Sequence[str]] = None,
    ocr_mode: str = "phonetic",
    log_callback: Optional[Callable[[str], None]] = None,
) -> int:
    """
    Post-fusion local Qwen3-0.6B referee pass across ordered scene segments.
    Runs safely as a no-op if `models/text_referee_llm` or `onnxruntime_genai` is unavailable.
    """
    if not scenes or not is_referee_available():
        return 0
    if _get_engine() is None:
        return 0

    ocr_map = ocr_map or {}
    brands = tuple(b for b in (verified_brands or ()) if b)
    total_fixes = 0

    def _log(msg: str) -> None:
        logger.info(msg)
        if log_callback:
            try:
                log_callback(msg)
            except Exception:
                pass

    # Identify concise product-name OCR anchor from earlier scenes (e.g. '谷雨山参精华油')
    # so subsequent scenes know verified compound terms (e.g. fixing '三生' -> '山参', '深油' -> '参油').
    ordered_ocrs = [
        (ocr_map.get(sc.get("index")) or sc.get("ocr_subtitle") or "").strip()
        for sc in scenes
    ]
    product_anchor = build_product_anchor(ordered_ocrs, verified_brands=brands)

    n = len(scenes)
    for i, sc in enumerate(scenes):
        txt = (sc.get("text") or "").strip()
        if not txt:
            continue
        idx = sc.get("index", i + 1)

        local_ocr = (ocr_map.get(idx) or sc.get("ocr_subtitle") or "").strip()
        prev_immediate = (scenes[i - 1].get("text") or "").strip() if i > 0 else ""
        prev_txt = _clip_left_context(prev_immediate, 28)
        has_domain_cue = bool(
            re.search(r"[油参肽苷霜液乳膜水粉菊板]|护肤|品牌|精华", f"{txt}{local_ocr}")
            or any(b in f"{txt}{local_ocr}" for b in brands)
        )
        anchor_core = product_anchor.rstrip("。")
        already_in_ctx = bool(
            anchor_core
            and (
                anchor_core in prev_txt
                or anchor_core in txt
                or any(b and (b in prev_txt or b in txt) for b in brands)
            )
        )
        if product_anchor and has_domain_cue and not already_in_ctx:
            prev_txt = product_anchor + prev_txt

        next_immediate = (scenes[i + 1].get("text") or "").strip() if i + 1 < n else ""
        next_txt = _clip_right_context(next_immediate, 20)

        prev_ocr = ""
        if i > 0:
            p_idx = scenes[i - 1].get("index", i)
            prev_ocr = (ocr_map.get(p_idx) or scenes[i - 1].get("ocr_subtitle") or "").strip()
        next_ocr = ""
        if i + 1 < n:
            n_idx = scenes[i + 1].get("index", i + 2)
            next_ocr = (ocr_map.get(n_idx) or scenes[i + 1].get("ocr_subtitle") or "").strip()

        if prev_ocr and local_ocr:
            txt, c0 = _insert_ocr_boundary_comma(txt, prev_ocr, local_ocr)
            total_fixes += c0

        # 1. ASR vs local OCR (and next-scene OCR head spillover) span referee
        para_txt = (sc.get("para_text") or "").strip()
        if local_ocr or next_ocr:
            txt, c1 = _referee_anchored_ocr_spans(
                txt,
                local_ocr,
                prev_ctx=prev_txt,
                next_ctx=next_txt,
                next_ocr_text=next_ocr,
                verified_brands=brands,
                log_fn=_log,
                para_text=para_txt,
            )
            total_fixes += c1

        # 1b. Dual-ASR cross-validation (Qwen3-ASR vs Paraformer-zh, works even with NO OCR)
        adj_ocr = " ".join(p for p in (prev_ocr, next_ocr) if p)
        if para_txt:
            txt, c1b = _referee_dual_asr_spans(
                txt,
                para_txt,
                local_ocr_text=local_ocr,
                prev_ctx=prev_txt,
                next_ctx=next_txt,
                verified_brands=brands,
                log_fn=_log,
                adjacent_ocr_text=adj_ocr,
            )
            total_fixes += c1b

        # 2. Contextual brand rescue (e.g. 无语 -> 谷雨)
        if brands:
            txt, c2 = _rescue_brand_with_context(
                txt,
                brands,
                prev_ctx=prev_txt,
                next_ctx=next_txt,
                protected_text=local_ocr,
                log_fn=_log,
            )
            total_fixes += c2

        # 3. Confusable character disambiguation (闻/纹, 燥/躁)
        txt, c3 = _disambiguate_confusables(
            txt,
            prev_ctx=prev_txt,
            next_ctx=next_txt,
            verified_brands=brands,
            log_fn=_log,
            local_ocr=local_ocr,
        )
        total_fixes += c3

        sc["text"] = txt

    return total_fixes


_SCRIPT_SEMANTIC_CLASSES: Tuple[Tuple[str, Optional[str]], ...] = (
    ("A", "需求"),
    ("B", "人群"),
    ("C", "痛点"),
    ("D", "场景"),
    ("E", "品类PK"),
    ("F", "USP"),
    ("G", "机制"),
    ("H", "权威背书"),
    ("I", "情绪"),
    ("J", None),
)
_SCRIPT_CLASS_TOKEN_IDS: Optional[List[int]] = None
_SCRIPT_CLASS_CACHE: Dict[str, Optional[str]] = {}


def classify_script_tag_semantic(text: str, min_prob: float = 0.38) -> Optional[str]:
    """
    Use the local Qwen3.5-0.8B LLM (1-step next-token logit scoring over A-J)
    as a semantic classifier for script elements.
    """
    global _SCRIPT_CLASS_TOKEN_IDS
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if len(cleaned) < 5:
        return None
    if cleaned in _SCRIPT_CLASS_CACHE:
        return _SCRIPT_CLASS_CACHE[cleaned]

    engine = _get_engine()
    if engine is None or np is None:
        return None

    prompt_prefix = (
        "你是短视频带货脚本标注员，请为下方台词选1个最符合的分类字母（A到J）：\n"
        "A. 需求（用户白话需求，如不用粉底也能白净出门、以油养肤年轻好几岁）\n"
        "B. 人群（精准圈人群，如25岁往上、懒得护肤的用它、熬夜党/干皮）\n"
        "C. 痛点（肌肤焦虑或踩坑痛点，如暗沉蜡黄、断崖式衰老、起皮卡粉、糊一脸）\n"
        "D. 场景（具体生活使用场景，如拉开冰箱、早八赶时间、暖气房、睡前梳妆台）\n"
        "E. 品类PK（淘汰旧品类/跨品类替代/划清界限，如别再买眼霜、面膜不能天天敷、不是普通护肤油）\n"
        "F. USP（明确讲到具体核心成分或独家专利技术工艺，如玻色因/麦角硫因/PDRN/发酵原液/独家配方/专研科技；没讲成分或独家工艺的不要选）\n"
        "G. 机制（价格对比、买赠福利、赠品礼盒与直播间活动，如拍1发2、买一送一、大几百现两位数、专属福利）\n"
        "H. 权威背书（大品牌信赖、明星同款/代言人、特证专利检测报告）\n"
        "I. 情绪（反向凡尔赛、假缺点真反转“除了贵没缺点”、马后炮骂醒）\n"
        "J. 普通过渡句（无明显上述要素）\n"
    )
    prompt_suffix = f"台词：“{cleaned[:60]}”\n最符合的字母是："
    prompt = prompt_prefix + prompt_suffix

    try:
        if isinstance(engine, _Qwen35RefereeAdapter):
            if hasattr(engine._engine, "classify_text_choices"):
                # VisionPsy2's 10-way single-token text logits collapse/drift into random 人群/场景/痛点 on short clips;
                # rely cleanly on Tier-1 curated regex/keywords when VisionPsy2 is active.
                if getattr(engine._engine, "is_visionpsy2", False):
                    return None
                choice_words = [w for w, _ in _SCRIPT_SEMANTIC_CLASSES]
                word_to_tag = {w: tag for w, tag in _SCRIPT_SEMANTIC_CLASSES}
                ranked = engine._engine.classify_text_choices(prompt_prefix, prompt_suffix, choice_words)
                if not ranked:
                    return None
                best_word, best_prob = ranked[0]
                best_tag = word_to_tag.get(best_word)
                result = best_tag if (best_tag is not None and best_prob >= min_prob) else None
                if len(_SCRIPT_CLASS_CACHE) < 512:
                    _SCRIPT_CLASS_CACHE[cleaned] = result
                return result
            tok = engine._engine.tokenizer
            if _SCRIPT_CLASS_TOKEN_IDS is None:
                ids: List[int] = []
                for word, _ in _SCRIPT_SEMANTIC_CLASSES:
                    enc = list(tok.encode(word))
                    if not enc:
                        return None
                    ids.append(int(enc[0]))
                _SCRIPT_CLASS_TOKEN_IDS = ids
            logits = engine._engine.get_next_token_logits_with_prefix(prompt_prefix, prompt_suffix)
        else:
            if og is None:
                return None
            with engine._infer_lock:
                tok = engine._tokenizer
                if _SCRIPT_CLASS_TOKEN_IDS is None:
                    ids = []
                    for word, _ in _SCRIPT_SEMANTIC_CLASSES:
                        enc = list(tok.encode(word))
                        if not enc:
                            return None
                        ids.append(int(enc[0]))
                    _SCRIPT_CLASS_TOKEN_IDS = ids
                pids = list(tok.encode(prompt))
                params = og.GeneratorParams(engine._model)
                params.set_search_options(max_length=len(pids) + 2, do_sample=False)
                gen = og.Generator(engine._model, params)
                gen.append_tokens(pids)
                logits = gen.get_logits()[0, -1, :]

        scores = np.array([float(logits[tid]) for tid in _SCRIPT_CLASS_TOKEN_IDS], dtype=np.float64)
        scores -= np.max(scores)
        probs = np.exp(scores)
        probs /= np.sum(probs)
        best_idx = int(np.argmax(probs))
        best_prob = float(probs[best_idx])
        best_tag = _SCRIPT_SEMANTIC_CLASSES[best_idx][1]
        result = best_tag if (best_tag is not None and best_prob >= min_prob) else None
        if len(_SCRIPT_CLASS_CACHE) < 512:
            _SCRIPT_CLASS_CACHE[cleaned] = result
        return result
    except Exception as e:
        logger.debug(f"Semantic script classification skipped: {e}")
        return None

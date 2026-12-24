"""
Shared local Qwen3.5-0.8B native multimodal ONNX engine (`onnxruntime` only).

Serves two local offline roles from a single ~725 MB bundled model:
1. Contextual ASR/OCR subtitle referee (`text_referee.py`) via single-pass
   causal log-likelihood scoring (`score_tail_logprob`).
2. Local offline visual scene tagging (`visual_tagger.py`) via native early-fusion
   vision-language inference (`generate_vision`).

Zero extra runtime dependencies beyond `onnxruntime`, `numpy`, and `Pillow`.
"""

from __future__ import annotations

import gc
import json
import logging
import math
import os
import re
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import numpy as np
except Exception:
    np = None  # type: ignore

try:
    import onnxruntime as ort
except Exception:
    ort = None  # type: ignore

try:
    from PIL import Image
except Exception:
    Image = None  # type: ignore

logger = logging.getLogger(__name__)


def find_qwen35_model_dir() -> Optional[Path]:
    """Locate bundled `models/qwen3.5-0.8b-onnx` directory across dev and frozen builds."""
    candidates: List[Path] = []
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        candidates.append(Path(env_root) / "models" / "qwen3.5-0.8b-onnx")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "models" / "qwen3.5-0.8b-onnx")
        candidates.append(exe_dir / "_internal" / "models" / "qwen3.5-0.8b-onnx")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "models" / "qwen3.5-0.8b-onnx")
    candidates.append(Path(__file__).resolve().parent.parent / "models" / "qwen3.5-0.8b-onnx")

    for d in candidates:
        onnx_dir = d / "onnx"
        if (
            (d / "tokenizer.json").exists()
            and (onnx_dir / "embed_tokens_q4.onnx").exists()
            and (onnx_dir / "decoder_model_merged_q4.onnx").exists()
        ):
            return d
    return None


def is_qwen35_available() -> bool:
    return find_qwen35_model_dir() is not None and ort is not None and np is not None


def _bytes_to_unicode() -> Dict[int, str]:
    bs = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, [chr(c) for c in cs]))


class QwenBPETokenizer:
    """Zero-dependency ByteLevel BPE tokenizer reading HuggingFace `tokenizer.json`."""

    def __init__(self, tokenizer_json_path: Path):
        with open(tokenizer_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.vocab: Dict[str, int] = data["model"]["vocab"]
        self.id_to_token: Dict[int, str] = {v: k for k, v in self.vocab.items()}
        self.added_tokens: Dict[str, int] = {}
        for item in data.get("added_tokens", []):
            tok = item["content"]
            tid = item["id"]
            self.added_tokens[tok] = tid
            self.id_to_token[tid] = tok

        raw_merges = data["model"]["merges"]
        self.bpe_ranks: Dict[Tuple[str, str], int] = {}
        for idx, m in enumerate(raw_merges):
            if isinstance(m, str):
                parts = tuple(m.split(" ", 1))
            else:
                parts = (m[0], m[1])
            self.bpe_ranks[parts] = idx

        self.byte_encoder = _bytes_to_unicode()
        self.byte_decoder = {v: k for k, v in self.byte_encoder.items()}
        self._bpe_cache: Dict[str, List[str]] = {}

        if self.added_tokens:
            esc = [re.escape(k) for k in sorted(self.added_tokens.keys(), key=len, reverse=True)]
            self._special_re = re.compile("(" + "|".join(esc) + ")")
        else:
            self._special_re = None

        self._chunk_re = re.compile(
            r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\w]?\w+|\d| ?[^\s\w]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
        )

    def _bpe(self, token: str) -> List[str]:
        cached = self._bpe_cache.get(token)
        if cached is not None:
            return cached
        word = list(token)
        if len(word) <= 1:
            self._bpe_cache[token] = word
            return word
        while True:
            min_rank = None
            best_pair = None
            for i in range(len(word) - 1):
                pair = (word[i], word[i + 1])
                rank = self.bpe_ranks.get(pair)
                if rank is not None and (min_rank is None or rank < min_rank):
                    min_rank = rank
                    best_pair = pair
            if best_pair is None:
                break
            a, b = best_pair
            new_word: List[str] = []
            i = 0
            while i < len(word):
                if i < len(word) - 1 and word[i] == a and word[i + 1] == b:
                    new_word.append(a + b)
                    i += 2
                else:
                    new_word.append(word[i])
                    i += 1
            word = new_word
            if len(word) == 1:
                break
        if len(self._bpe_cache) > 50000:
            self._bpe_cache.clear()
        self._bpe_cache[token] = word
        return word

    def encode(self, text: str) -> List[int]:
        if not text:
            return []
        ids: List[int] = []
        segments = self._special_re.split(text) if self._special_re else [text]
        for seg in segments:
            if not seg:
                continue
            if seg in self.added_tokens:
                ids.append(self.added_tokens[seg])
                continue
            for chunk in self._chunk_re.findall(seg):
                b_str = "".join(self.byte_encoder[b] for b in chunk.encode("utf-8"))
                for bpe_tok in self._bpe(b_str):
                    tid = self.vocab.get(bpe_tok)
                    if tid is not None:
                        ids.append(tid)
        return ids

    def decode(self, ids: List[int], skip_special_tokens: bool = True) -> str:
        byte_buf = bytearray()
        special_ids = set(self.added_tokens.values()) if skip_special_tokens else set()
        for tid in ids:
            if tid in special_ids:
                continue
            tok = self.id_to_token.get(int(tid), "")
            for ch in tok:
                b = self.byte_decoder.get(ch)
                if b is not None:
                    byte_buf.append(b)
        return byte_buf.decode("utf-8", errors="replace")


class LocalQwen35Engine:
    """Thread-safe shared Qwen3.5-0.8B ONNX engine for text scoring and vision tagging."""

    IMAGE_TOKEN_ID = 248056
    VISION_START_ID = 248053
    VISION_END_ID = 248054
    EOS_IDS = {248044, 248046}

    def __init__(self, model_dir: Path):
        if ort is None or np is None:
            raise RuntimeError("onnxruntime and numpy are required for LocalQwen35Engine")
        self.model_dir = Path(model_dir)
        self.tokenizer = QwenBPETokenizer(self.model_dir / "tokenizer.json")
        self._infer_lock = threading.Lock()

        from .utils import get_system_hardware_profile
        hw = get_system_hardware_profile()
        cpu_threads = int(hw.get("ai_threads", 4) or 4)
        use_arena = float(hw.get("ram_gb", 0.0) or 0.0) >= 24.0

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = cpu_threads
        opts.inter_op_num_threads = 1
        opts.enable_cpu_mem_arena = use_arena
        opts.log_severity_level = 3
        try:
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
        except Exception:
            pass
        self._sess_opts = opts
        self._vision_prefix_cache: Dict[Tuple[str, str], Tuple[int, Dict[str, np.ndarray], np.ndarray]] = {}
        self._vision_shared_emb_cache: Dict[str, Tuple[int, np.ndarray, np.ndarray]] = {}
        self._vision_suffix_emb_cache: Dict[Tuple[str, str], np.ndarray] = {}
        self._text_prefix_cache: Dict[str, Tuple[int, Dict[str, np.ndarray]]] = {}

        onnx_dir = self.model_dir / "onnx"
        self.embed_sess = ort.InferenceSession(
            str(onnx_dir / "embed_tokens_q4.onnx"),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self.decoder_sess = ort.InferenceSession(
            str(onnx_dir / "decoder_model_merged_q4.onnx"),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        # Vision encoder is loaded lazily on first vision call so text-only runs stay lean
        self._vision_sess = None

        self.cache_inputs = [
            (i.name, i.shape)
            for i in self.decoder_sess.get_inputs()
            if i.name.startswith("past_")
        ]
        self.cache_outputs = [
            o.name for o in self.decoder_sess.get_outputs() if o.name.startswith("present")
        ]

    def _get_vision_sess(self):
        if self._vision_sess is not None:
            return self._vision_sess
        vision_path = self.model_dir / "onnx" / "vision_encoder_q4.onnx"
        if not vision_path.exists():
            raise FileNotFoundError(f"Vision encoder not found: {vision_path}")
        self._vision_sess = ort.InferenceSession(
            str(vision_path),
            sess_options=self._sess_opts,
            providers=["CPUExecutionProvider"],
        )
        return self._vision_sess

    def has_vision(self) -> bool:
        return (self.model_dir / "onnx" / "vision_encoder_q4.onnx").exists() and Image is not None

    def _empty_cache(self, batch_size: int = 1) -> Dict[str, np.ndarray]:
        cache: Dict[str, np.ndarray] = {}
        for name, _ in self.cache_inputs:
            if name.startswith("past_conv."):
                cache[name] = np.zeros((batch_size, 6144, 3), dtype=np.float32)
            elif name.startswith("past_recurrent."):
                cache[name] = np.zeros((batch_size, 16, 128, 128), dtype=np.float32)
            elif name.startswith("past_key_values."):
                cache[name] = np.zeros((batch_size, 2, 0, 256), dtype=np.float32)
        return cache

    def score_tail_logprob(self, full_ids: List[int], prefix_len: int) -> float:
        """Single-pass causal log-likelihood sum of `full_ids[prefix_len:]`."""
        if not full_ids or prefix_len >= len(full_ids):
            return 0.0
        with self._infer_lock:
            seq_len = len(full_ids)
            input_ids = np.array([full_ids], dtype=np.int64)
            inputs_embeds = self.embed_sess.run(None, {"input_ids": input_ids})[0]
            attention_mask = np.ones((1, seq_len), dtype=np.int64)
            pos_1d = np.arange(seq_len, dtype=np.int64)[None, :]
            position_ids = np.stack([pos_1d, pos_1d, pos_1d], axis=0)

            feeds = {
                "inputs_embeds": inputs_embeds,
                "attention_mask": attention_mask,
                "position_ids": position_ids,
                "num_logits_to_keep": np.array(0, dtype=np.int64),
            }
            feeds.update(self._empty_cache(1))
            logits = self.decoder_sess.run(["logits"], feeds)[0][0]  # [S, V]

            total_lp = 0.0
            for pos in range(prefix_len, seq_len):
                row = logits[pos - 1]
                tid = full_ids[pos]
                m = float(np.max(row))
                lse = m + math.log(float(np.sum(np.exp(row - m))))
                total_lp += float(row[tid]) - lse
            return total_lp

    def get_next_token_logits(self, input_ids: List[int]) -> np.ndarray:
        """Single-pass next-token logits `[vocab_size]` at the final position."""
        with self._infer_lock:
            seq_len = len(input_ids)
            ids_arr = np.array([input_ids], dtype=np.int64)
            inputs_embeds = self.embed_sess.run(None, {"input_ids": ids_arr})[0]
            attention_mask = np.ones((1, seq_len), dtype=np.int64)
            pos_1d = np.arange(seq_len, dtype=np.int64)[None, :]
            position_ids = np.stack([pos_1d, pos_1d, pos_1d], axis=0)

            feeds = {
                "inputs_embeds": inputs_embeds,
                "attention_mask": attention_mask,
                "position_ids": position_ids,
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(self._empty_cache(1))
            return self.decoder_sess.run(["logits"], feeds)[0][0, -1, :]

    def get_next_token_logits_with_prefix(self, prefix_text: str, suffix_text: str) -> np.ndarray:
        """
        Single-pass next-token logits `[vocab_size]` reusing cached KV/Conv/Recurrent state
        for `prefix_text`. Mathematically identical to `get_next_token_logits(encode(prefix + suffix))`
        while running ~6-8x faster when `prefix_text` is shared across scenes.
        """
        with self._infer_lock:
            cached = self._text_prefix_cache.get(prefix_text)
            if cached is None:
                pre_ids = self.tokenizer.encode(prefix_text)
                pre_len = len(pre_ids)
                pre_emb = self.embed_sess.run(None, {"input_ids": np.array([pre_ids], dtype=np.int64)})[0]
                pos_1d = np.arange(pre_len, dtype=np.int64)[None, :]
                pre_pos = np.stack([pos_1d, pos_1d, pos_1d], axis=0)
                feeds = {
                    "inputs_embeds": pre_emb,
                    "attention_mask": np.ones((1, pre_len), dtype=np.int64),
                    "position_ids": pre_pos,
                    "num_logits_to_keep": np.array(1, dtype=np.int64),
                }
                feeds.update(self._empty_cache(1))
                out_names = ["logits"] + self.cache_outputs
                outs = self.decoder_sess.run(out_names, feeds)
                prefix_cache: Dict[str, np.ndarray] = {}
                for name, val in zip(self.cache_outputs, outs[1:]):
                    if name.startswith("present."):
                        prefix_cache["past_key_values." + name[len("present.") :]] = val
                    else:
                        prefix_cache[name.replace("present_", "past_", 1)] = val
                if len(self._text_prefix_cache) >= 4:
                    self._text_prefix_cache.clear()
                cached = (pre_len, prefix_cache)
                self._text_prefix_cache[prefix_text] = cached

            pre_len, prefix_cache = cached
            suf_ids = self.tokenizer.encode(suffix_text)
            if not suf_ids:
                return self.get_next_token_logits(self.tokenizer.encode(prefix_text))
            suf_len = len(suf_ids)
            total_len = pre_len + suf_len
            suf_emb = self.embed_sess.run(None, {"input_ids": np.array([suf_ids], dtype=np.int64)})[0]
            pos_1d = np.arange(pre_len, total_len, dtype=np.int64)[None, :]
            suf_pos = np.stack([pos_1d, pos_1d, pos_1d], axis=0)
            s_feeds = {
                "inputs_embeds": suf_emb,
                "attention_mask": np.ones((1, total_len), dtype=np.int64),
                "position_ids": suf_pos,
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            s_feeds.update(prefix_cache)
            return self.decoder_sess.run(["logits"], s_feeds)[0][0, -1, :]

    def _preprocess_image(self, img, max_side: int = 256) -> Tuple[np.ndarray, np.ndarray]:
        img = img.convert("RGB")
        w, h = img.size
        scale = min(1.0, max_side / max(1, max(w, h)))
        nw = max(32, int(round((w * scale) / 32)) * 32)
        nh = max(32, int(round((h * scale) / 32)) * 32)
        img = img.resize((nw, nh), Image.Resampling.BICUBIC)

        arr = np.asarray(img, dtype=np.float32) / 255.0
        arr = (arr - 0.5) / 0.5
        arr = arr.transpose(2, 0, 1)  # [3, H, W]
        frames = np.stack([arr, arr], axis=0)  # temporal_patch_size = 2

        p = 16
        m = 2
        grid_t = 1
        grid_h = nh // p
        grid_w = nw // p
        patches = frames.reshape(grid_t, 2, 3, grid_h // m, m, p, grid_w // m, m, p)
        patches = patches.transpose(0, 3, 6, 4, 7, 2, 1, 5, 8)
        pixel_values = patches.reshape(grid_t * grid_h * grid_w, 3 * 2 * p * p).astype(np.float32)
        grid_thw = np.array([[grid_t, grid_h, grid_w]], dtype=np.int64)
        return pixel_values, grid_thw

    def generate_vision(
        self,
        img,
        user_prompt: str,
        max_new_tokens: int = 24,
        max_side: int = 256,
    ) -> str:
        """Run greedy multimodal inference on a PIL Image + text prompt (non-thinking mode)."""
        if Image is None:
            raise RuntimeError("Pillow is required for generate_vision")
        with self._infer_lock:
            vision_sess = self._get_vision_sess()
            pixel_values, grid_thw = self._preprocess_image(img, max_side=max_side)
            img_features = vision_sess.run(
                None, {"pixel_values": pixel_values, "image_grid_thw": grid_thw}
            )[0]
            num_img_tokens = img_features.shape[0]
            grid_h, grid_w = int(grid_thw[0, 1]), int(grid_thw[0, 2])
            llm_h, llm_w = grid_h // 2, grid_w // 2

            pre_txt = "<|im_start|>user\n<|vision_start|>"
            post_txt = (
                f"<|vision_end|>{user_prompt}<|im_end|>\n"
                "<|im_start|>assistant\n<think>\n\n</think>\n"
            )
            pre_ids = self.tokenizer.encode(pre_txt)
            post_ids = self.tokenizer.encode(post_txt)
            full_ids = pre_ids + [self.IMAGE_TOKEN_ID] * num_img_tokens + post_ids
            seq_len = len(full_ids)

            input_ids = np.array([full_ids], dtype=np.int64)
            inputs_embeds = self.embed_sess.run(None, {"input_ids": input_ids})[0]
            img_start = len(pre_ids)
            inputs_embeds[0, img_start : img_start + num_img_tokens, :] = img_features

            pos_t = np.zeros(seq_len, dtype=np.int64)
            pos_h = np.zeros(seq_len, dtype=np.int64)
            pos_w = np.zeros(seq_len, dtype=np.int64)
            for i in range(img_start):
                pos_t[i] = pos_h[i] = pos_w[i] = i
            idx = img_start
            for h_i in range(llm_h):
                for w_i in range(llm_w):
                    pos_t[idx] = img_start
                    pos_h[idx] = img_start + h_i
                    pos_w[idx] = img_start + w_i
                    idx += 1
            next_pos = img_start + max(llm_h, llm_w)
            for i in range(img_start + num_img_tokens, seq_len):
                pos_t[i] = pos_h[i] = pos_w[i] = next_pos
                next_pos += 1

            position_ids = np.stack([pos_t[None, :], pos_h[None, :], pos_w[None, :]], axis=0)
            cache = self._empty_cache(1)
            total_len = seq_len

            generated: List[int] = []
            for _ in range(max_new_tokens):
                feeds = {
                    "inputs_embeds": inputs_embeds,
                    "attention_mask": np.ones((1, total_len), dtype=np.int64),
                    "position_ids": position_ids,
                    "num_logits_to_keep": np.array(1, dtype=np.int64),
                }
                feeds.update(cache)
                out_names = ["logits"] + self.cache_outputs
                outs = self.decoder_sess.run(out_names, feeds)
                logits = outs[0][0, -1, :]
                next_tok = int(np.argmax(logits))
                if next_tok in self.EOS_IDS:
                    break
                generated.append(next_tok)

                for name, val in zip(self.cache_outputs, outs[1:]):
                    if name.startswith("present."):
                        cache["past_key_values." + name[len("present.") :]] = val
                    else:
                        cache[name.replace("present_", "past_", 1)] = val

                inputs_embeds = self.embed_sess.run(
                    None, {"input_ids": np.array([[next_tok]], dtype=np.int64)}
                )[0]
                position_ids = np.full((3, 1, 1), next_pos, dtype=np.int64)
                next_pos += 1
                total_len += 1

            return self.tokenizer.decode(generated, skip_special_tokens=True).strip()

    def classify_vision_choices(
        self,
        img,
        user_prompt: str,
        choices: List[str],
        assistant_prefix: str = "答案：",
        max_side: int = 224,
    ) -> List[Tuple[str, float]]:
        """
        Single-pass multimodal classification via next-token logit scoring over
        `choices` (e.g. ['A', 'B', ...]). Keeps Qwen3.5's native image-before-question
        layout so Gated DeltaNet layers attend accurately to visual details.
        """
        if Image is None:
            raise RuntimeError("Pillow is required for classify_vision_choices")
        if not choices:
            return []
        with self._infer_lock:
            vision_sess = self._get_vision_sess()
            pixel_values, grid_thw = self._preprocess_image(img, max_side=max_side)
            img_features = vision_sess.run(
                None, {"pixel_values": pixel_values, "image_grid_thw": grid_thw}
            )[0]
            num_img_tokens = img_features.shape[0]
            grid_h, grid_w = int(grid_thw[0, 1]), int(grid_thw[0, 2])
            llm_h, llm_w = grid_h // 2, grid_w // 2

            cache_key = (user_prompt, assistant_prefix)
            tok_cached = self._vision_prefix_cache.get(cache_key)
            if tok_cached is None:
                pre_txt = "<|im_start|>user\n<|vision_start|>"
                post_txt = (
                    f"<|vision_end|>{user_prompt}<|im_end|>\n"
                    f"<|im_start|>assistant\n<think>\n\n</think>\n{assistant_prefix}"
                )
                pre_ids = self.tokenizer.encode(pre_txt)
                post_ids = self.tokenizer.encode(post_txt)
                pre_emb = self.embed_sess.run(None, {"input_ids": np.array([pre_ids], dtype=np.int64)})[0]
                post_emb = self.embed_sess.run(None, {"input_ids": np.array([post_ids], dtype=np.int64)})[0]
                if len(self._vision_prefix_cache) >= 8:
                    self._vision_prefix_cache.clear()
                tok_cached = (len(pre_ids), {"pre": pre_emb}, post_emb)
                self._vision_prefix_cache[cache_key] = tok_cached

            img_start, pre_map, post_emb = tok_cached
            pre_emb = pre_map["pre"]
            post_len = post_emb.shape[1]
            seq_len = img_start + num_img_tokens + post_len
            inputs_embeds = np.concatenate([pre_emb, img_features[None, :, :], post_emb], axis=1)

            pos_t = np.zeros(seq_len, dtype=np.int64)
            pos_h = np.zeros(seq_len, dtype=np.int64)
            pos_w = np.zeros(seq_len, dtype=np.int64)
            for i in range(img_start):
                pos_t[i] = pos_h[i] = pos_w[i] = i
            idx = img_start
            for h_i in range(llm_h):
                for w_i in range(llm_w):
                    pos_t[idx] = img_start
                    pos_h[idx] = img_start + h_i
                    pos_w[idx] = img_start + w_i
                    idx += 1
            next_pos = img_start + max(llm_h, llm_w)
            for i in range(img_start + num_img_tokens, seq_len):
                pos_t[i] = pos_h[i] = pos_w[i] = next_pos
                next_pos += 1

            feeds = {
                "inputs_embeds": inputs_embeds,
                "attention_mask": np.ones((1, seq_len), dtype=np.int64),
                "position_ids": np.stack([pos_t[None, :], pos_h[None, :], pos_w[None, :]], axis=0),
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(self._empty_cache(1))
            logits = self.decoder_sess.run(["logits"], feeds)[0][0, -1, :]

            valid_pairs: List[Tuple[str, int]] = []
            for ch in choices:
                enc = self.tokenizer.encode(ch)
                if enc:
                    valid_pairs.append((ch, int(enc[0])))
            if not valid_pairs:
                return []

            scores = np.array([float(logits[tid]) for _, tid in valid_pairs], dtype=np.float64)
            scores -= np.max(scores)
            probs = np.exp(scores)
            probs /= np.sum(probs)
            order = np.argsort(-probs)
            return [(valid_pairs[i][0], float(probs[i])) for i in order]

    def prefill_encoded_video_cache(
        self,
        vid_features: np.ndarray,
        grid_t: int,
        llm_h: int,
        llm_w: int,
        shared_prefix: str = "忽略画面文字。\n",
    ) -> Tuple[int, int, Dict[str, np.ndarray]]:
        """
        Prefill the decoder ONCE over `<|im_start|>user\\n<|vision_start|>[vid_features]<|vision_end|>{shared_prefix}`
        and return `(pre_len, next_pos, prefix_cache)` so multiple binary visual probes on the same scene
        reuse the cached KV / Conv / Recurrent state (~2.5-3x faster, mathematically identical within ~1e-6).
        """
        if vid_features is None or vid_features.shape[0] == 0:
            raise ValueError("vid_features must be non-empty")
        with self._infer_lock:
            shared_cached = self._vision_shared_emb_cache.get(shared_prefix)
            if shared_cached is None:
                pre_ids = self.tokenizer.encode("<|im_start|>user\n<|vision_start|>")
                mid_ids = self.tokenizer.encode(f"<|vision_end|>{shared_prefix}")
                pre_emb = self.embed_sess.run(None, {"input_ids": np.array([pre_ids], dtype=np.int64)})[0]
                mid_emb = self.embed_sess.run(None, {"input_ids": np.array([mid_ids], dtype=np.int64)})[0]
                if len(self._vision_shared_emb_cache) >= 8:
                    self._vision_shared_emb_cache.clear()
                shared_cached = (len(pre_ids), pre_emb, mid_emb)
                self._vision_shared_emb_cache[shared_prefix] = shared_cached

            img_start, pre_emb, mid_emb = shared_cached
            num_vid_tokens = vid_features.shape[0]
            pre_len = img_start + num_vid_tokens + mid_emb.shape[1]
            inputs_embeds = np.concatenate([pre_emb, vid_features[None, :, :], mid_emb], axis=1)

            pos_t = np.zeros(pre_len, dtype=np.int64)
            pos_h = np.zeros(pre_len, dtype=np.int64)
            pos_w = np.zeros(pre_len, dtype=np.int64)
            for i in range(img_start):
                pos_t[i] = pos_h[i] = pos_w[i] = i
            idx = img_start
            for t_i in range(grid_t):
                for h_i in range(llm_h):
                    for w_i in range(llm_w):
                        pos_t[idx] = img_start + t_i
                        pos_h[idx] = img_start + h_i
                        pos_w[idx] = img_start + w_i
                        idx += 1
            next_pos = img_start + max(grid_t, llm_h, llm_w)
            for i in range(img_start + num_vid_tokens, pre_len):
                pos_t[i] = pos_h[i] = pos_w[i] = next_pos
                next_pos += 1

            feeds = {
                "inputs_embeds": inputs_embeds,
                "attention_mask": np.ones((1, pre_len), dtype=np.int64),
                "position_ids": np.stack([pos_t[None, :], pos_h[None, :], pos_w[None, :]], axis=0),
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(self._empty_cache(1))
            outs = self.decoder_sess.run(["logits"] + self.cache_outputs, feeds)
            prefix_cache: Dict[str, np.ndarray] = {}
            for name, val in zip(self.cache_outputs, outs[1:]):
                if name.startswith("present."):
                    prefix_cache["past_key_values." + name[len("present.") :]] = val
                else:
                    prefix_cache[name.replace("present_", "past_", 1)] = val
            return pre_len, next_pos, prefix_cache

    def classify_from_video_cache(
        self,
        pre_len: int,
        next_pos: int,
        prefix_cache: Dict[str, np.ndarray],
        suffix_prompt: str,
        choices: List[str],
        assistant_prefix: str = "答案：",
    ) -> List[Tuple[str, float]]:
        """
        Evaluate a short classification prompt suffix on top of a prefilled visual prefix cache
        returned by `prefill_encoded_video_cache`.
        """
        if not choices or not prefix_cache:
            return []
        with self._infer_lock:
            cache_key = (suffix_prompt, assistant_prefix)
            suf_emb = self._vision_suffix_emb_cache.get(cache_key)
            if suf_emb is None:
                suf_txt = (
                    f"{suffix_prompt}<|im_end|>\n"
                    f"<|im_start|>assistant\n<think>\n\n</think>\n{assistant_prefix}"
                )
                suf_ids = self.tokenizer.encode(suf_txt)
                suf_emb = self.embed_sess.run(None, {"input_ids": np.array([suf_ids], dtype=np.int64)})[0]
                if len(self._vision_suffix_emb_cache) >= 32:
                    self._vision_suffix_emb_cache.clear()
                self._vision_suffix_emb_cache[cache_key] = suf_emb

            suf_len = suf_emb.shape[1]
            total_len = pre_len + suf_len
            pos_1d = np.arange(next_pos, next_pos + suf_len, dtype=np.int64)[None, :]
            feeds = {
                "inputs_embeds": suf_emb,
                "attention_mask": np.ones((1, total_len), dtype=np.int64),
                "position_ids": np.stack([pos_1d, pos_1d, pos_1d], axis=0),
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(prefix_cache)
            logits = self.decoder_sess.run(["logits"], feeds)[0][0, -1, :]

            valid_pairs: List[Tuple[str, int]] = []
            for ch in choices:
                enc = self.tokenizer.encode(ch)
                if enc:
                    valid_pairs.append((ch, int(enc[0])))
            if not valid_pairs:
                return []

            scores = np.array([float(logits[tid]) for _, tid in valid_pairs], dtype=np.float64)
            scores -= np.max(scores)
            probs = np.exp(scores)
            probs /= np.sum(probs)
            order = np.argsort(-probs)
            return [(valid_pairs[i][0], float(probs[i])) for i in order]

    def encode_video_frames(
        self,
        frames: List,
        max_side: int = 224,
    ) -> Tuple[np.ndarray, int, int, int]:
        """
        Encode a sequence of PIL frames into native Qwen3.5 3D video visual embeddings.
        Returns `(vid_features, grid_t, llm_h, llm_w)` so multiple classification passes
        (e.g., main visual tag + usage-action body-part refinement) reuse the same features
        without re-running the vision encoder.
        """
        if Image is None:
            raise RuntimeError("Pillow is required for encode_video_frames")
        if not frames:
            raise ValueError("frames must be a non-empty list of PIL Images")
        rgb_frames = [fr.convert("RGB") for fr in frames]
        w, h = rgb_frames[0].size
        scale = min(1.0, max_side / max(1, max(w, h)))
        nw = max(32, int(round((w * scale) / 32)) * 32)
        nh = max(32, int(round((h * scale) / 32)) * 32)

        arrs: List[np.ndarray] = []
        for fr in rgb_frames:
            fr_r = fr.resize((nw, nh), Image.Resampling.BICUBIC)
            a = np.asarray(fr_r, dtype=np.float32) / 255.0
            a = (a - 0.5) / 0.5
            arrs.append(a.transpose(2, 0, 1))
        if len(arrs) % 2 == 1:
            arrs.append(arrs[-1])

        stacked = np.stack(arrs, axis=0)  # [T, 3, H, W]
        p = 16
        m = 2
        grid_t = len(arrs) // 2
        grid_h = nh // p
        grid_w = nw // p
        patches = stacked.reshape(grid_t, 2, 3, grid_h // m, m, p, grid_w // m, m, p)
        patches = patches.transpose(0, 3, 6, 4, 7, 2, 1, 5, 8)
        pixel_values = patches.reshape(grid_t * grid_h * grid_w, 3 * 2 * p * p).astype(np.float32)
        grid_thw = np.array([[grid_t, grid_h, grid_w]], dtype=np.int64)

        with self._infer_lock:
            vision_sess = self._get_vision_sess()
            vid_features = vision_sess.run(
                None, {"pixel_values": pixel_values, "image_grid_thw": grid_thw}
            )[0]
        return vid_features, grid_t, grid_h // 2, grid_w // 2

    def classify_encoded_video_choices(
        self,
        vid_features: np.ndarray,
        grid_t: int,
        llm_h: int,
        llm_w: int,
        user_prompt: str,
        choices: List[str],
        assistant_prefix: str = "答案：",
    ) -> List[Tuple[str, float]]:
        """
        Single-pass multimodal classification over pre-encoded 3D video features using
        native temporal MRoPE (`pos_t = img_start + t_i`).
        """
        if not choices or vid_features is None or vid_features.shape[0] == 0:
            return []
        with self._infer_lock:
            num_vid_tokens = vid_features.shape[0]
            cache_key = (user_prompt, assistant_prefix)
            tok_cached = self._vision_prefix_cache.get(cache_key)
            if tok_cached is None:
                pre_txt = "<|im_start|>user\n<|vision_start|>"
                post_txt = (
                    f"<|vision_end|>{user_prompt}<|im_end|>\n"
                    f"<|im_start|>assistant\n<think>\n\n</think>\n{assistant_prefix}"
                )
                pre_ids = self.tokenizer.encode(pre_txt)
                post_ids = self.tokenizer.encode(post_txt)
                pre_emb = self.embed_sess.run(None, {"input_ids": np.array([pre_ids], dtype=np.int64)})[0]
                post_emb = self.embed_sess.run(None, {"input_ids": np.array([post_ids], dtype=np.int64)})[0]
                if len(self._vision_prefix_cache) >= 12:
                    self._vision_prefix_cache.clear()
                tok_cached = (len(pre_ids), {"pre": pre_emb}, post_emb)
                self._vision_prefix_cache[cache_key] = tok_cached

            img_start, pre_map, post_emb = tok_cached
            pre_emb = pre_map["pre"]
            post_len = post_emb.shape[1]
            seq_len = img_start + num_vid_tokens + post_len
            inputs_embeds = np.concatenate([pre_emb, vid_features[None, :, :], post_emb], axis=1)

            pos_t = np.zeros(seq_len, dtype=np.int64)
            pos_h = np.zeros(seq_len, dtype=np.int64)
            pos_w = np.zeros(seq_len, dtype=np.int64)
            for i in range(img_start):
                pos_t[i] = pos_h[i] = pos_w[i] = i
            idx = img_start
            for t_i in range(grid_t):
                for h_i in range(llm_h):
                    for w_i in range(llm_w):
                        pos_t[idx] = img_start + t_i
                        pos_h[idx] = img_start + h_i
                        pos_w[idx] = img_start + w_i
                        idx += 1
            next_pos = img_start + max(grid_t, llm_h, llm_w)
            for i in range(img_start + num_vid_tokens, seq_len):
                pos_t[i] = pos_h[i] = pos_w[i] = next_pos
                next_pos += 1

            feeds = {
                "inputs_embeds": inputs_embeds,
                "attention_mask": np.ones((1, seq_len), dtype=np.int64),
                "position_ids": np.stack([pos_t[None, :], pos_h[None, :], pos_w[None, :]], axis=0),
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(self._empty_cache(1))
            logits = self.decoder_sess.run(["logits"], feeds)[0][0, -1, :]

            valid_pairs: List[Tuple[str, int]] = []
            for ch in choices:
                enc = self.tokenizer.encode(ch)
                if enc:
                    valid_pairs.append((ch, int(enc[0])))
            if not valid_pairs:
                return []

            scores = np.array([float(logits[tid]) for _, tid in valid_pairs], dtype=np.float64)
            scores -= np.max(scores)
            probs = np.exp(scores)
            probs /= np.sum(probs)
            order = np.argsort(-probs)
            return [(valid_pairs[i][0], float(probs[i])) for i in order]

    def prefill_encoded_video_cache(
        self,
        vid_features: np.ndarray,
        grid_t: int,
        llm_h: int,
        llm_w: int,
        shared_prefix: str = "忽略画面文字。\n",
    ) -> Tuple[int, int, Dict[str, np.ndarray]]:
        """
        Prefill the decoder ONCE over `<|im_start|>user\\n<|vision_start|>[vid_features]<|vision_end|>{shared_prefix}`
        and return `(pre_len, next_pos, prefix_cache)` so multiple binary visual probes on the same scene
        reuse the cached KV / Conv / Recurrent state (~2.5-3x faster, mathematically identical within ~1e-6).
        """
        if vid_features is None or vid_features.shape[0] == 0:
            raise ValueError("vid_features must be non-empty")
        with self._infer_lock:
            shared_cached = self._vision_shared_emb_cache.get(shared_prefix)
            if shared_cached is None:
                pre_ids = self.tokenizer.encode("<|im_start|>user\n<|vision_start|>")
                mid_ids = self.tokenizer.encode(f"<|vision_end|>{shared_prefix}")
                pre_emb = self.embed_sess.run(None, {"input_ids": np.array([pre_ids], dtype=np.int64)})[0]
                mid_emb = self.embed_sess.run(None, {"input_ids": np.array([mid_ids], dtype=np.int64)})[0]
                if len(self._vision_shared_emb_cache) >= 8:
                    self._vision_shared_emb_cache.clear()
                shared_cached = (len(pre_ids), pre_emb, mid_emb)
                self._vision_shared_emb_cache[shared_prefix] = shared_cached

            img_start, pre_emb, mid_emb = shared_cached
            num_vid_tokens = vid_features.shape[0]
            pre_len = img_start + num_vid_tokens + mid_emb.shape[1]
            inputs_embeds = np.concatenate([pre_emb, vid_features[None, :, :], mid_emb], axis=1)

            pos_t = np.zeros(pre_len, dtype=np.int64)
            pos_h = np.zeros(pre_len, dtype=np.int64)
            pos_w = np.zeros(pre_len, dtype=np.int64)
            for i in range(img_start):
                pos_t[i] = pos_h[i] = pos_w[i] = i
            idx = img_start
            for t_i in range(grid_t):
                for h_i in range(llm_h):
                    for w_i in range(llm_w):
                        pos_t[idx] = img_start + t_i
                        pos_h[idx] = img_start + h_i
                        pos_w[idx] = img_start + w_i
                        idx += 1
            next_pos = img_start + max(grid_t, llm_h, llm_w)
            for i in range(img_start + num_vid_tokens, pre_len):
                pos_t[i] = pos_h[i] = pos_w[i] = next_pos
                next_pos += 1

            feeds = {
                "inputs_embeds": inputs_embeds,
                "attention_mask": np.ones((1, pre_len), dtype=np.int64),
                "position_ids": np.stack([pos_t[None, :], pos_h[None, :], pos_w[None, :]], axis=0),
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(self._empty_cache(1))
            outs = self.decoder_sess.run(["logits"] + self.cache_outputs, feeds)
            prefix_cache: Dict[str, np.ndarray] = {}
            for name, val in zip(self.cache_outputs, outs[1:]):
                if name.startswith("present."):
                    prefix_cache["past_key_values." + name[len("present.") :]] = val
                else:
                    prefix_cache[name.replace("present_", "past_", 1)] = val
            return pre_len, next_pos, prefix_cache

    def classify_from_video_cache(
        self,
        pre_len: int,
        next_pos: int,
        prefix_cache: Dict[str, np.ndarray],
        suffix_prompt: str,
        choices: List[str],
        assistant_prefix: str = "答案：",
    ) -> List[Tuple[str, float]]:
        """
        Evaluate a short classification prompt suffix on top of a prefilled visual prefix cache
        returned by `prefill_encoded_video_cache`.
        """
        if not choices or not prefix_cache:
            return []
        with self._infer_lock:
            cache_key = (suffix_prompt, assistant_prefix)
            suf_emb = self._vision_suffix_emb_cache.get(cache_key)
            if suf_emb is None:
                suf_txt = (
                    f"{suffix_prompt}<|im_end|>\n"
                    f"<|im_start|>assistant\n<think>\n\n</think>\n{assistant_prefix}"
                )
                suf_ids = self.tokenizer.encode(suf_txt)
                suf_emb = self.embed_sess.run(None, {"input_ids": np.array([suf_ids], dtype=np.int64)})[0]
                if len(self._vision_suffix_emb_cache) >= 32:
                    self._vision_suffix_emb_cache.clear()
                self._vision_suffix_emb_cache[cache_key] = suf_emb

            suf_len = suf_emb.shape[1]
            total_len = pre_len + suf_len
            pos_1d = np.arange(next_pos, next_pos + suf_len, dtype=np.int64)[None, :]
            feeds = {
                "inputs_embeds": suf_emb,
                "attention_mask": np.ones((1, total_len), dtype=np.int64),
                "position_ids": np.stack([pos_1d, pos_1d, pos_1d], axis=0),
                "num_logits_to_keep": np.array(1, dtype=np.int64),
            }
            feeds.update(prefix_cache)
            logits = self.decoder_sess.run(["logits"], feeds)[0][0, -1, :]

            valid_pairs: List[Tuple[str, int]] = []
            for ch in choices:
                enc = self.tokenizer.encode(ch)
                if enc:
                    valid_pairs.append((ch, int(enc[0])))
            if not valid_pairs:
                return []

            scores = np.array([float(logits[tid]) for _, tid in valid_pairs], dtype=np.float64)
            scores -= np.max(scores)
            probs = np.exp(scores)
            probs /= np.sum(probs)
            order = np.argsort(-probs)
            return [(valid_pairs[i][0], float(probs[i])) for i in order]


_ENGINE: Optional[LocalQwen35Engine] = None
_ENGINE_LOCK = threading.Lock()
_ENGINE_FAILED = False
_ENGINE_LOAD_ERROR: Optional[str] = None


def get_qwen35_load_error() -> Optional[str]:
    """Return the last load error string if Qwen3.5-0.8B failed to initialize."""
    return _ENGINE_LOAD_ERROR


def get_qwen35_engine() -> Optional[LocalQwen35Engine]:
    """Lazily initialize and share the single Qwen3.5-0.8B ONNX engine across modules."""
    global _ENGINE, _ENGINE_FAILED, _ENGINE_LOAD_ERROR
    if _ENGINE is not None:
        return _ENGINE
    if _ENGINE_FAILED:
        return None
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            return _ENGINE
        if _ENGINE_FAILED:
            return None
        model_dir = find_qwen35_model_dir()
        if model_dir is None or ort is None or np is None:
            _ENGINE_FAILED = True
            _ENGINE_LOAD_ERROR = "模型文件未安装或 onnxruntime 不可用"
            return None
        try:
            _ENGINE = LocalQwen35Engine(model_dir)
            _ENGINE_LOAD_ERROR = None
            logger.info(f"Loaded shared local Qwen3.5-0.8B ONNX engine from {model_dir}")
        except Exception as e:
            _ENGINE_LOAD_ERROR = str(e)
            logger.error(f"Failed to load local Qwen3.5-0.8B ONNX engine: {e}")
            _ENGINE_FAILED = True
            _ENGINE = None
        return _ENGINE


def unload_qwen35_model() -> bool:
    """Release the shared Qwen3.5-0.8B ONNX sessions from RAM when idle."""
    global _ENGINE, _ENGINE_FAILED, _ENGINE_LOAD_ERROR
    with _ENGINE_LOCK:
        if _ENGINE is None:
            return False
        try:
            _ENGINE._vision_prefix_cache.clear()
            _ENGINE._vision_shared_emb_cache.clear()
            _ENGINE._vision_suffix_emb_cache.clear()
            _ENGINE._text_prefix_cache.clear()
            _ENGINE._vision_sess = None
            _ENGINE.embed_sess = None  # type: ignore
            _ENGINE.decoder_sess = None  # type: ignore
        except Exception:
            pass
        _ENGINE = None
        _ENGINE_FAILED = False
        _ENGINE_LOAD_ERROR = None
        gc.collect()
        return True

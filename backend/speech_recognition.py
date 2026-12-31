import difflib
import os
import re
import subprocess
from pathlib import Path
from .utils import get_subprocess_kwargs

try:
    from pypinyin import lazy_pinyin
except Exception:
    lazy_pinyin = None

KNOWN_HALLUCINATIONS = [
    r"Human\s*Rights\s*Watch.*$",
    r"is\s+a\s+non-profit\s+organization.*$",
    r"HumanRightsWatch",
    r"Human\s*Rights\s*Watch",
    r"Amara\.org",
    r"Subtitles\s*by",
    r"Translated\s*by",
    r"Thank\s*you\s*for\s*watching",
    r"Thanks\s*for\s*watching",
]

_TERMINAL_PUNC = set("。！？.!?")
_CLAUSE_PUNC = set("，,;；:：")
_ALL_PUNC = set("，。！？、；：,.!?;:·—…\"'“”‘’()（）[]【】《》")
_TRAILING_WRAPPERS = "\"'“”‘’()（）[]【】《》「」『』"


def _token_trailing_punc(token: str) -> str:
    """Return functional trailing punctuation after stripping wrapper quotes/brackets."""
    stripped = token.strip().rstrip(_TRAILING_WRAPPERS)
    return stripped[-1:] if stripped else ""


def clean_asr_text(text: str) -> str:
    """
    Cleans raw ASR output by stripping special tokens (<|...|>)
    and filtering out repetitive model hallucinations on silence.
    """
    if not text:
        return ""
    # 1. 过滤特殊标记，如 <|endoftext|>, <|im_start|>, <|im_end|> 等
    text = re.sub(r"<\|.*?\|>", "", text)

    # 2. 过滤常见静音字幕幻觉水印
    for pattern in KNOWN_HALLUCINATIONS:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE)

    # 3. 规范中英文空格：去掉中文与中文/标点之间多余空格，合并被拆开的单个大写缩写字母 (如 D P D P -> DPDP)
    text = re.sub(r"(?<=[\u4e00-\u9fff，。！？、；：])\s+|\s+(?=[\u4e00-\u9fff，。！？、；：])", "", text)
    text = re.sub(r"(?<![A-Za-z])(?:[A-Z]\s+){1,}[A-Z](?![A-Za-z])", lambda m: re.sub(r"\s+", "", m.group(0)), text)

    text = text.strip()
    if not text:
        return ""

    # 4. 检测病态连续重复 (例如同一单词或短语重复 3 次及以上)
    deduped = re.sub(r"(.{2,25}?)\1{2,}", r"\1", text)
    if len(deduped) < 3 and len(text) > 10:
        return ""

    return text.strip()


try:
    import sherpa_onnx
    import wave
    import numpy as np
except Exception:
    sherpa_onnx = None
    np = None
    import traceback
    try:
        with open(os.path.expanduser("~/Desktop/scenegif_import_error.log"), "w", encoding="utf-8") as f:
            f.write("Failed to load sherpa_onnx:\n" + traceback.format_exc())
    except Exception:
        pass


def extract_audio(video_path: str, output_audio_path: str, ffmpeg_path: str):
    """
    Extracts 16kHz mono audio from a video file suitable for speech recognition.
    """
    command = [
        ffmpeg_path,
        "-y",
        "-i", video_path,
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-ac", "1",
        output_audio_path
    ]
    subprocess.run(command, capture_output=True, **get_subprocess_kwargs())
    return os.path.exists(output_audio_path)


def _normalize_hotwords(initial_prompt: str) -> str:
    """Normalize user prompt terms (comma / Chinese comma separated) for hotwords biasing."""
    if not initial_prompt:
        return ""
    terms = [t.strip() for t in re.split(r"[,，、;\n]+", initial_prompt) if t.strip()]
    return ",".join(terms)


def _spoken_char_count(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace() and ch not in _ALL_PUNC)


def _tokens_to_text(tokens: list) -> str:
    raw = "".join(tok for _, tok in tokens)
    return clean_asr_text(raw)


def _para_tokens_to_text(tokens: list) -> str:
    """Convert raw Paraformer token stream (handling '@@' subwords) into normalized Chinese/ASCII text."""
    if not tokens:
        return ""
    parts = []
    prev_glue = False
    for _, tok in tokens:
        raw = (tok or "").strip()
        if not raw:
            continue
        is_glue = raw.endswith("@@")
        piece = raw[:-2] if is_glue else raw
        if not piece:
            prev_glue = is_glue
            continue
        if (
            parts
            and not prev_glue
            and piece[0].isascii()
            and piece[0].isalnum()
            and parts[-1][-1].isascii()
            and parts[-1][-1].isalnum()
            and len(parts[-1]) > 1
            and len(piece) > 1
        ):
            parts.append(" " + piece)
        else:
            parts.append(piece)
        prev_glue = is_glue
    return clean_asr_text("".join(parts))


def _compute_frame_rms(all_samples, sample_rate: int, hop_sec: float = 0.02, win_sec: float = 0.04):
    """Compute smoothed 20ms-stride RMS energy profile for acoustic valley search."""
    hop = max(1, int(sample_rate * hop_sec))
    win = max(hop, int(sample_rate * win_sec))
    n = len(all_samples)
    if n <= win:
        rms_val = float(np.sqrt(np.mean(all_samples ** 2))) if n > 0 else 0.0
        return np.array([rms_val], dtype=np.float32), hop_sec

    num_frames = (n - win) // hop + 1
    rms = np.empty(num_frames, dtype=np.float32)
    for i in range(num_frames):
        seg = all_samples[i * hop : i * hop + win]
        rms[i] = float(np.sqrt(np.mean(seg * seg)))

    # Smooth across ~100ms (5 frames) to avoid transient micro-dips inside vowels
    if num_frames >= 5:
        kernel = np.ones(5, dtype=np.float32) / 5.0
        rms = np.convolve(rms, kernel, mode="same")
    return rms, hop_sec


def _find_energy_valley_chunks(all_samples, sample_rate: int, min_dur: float, max_dur: float) -> list:
    """
    Split audio into (start_sample, end_sample) chunks inside [min_dur, max_dur]
    by locating the quietest smoothed RMS energy valley instead of fixed cuts.
    """
    total_samples = len(all_samples)
    total_dur = total_samples / float(sample_rate)
    if total_dur <= max_dur:
        return [(0, total_samples)]

    rms, hop_sec = _compute_frame_rms(all_samples, sample_rate)
    chunks = []
    cur_t = 0.0

    while cur_t < total_dur:
        remaining = total_dur - cur_t
        if remaining <= max_dur:
            chunks.append((int(cur_t * sample_rate), total_samples))
            break

        search_start = cur_t + min_dur
        search_end = min(total_dur - 1.5, cur_t + max_dur)
        if search_end <= search_start:
            cut_t = min(total_dur, cur_t + max_dur)
        else:
            i_start = max(0, int(search_start / hop_sec))
            i_end = min(len(rms) - 1, int(search_end / hop_sec))
            if i_end <= i_start:
                cut_t = min(total_dur, cur_t + max_dur)
            else:
                local_rms = rms[i_start : i_end + 1]
                # Mild preference toward ~80% of [min_dur, max_dur] when energy is near-equal
                best_rel_idx = int(np.argmin(local_rms))
                cut_t = (i_start + best_rel_idx) * hop_sec

        cut_sample = min(total_samples, max(int((cur_t + 1.0) * sample_rate), int(cut_t * sample_rate)))
        start_sample = int(cur_t * sample_rate)
        if cut_sample <= start_sample:
            cut_sample = min(total_samples, start_sample + int(max_dur * sample_rate))
        chunks.append((start_sample, cut_sample))
        cur_t = cut_sample / float(sample_rate)

    return chunks


def _find_pause_guided_chunks(
    para_tokens: list,
    all_samples,
    sample_rate: int,
    min_dur: float = 8.0,
    max_dur: float = 18.0,
) -> list:
    """
    Plan audio cuts inside [min_dur, max_dur] primarily at real acoustic pauses
    detected by Paraformer token gaps, falling back to low-RMS energy valleys.
    """
    total_samples = len(all_samples)
    total_dur = total_samples / float(sample_rate)
    if total_dur <= max_dur:
        return [(0, total_samples)]
    if not para_tokens or len(para_tokens) < 2:
        return _find_energy_valley_chunks(all_samples, sample_rate, min_dur, max_dur)

    rms, hop_sec = _compute_frame_rms(all_samples, sample_rate)
    pauses = []
    for i in range(len(para_tokens) - 1):
        t1 = para_tokens[i][0]
        t2 = para_tokens[i + 1][0]
        gap = t2 - t1
        if gap >= 0.14:
            pauses.append(((t1 + t2) / 2.0, gap))

    chunks = []
    cur_t = 0.0

    while cur_t < total_dur:
        remaining = total_dur - cur_t
        if remaining <= max_dur:
            chunks.append((int(cur_t * sample_rate), total_samples))
            break

        w_start = cur_t + min_dur
        w_end = min(total_dur - 1.5, cur_t + max_dur)
        candidates = [(mid, gap) for mid, gap in pauses if w_start <= mid <= w_end]

        cut_t = None
        if candidates:
            # Prefer clear sentence-level pauses >= 0.35s first, then >= 0.22s, then any >= 0.14s
            very_strong = [c for c in candidates if c[1] >= 0.35]
            strong = [c for c in candidates if c[1] >= 0.22]
            pool = very_strong if very_strong else (strong if strong else candidates)

            def _score_cut(item):
                mid, gap = item
                f_idx = min(len(rms) - 1, max(0, int(mid / hop_sec)))
                energy_pen = float(rms[f_idx]) * 0.5
                # Slight preference for longer chunks within safe bounds to preserve context
                len_bonus = ((mid - w_start) / max(1.0, w_end - w_start)) * 0.05
                return gap + len_bonus - energy_pen

            cut_t = max(pool, key=_score_cut)[0]

        if cut_t is None:
            # Fallback to RMS valley in this window
            i_start = max(0, int(w_start / hop_sec))
            i_end = min(len(rms) - 1, int(w_end / hop_sec))
            if i_end > i_start:
                cut_t = (i_start + int(np.argmin(rms[i_start : i_end + 1]))) * hop_sec
            else:
                cut_t = min(total_dur, cur_t + max_dur)

        start_sample = int(cur_t * sample_rate)
        cut_sample = min(total_samples, max(start_sample + int(1.0 * sample_rate), int(cut_t * sample_rate)))
        chunks.append((start_sample, cut_sample))
        cur_t = cut_sample / float(sample_rate)

    return chunks


def _char_align_key(ch: str) -> str:
    """Map a spoken char to a normalized phonetic key for cross-model timestamp alignment."""
    if ch.isascii():
        return ch.lower()
    if "\u4e00" <= ch <= "\u9fff" and lazy_pinyin is not None:
        try:
            py = lazy_pinyin(ch)[0]
            # Collapse common southern/northern consonant confusions so homophones anchor cleanly
            if py.startswith(("zh", "ch", "sh")):
                py = py[0] + py[2:]
            if py.endswith(("ing", "eng")):
                py = py[:-1]
            return py
        except Exception:
            return ch
    return ch


def _run_paraformer_pass(all_samples, sample_rate: int, model_dir: str) -> list:
    """Run Paraformer with energy-valley chunking to extract exact per-token timestamps."""
    model_file = os.path.join(model_dir, "model.int8.onnx")
    tokens_file = os.path.join(model_dir, "tokens.txt")
    if not os.path.exists(model_file):
        raise RuntimeError(f"Paraformer model not found at {model_file}")

    from .utils import get_system_hardware_profile
    _asr_threads = get_system_hardware_profile()["ai_threads"]
    recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=model_file,
        tokens=tokens_file,
        num_threads=_asr_threads,
    )
    chunks = _find_energy_valley_chunks(all_samples, sample_rate, min_dur=18.0, max_dur=28.0)
    para_tokens = []

    for start_sample, end_sample in chunks:
        chunk = all_samples[start_sample:end_sample]
        chunk_start_time = start_sample / float(sample_rate)
        chunk_dur = len(chunk) / float(sample_rate)

        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, chunk.tolist())
        recognizer.decode_stream(stream)
        res = stream.result

        has_ts = len(res.timestamps) > 0
        num_toks = len(res.tokens)
        for i, tok in enumerate(res.tokens):
            clean_tok = tok.strip()
            if not clean_tok or (clean_tok.startswith("<|") and clean_tok.endswith("|>")):
                continue
            if has_ts and i < len(res.timestamps):
                ts = float(res.timestamps[i]) + chunk_start_time
            elif has_ts:
                ts = float(res.timestamps[-1]) + chunk_start_time
            else:
                ts = chunk_start_time + (i / max(1, num_toks)) * chunk_dur
            para_tokens.append((ts, clean_tok))

    return para_tokens


def _align_qwen_tokens_to_timestamps(
    qwen_tokens: list,
    para_slice: list,
    chunk_start: float,
    chunk_end: float,
) -> list:
    """
    Align Qwen3-ASR chunk tokens (which lack timestamps) against Paraformer's
    acoustic character timestamps in the same chunk using phonetic SequenceMatcher.
    Returns list of (abs_timestamp, token_str).
    """
    if not qwen_tokens:
        return []

    chunk_dur = max(0.1, chunk_end - chunk_start)
    # Build spoken char units from Qwen3-ASR tokens
    q_spoken = []  # (q_tok_idx, char, key)
    for ti, tok in enumerate(qwen_tokens):
        for ch in tok:
            if ch.isspace() or ch in _ALL_PUNC:
                continue
            q_spoken.append((ti, ch, _char_align_key(ch)))

    if not q_spoken or not para_slice:
        n = len(qwen_tokens)
        return [
            (chunk_start + (i / max(1, n)) * chunk_dur, tok)
            for i, tok in enumerate(qwen_tokens)
        ]

    # Expand Paraformer tokens into spoken char units
    p_spoken = []  # (ts, ch, key)
    for p_ts, p_tok in para_slice:
        chars = [c for c in p_tok if not c.isspace() and c not in _ALL_PUNC]
        if not chars:
            continue
        step = 0.08 / max(1, len(chars))
        for k, ch in enumerate(chars):
            p_spoken.append((p_ts + k * step, ch, _char_align_key(ch)))

    if not p_spoken:
        n = len(qwen_tokens)
        return [
            (chunk_start + (i / max(1, n)) * chunk_dur, tok)
            for i, tok in enumerate(qwen_tokens)
        ]

    # First pass exact char match fallback if phonetic keys diverge too much,
    # otherwise phonetic keys handle homophones (瞒/满, 妆/霜, D/d) seamlessly
    q_keys = [item[2] for item in q_spoken]
    p_keys = [item[2] for item in p_spoken]
    sm = difflib.SequenceMatcher(None, q_keys, p_keys, autojunk=False)

    q_char_ts = [None] * len(q_spoken)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                q_char_ts[i1 + k] = p_spoken[j1 + k][0]

    # Interpolate unmatched spoken chars strictly between nearest matched anchors
    matched_indices = [idx for idx, val in enumerate(q_char_ts) if val is not None]
    if not matched_indices:
        n = len(qwen_tokens)
        return [
            (chunk_start + (i / max(1, n)) * chunk_dur, tok)
            for i, tok in enumerate(qwen_tokens)
        ]

    first_p_ts = max(chunk_start, p_spoken[0][0])
    last_p_ts = min(chunk_end, p_spoken[-1][0] + 0.15)

    for idx in range(len(q_char_ts)):
        if q_char_ts[idx] is not None:
            continue
        left_idx = max((m for m in matched_indices if m < idx), default=None)
        right_idx = min((m for m in matched_indices if m > idx), default=None)
        if left_idx is not None and right_idx is not None:
            ratio = (idx - left_idx) / float(right_idx - left_idx)
            q_char_ts[idx] = q_char_ts[left_idx] + ratio * (q_char_ts[right_idx] - q_char_ts[left_idx])
        elif left_idx is not None:
            # Extrapolate tail proportional to remaining span
            rem = max(1, len(q_char_ts) - 1 - left_idx)
            ratio = (idx - left_idx) / float(rem)
            q_char_ts[idx] = q_char_ts[left_idx] + ratio * max(0.05, last_p_ts - q_char_ts[left_idx])
        elif right_idx is not None:
            ratio = idx / float(max(1, right_idx))
            q_char_ts[idx] = first_p_ts + ratio * max(0.05, q_char_ts[right_idx] - first_p_ts)

    # Map spoken char timestamps back to Qwen3-ASR token indices
    tok_first_ts = {}
    tok_last_ts = {}
    for s_idx, (ti, _, _) in enumerate(q_spoken):
        ts_val = float(q_char_ts[s_idx])
        if ti not in tok_first_ts:
            tok_first_ts[ti] = ts_val
        tok_last_ts[ti] = ts_val

    aligned = []
    last_ts = first_p_ts
    for ti, tok in enumerate(qwen_tokens):
        if ti in tok_first_ts:
            ts_val = max(last_ts, tok_first_ts[ti])
            aligned.append((ts_val, tok))
            last_ts = max(ts_val, tok_last_ts[ti])
        else:
            # Punctuation / space token: anchor right after previous spoken token
            next_spoken_ts = next((tok_first_ts[k] for k in range(ti + 1, len(qwen_tokens)) if k in tok_first_ts), None)
            punc_ts = last_ts + 0.02
            if next_spoken_ts is not None:
                punc_ts = min(punc_ts, max(last_ts, next_spoken_ts - 0.01))
            aligned.append((punc_ts, tok))
            last_ts = punc_ts

    return aligned


def _token_pause_gap(cur_ts: float, cur_token: str, next_ts: float) -> float:
    """Estimate acoustic pause between tokens after subtracting multi-char articulation time."""
    articul_pad = max(0, _spoken_char_count(cur_token) - 1) * 0.15
    return max(0.0, (next_ts - cur_ts) - articul_pad)


def _build_sentences_from_tokens(all_tokens: list, has_punctuation: bool = True) -> list:
    """
    Build coherent, grammatical sentences from timestamped tokens.
    Never splits inside enumeration marks (`、`) or normal short commas,
    and avoids fragmenting 1-char particles.
    Each returned item carries start, end, text, and raw tokens for scene-aware alignment.
    """
    if not all_tokens:
        return []

    sentences = []
    cur_tokens = []
    cur_start = None

    for idx, (ts, token) in enumerate(all_tokens):
        if cur_start is None:
            cur_start = ts
        cur_tokens.append((ts, token))

        is_last = (idx == len(all_tokens) - 1)
        gap = _token_pause_gap(ts, token, all_tokens[idx + 1][0]) if not is_last else 0.0
        raw_so_far = "".join(t for _, t in cur_tokens)
        spoken_len = _spoken_char_count(raw_so_far)

        should_split = False
        if is_last:
            should_split = True
        elif has_punctuation:
            last_ch = _token_trailing_punc(token)
            next_tok = all_tokens[idx + 1][1].strip() if not is_last else ""
            # Guard against decimal points like "1.0" / "2.0"
            is_decimal_dot = (
                last_ch == "."
                and (
                    (len(raw_so_far) >= 2 and raw_so_far[-2].isdigit())
                    or (next_tok[:1].isdigit())
                )
            )
            if last_ch in _TERMINAL_PUNC and not is_decimal_dot:
                # Split on sentence-ending punctuation (allow tiny interjection only if followed by a clear pause)
                if spoken_len >= 2 or gap >= 0.25:
                    should_split = True
            elif gap >= 0.72 and spoken_len >= 4 and not (next_tok and next_tok[0] in _CLAUSE_PUNC):
                # Long acoustic silence pause even if punctuation was omitted (wait to include trailing comma if next)
                should_split = True
            elif last_ch in _CLAUSE_PUNC and spoken_len >= 28 and gap >= 0.30:
                # Ultra-long multi-clause sentence with genuine breath pause at a comma
                should_split = True
        else:
            # Punctuation-free model (e.g., standalone Paraformer): rely on real acoustic pauses
            if gap >= 0.65 and spoken_len >= 3:
                should_split = True
            elif spoken_len >= 12 and gap >= 0.30:
                should_split = True
            elif spoken_len >= 28 and gap >= 0.16:
                should_split = True

        if should_split:
            cleaned = re.sub(r"^[，,;；:：、\s]+", "", clean_asr_text(raw_so_far))
            if cleaned and _spoken_char_count(cleaned) >= 1:
                sentences.append({
                    "start": cur_start,
                    "end": ts + 0.15,
                    "text": cleaned,
                    "tokens": list(cur_tokens),
                })
            cur_tokens = []
            cur_start = None

    # Merge any stray 1-char artifact or trailing phrase completion (e.g. "我真的是超级" + "爱。")
    merged = []
    for sent in sentences:
        prev_open = bool(merged and merged[-1]["text"][-1:] not in (_TERMINAL_PUNC | _CLAUSE_PUNC))
        cur_chars = _spoken_char_count(sent["text"])
        if merged and (
            (cur_chars <= 1 and sent["text"][-1:] not in _TERMINAL_PUNC and (sent["start"] - merged[-1]["end"]) < 0.8)
            or (prev_open and cur_chars <= 2 and (sent["start"] - merged[-1]["end"]) < 1.2)
        ):
            merged[-1]["tokens"].extend(sent["tokens"])
            merged[-1]["end"] = max(merged[-1]["end"], sent["end"])
            merged[-1]["text"] = _tokens_to_text(merged[-1]["tokens"])
        else:
            merged.append(sent)

    return merged


def _stitch_overlapped_chunks(chunk_entries: list) -> list:
    """
    Stitch consecutive Qwen3-ASR chunks decoded with a ~0.55s acoustic overlap.
    Finds matching character anchors inside the overlap zone around each nominal cut point
    so boundary words are neither dropped nor duplicated, and artificial chunk-end periods
    do not chop mid-sentence clauses.
    """
    if not chunk_entries:
        return []
    if len(chunk_entries) == 1:
        return list(chunk_entries[0]["tokens"])

    def _spoken_chars_in_window(tokens, t_min, t_max):
        out = []
        for t_idx, (ts, tok) in enumerate(tokens):
            if ts < t_min or ts > t_max:
                continue
            for c_idx, ch in enumerate(tok):
                if not ch.isspace() and ch not in _ALL_PUNC:
                    out.append((t_idx, c_idx, ch, ts))
        return out

    _DANGLING_TAIL_CHARS = set("我的了着把将向从对给在跟和与先也还就才要会能可但而")
    stitched_tokens = []

    for idx in range(len(chunk_entries) - 1):
        cur_toks = chunk_entries[idx]["tokens"]
        nxt_toks = chunk_entries[idx + 1]["tokens"]
        cut_t = chunk_entries[idx]["cut_t"]

        if not cur_toks:
            continue
        if not nxt_toks:
            stitched_tokens.extend(cur_toks)
            continue

        cur_win = _spoken_chars_in_window(cur_toks, cut_t - 1.15, cut_t + 0.85)
        nxt_win = _spoken_chars_in_window(nxt_toks, cut_t - 0.85, cut_t + 1.15)
        cur_str = "".join(item[2] for item in cur_win)
        nxt_str = "".join(item[2] for item in nxt_win)

        match = difflib.SequenceMatcher(None, cur_str, nxt_str, autojunk=False).find_longest_match(
            0, len(cur_str), 0, len(nxt_str)
        ) if cur_str and nxt_str else None

        anchored = False
        if match and match.size >= 2:
            c_t_idx, c_off, _, c_ts = cur_win[match.a]
            n_t_idx, n_off, _, n_ts = nxt_win[match.b]
            if abs(c_ts - n_ts) <= 0.90:
                left_slice = list(cur_toks[:c_t_idx])
                if c_off > 0:
                    prefix = cur_toks[c_t_idx][1][:c_off]
                    if prefix:
                        left_slice.append((cur_toks[c_t_idx][0], prefix))
                right_slice = []
                if n_off > 0:
                    suffix = nxt_toks[n_t_idx][1][n_off:]
                    if suffix:
                        right_slice.append((nxt_toks[n_t_idx][0], suffix))
                    right_slice.extend(nxt_toks[n_t_idx + 1 :])
                else:
                    right_slice.extend(nxt_toks[n_t_idx:])

                # If overlap clipped a trailing comma/colon right before the continuation, strip artificial period
                while left_slice and not left_slice[-1][1].strip():
                    left_slice.pop()
                if left_slice and left_slice[-1][1].strip() in ("。", "."):
                    left_slice.pop()

                stitched_tokens.extend(left_slice)
                chunk_entries[idx + 1]["tokens"] = right_slice
                anchored = True

        if not anchored:
            # Silence gap at boundary: split strictly at nominal cut_t and clean dangling chunk-end periods
            left_slice = [t for t in cur_toks if t[0] <= cut_t + 0.05] or list(cur_toks)
            right_slice = [t for t in nxt_toks if t[0] > cut_t + 0.05] or list(nxt_toks)
            if left_slice and right_slice:
                last_tok_text = left_slice[-1][1].strip()
                if last_tok_text and last_tok_text[-1] in ("。", "."):
                    tail_chars = []
                    for _, tk in reversed(left_slice):
                        for ch in reversed(tk.strip()):
                            if ch in _TERMINAL_PUNC or ch in _CLAUSE_PUNC:
                                break
                            if ch not in _ALL_PUNC and not ch.isspace():
                                tail_chars.append(ch)
                        else:
                            continue
                        break
                    tail_str = "".join(reversed(tail_chars))
                    gap_across = right_slice[0][0] - left_slice[-1][0]
                    if (
                        (len(tail_str) <= 2 and gap_across < 0.85)
                        or (len(tail_str) <= 5 and tail_str and tail_str[-1] in _DANGLING_TAIL_CHARS and gap_across < 0.75)
                    ):
                        stripped_tok = left_slice[-1][1].rstrip("。. ")
                        if stripped_tok:
                            left_slice[-1] = (left_slice[-1][0], stripped_tok)
                        else:
                            left_slice.pop()
            stitched_tokens.extend(left_slice)
            chunk_entries[idx + 1]["tokens"] = right_slice

    if chunk_entries[-1]["tokens"]:
        stitched_tokens.extend(chunk_entries[-1]["tokens"])
    return stitched_tokens


def transcribe_audio(
    audio_path: str,
    model_dir: str,
    model_type: str = "sensevoice",
    initial_prompt: str = "",
    progress_callback=None,
):
    """
    Transcribes audio using local sherpa-onnx models with pause/valley-guided chunking
    and acoustic timestamp alignment so sentences are never chopped mid-word.
    """
    if sherpa_onnx is None:
        raise RuntimeError("sherpa-onnx is not installed.")

    with wave.open(audio_path, "rb") as f:
        sample_rate = f.getframerate()
        frames = f.readframes(f.getnframes())
        all_samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

    clean_hotwords = _normalize_hotwords(initial_prompt)
    all_tokens = []
    para_tokens = []
    has_punctuation = True

    if model_type == "paraformer":
        has_punctuation = False
        all_tokens = _run_paraformer_pass(all_samples, sample_rate, model_dir)

    elif model_type == "qwen3_asr":
        conv_frontend = os.path.join(model_dir, "conv_frontend.onnx")
        encoder = os.path.join(model_dir, "encoder.int8.onnx")
        decoder = os.path.join(model_dir, "decoder.int8.onnx")
        tokenizer_dir = os.path.join(model_dir, "tokenizer")
        if not os.path.exists(encoder):
            raise RuntimeError(f"Qwen3-ASR model not found at {encoder}")

        # Pass 1 (Fast acoustic timestamps): Paraformer gives exact timestamps & pause boundaries
        if progress_callback:
            try:
                progress_callback(0, 1, "找停顿切点")
            except Exception:
                pass
        para_tokens = []
        try:
            para_dir = get_model_path("paraformer")
            para_tokens = _run_paraformer_pass(all_samples, sample_rate, para_dir)
        except Exception:
            para_tokens = []

        chunks = _find_pause_guided_chunks(
            para_tokens, all_samples, sample_rate, min_dur=8.0, max_dur=19.0
        )

        import gc
        gc.collect()
        from .utils import get_system_hardware_profile
        _asr_threads = get_system_hardware_profile()["ai_threads"]

        recognizer = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=conv_frontend,
            encoder=encoder,
            decoder=decoder,
            tokenizer=tokenizer_dir,
            num_threads=_asr_threads,
            max_new_tokens=256,
            hotwords=clean_hotwords,
        )

        total_samples = len(all_samples)
        overlap_samples = int(0.55 * sample_rate)
        chunk_entries = []
        total_chunks = max(len(chunks), 1)
        for c_idx, (start_sample, end_sample) in enumerate(chunks):
            if progress_callback:
                try:
                    progress_callback(c_idx + 1, total_chunks, f"第 {c_idx + 1}/{total_chunks} 段")
                except Exception:
                    pass
            pad_start = max(0, start_sample - overlap_samples) if c_idx > 0 else start_sample
            pad_end = min(total_samples, end_sample + overlap_samples) if c_idx < len(chunks) - 1 else end_sample
            chunk = all_samples[pad_start:pad_end]
            chunk_start = pad_start / float(sample_rate)
            chunk_end = pad_end / float(sample_rate)
            nominal_cut_t = end_sample / float(sample_rate) if c_idx < len(chunks) - 1 else None

            stream = recognizer.create_stream()
            stream.accept_waveform(sample_rate, chunk.tolist())
            recognizer.decode_stream(stream)
            result = stream.result

            raw_tokens = []
            for tok in result.tokens:
                stripped = tok.strip()
                if stripped.startswith("<|") and stripped.endswith("|>"):
                    continue
                if tok:
                    raw_tokens.append(tok)

            if not raw_tokens:
                continue

            para_slice = [
                (ts, pt) for ts, pt in para_tokens
                if (chunk_start - 0.15) <= ts <= (chunk_end + 0.15)
            ]
            if len(result.timestamps) == len(result.tokens) and len(result.timestamps) > 0:
                # Future-proof if sherpa-onnx adds native Qwen3 timestamps
                aligned = []
                for i, tok in enumerate(result.tokens):
                    stripped = tok.strip()
                    if stripped.startswith("<|") and stripped.endswith("|>"):
                        continue
                    if tok:
                        aligned.append((float(result.timestamps[i]) + chunk_start, tok))
            else:
                aligned = _align_qwen_tokens_to_timestamps(raw_tokens, para_slice, chunk_start, chunk_end)
            if aligned:
                chunk_entries.append({"tokens": aligned, "cut_t": nominal_cut_t})

        all_tokens = _stitch_overlapped_chunks(chunk_entries)

    elif model_type == "funasr_nano":
        encoder_adaptor = os.path.join(model_dir, "encoder_adaptor.int8.onnx")
        llm = os.path.join(model_dir, "llm.int8.onnx")
        embedding = os.path.join(model_dir, "embedding.int8.onnx")
        tokenizer_dir = os.path.join(model_dir, "Qwen3-0.6B")
        if not os.path.exists(llm):
            raise RuntimeError(f"FunASR Nano model not found at {llm}")

        recognizer = sherpa_onnx.OfflineRecognizer.from_funasr_nano(
            encoder_adaptor=encoder_adaptor,
            llm=llm,
            embedding=embedding,
            tokenizer=tokenizer_dir,
            num_threads=4,
            language="auto",
            itn=False,
        )
        chunks = _find_energy_valley_chunks(all_samples, sample_rate, min_dur=8.0, max_dur=18.0)
        for start_sample, end_sample in chunks:
            chunk = all_samples[start_sample:end_sample]
            chunk_start = start_sample / float(sample_rate)
            chunk_dur = len(chunk) / float(sample_rate)
            stream = recognizer.create_stream()
            stream.accept_waveform(sample_rate, chunk.tolist())
            recognizer.decode_stream(stream)
            result = stream.result
            has_ts = len(result.timestamps) > 0
            num_tokens = len(result.tokens)
            for i, token in enumerate(result.tokens):
                stripped = token.strip()
                if stripped.startswith("<|") and stripped.endswith("|>"):
                    continue
                if has_ts and i < len(result.timestamps):
                    ts = float(result.timestamps[i]) + chunk_start
                elif has_ts:
                    ts = float(result.timestamps[-1]) + chunk_start
                else:
                    ts = chunk_start + (i / max(1, num_tokens)) * chunk_dur
                if token:
                    all_tokens.append((ts, token))

    else:
        # SenseVoice fallback
        model_path = os.path.join(model_dir, "model.int8.onnx")
        tokens_path = os.path.join(model_dir, "tokens.txt")
        if not os.path.exists(model_path):
            raise RuntimeError(f"SenseVoice model not found at {model_path}")

        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=model_path,
            tokens=tokens_path,
            num_threads=4,
            use_itn=False,
        )
        chunks = _find_energy_valley_chunks(all_samples, sample_rate, min_dur=18.0, max_dur=28.0)
        for start_sample, end_sample in chunks:
            chunk = all_samples[start_sample:end_sample]
            chunk_start = start_sample / float(sample_rate)
            chunk_dur = len(chunk) / float(sample_rate)
            stream = recognizer.create_stream()
            stream.accept_waveform(sample_rate, chunk.tolist())
            recognizer.decode_stream(stream)
            result = stream.result
            has_ts = len(result.timestamps) > 0
            num_tokens = len(result.tokens)
            for i, token in enumerate(result.tokens):
                stripped = token.strip()
                if stripped.startswith("<|") and stripped.endswith("|>"):
                    continue
                if has_ts and i < len(result.timestamps):
                    ts = float(result.timestamps[i]) + chunk_start
                elif has_ts:
                    ts = float(result.timestamps[-1]) + chunk_start
                else:
                    ts = chunk_start + (i / max(1, num_tokens)) * chunk_dur
                if token:
                    all_tokens.append((ts, token))

    built_sentences = _build_sentences_from_tokens(all_tokens, has_punctuation=has_punctuation)
    segments = [
        {
            "start": s["start"],
            "end": s["end"],
            "text": s["text"],
            "tokens": [],
        }
        for s in built_sentences
    ]

    return {
        "segments": segments,
        "all_tokens": all_tokens,
        "para_tokens": para_tokens,
        "has_punctuation": has_punctuation,
    }


def _best_scene_idx_for_span(start_t: float, end_t: float, sorted_scenes: list) -> int:
    """Assign a text span to the scene with greatest temporal overlap (midpoint fallback)."""
    best_idx = 0
    best_overlap = -1.0
    mid = (start_t + end_t) / 2.0
    best_dist = float("inf")

    for idx, scene in enumerate(sorted_scenes):
        sc_start = float(scene["start"])
        sc_end = float(scene["end"])
        overlap = max(0.0, min(end_t, sc_end) - max(start_t, sc_start))
        if overlap > best_overlap:
            best_overlap = overlap
            best_idx = idx
        elif overlap == 0.0 and best_overlap <= 0.0:
            sc_mid = (sc_start + sc_end) / 2.0
            dist = abs(mid - sc_mid)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
    return best_idx


def _split_sentence_across_scenes(sent: dict, sorted_scenes: list) -> list:
    """
    If a single sentence contains comma-separated clauses AND those clauses genuinely
    belong to different visual scenes, split at the comma boundary between scenes
    so each scene gets what was actually spoken during that shot.
    If everything happens in the same scene, keep the sentence completely intact.
    """
    tokens = sent.get("tokens") or []
    if not tokens:
        return [sent]

    # Partition into raw comma-clauses (never split at `、`)
    raw_clauses = []
    cur = []
    for idx_t, (ts, tok) in enumerate(tokens):
        cur.append((ts, tok))
        last_ch = _token_trailing_punc(tok)
        is_dec = False
        if last_ch == ".":
            prev_s = tokens[idx_t - 1][1].strip() if idx_t > 0 else ""
            next_s = tokens[idx_t + 1][1].strip() if idx_t + 1 < len(tokens) else ""
            s_cur = tok.strip().rstrip(_TRAILING_WRAPPERS)
            is_dec = (
                (len(s_cur) >= 2 and s_cur[-2].isdigit())
                or prev_s[-1:].isdigit()
                or next_s[:1].isdigit()
            )
        if last_ch in _CLAUSE_PUNC or (last_ch in _TERMINAL_PUNC and not is_dec):
            raw_clauses.append(cur)
            cur = []
    if cur:
        raw_clauses.append(cur)

    # Also split any comma-less clause at a clear acoustic pause (>= 0.45s) that aligns with a scene boundary
    pause_split_clauses = []
    for cl in raw_clauses:
        if len(cl) >= 2:
            sc_start_idx = _best_scene_idx_for_span(cl[0][0], cl[0][0] + 0.15, sorted_scenes)
            sc_end_idx = _best_scene_idx_for_span(cl[-1][0], cl[-1][0] + 0.15, sorted_scenes)
            if sc_start_idx != sc_end_idx:
                boundary_t = float(sorted_scenes[sc_start_idx]["end"])
                best_k = None
                best_score = -1.0
                for k in range(len(cl) - 1):
                    g = _token_pause_gap(cl[k][0], cl[k][1], cl[k + 1][0])
                    mid_t = cl[k + 1][0] - g / 2.0
                    # Token k must start on/before the scene boundary so post-cut tokens aren't pulled backward
                    if g >= 0.45 and cl[k][0] <= boundary_t + 0.02 and abs(mid_t - boundary_t) <= 0.8:
                        l_cnt = _spoken_char_count(_tokens_to_text(cl[: k + 1]))
                        r_cnt = _spoken_char_count(_tokens_to_text(cl[k + 1 :]))
                        if l_cnt >= 4 and r_cnt >= 3 and g > best_score:
                            best_score = g
                            best_k = k
                if best_k is not None:
                    pause_split_clauses.append(cl[: best_k + 1])
                    pause_split_clauses.append(cl[best_k + 1 :])
                    continue
        pause_split_clauses.append(cl)
    raw_clauses = pause_split_clauses

    if len(raw_clauses) <= 1:
        return [sent]

    # Merge any short clause (< 3 spoken chars) with its neighbor so tiny fragments don't split out
    clauses = []
    for cl in raw_clauses:
        txt = _tokens_to_text(cl)
        if clauses and _spoken_char_count(txt) < 3:
            clauses[-1].extend(cl)
        else:
            clauses.append(list(cl))
    if len(clauses) >= 2 and _spoken_char_count(_tokens_to_text(clauses[0])) < 3:
        clauses[1] = clauses[0] + clauses[1]
        clauses.pop(0)

    if len(clauses) <= 1:
        return [sent]

    # Group consecutive clauses that map to the SAME visual scene
    grouped = []
    for cl in clauses:
        cl_start = cl[0][0]
        cl_end = cl[-1][0] + 0.15
        sc_idx = _best_scene_idx_for_span(cl_start, cl_end, sorted_scenes)
        if grouped and grouped[-1]["scene_idx"] == sc_idx:
            grouped[-1]["tokens"].extend(cl)
            grouped[-1]["end"] = max(grouped[-1]["end"], cl_end)
        else:
            grouped.append({
                "scene_idx": sc_idx,
                "start": cl_start,
                "end": cl_end,
                "tokens": list(cl),
            })

    out = []
    for g in grouped:
        txt = _tokens_to_text(g["tokens"])
        if txt:
            out.append({
                "start": g["start"],
                "end": g["end"],
                "text": txt,
                "scene_idx": g["scene_idx"],
            })
    return out if out else [sent]


def align_text_to_scenes(asr_result, scenes: list):
    """
    Aligns transcribed text to video scenes using natural sentence boundaries
    and scene-aware comma splitting when one sentence spans across two visual shots.
    """
    if not scenes:
        return

    if isinstance(asr_result, dict):
        all_tokens = asr_result.get("all_tokens", [])
        para_tokens = asr_result.get("para_tokens", [])
        segments = asr_result.get("segments", [])
        has_punc = asr_result.get("has_punctuation")
        if has_punc is None:
            has_punc = any((tok.strip()[-1:] in _TERMINAL_PUNC or tok.strip()[-1:] in _CLAUSE_PUNC) for _, tok in all_tokens)
    else:
        all_tokens = []
        para_tokens = []
        segments = asr_result
        has_punc = True

    sorted_scenes = sorted(scenes, key=lambda s: s["start"])
    scene_texts = [[] for _ in sorted_scenes]

    if all_tokens:
        base_sentences = _build_sentences_from_tokens(all_tokens, has_punctuation=has_punc)
        for sent in base_sentences:
            pieces = _split_sentence_across_scenes(sent, sorted_scenes)
            for piece in pieces:
                sc_idx = piece.get("scene_idx")
                if sc_idx is None:
                    sc_idx = _best_scene_idx_for_span(piece["start"], piece["end"], sorted_scenes)
                if piece["text"]:
                    scene_texts[sc_idx].append(piece["text"])
    else:
        for seg in segments:
            txt = clean_asr_text(seg.get("text", ""))
            if not txt:
                continue
            sc_idx = _best_scene_idx_for_span(seg["start"], seg["end"], sorted_scenes)
            scene_texts[sc_idx].append(txt)

    new_scenes = []
    for idx, scene in enumerate(sorted_scenes):
        parts = scene_texts[idx]
        if not parts:
            scene["text"] = ""
        else:
            joined = parts[0]
            for nxt in parts[1:]:
                nxt_s = nxt.strip()
                m_part = re.fullmatch(r"([了啊呀呢吧哦嘛啦哒的]{1,2})([。！？!?]?)", nxt_s)
                if m_part and joined and joined[-1:] in _TERMINAL_PUNC:
                    end_punc = m_part.group(2) or joined[-1:]
                    joined = joined[:-1] + m_part.group(1) + end_punc
                    continue
                sep = "" if (joined and joined[-1:] not in (_TERMINAL_PUNC | _CLAUSE_PUNC)) else "\n"
                joined += sep + nxt
            scene["text"] = joined
        if para_tokens:
            sc_start = float(scene.get("start", 0.0))
            sc_end = float(scene.get("end", sc_start))
            p_slice = [t for t in para_tokens if (sc_start - 0.60) <= t[0] <= (sc_end + 0.60)]
            scene["para_text"] = _para_tokens_to_text(p_slice)
        new_scenes.append(scene)

    # Populate exact word-level golden 3s hook ratio & preview for scenes overlapping [0, 3.0s]
    tok_source = all_tokens or para_tokens
    if tok_source:
        for scene in new_scenes:
            sc_start = float(scene.get("start", 0.0))
            sc_end = float(scene.get("end", sc_start))
            if sc_start >= 3.0:
                continue
            if sc_end <= 3.1:
                scene["hook_3s_ratio"] = 1.0
                scene["hook_3s_text"] = (scene.get("text") or "").strip()
                continue
            in_scene_toks = [
                (ts, str(tok or "").strip())
                for ts, tok in tok_source
                if (sc_start - 0.15) <= float(ts) <= (sc_end + 0.15) and str(tok or "").strip()
            ]
            pre_3s_toks = [tok for ts, tok in in_scene_toks if float(ts) <= 3.05]
            all_chars = sum(len(re.sub(r"\s+", "", tok)) for _, tok in in_scene_toks)
            pre_chars = sum(len(re.sub(r"\s+", "", tok)) for tok in pre_3s_toks)
            if all_chars > 0 and pre_chars > 0:
                ratio = max(0.05, min(1.0, pre_chars / float(all_chars)))
                scene["hook_3s_ratio"] = round(ratio, 3)
                scene["hook_3s_text"] = slice_text_by_ratio(scene.get("text") or "", ratio)
            elif all_chars > 0 and pre_chars == 0:
                # Word timestamps exist and ALL words occur after 3.05s -> genuinely zero speech in first 3s
                scene["hook_3s_ratio"] = 0.0
                scene["hook_3s_text"] = ""
            elif sc_end > sc_start:
                ratio = max(0.05, min(1.0, (3.0 - sc_start) / max(0.1, sc_end - sc_start)))
                scene["hook_3s_ratio"] = round(ratio, 3)
                scene["hook_3s_text"] = slice_text_by_ratio(scene.get("text") or "", ratio)

    scenes.clear()
    scenes.extend(new_scenes)


def slice_text_by_ratio(text: str, ratio: float) -> str:
    """
    Slice Chinese/mixed spoken text at `ratio` in [0, 1], snapping cleanly to the nearest
    punctuation boundary when within +/- 4 characters so the golden-3s hook reads naturally.
    """
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean or float(ratio) <= 0.0:
        return ""
    if ratio >= 0.96:
        return clean
    target = max(1, int(round(len(clean) * max(0.05, min(1.0, float(ratio))))))
    if target >= len(clean):
        return clean
    punc_chars = set("，,。！？!?；;、\n ")
    best_pos = None
    best_dist = 999
    lo = max(1, target - 4)
    hi = min(len(clean) - 1, target + 5)
    for pos in range(lo, hi + 1):
        if clean[pos] in punc_chars:
            d = abs(pos - target)
            if d < best_dist:
                best_dist = d
                best_pos = pos
    cut_idx = (best_pos + 1) if best_pos is not None else target
    sliced = clean[:cut_idx].rstrip("，,、;； ")
    return sliced or clean[:target]


def extract_precise_hook_3s_text(scenes: list, cutoff_sec: float = 3.0) -> str:
    """
    Extract exact spoken hook text strictly within `[0, cutoff_sec]`:
    - Uses exact ASR word-level `hook_3s_text` / `hook_3s_ratio` when available.
    - Falls back to time-proportional clause-snapped slicing on scenes crossing `cutoff_sec`
      (so an 8-second opening shot never dumps its entire 8-second monologue as a 3s hook).
    """
    parts: List[str] = []
    for sc in scenes or []:
        st = float(sc.get("start") or 0.0)
        et = float(sc.get("end") or (st + float(sc.get("duration") or 0.0)))
        if st >= cutoff_sec:
            continue
        raw_txt = str(sc.get("golden_quote") or sc.get("text") or "").strip()
        if not raw_txt:
            continue
        if et <= cutoff_sec + 0.15:
            parts.append(raw_txt)
        else:
            saved_hook = str(sc.get("hook_3s_text") or "").strip()
            saved_ratio = sc.get("hook_3s_ratio")
            if saved_hook and saved_hook in raw_txt:
                parts.append(saved_hook)
            elif saved_ratio is not None:
                try:
                    parts.append(slice_text_by_ratio(raw_txt, float(saved_ratio)))
                except Exception:
                    parts.append(slice_text_by_ratio(raw_txt, (cutoff_sec - st) / max(0.2, et - st)))
            else:
                ratio = (cutoff_sec - st) / max(0.2, et - st)
                parts.append(slice_text_by_ratio(raw_txt, ratio))
    return " ".join(p for p in parts if p).strip()


def get_model_path(model_type="sensevoice"):
    """
    Returns the absolute path to the directory containing the sherpa-onnx model files.
    """
    import sys

    if model_type == "funasr_nano":
        model_dir = "models/sherpa-onnx-funasr-nano-int8-2025-12-30"
    elif model_type == "paraformer":
        model_dir = "models/sherpa-onnx-paraformer-zh-2023-09-14"
    else:
        model_dir = "models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"

    possible_paths = []

    # 0. Explicit app root (when running under hot-update overlay)
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        possible_paths.append(os.path.join(env_root, model_dir))

    # 1. Dev environment (using absolute path relative to this script)
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    possible_paths.append(os.path.join(project_root, model_dir))

    # 2. PyInstaller packaged environments
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            possible_paths.append(os.path.join(sys._MEIPASS, model_dir))

        base_dir = os.path.dirname(sys.executable)
        possible_paths.append(os.path.join(base_dir, model_dir))
        possible_paths.append(os.path.join(base_dir, "_internal", model_dir))

        if sys.platform == "darwin":
            app_contents = os.path.dirname(base_dir)
            possible_paths.append(os.path.join(app_contents, "Resources", model_dir))

    # 3. Fallback to CWD
    possible_paths.append(os.path.join(os.getcwd(), model_dir))

    for p in possible_paths:
        if os.path.exists(p):
            return p

    raise FileNotFoundError(f"ASR model not found. Searched: {possible_paths}")

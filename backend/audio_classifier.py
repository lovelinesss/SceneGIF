"""
Local Audio Event Classifier (Google YAMNet ONNX, ~15 MB, pure onnxruntime).

Distinguishes pure Singing / BGM Music videos from Spoken Voiceover (口播)
videos in ~0.15s on CPU using the 521-class AudioSet ontology (Speech, Singing,
Music, Vocal music, Instrumental, etc.), enabling:
1. Skipping garbled lyric-ASR output on pure singing/BGM videos.
2. Fast-tracking OCR on music-only / subtitle-free videos.
"""

from __future__ import annotations

import csv
import logging
import os
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import numpy as np
except Exception:
    np = None  # type: ignore

try:
    import onnxruntime as ort
except Exception:
    ort = None  # type: ignore

logger = logging.getLogger(__name__)

# AudioSet class display names belonging to Speech vs Music/Singing
_SPEECH_NAMES = {
    "Speech",
    "Male speech, man speaking",
    "Female speech, woman speaking",
    "Child speech, kid speaking",
    "Conversation",
    "Narration, monologue",
    "Babbling",
}
_SINGING_NAMES = {
    "Singing",
    "Choir",
    "Yodeling",
    "Chant",
    "Mantra",
    "Male singing",
    "Female singing",
    "Child singing",
    "Synthetic singing",
    "Rapping",
    "Humming",
    "Vocal music",
    "A capella",
}
_MUSIC_NAMES = {
    "Music",
    "Pop music",
    "Hip hop music",
    "Rock music",
    "Electronic music",
    "Background music",
    "Theme music",
    "Jingle (music)",
    "Soundtrack music",
    "Lullaby",
    "Video game music",
    "Musical instrument",
    "Piano",
    "Guitar",
    "Drum",
    "Synthesizer",
} | _SINGING_NAMES


def find_yamnet_model_dir() -> Optional[Path]:
    """Locate bundled `models/audio_cls` directory across dev and frozen builds."""
    candidates: List[Path] = []
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        candidates.append(Path(env_root) / "models" / "audio_cls")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "models" / "audio_cls")
        candidates.append(exe_dir / "_internal" / "models" / "audio_cls")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "models" / "audio_cls")
    candidates.append(Path(__file__).resolve().parent.parent / "models" / "audio_cls")

    for d in candidates:
        if (d / "yamnet.onnx").is_file() and (d / "yamnet_class_map.csv").is_file():
            return d
    return None


def is_audio_classifier_available() -> bool:
    return find_yamnet_model_dir() is not None and ort is not None and np is not None


class _YamnetEngine:
    def __init__(self, model_dir: Path):
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(2, os.cpu_count() or 2))
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 3
        self.sess = ort.InferenceSession(
            str(model_dir / "yamnet.onnx"),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.sess.get_inputs()[0].name
        self.class_names: List[str] = []
        with open(model_dir / "yamnet_class_map.csv", "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                self.class_names.append((row.get("display_name") or "").strip())

        self.speech_idxs = [i for i, n in enumerate(self.class_names) if n in _SPEECH_NAMES]
        self.singing_idxs = [i for i, n in enumerate(self.class_names) if n in _SINGING_NAMES]
        self.music_idxs = [i for i, n in enumerate(self.class_names) if n in _MUSIC_NAMES]
        self._lock = threading.Lock()

    def classify_waveform(self, waveform_16k: np.ndarray) -> Dict[str, Any]:
        """Run YAMNet across the full video (or evenly sampled slices for >180s) in [-1.0, 1.0]."""
        if waveform_16k.size < 4000:
            return {
                "ok": False,
                "is_music_only": False,
                "audio_type": "unknown",
                "speech_score": 0.0,
                "music_score": 0.0,
                "singing_score": 0.0,
                "speech_frame_ratio": 0.0,
                "music_frame_ratio": 0.0,
                "top_events": [],
            }
        # Cover the ENTIRE video so long BGM intros followed by mid/late voiceover are never missed.
        # For videos <= 180s, run full waveform directly (~0.15-0.45s on CPU).
        # For videos > 180s, evenly sample 12 x 10s slices (120s total) spanning start to end.
        sr = 16000
        if waveform_16k.size <= sr * 180:
            wav = waveform_16k.astype(np.float32, copy=False)
        else:
            n_slices = 12
            slice_len = sr * 10
            max_start = max(0, waveform_16k.size - slice_len)
            starts = np.linspace(0, max_start, n_slices, dtype=int)
            wav = np.concatenate([waveform_16k[s : s + slice_len] for s in starts]).astype(np.float32, copy=False)

        with self._lock:
            scores = self.sess.run(None, {self.input_name: wav})[0]  # [N_frames, 521]

        if scores.ndim != 2 or scores.shape[0] == 0:
            return {"ok": False, "is_music_only": False, "audio_type": "unknown"}

        # Frame-level max probabilities per group (each YAMNet frame = 0.48s hop)
        speech_per_frame = np.max(scores[:, self.speech_idxs], axis=1) if self.speech_idxs else np.zeros(scores.shape[0])
        singing_per_frame = np.max(scores[:, self.singing_idxs], axis=1) if self.singing_idxs else np.zeros(scores.shape[0])
        music_per_frame = np.max(scores[:, self.music_idxs], axis=1) if self.music_idxs else np.zeros(scores.shape[0])

        speech_score = float(np.mean(speech_per_frame))
        singing_score = float(np.mean(singing_per_frame))
        music_score = float(np.mean(music_per_frame))

        # Fraction & absolute count of 0.48s frames with real spoken speech
        speech_frame_mask = (speech_per_frame >= 0.30) & (speech_per_frame >= music_per_frame * 0.65)
        speech_frame_ratio = float(np.mean(speech_frame_mask))
        speech_frames_count = int(np.sum(speech_frame_mask))
        music_frame_ratio = float(np.mean((music_per_frame >= 0.45) & (music_per_frame > speech_per_frame)))

        # Sliding ~10s window (20 frames) peak speech ratio: catches videos with long BGM intros + mid/late voiceover
        win = min(20, len(speech_frame_mask))
        if win >= 4 and len(speech_frame_mask) >= win:
            csum = np.cumsum(np.insert(speech_frame_mask.astype(np.int32), 0, 0))
            win_ratios = (csum[win:] - csum[:-win]) / float(win)
            max_window_speech_ratio = float(np.max(win_ratios))
        else:
            max_window_speech_ratio = speech_frame_ratio

        mean_all = np.mean(scores, axis=0)
        top_idx = np.argsort(-mean_all)[:5]
        top_events = [(self.class_names[i], round(float(mean_all[i]), 3)) for i in top_idx if i < len(self.class_names)]

        # Strict conservative decision rule: ONLY mark `is_music_only=True` when music/singing
        # clearly dominates across the ENTIRE video and there is NO sustained spoken segment anywhere
        # (never false-positive on talking-head ads with loud BGM or vlogs with long BGM intros!).
        has_sustained_speech = (speech_frames_count >= 5) or (max_window_speech_ratio >= 0.20)
        is_music_only = bool(
            (not has_sustained_speech)
            and (
                (music_score >= 0.55 and speech_score < 0.12 and speech_frame_ratio < 0.08)
                or (singing_score >= 0.25 and music_score >= 0.60 and speech_score < 0.18 and speech_frame_ratio < 0.10)
            )
        )
        audio_type = "music" if is_music_only else ("speech_with_bgm" if music_score >= 0.35 else "speech")

        return {
            "ok": True,
            "is_music_only": is_music_only,
            "audio_type": audio_type,
            "speech_score": round(speech_score, 3),
            "music_score": round(music_score, 3),
            "singing_score": round(singing_score, 3),
            "speech_frame_ratio": round(speech_frame_ratio, 3),
            "speech_frames_count": speech_frames_count,
            "max_window_speech_ratio": round(max_window_speech_ratio, 3),
            "music_frame_ratio": round(music_frame_ratio, 3),
            "top_events": top_events,
        }


_ENGINE: Optional[_YamnetEngine] = None
_ENGINE_LOCK = threading.Lock()
_ENGINE_FAILED = False


def _get_engine() -> Optional[_YamnetEngine]:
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
        d = find_yamnet_model_dir()
        if d is None or ort is None or np is None:
            _ENGINE_FAILED = True
            return None
        try:
            _ENGINE = _YamnetEngine(d)
            logger.info(f"Loaded YAMNet audio event classifier from {d}")
        except Exception as e:
            logger.warning(f"Failed to load YAMNet audio classifier: {e}")
            _ENGINE_FAILED = True
            _ENGINE = None
        return _ENGINE


def classify_audio_wav(wav_path: str) -> Dict[str, Any]:
    """Classify a 16kHz mono PCM WAV file into speech vs singing/BGM."""
    eng = _get_engine()
    if eng is None or not wav_path or not os.path.exists(wav_path):
        return {"ok": False, "is_music_only": False, "audio_type": "unknown"}
    try:
        with wave.open(wav_path, "rb") as wf:
            n_ch = wf.getnchannels()
            raw = wf.readframes(wf.getnframes())
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if n_ch > 1:
            samples = samples.reshape(-1, n_ch).mean(axis=1)
        return eng.classify_waveform(samples)
    except Exception as e:
        logger.warning(f"YAMNet WAV classification failed: {e}")
        return {"ok": False, "is_music_only": False, "audio_type": "unknown"}


def classify_video_audio(video_path: str) -> Dict[str, Any]:
    """Extract 16kHz mono audio via FFmpeg and classify across the full video with YAMNet."""
    eng = _get_engine()
    if eng is None or not video_path or not os.path.exists(video_path):
        return {"ok": False, "is_music_only": False, "audio_type": "unknown"}
    from .utils import get_ffmpeg_path, get_subprocess_kwargs

    tmp_wav = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_wav = tf.name
        cmd = [
            get_ffmpeg_path(), "-y",
            "-i", video_path,
            "-vn", "-ac", "1", "-ar", "16000", "-f", "wav",
            tmp_wav,
        ]
        subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=True,
            **get_subprocess_kwargs(),
        )
        return classify_audio_wav(tmp_wav)
    except Exception as e:
        logger.debug(f"YAMNet video audio classification skipped: {e}")
        return {"ok": False, "is_music_only": False, "audio_type": "unknown"}
    finally:
        if tmp_wav and os.path.exists(tmp_wav):
            try:
                os.remove(tmp_wav)
            except Exception:
                pass

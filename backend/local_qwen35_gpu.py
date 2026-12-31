"""
Local GPU-accelerated Qwen3.5-0.8B inference engine powered by portable `llama-server`
(Apple Metal GPU on macOS arm64, Vulkan GPU on Windows x64).

Design goals:
- On-demand startup (~1.5s warm boot), zero RAM/VRAM footprint when idle (auto-unloads after 180s).
- Zero black console window on Windows (`get_subprocess_kwargs`).
- Pipe-deadlock-safe logging (writes server stderr to a small temp file, never unread PIPE).
- Transparent fallback: if binary/GGUF is absent or GPU init fails on a host machine, callers
  seamlessly fall back to `backend/local_qwen35.py` (ONNX Runtime CPU).
"""

import atexit
import base64
import io
import json
import logging
import math
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore

from .utils import get_subprocess_kwargs

logger = logging.getLogger(__name__)

_IDLE_UNLOAD_SECONDS = 180.0
_STARTUP_TIMEOUT_SECONDS = 35.0


def _candidate_roots() -> List[Path]:
    roots: List[Path] = []
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        roots.append(Path(env_root))
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.append(exe_dir)
        roots.append(exe_dir / "_internal")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass))
    roots.append(Path(__file__).resolve().parent.parent)
    # Deduplicate preserving order
    seen = set()
    uniq: List[Path] = []
    for r in roots:
        try:
            k = str(r.resolve())
        except Exception:
            k = str(r)
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    return uniq


def get_llama_server_bin() -> Optional[Path]:
    """Locate bundled portable `llama-server` executable across dev and frozen builds."""
    exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    for root in _candidate_roots():
        for rel in (Path("bin") / "llama" / exe_name, Path("bin") / exe_name):
            cand = root / rel
            if cand.is_file():
                return cand
    return None


def get_qwen35_gguf_paths() -> Tuple[Optional[Path], Optional[Path]]:
    """
    Locate bundled `(model_gguf, mmproj_gguf)` for the portable GPU visual/referee engine.
    Prefers `models/visionpsy2-850m-gguf` (faster, smaller, open-vocabulary dynamic tagging),
    and seamlessly falls back to `models/qwen3.5-0.8b-gguf` if not installed yet.
    """
    for root in _candidate_roots():
        # 1. Preferred: VisionPsy2-850M GGUF (550MB, Apple Metal / Windows Vulkan)
        vdir = root / "models" / "visionpsy2-850m-gguf"
        if vdir.is_dir():
            v_model: Optional[Path] = None
            v_mmproj: Optional[Path] = None
            for name in (
                "VisionPsy2-850M-q4_k_m-imat.gguf",
                "VisionPsy2-850M-q5_k_m-imat.gguf",
                "VisionPsy2-850M-q4_0.gguf",
                "VisionPsy2-850M-q8_0.gguf",
            ):
                p = vdir / name
                if p.is_file():
                    v_model = p
                    break
            if v_model is None:
                for p in sorted(vdir.glob("*.gguf")):
                    if not p.name.lower().startswith("mmproj"):
                        v_model = p
                        break
            for name in ("mmproj-VisionPsy2-850M-q8.gguf", "mmproj-F16.gguf", "mmproj-BF16.gguf"):
                p = vdir / name
                if p.is_file():
                    v_mmproj = p
                    break
            if v_mmproj is None:
                for p in sorted(vdir.glob("mmproj*.gguf")):
                    v_mmproj = p
                    break
            if v_model is not None and v_mmproj is not None:
                return v_model, v_mmproj

        # 2. Compatible fallback: Qwen3.5-0.8B GGUF
        mdir = root / "models" / "qwen3.5-0.8b-gguf"
        if not mdir.is_dir():
            continue
        model_path: Optional[Path] = None
        mmproj_path: Optional[Path] = None

        # Prefer Q4_K_M main model & F16/BF16 multimodal projector
        for name in ("Qwen3.5-0.8B-Q4_K_M.gguf", "Qwen3.5-0.8B-Q4_0.gguf", "Qwen3.5-0.8B-Q8_0.gguf"):
            p = mdir / name
            if p.is_file():
                model_path = p
                break
        if model_path is None:
            for p in sorted(mdir.glob("*.gguf")):
                if not p.name.lower().startswith("mmproj"):
                    model_path = p
                    break

        for name in ("mmproj-F16.gguf", "mmproj-BF16.gguf", "mmproj-F32.gguf"):
            p = mdir / name
            if p.is_file():
                mmproj_path = p
                break
        if mmproj_path is None:
            for p in sorted(mdir.glob("mmproj*.gguf")):
                mmproj_path = p
                break

        if model_path is not None and mmproj_path is not None:
            return model_path, mmproj_path
    return None, None


def is_qwen35_gpu_available() -> bool:
    """Return True if portable `llama-server` + GGUF visual model + mmproj are installed locally."""
    if Image is None:
        return False
    if get_llama_server_bin() is None:
        return False
    m_path, mm_path = get_qwen35_gguf_paths()
    return m_path is not None and mm_path is not None


def get_active_vision_model_label() -> str:
    """Return human-readable display label of the currently active local visual model."""
    if is_qwen35_gpu_available():
        m_path, _ = get_qwen35_gguf_paths()
        if m_path is not None and "visionpsy2" in m_path.name.lower():
            return "VisionPsy2-850M (GPU)"
        return "Qwen3.5-0.8B (GPU)"
    try:
        from backend.local_qwen35 import is_qwen35_available
        if is_qwen35_available():
            return "Qwen3.5-0.8B (CPU)"
    except Exception:
        pass
    return "本地视觉 AI"


def _pick_free_localhost_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pil_to_jpeg_b64(img: "Image.Image", max_side: int = 256, quality: int = 88) -> str:
    rgb = img.convert("RGB")
    w, h = rgb.size
    scale = min(1.0, float(max_side) / float(max(w, h, 1)))
    if scale < 1.0:
        nw = max(28, int(round(w * scale)))
        nh = max(28, int(round(h * scale)))
        rgb = rgb.resize((nw, nh), Image.BICUBIC)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def encode_scene_frames_b64(
    frame_path: Optional[str] = None,
    gif_path: Optional[str] = None,
    num_frames: int = 3,
    max_side: int = 256,
) -> List[str]:
    """
    Sample evenly-spaced RGB frames from `gif_path` (when animated) or fall back to `frame_path`,
    resized to `max_side` and JPEG-base64 encoded for `llama-server` multimodal requests.
    """
    if Image is None:
        return []
    frames: List["Image.Image"] = []
    if gif_path and os.path.exists(gif_path):
        try:
            with Image.open(gif_path) as im:
                n_frames = int(getattr(im, "n_frames", 1) or 1)
                if n_frames >= 2:
                    count = max(2, min(num_frames, n_frames))
                    idxs = [int(round(k * (n_frames - 1) / max(1, count - 1))) for k in range(count)]
                    for f_idx in idxs:
                        im.seek(f_idx)
                        frames.append(im.convert("RGB").copy())
        except Exception as e:
            logger.debug(f"GPU tagger failed to sample GIF frames from {gif_path}: {e}")

    if not frames:
        cand = frame_path if (frame_path and os.path.exists(frame_path)) else gif_path
        if not cand or not os.path.exists(cand):
            return []
        try:
            with Image.open(cand) as im:
                frames = [im.convert("RGB").copy()]
        except Exception as e:
            logger.debug(f"GPU tagger failed to load frame {cand}: {e}")
            return []

    return [_pil_to_jpeg_b64(f, max_side=max_side) for f in frames]


def encode_hybrid_scene_frames_b64(
    frame_path: Optional[str] = None,
    gif_path: Optional[str] = None,
    edge_max_side: int = 256,
    center_max_side: int = 720,
) -> List[str]:
    """
    Hybrid 3-frame encoder ("中帧高清 + 首尾快帧"):
    - Frame 1 (start motion): first frame of `gif_path` resized to `edge_max_side` (256px)
    - Frame 2 (HD object/detail): `frame_path` (already extracted at 720px long-edge) resized to `center_max_side` (720px),
      falling back to the middle frame of `gif_path` when `frame_path` is absent
    - Frame 3 (end motion): last frame of `gif_path` resized to `edge_max_side` (256px)
    Zero extra ffmpeg calls; keeps visual tokens ~460 (~300ms/scene on Metal GPU) while achieving near-720P acuity.
    """
    if Image is None:
        return []

    first_im: Optional["Image.Image"] = None
    mid_gif_im: Optional["Image.Image"] = None
    last_im: Optional["Image.Image"] = None

    if gif_path and os.path.exists(gif_path):
        try:
            with Image.open(gif_path) as im:
                n_frames = int(getattr(im, "n_frames", 1) or 1)
                if n_frames >= 2:
                    first_idx = 1 if n_frames >= 4 else 0
                    last_idx = (n_frames - 2) if n_frames >= 4 else (n_frames - 1)
                    im.seek(first_idx)
                    first_im = im.convert("RGB").copy()
                    im.seek(n_frames // 2)
                    mid_gif_im = im.convert("RGB").copy()
                    im.seek(last_idx)
                    last_im = im.convert("RGB").copy()
                else:
                    mid_gif_im = im.convert("RGB").copy()
        except Exception as e:
            logger.debug(f"Hybrid encoder failed reading GIF {gif_path}: {e}")

    center_im: Optional["Image.Image"] = None
    if frame_path and os.path.exists(frame_path):
        try:
            with Image.open(frame_path) as im:
                center_im = im.convert("RGB").copy()
        except Exception as e:
            logger.debug(f"Hybrid encoder failed reading frame {frame_path}: {e}")

    if center_im is None:
        center_im = mid_gif_im

    if first_im is not None and center_im is not None and last_im is not None:
        return [
            _pil_to_jpeg_b64(first_im, max_side=edge_max_side, quality=86),
            _pil_to_jpeg_b64(center_im, max_side=center_max_side, quality=90),
            _pil_to_jpeg_b64(last_im, max_side=edge_max_side, quality=86),
        ]
    if center_im is not None:
        return [_pil_to_jpeg_b64(center_im, max_side=center_max_side, quality=90)]
    return []


class _GpuTokenizerProxy:
    """Minimal tokenizer proxy matching `local_qwen35.py` `.encode()` / `.decode()` API."""

    def __init__(self, engine: "LocalQwen35GpuEngine"):
        self._engine = engine

    def encode(self, text: str) -> List[int]:
        return self._engine.tokenize(text)

    def decode(self, ids: List[int]) -> str:
        return self._engine.detokenize(ids)


class LocalQwen35GpuEngine:
    """Thread-safe on-demand `llama-server` GPU engine with automatic idle unload."""

    def __init__(self, server_bin: Path, model_path: Path, mmproj_path: Path):
        self.server_bin = server_bin
        self.model_path = model_path
        self.mmproj_path = mmproj_path
        self.tokenizer = _GpuTokenizerProxy(self)
        self._proc: Optional[subprocess.Popen] = None
        self._port: int = 0
        self._base_url: str = ""
        self._media_marker: str = "<__media__>"
        self._backend_label: str = "Apple Metal GPU" if sys.platform == "darwin" else "Vulkan GPU"
        self._log_file_path: Optional[Path] = None
        self._log_fh = None
        self._lock = threading.RLock()
        self._last_used_ts: float = 0.0
        self._in_flight: int = 0
        self._failed_permanently: bool = False
        self._last_error: str = ""
        self._watchdog_started: bool = False

    @property
    def backend_label(self) -> str:
        return self._backend_label

    @property
    def is_visionpsy2(self) -> bool:
        return "visionpsy2" in self.model_path.name.lower() or "visionpsy2" in self.model_path.parent.name.lower()

    @property
    def model_display_name(self) -> str:
        return "VisionPsy2-850M" if self.is_visionpsy2 else "Qwen3.5-0.8B"

    @property
    def last_error(self) -> str:
        return self._last_error

    def has_vision(self) -> bool:
        return self.mmproj_path.is_file() and Image is not None

    def _is_proc_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _start_watchdog_once(self):
        if self._watchdog_started:
            return
        self._watchdog_started = True

        def _loop():
            while True:
                time.sleep(20.0)
                with self._lock:
                    if (
                        self._is_proc_alive()
                        and self._in_flight == 0
                        and self._last_used_ts > 0
                        and (time.monotonic() - self._last_used_ts) >= _IDLE_UNLOAD_SECONDS
                    ):
                        logger.info(
                            f"Qwen3.5 GPU server idle for {int(_IDLE_UNLOAD_SECONDS)}s; unloading to free memory."
                        )
                        self._stop_locked()

        t = threading.Thread(target=_loop, name="qwen35-gpu-watchdog", daemon=True)
        t.start()

    def _detect_backend_from_log(self):
        if not self._log_file_path or not self._log_file_path.is_file():
            return
        try:
            txt = self._log_file_path.read_text(encoding="utf-8", errors="ignore").lower()
            if "metal" in txt and ("offload" in txt or "mtl" in txt or "apple" in txt):
                self._backend_label = "Apple Metal GPU"
            elif "vulkan" in txt and ("offload" in txt or "device" in txt):
                self._backend_label = "Vulkan GPU"
            elif "cuda" in txt and "offload" in txt:
                self._backend_label = "CUDA GPU"
        except Exception:
            pass

    def _read_tail_log(self, max_chars: int = 600) -> str:
        if not self._log_file_path or not self._log_file_path.is_file():
            return ""
        try:
            txt = self._log_file_path.read_text(encoding="utf-8", errors="ignore")
            return txt[-max_chars:].strip()
        except Exception:
            return ""

    def _stop_locked(self):
        proc = self._proc
        self._proc = None
        self._port = 0
        self._base_url = ""
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=4)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None
        if self._log_file_path is not None:
            try:
                self._log_file_path.unlink(missing_ok=True)
            except Exception:
                pass
            self._log_file_path = None

    def shutdown(self):
        with self._lock:
            self._stop_locked()

    def ensure_started(self) -> bool:
        with self._lock:
            if self._failed_permanently:
                return False
            if self._is_proc_alive() and self._base_url:
                self._last_used_ts = time.monotonic()
                return True

            self._stop_locked()
            port = _pick_free_localhost_port()
            log_path = Path(tempfile.gettempdir()) / f"scenegif_llama_gpu_{os.getpid()}_{port}.log"
            try:
                log_fh = open(log_path, "wb")
            except Exception:
                log_fh = None
                log_path = None

            cmd = [
                str(self.server_bin),
                "-m", str(self.model_path),
                "--mmproj", str(self.mmproj_path),
                "-ngl", "99",
                "-c", "4096",
                "-fa", "on",
                "-np", "1",
                "-t", "2",
                "--host", "127.0.0.1",
                "--port", str(port),
                "--no-webui",
            ]
            t0 = time.perf_counter()
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.server_bin.parent),
                    stdout=log_fh if log_fh is not None else subprocess.DEVNULL,
                    stderr=subprocess.STDOUT if log_fh is not None else subprocess.DEVNULL,
                    **get_subprocess_kwargs(),
                )
            except Exception as e:
                if log_fh is not None:
                    try:
                        log_fh.close()
                    except Exception:
                        pass
                self._last_error = f"无法启动 llama-server: {e}"
                self._failed_permanently = True
                logger.warning(self._last_error)
                return False

            self._proc = proc
            self._port = port
            self._base_url = f"http://127.0.0.1:{port}"
            self._log_file_path = log_path
            self._log_fh = log_fh

            deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(f"{self._base_url}/health", timeout=1.0) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.12)

            if not ready:
                tail = self._read_tail_log()
                self._last_error = f"llama-server 启动失败 (exit={proc.poll()}): {tail[:240]}"
                logger.warning(self._last_error)
                self._stop_locked()
                self._failed_permanently = True
                return False

            try:
                with urllib.request.urlopen(f"{self._base_url}/props", timeout=3.0) as r:
                    props = json.loads(r.read().decode("utf-8"))
                    marker = props.get("media_marker")
                    if isinstance(marker, str) and marker:
                        self._media_marker = marker
            except Exception as e:
                logger.debug(f"Could not read llama-server /props media_marker: {e}")

            self._detect_backend_from_log()
            self._last_used_ts = time.monotonic()
            self._start_watchdog_once()
            logger.info(
                f"{self.model_display_name} GPU engine ready ({self._backend_label}) in {time.perf_counter() - t0:.2f}s on port {port}"
            )
            return True

    def _post_completion(self, payload: Dict) -> Dict:
        with self._lock:
            if not self.ensure_started():
                raise RuntimeError(self._last_error or "Qwen3.5 GPU server unavailable")
            self._in_flight += 1
            self._last_used_ts = time.monotonic()
            url = f"{self._base_url}/completion"
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as first_err:
            # One transparent restart retry if the background server crashed mid-session
            with self._lock:
                alive = self._is_proc_alive()
            if not alive:
                logger.warning(f"Qwen3.5 GPU server exited unexpectedly ({first_err}); retrying once...")
                with self._lock:
                    self._failed_permanently = False
                    restarted = self.ensure_started()
                    url2 = f"{self._base_url}/completion"
                if restarted:
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    req = urllib.request.Request(
                        url2,
                        data=body,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=30.0) as resp:
                        return json.loads(resp.read().decode("utf-8"))
            raise
        finally:
            with self._lock:
                self._in_flight = max(0, self._in_flight - 1)
                self._last_used_ts = time.monotonic()

    def classify_image_choices(
        self,
        img_b64s: List[str],
        suffix_prompt: str,
        choices: List[str],
        shared_prefix: str = "忽略画面文字。\n",
        assistant_prefix: str = "答案：",
    ) -> List[Tuple[str, float]]:
        """
        Compute exact next-token probability distribution over `choices` given `img_b64s`
        using `llama-server` Metal/Vulkan GPU + top_logprobs softmax.
        """
        if not img_b64s or not choices:
            return []
        with self._lock:
            if not self.ensure_started():
                raise RuntimeError(self._last_error or "Qwen3.5 GPU server unavailable")
            markers = self._media_marker * len(img_b64s)

        prompt_str = (
            f"<|im_start|>user\n{markers}{shared_prefix}{suffix_prompt}<|im_end|>\n"
            f"<|im_start|>assistant\n<think>\n\n</think>\n{assistant_prefix}"
        )
        res = self._post_completion({
            "prompt": {
                "prompt_string": prompt_str,
                "multimodal_data": img_b64s,
            },
            "n_predict": 1,
            "temperature": 0.0,
            "n_probs": 32,
            "cache_prompt": True,
        })

        probs_arr = res.get("completion_probabilities") or []
        wanted = {c.strip(): c for c in choices if c and c.strip()}
        logprobs: Dict[str, float] = {}
        raw_probs: Dict[str, float] = {}

        if probs_arr and isinstance(probs_arr[0], dict):
            p0 = probs_arr[0]
            entries = p0.get("top_logprobs") or p0.get("top_probs") or p0.get("probs") or []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                tok = str(e.get("token") if "token" in e else e.get("tok_str", "")).strip()
                if tok in wanted:
                    canon = wanted[tok]
                    if "logprob" in e and canon not in logprobs:
                        logprobs[canon] = float(e["logprob"])
                    elif "prob" in e and canon not in raw_probs:
                        raw_probs[canon] = float(e["prob"])

        if logprobs:
            lps = [logprobs.get(c, -30.0) for c in choices]
            m = max(lps)
            exps = [math.exp(v - m) for v in lps]
            denom = sum(exps) or 1.0
            ranked = [(c, ex / denom) for c, ex in zip(choices, exps)]
            ranked.sort(key=lambda x: -x[1])
            return ranked

        if raw_probs:
            vals = [raw_probs.get(c, 0.0) for c in choices]
            denom = sum(vals)
            if denom > 0:
                ranked = [(c, v / denom) for c, v in zip(choices, vals)]
                ranked.sort(key=lambda x: -x[1])
                return ranked

        content = (res.get("content") or "").strip()
        ranked = [(c, 1.0 if content.startswith(c) else 0.0) for c in choices]
        ranked.sort(key=lambda x: -x[1])
        return ranked

    def generate_vision(
        self,
        image_or_path: Union[str, Path, "Image.Image"],
        prompt: str,
        max_new_tokens: int = 44,
        max_side: int = 320,
    ) -> str:
        """Generate a concise Chinese visual description for a single scene image on GPU."""
        if Image is None:
            return ""
        if isinstance(image_or_path, (str, Path)):
            with Image.open(image_or_path) as im:
                b64 = _pil_to_jpeg_b64(im, max_side=max_side)
        else:
            b64 = _pil_to_jpeg_b64(image_or_path, max_side=max_side)

        with self._lock:
            if not self.ensure_started():
                raise RuntimeError(self._last_error or "Qwen3.5 GPU server unavailable")
            marker = self._media_marker

        prompt_str = (
            f"<|im_start|>user\n{marker}{prompt}<|im_end|>\n"
            f"<|im_start|>assistant\n<think>\n\n</think>\n"
        )
        res = self._post_completion({
            "prompt": {
                "prompt_string": prompt_str,
                "multimodal_data": [b64],
            },
            "n_predict": int(max(8, max_new_tokens)),
            "temperature": 0.0,
            "stop": ["<|im_end|>", "<|endoftext|>"],
            "cache_prompt": False,
        })
        return str(res.get("content") or "").strip()

    def classify_text_choices(
        self,
        prompt_prefix: str,
        prompt_suffix: str,
        choices: List[str],
    ) -> List[Tuple[str, float]]:
        """
        Single-step next-token probability distribution over `choices` for pure-text classification
        on Metal/Vulkan GPU (`~45ms/sentence` with prefix KV cache).
        """
        if not choices:
            return []
        prompt_str = (
            f"<|im_start|>user\n{prompt_prefix}{prompt_suffix}<|im_end|>\n"
            f"<|im_start|>assistant\n<think>\n\n</think>\n答案："
        )
        res = self._post_completion({
            "prompt": prompt_str,
            "n_predict": 1,
            "temperature": 0.0,
            "n_probs": 32,
            "cache_prompt": True,
        })
        probs_arr = res.get("completion_probabilities") or []
        wanted = {c.strip(): c for c in choices if c and c.strip()}
        logprobs: Dict[str, float] = {}
        if probs_arr and isinstance(probs_arr[0], dict):
            entries = probs_arr[0].get("top_logprobs") or probs_arr[0].get("top_probs") or []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                tok = str(e.get("token") if "token" in e else e.get("tok_str", "")).strip()
                if tok in wanted and "logprob" in e and wanted[tok] not in logprobs:
                    logprobs[wanted[tok]] = float(e["logprob"])
        if logprobs:
            lps = [logprobs.get(c, -30.0) for c in choices]
            m = max(lps)
            exps = [math.exp(v - m) for v in lps]
            denom = sum(exps) or 1.0
            ranked = [(c, ex / denom) for c, ex in zip(choices, exps)]
            ranked.sort(key=lambda x: -x[1])
            return ranked
        content = (res.get("content") or "").strip()
        ranked = [(c, 1.0 if content.startswith(c) else 0.0) for c in choices]
        ranked.sort(key=lambda x: -x[1])
        return ranked

    def generate_vision_multiframe(
        self,
        img_b64s: List[str],
        prompt: str,
        max_new_tokens: int = 36,
        repeat_penalty: float = 1.08,
    ) -> str:
        """Generate concise Chinese text/tags conditioned on a chronological sequence of JPEG-b64 frames."""
        if not img_b64s:
            return ""
        with self._lock:
            if not self.ensure_started():
                raise RuntimeError(self._last_error or "GPU visual server unavailable")
            markers = self._media_marker * len(img_b64s)

        prompt_str = (
            f"<|im_start|>user\n{markers}{prompt}<|im_end|>\n"
            f"<|im_start|>assistant\n<think>\n\n</think>\n\n"
        )
        res = self._post_completion({
            "prompt": {
                "prompt_string": prompt_str,
                "multimodal_data": img_b64s,
            },
            "n_predict": int(max(8, max_new_tokens)),
            "temperature": 0.0,
            "repeat_penalty": float(repeat_penalty),
            "stop": ["<|im_end|>", "<|endoftext|>", "\n"],
            "cache_prompt": False,
        })
        return str(res.get("content") or "").strip()

    def _post_json(self, endpoint: str, payload: Dict, timeout: float = 20.0) -> Dict:
        with self._lock:
            if not self.ensure_started():
                raise RuntimeError(self._last_error or "Qwen3.5 GPU server unavailable")
            self._in_flight += 1
            self._last_used_ts = time.monotonic()
            url = f"{self._base_url}{endpoint}"
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        finally:
            with self._lock:
                self._in_flight = max(0, self._in_flight - 1)
                self._last_used_ts = time.monotonic()

    def tokenize(self, text: str) -> List[int]:
        if not text:
            return []
        res = self._post_json("/tokenize", {"content": text, "add_special": False})
        toks = res.get("tokens")
        return [int(t) for t in toks] if isinstance(toks, list) else []

    def detokenize(self, ids: List[int]) -> str:
        if not ids:
            return ""
        res = self._post_json("/detokenize", {"tokens": [int(i) for i in ids]})
        return str(res.get("content") or "")

    def score_tail_logprob(self, full_ids: List[int], prefix_len: int) -> float:
        """
        Compute sum of log-probabilities of `full_ids[prefix_len:]` conditioned on preceding tokens
        using prefix-cached `llama-server` Metal/Vulkan GPU calls (~15ms/token).
        Used by `text_referee.py` so deleting the ONNX CPU model preserves 100% subtitle adjudication.
        """
        if not full_ids or prefix_len >= len(full_ids):
            return -10.0
        k = max(1, int(prefix_len))
        total_lp = 0.0
        for pos in range(k, len(full_ids)):
            target_id = int(full_ids[pos])
            res = self._post_completion({
                "prompt": [int(x) for x in full_ids[:pos]],
                "n_predict": 1,
                "temperature": 0.0,
                "n_probs": 128,
                "cache_prompt": True,
            })
            probs_arr = res.get("completion_probabilities") or []
            lp = -12.0
            if probs_arr and isinstance(probs_arr[0], dict):
                tops = probs_arr[0].get("top_logprobs") or []
                found = None
                tail_lp = None
                for entry in tops:
                    if not isinstance(entry, dict):
                        continue
                    el = entry.get("logprob")
                    if el is not None:
                        tail_lp = float(el)
                    if entry.get("id") == target_id and el is not None:
                        found = float(el)
                        break
                if found is not None:
                    lp = found
                elif tail_lp is not None:
                    lp = min(tail_lp - 1.5, -10.5)
            total_lp += lp
        return float(total_lp)


_GPU_SINGLETON_LOCK = threading.Lock()
_GPU_SINGLETON: Optional[LocalQwen35GpuEngine] = None
_GPU_LOAD_ERROR: str = ""


def get_qwen35_gpu_load_error() -> str:
    if _GPU_SINGLETON is not None and _GPU_SINGLETON.last_error:
        return _GPU_SINGLETON.last_error
    return _GPU_LOAD_ERROR


def shutdown_qwen35_gpu_engine():
    global _GPU_SINGLETON
    with _GPU_SINGLETON_LOCK:
        if _GPU_SINGLETON is not None:
            _GPU_SINGLETON.shutdown()


def reset_qwen35_gpu_engine():
    """Shut down running server and clear cached singleton/error so newly downloaded models activate immediately."""
    global _GPU_SINGLETON, _GPU_LOAD_ERROR
    with _GPU_SINGLETON_LOCK:
        if _GPU_SINGLETON is not None:
            _GPU_SINGLETON.shutdown()
            _GPU_SINGLETON = None
        _GPU_LOAD_ERROR = ""


atexit.register(shutdown_qwen35_gpu_engine)


def get_qwen35_gpu_engine() -> Optional[LocalQwen35GpuEngine]:
    """Return initialized singleton GPU engine (starts `llama-server` lazily on first call), or None."""
    global _GPU_SINGLETON, _GPU_LOAD_ERROR
    with _GPU_SINGLETON_LOCK:
        if _GPU_SINGLETON is None:
            server_bin = get_llama_server_bin()
            model_path, mmproj_path = get_qwen35_gguf_paths()
            if server_bin is None or model_path is None or mmproj_path is None:
                _GPU_LOAD_ERROR = "未找到便携版 llama-server 或 Qwen3.5-0.8B GGUF 视觉模型"
                return None
            _GPU_SINGLETON = LocalQwen35GpuEngine(server_bin, model_path, mmproj_path)

    if not _GPU_SINGLETON.ensure_started():
        _GPU_LOAD_ERROR = _GPU_SINGLETON.last_error
        return None
    return _GPU_SINGLETON

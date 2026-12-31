"""
Local TransNetV2 ONNX shot boundary detector + intra-shot VFX burst peak detector.

- Uses portable `onnxruntime` CPUExecutionProvider (faster & more consistent than CoreML
  for this 3D-Conv graph, identical behavior on macOS Apple Silicon / Intel & Windows).
- Model file: `models/transnetv2-onnx/transnetv2.onnx` (~30 MB).
- On the exact same 48x27 decoded frames, also computes intra-shot transient visual bursts
  (confetti, fireball/explosion, flash/particles) in <15 ms with zero extra video decode,
  passing peak timestamps downstream so VisionPsy2-850M can identify and label the VFX
  without fragmenting the shot into false cuts.
"""

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .utils import (
    get_ffmpeg_path as get_ffmpeg,
    get_ffprobe_path as get_ffprobe,
    get_subprocess_kwargs,
)

logger = logging.getLogger(__name__)

_SESSION_LOCK = threading.Lock()
_INFER_LOCK = threading.Lock()
_ORT_SESSION = None
_ORT_MODEL_PATH: Optional[str] = None


def _candidate_model_roots() -> List[Path]:
    roots: List[Path] = []
    app_root_env = os.environ.get("SCENEGIF_APP_ROOT")
    if app_root_env:
        roots.append(Path(app_root_env))
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.append(exe_dir)
        roots.append(exe_dir / "_internal")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass))
    app_data_env = os.environ.get("SCENEGIF_DATA_DIR")
    if app_data_env:
        roots.append(Path(app_data_env))
    proj_root = Path(__file__).resolve().parent.parent
    roots.append(proj_root)
    roots.append(Path.home() / "Library" / "Application Support" / "SceneGIF")
    # Deduplicate preserving order
    seen = set()
    uniq: List[Path] = []
    for r in roots:
        try:
            rp = r.resolve()
        except Exception:
            rp = r
        if str(rp) not in seen:
            seen.add(str(rp))
            uniq.append(rp)
    return uniq


def get_transnetv2_model_path() -> Optional[Path]:
    """Return path to `models/transnetv2-onnx/transnetv2.onnx` if installed."""
    for root in _candidate_model_roots():
        cand = root / "models" / "transnetv2-onnx" / "transnetv2.onnx"
        if cand.is_file() and cand.stat().st_size > 1_000_000:
            return cand
    return None


def is_transnetv2_available() -> bool:
    """Return True if `onnxruntime` + `numpy` + `transnetv2.onnx` are ready."""
    if get_transnetv2_model_path() is None:
        return False
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _get_ort_session():
    global _ORT_SESSION, _ORT_MODEL_PATH
    mpath = get_transnetv2_model_path()
    if mpath is None:
        return None
    mstr = str(mpath)
    with _SESSION_LOCK:
        if _ORT_SESSION is not None and _ORT_MODEL_PATH == mstr:
            return _ORT_SESSION
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.log_severity_level = 3
        _ORT_SESSION = ort.InferenceSession(
            mstr,
            sess_options=so,
            providers=["CPUExecutionProvider"],
        )
        _ORT_MODEL_PATH = mstr
        logger.info(f"Loaded TransNetV2 ONNX session from {mstr}")
        return _ORT_SESSION


def _probe_video_fps_and_duration(video_path: str) -> Tuple[float, float]:
    fps = 30.0
    duration = 0.0
    try:
        ffprobe = get_ffprobe()
        out = subprocess.check_output(
            [
                ffprobe, "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=avg_frame_rate,r_frame_rate:format=duration",
                "-of", "default=noprint_wrappers=1",
                str(video_path),
            ],
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **get_subprocess_kwargs(),
        )
        avg_fps = 0.0
        r_fps = 0.0
        for line in out.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if k == "duration" and v and v != "N/A":
                try:
                    duration = float(v)
                except Exception:
                    pass
            elif k in ("avg_frame_rate", "r_frame_rate") and v and v != "0/0" and v != "N/A":
                try:
                    val = float(v.split("/")[0]) / float(v.split("/")[1]) if "/" in v else float(v)
                    if 5.0 <= val <= 120.0:
                        if k == "avg_frame_rate":
                            avg_fps = val
                        else:
                            r_fps = val
                except Exception:
                    pass
        if avg_fps > 0:
            fps = avg_fps
        elif r_fps > 0:
            fps = r_fps
    except Exception:
        pass
    return fps, duration


def _find_shot_vfx_burst_from_u8(
    seg_u8: "np.ndarray",
    sf: int,
    fps: float,
) -> Optional[Tuple[float, float]]:
    """
    Detect a transient visual-effects burst (confetti, fireball, explosion, neon flash,
    particle blast) inside a single unbroken TransNetV2 shot slice `seg_u8` (uint8).
    Converts ONLY this single shot slice to float32 so peak RAM stays tiny even on long videos.
    Returns `(peak_time_sec, burst_score)` if a strong burst is detected, else None.
    """
    import numpy as np

    seg_len = len(seg_u8)
    # Need at least ~0.45s so we have a clean pre-burst baseline inside the shot
    if seg_len < max(12, int(round(0.45 * fps))):
        return None
    # Guard against huge single unbroken shots (>3 min): stride to <= 15fps for burst scan
    stride = 1
    if seg_len > int(round(180 * fps)):
        stride = max(2, int(round(fps / 15.0)))
        seg_u8 = seg_u8[::stride]
        eff_fps = fps / stride
        seg_len = len(seg_u8)
    else:
        eff_fps = fps

    seg = seg_u8.astype(np.float32) / 255.0
    seg_v = seg.max(axis=3) - seg.min(axis=3)
    seg_l = 0.299 * seg[:, :, :, 0] + 0.587 * seg[:, :, :, 1] + 0.114 * seg[:, :, :, 2]

    pre_win_far = max(10, int(round(0.50 * eff_fps)))
    pre_win_near = max(4, int(round(0.20 * eff_fps)))
    flicker_step = max(1, int(round(0.067 * eff_fps)))

    best_sc = 0.0
    best_local = -1
    # Skip first 0.25s and last 2 frames to avoid transition edge bleed
    start_t = max(pre_win_near + 2, int(round(0.25 * eff_fps)))
    end_t = seg_len - 2
    if end_t <= start_t:
        return None

    for t in range(start_t, end_t):
        p0 = max(0, t - pre_win_far)
        p1 = max(p0 + 1, t - pre_win_near)
        pre_v = seg_v[p0:p1].mean(axis=0)
        pre_l = seg_l[p0:p1].mean(axis=0)
        dv = np.maximum(0.0, seg_v[t] - pre_v)
        dl = np.maximum(0.0, seg_l[t] - pre_l)
        # Pixels that surged dramatically in saturation (confetti/fire/neon) OR brightness (flash/explosion)
        vfx_px = ((dv > 0.20) & (seg_v[t] > 0.45)) | ((dl > 0.26) & (seg_l[t] > 0.72))
        vfx_ratio = float(vfx_px.mean())
        if vfx_ratio < 0.14:
            continue
        flicker = float(np.abs(seg[t] - seg[max(0, t - flicker_step)]).mean())
        sc = vfx_ratio * 1.4 + flicker * 1.2
        if sc > best_sc:
            best_sc = sc
            best_local = t

    if best_local >= 0 and best_sc >= 0.45:
        return round((sf + best_local * stride) / max(1.0, fps), 3), round(best_sc, 3)
    return None


def _read_exact_frames(stdout, max_frames: int, frame_bytes: int) -> bytes:
    """Read up to `max_frames * frame_bytes` from FFmpeg stdout pipe cleanly."""
    target = max_frames * frame_bytes
    chunks = []
    got = 0
    while got < target:
        data = stdout.read(target - got)
        if not data:
            break
        chunks.append(data)
        got += len(data)
    return b"".join(chunks)


def detect_scenes_transnetv2(
    video_path: str,
    prob_threshold: float = 0.50,
    min_scene_len_seconds: float = 0.25,
    progress_callback: Optional[Callable] = None,
) -> List[Dict]:
    """
    Run TransNetV2 ONNX shot boundary detection on `video_path` using a bounded streaming
    100-frame rolling window (O(1) inference memory) and serialized ONNX lock so concurrent
    extractions never contend or spike RAM on long videos.
    Returns list of scene dicts:
      {index, start, end, duration, _vfx_peak_time?, _vfx_burst_score?}
    Raises RuntimeError if model or decode fails (caller falls back to FFmpeg).
    """
    import numpy as np

    sess = _get_ort_session()
    if sess is None:
        raise RuntimeError("TransNetV2 ONNX model unavailable")

    video_path = str(video_path)
    fps, duration = _probe_video_fps_and_duration(video_path)
    if progress_callback:
        progress_callback(4, 100, "正在使用 TransNetV2 AI 识别镜头切点（防特效误切）...")

    # Decode native frames (cap >35fps high-FPS videos to 30fps so 60fps uploads don't double runtime)
    vf_filter = "scale=48:27:flags=fast_bilinear"
    decode_fps = fps
    if fps > 35.0:
        decode_fps = 30.0
        vf_filter = "fps=30,scale=48:27:flags=fast_bilinear"

    frame_bytes = 27 * 48 * 3
    # Keep compact uint8 frames only for videos <= 10 min (~18,000 frames = ~68 MB max) for VFX peak scan;
    # for extra-long videos, skip retaining raw uint8 frames to guarantee strictly bounded RAM.
    keep_u8_for_vfx = (duration <= 600.0)
    est_total_windows = max(1, int(round((duration * decode_fps) / 50.0))) if duration > 0 else 1

    cmd = [
        get_ffmpeg(), "-nostdin", "-an", "-sn", "-dn",
        "-i", video_path,
        "-vf", vf_filter,
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **get_subprocess_kwargs(),
    )

    in_name = sess.get_inputs()[0].name
    single_preds: List["np.ndarray"] = []
    u8_chunks: List["np.ndarray"] = []
    n_frames = 0
    w_idx = 0

    try:
        # Read first chunk (up to 75 frames) to build initial [25 pad + 75 frames] window
        first_raw = _read_exact_frames(proc.stdout, 75, frame_bytes)
        n_first = len(first_raw) // frame_bytes
        if n_first < 2:
            raise RuntimeError("TransNetV2 decoded too few frames")

        first_arr = np.frombuffer(first_raw[: n_first * frame_bytes], dtype=np.uint8).reshape(n_first, 27, 48, 3).copy()
        n_frames += n_first
        if keep_u8_for_vfx:
            u8_chunks.append(first_arr)

        # Rolling buffer starts with 25 repeated first frames + first_arr
        rolling = np.concatenate([np.repeat(first_arr[0:1], 25, axis=0), first_arr], axis=0)
        last_frame = first_arr[-1:]

        with _INFER_LOCK:
            while True:
                # Top up rolling buffer to at least 100 frames via streaming 50-frame reads
                while len(rolling) < 100:
                    raw_chunk = _read_exact_frames(proc.stdout, 50, frame_bytes)
                    nc = len(raw_chunk) // frame_bytes
                    if nc == 0:
                        break
                    arr = np.frombuffer(raw_chunk[: nc * frame_bytes], dtype=np.uint8).reshape(nc, 27, 48, 3).copy()
                    n_frames += nc
                    last_frame = arr[-1:]
                    if keep_u8_for_vfx and n_frames <= 18000:
                        u8_chunks.append(arr)
                    elif keep_u8_for_vfx and n_frames > 18000:
                        keep_u8_for_vfx = False
                        u8_chunks.clear()
                    rolling = np.concatenate([rolling, arr], axis=0)

                if len(rolling) >= 100:
                    batch = rolling[:100].astype(np.float32)[None, ...]
                    o1, _ = sess.run(None, {in_name: batch})
                    single_preds.append(o1[0, 25:75, 0])
                    rolling = rolling[50:]
                    w_idx += 1
                    if progress_callback and (w_idx % 4 == 0):
                        pct = min(26, 6 + int(20 * w_idx / max(est_total_windows, w_idx)))
                        progress_callback(pct, 100, f"TransNetV2 AI 切镜分析中 ({w_idx}/{max(est_total_windows, w_idx)})...")
                else:
                    # End of stream: pad tail so all remaining frames in `rolling[25:]` get scored
                    remaining_real = max(0, len(rolling) - 25)
                    while remaining_real > 0:
                        need = max(0, 100 - len(rolling))
                        win_arr = (
                            np.concatenate([rolling, np.repeat(last_frame, need, axis=0)], axis=0)
                            if need > 0
                            else rolling[:100]
                        )
                        batch = win_arr.astype(np.float32)[None, ...]
                        o1, _ = sess.run(None, {in_name: batch})
                        single_preds.append(o1[0, 25:75, 0])
                        w_idx += 1
                        if len(rolling) > 50:
                            rolling = rolling[50:]
                            remaining_real = max(0, len(rolling) - 25)
                        else:
                            remaining_real = 0
                    break
    finally:
        ffmpeg_rc = 0
        try:
            proc.stdout.close()
        except Exception:
            pass
        try:
            ffmpeg_rc = proc.wait(timeout=15)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            ffmpeg_rc = -1

    if ffmpeg_rc != 0:
        raise RuntimeError(f"TransNetV2 FFmpeg decode exited with code {ffmpeg_rc}")
    if not single_preds or n_frames < 2:
        raise RuntimeError("TransNetV2 produced no predictions")

    # Derive effective fps directly from duration & decoded frame count for sub-frame timestamp accuracy
    if duration > 0.5:
        eff_fps = n_frames / duration
        if 5.0 <= eff_fps <= 65.0:
            decode_fps = eff_fps
    else:
        duration = n_frames / max(1.0, decode_fps)

    probs = np.concatenate(single_preds)[:n_frames]
    # Guard against raw-logit exports if a custom weight ever outputs logits
    if probs.min() < -0.01 or probs.max() > 1.01:
        probs = 1.0 / (1.0 + np.exp(-np.clip(probs, -30.0, 30.0)))

    min_gap_frames = max(2, int(round(max(0.25, float(min_scene_len_seconds)) * decode_fps)))
    cut_frames: List[int] = [0]
    in_cut = False
    peak_i = 0
    peak_v = 0.0
    for i, is_pos in enumerate(probs > float(prob_threshold)):
        if is_pos:
            if not in_cut:
                in_cut = True
                peak_i = i
                peak_v = float(probs[i])
            elif probs[i] > peak_v:
                peak_i = i
                peak_v = float(probs[i])
        else:
            if in_cut:
                cf = peak_i + 1
                if (cf - cut_frames[-1]) >= min_gap_frames and (n_frames - cf) >= min_gap_frames:
                    cut_frames.append(cf)
                in_cut = False
    if in_cut:
        cf = peak_i + 1
        if (cf - cut_frames[-1]) >= min_gap_frames and (n_frames - cf) >= min_gap_frames:
            cut_frames.append(cf)
    cut_frames.append(n_frames)

    frames_u8 = np.concatenate(u8_chunks, axis=0) if (keep_u8_for_vfx and u8_chunks) else None
    u8_chunks.clear()

    scenes: List[Dict] = []
    for idx in range(len(cut_frames) - 1):
        sf = cut_frames[idx]
        ef = cut_frames[idx + 1]
        st = round(sf / decode_fps, 3)
        et = round(duration if idx == len(cut_frames) - 2 else (ef / decode_fps), 3)
        if et <= st:
            continue
        sc_item: Dict = {
            "index": len(scenes) + 1,
            "start": st,
            "end": et,
            "duration": round(et - st, 3),
        }
        if frames_u8 is not None:
            try:
                burst = _find_shot_vfx_burst_from_u8(frames_u8[sf:ef], sf, decode_fps)
                if burst is not None:
                    sc_item["_vfx_peak_time"] = burst[0]
                    sc_item["_vfx_burst_score"] = burst[1]
            except Exception as e:
                logger.debug(f"Intra-shot VFX burst scan skipped on scene {idx + 1}: {e}")
        scenes.append(sc_item)

    if not scenes:
        scenes.append({
            "index": 1,
            "start": 0.0,
            "end": round(max(duration, 1.0), 3),
            "duration": round(max(duration, 1.0), 3),
        })

    logger.info(
        f"TransNetV2 detected {len(scenes)} scene(s) on {Path(video_path).name} "
        f"({n_frames} frames @ {decode_fps:.2f}fps, "
        f"vfx_bursts={sum(1 for s in scenes if s.get('_vfx_peak_time') is not None)})"
    )
    return scenes


def scan_scenes_vfx_peaks(video_path: str, scenes: List[Dict]) -> int:
    """
    Lightweight pass (<0.6s for a 30s clip) to populate `_vfx_peak_time` / `_vfx_burst_score`
    on already-split scenes (used during Workbench 'AI 重新打标' when TransNetV2 didn't run
    in the same call). Converts only one shot slice at a time to keep memory bounded.
    Returns count of scenes with detected VFX burst candidates.
    """
    if not video_path or not os.path.isfile(str(video_path)) or not scenes:
        return 0
    try:
        import numpy as np
    except Exception:
        return 0

    fps, duration = _probe_video_fps_and_duration(str(video_path))
    if duration > 600.0:
        return 0
    decode_fps = 15.0 if fps > 18.0 else max(8.0, fps)
    cmd = [
        get_ffmpeg(), "-nostdin", "-an", "-sn", "-dn",
        "-i", str(video_path),
        "-vf", f"fps={decode_fps:.3f},scale=48:27:flags=fast_bilinear",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **get_subprocess_kwargs(),
        )
        raw = proc.stdout.read()
        proc.wait(timeout=30)
    except Exception as e:
        logger.debug(f"scan_scenes_vfx_peaks decode skipped: {e}")
        return 0

    frame_bytes = 27 * 48 * 3
    n_frames = len(raw) // frame_bytes
    if n_frames < 8:
        return 0

    frames_u8 = np.frombuffer(raw[: n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, 27, 48, 3)
    eff_fps = (n_frames / duration) if duration > 0.5 else decode_fps

    found = 0
    for sc in scenes:
        if sc.get("_vfx_peak_time") is not None:
            found += 1
            continue
        st = float(sc.get("start") or 0.0)
        et = float(sc.get("end") or (st + float(sc.get("duration") or 0.0)))
        sf = max(0, min(n_frames - 1, int(round(st * eff_fps))))
        ef = max(sf + 1, min(n_frames, int(round(et * eff_fps))))
        burst = _find_shot_vfx_burst_from_u8(frames_u8[sf:ef], sf, eff_fps)
        if burst is not None:
            sc["_vfx_peak_time"] = burst[0]
            sc["_vfx_burst_score"] = burst[1]
            found += 1
    return found

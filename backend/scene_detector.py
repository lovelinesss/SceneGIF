from .utils import (
    get_subprocess_kwargs,
    get_ffmpeg_path as get_ffmpeg,
    get_ffprobe_path as get_ffprobe,
)
import logging
import subprocess
import re
from typing import List, Dict

logger = logging.getLogger(__name__)


def get_video_duration(video_path: str) -> float:
    """Fast O(1) container duration lookup via ffprobe (avoids full-video decode)."""
    video_path = str(video_path)
    try:
        ffprobe = get_ffprobe()
        cmd = [
            ffprobe,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path,
        ]
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **get_subprocess_kwargs(),
        )
        val = (res.stdout or "").strip()
        if val:
            dur = float(val)
            if dur > 0:
                return dur
    except Exception:
        pass

    # Fallback: probe header only via ffmpeg (exits immediately without decoding frames)
    try:
        ffmpeg = get_ffmpeg()
        cmd = [ffmpeg, "-nostdin", "-i", video_path]
        result = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **get_subprocess_kwargs(),
        )
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", result.stderr or "")
        if match:
            h, m, s = match.groups()
            return float(h) * 3600 + float(m) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def _detect_gradual_cuts(
    video_path: str,
    existing_starts: List[float],
    duration: float,
    min_scene_len_seconds: float,
    user_threshold: float,
) -> List[float]:
    """
    Second-pass detector for wipe / dissolve / fast-reveal transitions that FFmpeg's adjacent-frame
    `select=scene` misses (e.g. yanking away a cloth to reveal a new set, whip pans, quick dissolves).

    Compares the color histogram of a short window BEFORE vs AFTER each sampled frame (12 fps,
    64x64, 8x8x8 RGB bins). Because it compares windows instead of neighbouring frames, gradual
    changes spread over several frames still produce a strong peak. Pure numpy, no new dependency,
    ~1s per minute of video. Returns extra cut timestamps (seconds) not near existing cuts.
    """
    try:
        import numpy as np
    except Exception:
        return []

    sample_fps = 12
    side = 64
    win = 2
    frame_bytes = side * side * 3
    # Scale with the user's sensitivity slider (default 27 -> 0.45)
    peak_thr = min(0.80, max(0.30, 0.45 * (float(user_threshold) / 27.0)))

    cmd = [
        get_ffmpeg(), "-nostdin", "-an", "-sn", "-dn",
        "-i", str(video_path),
        "-vf", f"fps={sample_fps},scale={side}:{side}:flags=fast_bilinear",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    hists: List["np.ndarray"] = []
    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **get_subprocess_kwargs(),
        )
        while True:
            buf = proc.stdout.read(frame_bytes)
            if not buf or len(buf) < frame_bytes:
                break
            px = np.frombuffer(buf, dtype=np.uint8).reshape(-1, 3) >> 5
            idx = px[:, 0].astype(np.int32) * 64 + px[:, 1].astype(np.int32) * 8 + px[:, 2].astype(np.int32)
            h = np.bincount(idx, minlength=512).astype(np.float32)
            hists.append(h / max(1.0, float(h.sum())))
        proc.wait(timeout=30)
    except Exception as e:
        logger.debug(f"Gradual-cut second pass skipped: {e}")
        try:
            if proc is not None:
                proc.kill()
        except Exception:
            pass
        return []

    n = len(hists)
    if n < win * 2 + 2:
        return []
    H = np.stack(hists)
    dw = np.zeros(n, dtype=np.float32)
    for i in range(win, n - win + 1):
        dw[i] = 0.5 * float(np.abs(H[i - win:i].mean(axis=0) - H[i:i + win].mean(axis=0)).sum())

    guard = max(0.6, float(min_scene_len_seconds))
    boundaries = sorted(set([0.0] + list(existing_starts) + ([duration] if duration > 0 else [])))
    extra: List[float] = []
    nms = 6  # +/- 0.5s non-max suppression
    for i in range(win, n - win):
        if dw[i] < peak_thr:
            continue
        if dw[i] < dw[max(0, i - nms):i + nms + 1].max():
            continue
        t = i / float(sample_fps)
        if any(abs(t - b) < guard for b in boundaries) or any(abs(t - e) < guard for e in extra):
            continue
        extra.append(round(t, 3))
    if extra:
        logger.info(f"Gradual-transition second pass added {len(extra)} cut(s): {extra}")
    return extra


def detect_scenes(
    video_path: str,
    threshold: float = 27.0,
    min_scene_len_seconds: float = 0.5,
    detector_type: str = "content",
    progress_callback=None,
) -> List[Dict]:
    ffmpeg = get_ffmpeg()
    video_path = str(video_path)

    if progress_callback:
        progress_callback(0, 100, "正在通过 FFmpeg 快速检测分镜...")

    ffmpeg_threshold = threshold / 100.0

    # Downscale to 320px width + skip audio/subtitle decoding before scene metric:
    # ~10x fewer pixels processed per frame with virtually identical cut detection accuracy.
    cmd = [
        ffmpeg,
        "-nostdin",
        "-an",
        "-sn",
        "-dn",
        "-i", video_path,
        "-filter:v", f"scale=320:-2:flags=fast_bilinear,select='gt(scene,{ffmpeg_threshold})',showinfo",
        "-f", "null", "-",
    ]

    logger.info(f"Running fast FFmpeg scene detection: {' '.join(cmd)}")

    process = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **get_subprocess_kwargs(),
    )

    scene_starts = [0.0]
    duration = 0.0

    for line in process.stderr:
        if duration <= 0.0 and "Duration:" in line:
            dm = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", line)
            if dm:
                h, m, s = dm.groups()
                duration = float(h) * 3600 + float(m) * 60 + float(s)
        match = re.search(r"pts_time:(\d+\.\d+|\d+)", line)
        if match:
            pts_time = float(match.group(1))
            if pts_time - scene_starts[-1] >= min_scene_len_seconds:
                scene_starts.append(pts_time)
                if progress_callback:
                    progress_callback(10, 100, f"发现新分镜：{pts_time:.2f}s")

    process.wait()

    if duration <= 0.0:
        duration = get_video_duration(video_path)

    # Second pass: catch wipe / dissolve / reveal transitions that adjacent-frame diff misses
    if duration >= 2.0:
        try:
            extra_cuts = _detect_gradual_cuts(
                video_path, scene_starts, duration, min_scene_len_seconds, threshold
            )
            if extra_cuts:
                scene_starts = sorted(set(scene_starts + extra_cuts))
        except Exception as e:
            logger.debug(f"Gradual-cut second pass failed: {e}")

    if duration > scene_starts[-1]:
        scene_starts.append(duration)
    elif len(scene_starts) == 1:
        scene_starts.append(max(duration, 1.0))

    scenes = []
    for i in range(len(scene_starts) - 1):
        start = scene_starts[i]
        end = scene_starts[i + 1]

        if end - start >= min_scene_len_seconds or len(scene_starts) == 2:
            scenes.append({
                "index": len(scenes) + 1,
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(end - start, 3),
            })

    if progress_callback:
        progress_callback(30, 100, f"检测到 {len(scenes)} 个分镜")

    return scenes

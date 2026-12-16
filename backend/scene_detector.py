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
    Second-pass detector for wipe / zoom-blur / dissolve / fast-reveal transitions that
    FFmpeg's adjacent-frame `select=scene` misses (where a cut is spread across 2-5 frames,
    or two different scenes share a similar warm color palette).

    Compares BOTH:
      1) 512-bin RGB color histogram distance (`gh`) across direct & 1-frame-gap windows
      2) 4x4 spatial layout RGB block difference (`sp`) across a 1-frame transition gap
    Pure numpy on the same 12fps 64x64 FFmpeg pipe (~1s/min of video, zero extra deps).
    Returns extra cut timestamps (seconds) not near existing cuts.
    """
    try:
        import numpy as np
    except Exception:
        return []

    sample_fps = 12
    side = 64
    win = 3
    frame_bytes = side * side * 3
    scale_factor = float(user_threshold) / 27.0
    hist_thr = min(0.75, max(0.32, 0.44 * scale_factor))
    joint_hist_thr = min(0.55, max(0.22, 0.30 * scale_factor))
    joint_sp_thr = min(0.28, max(0.11, 0.15 * scale_factor))
    joint_comb_thr = min(0.85, max(0.40, 0.54 * scale_factor))

    cmd = [
        get_ffmpeg(), "-nostdin", "-an", "-sn", "-dn",
        "-i", str(video_path),
        "-vf", f"fps={sample_fps},scale={side}:{side}:flags=fast_bilinear",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    hists: List["np.ndarray"] = []
    blocks: List["np.ndarray"] = []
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
            img = np.frombuffer(buf, dtype=np.uint8).reshape(side, side, 3)
            px = img.reshape(-1, 3) >> 5
            idx = px[:, 0].astype(np.int32) * 64 + px[:, 1].astype(np.int32) * 8 + px[:, 2].astype(np.int32)
            h = np.bincount(idx, minlength=512).astype(np.float32)
            hists.append(h / max(1.0, float(h.sum())))
            # 4x4 spatial layout mean RGB normalized to [0, 1] (48 floats)
            blk = img.astype(np.float32).reshape(4, 16, 4, 16, 3).mean(axis=(1, 3)).reshape(-1) / 255.0
            blocks.append(blk)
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
    B = np.stack(blocks)

    gh_gap = np.zeros(n, dtype=np.float32)
    sp_gap = np.zeros(n, dtype=np.float32)
    for i in range(win, n - win):
        gh_gap[i] = 0.5 * float(np.abs(H[i - win:i].mean(axis=0) - H[i + 1:i + 1 + win].mean(axis=0)).sum())
        sp_gap[i] = float(np.mean(np.abs(B[i - win:i].mean(axis=0) - B[i + 1:i + 1 + win].mean(axis=0))))

    gh_adj = np.zeros(n, dtype=np.float32)
    for i in range(2, n - 1):
        gh_adj[i] = 0.5 * float(np.abs(H[i - 2:i].mean(axis=0) - H[i:i + 2].mean(axis=0)).sum())

    gh_max = np.maximum(gh_gap, gh_adj)
    comb = gh_max + 1.15 * sp_gap

    guard = max(0.6, float(min_scene_len_seconds))
    boundaries = sorted(set([0.0] + list(existing_starts) + ([duration] if duration > 0 else [])))
    extra: List[float] = []
    nms = 6  # +/- 0.5s non-max suppression
    for i in range(win, n - win):
        is_cut = (gh_max[i] >= hist_thr) or (
            gh_max[i] >= joint_hist_thr and sp_gap[i] >= joint_sp_thr and comb[i] >= joint_comb_thr
        )
        if not is_cut:
            continue
        if comb[i] < comb[max(0, i - nms):i + nms + 1].max():
            continue
        t = i / float(sample_fps)
        if any(abs(t - b) < guard for b in boundaries) or any(abs(t - e) < guard for e in extra):
            continue
        extra.append(round(t, 3))
    if extra:
        logger.info(f"Gradual-transition second pass added {len(extra)} cut(s): {extra}")
    return extra


def _merge_rapid_cut_bursts(
    scenes: List[Dict],
    fast_cut_max_sec: float = 1.15,
    min_run_count: int = 3,
    max_merged_sec: float = 5.5,
) -> List[Dict]:
    """
    Keep every normal distinct shot as 1 clean scene, while automatically grouping bursts of
    3+ consecutive rapid-fire flash cuts (each <= `fast_cut_max_sec`) into one montage clip
    (capped at `max_merged_sec` per merged chunk) so fast-cut montages don't fragment the board.
    """
    if len(scenes) < min_run_count:
        return scenes

    merged: List[Dict] = []
    i = 0
    n = len(scenes)
    merged_groups = 0

    while i < n:
        if float(scenes[i]["duration"]) <= fast_cut_max_sec:
            j = i
            while j < n and float(scenes[j]["duration"]) <= fast_cut_max_sec:
                j += 1
            run_len = j - i
            if run_len >= min_run_count:
                # Pack consecutive rapid cuts into montage chunk(s) <= max_merged_sec
                k = i
                while k < j:
                    chunk_start = float(scenes[k]["start"])
                    chunk_end = float(scenes[k]["end"])
                    chunk_cnt = 1
                    k += 1
                    while k < j and (float(scenes[k]["end"]) - chunk_start) <= max_merged_sec:
                        chunk_end = float(scenes[k]["end"])
                        chunk_cnt += 1
                        k += 1
                    merged.append({
                        "index": len(merged) + 1,
                        "start": round(chunk_start, 3),
                        "end": round(chunk_end, 3),
                        "duration": round(chunk_end - chunk_start, 3),
                        "is_montage": chunk_cnt >= 2,
                    })
                    if chunk_cnt >= 2:
                        merged_groups += 1
                i = j
                continue

        s = dict(scenes[i])
        s["index"] = len(merged) + 1
        merged.append(s)
        i += 1

    if merged_groups > 0:
        logger.info(
            f"Merged rapid-cut bursts: {len(scenes)} -> {len(merged)} scenes ({merged_groups} montage group(s))"
        )
    return merged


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

    # Merge 3+ consecutive rapid-fire flash cuts (<=1.15s each) into a single montage segment,
    # while keeping all normal shots 1-to-1 clean.
    scenes = _merge_rapid_cut_bursts(scenes)

    if progress_callback:
        progress_callback(30, 100, f"检测到 {len(scenes)} 个分镜")

    return scenes

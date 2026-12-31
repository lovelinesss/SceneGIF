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


def _tag_rapid_cut_bursts(
    scenes: List[Dict],
    fast_cut_max_sec: float = 1.15,
    min_run_count: int = 3,
) -> List[Dict]:
    """
    Preserve EVERY raw cut 1-to-1 (never destructively merge fast cuts so editing rhythm
    analytics and beat-accurate exports stay 100% faithful), while tagging bursts of
    3+ consecutive rapid-fire cuts (each <= `fast_cut_max_sec`) with `montage_group`
    metadata so the Workbench UI can optionally collapse/expand them cleanly.
    """
    if len(scenes) < min_run_count:
        return scenes

    out: List[Dict] = []
    i = 0
    n = len(scenes)
    group_id = 0

    while i < n:
        if float(scenes[i]["duration"]) <= fast_cut_max_sec:
            j = i
            while j < n and float(scenes[j]["duration"]) <= fast_cut_max_sec:
                j += 1
            run_len = j - i
            if run_len >= min_run_count:
                group_id += 1
                grp_dur = round(sum(float(scenes[k]["duration"]) for k in range(i, j)), 3)
                for pos, k in enumerate(range(i, j)):
                    s = dict(scenes[k])
                    s["index"] = len(out) + 1
                    s["is_montage"] = True
                    s["montage_group"] = group_id
                    s["montage_run_len"] = run_len
                    s["montage_group_dur"] = grp_dur
                    s["montage_pos"] = pos
                    out.append(s)
                i = j
                continue

        s = dict(scenes[i])
        s["index"] = len(out) + 1
        out.append(s)
        i += 1

    if group_id > 0:
        logger.info(
            f"Preserved all {len(out)} raw cuts and tagged {group_id} rapid-cut montage group(s)"
        )
    return out


# Backward-compatible alias
_merge_rapid_cut_bursts = _tag_rapid_cut_bursts


def detect_scenes(
    video_path: str,
    threshold: float = 27.0,
    min_scene_len_seconds: float = 0.5,
    detector_type: str = "content",
    progress_callback=None,
) -> List[Dict]:
    video_path = str(video_path)

    # Prefer TransNetV2 ONNX AI shot boundary detector when installed (~30 MB):
    # dramatically suppresses VFX overlay false cuts (confetti/fireball/flash) and catches
    # same-background hard cuts; falls back cleanly to fast FFmpeg scene detection if absent.
    try:
        from .transnetv2_detector import is_transnetv2_available, detect_scenes_transnetv2
        if is_transnetv2_available():
            # Map user slider threshold (default 27.0, range ~15..45) around TransNetV2's 0.50 sweet spot
            prob_thr = min(0.75, max(0.30, 0.50 + (float(threshold) - 27.0) * 0.01))
            tn_scenes = detect_scenes_transnetv2(
                video_path,
                prob_threshold=prob_thr,
                min_scene_len_seconds=min(float(min_scene_len_seconds), 0.25),
                progress_callback=progress_callback,
            )
            tn_scenes = _merge_rapid_cut_bursts(tn_scenes)
            if progress_callback:
                progress_callback(30, 100, f"TransNetV2 检测到 {len(tn_scenes)} 个分镜")
            return tn_scenes
    except Exception as tn_err:
        logger.warning(f"TransNetV2 shot detection failed, falling back to FFmpeg: {tn_err}")

    ffmpeg = get_ffmpeg()

    if progress_callback:
        progress_callback(0, 100, "正在通过 FFmpeg 快速检测分镜...")

    ffmpeg_threshold = threshold / 100.0
    # High-confidence hard cuts (sharp frame-to-frame jump) are allowed down to 0.25s (~7-8 frames),
    # capturing brief product inserts / B-roll flashes while still rejecting 1-6 frame transition glitches (<0.25s).
    hard_cut_score = max(0.38, ffmpeg_threshold * 1.35)
    hard_cut_min_len = min(float(min_scene_len_seconds), 0.25)
    duration = get_video_duration(video_path)

    # Downscale to 320px width + skip audio/subtitle decoding before scene metric:
    # ~10x fewer pixels processed per frame with virtually identical cut detection accuracy.
    cmd = [
        ffmpeg,
        "-nostdin",
        "-an",
        "-sn",
        "-dn",
        "-i", video_path,
        "-filter:v", f"scale=320:-2:flags=fast_bilinear,select='gt(scene,{ffmpeg_threshold})',metadata=print:file=-",
        "-f", "null", "-",
    ]

    logger.info(f"Running fast FFmpeg scene detection: {' '.join(cmd)}")

    process = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        **get_subprocess_kwargs(),
    )

    scene_starts = [0.0]
    pending_pts = None

    for line in process.stdout:
        if "pts_time:" in line:
            match = re.search(r"pts_time:(\d+\.\d+|\d+)", line)
            if match:
                pending_pts = float(match.group(1))
        elif "scene_score=" in line and pending_pts is not None:
            m_sc = re.search(r"scene_score=(\d+\.\d+|\d+)", line)
            score = float(m_sc.group(1)) if m_sc else ffmpeg_threshold
            req_gap = hard_cut_min_len if score >= hard_cut_score else float(min_scene_len_seconds)
            if pending_pts - scene_starts[-1] >= req_gap:
                scene_starts.append(pending_pts)
                if progress_callback:
                    progress_callback(10, 100, f"发现新分镜：{pending_pts:.2f}s")
            pending_pts = None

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

    effective_min_len = hard_cut_min_len
    scenes = []
    for i in range(len(scene_starts) - 1):
        start = scene_starts[i]
        end = scene_starts[i + 1]

        if end - start >= effective_min_len or len(scene_starts) == 2:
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

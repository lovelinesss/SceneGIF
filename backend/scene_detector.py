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

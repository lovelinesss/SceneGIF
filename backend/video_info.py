from .utils import get_subprocess_kwargs, get_ffprobe_path
"""
Video information utilities.
"""
import subprocess
import json
from pathlib import Path


def get_video_info(video_path: str) -> dict:
    """
    Get basic video information using ffprobe.
    Returns dict with duration, width, height, fps, etc.
    """
    ffprobe_cmd = [
        get_ffprobe_path(),
        "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-show_format",
        str(video_path),
    ]

    try:
        result = subprocess.run(
            ffprobe_cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            **get_subprocess_kwargs()
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffprobe error: {result.stderr}")

        data = json.loads(result.stdout)
        video_stream = None
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                video_stream = stream
                break

        if not video_stream:
            raise RuntimeError("No video stream found")

        # Parse FPS
        fps_str = video_stream.get("r_frame_rate", "25/1")
        try:
            num, den = fps_str.split("/")
            fps = float(num) / float(den)
        except Exception:
            fps = 25.0

        # Parse duration
        duration = float(data.get("format", {}).get("duration", 0))
        if duration == 0:
            duration = float(video_stream.get("duration", 0))

        return {
            "duration": duration,
            "width": int(video_stream.get("width", 0)),
            "height": int(video_stream.get("height", 0)),
            "fps": fps,
            "codec": video_stream.get("codec_name", "unknown"),
            "format": data.get("format", {}).get("format_name", "unknown"),
        }
    except subprocess.TimeoutExpired:
        raise RuntimeError("ffprobe timed out")
    except json.JSONDecodeError:
        raise RuntimeError("Failed to parse ffprobe output")


SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def is_supported_video(filename: str) -> bool:
    """Check if a file extension is supported."""
    ext = Path(filename).suffix.lower()
    return ext in SUPPORTED_EXTENSIONS

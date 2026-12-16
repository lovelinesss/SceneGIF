from .utils import (
    get_subprocess_kwargs,
    get_ffmpeg_path as get_ffmpeg,
    get_ffprobe_path as get_ffprobe,
    boost_current_thread_qos,
)
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import subprocess
import threading
import time
import logging
from pathlib import Path
import math
from typing import Dict, List, Callable, Optional, Tuple

logger = logging.getLogger(__name__)


def _run_ffmpeg_cancellable(
    cmd: List[str],
    timeout: int = 300,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> subprocess.CompletedProcess:
    """Run an FFmpeg command while checking cancel_check periodically so user cancel stops immediately."""
    if cancel_check is None:
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **get_subprocess_kwargs(),
        )

    if cancel_check():
        raise InterruptedError("Job cancelled by user")

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **get_subprocess_kwargs(),
    )

    # Continuously drain stderr in a daemon thread to avoid Windows 4KB pipe buffer deadlock
    stderr_chunks: List[str] = []

    def _drain_stderr():
        try:
            if proc.stderr is not None:
                stderr_chunks.append(proc.stderr.read())
        except Exception:
            pass

    reader_t = threading.Thread(target=_drain_stderr, daemon=True)
    reader_t.start()

    deadline = time.monotonic() + timeout
    while True:
        if cancel_check():
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            reader_t.join(timeout=1.0)
            raise InterruptedError("Job cancelled by user")

        rc = proc.poll()
        if rc is not None:
            reader_t.join(timeout=2.0)
            return subprocess.CompletedProcess(cmd, rc, "", "".join(stderr_chunks))

        if time.monotonic() > deadline:
            try:
                proc.kill()
            except Exception:
                pass
            reader_t.join(timeout=1.0)
            raise subprocess.TimeoutExpired(cmd, timeout)

        time.sleep(0.15)


def _extract_cover_frames_inprocess(
    video_path: str,
    scenes: List[Dict],
    frames_folder: Path,
    safe_name: str,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[int, str]:
    """
    Extract 720p midpoint JPG covers for all scenes in a single OpenCV VideoCapture handle
    (zero extra ffmpeg.exe spawns on Windows; Unicode-safe via cv2.imencode + Path.write_bytes).
    Any scene that fails here gracefully falls back to ffmpeg inside export_scene().
    """
    extracted: Dict[int, str] = {}
    try:
        import cv2
    except Exception:
        return extracted

    cap = None
    try:
        cap = cv2.VideoCapture(str(video_path))
        if not cap or not cap.isOpened():
            return extracted

        frames_folder.mkdir(parents=True, exist_ok=True)
        for scene in scenes:
            if cancel_check and cancel_check():
                raise InterruptedError("Job cancelled by user")
            scene_index = scene["index"]
            start = max(0.0, float(scene["start"]))
            duration = max(0.2, float(scene["duration"]))
            mid_ts = max(0.0, start + duration / 2.0)

            frame = None
            for ts in (mid_ts, start):
                cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
                ok, img = cap.read()
                if ok and img is not None and img.size > 0:
                    frame = img
                    break
            if frame is None:
                continue

            h, w = frame.shape[:2]
            scale = min(1280.0 / max(1, w), 720.0 / max(1, h), 1.0)
            if scale < 0.999:
                new_w = max(2, int(round(w * scale)))
                new_h = max(2, int(round(h * scale)))
                frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)

            ok_enc, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
            if ok_enc and buf is not None:
                out_path = frames_folder / f"{safe_name}_{scene_index:03d}.jpg"
                out_path.write_bytes(buf.tobytes())
                extracted[scene_index] = str(out_path)
    except InterruptedError:
        raise
    except Exception as e:
        logger.warning(f"Batch OpenCV cover extraction fell back to ffmpeg: {e}")
    finally:
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
    return extracted


def _trim_gif_boundary_bleed(gif_path: Path) -> int:
    """
    Visual second-pass anti-bleed guard (~3ms per GIF):
    Scans the head & tail frames of an exported GIF for sharp shot-cut spikes caused by
    soft transitions, VFR keyframe seek jitter, or slightly early/late cut detection,
    and strips stray previous-shot / next-shot frames automatically.
    Returns total number of boundary frames trimmed.
    """
    try:
        import numpy as np
        from PIL import Image, ImageSequence
    except Exception:
        return 0

    try:
        with Image.open(gif_path) as im:
            raw_frames = []
            durations = []
            for f in ImageSequence.Iterator(im):
                raw_frames.append(f.copy())
                durations.append(int(f.info.get("duration", 125) or 125))
            loop_val = int(im.info.get("loop", 0) or 0)
    except Exception:
        return 0

    n = len(raw_frames)
    if n < 6:
        return 0

    try:
        smalls = [
            np.asarray(f.convert("RGB").resize((64, 36), Image.BILINEAR), dtype=np.float32)
            for f in raw_frames
        ]
        diffs = [float(np.mean(np.abs(smalls[i + 1] - smalls[i]))) for i in range(n - 1)]
        med_diff = float(np.median(diffs))
        # Only trim when the core shot is reasonably stable (don't chop frantic camera-shake clips)
        if med_diff > 16.0:
            return 0

        spike_thresh = max(22.0, med_diff * 3.2)
        tail_spike_thresh = max(18.0, med_diff * 2.8)
        max_edge = min(5, max(1, n // 3))

        # 1. Head bleed: find the LAST sharp shot-cut spike within the first `max_edge` transitions
        head_cut = 0
        for i in range(max_edge):
            if diffs[i] >= spike_thresh and (n - (i + 1)) >= 4:
                head_cut = i + 1

        # 2. Tail bleed: find the FIRST sharp shot-cut spike within the last `max_edge` transitions
        tail_cut = n
        for i in range(n - 2, max(head_cut + 2, n - 2 - max_edge), -1):
            if diffs[i] >= tail_spike_thresh and ((i + 1) - head_cut) >= 4:
                tail_cut = i + 1

        trimmed_total = head_cut + (n - tail_cut)
        if trimmed_total <= 0:
            return 0

        kept_frames = raw_frames[head_cut:tail_cut]
        kept_durs = durations[head_cut:tail_cut]
        if len(kept_frames) < 3:
            return 0

        tmp_out = gif_path.with_suffix(".trim.gif")
        kept_frames[0].save(
            tmp_out,
            save_all=True,
            append_images=kept_frames[1:],
            duration=kept_durs,
            loop=loop_val,
            disposal=2,
            optimize=False,
        )
        os.replace(tmp_out, gif_path)
        logger.debug(
            f"GIF boundary trimmer removed {trimmed_total} bleed frame(s) "
            f"(head={head_cut}, tail={n - tail_cut}) from {gif_path.name}"
        )
        return trimmed_total
    except Exception as e:
        logger.debug(f"GIF boundary trim skipped for {gif_path.name}: {e}")
        return 0


def export_scene(
    video_path: str,
    scene: Dict,
    output_dir: str,
    gif_height: int = 240,
    gif_fps: int = 8,
    video_name: str = "scene",
    progress_callback: Optional[Callable] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    pre_extracted_frame: Optional[str] = None,
) -> Dict[str, str]:
    """
    Export a single scene to GIF (optimized palettegen/bayer/diff_mode + bounded threads)
    and a 720p midpoint JPG static frame (reuses in-process OpenCV cover when available,
    eliminating half of all ffmpeg.exe process launches on Windows).

    Returns:
        Dict with 'gif_path', 'webp_path', and 'frame_path'.
    """
    boost_current_thread_qos(True)
    ffmpeg = get_ffmpeg()
    scene_index = scene["index"]
    start = max(0.0, float(scene["start"]))
    duration = max(0.2, float(scene["duration"]))
    mid_ts = max(0.0, start + duration / 2.0)

    safe_name = video_name.replace(" ", "_")

    gif_filename = f"{safe_name}_{scene_index:03d}.gif"
    frame_filename = f"{safe_name}_{scene_index:03d}.jpg"

    gifs_folder = Path(output_dir) / "gifs"
    frames_folder = Path(output_dir) / "frames"
    gifs_folder.mkdir(parents=True, exist_ok=True)
    frames_folder.mkdir(parents=True, exist_ok=True)

    gif_path = gifs_folder / gif_filename
    frame_path: Optional[Path] = Path(pre_extracted_frame) if (pre_extracted_frame and os.path.exists(pre_extracted_frame)) else None

    if progress_callback:
        progress_callback(f"分镜 {scene_index}: 正在生成分镜动图...")

    # 1. Fast single-input / single-output GIF with boundary anti-bleed trimming:
    #    - Trim ~0.12s head and ~0.16s tail (~4-5 frames at 30fps) from cut boundaries so trailing
    #      frames of the previous shot and leading frames of the next shot never leak into the GIF.
    #    - Keep `-ss` before `-i` for fast keyframe seek, and place `-t` AFTER `-i` so FFmpeg cuts
    #      on exact decoded PTS frames instead of demuxer packet DTS.
    if duration >= 0.80:
        head_trim = 0.12 if start > 0.05 else 0.0
        tail_trim = 0.16
    elif duration >= 0.55:
        head_trim = 0.10 if start > 0.05 else 0.0
        tail_trim = 0.12
    else:
        safe_trim = min(0.06, duration * 0.12)
        head_trim = safe_trim if start > 0.05 else 0.0
        tail_trim = safe_trim
    eff_start = start + head_trim
    eff_duration = max(0.20, duration - head_trim - tail_trim)

    vf_gif = (
        f"fps={gif_fps},scale=-2:{gif_height}:flags=fast_bilinear,"
        f"split[s0][s1];"
        f"[s0]palettegen=max_colors=128:stats_mode=diff[p];"
        f"[s1][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle"
    )
    cmd_gif = [
        ffmpeg,
        "-y",
        "-nostdin",
        "-threads", "2",
        "-ss", f"{eff_start:.3f}",
        "-i", str(video_path),
        "-t", f"{eff_duration:.3f}",
        "-an",
        "-sn",
        "-dn",
        "-vf", vf_gif,
        str(gif_path),
    ]
    result = _run_ffmpeg_cancellable(cmd_gif, timeout=90, cancel_check=cancel_check)
    if result.returncode != 0 or not gif_path.exists():
        raise RuntimeError(f"FFmpeg GIF export failed for scene {scene_index}:\n{result.stderr[-400:] if result.stderr else ''}")

    # Visual second-pass boundary trimmer: strips any stray prev/next shot frames (~3ms)
    # Skip on intentionally merged rapid-cut montage clips so interior flash cuts stay intact
    if not scene.get("is_montage"):
        _trim_gif_boundary_bleed(gif_path)

    # 2. Fallback 720p JPG midpoint cover via FFmpeg only if batch OpenCV extraction missed it
    if frame_path is None:
        target_frame = frames_folder / frame_filename
        cmd_frame = [
            ffmpeg,
            "-y",
            "-nostdin",
            "-threads", "1",
            "-ss", f"{mid_ts:.3f}",
            "-i", str(video_path),
            "-an", "-sn", "-dn",
            "-frames:v", "1",
            "-vf", "scale=1280:720:force_original_aspect_ratio=decrease",
            "-q:v", "2",
            str(target_frame),
        ]
        frame_result = _run_ffmpeg_cancellable(cmd_frame, timeout=30, cancel_check=cancel_check)
        if frame_result.returncode == 0 and target_frame.exists():
            frame_path = target_frame
        else:
            # Retry at scene start if midpoint hits EOF on a short tail clip
            cmd_frame_retry = [
                ffmpeg,
                "-y",
                "-nostdin",
                "-threads", "1",
                "-ss", f"{start:.3f}",
                "-i", str(video_path),
                "-an", "-sn", "-dn",
                "-frames:v", "1",
                "-vf", "scale=1280:720:force_original_aspect_ratio=decrease",
                "-q:v", "2",
                str(target_frame),
            ]
            frame_result = _run_ffmpeg_cancellable(cmd_frame_retry, timeout=30, cancel_check=cancel_check)
            if frame_result.returncode == 0 and target_frame.exists():
                frame_path = target_frame
            else:
                logger.warning(f"Failed to extract static frame for scene {scene_index}: {frame_result.stderr[-250:] if frame_result.stderr else ''}")
                frame_path = None

    logger.info(f"Exported scene {scene_index} (GIF={gif_path.name}, Frame={frame_path.name if frame_path else None})")
    return {
        "gif_path": str(gif_path),
        "webp_path": str(gif_path),
        "frame_path": str(frame_path) if frame_path and os.path.exists(frame_path) else None,
    }


def export_all_scenes(
    video_path: str,
    scenes: List[Dict],
    output_dir: str,
    gif_height: int = 240,
    gif_fps: int = 8,
    video_name: str = "scene",
    progress_callback: Optional[Callable] = None,
    overall_progress_callback: Optional[Callable] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    max_workers: Optional[int] = None,
) -> List[Dict]:
    """
    Export all scenes to GIF/WebP/JPG files using hardware-adaptive bounded parallelism
    (2-4 workers based on RAM/CPU tier).

    Returns:
        Updated scenes list ordered by original scene sequence.
    """
    total = len(scenes)
    if total == 0:
        return []

    if max_workers is None:
        try:
            from .utils import get_system_hardware_profile
            max_workers = get_system_hardware_profile()["ffmpeg_workers"]
        except Exception:
            max_workers = 2

    workers = max(1, min(int(max_workers or 2), total, os.cpu_count() or 2))
    results_by_pos: List[Optional[Dict]] = [None] * total

    # Pre-extract all 720p JPG covers in one in-process OpenCV pass (cuts ffmpeg.exe spawns in half on Windows)
    safe_name = video_name.replace(" ", "_")
    frames_folder = Path(output_dir) / "frames"
    pre_frames = _extract_cover_frames_inprocess(
        video_path=video_path,
        scenes=scenes,
        frames_folder=frames_folder,
        safe_name=safe_name,
        cancel_check=cancel_check,
    )

    def _process_one(pos: int, scene: Dict) -> Tuple[int, Dict]:
        if cancel_check and cancel_check():
            raise InterruptedError("Job cancelled by user")
        if progress_callback:
            progress_callback(f"正在处理分镜 {scene['index']}/{total}...")
        try:
            paths = export_scene(
                video_path=video_path,
                scene=scene,
                output_dir=output_dir,
                gif_height=gif_height,
                gif_fps=gif_fps,
                video_name=video_name,
                progress_callback=progress_callback,
                cancel_check=cancel_check,
                pre_extracted_frame=pre_frames.get(scene["index"]),
            )
            scene_result = dict(scene)
            scene_result["gif_path"] = paths["gif_path"]
            scene_result["webp_path"] = paths["webp_path"]
            scene_result["frame_path"] = paths.get("frame_path")
            scene_result["gif_filename"] = os.path.basename(paths["gif_path"])
            scene_result["webp_filename"] = os.path.basename(paths["webp_path"])
            if paths.get("frame_path"):
                scene_result["frame_filename"] = os.path.basename(paths["frame_path"])
            return pos, scene_result
        except InterruptedError:
            raise
        except Exception as e:
            logger.error(f"Failed to export scene {scene['index']}: {e}")
            if progress_callback:
                try:
                    progress_callback(f"⚠️ 分镜 {scene['index']} 导出异常: {str(e)[:200]}")
                except Exception:
                    pass
            scene_result = dict(scene)
            scene_result["gif_filename"] = None
            scene_result["gif_path"] = None
            scene_result["error"] = str(e)
            return pos, scene_result

    completed = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_process_one, pos, sc) for pos, sc in enumerate(scenes)]
        for fut in as_completed(futures):
            if cancel_check and cancel_check():
                for pending in futures:
                    pending.cancel()
                raise InterruptedError("Job cancelled by user")
            pos, scene_result = fut.result()
            results_by_pos[pos] = scene_result
            completed += 1
            if overall_progress_callback:
                overall_progress_callback(completed, total)

    return [r for r in results_by_pos if r is not None]

def generate_webp_grid(gif_paths: List[str], output_dir: str, duration: int = 5, fps: int = 8) -> Optional[str]:
    """Generate an animated grid from a list of GIF/WebP paths."""
    N = len(gif_paths)
    if N == 0:
        return None
        
    ffmpeg_cmd = get_ffmpeg()
    if not ffmpeg_cmd:
        logger.error("FFmpeg not found for WebP grid generation.")
        return None
        
    # Read dimension from first GIF/WebP using ffprobe
    width, height = 320, 180
    try:
        cmd_probe = [get_ffprobe(), '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=s=x:p=0', gif_paths[0]]
        output = subprocess.check_output(cmd_probe, stderr=subprocess.DEVNULL, **get_subprocess_kwargs()).decode('utf-8').strip()
        if output and 'x' in output:
            w_str, h_str = output.split('x')
            width, height = int(w_str), int(h_str)
    except Exception as e:
        logger.warning(f"Failed to read image dimension via ffprobe: {e}")
        
    # Normalize cell size to prevent giganto-grids
    max_w = 320 if width > height else 240
    if width > max_w:
        ratio = max_w / width
        width = int(width * ratio)
        height = int(height * ratio)
        
    # Always use 4 columns for a wider grid display
    cols = 4
    cols = min(cols, N)
    rows = math.ceil(N / cols)
    total_cells = cols * rows
    
    # Build inputs and layout
    cmd = [ffmpeg_cmd, '-y']
    for p in gif_paths:
        cmd.extend(['-stream_loop', '-1', '-i', p])
        
    # Pad with dummy inputs if necessary
    dummies_needed = total_cells - N
    for _ in range(dummies_needed):
        cmd.extend(['-f', 'lavfi', '-i', f'color=c=white:s={width}x{height}'])
        
    gap = 10
    layout_parts = []
    for i in range(total_cells):
        c = i % cols
        r = i // cols
        x = c * (width + gap)
        y = r * (height + gap)
        layout_parts.append(f"{x}_{y}")
        
    layout_str = "|".join(layout_parts)
    
    # Build filter_complex
    filter_complex = ""
    for i in range(total_cells):
        filter_complex += f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=white,format=rgba[scaled{i}];"
        
    input_refs = "".join([f"[scaled{i}]" for i in range(total_cells)])
    filter_complex += f"{input_refs}xstack=inputs={total_cells}:layout={layout_str}:fill=white[v]"
    
    out_path = os.path.join(output_dir, "分镜拼图.webp")
    
    cmd.extend([
        '-filter_complex', filter_complex,
        '-map', '[v]',
        '-c:v', 'libwebp',
        '-lossless', '0',
        '-q:v', '60',
        '-loop', '0',
        '-r', str(fps),
        '-t', str(duration),
        out_path
    ])
    
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300, **get_subprocess_kwargs())
        return out_path
    except subprocess.TimeoutExpired:
        logger.error("Failed to generate WebP grid: timeout expired")
        return None
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to generate WebP grid: {e.stderr.decode('utf-8', errors='ignore')}")
        return None

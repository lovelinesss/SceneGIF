"""
Utility functions for SceneGIF backend.
"""
import os
import re
import shutil
import subprocess
import platform
import logging
from typing import Optional
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)

# Hide console window on Windows
if platform.system() == "Windows":
    CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
else:
    CREATE_NO_WINDOW = 0


def sanitize_filename(name: str) -> str:
    """
    Sanitize a filename by removing or replacing unsafe characters.
    Preserves Chinese characters and spaces (spaces replaced with underscores).
    """
    # Replace spaces with underscores
    name = name.replace(" ", "_")
    # Remove characters that are truly unsafe for filenames
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    # Strip leading/trailing dots and spaces
    name = name.strip(". ")
    
    # 纯数字判断（抖音下载的无意义长串数字）
    if name.isdigit() or (name.startswith("v") and name[1:].isdigit()):
        name = "分析视频"
    
    # 超长截断（限制在 15 个字符）
    if len(name) > 15:
        name = name[:15] + "..."
        
    return name or "video"


def make_output_dir(video_filename: str, output_root: str = None, unique_hint: str = "") -> str:
    """
    Create a collision-safe output directory for this job.
    Format: <video_name>_分镜GIF (appending a short unique suffix if the folder
    already exists or the stem is a generic pure-digit ID like 001.mp4).
    """
    stem = Path(video_filename).stem
    safe_stem = sanitize_filename(stem)
    is_generic_digits = stem.isdigit() or (stem.startswith("v") and stem[1:].isdigit())
    folder_name = f"{safe_stem}_分镜GIF"

    if output_root and output_root.strip():
        root = Path(output_root.strip())
    else:
        import sys
        env_root = os.environ.get("SCENEGIF_APP_ROOT")
        if env_root:
            root = Path(env_root) / "data" / "outputs"
        elif getattr(sys, "frozen", False):
            root = Path(sys.executable).parent / "data" / "outputs"
        else:
            root = Path(__file__).parent.parent / "data" / "outputs"

    clean_hint = re.sub(r"[^0-9A-Za-z]+", "", str(unique_hint or ""))[:6]
    output_dir = root / folder_name
    if clean_hint and (is_generic_digits or output_dir.exists()):
        output_dir = root / f"{safe_stem}_{clean_hint}_分镜GIF"
    elif output_dir.exists() and is_generic_digits:
        import uuid
        output_dir = root / f"{safe_stem}_{uuid.uuid4().hex[:6]}_分镜GIF"

    output_dir.mkdir(parents=True, exist_ok=True)
    return str(output_dir)


def get_ffmpeg_path() -> str:
    """Get the FFmpeg executable path."""
    import sys
    import os
    exe_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
        for cand in [
            os.path.join(base_dir, 'bin', exe_name),
            os.path.join(base_dir, '_internal', 'bin', exe_name),
            os.path.join(getattr(sys, '_MEIPASS', ''), 'bin', exe_name)
        ]:
            if cand and os.path.exists(cand):
                return cand

    # Check project-relative bin directory (Windows portable) ONLY on Windows!
    if sys.platform == "win32":
        project_bin = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bin', 'ffmpeg.exe'))
        if os.path.exists(project_bin):
            return project_bin
            
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        # Fallbacks for macOS GUI launches where PATH might be missing Homebrew
        for fallback in ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"]:
            if os.path.exists(fallback):
                return fallback
        raise RuntimeError("FFmpeg not found. Please install FFmpeg and add it to your PATH.")
    return ffmpeg


def get_ffprobe_path() -> str:
    """Get the FFprobe executable path."""
    import sys
    import os
    exe_name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
    
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
        for cand in [
            os.path.join(base_dir, 'bin', exe_name),
            os.path.join(base_dir, '_internal', 'bin', exe_name),
            os.path.join(getattr(sys, '_MEIPASS', ''), 'bin', exe_name)
        ]:
            if cand and os.path.exists(cand):
                return cand

    if sys.platform == "win32":
        project_bin = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bin', 'ffprobe.exe'))
        if os.path.exists(project_bin):
            return project_bin
            
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        for fallback in ["/opt/homebrew/bin/ffprobe", "/usr/local/bin/ffprobe"]:
            if os.path.exists(fallback):
                return fallback
        return "ffprobe"
    return ffprobe


def get_cjxl_path() -> Optional[str]:
    """Get the cjxl (JPEG XL encoder) executable path on macOS."""
    import sys
    if sys.platform != "darwin":
        return None
    cjxl = shutil.which("cjxl")
    if cjxl:
        return cjxl
    for fallback in ["/opt/homebrew/bin/cjxl", "/usr/local/bin/cjxl"]:
        if os.path.exists(fallback):
            return fallback
    return None


def convert_jxl_to_jpeg(jxl_path: str, jpeg_out_path: str) -> bool:
    """Convert a JXL image to JPEG on macOS using native sips tool, or FFmpeg fallback."""
    import sys
    if not os.path.exists(jxl_path):
        return False
    try:
        if sys.platform == "darwin":
            res = subprocess.run(
                ["sips", "-s", "format", "jpeg", str(jxl_path), "--out", str(jpeg_out_path)],
                capture_output=True,
                timeout=10,
                **get_subprocess_kwargs()
            )
            if res.returncode == 0 and os.path.exists(jpeg_out_path):
                return True
        ffmpeg = get_ffmpeg_path()
        res = subprocess.run(
            [ffmpeg, "-y", "-i", str(jxl_path), "-vframes", "1", "-q:v", "2", str(jpeg_out_path)],
            capture_output=True,
            timeout=10,
            **get_subprocess_kwargs()
        )
        return res.returncode == 0 and os.path.exists(jpeg_out_path)
    except Exception as e:
        logger.warning(f"Failed to convert JXL to JPEG: {e}")
        return False


def check_ffmpeg() -> bool:
    """Check if FFmpeg is available in PATH or common locations."""
    try:
        get_ffmpeg_path()
        return True
    except RuntimeError:
        return False


def open_folder(path: str) -> bool:
    """Open a folder in the OS file manager."""
    try:
        system = platform.system()
        if system == "Windows":
            os.startfile(path)
        elif system == "Darwin":
            subprocess.Popen(["open", path], **get_subprocess_kwargs())
        else:
            subprocess.Popen(["xdg-open", path], **get_subprocess_kwargs())
        return True
    except Exception as e:
        print(f"Failed to open folder: {e}")
        return False


def reveal_in_file_manager(path: str) -> bool:
    """Open parent folder in the OS file manager with the target file/folder highlighted for drag-and-drop."""
    try:
        target = os.path.normpath(os.path.abspath(path))
        system = platform.system()
        if system == "Windows":
            # explorer /select,"<path>" opens parent directory and selects the folder itself
            subprocess.Popen(f'explorer /select,"{target}"', shell=False)
        elif system == "Darwin":
            subprocess.Popen(["open", "-R", target], **get_subprocess_kwargs())
        else:
            parent = str(Path(target).parent)
            subprocess.Popen(["xdg-open", parent], **get_subprocess_kwargs())
        return True
    except Exception as e:
        print(f"Failed to reveal in file manager: {e}")
        return open_folder(str(Path(path).parent))


def select_folder() -> str:
    """Open a native OS folder picker dialog and return the selected path."""
    try:
        system = platform.system()
        if system == "Windows":
            # Use PowerShell and System.Windows.Forms to show a folder browser dialog
            script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$f.Description = '请选择输出文件夹'; "
                "$f.ShowNewFolderButton = $true; "
                "if($f.ShowDialog() -eq 'OK'){ $f.SelectedPath }"
            )
            result = subprocess.run(
                ["powershell", "-sta", "-noprofile", "-command", script],
                capture_output=True, text=True, **get_subprocess_kwargs()
            )
            return result.stdout.strip()
        elif system == "Darwin":
            # Use AppleScript on macOS
            script = 'POSIX path of (choose folder with prompt "请选择输出文件夹")'
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True
            )
            return result.stdout.strip()
        else:
            # Fallback for Linux or if no GUI available
            return ""
    except Exception as e:
        print(f"Failed to open folder picker: {e}")
        return ""


def format_time(seconds: float) -> str:
    """Format seconds as HH:MM:SS.mmm"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}"


def ensure_dir(path: str) -> Path:
    """Ensure a directory exists and return it as a Path."""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p

def get_subprocess_kwargs():
    import sys
    import subprocess
    kwargs = {}
    if sys.platform == "win32":
        CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        NORMAL_PRIORITY_CLASS = 0x00000020
        kwargs["creationflags"] = CREATE_NO_WINDOW | NORMAL_PRIORITY_CLASS
    return kwargs


def disable_process_power_throttling(high_priority: bool = False) -> bool:
    """
    Opt out of Windows 11 Efficiency Mode (EcoQoS / Power Throttling) on BOTH the
    process and current worker thread so minimizing SceneGIF or switching to Chrome
    never relegates AI ONNX (PP-OCRv5 / ASR / Qwen3.5) or FFmpeg threads to throttled E-cores.
    Uses explicit 64-bit ctypes argtypes/restype so HANDLEs & pointers are never truncated on x64.
    """
    import sys
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        class POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [
                ("Version", ctypes.c_ulong),
                ("ControlMask", ctypes.c_ulong),
                ("StateMask", ctypes.c_ulong),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        h_proc = kernel32.GetCurrentProcess()
        h_thread = kernel32.GetCurrentThread()

        # ProcessPowerThrottling = 4, ThreadPowerThrottling = 3
        # Version = 1, EXECUTION_SPEED = 0x1, StateMask = 0 (explicitly disable EcoQoS throttling)
        state = POWER_THROTTLING_STATE(Version=1, ControlMask=0x1, StateMask=0x0)

        proc_qos_ok = False
        fn_set_proc = getattr(kernel32, "SetProcessInformation", None)
        if fn_set_proc is not None:
            fn_set_proc.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
            fn_set_proc.restype = ctypes.c_int
            proc_qos_ok = bool(fn_set_proc(h_proc, 4, ctypes.byref(state), ctypes.sizeof(state)))

        thread_qos_ok = False
        fn_set_thread = getattr(kernel32, "SetThreadInformation", None)
        if fn_set_thread is not None:
            fn_set_thread.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
            fn_set_thread.restype = ctypes.c_int
            thread_qos_ok = bool(fn_set_thread(h_thread, 3, ctypes.byref(state), ctypes.sizeof(state)))

        # Use ABOVE_NORMAL during active video/OCR jobs so switching to Chrome/Edge doesn't starve workers
        NORMAL_PRIORITY_CLASS = 0x00000020
        ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel32.SetPriorityClass.restype = ctypes.c_int
        proc_prio_ok = bool(
            kernel32.SetPriorityClass(h_proc, ABOVE_NORMAL_PRIORITY_CLASS if high_priority else NORMAL_PRIORITY_CLASS)
        )

        # Thread priority: THREAD_PRIORITY_ABOVE_NORMAL (1) vs THREAD_PRIORITY_NORMAL (0)
        kernel32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        kernel32.SetThreadPriority.restype = ctypes.c_int
        thread_prio_ok = bool(kernel32.SetThreadPriority(h_thread, 1 if high_priority else 0))

        if high_priority:
            logger.info(
                f"Windows 11 High-Perf QoS active: proc_qos={proc_qos_ok}, thread_qos={thread_qos_ok}, "
                f"proc_prio={proc_prio_ok}, thread_prio={thread_prio_ok}"
            )
        return proc_qos_ok or thread_qos_ok or proc_prio_ok
    except Exception as e:
        logger.debug(f"disable_process_power_throttling skipped: {e}")
        return False


def boost_current_thread_qos(enable: bool = True) -> bool:
    """Disable thread-level EcoQoS & boost priority on worker pool threads (Windows 11)."""
    import sys
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        class POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [
                ("Version", ctypes.c_ulong),
                ("ControlMask", ctypes.c_ulong),
                ("StateMask", ctypes.c_ulong),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        h_thread = kernel32.GetCurrentThread()

        fn_set_thread = getattr(kernel32, "SetThreadInformation", None)
        if fn_set_thread is not None:
            fn_set_thread.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
            fn_set_thread.restype = ctypes.c_int
            state = POWER_THROTTLING_STATE(Version=1, ControlMask=0x1 if enable else 0x0, StateMask=0x0)
            fn_set_thread(h_thread, 3, ctypes.byref(state), ctypes.sizeof(state))

        kernel32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        kernel32.SetThreadPriority.restype = ctypes.c_int
        kernel32.SetThreadPriority(h_thread, 1 if enable else 0)
        return True
    except Exception:
        return False


def begin_active_job_guard():
    """
    Prevent OS background throttling while a video processing job is actively running:
      - Windows: disable process & thread EcoQoS + ABOVE_NORMAL priority + ES_SYSTEM_REQUIRED
      - macOS: inhibit App Nap via NSProcessInfo activity assertion
    """
    import sys
    if sys.platform == "win32":
        disable_process_power_throttling(high_priority=True)
        try:
            import ctypes
            ES_CONTINUOUS = 0x80000000
            ES_SYSTEM_REQUIRED = 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
            return ("win32", True)
        except Exception:
            return ("win32", False)
    elif sys.platform == "darwin":
        try:
            from Foundation import NSProcessInfo  # type: ignore
            # NSActivityUserInitiatedAllowingIdleSystemSleep (0x00FFFFFF) prevents App Nap throttling
            token = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
                0x00FFFFFF, "SceneGIF active video processing"
            )
            return ("darwin", token)
        except Exception:
            return None
    return None


def end_active_job_guard(guard_token):
    """Release OS background-boost assertion after job completion or cancellation."""
    if not guard_token:
        return
    try:
        kind, payload = guard_token
        if kind == "win32":
            disable_process_power_throttling(high_priority=False)
            if payload:
                import ctypes
                ES_CONTINUOUS = 0x80000000
                ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        elif kind == "darwin" and payload is not None:
            from Foundation import NSProcessInfo  # type: ignore
            NSProcessInfo.processInfo().endActivity_(payload)
    except Exception:
        pass


def detect_system_dark_mode() -> bool:
    """Detect current OS system appearance (Dark vs Light) natively on Windows & macOS."""
    import sys
    try:
        if sys.platform == "win32":
            import winreg
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                # AppsUseLightTheme: 0 = Dark Mode, 1 = Light Mode
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        elif sys.platform == "darwin":
            # Read live effective appearance (handles both manual Dark Mode & macOS Auto schedule)
            res = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0 and "dark" in (res.stdout or "").lower():
                return True
            try:
                from AppKit import NSApplication  # type: ignore
                app = NSApplication.sharedApplication()
                if app is not None:
                    eff = str(app.effectiveAppearance().name() or "")
                    return "dark" in eff.lower()
            except Exception:
                pass
    except Exception:
        pass
    return False


_CACHED_HARDWARE_PROFILE = None


def _detect_total_ram_gb() -> float:
    """Detect total physical RAM in GB using native OS APIs (zero external deps)."""
    import sys
    try:
        if sys.platform == "win32":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 1)
        elif sys.platform == "darwin":
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], timeout=3)
            return round(int(out.strip()) / (1024 ** 3), 1)
        else:
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return round(kb / (1024 ** 2), 1)
    except Exception:
        pass
    return 16.0


def get_system_hardware_profile() -> dict:
    """
    Detect machine RAM & CPU once and compute optimal adaptive performance tiers:
      - low (<= 9 GB RAM): aggressive staggered model unloading, 30s idle cleanup, conservative threads
      - balanced (10 - 20 GB RAM): stagger heavy conflicts before Qwen3-ASR, 3m idle cleanup, physical-core threads
      - high (>= 21 GB RAM): keep AI models warm across batch jobs, 10m idle cleanup, max throughput threads
    """
    global _CACHED_HARDWARE_PROFILE
    if _CACHED_HARDWARE_PROFILE is not None:
        return _CACHED_HARDWARE_PROFILE

    ram_gb = _detect_total_ram_gb()
    cpu_count = max(2, int(os.cpu_count() or 4))
    phys_est = max(2, cpu_count // 2)

    if ram_gb <= 9.0:
        tier = "low"
        tier_label = "省内存档"
        ai_threads = max(2, min(4, phys_est))
        referee_threads = max(2, min(3, ai_threads))
        ffmpeg_workers = 2
        idle_unload_sec = 30.0
        stagger_mode = "aggressive"  # unload OCR + referee + CLIP before Qwen3-ASR
    elif ram_gb >= 21.0:
        tier = "high"
        tier_label = "高性能档"
        ai_threads = max(4, min(8, phys_est))
        referee_threads = max(2, min(4, ai_threads))
        ffmpeg_workers = max(2, min(4, cpu_count // 4))
        idle_unload_sec = 600.0
        stagger_mode = "warm"  # keep models warm across consecutive batch jobs
    else:
        tier = "balanced"
        tier_label = "均衡档"
        ai_threads = max(3, min(6, phys_est))
        referee_threads = max(2, min(4, ai_threads))
        ffmpeg_workers = 3 if cpu_count >= 8 else 2
        idle_unload_sec = 180.0
        stagger_mode = "balanced"  # unload stale referee + CLIP before Qwen3-ASR

    _CACHED_HARDWARE_PROFILE = {
        "ram_gb": ram_gb,
        "cpu_count": cpu_count,
        "tier": tier,
        "tier_label": tier_label,
        "ai_threads": ai_threads,
        "referee_threads": referee_threads,
        "ffmpeg_workers": ffmpeg_workers,
        "idle_unload_sec": idle_unload_sec,
        "stagger_mode": stagger_mode,
    }
    logger.info(
        f"Hardware profile detected: {tier_label} ({ram_gb}GB RAM, {cpu_count} CPUs -> "
        f"ai_threads={ai_threads}, referee_threads={referee_threads}, ffmpeg_workers={ffmpeg_workers}, "
        f"stagger={stagger_mode}, idle_unload={idle_unload_sec}s)"
    )
    return _CACHED_HARDWARE_PROFILE


def get_report_filename(video_filename: str, suffix: str) -> str:
    from pathlib import Path
    import re
    stem = Path(video_filename).stem
    # If purely digits
    if stem.isdigit():
        stem = f"视频_{stem}"
    # Truncate if too long (max 15 chars)
    # Actually, counting characters, python len() is fine for chinese
    if len(stem) > 15:
        stem = stem[:15] + "..."
    return f"{stem}_{suffix}"



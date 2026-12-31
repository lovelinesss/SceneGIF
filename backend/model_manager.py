"""
SceneGIF AI Model Manager (Domestic-Mirror First, On-Demand Download & Upgrade).

Enables lightweight "no-model" SceneGIF distributions (~120 MB) where users can
download, upgrade, repair, or remove local AI models directly inside the app
with automatic domestic Chinese mirror priority (ModelScope, hf-mirror, gh-proxy),
HTTP Range resume, real-time progress/speed reporting, and legacy model cleanup.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import ssl
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def _get_app_root_dir() -> Path:
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        return Path(env_root)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_models_root() -> Path:
    """Return writable `models/` directory across dev, hot-update, and frozen Lite builds."""
    p = _get_app_root_dir() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_llama_bin_dir() -> Path:
    """Return writable `bin/llama/` directory for portable llama-server GPU runtime."""
    p = _get_app_root_dir() / "bin" / "llama"
    return p


_LLAMA_CPP_RELEASE_TAG = "b13664"


def _get_platform_llama_archive() -> Optional[Tuple[str, str, int]]:
    """
    Return `(archive_filename, archive_kind, approx_mb)` for current OS/arch,
    or `None` on unsupported architectures (e.g. legacy Intel macOS x86_64).
    """
    mach = (platform.machine() or "").lower()
    is_arm = mach in ("arm64", "aarch64")
    if sys.platform == "darwin":
        if is_arm:
            return (f"llama-{_LLAMA_CPP_RELEASE_TAG}-bin-macos-arm64.tar.gz", "tar.gz", 18)
        return None
    if sys.platform == "win32":
        if is_arm:
            return (f"llama-{_LLAMA_CPP_RELEASE_TAG}-bin-win-vulkan-arm64.zip", "zip", 20)
        return (f"llama-{_LLAMA_CPP_RELEASE_TAG}-bin-win-vulkan-x64.zip", "zip", 30)
    return None


def _is_llama_gpu_supported_host() -> bool:
    return _get_platform_llama_archive() is not None


def _is_llama_bin_installed() -> bool:
    exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    bin_dir = get_llama_bin_dir()
    if (bin_dir / exe_name).is_file():
        return True
    try:
        from .local_qwen35_gpu import get_llama_server_bin
        return get_llama_server_bin() is not None
    except Exception:
        return False


def _is_mac_llama_runtime_file(fname: str) -> bool:
    if fname == "llama-server":
        return True
    if not fname.endswith(".dylib"):
        return False
    return fname.startswith((
        "libllama-server-impl",
        "libllama-common",
        "libmtmd",
        "libllama.1",
        "libllama.dylib",
        "libggml",
    ))


def _extract_llama_runtime(archive_path: Path, archive_kind: str, dest_dir: Path):
    """Safely extract ONLY llama-server and its minimal GPU runtime libraries into `bin/llama/`."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"

    if archive_kind == "tar.gz":
        with tarfile.open(archive_path, "r:gz") as tf:
            # First extract regular files, then create symlinks
            symlinks: List[Tuple[str, str]] = []
            for m in tf.getmembers():
                base = os.path.basename(m.name)
                if not base or not _is_mac_llama_runtime_file(base):
                    continue
                target = dest_dir / base
                if m.issym() or m.islnk():
                    link_base = os.path.basename(m.linkname)
                    if link_base:
                        symlinks.append((base, link_base))
                elif m.isfile():
                    f_src = tf.extractfile(m)
                    if f_src is None:
                        continue
                    tmp = dest_dir / f".{base}.tmp"
                    with open(tmp, "wb") as f_out:
                        shutil.copyfileobj(f_src, f_out)
                    os.chmod(tmp, 0o755)
                    tmp.replace(target)
            for base, link_base in symlinks:
                target = dest_dir / base
                try:
                    if target.exists() or target.is_symlink():
                        target.unlink()
                    os.symlink(link_base, target)
                except Exception as sym_err:
                    logger.debug(f"Skip symlink {base} -> {link_base}: {sym_err}")
    elif archive_kind == "zip":
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                base = os.path.basename(info.filename)
                low = base.lower()
                if not base or not (low == "llama-server.exe" or low.endswith(".dll")):
                    continue
                target = dest_dir / base
                tmp = dest_dir / f".{base}.tmp"
                with zf.open(info, "r") as f_src, open(tmp, "wb") as f_out:
                    shutil.copyfileobj(f_src, f_out)
                tmp.replace(target)

    if not (dest_dir / exe_name).is_file():
        raise RuntimeError(f"GPU 推理引擎解压后缺少核心文件：{exe_name}")


LEGACY_MODEL_DIRS = (
    "text_referee_llm",
    "chinese-clip-vit-base-patch16",
    "qwen3.5-0.8b-gguf",
    *(("qwen3.5-0.8b-onnx",) if _is_llama_gpu_supported_host() else ()),
)

_VISION_CORE_MODEL: Dict[str, Any] = (
    {
        "id": "visionpsy2-850m-gguf",
        "dir_name": "visionpsy2-850m-gguf",
        "group": "vision_core",
        "name": "VisionPsy2-850M 视觉打标与纠错",
        "badge": "核心 · 550MB",
        "category": "vision_gpu",
        "recommended": True,
        "requires_llama_bin": True,
        "size_mb": 550,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "画面打标、特效识别与字幕纠错（Apple Metal / Windows Vulkan GPU 加速）。",
        "required_files": [
            "VisionPsy2-850M-q4_k_m-imat.gguf",
            "mmproj-VisionPsy2-850M-q8.gguf",
        ],
        "download_type": "gguf_gpu_bundle",
        "mirrors": [
            ("国内源 (hf-mirror)", "https://hf-mirror.com/qvac/VisionPsy2-850M-GGUF/resolve/main/{path}"),
            ("海外原站 (HuggingFace)", "https://huggingface.co/qvac/VisionPsy2-850M-GGUF/resolve/main/{path}"),
        ],
        "files": [
            "mmproj-VisionPsy2-850M-q8.gguf",
            "VisionPsy2-850M-q4_k_m-imat.gguf",
        ],
    }
    if _is_llama_gpu_supported_host()
    else {
        "id": "qwen3.5-0.8b-onnx",
        "dir_name": "qwen3.5-0.8b-onnx",
        "group": "vision_core",
        "name": "Qwen3.5-0.8B 视觉打标与纠错 (CPU)",
        "badge": "核心 · 725MB",
        "category": "vision_llm",
        "recommended": True,
        "size_mb": 725,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "离线画面打标与字幕纠错（CPU 兼容版，适配老款设备）。",
        "required_files": [
            "tokenizer.json",
            "onnx/embed_tokens_q4.onnx",
            "onnx/embed_tokens_q4.onnx_data",
            "onnx/vision_encoder_q4.onnx",
            "onnx/vision_encoder_q4.onnx_data",
            "onnx/decoder_model_merged_q4.onnx",
            "onnx/decoder_model_merged_q4.onnx_data",
        ],
        "download_type": "files",
        "mirrors": [
            ("国内源 (hf-mirror)", "https://hf-mirror.com/onnx-community/Qwen3.5-0.8B-ONNX-OPT/resolve/main/{path}"),
            ("海外原站 (HuggingFace)", "https://huggingface.co/onnx-community/Qwen3.5-0.8B-ONNX-OPT/resolve/main/{path}"),
        ],
        "files": [
            "config.json",
            "preprocessor_config.json",
            "processor_config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "chat_template.jinja",
            "onnx/embed_tokens_q4.onnx",
            "onnx/embed_tokens_q4.onnx_data",
            "onnx/vision_encoder_q4.onnx",
            "onnx/vision_encoder_q4.onnx_data",
            "onnx/decoder_model_merged_q4.onnx",
            "onnx/decoder_model_merged_q4.onnx_data",
        ],
    }
)


MODEL_CATALOG: List[Dict[str, Any]] = [
    _VISION_CORE_MODEL,
    {
        "id": "sherpa-onnx-qwen3-asr-0.6B-int8",
        "dir_name": "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25",
        "name": "Qwen3-ASR 0.6B 语音识别",
        "badge": "核心 · 941MB",
        "category": "asr",
        "recommended": True,
        "size_mb": 941,
        "mirror_label": "国内代理 (gh-proxy)",
        "description": "离线高精度语音转文字，支持普通话、方言、中英混说与强 BGM 场景。",
        "required_files": [
            "conv_frontend.onnx",
            "encoder.int8.onnx",
            "decoder.int8.onnx",
            "tokenizer/vocab.json",
        ],
        "download_type": "tar.bz2",
        "archive_name": "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2",
        "mirrors": [
            ("国内代理 (gh-proxy)", "https://gh-proxy.com/https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2"),
            ("海外原站 (GitHub)", "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2"),
        ],
    },
    {
        "id": "transnetv2-onnx",
        "dir_name": "transnetv2-onnx",
        "name": "TransNetV2 AI 精准切镜",
        "badge": "核心 · 30MB",
        "category": "scene_detect",
        "recommended": True,
        "size_mb": 30,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "深度镜头切分，过滤礼花/闪光等特效误切并补抓细微硬切。",
        "required_files": [
            "transnetv2.onnx",
        ],
        "download_type": "files",
        "mirrors": [
            ("国内源 (hf-mirror)", "https://hf-mirror.com/elya5/transnetv2/resolve/main/{path}"),
            ("海外原站 (HuggingFace)", "https://huggingface.co/elya5/transnetv2/resolve/main/{path}"),
        ],
        "files": [
            "transnetv2.onnx",
        ],
    },
    {
        "id": "ocr-ppocrv5",
        "dir_name": "ocr",
        "name": "PP-OCRv6 硬字幕识别",
        "badge": "核心 · 22MB",
        "category": "ocr",
        "recommended": True,
        "size_mb": 22,
        "mirror_label": "阿里魔搭 (ModelScope)",
        "description": "高速离线识别画面花字与硬字幕，辅助双轨校对口播文案。",
        "required_files": [
            "PP-OCRv6_det_tiny.onnx",
            "PP-OCRv6_rec_small.onnx",
        ],
        "download_type": "mapped_files",
        "mapped_files": [
            (
                "PP-OCRv6_det_tiny.onnx",
                [
                    ("阿里魔搭 (ModelScope)", "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/master/onnx/PP-OCRv6/det/PP-OCRv6_det_tiny.onnx"),
                    ("国内源 (hf-mirror)", "https://hf-mirror.com/RapidAI/RapidOCR/resolve/main/onnx/PP-OCRv6/det/PP-OCRv6_det_tiny.onnx"),
                ],
            ),
            (
                "PP-OCRv6_rec_small.onnx",
                [
                    ("阿里魔搭 (ModelScope)", "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/master/onnx/PP-OCRv6/rec/PP-OCRv6_rec_small.onnx"),
                    ("国内源 (hf-mirror)", "https://hf-mirror.com/RapidAI/RapidOCR/resolve/main/onnx/PP-OCRv6/rec/PP-OCRv6_rec_small.onnx"),
                ],
            ),
        ],
    },
    {
        "id": "yamnet-audio-cls",
        "dir_name": "audio_cls",
        "name": "YAMNet 音轨场景分类",
        "badge": "核心 · 15MB",
        "category": "audio_cls",
        "recommended": True,
        "size_mb": 15,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "自动区分口播与纯音乐，纯音乐镜头跳过语音识别避免乱码。",
        "required_files": [
            "yamnet.onnx",
            "yamnet_class_map.csv",
        ],
        "download_type": "files",
        "mirrors": [
            ("国内源 (hf-mirror)", "https://hf-mirror.com/zeropointnine/yamnet-onnx/resolve/main/{path}"),
            ("海外原站 (HuggingFace)", "https://huggingface.co/zeropointnine/yamnet-onnx/resolve/main/{path}"),
        ],
        "files": [
            "yamnet.onnx",
            "yamnet_class_map.csv",
        ],
    },
]

_CATALOG_BY_ID = {m["id"]: m for m in MODEL_CATALOG}
_STATE_LOCK = threading.Lock()
_DOWNLOAD_STATES: Dict[str, Dict[str, Any]] = {}
_CANCEL_FLAGS: Dict[str, threading.Event] = {}


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except Exception:
                pass
    return total


def _candidate_models_roots() -> List[Path]:
    """Return writable `models/` plus frozen read-only bundled `_internal/models` & `_MEIPASS/models`."""
    roots: List[Path] = [get_models_root()]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.append(exe_dir / "models")
        roots.append(exe_dir / "_internal" / "models")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass) / "models")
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


def _locate_installed_model_dir(spec: Dict[str, Any]) -> Optional[Path]:
    req_files = spec.get("required_files", [])
    for mroot in _candidate_models_roots():
        model_dir = mroot / spec["dir_name"]
        if not model_dir.exists():
            continue
        ok = True
        for rel in req_files:
            f = model_dir / rel
            if not f.exists() or f.stat().st_size <= 0:
                ok = False
                break
        if ok:
            return model_dir
    return None


def _is_model_installed(spec: Dict[str, Any]) -> bool:
    if _locate_installed_model_dir(spec) is None:
        return False
    if spec.get("requires_llama_bin") and not _is_llama_bin_installed():
        return False
    return True


def _is_paraformer_installed() -> bool:
    for mroot in _candidate_models_roots():
        pdir = mroot / "sherpa-onnx-paraformer-zh-2023-09-14"
        if (pdir / "model.int8.onnx").is_file() and (pdir / "tokens.txt").is_file():
            return True
    return False


def _get_safe_legacy_dirs() -> List[str]:
    """
    Only offer old Qwen3.5 vision folders for cleanup when the active core vision model
    (VisionPsy2-850M) is already installed, preventing deletion of the sole fallback vision model.
    """
    vision_core_ready = any(
        _is_model_installed(m) for m in MODEL_CATALOG if m.get("group") == "vision_core"
    )
    allowed: List[str] = []
    for name in LEGACY_MODEL_DIRS:
        if name in ("qwen3.5-0.8b-gguf", "qwen3.5-0.8b-onnx") and not vision_core_ready:
            continue
        allowed.append(name)
    return allowed


def _get_legacy_info() -> Dict[str, Any]:
    root = get_models_root()
    found: List[Dict[str, Any]] = []
    total_bytes = 0
    for name in _get_safe_legacy_dirs():
        p = root / name
        if p.exists():
            sz = _dir_size_bytes(p)
            total_bytes += sz
            found.append({"name": name, "size_mb": round(sz / (1024 * 1024), 1)})
    return {"items": found, "total_mb": round(total_bytes / (1024 * 1024), 1)}


def get_models_status() -> Dict[str, Any]:
    root = get_models_root()
    items: List[Dict[str, Any]] = []
    total_installed_bytes = 0
    missing_recommended = 0
    has_any_asr = False

    with _STATE_LOCK:
        states_snap = {k: dict(v) for k, v in _DOWNLOAD_STATES.items()}

    # Pre-compute installed status & mutually-satisfying groups (e.g. GPU vs CPU "二选一")
    installed_map = {spec["id"]: _is_model_installed(spec) for spec in MODEL_CATALOG}
    satisfied_groups = {
        spec["group"]
        for spec in MODEL_CATALOG
        if spec.get("group") and installed_map.get(spec["id"])
    }
    counted_missing_groups = set()

    for spec in MODEL_CATALOG:
        mid = spec["id"]
        grp = spec.get("group") or ""
        found_dir = _locate_installed_model_dir(spec)
        mdir = found_dir if found_dir is not None else (root / spec["dir_name"])
        installed = installed_map[mid]
        group_satisfied = bool(grp and grp in satisfied_groups)
        disk_bytes = _dir_size_bytes(mdir) if mdir.exists() else 0
        if spec.get("requires_llama_bin"):
            llama_dir = get_llama_bin_dir()
            if llama_dir.exists():
                disk_bytes += _dir_size_bytes(llama_dir)
        if installed:
            total_installed_bytes += disk_bytes
            if spec["category"] == "asr":
                has_any_asr = True
        elif spec.get("recommended"):
            if grp:
                if not group_satisfied and grp not in counted_missing_groups:
                    missing_recommended += 1
                    counted_missing_groups.add(grp)
            else:
                missing_recommended += 1

        dl = states_snap.get(mid, {"status": "idle", "percent": 0})
        if installed and dl.get("status") not in ("downloading", "extracting"):
            dl = {"status": "installed", "percent": 100}

        items.append({
            "id": mid,
            "group": grp,
            "group_satisfied": group_satisfied,
            "name": spec["name"],
            "badge": spec["badge"],
            "category": spec["category"],
            "recommended": bool(spec.get("recommended")),
            "size_mb": spec["size_mb"],
            "disk_mb": round(disk_bytes / (1024 * 1024), 1),
            "mirror_label": spec["mirror_label"],
            "description": spec["description"],
            "installed": installed,
            "download": dl,
        })

    legacy = _get_legacy_info()
    return {
        "models_dir": str(root),
        "total_disk_mb": round(total_installed_bytes / (1024 * 1024), 1),
        "missing_recommended": missing_recommended,
        "has_any_asr": has_any_asr,
        "paraformer_installed": _is_paraformer_installed(),
        "models": items,
        "legacy": legacy,
    }


def _set_state(mid: str, **kwargs):
    with _STATE_LOCK:
        st = _DOWNLOAD_STATES.setdefault(mid, {"status": "idle", "percent": 0})
        st.update(kwargs)


def _download_file_with_resume(
    urls_with_labels: List[tuple],
    dest_path: Path,
    mid: str,
    cancel_ev: threading.Event,
    base_bytes: int,
    est_total_bytes: int,
    file_label: str,
) -> int:
    """Download a single file with HTTP Range resume and automatic mirror failover."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    if dest_path.exists() and dest_path.stat().st_size > 0:
        return dest_path.stat().st_size

    ctx = ssl._create_unverified_context()
    last_err: Optional[Exception] = None

    for mirror_name, url in urls_with_labels:
        if cancel_ev.is_set():
            raise InterruptedError("已取消下载")
        existing_size = part_path.stat().st_size if part_path.exists() else 0
        headers = {"User-Agent": "SceneGIF/1.0"}
        if existing_size > 0:
            headers["Range"] = f"bytes={existing_size}-"

        try:
            _set_state(
                mid,
                status="downloading",
                mirror_used=mirror_name,
                current_file=file_label,
                error="",
            )
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=25, context=ctx) as resp:
                status_code = getattr(resp, "status", 200)
                if status_code == 200 and existing_size > 0:
                    # Server ignored Range; restart cleanly
                    existing_size = 0
                    mode = "wb"
                elif status_code == 206:
                    mode = "ab"
                else:
                    mode = "wb"

                cl = resp.headers.get("Content-Length")
                file_total = (int(cl) + existing_size) if (cl and cl.isdigit()) else 0
                eff_total = max(est_total_bytes, base_bytes + file_total, 1)

                downloaded_file = existing_size
                t_last = time.time()
                bytes_last = downloaded_file

                with open(part_path, mode) as f_out:
                    while True:
                        if cancel_ev.is_set():
                            raise InterruptedError("已取消下载")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f_out.write(chunk)
                        downloaded_file += len(chunk)

                        now = time.time()
                        if now - t_last >= 0.35:
                            dt = max(now - t_last, 0.05)
                            speed_mbps = (downloaded_file - bytes_last) / dt / (1024 * 1024)
                            cur_total_done = base_bytes + downloaded_file
                            pct = min(99.0, round(cur_total_done * 100.0 / eff_total, 1))
                            _set_state(
                                mid,
                                status="downloading",
                                percent=pct,
                                downloaded_mb=round(cur_total_done / (1024 * 1024), 1),
                                total_mb=round(eff_total / (1024 * 1024), 1),
                                speed_mbps=round(speed_mbps, 2),
                                mirror_used=mirror_name,
                                current_file=file_label,
                            )
                            t_last = now
                            bytes_last = downloaded_file

                if file_total > 0 and downloaded_file < file_total:
                    raise IOError(f"文件未完整下载 ({downloaded_file}/{file_total})")

            part_path.replace(dest_path)
            return dest_path.stat().st_size
        except InterruptedError:
            raise
        except Exception as e:
            last_err = e
            logger.warning(f"[ModelManager] Mirror {mirror_name} failed for {file_label}: {e}")
            continue

    raise RuntimeError(f"所有镜像源均下载失败（{file_label}）：{last_err}")


def _run_download_worker(mid: str):
    spec = _CATALOG_BY_ID.get(mid)
    if not spec:
        return
    cancel_ev = _CANCEL_FLAGS[mid]
    root = get_models_root()
    target_dir = root / spec["dir_name"]
    est_total_bytes = int(spec["size_mb"] * 1024 * 1024)

    try:
        _set_state(
            mid,
            status="downloading",
            percent=0.5,
            downloaded_mb=0.0,
            total_mb=spec["size_mb"],
            speed_mbps=0.0,
            error="",
        )
        dtype = spec["download_type"]

        if dtype == "files":
            target_dir.mkdir(parents=True, exist_ok=True)
            acc = 0
            for rel in spec["files"]:
                urls = [(m_name, tmpl.format(path=rel)) for m_name, tmpl in spec["mirrors"]]
                acc += _download_file_with_resume(
                    urls, target_dir / rel, mid, cancel_ev, acc, est_total_bytes, os.path.basename(rel)
                )

        elif dtype == "mapped_files":
            target_dir.mkdir(parents=True, exist_ok=True)
            acc = 0
            for rel, urls in spec["mapped_files"]:
                acc += _download_file_with_resume(
                    urls, target_dir / rel, mid, cancel_ev, acc, est_total_bytes, os.path.basename(rel)
                )

        elif dtype == "gguf_gpu_bundle":
            target_dir.mkdir(parents=True, exist_ok=True)
            acc = 0
            # Step 1: Download & extract portable llama-server GPU runtime if missing
            if spec.get("requires_llama_bin") and not _is_llama_bin_installed():
                arch_info = _get_platform_llama_archive()
                if arch_info is None:
                    raise RuntimeError("当前设备架构暂不支持便携 GPU 加速（支持 Apple Silicon M 系列与 Windows x64/ARM64），请继续使用 ONNX CPU 版本。")
                arc_name, arc_kind, _ = arch_info
                gh_url = f"https://github.com/ggml-org/llama.cpp/releases/download/{_LLAMA_CPP_RELEASE_TAG}/{arc_name}"
                bin_mirrors = [
                    ("国内代理 (gh-proxy)", f"https://gh-proxy.com/{gh_url}"),
                    ("海外原站 (GitHub)", gh_url),
                ]
                arc_path = root / arc_name
                acc += _download_file_with_resume(
                    bin_mirrors, arc_path, mid, cancel_ev, acc, est_total_bytes, f"GPU 引擎 ({arc_name})"
                )
                if cancel_ev.is_set():
                    raise InterruptedError("已取消下载")
                _set_state(mid, status="extracting", percent=max(3.0, round(acc * 100.0 / max(est_total_bytes, 1), 1)), speed_mbps=0.0, current_file="正在部署便携 GPU 引擎...")
                _extract_llama_runtime(arc_path, arc_kind, get_llama_bin_dir())
                try:
                    arc_path.unlink(missing_ok=True)
                except Exception:
                    pass

            # Step 2: Download GGUF weights + multimodal projector
            for rel in spec["files"]:
                urls = [(m_name, tmpl.format(path=rel)) for m_name, tmpl in spec["mirrors"]]
                acc += _download_file_with_resume(
                    urls, target_dir / rel, mid, cancel_ev, acc, est_total_bytes, os.path.basename(rel)
                )

            try:
                from .local_qwen35_gpu import reset_qwen35_gpu_engine
                reset_qwen35_gpu_engine()
            except Exception:
                pass
            try:
                from .text_referee import unload_referee_model
                unload_referee_model()
            except Exception:
                pass

        elif dtype == "tar.bz2":
            archive_path = root / spec["archive_name"]
            _download_file_with_resume(
                spec["mirrors"], archive_path, mid, cancel_ev, 0, est_total_bytes, spec["archive_name"]
            )
            if cancel_ev.is_set():
                raise InterruptedError("已取消下载")
            _set_state(mid, status="extracting", percent=96.0, speed_mbps=0.0, current_file="正在解压模型包...")
            with tarfile.open(archive_path, "r:bz2") as tf:
                tf.extractall(path=root)
            try:
                archive_path.unlink(missing_ok=True)
            except Exception:
                pass

        if not _is_model_installed(spec):
            raise RuntimeError("模型文件校验不完整，请点击重试")

        if spec.get("group") == "vision_core":
            try:
                from .text_referee import unload_referee_model
                unload_referee_model()
            except Exception:
                pass

        _set_state(
            mid,
            status="installed",
            percent=100.0,
            speed_mbps=0.0,
            current_file="已就绪",
            error="",
        )
        logger.info(f"[ModelManager] Model {mid} installed successfully at {target_dir}")
    except InterruptedError:
        _set_state(mid, status="idle", percent=0.0, speed_mbps=0.0, current_file="", error="已取消")
    except Exception as e:
        logger.error(f"[ModelManager] Failed downloading {mid}: {e}")
        _set_state(mid, status="error", speed_mbps=0.0, error=str(e))


def start_model_download(model_id: str) -> Dict[str, Any]:
    if model_id not in _CATALOG_BY_ID:
        return {"ok": False, "error": f"未知模型：{model_id}"}
    with _STATE_LOCK:
        cur = _DOWNLOAD_STATES.get(model_id, {})
        if cur.get("status") in ("downloading", "extracting"):
            return {"ok": True, "message": "已在下载中"}
        ev = threading.Event()
        _CANCEL_FLAGS[model_id] = ev
        _DOWNLOAD_STATES[model_id] = {"status": "downloading", "percent": 0.0, "error": ""}

    t = threading.Thread(target=_run_download_worker, args=(model_id,), daemon=True)
    t.start()
    return {"ok": True, "message": "已开始下载"}


def start_download_all_missing(only_recommended: bool = True) -> Dict[str, Any]:
    satisfied_groups = {
        m["group"]
        for m in MODEL_CATALOG
        if m.get("group") and _is_model_installed(m)
    }
    queued_groups = set()
    targets: List[str] = []
    for m in MODEL_CATALOG:
        if _is_model_installed(m):
            continue
        if only_recommended and not m.get("recommended"):
            continue
        grp = m.get("group") or ""
        if grp and (grp in satisfied_groups or grp in queued_groups):
            continue
        if grp:
            queued_groups.add(grp)
        targets.append(m["id"])
    if not targets:
        return {"ok": True, "queued": [], "message": "所有推荐模型均已就绪"}

    def _seq_runner():
        for mid in targets:
            with _STATE_LOCK:
                if _DOWNLOAD_STATES.get(mid, {}).get("status") in ("downloading", "extracting"):
                    continue
                _CANCEL_FLAGS[mid] = threading.Event()
            _run_download_worker(mid)

    threading.Thread(target=_seq_runner, daemon=True).start()
    return {"ok": True, "queued": targets, "message": f"已启动 {len(targets)} 个模型队列下载"}


def cancel_model_download(model_id: str) -> Dict[str, Any]:
    ev = _CANCEL_FLAGS.get(model_id)
    if ev:
        ev.set()
    return {"ok": True}


def delete_model(model_id: str) -> Dict[str, Any]:
    spec = _CATALOG_BY_ID.get(model_id)
    if not spec:
        return {"ok": False, "error": f"未知模型：{model_id}"}
    cancel_model_download(model_id)
    if spec.get("requires_llama_bin"):
        try:
            from .local_qwen35_gpu import reset_qwen35_gpu_engine
            reset_qwen35_gpu_engine()
        except Exception:
            pass
    if model_id in ("qwen3.5-0.8b-onnx", "qwen3.5-0.8b-gguf", "visionpsy2-850m-gguf"):
        try:
            from .text_referee import unload_referee_model
            unload_referee_model()
        except Exception:
            pass
    target_dir = get_models_root() / spec["dir_name"]
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)
    _set_state(model_id, status="idle", percent=0.0, speed_mbps=0.0, current_file="", error="")
    return {"ok": True}


def clean_legacy_models() -> Dict[str, Any]:
    root = get_models_root()
    targets = _get_safe_legacy_dirs()
    # Unload GPU/referee engines first so Windows won't hold file locks on old GGUF/ONNX weights
    if any((root / name).exists() for name in targets):
        try:
            from .local_qwen35_gpu import reset_qwen35_gpu_engine
            reset_qwen35_gpu_engine()
        except Exception:
            pass
        try:
            from .text_referee import unload_referee_model
            unload_referee_model()
        except Exception:
            pass

    freed = 0
    removed: List[str] = []
    failed: List[str] = []
    for name in targets:
        p = root / name
        if p.exists():
            sz_before = _dir_size_bytes(p)
            shutil.rmtree(p, ignore_errors=True)
            if not p.exists():
                freed += sz_before
                removed.append(name)
            else:
                sz_after = _dir_size_bytes(p)
                freed += max(0, sz_before - sz_after)
                failed.append(name)
    return {
        "ok": len(failed) == 0,
        "removed": removed,
        "failed": failed,
        "freed_mb": round(freed / (1024 * 1024), 1),
    }

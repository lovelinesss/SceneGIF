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
import shutil
import ssl
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def get_models_root() -> Path:
    """Return writable `models/` directory across dev, hot-update, and frozen Lite builds."""
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        p = Path(env_root) / "models"
        p.mkdir(parents=True, exist_ok=True)
        return p
    if getattr(sys, "frozen", False):
        p = Path(sys.executable).resolve().parent / "models"
        p.mkdir(parents=True, exist_ok=True)
        return p
    p = Path(__file__).resolve().parent.parent / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


LEGACY_MODEL_DIRS = (
    "text_referee_llm",
    "chinese-clip-vit-base-patch16",
)


MODEL_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "qwen3.5-0.8b-onnx",
        "dir_name": "qwen3.5-0.8b-onnx",
        "name": "Qwen3.5-0.8B 原生多模态",
        "badge": "必装推荐",
        "category": "vision_llm",
        "recommended": True,
        "size_mb": 725,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "一模双用：ASR/OCR 字幕纠错裁判 + 纯本地「画面+文案」双维度 AI 打标。",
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
    },
    {
        "id": "sherpa-onnx-qwen3-asr-0.6B-int8",
        "dir_name": "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25",
        "name": "Qwen3-ASR 0.6B 高精度语音",
        "badge": "主力语音",
        "category": "asr",
        "recommended": True,
        "size_mb": 941,
        "mirror_label": "国内代理 (gh-proxy)",
        "description": "主力离线语音转文字引擎，支持普通话、多地方言、中英混说及强 BGM 场景，识别最准。",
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
        "id": "sherpa-onnx-paraformer-zh",
        "dir_name": "sherpa-onnx-paraformer-zh-2023-09-14",
        "name": "Paraformer-zh 极速轻量语音",
        "badge": "轻量可选",
        "category": "asr",
        "recommended": False,
        "size_mb": 232,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "仅 232 MB 的极速中文语音识别引擎，适合低配电脑或作为 Qwen3-ASR 的快速备用引擎。",
        "required_files": [
            "model.int8.onnx",
            "tokens.txt",
        ],
        "download_type": "files",
        "mirrors": [
            ("国内源 (hf-mirror)", "https://hf-mirror.com/csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14/resolve/main/{path}"),
            ("海外原站 (HuggingFace)", "https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14/resolve/main/{path}"),
        ],
        "files": [
            "model.int8.onnx",
            "tokens.txt",
            "am.mvn",
            "config.yaml",
            "configuration.json",
        ],
    },
    {
        "id": "ocr-ppocrv5",
        "dir_name": "ocr",
        "name": "PP-OCRv5 极速硬字幕识别",
        "badge": "必装推荐",
        "category": "ocr",
        "recommended": True,
        "size_mb": 21,
        "mirror_label": "阿里魔搭 (ModelScope)",
        "description": "轻量版 PP-OCRv5（det_mobile + rec_mobile，仅 21 MB），纯 CPU 提速 5~8 倍且字幕识别精度几乎无损。",
        "required_files": [
            "ch_PP-OCRv5_det_mobile.onnx",
            "ch_PP-OCRv5_rec_mobile.onnx",
        ],
        "download_type": "mapped_files",
        "mapped_files": [
            (
                "ch_PP-OCRv5_det_mobile.onnx",
                [
                    ("阿里魔搭 (ModelScope)", "https://modelscope.cn/models/RapidAI/RapidOCR/resolve/master/onnx/PP-OCRv5/det/ch_PP-OCRv5_det_mobile.onnx"),
                    ("国内源 (hf-mirror)", "https://hf-mirror.com/RapidAI/RapidOCR/resolve/main/onnx/PP-OCRv5/det/ch_PP-OCRv5_det_mobile.onnx"),
                ],
            ),
            (
                "ch_PP-OCRv5_rec_mobile.onnx",
                [
                    ("阿里魔搭 (ModelScope)", "https://modelscope.cn/models/RapidAI/RapidOCR/resolve/master/onnx/PP-OCRv5/rec/ch_PP-OCRv5_rec_mobile.onnx"),
                    ("国内源 (hf-mirror)", "https://hf-mirror.com/RapidAI/RapidOCR/resolve/main/onnx/PP-OCRv5/rec/ch_PP-OCRv5_rec_mobile.onnx"),
                ],
            ),
        ],
    },
    {
        "id": "yamnet-audio-cls",
        "dir_name": "audio_cls",
        "name": "YAMNet 音轨场景分类",
        "badge": "必装推荐",
        "category": "audio_cls",
        "recommended": True,
        "size_mb": 15,
        "mirror_label": "国内源 (hf-mirror)",
        "description": "15 MB 极速音轨检测：自动区分纯唱歌/纯音乐与口播视频，纯音乐跳过乱码识别并提速无字幕 OCR。",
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


def _is_model_installed(spec: Dict[str, Any]) -> bool:
    model_dir = get_models_root() / spec["dir_name"]
    if not model_dir.exists():
        return False
    for rel in spec.get("required_files", []):
        f = model_dir / rel
        if not f.exists() or f.stat().st_size <= 0:
            return False
    return True


def _get_legacy_info() -> Dict[str, Any]:
    root = get_models_root()
    found: List[Dict[str, Any]] = []
    total_bytes = 0
    for name in LEGACY_MODEL_DIRS:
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

    for spec in MODEL_CATALOG:
        mid = spec["id"]
        mdir = root / spec["dir_name"]
        installed = _is_model_installed(spec)
        disk_bytes = _dir_size_bytes(mdir) if mdir.exists() else 0
        if installed:
            total_installed_bytes += disk_bytes
            if spec["category"] == "asr":
                has_any_asr = True
        elif spec.get("recommended"):
            missing_recommended += 1

        dl = states_snap.get(mid, {"status": "idle", "percent": 0})
        if installed and dl.get("status") not in ("downloading", "extracting"):
            dl = {"status": "installed", "percent": 100}

        items.append({
            "id": mid,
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
    targets = [
        m["id"]
        for m in MODEL_CATALOG
        if not _is_model_installed(m) and (not only_recommended or m.get("recommended"))
    ]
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
    target_dir = get_models_root() / spec["dir_name"]
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)
    _set_state(model_id, status="idle", percent=0.0, speed_mbps=0.0, current_file="", error="")
    return {"ok": True}


def clean_legacy_models() -> Dict[str, Any]:
    root = get_models_root()
    freed = 0
    removed: List[str] = []
    for name in LEGACY_MODEL_DIRS:
        p = root / name
        if p.exists():
            freed += _dir_size_bytes(p)
            shutil.rmtree(p, ignore_errors=True)
            removed.append(name)
    return {"ok": True, "removed": removed, "freed_mb": round(freed / (1024 * 1024), 1)}

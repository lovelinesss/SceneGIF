"""
SceneGIF Hot-Update Manager.

Supports:
1. Online check & ~300KB incremental patch download from Gitee (raw + OpenAPI fallback).
2. Offline local .zip patch import (zero internet required).
3. Safe staging, SHA-256 verification, path-traversal guard, Python AST syntax check.
4. Atomic swap into <APP_ROOT>/updates/ with automatic rollback on boot failure.
5. Cross-platform detached restart (Windows frozen .exe, Windows source, macOS/Linux).
"""
import ast
import base64
import concurrent.futures
import hashlib
import json
import logging
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Dual update repository configuration:
# 1) Gitee public update channel (primary for China mainland speed)
# 2) GitHub SceneGIF `updates` branch (automatic failover & international mirror)
DEFAULT_GITEE_OWNER = "lovelinessovo"
DEFAULT_GITEE_REPO = "scenegif-updates"
DEFAULT_GITEE_BRANCH = "master"

DEFAULT_GITHUB_OWNER = "lovelinesss"
DEFAULT_GITHUB_REPO = "SceneGIF"
DEFAULT_GITHUB_BRANCH = "updates"

SOURCE_MANIFEST_URLS: Dict[str, List[str]] = {
    "gitee": [
        f"https://gitee.com/api/v5/repos/{DEFAULT_GITEE_OWNER}/{DEFAULT_GITEE_REPO}/contents/version.json?ref={DEFAULT_GITEE_BRANCH}",
        f"https://gitee.com/{DEFAULT_GITEE_OWNER}/{DEFAULT_GITEE_REPO}/raw/{DEFAULT_GITEE_BRANCH}/version.json",
    ],
    "github": [
        f"https://api.github.com/repos/{DEFAULT_GITHUB_OWNER}/{DEFAULT_GITHUB_REPO}/contents/version.json?ref={DEFAULT_GITHUB_BRANCH}",
        f"https://raw.githubusercontent.com/{DEFAULT_GITHUB_OWNER}/{DEFAULT_GITHUB_REPO}/{DEFAULT_GITHUB_BRANCH}/version.json",
    ],
}

SOURCE_PATCH_URLS: Dict[str, List[str]] = {
    "gitee": [
        f"https://gitee.com/{DEFAULT_GITEE_OWNER}/{DEFAULT_GITEE_REPO}/raw/{DEFAULT_GITEE_BRANCH}/scenegif_patch.zip",
        f"https://gitee.com/api/v5/repos/{DEFAULT_GITEE_OWNER}/{DEFAULT_GITEE_REPO}/contents/scenegif_patch.zip?ref={DEFAULT_GITEE_BRANCH}",
    ],
    "github": [
        f"https://raw.githubusercontent.com/{DEFAULT_GITHUB_OWNER}/{DEFAULT_GITHUB_REPO}/{DEFAULT_GITHUB_BRANCH}/scenegif_patch.zip",
        f"https://api.github.com/repos/{DEFAULT_GITHUB_OWNER}/{DEFAULT_GITHUB_REPO}/contents/scenegif_patch.zip?ref={DEFAULT_GITHUB_BRANCH}",
    ],
}

DEFAULT_MANIFEST_URLS = SOURCE_MANIFEST_URLS["gitee"] + SOURCE_MANIFEST_URLS["github"]
DEFAULT_PATCH_URLS = SOURCE_PATCH_URLS["gitee"] + SOURCE_PATCH_URLS["github"]

# Strict allowlist of hot-updatable relative paths inside a patch zip
ALLOWED_TOP_FILES = {"server.py", "version.json", "使用说明.md"}
ALLOWED_TOP_DIRS = {"backend", "frontend", "browser_extension"}

_UPDATE_LOCK = threading.Lock()
_UPDATE_STATE: Dict[str, Any] = {
    "status": "idle",  # idle | checking | downloading | installing | ready_restart | error
    "progress": 0,
    "message": "",
    "last_check": None,
    "error": "",
}


def get_app_root() -> Path:
    env_root = os.environ.get("SCENEGIF_APP_ROOT")
    if env_root:
        return Path(env_root)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    p = Path(__file__).resolve().parent.parent
    if p.name == "updates":
        return p.parent
    return p


def _get_bundle_root() -> Path:
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS)
    return get_app_root()


def _parse_version_tuple(ver: str) -> Tuple[int, ...]:
    nums: List[int] = []
    for part in str(ver or "0").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums) or (0,)


def _read_json_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def get_active_extension_dir() -> Path:
    """Return the active browser_extension directory (preferring hot-updated updates/browser_extension)."""
    app_root = get_app_root()
    bundle_root = _get_bundle_root()
    candidates = [
        app_root / "updates" / "browser_extension",
        app_root / "browser_extension",
        bundle_root / "browser_extension",
    ]
    for cand in candidates:
        if (cand / "manifest.json").is_file():
            return cand
    return app_root / "browser_extension"


def get_current_version_info() -> Dict[str, Any]:
    app_root = get_app_root()
    bundle_root = _get_bundle_root()
    updates_dir = app_root / "updates"

    hotfix_ver = _read_json_file(updates_dir / "version.json")
    base_ver = (
        _read_json_file(app_root / "version.json")
        or _read_json_file(bundle_root / "version.json")
        or {"version": "1.0.0", "build": 0, "released_at": "", "notes": ""}
    )

    hotfix_active = bool(hotfix_ver and (updates_dir / "server.py").is_file())
    active = hotfix_ver if hotfix_active else base_ver
    ext_dir = get_active_extension_dir()
    ext_manifest = _read_json_file(ext_dir / "manifest.json") or {}

    return {
        "version": str(active.get("version") or "1.0.0"),
        "build": int(active.get("build") or 0),
        "released_at": str(active.get("released_at") or ""),
        "notes": str(active.get("notes") or ""),
        "base_version": str(base_ver.get("version") or "1.0.0"),
        "hotfix_active": hotfix_active,
        "is_frozen": bool(getattr(sys, "frozen", False)),
        "repo": f"{DEFAULT_GITEE_OWNER}/{DEFAULT_GITEE_REPO} + GitHub:{DEFAULT_GITHUB_OWNER}/{DEFAULT_GITHUB_REPO}@{DEFAULT_GITHUB_BRANCH}",
        "updates_dir": str(updates_dir),
        "extension_version": str(ext_manifest.get("version") or ""),
        "extension_dir": str(ext_dir),
    }


def get_update_status() -> Dict[str, Any]:
    with _UPDATE_LOCK:
        st = dict(_UPDATE_STATE)
    st["current"] = get_current_version_info()
    return st


def _set_state(**kwargs):
    with _UPDATE_LOCK:
        _UPDATE_STATE.update(kwargs)


def _is_ssl_cert_error(exc: BaseException) -> bool:
    cur: Optional[BaseException] = exc
    seen = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLError):
            return True
        msg = str(cur).upper()
        if "CERTIFICATE_VERIFY_FAILED" in msg or "SSL" in msg:
            return True
        cur = getattr(cur, "reason", None) or getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
    return False


def _urllib_fetch(req: urllib.request.Request, timeout: int, context: Optional[ssl.SSLContext], progress_cb=None) -> Tuple[bytes, str]:
    with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
        content_type = resp.headers.get("Content-Type", "")
        total = int(resp.headers.get("Content-Length") or 0)
        chunks: List[bytes] = []
        downloaded = 0
        while True:
            buf = resp.read(32768)
            if not buf:
                break
            chunks.append(buf)
            downloaded += len(buf)
            if progress_cb and total > 0:
                progress_cb(downloaded, total)
        return b"".join(chunks), content_type


def _curl_fetch(url: str, timeout: int) -> Optional[bytes]:
    """Use OS-native curl (Windows Schannel / macOS SecureTransport) when bundled OpenSSL lacks CA certs."""
    curl_bin = shutil.which("curl.exe" if sys.platform == "win32" else "curl") or shutil.which("curl")
    if not curl_bin:
        return None
    cmd = [
        curl_bin,
        "-fsSL",
        "--max-time", str(max(5, int(timeout))),
        "-H", "User-Agent: SceneGIF-Updater/1.0",
        "-H", "Cache-Control: no-cache",
        url,
    ]
    kwargs: Dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": max(8, int(timeout) + 5),
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        si = subprocess.STARTUPINFO()
        si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
        si.wShowWindow = 0
        kwargs["startupinfo"] = si
    try:
        proc = subprocess.run(cmd, **kwargs)
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    except Exception:
        pass
    return None


def _http_get_bytes(url: str, timeout: int = 15, progress_cb=None) -> Tuple[bytes, str]:
    sep = "&" if "?" in url else "?"
    bust_url = f"{url}{sep}_t={int(time.time())}"
    req = urllib.request.Request(
        bust_url,
        headers={
            "User-Agent": "SceneGIF-Updater/1.0",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Accept": "*/*",
        },
    )

    # 1. Standard strict OS/OpenSSL verification
    try:
        return _urllib_fetch(req, timeout=timeout, context=ssl.create_default_context(), progress_cb=progress_cb)
    except Exception as first_err:
        if not _is_ssl_cert_error(first_err):
            raise

    # 2. Strict verification using certifi CA bundle if available
    try:
        import certifi  # type: ignore
        ctx = ssl.create_default_context(cafile=certifi.where())
        return _urllib_fetch(req, timeout=timeout, context=ctx, progress_cb=progress_cb)
    except Exception as certifi_err:
        if not isinstance(certifi_err, ImportError) and not _is_ssl_cert_error(certifi_err):
            raise

    # 3. System native curl (uses Windows Schannel / macOS SecureTransport native root CAs)
    curl_bytes = _curl_fetch(bust_url, timeout=timeout)
    if curl_bytes:
        if progress_cb:
            progress_cb(len(curl_bytes), len(curl_bytes))
        return curl_bytes, ""

    # 4. Last-resort fallback for frozen PyInstaller / corporate HTTPS proxy environments
    #    (only for our hardcoded Gitee & GitHub update channels; patch ZIP is still verified by SHA-256)
    host = (urllib.parse.urlparse(bust_url).hostname or "").lower()
    if (
        host == "gitee.com"
        or host.endswith(".gitee.com")
        or host in ("raw.githubusercontent.com", "api.github.com", "github.com")
    ):
        unverified_ctx = ssl._create_unverified_context()
        return _urllib_fetch(req, timeout=timeout, context=unverified_ctx, progress_cb=progress_cb)

    raise RuntimeError("SSL 证书验证失败，无法连接更新服务器")


def _decode_maybe_gitee_api_bytes(raw: bytes) -> bytes:
    """If Gitee OpenAPI contents JSON was returned, decode its base64 payload."""
    stripped = raw.lstrip()
    if stripped.startswith(b"{"):
        try:
            obj = json.loads(raw.decode("utf-8"))
            if isinstance(obj, dict) and obj.get("encoding") == "base64" and obj.get("content"):
                return base64.b64decode(obj["content"])
        except Exception:
            pass
    return raw


def _normalize_source_choice(source: str) -> str:
    s = str(source or "auto").strip().lower()
    return s if s in ("gitee", "github", "auto") else "auto"


def _probe_single_source(source_key: str, timeout: int = 8) -> Dict[str, Any]:
    urls = SOURCE_MANIFEST_URLS.get(source_key, [])
    errors: List[str] = []
    for url in urls:
        t0 = time.perf_counter()
        try:
            raw, _ = _http_get_bytes(url, timeout=timeout)
            elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
            decoded = _decode_maybe_gitee_api_bytes(raw)
            data = json.loads(decoded.decode("utf-8"))
            if isinstance(data, dict) and data.get("version"):
                return {
                    "ok": True,
                    "source": source_key,
                    "latency_ms": elapsed_ms,
                    "version": str(data.get("version") or ""),
                    "build": int(data.get("build") or 0),
                    "manifest": data,
                    "error": "",
                }
            errors.append("invalid manifest json")
        except Exception as e:
            errors.append(str(e))
    return {
        "ok": False,
        "source": source_key,
        "latency_ms": None,
        "version": "",
        "build": 0,
        "manifest": None,
        "error": errors[0] if errors else "连接超时",
    }


def probe_update_sources(timeout: int = 8) -> Dict[str, Dict[str, Any]]:
    """Probe Gitee and GitHub update channels in parallel and measure latency (ms)."""
    results: Dict[str, Dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = {
            pool.submit(_probe_single_source, key, timeout): key
            for key in ("gitee", "github")
        }
        for fut in concurrent.futures.as_completed(futs):
            key = futs[fut]
            try:
                results[key] = fut.result()
            except Exception as e:
                results[key] = {
                    "ok": False,
                    "source": key,
                    "latency_ms": None,
                    "version": "",
                    "build": 0,
                    "manifest": None,
                    "error": str(e),
                }
    return results


def _fetch_remote_manifest(timeout: int = 12, source: str = "auto") -> Dict[str, Any]:
    choice = _normalize_source_choice(source)
    urls = SOURCE_MANIFEST_URLS[choice] if choice in SOURCE_MANIFEST_URLS else DEFAULT_MANIFEST_URLS
    errors: List[str] = []
    for url in urls:
        try:
            raw, _ = _http_get_bytes(url, timeout=timeout)
            decoded = _decode_maybe_gitee_api_bytes(raw)
            data = json.loads(decoded.decode("utf-8"))
            if isinstance(data, dict) and data.get("version"):
                return data
            errors.append(f"{url}: invalid manifest json")
        except Exception as e:
            errors.append(f"{url}: {e}")
    raise RuntimeError("无法获取远端版本信息：" + " | ".join(errors[:2]))


def check_for_updates(timeout: int = 10, source: str = "auto") -> Dict[str, Any]:
    current = get_current_version_info()
    choice = _normalize_source_choice(source)
    _set_state(status="checking", progress=10, message="正在测速并检查双源更新...", error="")
    try:
        probes = probe_update_sources(timeout=min(timeout, 8))
        sources_public = {
            k: {
                "ok": bool(v.get("ok")),
                "latency_ms": v.get("latency_ms"),
                "version": str(v.get("version") or ""),
                "error": str(v.get("error") or ""),
            }
            for k, v in probes.items()
        }

        if choice in ("gitee", "github"):
            picked = probes.get(choice) or {}
            if not picked.get("ok") or not picked.get("manifest"):
                label = "Gitee 国内源" if choice == "gitee" else "GitHub 镜像源"
                err_msg = f"{label}暂不可达：{picked.get('error') or '连接超时'}"
                _set_state(status="error", progress=0, message="检查更新失败", error=err_msg)
                return {
                    "ok": False,
                    "has_update": False,
                    "selected_source": choice,
                    "used_source": choice,
                    "sources": sources_public,
                    "current": current,
                    "error": err_msg,
                }
            used_source = choice
        else:
            if probes.get("gitee", {}).get("ok") and probes["gitee"].get("manifest"):
                picked = probes["gitee"]
                used_source = "gitee"
            elif probes.get("github", {}).get("ok") and probes["github"].get("manifest"):
                picked = probes["github"]
                used_source = "github"
            else:
                g_err = probes.get("gitee", {}).get("error") or "超时"
                gh_err = probes.get("github", {}).get("error") or "超时"
                raise RuntimeError(f"Gitee({g_err}) 与 GitHub({gh_err}) 均暂不可达")

        remote = picked["manifest"]
        remote_ver = str(remote.get("version") or "1.0.0")
        remote_build = int(remote.get("build") or 0)
        local_ver = current["version"]
        local_build = current["build"]

        has_update = (
            (remote_build > local_build and remote_build > 0)
            or (_parse_version_tuple(remote_ver) > _parse_version_tuple(local_ver))
        )

        result = {
            "ok": True,
            "has_update": has_update,
            "selected_source": choice,
            "used_source": used_source,
            "latency_ms": picked.get("latency_ms"),
            "sources": sources_public,
            "current": current,
            "remote": {
                "version": remote_ver,
                "build": remote_build,
                "released_at": str(remote.get("released_at") or ""),
                "notes": str(remote.get("notes") or "优化体验与修复问题"),
                "patch_url": str(remote.get("patch_url") or SOURCE_PATCH_URLS[used_source][0]),
                "patch_size": int(remote.get("patch_size") or 0),
                "sha256": str(remote.get("sha256") or "").strip().lower(),
            },
            "checked_at": time.strftime("%H:%M:%S"),
        }
        _set_state(
            status="idle",
            progress=100,
            message=f"发现新版本 v{remote_ver}" if has_update else f"已是最新版本 v{local_ver}",
            last_check=result,
            error="",
        )
        return result
    except Exception as e:
        err_msg = str(e)
        logger.warning(f"Update check failed: {err_msg}")
        _set_state(status="error", progress=0, message="检查更新失败", error=err_msg)
        return {
            "ok": False,
            "has_update": False,
            "selected_source": choice,
            "current": current,
            "error": err_msg,
        }


def _is_allowed_patch_member(rel_posix: str) -> bool:
    if not rel_posix or rel_posix.startswith("/") or rel_posix.startswith("\\"):
        return False
    parts = [p for p in rel_posix.replace("\\", "/").split("/") if p]
    if not parts or any(p in ("..", ".") for p in parts):
        return False
    if ":" in parts[0]:
        return False
    if len(parts) == 1:
        return parts[0] in ALLOWED_TOP_FILES
    return parts[0] in ALLOWED_TOP_DIRS


def _validate_and_install_patch_zip(zip_path: Path, expected_sha256: str = "") -> Dict[str, Any]:
    app_root = get_app_root()
    raw_bytes = zip_path.read_bytes()
    if len(raw_bytes) < 64 or not raw_bytes.startswith(b"PK\x03\x04"):
        raise RuntimeError("补丁文件无效（不是合法的 ZIP 压缩包）")

    actual_sha = hashlib.sha256(raw_bytes).hexdigest().lower()
    if expected_sha256 and actual_sha != expected_sha256.lower():
        raise RuntimeError(f"补丁校验失败（SHA-256 不匹配）")

    staging_dir = app_root / "updates_staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    extracted_files: List[str] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise RuntimeError(f"补丁压缩包损坏：{bad}")

            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm_name = info.filename.replace("\\", "/").lstrip("./")
                if not _is_allowed_patch_member(norm_name):
                    continue
                if "__pycache__/" in norm_name or norm_name.endswith(".pyc") or norm_name.endswith(".DS_Store"):
                    continue
                dest = (staging_dir / norm_name).resolve()
                if not str(dest).startswith(str(staging_dir.resolve())):
                    raise RuntimeError(f"非法补丁路径：{norm_name}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_files.append(norm_name)

        if not extracted_files:
            raise RuntimeError("补丁包中未找到可更新的程序文件")

        if not (staging_dir / "server.py").is_file() and not (staging_dir / "frontend" / "index.html").is_file():
            raise RuntimeError("补丁包结构不完整（缺少核心更新文件）")

        # Syntax-check every .py file before swapping
        for py_file in staging_dir.rglob("*.py"):
            try:
                ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            except SyntaxError as se:
                raise RuntimeError(f"补丁代码语法校验失败 ({py_file.name}): {se}")

        ver_info = _read_json_file(staging_dir / "version.json") or {}
        new_ver = str(ver_info.get("version") or "patched")

        # Write pending verification marker for automatic crash rollback on next boot
        (staging_dir / ".pending_verify").write_text(
            json.dumps({"version": new_ver, "installed_at": time.time()}, ensure_ascii=False),
            encoding="utf-8",
        )

        # Atomic swap: updates -> updates_prev, updates_staging -> updates
        updates_dir = app_root / "updates"
        prev_dir = app_root / "updates_prev"
        if prev_dir.exists():
            shutil.rmtree(prev_dir, ignore_errors=True)
        if updates_dir.exists():
            try:
                updates_dir.rename(prev_dir)
            except Exception:
                shutil.copytree(updates_dir, prev_dir, dirs_exist_ok=True)
                shutil.rmtree(updates_dir, ignore_errors=True)

        staging_dir.rename(updates_dir)

        # Best-effort sync browser_extension & manual next to exe/app_root for convenience
        ext_src = updates_dir / "browser_extension"
        ext_dst = app_root / "browser_extension"
        if ext_src.is_dir():
            try:
                shutil.copytree(ext_src, ext_dst, dirs_exist_ok=True)
            except Exception as ext_err:
                logger.warning(f"Optional browser_extension sync skipped: {ext_err}")
        doc_src = updates_dir / "使用说明.md"
        if doc_src.is_file():
            try:
                shutil.copy2(doc_src, app_root / "使用说明.md")
            except Exception as doc_err:
                logger.warning(f"Optional manual sync skipped: {doc_err}")

        return {
            "ok": True,
            "new_version": new_ver,
            "notes": str(ver_info.get("notes") or ""),
            "files_count": len(extracted_files),
            "sha256": actual_sha,
            "restart_required": True,
        }
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def apply_online_update(timeout: int = 45, source: str = "auto") -> Dict[str, Any]:
    choice = _normalize_source_choice(source)
    _set_state(status="downloading", progress=5, message="正在获取最新补丁信息...", error="")
    tmp_zip: Optional[Path] = None
    try:
        manifest = _fetch_remote_manifest(timeout=15, source=choice)
        expected_sha = str(manifest.get("sha256") or "").strip().lower()
        candidate_urls: List[str] = []
        if choice == "github":
            for u in SOURCE_PATCH_URLS["github"]:
                candidate_urls.append(u)
            for u in SOURCE_PATCH_URLS["gitee"]:
                candidate_urls.append(u)
        elif choice == "gitee":
            for u in SOURCE_PATCH_URLS["gitee"]:
                candidate_urls.append(u)
            for u in SOURCE_PATCH_URLS["github"]:
                candidate_urls.append(u)
        else:
            if manifest.get("patch_url"):
                candidate_urls.append(str(manifest["patch_url"]).strip())
            if isinstance(manifest.get("patch_urls"), list):
                for u in manifest["patch_urls"]:
                    us = str(u or "").strip()
                    if us and us not in candidate_urls:
                        candidate_urls.append(us)
            for u in DEFAULT_PATCH_URLS:
                if u not in candidate_urls:
                    candidate_urls.append(u)

        patch_bytes: Optional[bytes] = None
        last_err = ""
        for idx, url in enumerate(candidate_urls):
            try:
                _set_state(
                    status="downloading",
                    progress=15,
                    message=f"正在下载更新补丁 (线路 {idx + 1}/{len(candidate_urls)})...",
                )

                def _on_prog(dl: int, total: int):
                    pct = 15 + int(min(1.0, dl / max(1, total)) * 55)
                    _set_state(status="downloading", progress=pct, message=f"正在下载补丁 ({dl // 1024} KB / {total // 1024} KB)...")

                raw, _ = _http_get_bytes(url, timeout=timeout, progress_cb=_on_prog)
                decoded = _decode_maybe_gitee_api_bytes(raw)
                if decoded.startswith(b"PK\x03\x04"):
                    if expected_sha:
                        got_sha = hashlib.sha256(decoded).hexdigest().lower()
                        if got_sha != expected_sha:
                            last_err = f"线路 {idx + 1} 缓存尚未刷新，自动切换下一线路"
                            continue
                    patch_bytes = decoded
                    break
                last_err = f"线路 {idx + 1} 返回的不是 ZIP 补丁"
            except Exception as e:
                last_err = str(e)

        if not patch_bytes:
            raise RuntimeError(f"下载补丁失败：{last_err}")

        _set_state(status="installing", progress=78, message="正在校验并安装热更新补丁...")
        fd, tmp_name = tempfile.mkstemp(prefix="scenegif_patch_", suffix=".zip")
        os.close(fd)
        tmp_zip = Path(tmp_name)
        tmp_zip.write_bytes(patch_bytes)

        res = _validate_and_install_patch_zip(tmp_zip, expected_sha256=expected_sha)
        _set_state(
            status="ready_restart",
            progress=100,
            message=f"已安装 v{res['new_version']}（{res['files_count']} 个文件），即将重启生效",
            error="",
        )
        return res
    except Exception as e:
        err_msg = str(e)
        logger.warning(f"Online update failed: {err_msg}")
        _set_state(status="error", progress=0, message="更新失败", error=err_msg)
        return {"ok": False, "error": err_msg}
    finally:
        if tmp_zip and tmp_zip.exists():
            try:
                tmp_zip.unlink(missing_ok=True)
            except Exception:
                pass


def apply_local_patch_bytes(raw_bytes: bytes) -> Dict[str, Any]:
    _set_state(status="installing", progress=40, message="正在校验离线补丁包...", error="")
    tmp_zip: Optional[Path] = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="scenegif_local_patch_", suffix=".zip")
        os.close(fd)
        tmp_zip = Path(tmp_name)
        tmp_zip.write_bytes(raw_bytes)
        res = _validate_and_install_patch_zip(tmp_zip, expected_sha256="")
        _set_state(
            status="ready_restart",
            progress=100,
            message=f"离线补丁 v{res['new_version']} 安装完成，即将重启生效",
            error="",
        )
        return res
    except Exception as e:
        err_msg = str(e)
        logger.warning(f"Offline patch install failed: {err_msg}")
        _set_state(status="error", progress=0, message="离线补丁安装失败", error=err_msg)
        return {"ok": False, "error": err_msg}
    finally:
        if tmp_zip and tmp_zip.exists():
            try:
                tmp_zip.unlink(missing_ok=True)
            except Exception:
                pass


def trigger_app_restart(delay_sec: float = 0.65):
    """Spawn a fresh instance of SceneGIF after a short delay and terminate current process."""
    app_root = get_app_root()

    def _restart_worker():
        time.sleep(max(0.2, float(delay_sec)))
        try:
            if sys.platform == "win32":
                CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                win_flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP

                if getattr(sys, "frozen", False):
                    target_cmd = f'"{sys.executable}"'
                else:
                    entry = str(app_root / "app.py")
                    py = sys.executable
                    pyw = str(Path(py).with_name("pythonw.exe"))
                    if os.path.isfile(pyw):
                        py = pyw
                    target_cmd = f'"{py}" "{entry}"'

                wscript_bin = shutil.which("wscript.exe") or os.path.join(
                    os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe"
                )
                if os.path.isfile(wscript_bin):
                    # wscript.exe is a native Windows GUI-subsystem binary:
                    # 100% incapable of popping a black console window, supports Unicode paths via UTF-16,
                    # waits for old process to exit cleanly, launches SceneGIF visibly (SW_SHOWNORMAL=1),
                    # and deletes itself immediately afterwards.
                    vbs_cmd = target_cmd.replace('"', '""')
                    vbs_cwd = str(app_root).replace('"', '""')
                    vbs_body = (
                        "WScript.Sleep 1500\r\n"
                        "Dim sh, fso\r\n"
                        'Set sh = CreateObject("WScript.Shell")\r\n'
                        f'sh.CurrentDirectory = "{vbs_cwd}"\r\n'
                        f'sh.Run "{vbs_cmd}", 1, False\r\n'
                        'Set fso = CreateObject("Scripting.FileSystemObject")\r\n'
                        "On Error Resume Next\r\n"
                        "fso.DeleteFile WScript.ScriptFullName, True\r\n"
                    )
                    fd, vbs_path = tempfile.mkstemp(prefix="scenegif_restart_", suffix=".vbs")
                    os.close(fd)
                    Path(vbs_path).write_text(vbs_body, encoding="utf-16")
                    subprocess.Popen(
                        [wscript_bin, "//B", "//Nologo", vbs_path],
                        cwd=str(app_root),
                        close_fds=True,
                        creationflags=CREATE_NEW_PROCESS_GROUP,
                    )
                else:
                    # Fallback: pass raw command string (NOT a list!) with shell=False so Python's
                    # list2cmdline never escapes quotes into \" which breaks cmd.exe.
                    cmd_exe = os.environ.get("COMSPEC") or "cmd.exe"
                    raw_cmd = f'"{cmd_exe}" /c ping -n 3 127.0.0.1 >nul & start "" {target_cmd}'
                    subprocess.Popen(
                        raw_cmd,
                        shell=False,
                        cwd=str(app_root),
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                        creationflags=win_flags,
                    )
            else:
                if getattr(sys, "frozen", False):
                    cmd = [sys.executable]
                else:
                    cmd = [sys.executable, str(app_root / "app.py")]
                helper = (
                    "import os, subprocess, sys, time; "
                    "time.sleep(0.8); "
                    "subprocess.Popen(sys.argv[1:], cwd=os.environ.get('SCENEGIF_APP_ROOT') or os.getcwd(), start_new_session=True)"
                )
                env = os.environ.copy()
                env["SCENEGIF_APP_ROOT"] = str(app_root)
                subprocess.Popen(
                    [sys.executable, "-c", helper, *cmd],
                    cwd=str(app_root),
                    env=env,
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except Exception as e:
            logger.error(f"Failed to spawn restarted SceneGIF process: {e}")
        finally:
            try:
                from .local_qwen35_gpu import shutdown_qwen35_gpu_engine
                shutdown_qwen35_gpu_engine()
            except Exception:
                pass
            os._exit(0)

    threading.Thread(target=_restart_worker, daemon=True).start()

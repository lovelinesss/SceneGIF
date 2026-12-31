#!/usr/bin/env python3
"""
One-click SceneGIF Hot-Update Publisher (Gitee).

Usage:
    python3 publish_update.py --version 1.0.1 --notes "修复浏览器推送删除问题，优化分镜排版"
    python3 publish_update.py --version 1.0.1 --notes "..." --no-push   # build local patch zip only

What it does:
1. Packages ONLY hot-updatable files (~250-350 KB):
   - server.py
   - backend/*.py (excluding __pycache__)
   - frontend/* (html/css/js/png)
   - browser_extension/*
   - version.json
2. Computes SHA-256 checksum & exact byte size of scenegif_patch.zip.
3. Updates local version.json and syncs SceneGIF_Windows_Build/ mirror.
4. Commits & pushes version.json + scenegif_patch.zip + README.md to:
   git@gitee.com:lovelinessovo/scenegif-updates.git
"""
import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
WIN_MIRROR = PROJECT_ROOT.parent / "SceneGIF_Windows_Build"
PUBLISH_WORK_DIR = Path.home() / ".scenegif_gitee_publish_repo"
GITHUB_SOURCE_WORK_DIR = Path.home() / ".scenegif_github_source_repo"
LOCAL_DIST_DIR = PROJECT_ROOT / "data" / "release_patches"

GITEE_OWNER = "lovelinessovo"
GITEE_REPO = "scenegif-updates"
GITEE_BRANCH = "master"
GITEE_SSH_URL = f"git@gitee.com:{GITEE_OWNER}/{GITEE_REPO}.git"
RAW_BASE_URL = f"https://gitee.com/{GITEE_OWNER}/{GITEE_REPO}/raw/{GITEE_BRANCH}"

GITHUB_OWNER = "lovelinesss"
GITHUB_REPO = "SceneGIF"
GITHUB_UPDATES_BRANCH = "updates"
GITHUB_SOURCE_BRANCH = "master"
GITHUB_SSH_URL = f"git@github.com:{GITHUB_OWNER}/{GITHUB_REPO}.git"
GITHUB_RAW_UPDATES_BASE = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/{GITHUB_UPDATES_BRANCH}"

SOURCE_EXCLUDE_DIRS = {
    ".git", ".stitch", "models", "bin", "data", "venv", ".venv", ".venv312", "env",
    "build", "dist", "updates", "updates_prev", "SceneGIF.iconset",
    "__pycache__", "tools", ".vscode", ".idea", "视频同级目录",
}
SOURCE_EXCLUDE_EXTS = {".pyc", ".pyo", ".xlsx", ".gif", ".mp4", ".mov", ".mkv", ".zip", ".log"}
SOURCE_EXCLUDE_NAMES = {".DS_Store", "Thumbs.db", "ehthumbs.db", "error.log", ".env", ".env.local"}

INCLUDE_FILES = ["server.py", "使用说明.md"]
INCLUDE_DIRS = ["backend", "frontend", "browser_extension"]
SKIP_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db"}


def collect_patch_files(root: Path):
    items = []
    for rel in INCLUDE_FILES:
        p = root / rel
        if p.is_file():
            items.append((p, rel))
    for dname in INCLUDE_DIRS:
        dpath = root / dname
        if not dpath.is_dir():
            continue
        for p in sorted(dpath.rglob("*")):
            if not p.is_file():
                continue
            if any(part in SKIP_NAMES for part in p.parts):
                continue
            if p.suffix in (".pyc", ".pyo", ".log"):
                continue
            rel = p.relative_to(root).as_posix()
            items.append((p, rel))
    return items


def validate_python_files(items):
    node_bin = shutil.which("node")
    for p, rel in items:
        if p.suffix == ".py":
            ast.parse(p.read_text(encoding="utf-8"), filename=rel)
        elif p.suffix == ".js" and node_bin:
            proc = subprocess.run([node_bin, "--check", str(p)], capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(f"JS syntax check failed ({rel}):\n{proc.stderr}")


def build_patch_zip(version: str, build_num: int, notes: str, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    released_at = time.strftime("%Y-%m-%d %H:%M")

    # 1. Write base version.json into project root
    base_meta = {
        "version": version,
        "build": build_num,
        "released_at": released_at,
        "notes": notes,
    }
    (PROJECT_ROOT / "version.json").write_text(
        json.dumps(base_meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    items = collect_patch_files(PROJECT_ROOT)
    validate_python_files(items)

    zip_path = out_dir / "scenegif_patch.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p, rel in items:
            zf.write(p, arcname=rel)
        zf.writestr("version.json", json.dumps(base_meta, ensure_ascii=False, indent=2) + "\n")

    raw_bytes = zip_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest().lower()
    size_bytes = len(raw_bytes)

    manifest = {
        "version": version,
        "build": build_num,
        "released_at": released_at,
        "notes": notes,
        "patch_url": f"{RAW_BASE_URL}/scenegif_patch.zip",
        "patch_urls": [
            f"{RAW_BASE_URL}/scenegif_patch.zip",
            f"https://gitee.com/api/v5/repos/{GITEE_OWNER}/{GITEE_REPO}/contents/scenegif_patch.zip?ref={GITEE_BRANCH}",
            f"{GITHUB_RAW_UPDATES_BASE}/scenegif_patch.zip",
            f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/scenegif_patch.zip?ref={GITHUB_UPDATES_BRANCH}",
        ],
        "patch_size": size_bytes,
        "sha256": sha256,
        "files_count": len(items) + 1,
    }
    manifest_path = out_dir / "version.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Also save an archived offline copy with version suffix
    archived_zip = out_dir / f"SceneGIF_补丁_v{version}.zip"
    shutil.copy2(zip_path, archived_zip)

    return manifest, zip_path, manifest_path, archived_zip


def sync_windows_mirror():
    if not WIN_MIRROR.is_dir():
        return
    for fname in (
        "app.py",
        "server.py",
        "version.json",
        "build.bat",
        "build_win_lite.bat",
        "SceneGIF.spec",
        "SceneGIF_Lite.spec",
        "requirements.txt",
        "使用说明.md",
    ):
        src = PROJECT_ROOT / fname
        if src.is_file():
            shutil.copy2(src, WIN_MIRROR / fname)
    for dname in ("backend", "frontend", "browser_extension"):
        src_d = PROJECT_ROOT / dname
        dst_d = WIN_MIRROR / dname
        if not src_d.is_dir():
            continue
        for p in src_d.rglob("*"):
            if not p.is_file():
                continue
            if any(part in SKIP_NAMES for part in p.parts) or p.suffix in (".pyc", ".pyo"):
                continue
            rel = p.relative_to(src_d)
            target = dst_d / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)


def run_git(args, cwd: Path):
    env = os.environ.copy()
    env["GIT_SSH_COMMAND"] = "ssh -o StrictHostKeyChecking=accept-new -i ~/.ssh/id_ed25519"
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout.strip()


def push_to_gitee(manifest: dict, zip_path: Path, manifest_path: Path):
    if not PUBLISH_WORK_DIR.exists():
        PUBLISH_WORK_DIR.mkdir(parents=True, exist_ok=True)
        run_git(["init", "-b", GITEE_BRANCH], PUBLISH_WORK_DIR)
        run_git(["remote", "add", "origin", GITEE_SSH_URL], PUBLISH_WORK_DIR)
        run_git(["config", "user.name", "SceneGIF Publisher"], PUBLISH_WORK_DIR)
        run_git(["config", "user.email", "scenegif-updater@local"], PUBLISH_WORK_DIR)
        # Try pulling existing history if repo is non-empty
        try:
            run_git(["fetch", "origin", GITEE_BRANCH], PUBLISH_WORK_DIR)
            run_git(["reset", "--hard", f"origin/{GITEE_BRANCH}"], PUBLISH_WORK_DIR)
        except Exception:
            pass
    else:
        run_git(["remote", "set-url", "origin", GITEE_SSH_URL], PUBLISH_WORK_DIR)
        try:
            run_git(["fetch", "origin", GITEE_BRANCH], PUBLISH_WORK_DIR)
            run_git(["reset", "--hard", f"origin/{GITEE_BRANCH}"], PUBLISH_WORK_DIR)
        except Exception:
            pass

    shutil.copy2(manifest_path, PUBLISH_WORK_DIR / "version.json")
    shutil.copy2(zip_path, PUBLISH_WORK_DIR / "scenegif_patch.zip")
    readme = (
        f"# SceneGIF 热更新通道\n\n"
        f"- 最新版本：`v{manifest['version']}` (build `{manifest['build']}`)\n"
        f"- 发布时间：{manifest['released_at']}\n"
        f"- 补丁大小：{manifest['patch_size'] // 1024} KB\n"
        f"- 更新说明：{manifest['notes']}\n"
    )
    (PUBLISH_WORK_DIR / "README.md").write_text(readme, encoding="utf-8")

    run_git(["add", "version.json", "scenegif_patch.zip", "README.md"], PUBLISH_WORK_DIR)
    status = run_git(["status", "--porcelain"], PUBLISH_WORK_DIR)
    if not status:
        print("[INFO] 远端已是相同内容，无需重复提交。")
        return
    run_git(["commit", "-m", f"release: v{manifest['version']} (build {manifest['build']})"], PUBLISH_WORK_DIR)
    run_git(["push", "-u", "origin", GITEE_BRANCH], PUBLISH_WORK_DIR)


def push_updates_to_github(manifest: dict):
    """Mirror the exact same hot-update commit from PUBLISH_WORK_DIR to GitHub SceneGIF `updates` branch."""
    remotes = run_git(["remote"], PUBLISH_WORK_DIR).splitlines()
    if "github" not in remotes:
        run_git(["remote", "add", "github", GITHUB_SSH_URL], PUBLISH_WORK_DIR)
    else:
        run_git(["remote", "set-url", "github", GITHUB_SSH_URL], PUBLISH_WORK_DIR)
    run_git(["push", "--force", "github", f"{GITEE_BRANCH}:{GITHUB_UPDATES_BRANCH}"], PUBLISH_WORK_DIR)


def sync_source_to_github_master(manifest: dict):
    """Sync clean source-only files (excluding models/bin/data) to GitHub SceneGIF `master` branch."""
    if not GITHUB_SOURCE_WORK_DIR.exists():
        GITHUB_SOURCE_WORK_DIR.mkdir(parents=True, exist_ok=True)
        run_git(["init", "-b", GITHUB_SOURCE_BRANCH], GITHUB_SOURCE_WORK_DIR)
        run_git(["remote", "add", "origin", GITHUB_SSH_URL], GITHUB_SOURCE_WORK_DIR)
        run_git(["config", "user.name", GITHUB_OWNER], GITHUB_SOURCE_WORK_DIR)
        run_git(["config", "user.email", f"{GITHUB_OWNER}@users.noreply.github.com"], GITHUB_SOURCE_WORK_DIR)
    else:
        run_git(["remote", "set-url", "origin", GITHUB_SSH_URL], GITHUB_SOURCE_WORK_DIR)

    try:
        run_git(["fetch", "origin", GITHUB_SOURCE_BRANCH], GITHUB_SOURCE_WORK_DIR)
        run_git(["reset", "--hard", f"origin/{GITHUB_SOURCE_BRANCH}"], GITHUB_SOURCE_WORK_DIR)
    except Exception:
        pass

    # Clean tracked working tree except .git before copying fresh clean snapshot
    for child in list(GITHUB_SOURCE_WORK_DIR.iterdir()):
        if child.name == ".git":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()

    for root, dirs, files in os.walk(PROJECT_ROOT):
        rel_root = Path(root).relative_to(PROJECT_ROOT)
        dirs[:] = [d for d in dirs if d not in SOURCE_EXCLUDE_DIRS and not d.endswith(".egg-info")]
        for fname in files:
            if fname in SOURCE_EXCLUDE_NAMES or fname.startswith("._"):
                continue
            p = Path(root) / fname
            if p.suffix.lower() in SOURCE_EXCLUDE_EXTS:
                continue
            target = GITHUB_SOURCE_WORK_DIR / rel_root / fname
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)

    run_git(["add", "-A"], GITHUB_SOURCE_WORK_DIR)
    status = run_git(["status", "--porcelain"], GITHUB_SOURCE_WORK_DIR)
    if not status:
        print("[INFO] GitHub master 源码已是最新，无需重复提交。")
        return
    run_git(["commit", "-m", f"release: v{manifest['version']} (build {manifest['build']}) - {manifest['notes'][:60]}"], GITHUB_SOURCE_WORK_DIR)
    run_git(["push", "-u", "origin", GITHUB_SOURCE_BRANCH], GITHUB_SOURCE_WORK_DIR)


def main():
    parser = argparse.ArgumentParser(description="Build & publish SceneGIF hot-update patch to Gitee + GitHub")
    parser.add_argument("--version", "-v", required=True, help="Version string, e.g. 1.0.27")
    parser.add_argument("--notes", "-n", default="常规体验优化与问题修复", help="Release notes shown in app")
    parser.add_argument("--build", "-b", type=int, default=0, help="Numeric monotonic build number")
    parser.add_argument("--no-push", action="store_true", help="Only build local patch zip without pushing")
    parser.add_argument("--skip-github-source", action="store_true", help="Skip syncing clean source to GitHub master")
    args = parser.parse_args()

    build_num = args.build or int(time.strftime("%Y%m%d%H"))
    manifest, zip_path, manifest_path, archived_zip = build_patch_zip(
        version=args.version.strip().lstrip("vV"),
        build_num=build_num,
        notes=args.notes.strip(),
        out_dir=LOCAL_DIST_DIR,
    )
    sync_windows_mirror()

    print(f"[OK] 补丁打包成功：v{manifest['version']} (build {manifest['build']})")
    print(f"     文件数量：{manifest['files_count']} 个")
    print(f"     补丁大小：{manifest['patch_size'] / 1024:.1f} KB")
    print(f"     SHA-256 ：{manifest['sha256']}")
    print(f"     离线补丁：{archived_zip}")

    if not args.no_push:
        print(f"[...] 1/3 正在推送补丁到 Gitee ({GITEE_SSH_URL})...")
        push_to_gitee(manifest, zip_path, manifest_path)
        print("[OK] 已推送至 Gitee！")

        print(f"[...] 2/3 正在同步补丁到 GitHub updates 分支 ({GITHUB_SSH_URL} -> {GITHUB_UPDATES_BRANCH})...")
        push_updates_to_github(manifest)
        print("[OK] 已同步至 GitHub updates 分支！")

        if not args.skip_github_source:
            print(f"[...] 3/3 正在同步纯源码到 GitHub master ({GITHUB_SSH_URL} -> {GITHUB_SOURCE_BRANCH})...")
            sync_source_to_github_master(manifest)
            print("[OK] 已同步源码至 GitHub master！")

        print("[DONE] Gitee + GitHub 双通道已全部同步完成！")


if __name__ == "__main__":
    main()

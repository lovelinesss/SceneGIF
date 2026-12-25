#!/usr/bin/env python3
"""
Build a crisp, visual drag-to-Applications macOS DMG installer for SceneGIF Lite.

Features:
- Renders a Retina @2x (1320x920 -> 660x460 pt) Linear-monochrome DMG background
  with drag arrow (SceneGIF.app -> Applications) and clear 3-step Chinese setup guide.
- Packages a one-click Gatekeeper fix script (`首次打开修复工具.command`) so unsigned
  macOS builds open smoothly without terminal typing.
- Bundles `browser_extension/` right inside the DMG for easy Chrome/Edge installation.
- Uses `dmgbuild` (with HiDPI TIFF via `tiffutil`) so icon coordinates, window size,
  and background work 100% deterministically in headless GitHub Actions `macos-latest`
  without requiring Finder AppleScript.
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

LOGICAL_W = 660
LOGICAL_H = 460
SCALE = 2
IMG_W = LOGICAL_W * SCALE
IMG_H = LOGICAL_H * SCALE


GATEKEEPER_FIX_SCRIPT = """#!/bin/bash
# SceneGIF macOS 首次打开一键修复工具（解除未签名应用的系统隔离标记）
set -e
clear
echo "======================================================"
echo "  SceneGIF 智能分镜提取 · macOS 首次打开一键修复工具"
echo "======================================================"
echo ""

TARGET_APP=""
if [ -d "/Applications/SceneGIF.app" ]; then
    TARGET_APP="/Applications/SceneGIF.app"
elif [ -d "$(dirname "$0")/SceneGIF.app" ]; then
    echo "检测到您尚未将 SceneGIF.app 拖入「应用程序」，正在自动复制安装..."
    rm -rf "/Applications/SceneGIF.app"
    cp -R "$(dirname "$0")/SceneGIF.app" "/Applications/SceneGIF.app"
    TARGET_APP="/Applications/SceneGIF.app"
fi

if [ -z "$TARGET_APP" ]; then
    echo "[提示] 未在「应用程序」中找到 SceneGIF.app。"
    echo "请先将左侧的 SceneGIF.app 拖入右侧 Applications 文件夹，再重新双击本工具。"
    echo ""
    read -n 1 -s -r -p "按任意键关闭此窗口..."
    exit 1
fi

echo "1/2 正在解除 macOS 安全隔离标记 (xattr -cr)..."
xattr -cr "$TARGET_APP" 2>/dev/null || true

echo "2/2 正在启动 SceneGIF..."
open "$TARGET_APP"

echo ""
echo "[完成] 修复成功！SceneGIF 正在启动（首次打开约需 3~5 秒）。"
echo "       打开后将自动引导您从国内高速源一键下载本地 AI 模型。"
echo ""
sleep 2
"""


def _find_cjk_font_candidates() -> list[str]:
    candidates: list[str] = []
    # 1. PingFang SC (macOS <=14 direct path, macOS 15+ MobileAsset path)
    if os.path.exists("/System/Library/Fonts/PingFang.ttc"):
        candidates.append("/System/Library/Fonts/PingFang.ttc")
    for p in sorted(glob.glob("/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*/AssetData/PingFang.ttc")):
        if os.path.exists(p):
            candidates.append(p)
    # 2. Always-installed macOS CJK fonts
    for p in (
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    ):
        if os.path.exists(p):
            candidates.append(p)
    return candidates


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _find_cjk_font_candidates()
    for path in candidates:
        base = os.path.basename(path).lower()
        # Choose clean TTC face index for Regular vs Semibold/Medium
        indices: list[int]
        if "pingfang" in base:
            # In PingFang.ttc: SC Medium / Semibold / Regular indices vary slightly by OS,
            # try Semibold/Medium (index 2, 1) for bold, Regular (index 0, 2) for normal.
            indices = [2, 1, 0] if bold else [0, 3, 1]
            # Probe face names so we always grab PingFang SC rather than HK/TC if possible
            try:
                matched_idx = None
                for idx in range(0, 18):
                    try:
                        f = ImageFont.truetype(path, size=size, index=idx)
                        family, style = f.getname()
                        fam_l = (family or "").lower()
                        sty_l = (style or "").lower()
                        if "sc" in fam_l or "sc" in sty_l:
                            if bold and ("semibold" in sty_l or "medium" in sty_l):
                                return f
                            if not bold and "regular" in sty_l:
                                return f
                            if matched_idx is None:
                                matched_idx = idx
                    except Exception:
                        break
                if matched_idx is not None:
                    return ImageFont.truetype(path, size=size, index=matched_idx)
            except Exception:
                pass
        elif "hiragino sans gb" in base:
            indices = [2, 1, 0] if bold else [0, 1]
        elif "stheiti" in base:
            # Prefer STHeiti Medium for bold, Light for regular
            if bold and "light" in base:
                continue
            if not bold and "medium" in base and any("stheiti light" in c.lower() for c in candidates):
                continue
            indices = [0]
        else:
            indices = [0]

        for idx in indices:
            try:
                return ImageFont.truetype(path, size=size, index=idx)
            except Exception:
                continue
    return ImageFont.load_default()


def _draw_rounded_rect(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    radius: int,
    fill: Tuple[int, int, int, int] | Tuple[int, int, int],
    outline: Optional[Tuple[int, int, int, int] | Tuple[int, int, int]] = None,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    cx: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: Tuple[int, int, int],
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    draw.text((cx - tw // 2, y), text, font=font, fill=fill)


def render_dmg_background(out_2x: Path, out_1x: Path, version: str) -> None:
    """Render crisp Linear-monochrome Retina @2x & @1x DMG background PNGs."""
    img = Image.new("RGB", (IMG_W, IMG_H), (247, 248, 250))
    draw = ImageDraw.Draw(img)

    # Subtle vertical gradient (#FFFFFF top -> #F3F4F6 bottom)
    for y in range(IMG_H):
        t = y / max(1, IMG_H - 1)
        r = int(253 - t * 9)
        g = int(253 - t * 8)
        b = int(254 - t * 6)
        draw.line([(0, y), (IMG_W, y)], fill=(r, g, b))

    # Fonts (scaled 2x)
    f_title = _load_font(40, bold=True)
    f_pill = _load_font(22, bold=False)
    f_arrow = _load_font(24, bold=True)
    f_section = _load_font(22, bold=True)
    f_step = _load_font(21, bold=False)
    f_hint = _load_font(19, bold=False)

    # Top Header (y = 22..72 pt -> 44..144 px)
    title_text = f"SceneGIF  v{version}  轻量无模型版"
    _draw_centered_text(draw, IMG_W // 2, 34, title_text, f_title, (18, 20, 24))

    pill_text = "Apple Silicon · 安装后首次打开自动通过国内源一键补齐 AI 模型"
    pb = draw.textbbox((0, 0), pill_text, font=f_pill)
    pw = (pb[2] - pb[0]) + 44
    ph = 42
    px0 = (IMG_W - pw) // 2
    py0 = 96
    _draw_rounded_rect(
        draw,
        (px0, py0, px0 + pw, py0 + ph),
        radius=21,
        fill=(239, 241, 245),
        outline=(220, 224, 232),
        width=2,
    )
    _draw_centered_text(draw, IMG_W // 2, py0 + 8, pill_text, f_pill, (75, 85, 99))

    # Top Main Drag Card (logical y = 84..266 pt -> 168..532 px)
    card_margin = 52
    _draw_rounded_rect(
        draw,
        (card_margin, 166, IMG_W - card_margin, 536),
        radius=28,
        fill=(255, 255, 255),
        outline=(226, 230, 238),
        width=2,
    )

    # Subtle icon target rings behind SceneGIF.app (175, 166) and Applications (485, 166)
    ring_r = 96
    for lx, ly in ((175, 166), (485, 166)):
        cx, cy = lx * SCALE, ly * SCALE
        _draw_rounded_rect(
            draw,
            (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
            radius=36,
            fill=(249, 250, 251),
            outline=(235, 238, 244),
            width=2,
        )

    # Clean Drag Arrow in Center (logical x = 258..402, y = 166 pt)
    ax0, ax1, ay = 266 * SCALE, 394 * SCALE, 166 * SCALE
    _draw_centered_text(draw, IMG_W // 2, ay - 62, "拖入右侧安装", f_arrow, (24, 24, 27))
    # Shaft
    draw.line([(ax0, ay), (ax1 - 16, ay)], fill=(24, 24, 27), width=6)
    # Arrowhead
    draw.polygon(
        [(ax1, ay), (ax1 - 28, ay - 18), (ax1 - 22, ay), (ax1 - 28, ay + 18)],
        fill=(24, 24, 27),
    )
    _draw_centered_text(draw, IMG_W // 2, ay + 24, "Drag to Applications", f_hint, (130, 138, 152))

    # Bottom Helper Card (logical y = 282..438 pt -> 564..876 px)
    _draw_rounded_rect(
        draw,
        (card_margin, 564, IMG_W - card_margin, 876),
        radius=28,
        fill=(244, 246, 249),
        outline=(226, 230, 238),
        width=2,
    )

    # Subtle subtle slot pads behind bottom icons: (132, 342) and (528, 342)
    b_ring_r = 80
    for lx, ly in ((132, 342), (528, 342)):
        cx, cy = lx * SCALE, ly * SCALE
        _draw_rounded_rect(
            draw,
            (cx - b_ring_r, cy - b_ring_r, cx + b_ring_r, cy + b_ring_r),
            radius=28,
            fill=(255, 255, 255),
            outline=(229, 233, 240),
            width=2,
        )

    # Center 3-Step Guide Box between the two bottom icons (logical x = 212..448, y = 296..424)
    gx0, gy0, gx1, gy1 = 214 * SCALE, 298 * SCALE, 446 * SCALE, 424 * SCALE
    _draw_rounded_rect(
        draw,
        (gx0, gy0, gx1, gy1),
        radius=22,
        fill=(255, 255, 255),
        outline=(226, 230, 238),
        width=2,
    )
    _draw_centered_text(draw, (gx0 + gx1) // 2, gy0 + 22, "首次安装 3 步说明", f_section, (18, 20, 24))
    draw.line([(gx0 + 28, gy0 + 62), (gx1 - 28, gy0 + 62)], fill=(235, 238, 244), width=2)

    steps = [
        "① 将上方 SceneGIF 拖入 Applications",
        "② 若提示已损坏，双击左侧修复工具放行",
        "③ 打开后自动一键下载国内源 AI 模型",
    ]
    sy = gy0 + 82
    for line in steps:
        draw.text((gx0 + 30, sy), line, font=f_step, fill=(55, 65, 81))
        sy += 48

    # Save @2x and crisp downsampled @1x
    out_2x.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_2x, format="PNG")
    img_1x = img.resize((LOGICAL_W, LOGICAL_H), Image.Resampling.LANCZOS)
    img_1x.save(out_1x, format="PNG")


def write_gatekeeper_script(dest: Path) -> None:
    dest.write_text(GATEKEEPER_FIX_SCRIPT, encoding="utf-8", newline="\n")
    mode = dest.stat().st_mode
    dest.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def build_dmg(
    app_path: Path,
    ext_path: Optional[Path],
    icon_path: Optional[Path],
    version: str,
    output_dmg: Path,
    preview_bg: Optional[Path] = None,
) -> None:
    if not app_path.exists():
        raise FileNotFoundError(f"App bundle not found: {app_path}")

    with tempfile.TemporaryDirectory(prefix="scenegif_dmg_") as tmp:
        tmp_dir = Path(tmp)
        bg_2x = tmp_dir / "background@2x.png"
        bg_1x = tmp_dir / "background.png"
        render_dmg_background(bg_2x, bg_1x, version=version)

        if preview_bg is not None:
            preview_bg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bg_2x, preview_bg)
            print(f"[INFO] Saved DMG background preview -> {preview_bg}")

        # Combine @1x + @2x into HiDPI TIFF when macOS tiffutil is present
        bg_for_dmg = bg_1x
        tiffutil = shutil.which("tiffutil")
        if tiffutil:
            bg_tiff = tmp_dir / "background.tiff"
            proc = subprocess.run(
                [tiffutil, "-cathidpicheck", str(bg_1x), str(bg_2x), "-out", str(bg_tiff)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0 and bg_tiff.exists():
                bg_for_dmg = bg_tiff

        fix_script = tmp_dir / "首次打开修复工具.command"
        write_gatekeeper_script(fix_script)

        output_dmg.parent.mkdir(parents=True, exist_ok=True)
        if output_dmg.exists():
            output_dmg.unlink()

        vol_name = f"SceneGIF {version}"

        # Prefer dmgbuild for deterministic headless Finder layout (.DS_Store + background + icon positions)
        try:
            import dmgbuild  # type: ignore

            files: list = [
                (str(app_path), "SceneGIF.app"),
                (str(fix_script), "首次打开修复工具.command"),
            ]
            icon_locations = {
                "SceneGIF.app": (175, 166),
                "Applications": (485, 166),
                "首次打开修复工具.command": (132, 342),
            }
            if ext_path and ext_path.exists():
                files.append((str(ext_path), "browser_extension"))
                icon_locations["browser_extension"] = (528, 342)

            settings = {
                "format": "UDZO",
                "files": files,
                "symlinks": {"Applications": "/Applications"},
                "icon_locations": icon_locations,
                "background": str(bg_for_dmg),
                "window_rect": ((160, 120), (LOGICAL_W, LOGICAL_H)),
                "default_view": "icon-view",
                "show_status_bar": False,
                "show_tab_view": False,
                "show_toolbar": False,
                "show_pathbar": False,
                "show_sidebar": False,
                "icon_size": 76,
                "text_size": 12,
            }
            if icon_path and icon_path.exists():
                settings["icon"] = str(icon_path)

            dmgbuild.build_dmg(str(output_dmg), vol_name, settings=settings)
            print(f"[OK] Built visual macOS DMG via dmgbuild: {output_dmg} ({output_dmg.stat().st_size / (1024 * 1024):.1f} MB)")
            return
        except ImportError:
            print("[WARN] dmgbuild not installed; falling back to plain hdiutil DMG (without custom icon positions).")

        # Fallback: standard hdiutil DMG containing app + Applications symlink + fix tool + browser_extension
        stage = tmp_dir / "stage"
        stage.mkdir()
        shutil.copytree(app_path, stage / "SceneGIF.app", symlinks=True)
        os.symlink("/Applications", stage / "Applications")
        shutil.copy2(fix_script, stage / "首次打开修复工具.command")
        if ext_path and ext_path.exists():
            shutil.copytree(ext_path, stage / "browser_extension")
        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                vol_name,
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDZO",
                str(output_dmg),
            ],
            check=True,
        )
        print(f"[OK] Built fallback macOS DMG via hdiutil: {output_dmg}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build visual macOS DMG for SceneGIF Lite")
    parser.add_argument("--app", required=True, help="Path to SceneGIF.app")
    parser.add_argument("--ext", default="browser_extension", help="Path to browser_extension folder")
    parser.add_argument("--icon", default="SceneGIF.icns", help="Path to SceneGIF.icns")
    parser.add_argument("--version", default="1.2.2", help="Version string shown in DMG header")
    parser.add_argument("--output", required=True, help="Output .dmg path")
    parser.add_argument("--preview-bg", default="", help="Optional path to save @2x background PNG for visual check")
    args = parser.parse_args()

    build_dmg(
        app_path=Path(args.app).resolve(),
        ext_path=Path(args.ext).resolve() if args.ext else None,
        icon_path=Path(args.icon).resolve() if args.icon else None,
        version=args.version.strip().lstrip("vV"),
        output_dmg=Path(args.output).resolve(),
        preview_bg=Path(args.preview_bg).resolve() if args.preview_bg else None,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

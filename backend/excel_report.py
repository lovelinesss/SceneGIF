from .utils import get_report_filename, convert_jxl_to_jpeg
import os
import re
import struct
from pathlib import Path
from typing import List, Dict, Optional, Tuple


_EXCEL_SHEET_INVALID_RE = re.compile(r"[\[\]:*?/\\\r\n\t]+")


def _make_unique_sheet_name(raw_name: str, order_idx: int, used_lower: set) -> str:
    """
    Build a 100% Excel/WPS/Numbers-valid, unique worksheet name (<= 31 chars).
    Format: `01_视频名` (trimmed cleanly, forbidden chars stripped, deduplicated).
    """
    base = _strip_video_ext(raw_name or "")
    base = _EXCEL_SHEET_INVALID_RE.sub("_", base)
    base = re.sub(r"\s+", " ", base).strip(" '._-")
    if not base:
        base = f"视频{order_idx}"

    prefix = f"{order_idx:02d}_"
    max_body = max(1, 31 - len(prefix))
    candidate = (prefix + base[:max_body]).strip(" '")
    if not candidate or candidate.lower() == "history":
        candidate = f"{prefix}视频"

    if candidate.lower() not in used_lower:
        used_lower.add(candidate.lower())
        return candidate

    suffix_num = 2
    while True:
        suffix = f"_{suffix_num}"
        avail = max(1, 31 - len(prefix) - len(suffix))
        cand = (prefix + base[:avail].rstrip(" '._-") + suffix).strip(" '")
        if cand.lower() not in used_lower and cand.lower() != "history":
            used_lower.add(cand.lower())
            return cand
        suffix_num += 1


def _detect_scene_dimensions(gif_path: str) -> Tuple[int, int]:
    width, height = 320, 180
    try:
        with open(gif_path, 'rb') as f:
            header = f.read(10)
            if header[:3] == b'GIF':
                width, height = struct.unpack('<HH', header[6:10])
    except Exception:
        pass
    return max(width, 1), max(height, 1)


def _write_storyboard_sheet(
    workbook,
    worksheet,
    scenes: List[Dict],
    output_dir: str,
    temp_images_to_clean: List[Path],
    formats: Dict,
    banner_title: Optional[str] = None,
    back_to_sheet: Optional[str] = None,
    renumber_from_one: bool = False,
) -> None:
    """Populate a single storyboard worksheet with independent orientation, frozen header, GIFs, frames, and text."""
    # Determine orientation independently for THIS video's scenes
    is_vertical = False
    if scenes:
        w0, h0 = _detect_scene_dimensions(scenes[0]["gif_path"])
        if w0 < h0:
            is_vertical = True

    if is_vertical:
        col_width_chars = 22
        cell_pixel_width = 160
        max_w = 135
        max_h = 240
    else:
        col_width_chars = 40
        cell_pixel_width = 290
        max_w = 265
        max_h = 150

    worksheet.set_column('A:A', 8)                 # 序号
    worksheet.set_column('B:B', col_width_chars)   # 分镜画面
    worksheet.set_column('C:C', col_width_chars)   # 高清静图 (720p)
    worksheet.set_column('D:D', 10)                # 起点 (秒)
    worksheet.set_column('E:E', 10)                # 时长 (秒)
    worksheet.set_column('F:F', 40)                # 旁白/台词
    worksheet.set_column('G:G', 28)                # 画面描述
    worksheet.set_column('H:H', 20)                # 标签/景别
    worksheet.set_column('I:I', 24)                # 备注/音效

    header_row = 0
    if banner_title:
        worksheet.set_row(0, 30)
        if back_to_sheet:
            worksheet.merge_range(0, 0, 0, 7, banner_title, formats["banner"])
            safe_back = back_to_sheet.replace("'", "''")
            worksheet.write_url(0, 8, f"internal:'{safe_back}'!A1", formats["back_link"], string="← 返回总览目录")
        else:
            worksheet.merge_range(0, 0, 0, 8, banner_title, formats["banner"])
        header_row = 1

    headers = ['序号', '分镜画面', '高清静图 (720p)', '起点 (秒)', '时长 (秒)', '旁白/台词', '画面描述', '标签/景别', '备注/音效']
    worksheet.set_row(header_row, 28)
    for col_num, header in enumerate(headers):
        worksheet.write(header_row, col_num, header, formats["header"])

    worksheet.freeze_panes(header_row + 1, 0)

    row_num = header_row + 1
    for local_i, scene in enumerate(scenes, start=1):
        if renumber_from_one:
            index = local_i
        else:
            index = scene.get("index", local_i)
        start = round(float(scene.get("start", 0) or 0), 2)
        duration = round(float(scene.get("duration", 0) or 0), 2)
        gif_path = scene["gif_path"]
        frame_path = scene.get("frame_path")

        worksheet.write(row_num, 0, index, formats["center"])
        worksheet.write(row_num, 3, start, formats["center"])
        worksheet.write(row_num, 4, duration, formats["center"])

        width, height = _detect_scene_dimensions(gif_path)
        scale = min(max_w / width, max_h / height)
        display_w = width * scale
        display_h = height * scale

        row_height_points = (display_h + 20) / 1.33
        worksheet.set_row(row_num, row_height_points)

        x_offset = max((cell_pixel_width - display_w) / 2, 0) + 5

        img_to_insert = gif_path
        if gif_path.lower().endswith(".jxl"):
            tmp_gif_jpg = Path(output_dir) / f"_tmp_{Path(gif_path).stem}_anim.jpg"
            if convert_jxl_to_jpeg(gif_path, str(tmp_gif_jpg)):
                img_to_insert = str(tmp_gif_jpg)
                temp_images_to_clean.append(tmp_gif_jpg)

        try:
            worksheet.insert_image(row_num, 1, img_to_insert, {
                'x_scale': scale, 'y_scale': scale,
                'x_offset': x_offset, 'y_offset': 10,
                'positioning': 1,
                'object_position': 1
            })
            worksheet.write(row_num, 1, "", formats["center"])
        except Exception:
            worksheet.write(row_num, 1, "动图插入失败", formats["center"])

        if frame_path and os.path.exists(frame_path):
            try:
                frame_to_insert = frame_path
                if frame_path.lower().endswith(".jxl"):
                    tmp_frame_jpg = Path(output_dir) / f"_tmp_{Path(frame_path).stem}_frame.jpg"
                    if convert_jxl_to_jpeg(frame_path, str(tmp_frame_jpg)):
                        frame_to_insert = str(tmp_frame_jpg)
                        temp_images_to_clean.append(tmp_frame_jpg)

                r = width / height
                target_r = 1280 / 720
                if r > target_r:
                    fw = 1280
                    fh = int(1280 / r)
                else:
                    fh = 720
                    fw = int(720 * r)

                f_scale = min(max_w / max(fw, 1), max_h / max(fh, 1))
                f_display_w = fw * f_scale
                f_x_offset = max((cell_pixel_width - f_display_w) / 2, 0) + 5

                worksheet.insert_image(row_num, 2, frame_to_insert, {
                    'x_scale': f_scale, 'y_scale': f_scale,
                    'x_offset': f_x_offset, 'y_offset': 10,
                    'positioning': 1,
                    'object_position': 1
                })
            except Exception:
                pass
        worksheet.write(row_num, 2, "", formats["center"])

        speech_text = scene.get("text") or scene.get("golden_quote") or ""
        visual_desc = scene.get("visual_desc") or ""
        raw_tags = scene.get("tags") or ""
        try:
            from .visual_tagger import format_tags_for_table
            tags_text = format_tags_for_table(raw_tags)
        except Exception:
            tags_text = raw_tags
        vfx_tag = str(scene.get("vfx_tag") or "").strip()
        if vfx_tag:
            vfx_line = f"✨ 特效：{vfx_tag}"
            tags_text = f"{tags_text}\n{vfx_line}" if tags_text else vfx_line
        notes_text = scene.get("notes") or ""
        worksheet.write(row_num, 5, speech_text, formats["text_wrap"])
        worksheet.write(row_num, 6, visual_desc, formats["text_wrap"])
        worksheet.write(row_num, 7, tags_text, formats["text_wrap"])
        worksheet.write(row_num, 8, notes_text, formats["text_wrap"])
        row_num += 1


def generate_excel_report(video_filename: str, scene_results: List[Dict], output_dir: str, is_merged: bool = False) -> str:
    import xlsxwriter

    report_name = get_report_filename(video_filename, "分镜报告.xlsx")
    report_path = Path(output_dir) / report_name
    temp_images_to_clean: List[Path] = []

    workbook = xlsxwriter.Workbook(str(report_path))

    # Unified clean formats (macOS Excel / Windows Excel / WPS / Numbers compatible)
    formats = {
        "header": workbook.add_format({
            'bold': True, 'font_name': '微软雅黑', 'font_size': 10.5,
            'align': 'center', 'valign': 'vcenter',
            'bg_color': '#F5F5F7', 'font_color': '#18181B',
            'border': 1, 'border_color': '#D4D4D8',
        }),
        "center": workbook.add_format({
            'font_name': '微软雅黑', 'font_size': 10,
            'align': 'center', 'valign': 'vcenter',
            'border': 1, 'border_color': '#E4E4E7',
        }),
        "banner": workbook.add_format({
            'bold': True, 'font_name': '微软雅黑', 'font_size': 12,
            'align': 'left', 'valign': 'vcenter', 'indent': 1,
            'bg_color': '#1F2328', 'font_color': '#FFFFFF',
            'border': 1, 'border_color': '#30363D',
        }),
        "back_link": workbook.add_format({
            'bold': True, 'font_name': '微软雅黑', 'font_size': 10,
            'align': 'center', 'valign': 'vcenter',
            'bg_color': '#1F2328', 'font_color': '#93C5FD', 'underline': 1,
            'border': 1, 'border_color': '#30363D',
        }),
        "text_wrap": workbook.add_format({
            'font_name': '微软雅黑', 'font_size': 10,
            'text_wrap': True, 'align': 'center', 'valign': 'vcenter',
            'border': 1, 'border_color': '#E4E4E7',
        }),
    }

    valid_scenes = [s for s in scene_results if s.get("gif_path") and os.path.exists(s["gif_path"])]

    # Group scenes by video name in original insertion order when merged
    video_groups: List[Tuple[str, List[Dict]]] = []
    if is_merged and valid_scenes:
        group_map: Dict[str, List[Dict]] = {}
        for s in valid_scenes:
            v_name = str(s.get("_video_name") or "").strip() or "未知视频"
            if v_name not in group_map:
                group_map[v_name] = []
                video_groups.append((v_name, group_map[v_name]))
            group_map[v_name].append(s)

    if is_merged and len(video_groups) >= 2:
        # Multi-sheet merged workbook: 1 dedicated storyboard worksheet per video (no overview TOC sheet)
        used_sheet_names = set()
        for idx, (v_name, g_scenes) in enumerate(video_groups, start=1):
            sh_name = _make_unique_sheet_name(v_name, idx, used_sheet_names)
            ws = workbook.add_worksheet(sh_name)
            display_name = _strip_video_ext(v_name)
            total_dur = round(sum(float(sc.get("duration") or 0) for sc in g_scenes), 1)
            banner = f"视频：{display_name}（共 {len(g_scenes)} 镜 · {total_dur}s）"
            _write_storyboard_sheet(
                workbook,
                ws,
                g_scenes,
                output_dir,
                temp_images_to_clean,
                formats,
                banner_title=banner,
                back_to_sheet=None,
                renumber_from_one=True,
            )
    else:
        worksheet = workbook.add_worksheet("分镜列表")
        _write_storyboard_sheet(
            workbook,
            worksheet,
            valid_scenes,
            output_dir,
            temp_images_to_clean,
            formats,
            banner_title=None,
            back_to_sheet=None,
            renumber_from_one=False,
        )

    workbook.close()

    # Safely clean up temporary converted JPEG files after Excel is packaged
    for tmp_f in temp_images_to_clean:
        try:
            if os.path.exists(tmp_f):
                os.remove(tmp_f)
        except Exception:
            pass

    return str(report_path)


def _strip_video_ext(filename: str) -> str:
    name = (filename or "").strip()
    if not name:
        return "未命名视频"
    lower = name.lower()
    for ext in (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv"):
        if lower.endswith(ext):
            stripped = name[:-len(ext)].strip()
            return stripped or name
    return name


def _merge_scenes_script(scenes: List[Dict], mode: str = "paragraph") -> str:
    """
    Merge scene speech texts into either:
      - 'paragraph': clean continuous flowing script (default)
      - 'lines': one non-empty scene per line
    """
    import re

    chunks: List[str] = []
    for sc in scenes or []:
        raw = str(sc.get("text") or sc.get("golden_quote") or "").strip()
        if not raw:
            continue
        if mode == "lines":
            cleaned = re.sub(r"\s*\r?\n\s*", " ", raw).strip()
        else:
            # Collapse internal newlines cleanly without introducing awkward spaces between CJK chars
            parts = [p.strip() for p in re.split(r"\r?\n+", raw) if p.strip()]
            cleaned = ""
            for p in parts:
                if not cleaned:
                    cleaned = p
                elif cleaned[-1].isascii() and cleaned[-1].isalnum() and p[0].isascii() and p[0].isalnum():
                    cleaned += " " + p
                else:
                    cleaned += p
        if not cleaned:
            continue
        if chunks and chunks[-1] == cleaned:
            continue
        chunks.append(cleaned)

    if not chunks:
        return ""
    if mode == "lines":
        return "\n".join(chunks)

    merged = ""
    for c in chunks:
        if not merged:
            merged = c
        elif merged[-1].isascii() and merged[-1].isalnum() and c[0].isascii() and c[0].isalnum():
            merged += " " + c
        else:
            merged += c
    return merged


def _resolve_scene_image_path(scene: Dict, output_dir: str) -> str:
    """Return best existing image path for a scene (HD still frame first, then GIF/WebP)."""
    candidates = [
        scene.get("frame_path"),
        os.path.join(output_dir, scene.get("frame_filename", "")) if output_dir and scene.get("frame_filename") else "",
        scene.get("gif_path"),
        os.path.join(output_dir, scene.get("gif_filename", "")) if output_dir and scene.get("gif_filename") else "",
        scene.get("webp_path"),
        os.path.join(output_dir, scene.get("webp_filename", "")) if output_dir and scene.get("webp_filename") else "",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return str(c)
    return ""


def build_script_export_rows(jobs: List[Dict]) -> List[Dict]:
    """Build structured preview rows (1 row = 1 video + full scene list for storyboard multi-sheet preview)."""
    rows: List[Dict] = []
    for job in jobs:
        if not job:
            continue
        scenes = job.get("scenes") or []
        out_dir = str(job.get("output_dir") or "")
        cover_candidates: List[Dict] = []
        seen_paths = set()
        preview_scenes: List[Dict] = []
        for s_i, sc in enumerate(scenes, start=1):
            img_p = _resolve_scene_image_path(sc, out_dir)
            if img_p and img_p not in seen_paths:
                seen_paths.add(img_p)
                if len(cover_candidates) < 16:
                    cover_candidates.append({
                        "scene_index": sc.get("index", len(cover_candidates) + 1),
                        "path": img_p,
                        "start": round(float(sc.get("start") or 0), 1),
                    })

            frame_p = sc.get("frame_path") or (os.path.join(out_dir, sc.get("frame_filename", "")) if out_dir and sc.get("frame_filename") else "")
            if frame_p and not os.path.isfile(frame_p):
                frame_p = ""
            gif_p = sc.get("gif_path") or (os.path.join(out_dir, sc.get("gif_filename", "")) if out_dir and sc.get("gif_filename") else "")
            if gif_p and not os.path.isfile(gif_p):
                gif_p = ""
            webp_p = sc.get("webp_path") or (os.path.join(out_dir, sc.get("webp_filename", "")) if out_dir and sc.get("webp_filename") else "")
            if webp_p and not os.path.isfile(webp_p):
                webp_p = ""

            preview_scenes.append({
                "index": sc.get("index", s_i),
                "start": round(float(sc.get("start") or 0), 2),
                "end": round(float(sc.get("end") or 0), 2),
                "duration": round(float(sc.get("duration") or 0), 2),
                "text": str(sc.get("text") or sc.get("golden_quote") or "").strip(),
                "tags": str(sc.get("tags") or "").strip(),
                "visual_desc": str(sc.get("visual_desc") or "").strip(),
                "notes": str(sc.get("notes") or "").strip(),
                "frame_path": str(frame_p or img_p or ""),
                "gif_path": str(gif_p or webp_p or ""),
            })

        total_dur = 0.0
        if scenes:
            try:
                total_dur = max(
                    float(scenes[-1].get("end") or 0.0),
                    sum(float(s.get("duration") or 0.0) for s in scenes),
                )
            except Exception:
                total_dur = 0.0

        rows.append({
            "job_id": job.get("job_id") or "",
            "product": str(job.get("product_name") or "").strip(),
            "video_name": _strip_video_ext(job.get("video_filename") or "未命名视频"),
            "original_filename": job.get("video_filename") or "",
            "full_script": _merge_scenes_script(scenes, mode="paragraph"),
            "line_script": _merge_scenes_script(scenes, mode="lines"),
            "cover_path": cover_candidates[0]["path"] if cover_candidates else "",
            "cover_candidates": cover_candidates,
            "scene_count": len(scenes),
            "duration": round(total_dur, 1),
            "created_at": job.get("created_at") or "",
            "scenes": preview_scenes,
        })
    return rows


def generate_multi_video_storyboard_excel(
    jobs: List[Dict],
    output_dir: str,
    row_overrides: Optional[List[Dict]] = None,
) -> Tuple[str, int, int]:
    """
    Generate ONE multi-worksheet Excel workbook directly from selected historical jobs (no TOC overview sheet):
      - Sheet 1..N: 1 dedicated storyboard worksheet per video (`01_视频A`, `02_视频B`, ...)
                    with independent orientation, frozen headers, GIF + HD frame, AI tags.
      - Supports per-scene selection filtering via `selected_scene_positions` (0-based indices per job);
        exported scenes are renumbered cleanly 1..K on each sub-sheet.
    Returns: (report_path, sheet_count, total_exported_scenes)
    """
    from datetime import datetime
    import xlsxwriter

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    overrides = row_overrides or []

    prepared_entries: List[Dict] = []
    for idx, job in enumerate(jobs):
        if not job:
            continue
        ov = overrides[idx] if idx < len(overrides) and isinstance(overrides[idx], dict) else {}
        out_dir = str(job.get("output_dir") or "")
        raw_name = str(ov.get("video_name") or job.get("video_filename") or f"视频{idx + 1}").strip()
        display_name = _strip_video_ext(raw_name)
        product_name = str(ov.get("product") if ov.get("product") is not None else (job.get("product_name") or "")).strip()

        has_pos_filter = isinstance(ov.get("selected_scene_positions"), list)
        allowed_positions = set(int(p) for p in ov["selected_scene_positions"]) if has_pos_filter else None

        valid_scenes: List[Dict] = []
        for pos0, sc in enumerate(job.get("scenes") or []):
            if allowed_positions is not None and pos0 not in allowed_positions:
                continue
            sc_copy = dict(sc)
            gif_p = sc_copy.get("gif_path") or (os.path.join(out_dir, sc_copy.get("gif_filename", "")) if out_dir and sc_copy.get("gif_filename") else "")
            frame_p = sc_copy.get("frame_path") or (os.path.join(out_dir, sc_copy.get("frame_filename", "")) if out_dir and sc_copy.get("frame_filename") else "")
            if not (gif_p and os.path.isfile(gif_p)):
                gif_p = _resolve_scene_image_path(sc_copy, out_dir)
            if not (frame_p and os.path.isfile(frame_p)):
                frame_p = ""
            if gif_p and os.path.isfile(gif_p):
                sc_copy["gif_path"] = gif_p
                sc_copy["frame_path"] = frame_p
                valid_scenes.append(sc_copy)

        if not valid_scenes:
            continue

        total_dur = round(sum(float(sc.get("duration") or 0) for sc in valid_scenes), 1)
        prepared_entries.append({
            "display_name": display_name,
            "product": product_name,
            "scenes": valid_scenes,
            "total_dur": total_dur,
        })

    if not prepared_entries:
        raise ValueError("请至少勾选 1 个有效分镜后再导出")

    if len(prepared_entries) == 1:
        safe_single = _EXCEL_SHEET_INVALID_RE.sub("_", prepared_entries[0]["display_name"]).strip(" ._") or "分镜脚本"
        report_path = Path(output_dir) / f"{safe_single}_分镜脚本_{timestamp}.xlsx"
    else:
        report_path = Path(output_dir) / f"分镜脚本合集_{timestamp}.xlsx"

    temp_images_to_clean: List[Path] = []
    workbook = xlsxwriter.Workbook(str(report_path))

    formats = {
        "header": workbook.add_format({
            'bold': True, 'font_name': '微软雅黑', 'font_size': 10.5,
            'align': 'center', 'valign': 'vcenter',
            'bg_color': '#F5F5F7', 'font_color': '#18181B',
            'border': 1, 'border_color': '#D4D4D8',
        }),
        "center": workbook.add_format({
            'font_name': '微软雅黑', 'font_size': 10,
            'align': 'center', 'valign': 'vcenter',
            'border': 1, 'border_color': '#E4E4E7',
        }),
        "banner": workbook.add_format({
            'bold': True, 'font_name': '微软雅黑', 'font_size': 12,
            'align': 'left', 'valign': 'vcenter', 'indent': 1,
            'bg_color': '#1F2328', 'font_color': '#FFFFFF',
            'border': 1, 'border_color': '#30363D',
        }),
        "back_link": workbook.add_format({
            'bold': True, 'font_name': '微软雅黑', 'font_size': 10,
            'align': 'center', 'valign': 'vcenter',
            'bg_color': '#1F2328', 'font_color': '#93C5FD', 'underline': 1,
            'border': 1, 'border_color': '#30363D',
        }),
        "text_wrap": workbook.add_format({
            'font_name': '微软雅黑', 'font_size': 10,
            'text_wrap': True, 'align': 'center', 'valign': 'vcenter',
            'border': 1, 'border_color': '#E4E4E7',
        }),
    }

    used_sheet_names = set()
    total_exported_scenes = 0
    for idx, entry in enumerate(prepared_entries, start=1):
        sh_name = _make_unique_sheet_name(entry["display_name"], idx, used_sheet_names)
        ws = workbook.add_worksheet(sh_name)
        prod_tag = f"[{entry['product']}] " if entry["product"] else ""
        banner = f"视频：{prod_tag}{entry['display_name']}（共 {len(entry['scenes'])} 镜 · {entry['total_dur']}s）"
        _write_storyboard_sheet(
            workbook,
            ws,
            entry["scenes"],
            output_dir,
            temp_images_to_clean,
            formats,
            banner_title=banner,
            back_to_sheet=None,
            renumber_from_one=True,
        )
        total_exported_scenes += len(entry["scenes"])

    workbook.close()

    for tmp_f in temp_images_to_clean:
        try:
            if os.path.exists(tmp_f):
                os.remove(tmp_f)
        except Exception:
            pass

    return str(report_path), len(prepared_entries), total_exported_scenes


def _estimate_wrapped_lines(text: str, chars_per_line: float) -> int:
    """Estimate wrapped display line count in Excel (CJK counts ~1.85 width units, ASCII ~1.0)."""
    if not text:
        return 1
    total_lines = 0
    for para in str(text).split("\n"):
        if not para:
            total_lines += 1
            continue
        units = 0.0
        for ch in para:
            units += 1.85 if ord(ch) > 127 else 1.0
        total_lines += max(1, int((units + chars_per_line - 0.01) // chars_per_line))
    return max(1, total_lines)


def generate_batch_script_excel(rows: List[Dict], output_dir: str) -> str:
    """
    Generate a clean 1-row-per-video minimalist script Excel workbook:
      Col A: 视频封面 (embedded HD cover image, aspect-ratio preserved & centered)
      Col B: 视频名称
      Col C: 完整口播脚本 (clean flowing paragraph, wrapped)
    """
    from datetime import datetime
    import tempfile
    import xlsxwriter
    from PIL import Image, ImageOps

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = Path(output_dir) / f"视频脚本总表_{timestamp}.xlsx"

    workbook = xlsxwriter.Workbook(str(report_path))
    worksheet = workbook.add_worksheet("视频脚本总表")
    worksheet.freeze_panes(1, 0)
    worksheet.set_default_row(hide_unused_rows=False)

    # Clean studio-grade styling
    header_fmt = workbook.add_format({
        "bold": True,
        "font_name": "微软雅黑",
        "font_size": 11,
        "bg_color": "#1F2328",
        "font_color": "#FFFFFF",
        "align": "center",
        "valign": "vcenter",
        "border": 1,
        "border_color": "#30363D",
    })

    def _make_row_formats(bg_hex: str):
        idx_cell_fmt = workbook.add_format({
            "bold": True,
            "font_name": "微软雅黑",
            "font_size": 10.5,
            "font_color": "#475569",
            "bg_color": bg_hex,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "border_color": "#E2E8F0",
        })
        product_cell_fmt = workbook.add_format({
            "bold": True,
            "font_name": "微软雅黑",
            "font_size": 10.5,
            "font_color": "#0F172A",
            "bg_color": bg_hex,
            "align": "center",
            "valign": "vcenter",
            "text_wrap": True,
            "border": 1,
            "border_color": "#E2E8F0",
        })
        img_cell_fmt = workbook.add_format({
            "font_name": "微软雅黑",
            "font_size": 10,
            "font_color": "#64748B",
            "bg_color": bg_hex,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "border_color": "#E2E8F0",
        })
        title_cell_fmt = workbook.add_format({
            "bold": True,
            "font_name": "微软雅黑",
            "font_size": 10.5,
            "font_color": "#0F172A",
            "bg_color": bg_hex,
            "align": "left",
            "valign": "vcenter",
            "text_wrap": True,
            "border": 1,
            "border_color": "#E2E8F0",
        })
        script_cell_fmt = workbook.add_format({
            "font_name": "微软雅黑",
            "font_size": 10.5,
            "font_color": "#1E293B",
            "bg_color": bg_hex,
            "align": "left",
            "valign": "vcenter",
            "text_wrap": True,
            "border": 1,
            "border_color": "#E2E8F0",
        })
        return idx_cell_fmt, product_cell_fmt, img_cell_fmt, title_cell_fmt, script_cell_fmt

    row_fmts = (_make_row_formats("#FFFFFF"), _make_row_formats("#F8FAFC"))

    # Column dimensions (Excel width units -> approx pixels: px ≈ width * 7 + 5)
    COL_IDX_WIDTH = 7
    COL_PRODUCT_WIDTH = 18
    COL_IMG_WIDTH = 22    # ~159 px
    COL_IMG_PX = 159
    COL_NAME_WIDTH = 26
    COL_SCRIPT_WIDTH = 92

    worksheet.set_column(0, 0, COL_IDX_WIDTH)
    worksheet.set_column(1, 1, COL_PRODUCT_WIDTH)
    worksheet.set_column(2, 2, COL_IMG_WIDTH)
    worksheet.set_column(3, 3, COL_NAME_WIDTH)
    worksheet.set_column(4, 4, COL_SCRIPT_WIDTH)

    headers = ["序号", "产品", "视频封面", "视频名称", "完整口播脚本"]
    worksheet.set_row(0, 32)
    for c_idx, h in enumerate(headers):
        worksheet.write(0, c_idx, h, header_fmt)

    temp_dir = Path(tempfile.mkdtemp(prefix="scenegif_script_xls_"))
    try:
        for r_idx, row in enumerate(rows, start=1):
            idx_fmt, prod_fmt, img_fmt, title_fmt, script_fmt = row_fmts[(r_idx - 1) % 2]
            product_name = str(row.get("product") or "").strip()
            video_name = str(row.get("video_name") or "").strip() or f"视频 {r_idx}"
            script_text = str(row.get("script") if row.get("script") is not None else (row.get("full_script") or "")).strip()
            cover_path = str(row.get("cover_path") or "").strip()

            prepared_img = None
            disp_w = 0
            disp_h = 0

            if cover_path and os.path.isfile(cover_path):
                try:
                    src_path = cover_path
                    if cover_path.lower().endswith(".jxl"):
                        jxl_tmp = temp_dir / f"jxl_{r_idx}.jpg"
                        if convert_jxl_to_jpeg(cover_path, str(jxl_tmp)):
                            src_path = str(jxl_tmp)

                    with Image.open(src_path) as im:
                        im = ImageOps.exif_transpose(im)
                        if im.mode != "RGB":
                            im = im.convert("RGB")
                        orig_w, orig_h = im.size
                        if orig_w > 0 and orig_h > 0:
                            if orig_h >= orig_w:
                                # Portrait / square cover (e.g. 9:16 Douyin)
                                max_w, max_h = 132, 196
                            else:
                                # Landscape cover (e.g. 16:9)
                                max_w, max_h = 144, 108
                            scale = min(max_w / orig_w, max_h / orig_h)
                            disp_w = max(24, int(round(orig_w * scale)))
                            disp_h = max(24, int(round(orig_h * scale)))
                            resized = im.resize((disp_w, disp_h), Image.Resampling.LANCZOS)
                            out_jpg = temp_dir / f"cover_{r_idx}.jpg"
                            resized.save(str(out_jpg), format="JPEG", quality=90, dpi=(96, 96))
                            prepared_img = str(out_jpg)
                except Exception:
                    prepared_img = None

            # Compute balanced row height (points) accommodating BOTH cover image and full script
            img_pts = ((disp_h + 18) * 0.75) if prepared_img else 64.0
            prod_lines = _estimate_wrapped_lines(product_name, chars_per_line=COL_PRODUCT_WIDTH - 2)
            name_lines = _estimate_wrapped_lines(video_name, chars_per_line=COL_NAME_WIDTH - 3)
            script_lines = _estimate_wrapped_lines(script_text, chars_per_line=COL_SCRIPT_WIDTH - 5)
            text_pts = max(prod_lines, name_lines, script_lines) * 16.5 + 26.0
            row_pts = min(409.0, max(img_pts, text_pts, 108.0 if prepared_img else 64.0))
            worksheet.set_row(r_idx, round(row_pts, 1))

            # Col 0: Index (1, 2, 3...)
            worksheet.write(r_idx, 0, r_idx, idx_fmt)

            # Col 1: Product
            worksheet.write(r_idx, 1, product_name, prod_fmt)

            # Col 2: Cover image centered neatly inside cell
            worksheet.write(r_idx, 2, "" if prepared_img else "无封面", img_fmt)
            if prepared_img:
                row_px = row_pts / 0.75
                x_off = max(5, int(round((COL_IMG_PX - disp_w) / 2)))
                y_off = max(5, int(round((row_px - disp_h) / 2)))
                worksheet.insert_image(r_idx, 2, prepared_img, {
                    "x_offset": x_off,
                    "y_offset": y_off,
                    "x_scale": 1.0,
                    "y_scale": 1.0,
                    "positioning": 1,
                })

            # Col 3: Video name
            worksheet.write(r_idx, 3, video_name, title_fmt)

            # Col 4: Full script
            worksheet.write(r_idx, 4, script_text or "（无口播文案）", script_fmt)

        workbook.close()
    finally:
        import shutil as _shutil
        try:
            _shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass

    return str(report_path)

import os
import sys
import sqlite3
import shutil
import logging
import subprocess
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Optional, Any
from .utils import convert_jxl_to_jpeg, get_ffmpeg_path, get_subprocess_kwargs

logger = logging.getLogger(__name__)

# Determine Base Directory (respects SCENEGIF_APP_ROOT when loaded via hot-update overlay)
_ENV_APP_ROOT = os.environ.get("SCENEGIF_APP_ROOT")
if _ENV_APP_ROOT:
    BASE_DIR = Path(_ENV_APP_ROOT)
elif getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent.parent

DATA_DIR = BASE_DIR / "data"
LIBRARY_MEDIA_DIR = DATA_DIR / "library_media"
DB_PATH = DATA_DIR / "inspiration.db"
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm", ".mkv")

FAV_VIDEO_QUALITY_PRESETS: Dict[str, Dict[str, str]] = {
    "360p": {
        "vf": "scale='if(lt(iw,ih),trunc(min(360,iw)/2)*2,-2)':'if(lt(iw,ih),-2,trunc(min(360,ih)/2)*2)'",
        "crf": "25",
        "audio_bitrate": "96k",
    },
    "480p": {
        "vf": "scale='if(lt(iw,ih),trunc(min(480,iw)/2)*2,-2)':'if(lt(iw,ih),-2,trunc(min(480,ih)/2)*2)'",
        "crf": "24",
        "audio_bitrate": "96k",
    },
    "720p": {
        "vf": "scale='if(lt(iw,ih),trunc(min(720,iw)/2)*2,-2)':'if(lt(iw,ih),-2,trunc(min(720,ih)/2)*2)'",
        "crf": "24",
        "audio_bitrate": "128k",
    },
    "original": {
        "vf": "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "crf": "23",
        "audio_bitrate": "128k",
    },
}
DEFAULT_FAV_VIDEO_QUALITY = "480p"


def _index_local_videos() -> List[Path]:
    """Collect candidate playable video files from local outputs and downloads directories."""
    videos: List[Path] = []
    outputs_dir = DATA_DIR / "outputs"
    if outputs_dir.exists():
        try:
            for sub in outputs_dir.iterdir():
                if sub.is_dir():
                    for entry in sub.iterdir():
                        if entry.is_file() and entry.suffix.lower() in VIDEO_EXTS:
                            videos.append(entry)
                elif sub.is_file() and sub.suffix.lower() in VIDEO_EXTS:
                    videos.append(sub)
        except Exception:
            pass

    downloads_dir = DATA_DIR / "downloads"
    if downloads_dir.exists():
        try:
            for entry in downloads_dir.iterdir():
                if entry.is_file() and entry.suffix.lower() in VIDEO_EXTS:
                    videos.append(entry)
        except Exception:
            pass
    return videos


def _find_source_video_for_favorite(
    source_video: str,
    explicit_video_path: Optional[str] = None,
    hint_media_path: Optional[str] = None,
    indexed_videos: Optional[List[Path]] = None,
) -> Optional[str]:
    """Resolve the original playable source video for a favorite scene."""
    if explicit_video_path and os.path.isfile(explicit_video_path):
        return str(explicit_video_path)

    # Check the job output folder inferred from gif_path / frame_path (e.g. <output_dir>/gifs/scene_001.gif)
    if hint_media_path:
        try:
            p = Path(hint_media_path)
            for parent in [p.parent, p.parent.parent]:
                if parent.exists() and parent.is_dir() and parent != LIBRARY_MEDIA_DIR:
                    local_vids = [
                        e for e in parent.iterdir()
                        if e.is_file() and e.suffix.lower() in VIDEO_EXTS
                    ]
                    if local_vids:
                        local_vids.sort(key=lambda x: x.stat().st_size, reverse=True)
                        return str(local_vids[0])
        except Exception:
            pass

    src_name = (source_video or "").strip()
    if not src_name:
        return None
    stem_hint = Path(src_name).stem
    if not stem_hint:
        return None

    candidates = indexed_videos if indexed_videos is not None else _index_local_videos()
    if not candidates:
        return None

    # 1. Exact filename match
    for c in candidates:
        if c.name == src_name:
            return str(c)

    # 2. Exact stem match
    for c in candidates:
        if c.stem == stem_hint:
            return str(c)

    # 3. Substring stem match (prefer longest overlap)
    matches = [c for c in candidates if stem_hint in c.stem or c.stem in stem_hint]
    if matches:
        matches.sort(key=lambda c: len(c.stem), reverse=True)
        return str(matches[0])

    return None


def _clip_favorite_video(
    src_video: str,
    start_time: float,
    end_time: float,
    duration: float,
    dest_path: Path,
    video_quality: str = DEFAULT_FAV_VIDEO_QUALITY,
) -> bool:
    """Extract a standalone H.264/AAC MP4 clip (with audio) for permanent library playback."""
    if not src_video or not os.path.isfile(src_video):
        return False

    start = max(0.0, float(start_time or 0.0))
    seg_dur = (float(end_time) - start) if (end_time and float(end_time) > start) else float(duration or 0.0)
    if seg_dur <= 0.0:
        seg_dur = 3.0
    seg_dur = max(0.4, seg_dur)

    preset_key = (video_quality or DEFAULT_FAV_VIDEO_QUALITY).strip().lower()
    preset = FAV_VIDEO_QUALITY_PRESETS.get(preset_key, FAV_VIDEO_QUALITY_PRESETS[DEFAULT_FAV_VIDEO_QUALITY])

    try:
        ffmpeg = get_ffmpeg_path()
        cmd = [
            ffmpeg,
            "-y",
            "-ss", f"{start:.3f}",
            "-i", str(src_video),
            "-t", f"{seg_dur:.3f}",
            "-vf", preset["vf"],
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", preset["crf"],
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", preset["audio_bitrate"],
            "-sn",
            "-movflags", "+faststart",
            str(dest_path),
        ]
        res = subprocess.run(
            cmd,
            capture_output=True,
            timeout=60,
            **get_subprocess_kwargs(),
        )
        if res.returncode == 0 and dest_path.exists() and dest_path.stat().st_size > 1024:
            return True
        logger.warning(f"FFmpeg favorite clip failed (rc={res.returncode}): {res.stderr[-300:] if res.stderr else ''}")
    except Exception as e:
        logger.warning(f"Failed to clip favorite video segment: {e}")

    try:
        if dest_path.exists():
            dest_path.unlink()
    except Exception:
        pass
    return False


def init_db():
    """Ensure data directories and SQLite database table exist, with automatic column migrations."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LIBRARY_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS favorites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_video TEXT NOT NULL,
                scene_index INTEGER DEFAULT 0,
                start_time REAL DEFAULT 0.0,
                end_time REAL DEFAULT 0.0,
                duration REAL DEFAULT 0.0,
                gif_path TEXT,
                frame_path TEXT,
                video_path TEXT DEFAULT '',
                text TEXT,
                golden_quote TEXT DEFAULT '',
                fav_type TEXT DEFAULT 'all',
                tags TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Check and migrate columns if upgrading from earlier version
        cursor.execute("PRAGMA table_info(favorites)")
        cols = [col[1] for col in cursor.fetchall()]
        if "golden_quote" not in cols:
            cursor.execute("ALTER TABLE favorites ADD COLUMN golden_quote TEXT DEFAULT ''")
        if "fav_type" not in cols:
            cursor.execute("ALTER TABLE favorites ADD COLUMN fav_type TEXT DEFAULT 'all'")
        if "video_path" not in cols:
            cursor.execute("ALTER TABLE favorites ADD COLUMN video_path TEXT DEFAULT ''")
            
        conn.commit()


def add_favorite(
    source_video: str,
    scene_index: int,
    start_time: float,
    end_time: float,
    duration: float,
    gif_path: Optional[str] = None,
    frame_path: Optional[str] = None,
    text: str = "",
    golden_quote: str = "",
    fav_type: str = "all",
    tags: str = "",
    notes: str = "",
    video_path: Optional[str] = None,
    video_quality: str = DEFAULT_FAV_VIDEO_QUALITY
) -> Dict[str, Any]:
    """
    Save a scene or specific component (visual/quote/text) to the inspiration database.
    Copies static frame and clipped MP4 (with audio) to permanent library_media directory so they never get lost.
    Skips redundant large GIF copy when both static frame and clipped MP4 are saved.
    """
    init_db()
    
    fav_type = (fav_type or "all").strip()
    # Pure quote or text collections must never store or copy media
    if fav_type.lower() in ("quote", "text"):
        gif_path = None
        frame_path = None
        video_path = None
    
    # 1. Copy media to permanent storage
    perm_gif = None
    perm_frame = None
    perm_video = ""
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]

    if frame_path and os.path.exists(frame_path):
        ext = Path(frame_path).suffix or ".jpg"
        dest_filename = f"fav_{timestamp_str}_scene{scene_index:03d}_frame{ext}"
        dest_path = LIBRARY_MEDIA_DIR / dest_filename
        try:
            shutil.copy2(frame_path, dest_path)
            perm_frame = str(dest_path)
        except Exception as e:
            logger.error(f"Failed to copy frame to library_media: {e}")
            perm_frame = str(frame_path)

    # 1.2 Clip standalone MP4 segment with audio to permanent library_media storage
    if fav_type.lower() not in ("quote", "text"):
        src_video = _find_source_video_for_favorite(
            source_video=source_video,
            explicit_video_path=video_path,
            hint_media_path=gif_path or frame_path,
        )
        if src_video:
            clip_dest = LIBRARY_MEDIA_DIR / f"fav_{timestamp_str}_scene{scene_index:03d}.mp4"
            if _clip_favorite_video(
                src_video,
                start_time,
                end_time,
                duration,
                clip_dest,
                video_quality=video_quality,
            ):
                perm_video = str(clip_dest)

    # Only copy legacy GIF as fallback when MP4 clip or static frame is unavailable
    if gif_path and os.path.exists(gif_path) and not (perm_video and perm_frame):
        ext = Path(gif_path).suffix or ".gif"
        dest_filename = f"fav_{timestamp_str}_scene{scene_index:03d}{ext}"
        dest_path = LIBRARY_MEDIA_DIR / dest_filename
        try:
            shutil.copy2(gif_path, dest_path)
            perm_gif = str(dest_path)
        except Exception as e:
            logger.error(f"Failed to copy gif to library_media: {e}")
            perm_gif = str(gif_path)

    # 1.5 AI Visual & Script Auto-Tagging (when media is present or tags is empty)
    tags = (tags or "").strip()
    try:
        from .visual_tagger import predict_tags_for_scene, get_tag_dictionary
        visual_tag_names = {t["tag"] for t in get_tag_dictionary() if t.get("category") == "visual"}
        existing_tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        has_visual_tag = any(t in visual_tag_names or t.endswith("使用动作") for t in existing_tag_list)

        if not tags or (fav_type == "visual" and not has_visual_tag) or (fav_type in ("all", "combo") and not has_visual_tag and (perm_frame or perm_gif)):
            ai_tags = predict_tags_for_scene(
                frame_path=perm_frame or frame_path,
                gif_path=perm_gif or gif_path,
                text=text,
                golden_quote=golden_quote,
                scene_index=scene_index or 1,
                fav_type=fav_type
            )
            if fav_type == "visual" and ai_tags:
                tags = ai_tags
            elif ai_tags:
                for at in [x.strip() for x in ai_tags.split(",") if x.strip()]:
                    if at not in existing_tag_list:
                        existing_tag_list.append(at)
                tags = ", ".join(existing_tag_list)
    except Exception as e:
        logger.warning(f"Auto visual tagging on add_favorite skipped: {e}")

    # 2. Insert into SQLite
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO favorites 
            (source_video, scene_index, start_time, end_time, duration, gif_path, frame_path, video_path, text, golden_quote, fav_type, tags, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            source_video,
            scene_index,
            start_time,
            end_time,
            duration,
            perm_gif,
            perm_frame,
            perm_video,
            text.strip(),
            golden_quote.strip(),
            fav_type or "all",
            tags.strip(),
            notes.strip(),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))
        conn.commit()
        fav_id = cursor.lastrowid
        
        cursor.execute("SELECT * FROM favorites WHERE id = ?", (fav_id,))
        row = cursor.fetchone()
        item = dict(row)
        item["video_is_full"] = False
        return item


def list_favorites(
    search: Optional[str] = None, 
    tag: Optional[str] = None,
    fav_type: Optional[str] = None
) -> List[Dict[str, Any]]:
    """List all favorites with optional search, tag, and fav_type filters."""
    init_db()
    query = "SELECT * FROM favorites WHERE 1=1"
    params = []
    
    if search:
        query += " AND (text LIKE ? OR golden_quote LIKE ? OR source_video LIKE ? OR notes LIKE ? OR tags LIKE ?)"
        s = f"%{search.strip()}%"
        params.extend([s, s, s, s, s])
        
    if tag and tag not in ["全部", "全部灵感"]:
        query += " AND tags LIKE ?"
        params.append(f"%{tag.strip()}%")
        
    if fav_type and fav_type not in ["全部", "全部素材", "all", "all_materials", ""]:
        if fav_type in ["combo", "combined"]:
            query += " AND fav_type IN ('combo', 'all')"
        else:
            query += " AND fav_type = ?"
            params.append(fav_type.strip())
        
    query += " ORDER BY id DESC"
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()

    results = [dict(r) for r in rows]
    indexed_videos: Optional[List[Path]] = None
    source_cache: Dict[str, Optional[str]] = {}

    for item in results:
        ftype = (item.get("fav_type") or "all").lower()
        if ftype in ("quote", "text"):
            item["video_path"] = ""
            item["video_is_full"] = False
            continue

        vp = (item.get("video_path") or "").strip()
        if vp and os.path.isfile(vp):
            item["video_path"] = vp
            item["video_is_full"] = False
            continue

        # Legacy favorite without clipped MP4: try locating original source video on disk
        src_key = (item.get("source_video") or "").strip()
        if src_key not in source_cache:
            if indexed_videos is None:
                indexed_videos = _index_local_videos()
            source_cache[src_key] = _find_source_video_for_favorite(
                source_video=src_key,
                hint_media_path=item.get("gif_path") or item.get("frame_path"),
                indexed_videos=indexed_videos,
            )
        resolved = source_cache.get(src_key)
        if resolved:
            item["video_path"] = resolved
            item["video_is_full"] = True
        else:
            item["video_path"] = ""
            item["video_is_full"] = False

    return results


def get_favorite_count() -> int:
    """Return total number of saved favorites."""
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM favorites")
        return cursor.fetchone()[0]


def _is_under_dir(file_path: str, base_dir: Path) -> bool:
    """Case-insensitive / drive-letter-safe check whether file_path resides inside base_dir."""
    if not file_path:
        return False
    try:
        fp = os.path.normcase(os.path.abspath(str(file_path)))
        bd = os.path.normcase(os.path.abspath(str(base_dir)))
        return os.path.commonpath([fp, bd]) == bd and fp != bd
    except Exception:
        return False


def delete_favorite(fav_id: int) -> bool:
    """Delete a favorite by ID and safely clean up unreferenced library_media files."""
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        # Find record to remove copied files
        cursor.execute("SELECT gif_path, frame_path, video_path FROM favorites WHERE id = ?", (fav_id,))
        row = cursor.fetchone()
        if row:
            for p in [row["gif_path"], row["frame_path"], row["video_path"]]:
                if p and _is_under_dir(p, LIBRARY_MEDIA_DIR) and os.path.exists(p):
                    cursor.execute(
                        "SELECT COUNT(*) FROM favorites WHERE id != ? AND (gif_path = ? OR frame_path = ? OR video_path = ?)",
                        (fav_id, p, p, p),
                    )
                    if cursor.fetchone()[0] == 0:
                        try:
                            os.remove(p)
                        except Exception:
                            pass
                        
        cursor.execute("DELETE FROM favorites WHERE id = ?", (fav_id,))
        conn.commit()
        return cursor.rowcount > 0


def update_favorite(
    fav_id: int, 
    text: Optional[str] = None, 
    golden_quote: Optional[str] = None,
    fav_type: Optional[str] = None,
    tags: Optional[str] = None, 
    notes: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Update editable fields of a favorite item."""
    init_db()
    updates = []
    params = []
    if text is not None:
        updates.append("text = ?")
        params.append(text.strip())
    if golden_quote is not None:
        updates.append("golden_quote = ?")
        params.append(golden_quote.strip())
    if fav_type is not None:
        updates.append("fav_type = ?")
        params.append(fav_type.strip())
    if tags is not None:
        updates.append("tags = ?")
        params.append(tags.strip())
    if notes is not None:
        updates.append("notes = ?")
        params.append(notes.strip())
        
    if not updates:
        return None
        
    params.append(fav_id)
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(f"UPDATE favorites SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
        
        cursor.execute("SELECT * FROM favorites WHERE id = ?", (fav_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def export_favorites_to_excel(
    export_dir: Optional[str] = None, 
    tag: Optional[str] = None,
    fav_type: Optional[str] = None
) -> str:
    """
    Export favorites from SQLite into an Excel workbook with embedded image previews and split quote/script columns.
    Returns the path to the generated Excel file.
    """
    import xlsxwriter
    from PIL import Image

    favorites = list_favorites(tag=tag, fav_type=fav_type)
    if not export_dir:
        export_dir = str(DATA_DIR)
    os.makedirs(export_dir, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    excel_path = os.path.join(export_dir, f"爆款素材灵感库_{timestamp}.xlsx")
    
    workbook = xlsxwriter.Workbook(excel_path)
    worksheet = workbook.add_worksheet("爆款灵感库")
    
    # Formats
    header_fmt = workbook.add_format({
        "bold": True,
        "font_name": "微软雅黑",
        "font_size": 11,
        "bg_color": "#1F2328",
        "font_color": "#FFFFFF",
        "align": "center",
        "valign": "vcenter",
        "border": 1,
        "border_color": "#D0D7DE"
    })
    
    cell_fmt = workbook.add_format({
        "font_name": "微软雅黑",
        "font_size": 10,
        "align": "center",
        "valign": "vcenter",
        "text_wrap": True,
        "border": 1,
        "border_color": "#E1E4E8"
    })

    quote_fmt = workbook.add_format({
        "bold": True,
        "font_name": "微软雅黑",
        "font_size": 10,
        "font_color": "#B45309", # Warm amber for golden quotes
        "align": "left",
        "valign": "vcenter",
        "text_wrap": True,
        "border": 1,
        "border_color": "#E1E4E8"
    })
    
    text_fmt = workbook.add_format({
        "font_name": "微软雅黑",
        "font_size": 10,
        "align": "left",
        "valign": "vcenter",
        "text_wrap": True,
        "border": 1,
        "border_color": "#E1E4E8"
    })
    
    headers = ["序号", "收藏类型", "爆款金句 / 黄金钩子", "完整文案口播", "分镜画面预览", "灵感分类", "拆解心得 / 技巧", "出处视频", "时间区间", "时长", "收藏时间"]
    col_widths = [8, 14, 30, 36, 22, 14, 26, 20, 16, 10, 18]
    
    for c_idx, (h, w) in enumerate(zip(headers, col_widths)):
        worksheet.write(0, c_idx, h, header_fmt)
        worksheet.set_column(c_idx, c_idx, w)
        
    worksheet.set_row(0, 30)

    type_labels = {
        "quote": "🪝 爆款金句",
        "visual": "🎬 视觉画面",
        "text": "📑 完整文案",
        "all": "⭐️ 综合分镜"
    }
    
    temp_files_to_clean = []

    # Populate rows
    for r_idx, fav in enumerate(favorites, start=1):
        worksheet.set_row(r_idx, 100) # Row height accommodates thumbnail
        
        # 1. 序号
        worksheet.write(r_idx, 0, f"#{r_idx:03d}", cell_fmt)
        
        # 2. 收藏类型
        f_type = fav.get("fav_type", "all")
        worksheet.write(r_idx, 1, type_labels.get(f_type, "⭐️ 综合分镜"), cell_fmt)

        # 3. 爆款金句
        worksheet.write(r_idx, 2, fav.get("golden_quote", ""), quote_fmt)

        # 4. 完整文案
        worksheet.write(r_idx, 3, fav.get("text", ""), text_fmt)
        
        # 5. 画面预览图 (优先使用静帧或动图，保持原长宽比)
        img_to_embed = fav.get("frame_path") or fav.get("gif_path")
        if img_to_embed and os.path.exists(img_to_embed):
            try:
                actual_embed = img_to_embed
                if img_to_embed.lower().endswith(".jxl"):
                    tmp_jxl_jpg = LIBRARY_MEDIA_DIR / f"_tmp_{Path(img_to_embed).stem}.jpg"
                    if convert_jxl_to_jpeg(img_to_embed, str(tmp_jxl_jpg)):
                        actual_embed = str(tmp_jxl_jpg)
                        temp_files_to_clean.append(tmp_jxl_jpg)

                with Image.open(actual_embed) as im:
                    orig_w, orig_h = im.size
                
                target_w = 150
                target_h = 90
                scale_x = target_w / max(orig_w, 1)
                scale_y = target_h / max(orig_h, 1)
                scale = min(scale_x, scale_y)
                
                worksheet.insert_image(
                    r_idx, 4, actual_embed,
                    {
                        "x_offset": 6,
                        "y_offset": 6,
                        "x_scale": scale,
                        "y_scale": scale,
                        "positioning": 1
                    }
                )
            except Exception as e:
                worksheet.write(r_idx, 4, "[图片]", cell_fmt)
        else:
            worksheet.write(r_idx, 4, "无画面", cell_fmt)
            
        # 6. 标签
        worksheet.write(r_idx, 5, fav.get("tags", ""), cell_fmt)
        
        # 7. 心得备注
        worksheet.write(r_idx, 6, fav.get("notes", ""), text_fmt)
        
        # 8. 原视频
        worksheet.write(r_idx, 7, fav.get("source_video", ""), text_fmt)
        
        # 9. 时间区间
        s_sec = fav.get("start_time", 0.0)
        e_sec = fav.get("end_time", 0.0)
        time_range = f"{int(s_sec)//60:02d}:{int(s_sec)%60:02d} - {int(e_sec)//60:02d}:{int(e_sec)%60:02d}"
        worksheet.write(r_idx, 8, time_range, cell_fmt)
        
        # 10. 时长
        dur = fav.get("duration", 0.0)
        worksheet.write(r_idx, 9, f"{dur:.1f}s", cell_fmt)
        
        # 11. 收藏时间
        worksheet.write(r_idx, 10, fav.get("created_at", ""), cell_fmt)
        
    workbook.close()

    for tmp_f in temp_files_to_clean:
        try:
            if os.path.exists(tmp_f):
                os.remove(tmp_f)
        except Exception:
            pass

    return excel_path


def export_favorites_to_txt(
    export_dir: Optional[str] = None, 
    tag: Optional[str] = None,
    fav_type: Optional[str] = None
) -> str:
    """Export favorites to a structured text collection grouped with golden quotes and full scripts."""
    favorites = list_favorites(tag=tag, fav_type=fav_type)
    if not export_dir:
        export_dir = str(DATA_DIR)
    os.makedirs(export_dir, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    txt_path = os.path.join(export_dir, f"爆款灵感素材集_{timestamp}.txt")
    
    type_names = {
        "quote": "【爆款金句】",
        "visual": "【视觉画面】",
        "text": "【完整文案】",
        "all": "【综合分镜】"
    }

    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("🎬 SceneGIF 爆款灵感素材集\n")
        f.write(f"导出时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
        f.write(f"灵感总数: {len(favorites)} 条\n")
        f.write("=" * 60 + "\n\n")
        
        for idx, fav in enumerate(favorites, 1):
            f_type = fav.get("fav_type", "all")
            type_label = type_names.get(f_type, "【灵感】")
            f.write(f"{type_label} #{idx:03d} {fav.get('tags', '')}\n")
            f.write(f"出处视频: {fav.get('source_video', '')} ({fav.get('duration', 0):.1f}秒)\n")
            
            if fav.get("golden_quote"):
                f.write(f"🔥 爆款金句: {fav.get('golden_quote')}\n")
            if fav.get("text"):
                f.write(f"📝 完整文案: {fav.get('text')}\n")
            if fav.get("notes"):
                f.write(f"💡 拆解心得: {fav.get('notes')}\n")
            f.write("\n" + "-" * 40 + "\n\n")
            
    return txt_path


def auto_tag_all_favorites() -> int:
    """
    Run Chinese-CLIP visual + script keyword tagging across all items in inspiration.db.
    Preserves user's existing script tags while adding/updating AI visual tags.
    Returns number of updated rows.
    """
    from .visual_tagger import predict_tags_for_scene
    init_db()
    favs = list_favorites()
    updated_count = 0

    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        for fav in favs:
            fav_id = fav["id"]
            fav_type = (fav.get("fav_type") or "all").strip()
            if fav_type == "text":
                continue

            ai_tags_str = predict_tags_for_scene(
                frame_path=fav.get("frame_path"),
                gif_path=fav.get("gif_path"),
                text=fav.get("text", ""),
                golden_quote=fav.get("golden_quote", ""),
                scene_index=int(fav.get("scene_index") or 1),
                fav_type=fav_type
            )
            if not ai_tags_str:
                continue

            if fav_type == "visual":
                new_tags = ai_tags_str
            else:
                new_tags = ai_tags_str

            if new_tags != (fav.get("tags") or "").strip():
                cursor.execute("UPDATE favorites SET tags = ? WHERE id = ?", (new_tags, fav_id))
                updated_count += 1
        conn.commit()
    return updated_count


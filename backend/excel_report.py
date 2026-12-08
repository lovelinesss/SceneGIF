from .utils import get_report_filename, convert_jxl_to_jpeg
import os
from pathlib import Path
from typing import List, Dict

def generate_excel_report(video_filename: str, scene_results: List[Dict], output_dir: str, is_merged: bool = False) -> str:
    import xlsxwriter

    report_name = get_report_filename(video_filename, "分镜报告.xlsx")
    report_path = Path(output_dir) / report_name
    temp_images_to_clean = []
    
    workbook = xlsxwriter.Workbook(str(report_path))
    worksheet = workbook.add_worksheet("分镜列表")
    
    # Format settings
    header_format = workbook.add_format({
        'bold': True, 'align': 'center', 'valign': 'vcenter',
        'bg_color': '#F5F5F7', 'border': 1
    })
    center_format = workbook.add_format({
        'align': 'center', 'valign': 'vcenter', 'border': 1
    })
    title_format = workbook.add_format({
        'bold': True, 'align': 'center', 'valign': 'vcenter',
        'bg_color': '#DDEBF7', 'border': 1, 'font_size': 14
    })
    text_wrap_format = workbook.add_format({
        'text_wrap': True, 'align': 'center', 'valign': 'vcenter', 'border': 1
    })
    
    valid_scenes = [s for s in scene_results if s.get("gif_path") and os.path.exists(s["gif_path"])]

    # Determine orientation from the first valid scene
    is_vertical = False
    if valid_scenes:
        first_gif = valid_scenes[0]["gif_path"]
        try:
            with open(first_gif, 'rb') as f:
                header = f.read(10)
                if header[:3] == b'GIF':
                    import struct
                    w, h = struct.unpack('<HH', header[6:10])
                    if w < h:
                        is_vertical = True
        except Exception:
            pass

    # Dynamic settings based on orientation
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

    # Set column widths
    worksheet.set_column('A:A', 8)                 # 序号
    worksheet.set_column('B:B', col_width_chars)   # 分镜画面
    worksheet.set_column('C:C', col_width_chars)   # 高清静图 (720p)
    worksheet.set_column('D:D', 10)                # 起点 (秒)
    worksheet.set_column('E:E', 10)                # 时长 (秒)
    worksheet.set_column('F:F', 38)                # 旁白/台词
    worksheet.set_column('G:G', 28)                # 画面描述
    worksheet.set_column('H:H', 18)                # 运镜/景别
    worksheet.set_column('I:I', 24)                # 备注/音效
    
    # Write headers
    headers = ['序号', '分镜画面', '高清静图 (720p)', '起点 (秒)', '时长 (秒)', '旁白/台词', '画面描述', '运镜/景别', '备注/音效']
    for col_num, header in enumerate(headers):
        worksheet.write(0, col_num, header, header_format)
        
    row_num = 1
    current_video_name = None
    
    for scene in valid_scenes:
        if is_merged:
            vid_name = scene.get("_video_name", "未知视频")
            if vid_name != current_video_name:
                # Insert title row
                current_video_name = vid_name
                worksheet.merge_range(row_num, 0, row_num, 8, f"🎬 视频: {vid_name}", title_format)
                worksheet.set_row(row_num, 30)
                row_num += 1

        index = scene.get("index", "?")
        start = round(scene.get("start", 0), 2)
        duration = round(scene.get("duration", 0), 2)
        gif_path = scene["gif_path"]
        frame_path = scene.get("frame_path")
        
        # Write text data
        worksheet.write(row_num, 0, index, center_format)
        worksheet.write(row_num, 3, start, center_format)
        worksheet.write(row_num, 4, duration, center_format)
        
        # Read GIF dimensions
        width, height = 320, 180
        try:
            with open(gif_path, 'rb') as f:
                header = f.read(10)
                if header[:3] == b'GIF':
                    import struct
                    width, height = struct.unpack('<HH', header[6:10])
        except Exception:
            pass
            
        scale = min(max_w / max(width, 1), max_h / max(height, 1))
        display_w = width * scale
        display_h = height * scale
        
        row_height_points = (display_h + 20) / 1.33
        worksheet.set_row(row_num, row_height_points)
        
        x_offset = max((cell_pixel_width - display_w) / 2, 0) + 5
        
        # Insert animated GIF (or converted JPEG if JXL)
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
            worksheet.write(row_num, 1, "", center_format)
        except Exception as e:
            worksheet.write(row_num, 1, "动图插入失败", center_format)
            
        if frame_path and os.path.exists(frame_path):
            try:
                frame_to_insert = frame_path
                if frame_path.lower().endswith(".jxl"):
                    tmp_frame_jpg = Path(output_dir) / f"_tmp_{Path(frame_path).stem}_frame.jpg"
                    if convert_jxl_to_jpeg(frame_path, str(tmp_frame_jpg)):
                        frame_to_insert = str(tmp_frame_jpg)
                        temp_images_to_clean.append(tmp_frame_jpg)

                # Calculate actual JPEG dimensions generated by FFmpeg (max 1280x720)
                r = width / max(height, 1)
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
        worksheet.write(row_num, 2, "", center_format)

        speech_text = scene.get("text") or scene.get("golden_quote") or ""
        visual_desc = scene.get("visual_desc") or ""
        notes_text = scene.get("notes") or ""
        worksheet.write(row_num, 5, speech_text, text_wrap_format)
        worksheet.write(row_num, 6, visual_desc, text_wrap_format)
        worksheet.write(row_num, 7, "", center_format)
        worksheet.write(row_num, 8, notes_text, text_wrap_format)
        row_num += 1
        
    workbook.close()

    # Safely clean up temporary converted JPEG files after Excel is packaged
    for tmp_f in temp_images_to_clean:
        try:
            if os.path.exists(tmp_f):
                os.remove(tmp_f)
        except Exception:
            pass

    return str(report_path)

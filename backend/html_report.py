from .utils import get_report_filename
import os
import base64
from pathlib import Path
from typing import List, Dict

def generate_html_report(video_filename: str, scene_results: List[Dict], output_dir: str, is_merged: bool = False) -> str:
    """
    Generates a standalone HTML report containing all exported GIFs as Base64.
    
    Args:
        video_filename: Original video filename
        scene_results: List of scene dictionaries
        output_dir: Directory to save the HTML file
        is_merged: Whether this is a merged report of multiple videos
        
    Returns:
        Absolute path to the generated HTML report
    """
    cards_html = []
    
    valid_scenes = [s for s in scene_results if s.get("webp_path") and os.path.exists(s["webp_path"])]
    
    current_video_name = None
    
    for scene in valid_scenes:
        if is_merged:
            vid_name = scene.get("_video_name", "未知视频")
            if vid_name != current_video_name:
                current_video_name = vid_name
                title_row = f"""
                <tr>
                    <td colspan="9" style="background: #DDEBF7; font-weight: bold; padding: 16px; text-align: center; font-size: 16px;">
                        🎬 视频: {vid_name}
                    </td>
                </tr>
                """
                cards_html.append(title_row)
                
        webp_path = scene.get("webp_path") or scene.get("gif_path")
        frame_path = scene.get("frame_path")
        
        b64_data = ""
        mime_type = "image/webp"
        if webp_path and os.path.exists(webp_path):
            if webp_path.lower().endswith(".gif"):
                mime_type = "image/gif"
            with open(webp_path, "rb") as f:
                b64_data = base64.b64encode(f.read()).decode("utf-8")
            
        frame_b64_data = ""
        frame_mime = "image/jpeg"
        if frame_path and os.path.exists(frame_path):
            if frame_path.lower().endswith(".png"):
                frame_mime = "image/png"
            with open(frame_path, "rb") as f:
                frame_b64_data = base64.b64encode(f.read()).decode("utf-8")
        
        index = scene.get("index", "?")
        start = round(scene.get("start", 0), 2)
        duration = round(scene.get("duration", 0), 2)
        
        text = scene.get("text") or scene.get("golden_quote") or ""
        visual_desc = scene.get("visual_desc") or ""
        notes = scene.get("notes") or ""
        
        row = f"""
        <tr>
            <td style="border: 1px solid #e5e5ea; padding: 12px; text-align: center; color: #1d1d1f; font-weight: 500;">{index}</td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; text-align: center;">
                {"<img src='data:" + mime_type + ";base64," + b64_data + "' alt='片段 " + str(index) + "' style='max-width: 200px; max-height: 150px; border-radius: 6px; box-shadow: 0 2px 4px rgba(0,0,0,0.05);' loading='lazy'>" if b64_data else ""}
            </td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; text-align: center;">
                {"<img src='data:" + frame_mime + ";base64," + frame_b64_data + "' alt='静图 " + str(index) + "' style='max-width: 200px; max-height: 150px; border-radius: 6px; box-shadow: 0 2px 4px rgba(0,0,0,0.05);' loading='lazy'>" if frame_b64_data else ""}
            </td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; text-align: center; color: #86868b;">{start}s</td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; text-align: center; color: #86868b;">{duration}s</td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; min-width: 150px;">{visual_desc}</td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; min-width: 150px; text-align: center;">{text}</td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; min-width: 100px;"></td>
            <td style="border: 1px solid #e5e5ea; padding: 12px; min-width: 100px; text-align: center;">{notes}</td>
        </tr>
        """
        cards_html.append(row)
        
    html_content = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>分镜报告 - {video_filename}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: #fbfbfd;
            margin: 0;
            padding: 24px 16px;
        }}
        .container {{
            max-width: 1400px;
            margin: 0 auto;
            background: #ffffff;
            border-radius: 12px;
            box-shadow: 0 4px 20px rgba(0,0,0,0.05);
            padding: 32px;
        }}
        .header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 24px;
            border-bottom: 1px solid #e5e5ea;
            padding-bottom: 24px;
        }}
        .header h1 {{ margin: 0; font-size: 20px; color: #1d1d1f; }}
        .header p {{ margin: 4px 0 0 0; color: #86868b; font-size: 13px; }}
        .copy-btn {{
            background: #0066cc;
            color: white;
            border: none;
            padding: 8px 16px;
            border-radius: 6px;
            font-size: 13px;
            font-weight: 500;
            cursor: pointer;
            transition: background 0.2s;
            display: flex;
            align-items: center;
            gap: 6px;
        }}
        .copy-btn:hover {{ background: #005bb5; }}
        .table-container {{
            overflow-x: auto;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 14px;
        }}
        th {{
            background: #f5f5f7;
            color: #1d1d1f;
            font-weight: 600;
            border: 1px solid #e5e5ea;
            padding: 12px;
            text-align: center;
        }}
        @media print {{
            body {{
                background: white;
            }}
            .header button {{
                display: none !important;
            }}
            .container {{
                box-shadow: none;
                margin: 0;
                padding: 0;
            }}
            th {{
                background: #f5f5f7 !important;
                -webkit-print-color-adjust: exact;
                color-adjust: exact;
            }}
        }}
    </style>
</head>
<body>
    <div class="container" id="capture-area">
        <div class="header">
            <div>
                <h1>{video_filename}</h1>
                <p>共提取 {len(valid_scenes)} 个分镜动图</p>
            </div>
            <div style="display: flex; gap: 12px;">
                <button class="copy-btn" onclick="window.print()" style="background: #e74c3c; border: none; padding: 10px 20px; border-radius: 8px; color: white; cursor: pointer; display: flex; align-items: center; gap: 8px;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 6 2 18 2 18 9"></polyline><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path><rect x="6" y="14" width="12" height="8"></rect></svg>
                    直接打印网页
                </button>
                <button class="copy-btn" onclick="copyTable()" style="background: #0066cc; border: none; padding: 10px 20px; border-radius: 8px; color: white; cursor: pointer; display: flex; align-items: center; gap: 8px;">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                    一键复制表格
                </button>
            </div>
        </div>
        <div class="table-container" id="table-wrap">
            <table id="result-table">
                <thead>
                    <tr>
                        <th style="width: 60px;">序号</th>
                        <th>分镜画面 (GIF)</th>
                        <th>高清静图 (720p)</th>
                        <th style="width: 80px;">起点</th>
                        <th style="width: 80px;">时长</th>
                        <th style="width: 25%;">画面描述</th>
                        <th style="width: 25%;">旁白/台词</th>
                        <th style="width: 15%;">运镜/景别</th>
                        <th style="width: 15%;">备注/音效</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(cards_html)}
                </tbody>
            </table>
        </div>
    </div>
    
    <script>
        function copyTable() {{
            const table = document.getElementById('result-table');
            const range = document.createRange();
            range.selectNode(table);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            
            try {{
                document.execCommand('copy');
                const btns = document.querySelectorAll('.copy-btn');
                const btn = btns.length > 1 ? btns[1] : btns[0];
                const originalHtml = btn.innerHTML;
                btn.innerHTML = '已复制！请去文档或邮件粘贴';
                btn.style.background = '#34c759';
                setTimeout(() => {{
                    btn.innerHTML = originalHtml;
                    btn.style.background = '#0066cc';
                }}, 3000);
            }} catch(e) {{
                alert('复制失败，请手动框选表格复制。');
            }}
            selection.removeAllRanges();
        }}
    </script>
</body>
</html>"""
    
    report_name = get_report_filename(video_filename, "分镜报告.html")
    report_path = Path(output_dir) / report_name
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(html_content)
        
    return str(report_path)

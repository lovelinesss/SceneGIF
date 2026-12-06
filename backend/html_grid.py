from .utils import get_report_filename
import os
import base64
from pathlib import Path
from typing import List, Dict

def generate_html_grid(video_filename: str, scene_results: List[Dict], output_dir: str) -> str:
    """
    Generates a standalone HTML file that displays the GIFs in a beautiful 3-column grid.
    """
    grid_items_html = []
    
    valid_scenes = [s for s in scene_results if s.get("gif_path") and os.path.exists(s["gif_path"])]
    
    for scene in valid_scenes:
        gif_path = scene["gif_path"]
        with open(gif_path, "rb") as f:
            b64_data = base64.b64encode(f.read()).decode("utf-8")
        
        index = scene.get("index", "?")
        start = round(scene.get("start", 0), 2)
        duration = round(scene.get("duration", 0), 2)
        
        ext = Path(gif_path).suffix.lower()
        mime_type = "image/webp" if ext == ".webp" else "image/gif"
        
        item = f"""
        <div class="grid-item">
            <div class="img-wrapper">
                <img src="data:{mime_type};base64,{b64_data}" alt="片段 {index}" loading="lazy">
                <div class="badge">#{index}</div>
            </div>
            <div class="info">
                <div class="time-range">⏱ {start}s - {round(start + duration, 2)}s</div>
                <div class="duration">时长: {duration}s</div>
            </div>
        </div>
        """
        grid_items_html.append(item)
        
    html_content = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>动态九宫格 - {video_filename}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: #f5f5f7;
            margin: 0;
            padding: 40px 20px;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
        }}
        .header {{
            text-align: center;
            margin-bottom: 40px;
        }}
        .header h1 {{ margin: 0; font-size: 28px; color: #1d1d1f; letter-spacing: -0.5px; }}
        .header p {{ margin: 8px 0 0 0; color: #86868b; font-size: 15px; }}
        
        /* CSS Grid 布局：完美支持九宫格/N宫格 */
        .grid {{
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 24px;
        }}
        
        .grid-item {{
            background: #ffffff;
            border-radius: 16px;
            overflow: hidden;
            box-shadow: 0 4px 24px rgba(0,0,0,0.06);
            transition: transform 0.2s, box-shadow 0.2s;
            border: 1px solid rgba(0,0,0,0.05);
        }}
        .grid-item:hover {{
            transform: translateY(-4px);
            box-shadow: 0 12px 32px rgba(0,0,0,0.1);
        }}
        
        .img-wrapper {{
            position: relative;
            width: 100%;
            background: #f5f5f7;
            display: flex;
            justify-content: center;
        }}
        .img-wrapper img {{
            width: 100%;
            height: auto;
            display: block;
        }}
        .badge {{
            position: absolute;
            top: 12px;
            left: 12px;
            background: rgba(0,0,0,0.6);
            backdrop-filter: blur(4px);
            color: white;
            padding: 4px 10px;
            border-radius: 20px;
            font-size: 13px;
            font-weight: 600;
            letter-spacing: 0.5px;
        }}
        
        .info {{
            padding: 16px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-top: 1px solid rgba(0,0,0,0.05);
        }}
        .time-range {{
            font-size: 14px;
            color: #1d1d1f;
            font-weight: 500;
        }}
        .duration {{
            font-size: 13px;
            color: #86868b;
            background: #f5f5f7;
            padding: 4px 8px;
            border-radius: 6px;
        }}
        
        /* Floating Action Button */
        .fab {{
            position: fixed;
            bottom: 40px;
            right: 40px;
            background: #0066cc;
            color: white;
            border: none;
            padding: 16px 24px;
            border-radius: 30px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            box-shadow: 0 8px 24px rgba(0,102,204,0.3);
            transition: transform 0.2s, background 0.2s;
            display: flex;
            align-items: center;
            gap: 8px;
            z-index: 1000;
        }}
        .fab:hover {{
            transform: translateY(-2px) scale(1.02);
            background: #005bb5;
        }}
        .fab.loading {{
            background: #86868b;
            pointer-events: none;
        }}
        
        /* Hide FAB in the exported image */
        .exporting .fab {{
            display: none !important;
        }}
        
        /* 响应式：在小屏幕上自动变成2列或1列 */
        @media (max-width: 900px) {{
            .grid {{ grid-template-columns: repeat(2, 1fr); }}
            .fab {{ bottom: 20px; right: 20px; padding: 12px 20px; font-size: 14px; }}
        }}
        @media (max-width: 600px) {{
            .grid {{ grid-template-columns: 1fr; }}
        }}
    </style>
    <!-- Load html2canvas and jsPDF -->
    <script src="https://cdn.jsdelivr.net/npm/html2canvas@1.4.1/dist/html2canvas.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js"></script>
</head>
<body>
    <div class="container" id="capture-area">
        <div class="header">
            <h1>{video_filename}</h1>
            <p>全景动态阵列（共 {len(valid_scenes)} 个分镜）</p>
        </div>
        <div class="grid">
            {"".join(grid_items_html)}
        </div>
    </div>
    
    <div class="fab-container">
        <button class="fab" id="download-pdf-btn" onclick="saveAsPDF()" style="bottom: 100px; background: #e74c3c;">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="16" y1="13" x2="8" y2="13"></line><line x1="16" y1="17" x2="8" y2="17"></line><polyline points="10 9 9 9 8 9"></polyline></svg>
            导出为 PDF
        </button>
        <button class="fab" id="download-btn" onclick="saveAsImage()">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
            保存为高清长图
        </button>
    </div>

    <script>
        async function captureCanvas(btn, originalText) {{
            btn.innerHTML = '正在渲染...';
            btn.classList.add('loading');
            await new Promise(r => setTimeout(r, 100));
            document.body.classList.add('exporting');
            
            try {{
                const canvas = await html2canvas(document.getElementById('capture-area'), {{
                    scale: 2,
                    useCORS: true,
                    backgroundColor: '#f5f5f7',
                    logging: false
                }});
                document.body.classList.remove('exporting');
                return canvas;
            }} catch(e) {{
                document.body.classList.remove('exporting');
                btn.innerHTML = originalText;
                btn.classList.remove('loading');
                throw e;
            }}
        }}

        async function saveAsImage() {{
            const btn = document.getElementById('download-btn');
            const originalText = btn.innerHTML;
            try {{
                const canvas = await captureCanvas(btn, originalText);
                const a = document.createElement('a');
                a.href = canvas.toDataURL('image/jpeg', 0.9);
                a.download = '{video_filename}_分镜长图.jpg';
                a.click();
                
                btn.innerHTML = '✅ 保存成功！';
                setTimeout(() => {{
                    btn.innerHTML = originalText;
                    btn.classList.remove('loading');
                }}, 3000);
            }} catch (e) {{
                console.error(e);
                alert('保存长图失败：' + e.message);
            }}
        }}

        async function saveAsPDF() {{
            const btn = document.getElementById('download-pdf-btn');
            const originalText = btn.innerHTML;
            try {{
                const canvas = await captureCanvas(btn, originalText);
                const imgData = canvas.toDataURL('image/jpeg', 0.9);
                
                const {{ jsPDF }} = window.jspdf;
                // Create a PDF with custom dimensions matching the canvas
                const doc = new jsPDF({{
                    orientation: canvas.width > canvas.height ? 'l' : 'p',
                    unit: 'px',
                    format: [canvas.width, canvas.height]
                }});
                
                doc.addImage(imgData, 'JPEG', 0, 0, canvas.width, canvas.height);
                doc.save('{video_filename}_分镜报告.pdf');
                
                btn.innerHTML = '✅ PDF导出成功！';
                setTimeout(() => {{
                    btn.innerHTML = originalText;
                    btn.classList.remove('loading');
                }}, 3000);
            }} catch (e) {{
                console.error(e);
                alert('导出PDF失败：' + e.message);
            }}
        }}
    </script>
</body>
</html>"""
    
    grid_name = get_report_filename(video_filename, "动态九宫格.html")
    grid_path = Path(output_dir) / grid_name
    with open(grid_path, "w", encoding="utf-8") as f:
        f.write(html_content)
        
    return str(grid_path)

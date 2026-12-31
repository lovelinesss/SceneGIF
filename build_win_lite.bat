@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 打包 SceneGIF Windows 轻量无模型版 (Lite)

echo ===================================================
echo   SceneGIF Windows 轻量无模型版 (Lite) 一键打包
echo   [不含 1.9GB 模型 + 内置 FFmpeg + 软件内国内源下载模型]
echo ===================================================
echo.

set "PATH=%~dp0python;%~dp0bin;%PATH%"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

set "PY_BIN=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY_BIN=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0python\python.exe" set "PY_BIN=%~dp0python\python.exe"

"%PY_BIN%" --version || exit /b 1

if not exist "bin\ffmpeg.exe" (
    echo [ERROR] 未找到 bin\ffmpeg.exe，请先放入 Windows 版 ffmpeg.exe 与 ffprobe.exe
    pause
    exit /b 1
)
if not exist "bin\ffprobe.exe" (
    echo [ERROR] 未找到 bin\ffprobe.exe，请先放入 Windows 版 ffmpeg.exe 与 ffprobe.exe
    pause
    exit /b 1
)

if exist build rmdir /s /q build
if exist dist\SceneGIF rmdir /s /q dist\SceneGIF

"%PY_BIN%" -m PyInstaller ^
    --name "SceneGIF" ^
    --specpath "build" ^
    --icon "SceneGIF.ico" ^
    --windowed ^
    --onedir ^
    --noconfirm ^
    --add-data "SceneGIF.ico;." ^
    --add-data "version.json;." ^
    --add-data "frontend;frontend" ^
    --add-data "browser_extension;browser_extension" ^
    --add-data "bin;bin" ^
    --hidden-import "webview" ^
    --hidden-import "webview.platforms.edgechromium" ^
    --hidden-import "webview.platforms.winforms" ^
    --hidden-import "pythonnet" ^
    --hidden-import "clr_loader" ^
    --hidden-import "bottle" ^
    --hidden-import "proxy_tools" ^
    --hidden-import "xlsxwriter" ^
    --hidden-import "numpy" ^
    --hidden-import "cv2" ^
    --hidden-import "PIL" ^
    --hidden-import "shapely" ^
    --hidden-import "pyclipper" ^
    --hidden-import "yaml" ^
    --hidden-import "server" ^
    --hidden-import "backend" ^
    --hidden-import "backend.job_manager" ^
    --hidden-import "backend.job_store" ^
    --hidden-import "backend.favorites_db" ^
    --hidden-import "backend.speech_recognition" ^
    --hidden-import "backend.subtitle_ocr" ^
    --hidden-import "backend.local_qwen35" ^
    --hidden-import "backend.local_qwen35_gpu" ^
    --hidden-import "backend.text_referee" ^
    --hidden-import "backend.scene_detector" ^
    --hidden-import "backend.transnetv2_detector" ^
    --hidden-import "backend.gif_exporter" ^
    --hidden-import "backend.excel_report" ^
    --hidden-import "backend.html_report" ^
    --hidden-import "backend.html_grid" ^
    --hidden-import "backend.video_info" ^
    --hidden-import "backend.video_meta" ^
    --hidden-import "backend.visual_tagger" ^
    --hidden-import "backend.vlm_analyzer" ^
    --hidden-import "backend.script_rewriter" ^
    --hidden-import "backend.mcp_server" ^
    --hidden-import "backend.viral_patterns" ^
    --hidden-import "backend.product_card_parser" ^
    --hidden-import "backend.model_manager" ^
    --hidden-import "backend.audio_classifier" ^
    --hidden-import "backend.url_downloader" ^
    --hidden-import "backend.updater" ^
    --hidden-import "backend.utils" ^
    --collect-all "webview" ^
    --collect-all "pythonnet" ^
    --collect-all "clr_loader" ^
    --collect-all "sherpa_onnx" ^
    --collect-all "soundfile" ^
    --collect-all "rapidocr_onnxruntime" ^
    --collect-all "pypinyin" ^
    --collect-all "onnxruntime" ^
    app.py

if errorlevel 1 (
    echo [ERROR] PyInstaller 打包失败！
    pause
    exit /b 1
)

mkdir "dist\SceneGIF\models" 2>nul
echo.
echo [OK] 无模型 Windows 轻量版打包完成！输出目录：dist\SceneGIF\
echo      打开后点击左下角版本号 -> 「AI 模型管理」即可通过国内源一键下载模型。
pause

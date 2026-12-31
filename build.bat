@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 打包 SceneGIF 为 Windows 独立 EXE

echo ===================================================
echo   SceneGIF Windows 独立 EXE 一键打包工具
echo   [全离线 AI 模型 + 内置 FFmpeg + Edge WebView2]
echo ===================================================
echo.

:: 1. 优先选择内置 Python / 虚拟环境 / 系统 Python
set "PATH=%~dp0python;%~dp0bin;%PATH%"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

set "PY_BIN=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY_BIN=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0python\python.exe" set "PY_BIN=%~dp0python\python.exe"

echo [1/4] 检查 Python 与关键依赖...
"%PY_BIN%" --version >nul 2>&1
if errorlevel 1 goto :err_no_python
"%PY_BIN%" --version

"%PY_BIN%" -c "import webview, pythonnet, clr_loader, onnxruntime, sherpa_onnx, rapidocr_onnxruntime, cv2, PIL, xlsxwriter, pypinyin, yaml, shapely, pyclipper, PyInstaller; print('[OK] 全部核心依赖检查通过！')"
if errorlevel 1 goto :err_missing_deps

:: 2. 检查核心资源目录
echo.
echo [2/4] 检查模型与 FFmpeg 资源...
if not exist "bin\ffmpeg.exe" goto :err_no_ffmpeg
if not exist "bin\ffprobe.exe" goto :err_no_ffmpeg
if not exist "models\visionpsy2-850m-gguf\VisionPsy2-850M-q4_k_m-imat.gguf" goto :err_no_models
if not exist "models\sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25\encoder.int8.onnx" goto :err_no_models
if not exist "models\transnetv2-onnx\transnetv2.onnx" goto :err_no_models
if not exist "models\ocr\PP-OCRv6_det_tiny.onnx" goto :err_no_models
if not exist "models\audio_cls\yamnet.onnx" goto :err_no_models

:: 3. 清理旧缓存
echo.
echo [3/4] 清理旧构建缓存...
if exist build rmdir /s /q build
if exist dist\SceneGIF rmdir /s /q dist\SceneGIF

:: 4. 开始 PyInstaller 打包
echo.
echo [4/4] 正在编译 SceneGIF.exe [约需 1-3 分钟，请勿关闭窗口]...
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
    --add-data "bin;bin" ^
    --add-data "models;models" ^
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
    --collect-all "shapely" ^
    --exclude-module "onnx" ^
    --exclude-module "torch" ^
    --exclude-module "tensorflow" ^
    --exclude-module "matplotlib" ^
    --exclude-module "scipy" ^
    app.py

if errorlevel 1 goto :err_build_failed

if exist "使用说明.md" copy /Y "使用说明.md" "dist\SceneGIF\使用说明.md" >nul
if exist "browser_extension" xcopy /E /I /Y "browser_extension" "dist\SceneGIF\browser_extension" >nul

echo.
echo ===================================================
echo   打包成功！
echo   独立程序位置: dist\SceneGIF\SceneGIF.exe
echo   使用说明已同步复制到: dist\SceneGIF\使用说明.md
echo   您可以将整个 dist\SceneGIF 文件夹打包分发给任意 Windows 电脑！
echo ===================================================
echo.
pause
exit /b 0

:err_no_python
echo [错误] 未检测到可用的 Python！请先安装 Python 3.10 ~ 3.12（安装时勾选 Add Python to PATH）。
pause
exit /b 1

:err_missing_deps
echo.
echo [提示] 检测到缺少必要依赖包！请先双击运行依赖安装脚本后再打包。
pause
exit /b 1

:err_no_ffmpeg
echo [错误] 缺少 bin\ffmpeg.exe，请检查文件完整性！
pause
exit /b 1

:err_no_models
echo [错误] 缺少 models 离线 AI 模型目录，请检查文件完整性！
pause
exit /b 1

:err_build_failed
echo.
echo ===================================================
echo [错误] 打包失败！请查看上方输出的错误信息。
echo ===================================================
pause
exit /b 1

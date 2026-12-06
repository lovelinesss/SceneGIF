@echo off
chcp 65001 >nul
cd /d "%~dp0"
title SceneGIF 调试模式

echo ========================================
echo   SceneGIF 智能分镜提取 (调试模式)
echo ========================================
echo.

:: 优先检测便携版 python，否则使用系统 python
if exist "%~dp0python\python.exe" (
    set "PY_BIN=%~dp0python\python.exe"
) else (
    set "PY_BIN=python"
)

:: 注入 ffmpeg 与环境路径
if exist "%~dp0bin" set "PATH=%~dp0bin;%PATH%"
if exist "%~dp0python" set "PATH=%~dp0python;%PATH%"

set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

echo 正在启动 SceneGIF...
echo (提示: 平时也可直接双击 SceneGIF.exe 免黑框启动)
echo.

"%PY_BIN%" app.py

if %errorlevel% neq 0 (
    echo.
    echo [提示] 程序异常退出，按任意键关闭窗口...
    pause
)

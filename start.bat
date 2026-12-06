@echo off
chcp 65001 >nul
cd /d "%~dp0"
title SceneGIF

:: 优先直接启动 SceneGIF.exe (无黑框、带专属图标)
if exist "%~dp0SceneGIF.exe" (
    start "" "%~dp0SceneGIF.exe"
    exit
)

:: 注入内置环境路径
if exist "%~dp0bin" set "PATH=%~dp0bin;%PATH%"
if exist "%~dp0python" set "PATH=%~dp0python;%PATH%"

:: 自动检测内置 python
if exist "%~dp0python\python.exe" (
    set "PY_BIN=%~dp0python\python.exe"
) else (
    set "PY_BIN=python"
)

set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

echo ===================================================
echo   欢迎使用 视频分镜工作台提取器 (SceneGIF)
echo ===================================================
echo.
echo 正在启动 SceneGIF 主窗口...
echo.

"%PY_BIN%" app.py

if %errorlevel% neq 0 (
    echo.
    echo ===================================================
    echo [提示] 程序异常退出，按任意键关闭窗口...
    echo ===================================================
    pause
)

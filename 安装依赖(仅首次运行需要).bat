@echo off
chcp 65001 >nul
cd /d "%~dp0"
title SceneGIF Windows 依赖安装工具

echo ========================================
echo   SceneGIF Windows 依赖安装工具
echo ========================================
echo.

set "PY_BIN=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY_BIN=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0python\python.exe" set "PY_BIN=%~dp0python\python.exe"

"%PY_BIN%" --version >nul 2>&1
if errorlevel 1 goto :err_no_python

echo 当前使用的 Python 版本：
"%PY_BIN%" --version
echo.
echo [1/2] 正在升级 pip 并安装 requirements.txt（优先使用清华镜像源加速）...
"%PY_BIN%" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
"%PY_BIN%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if not errorlevel 1 goto :verify_deps

echo.
echo [提示] 镜像源安装出现波动，正在自动切换官方源重试...
"%PY_BIN%" -m pip install -r requirements.txt
if errorlevel 1 goto :err_pip_failed

:verify_deps
echo.
echo [2/2] 正在自检核心组件...
"%PY_BIN%" -c "import webview, pythonnet, clr_loader, onnxruntime, onnxruntime_genai, sherpa_onnx, rapidocr_onnxruntime, cv2, PIL, xlsxwriter, pypinyin, yaml, shapely, pyclipper, PyInstaller; print('[OK] 全部依赖安装并自检成功！')"
if errorlevel 1 goto :err_verify_failed

echo.
echo 全部准备就绪！现在可以直接双击「build.bat」一键打包成 SceneGIF.exe！
pause
exit /b 0

:err_no_python
echo [错误] 未检测到 Python！
echo 请先前往 https://www.python.org/downloads/windows/ 下载安装 Python 3.11（64位），
echo 安装界面务必勾选底部的「Add python.exe to PATH」，然后重新双击本脚本。
pause
exit /b 1

:err_pip_failed
echo [错误] 依赖安装失败，请检查网络连接或 Python 版本（推荐 Python 3.10 ~ 3.12 64位）。
pause
exit /b 1

:err_verify_failed
echo [警告] 部分模块未能正常导入，请检查上方报错信息。
pause
exit /b 1

@echo off
cd /d "%~dp0"

if exist "%~dp0SceneGIF.exe" (
    start "" "%~dp0SceneGIF.exe"
    exit
)

if exist "%~dp0bin" set "PATH=%~dp0bin;%PATH%"
if exist "%~dp0python" set "PATH=%~dp0python;%PATH%"

set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

if exist "%~dp0python\pythonw.exe" (
    start "" "%~dp0python\pythonw.exe" app.py
) else (
    start "" pythonw app.py
)

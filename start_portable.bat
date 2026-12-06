@echo off
setlocal
echo [DEBUG] Script started.
cd /d "%~dp0"
echo [DEBUG] Changed directory to: %CD%

echo Starting SceneGIF Lite...

REM 1. Extract Python if missing
if not exist "tools\python\python.exe" (
    echo Extracting Python environment...
    mkdir "tools\python"
    powershell -Command "Expand-Archive -Path 'tools\offline_packages\python.zip' -DestinationPath 'tools\python' -Force"
)
echo [DEBUG] Python check passed.

REM 2. Extract FFmpeg if missing
if not exist "tools\ffmpeg\bin\ffmpeg.exe" (
    echo Extracting FFmpeg...
    mkdir "tools\ffmpeg"
    powershell -Command "Expand-Archive -Path 'tools\offline_packages\ffmpeg.zip' -DestinationPath 'tools\ffmpeg' -Force"
)
echo [DEBUG] FFmpeg check passed.

REM 3. Set PATH to include FFmpeg
set PATH=%CD%\tools\ffmpeg\bin;%PATH%
echo [DEBUG] PATH updated.

echo.
echo ==============================================
echo        SceneGIF Is Starting...
echo ==============================================
echo.

echo [DEBUG] About to run Python...
tools\python\python.exe server.py

echo [DEBUG] Python finished.
pause

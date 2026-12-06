#!/bin/bash
set -e
# MacOS Build Script for SceneGIF
echo "Cleaning previous builds..."
rm -rf build dist

echo "Building SceneGIF App for MacOS..."
python3 -m PyInstaller \
    --name "SceneGIF" \
    --icon "SceneGIF.icns" \
    --windowed \
    --noconfirm \
    --add-data "SceneGIF.icns:." \
    --add-data "frontend:frontend" \
    --add-data "models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25:models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25" \
    --add-data "models/sherpa-onnx-paraformer-zh-2023-09-14:models/sherpa-onnx-paraformer-zh-2023-09-14" \
    --add-data "models/chinese-clip-vit-base-patch16:models/chinese-clip-vit-base-patch16" \
    --add-data "models/ocr:models/ocr" \
    --add-data "models/text_referee_llm:models/text_referee_llm" \
    --hidden-import "pywebview" \
    --hidden-import "jinja2" \
    --hidden-import "xlsxwriter" \
    --hidden-import "numpy" \
    --hidden-import "cv2" \
    --hidden-import "shapely" \
    --hidden-import "pyclipper" \
    --hidden-import "server" \
    --hidden-import "backend" \
    --hidden-import "backend.job_manager" \
    --hidden-import "backend.favorites_db" \
    --hidden-import "backend.speech_recognition" \
    --hidden-import "backend.subtitle_ocr" \
    --hidden-import "backend.text_referee" \
    --hidden-import "backend.scene_detector" \
    --hidden-import "backend.gif_exporter" \
    --hidden-import "backend.report_generator" \
    --hidden-import "backend.utils" \
    --collect-all "sherpa_onnx" \
    --collect-all "soundfile" \
    --collect-all "rapidocr_onnxruntime" \
    --collect-all "pypinyin" \
    --collect-all "onnxruntime" \
    --collect-all "onnxruntime_genai" \
    app.py

echo "Build complete! App is in dist/SceneGIF.app"

# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('SceneGIF.icns', '.'), ('frontend', 'frontend'), ('models/qwen3.5-0.8b-onnx', 'models/qwen3.5-0.8b-onnx'), ('models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25', 'models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25'), ('models/sherpa-onnx-paraformer-zh-2023-09-14', 'models/sherpa-onnx-paraformer-zh-2023-09-14'), ('models/ocr', 'models/ocr')]
binaries = []
hiddenimports = ['pywebview', 'jinja2', 'xlsxwriter', 'numpy', 'cv2', 'shapely', 'pyclipper', 'server', 'backend', 'backend.job_manager', 'backend.job_store', 'backend.favorites_db', 'backend.speech_recognition', 'backend.audio_classifier', 'backend.subtitle_ocr', 'backend.local_qwen35', 'backend.text_referee', 'backend.scene_detector', 'backend.gif_exporter', 'backend.excel_report', 'backend.html_report', 'backend.html_grid', 'backend.video_info', 'backend.visual_tagger', 'backend.vlm_analyzer', 'backend.script_rewriter', 'backend.model_manager', 'backend.updater', 'backend.url_downloader', 'backend.utils']
tmp_ret = collect_all('sherpa_onnx')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('soundfile')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('rapidocr_onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pypinyin')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('onnxruntime')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('onnxruntime_genai')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SceneGIF',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['SceneGIF.icns'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='SceneGIF',
)
app = BUNDLE(
    coll,
    name='SceneGIF.app',
    icon='SceneGIF.icns',
    bundle_identifier=None,
)

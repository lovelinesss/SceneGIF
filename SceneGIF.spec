# -*- mode: python ; coding: utf-8 -*-
import os
import sys
from PyInstaller.utils.hooks import collect_all

is_mac = sys.platform == 'darwin'
icon_file = 'SceneGIF.icns' if is_mac else 'SceneGIF.ico'

datas = [
    (icon_file, '.'),
    ('frontend', 'frontend'),
]
for _opt_src, _opt_dst in (
    ('version.json', '.'),
    ('browser_extension', 'browser_extension'),
    ('bin', 'bin'),
    ('models/visionpsy2-850m-gguf', 'models/visionpsy2-850m-gguf'),
    ('models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25', 'models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25'),
    ('models/transnetv2-onnx', 'models/transnetv2-onnx'),
    ('models/ocr', 'models/ocr'),
    ('models/audio_cls', 'models/audio_cls'),
):
    if os.path.exists(_opt_src):
        datas.append((_opt_src, _opt_dst))

binaries = []
hiddenimports = [
    'pywebview', 'jinja2', 'xlsxwriter', 'numpy', 'cv2', 'shapely', 'pyclipper',
    'server', 'backend',
    'backend.job_manager', 'backend.job_store', 'backend.favorites_db', 'backend.speech_recognition',
    'backend.audio_classifier', 'backend.subtitle_ocr', 'backend.local_qwen35', 'backend.local_qwen35_gpu',
    'backend.text_referee', 'backend.scene_detector', 'backend.transnetv2_detector', 'backend.gif_exporter',
    'backend.excel_report', 'backend.html_report', 'backend.html_grid', 'backend.video_info', 'backend.video_meta',
    'backend.visual_tagger', 'backend.vlm_analyzer', 'backend.script_rewriter', 'backend.mcp_server',
    'backend.viral_patterns', 'backend.product_card_parser', 'backend.model_manager', 'backend.updater',
    'backend.url_downloader', 'backend.utils',
]
for _pkg in ('sherpa_onnx', 'soundfile', 'rapidocr_onnxruntime', 'pypinyin', 'onnxruntime'):
    tmp_ret = collect_all(_pkg)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]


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
    icon=[icon_file],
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
if is_mac:
    app = BUNDLE(
        coll,
        name='SceneGIF.app',
        icon=icon_file,
        bundle_identifier=None,
    )

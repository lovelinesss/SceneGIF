<p align="center">
  <img src="frontend/icon.png" width="88" height="88" alt="SceneGIF Logo">
</p>

<h1 align="center">SceneGIF Storyboard Studio</h1>

<p align="center">
  <b>Local-first AI Storyboard Extractor, Script Analyzer & Browser Companion for Short-Form Video Breakdown</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-blue" alt="Platform">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB" alt="Python">
  <img src="https://img.shields.io/badge/Extension-Chrome%20%7C%20Edge%20MV3-4285F4" alt="Extension">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
</p>

<p align="center">
  <a href="README.md">简体中文</a> | <b>English</b>
</p>

---

## UI Preview

### Main Interface · Light & Dark Mode (One-Click Segmented Controls & Bilingual UI)

<table>
  <tr>
    <td align="center"><b>Light Mode</b></td>
    <td align="center"><b>Dark Mode</b></td>
  </tr>
  <tr>
    <td><img src="docs/images/05-home-en.png" alt="SceneGIF English UI Light Mode"></td>
    <td><img src="docs/images/06-home-dark-en.png" alt="SceneGIF English UI Dark Mode"></td>
  </tr>
</table>

### Storyboard Workbench (⚡ Golden First-3-Seconds Hook Highlight & Hover Audio Preview)

<p align="center">
  <img src="docs/images/07-workbench-en.png" alt="Storyboard Workbench (English)" width="100%">
</p>

### Inspiration Library (Masonry Gallery, Preset Tag Filters & Excel/Text Export)

<p align="center">
  <img src="docs/images/08-favorites-en.png" alt="Inspiration Library (English)" width="100%">
</p>

---

## Key Features

- **Fast Scene Splitting & Multi-Format Export**
  - Uses FFmpeg scene-change detection to split any short-form video into individual shots, exporting crisp covers, lightweight scene GIFs, **Animated 3×3 Contact Sheets**, **Interactive HTML Review Reports**, and **Structured Excel Storyboard Sheets**.
  - Clean macOS-inspired segmented controls for sensitivity, GIF max width, FPS, ASR engine, and subtitle calibration, with disk-backed preferences, smooth OS-following Light/Dark mode, and instant **Chinese / English UI toggle**.
- **Local Offline AI Speech Recognition & Dual-Engine Subtitle Calibration**
  - Supports local offline **Qwen3-ASR** and **Paraformer** models via `sherpa-onnx` — zero cloud API keys, zero data upload.
  - Pairs with **RapidOCR** (`rapidocr-onnxruntime`, bundled default OCR model with optional PP-OCRv5 upgrade) to scan hard-burned captions, mine hotwords, and align spoken transcripts accurately to every scene timestamp.
- **Interactive Storyboard Workbench & Golden First-3-Seconds Focus**
  - Hover any shot for smooth inline video playback (with synced audio/mute toggle).
  - Automatically highlights the **⚡ Golden First 3 Seconds Hook Zone** with a dedicated border, filter pill, and one-click hook copy button.
- **Inspiration Library**
  - Save standout shots (auto-clipped MP4 segments at your chosen resolution) and viral quotes into a local SQLite gallery. Supports optional local **Chinese-CLIP** auto-tagging, custom tag presets, and one-click Excel / pure-script export.
- **Chrome / Edge Companion Extension (`browser_extension/`)**
  - Adds a compact dual-pill floating bar (`⚡ Push` + `⬇ Download`) on feed cards across Douyin, Xiaohongshu (RedNote), Bilibili, OceanEngine, Chanmama, etc.:
    - **`⚡ Push`**: Silently sends the video into your local SceneGIF splitting queue.
    - **`⬇ Download Only`**: Saves watermark-free original MP4 videos or full Xiaohongshu HD photo carousels (auto-converted from WebP/AVIF to universal `.jpg`) straight to `~/Downloads/SceneGIF下载/` without entering the splitting queue.
  - Automatically excludes profile avatars and live-stream cards, and hides cleanly when detail modals open.
- **Dual-Channel Lightweight Hot Updates**
  - Supports ~300 KB code-only incremental hot updates with SHA-256 verification, Python AST validation, and automatic boot-failure rollback across both **Gitee** (China fast lane) and **GitHub** (`updates` branch failover), plus offline `.zip` patch import.

---

## Quick Start

> **Note**: To keep this repository lightweight, it contains **source code only** — offline AI model weights and FFmpeg binaries are **not** bundled in Git.
> - **Works out of the box without any models**: Scene splitting, GIF / HTML Grid / Excel export, Inspiration Library, and browser extension push/download all run cleanly without downloading AI models (just keep "Extract Spoken Script" toggled off).
> - To enable **offline speech recognition** and **AI visual tagging**, download the optional models in Step 3 below.

### 1. Clone & Install Python Dependencies
```bash
git clone https://github.com/lovelinesss/SceneGIF.git
cd SceneGIF
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Install FFmpeg
Make sure `ffmpeg` and `ffprobe` are available in your system `PATH` (or placed inside `bin/`):
- **macOS**: `brew install ffmpeg`
- **Windows**: `winget install Gyan.FFmpeg` (or download from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) and place `ffmpeg.exe` & `ffprobe.exe` into `bin/`)

### 3. Download Offline AI Models (Optional / On Demand)

| Model | Purpose | Required? | Target Directory | Official Source |
| :--- | :--- | :---: | :--- | :--- |
| **Qwen3-ASR** (`int8`) | Offline ASR (High accuracy · Rec) | Pick 1 for ASR | `models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/` | [sherpa-onnx Releases](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) |
| **Paraformer-zh** (`int8`) | Offline ASR (Fast & lightweight) | Pick 1 for ASR | `models/sherpa-onnx-paraformer-zh-2023-09-14/` | [sherpa-onnx Releases](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) |
| **RapidOCR** | On-screen subtitle OCR | **Bundled** | Uses default models from `rapidocr-onnxruntime` (optional PP-OCRv5 in `models/ocr/`) | [RapidOCR](https://github.com/RapidAI/RapidOCR) |
| **Chinese-CLIP** (`int8`) | Visual scene auto-tagging | Optional | `models/chinese-clip-vit-base-patch16/` | [HuggingFace](https://huggingface.co/Xenova/chinese-clip-vit-base-patch16) |

#### One-Click Download Commands (Run in Project Root)

```bash
mkdir -p models

# 1) ASR model (recommended: Qwen3-ASR; or choose Paraformer for lighter footprint)
curl -L -o /tmp/qwen3-asr.tar.bz2 \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2
tar -xjf /tmp/qwen3-asr.tar.bz2 -C models/

# Optional: Paraformer lightweight ASR
curl -L -o /tmp/paraformer.tar.bz2 \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-2023-09-14.tar.bz2
tar -xjf /tmp/paraformer.tar.bz2 -C models/

# 2) Optional: Chinese-CLIP visual tagging model
mkdir -p models/chinese-clip-vit-base-patch16
curl -L -o models/chinese-clip-vit-base-patch16/model_quantized.onnx \
  https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/main/onnx/model_quantized.onnx
curl -L -o models/chinese-clip-vit-base-patch16/vocab.txt \
  https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/main/vocab.txt
curl -L -o models/chinese-clip-vit-base-patch16/config.json \
  https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/main/config.json
curl -L -o models/chinese-clip-vit-base-patch16/preprocessor_config.json \
  https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/main/preprocessor_config.json
```

> **Tip**: Subtitle OCR works immediately with the default models shipped inside `rapidocr-onnxruntime`. To upgrade to PP-OCRv5, place `ch_PP-OCRv5_det_mobile.onnx` and `ch_PP-OCRv5_rec_server.onnx` in `models/ocr/` and SceneGIF will automatically prefer them.

### 4. Launch SceneGIF
```bash
# Native desktop window mode (pywebview)
python3 app.py

# Or local web server mode (http://127.0.0.1:8000)
python3 server.py
```

### 5. Install the Browser Companion Extension (Chrome / Edge)
1. Open `chrome://extensions/` (or `edge://extensions/`).
2. Enable **Developer mode** in the top-right corner.
3. Click **Load unpacked** and select the `browser_extension` folder.

---

## Project Structure

```text
SceneGIF/
├── app.py                  # Desktop entry point (pywebview + hot-update loader)
├── server.py               # Local HTTP API & static file server
├── backend/                # Core engines
│   ├── scene_detector.py   # FFmpeg scene-change detection
│   ├── gif_exporter.py     # Scene GIF & OpenCV batch cover exporter
│   ├── html_grid.py        # Animated contact sheet generator
│   ├── html_report.py      # Interactive HTML review report
│   ├── excel_report.py     # Excel storyboard & inspiration library export
│   ├── speech_recognition.py # Offline ASR (Qwen3-ASR / Paraformer)
│   ├── subtitle_ocr.py     # RapidOCR subtitle scan & phonetic calibration
│   ├── visual_tagger.py    # Chinese-CLIP visual scene tagging
│   ├── favorites_db.py     # Local SQLite Inspiration Library
│   ├── url_downloader.py   # Watermark-free video & photo carousel downloader
│   ├── updater.py          # Dual-channel (Gitee + GitHub) hot updater
│   └── job_manager.py      # Async job queue & OS sleep/throttle guard
├── frontend/               # Desktop Web UI (HTML / CSS / JS + i18n.js)
├── browser_extension/      # Chrome / Edge Manifest V3 companion extension
├── launcher/               # Windows console-free Go launcher
├── build.bat / build.sh    # Windows / macOS PyInstaller build scripts
└── publish_update.py       # Dual-channel hot-update publisher
```

---

## Developers

- **[@lovelinesss](https://github.com/lovelinesss)** — Creator, Product Design & Core Development
- **Antigravity (Google DeepMind)** — AI Co-Author & Full-Stack Engineering

## Credits & Third-Party Licenses

Built on top of awesome open-source projects (each governed by its own license):
- [FFmpeg](https://ffmpeg.org/)
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) & Qwen3-ASR / Paraformer
- [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) & [ONNX Runtime](https://onnxruntime.ai/)
- [RapidOCR](https://github.com/RapidAI/RapidOCR) (PP-OCRv5)
- [pywebview](https://pywebview.flowrl.com/) / [XlsxWriter](https://xlsxwriter.readthedocs.io/)

## Disclaimer

This project is intended solely for personal study, video editing breakdown, creative analysis, and technical research. When parsing or downloading content from third-party platforms, please comply with the target platform's Terms of Service and copyright laws. Commercial infringement, unauthorized redistribution, or large-scale automated scraping is strictly prohibited.

## License

Released under the [MIT License](LICENSE).

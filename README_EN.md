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

## Highlights

<table>
  <tr>
    <td width="50%">
      <b>100% Local & Offline · Zero API Cost</b><br>
      Scene splitting, speech recognition, subtitle calibration, and 14-element tagging all run locally — no API keys, no cloud uploads.
    </td>
    <td width="50%">
      <b>136–185 MB Lite Builds · Built-In Model Manager</b><br>
      No 2 GB installer bloat; download, resume, upgrade, or clean AI models on demand inside the app via fast multi-mirror routing.
    </td>
  </tr>
  <tr>
    <td>
      <b>Unified Qwen3.5-0.8B · 14-Element Auto-Tagging</b><br>
      One compact native multimodal ONNX model powers both the ASR/OCR subtitle referee and 14-element image+script tagging.
    </td>
    <td>
      <b>Golden First-3s Focus · Hover Audio Workbench</b><br>
      Highlights the critical first 3 seconds, plays inline audio on hover, and live-syncs edits, merges, and deletions to Excel & HTML.
    </td>
  </tr>
  <tr>
    <td>
      <b>Companion Extension · Infinite Scroll & Watermark-Free</b><br>
      One-click push or download-only across Douyin, TikTok, Xiaohongshu, Bilibili, OceanEngine, and Chanmama with live progress cards.
    </td>
    <td>
      <b>350 KB Dual-Channel Hot Updates</b><br>
      Instant Gitee + GitHub code-only patches with SHA-256 verification, AST checks, and automatic boot rollback.
    </td>
  </tr>
</table>

---

## Key Features

- **Fast Scene Splitting & Multi-Format Export**
  - Uses FFmpeg scene-change detection to split any short-form video into individual shots, exporting crisp covers, lightweight scene GIFs, **Animated 3×3 Contact Sheets**, **Interactive HTML Review Reports**, and **Structured Excel Storyboard Sheets**.
  - Clean macOS-inspired segmented controls for sensitivity, GIF max width, FPS, ASR engine, and subtitle calibration, with disk-backed preferences, smooth OS-following Light/Dark mode, and instant **Chinese / English UI toggle**.
- **100% Local AI Speech Recognition, Subtitle Referee & 14-Element Auto-Tagging**
  - Runs local **Qwen3-ASR** / **Paraformer** (`sherpa-onnx`) + **PP-OCRv5** hard-caption OCR completely offline — zero cloud API keys, zero privacy upload.
  - Upgraded to unified **Qwen3.5-0.8B Native Multimodal ONNX** (replacing legacy Qwen3-0.6B + Chinese-CLIP): powers both the **ASR/OCR subtitle referee** and **14-element local image+script tagging** (Demand, Audience, Type, Feature, Pain Point, Scenario, Category PK, USP, Authority, Co-framing, Super Effect, Symbolic Action, Experiment, Emotion).
- **Built-In Domestic-Mirror AI Model Manager & Lightweight Lite Builds**
  - Ship lightweight no-model builds (**139–196 MB** for macOS/Windows). Open the bottom-left version pill → **AI Model Manager** to download, upgrade, resume, or clean local models via fast mirrors (`ModelScope / hf-mirror / gh-proxy` + HuggingFace/GitHub failover).
- **Interactive Storyboard Workbench & Golden First-3-Seconds Focus**
  - Hover any shot for smooth inline video playback (with synced audio/mute toggle).
  - Automatically highlights the **⚡ Golden First 3 Seconds Hook Zone** with a dedicated border, filter pill, and one-click hook copy button.
- **Inspiration Library**
  - Save standout shots (auto-clipped MP4 segments at your chosen resolution) and viral quotes into a local SQLite gallery. Supports 14-element tag filters, custom tag presets, and one-click Excel / pure-script export.
- **Chrome / Edge Companion Extension (`browser_extension/`, `v1.0.16`)**
  - Adds a compact dual-pill floating bar (`⚡ Push` + `⬇ Download`) on feed cards across Douyin, TikTok, Xiaohongshu (RedNote), Bilibili, OceanEngine, Chanmama, etc. (with infinite-scroll viewport tracking & live glassmorphic progress cards):
    - **`⚡ Push`**: Silently sends the video into your local SceneGIF splitting queue.
    - **`⬇ Download Only`**: Saves watermark-free original MP4 videos or full Xiaohongshu HD photo carousels (auto-converted from WebP/AVIF to universal `.jpg`) straight to `~/Downloads/SceneGIF下载/` without entering the splitting queue.
  - Automatically excludes profile avatars and live-stream cards, and hides cleanly when detail modals open.
- **Dual-Channel Lightweight Hot Updates**
  - Supports ~350 KB code-only incremental hot updates with SHA-256 verification, Python AST validation, and automatic boot-failure rollback across both **Gitee** and **GitHub** (`updates` branch), plus offline `.zip` patch import.

---

## Prebuilt Downloads (Recommended · Zero Setup)

Download the lightweight no-model packages from [**GitHub Releases (v1.0.33)**](https://github.com/lovelinesss/SceneGIF/releases/tag/v1.0.33) (includes FFmpeg & companion extension; download local AI models on demand inside the app's **AI Model Manager**):

| Platform | Package | Size | GitHub Direct | China Mirror |
| :--- | :--- | :---: | :--- | :--- |
| **Windows x64** | `SceneGIF-Windows-x64-Lite.zip` | **196.5 MB** | [Download](https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-Windows-x64-Lite.zip) | [Mirror](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-Windows-x64-Lite.zip) |
| **macOS (Apple Silicon)** | `SceneGIF-macOS-arm64-Lite.zip` | **139.4 MB** | [Download](https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-macOS-arm64-Lite.zip) | [Mirror](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-macOS-arm64-Lite.zip) |

> **macOS Gatekeeper note**: If macOS reports the unsigned app cannot be verified, drag `SceneGIF.app` into `/Applications` and run `xattr -cr /Applications/SceneGIF.app` once.

---

## Run from Source (Developers)

> **Note**: This repository contains **source code only** — offline AI model weights and FFmpeg binaries are **not** bundled in Git.
> - **Works out of the box without any models**: Scene splitting, GIF / HTML Grid / Excel export, Inspiration Library, and browser extension push/download all run cleanly without AI models.
> - To enable **offline ASR, subtitle referee & 14-element local tagging**, simply click the bottom-left version pill → **AI Model Manager** inside the app to download models with one click.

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

### 3. Download Offline AI Models (Recommended: In-App Model Manager)

Launch SceneGIF and click the bottom-left version pill → **AI Model Manager** to download any model below with HTTP Range resume and automatic mirror failover:

| Model | Size | Purpose | Primary Mirror | Target Directory |
| :--- | :---: | :--- | :--- | :--- |
| **Qwen3.5-0.8B Native Multimodal** (`q4 ONNX`) | 725 MB | Subtitle referee + 14-element image+script tagging | `hf-mirror.com` / HuggingFace | `models/qwen3.5-0.8b-onnx/` |
| **Qwen3-ASR 0.6B** (`int8`) | 941 MB | High-accuracy offline ASR (dialects & loud BGM) | `gh-proxy.com` / GitHub | `models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/` |
| **Paraformer-zh** (`int8`) | 232 MB | Fast lightweight offline ASR fallback | `hf-mirror.com` / HuggingFace | `models/sherpa-onnx-paraformer-zh-2023-09-14/` |
| **PP-OCRv5 Subtitle OCR** | 85 MB | High-precision hard-burned caption extraction | `modelscope.cn` / `hf-mirror.com` | `models/ocr/` |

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
│   ├── local_qwen35.py     # Shared local Qwen3.5-0.8B native multimodal ONNX engine
│   ├── text_referee.py     # Subtitle referee & script semantic classifier
│   ├── visual_tagger.py    # 14-element local image+script auto-tagging
│   ├── model_manager.py    # In-app domestic-mirror AI Model Manager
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

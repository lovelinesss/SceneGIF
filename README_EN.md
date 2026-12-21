<p align="center">
  <img src="frontend/icon.png" width="88" height="88" alt="SceneGIF Logo">
</p>

<h1 align="center">SceneGIF Storyboard Studio</h1>

<p align="center">
  <b>Local-first AI Storyboard Extractor, Script Analyzer & Browser Companion for Short-Form Video Breakdown</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v1.1.0-111827" alt="Version">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-blue" alt="Platform">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB" alt="Python">
  <img src="https://img.shields.io/badge/Extension-v1.0.19%20MV3-4285F4" alt="Extension">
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

### Storyboard Workbench (Zero-Black-Bar Full Player · Unified Rhythm Track · Live Engagement Metrics)

<p align="center">
  <img src="docs/images/07-workbench-en.png" alt="Storyboard Workbench (English)" width="100%">
</p>

### Inspiration Library (Masonry Gallery, Preset Tag Filters & Excel/Text Export)

<p align="center">
  <img src="docs/images/08-favorites-en.png" alt="Inspiration Library (English)" width="100%">
</p>

---

## What's New in v1.1.0

<table>
  <tr>
    <td width="50%">
      <b>Downloads Inbox · 5×2 Full-Bleed Grid & In-Place Extraction</b><br>
      Dedicated inbox for downloaded media with Card Grid / Data List views, zero-black-bar previews, in-place queued extraction, and <code>Esc</code> origin-aware back navigation.
    </td>
    <td width="50%">
      <b>Lossless MP4 Embedded Metrics · One-Click Live Refresh</b><br>
      Extension <code>v1.0.19</code> passive API sniffer + backend fallback embeds likes, comments, collects, shares, author, source URL & timestamp right inside the MP4; jump to source or refresh live stats in one click.
    </td>
  </tr>
  <tr>
    <td>
      <b>Refactored Studio Workbench · Unified Rhythm Track</b><br>
      Zero-black-bar adaptive full video player on the left paired with a synchronized scrubber + cut-density rhythm track (clicks strictly lock to shot frame 1) and Golden First-3s highlight.
    </td>
    <td>
      <b>Fast 3-Frame Qwen3.5-0.8B · 100% Local Auto-Tagging</b><br>
      Zero cloud API fees or uploads; unified multimodal ONNX model runs both subtitle calibration and sharper 3-frame image+script tagging with Mac/Windows parity.
    </td>
  </tr>
  <tr>
    <td>
      <b>SQLite History · Multi-Sheet Storyboard Excel Export</b><br>
      Migrated job history to fast local SQLite; batch-export clean scripts or multi-sheet storyboard workbooks with per-shot checkbox filtering.
    </td>
    <td>
      <b>136–185 MB Lite Builds · Polished Cross-Platform UX</b><br>
      Built-in Model Manager & 465 KB dual-channel hot updates, plus 16:10 adaptive startup window sizing, welcome screen, interactive onboarding tour, and full Dark Mode parity.
    </td>
  </tr>
</table>

---

## Key Features

- **Fast Scene Splitting & Multi-Sheet Storyboard Export**
  - Uses FFmpeg scene-change detection with fade/flashback refinement to split any short-form video into shots, exporting crisp covers, lightweight scene GIFs, **Animated Contact Sheets**, **Interactive HTML Reports**, and **Multi-Sheet Storyboard Excel Workbooks** (with per-shot checkboxes inside the export view).
  - Streamlined sidebar grouped into **GIF Settings / Speech Recognition / Export Location**, with smooth GPU transitions, cross-platform macOS/Windows parity, disk-backed preferences, OS-following Light/Dark mode, and instant **Chinese / English UI toggle**.
- **Dedicated Downloads Inbox**
  - Watermark-free videos saved via the extension's `⬇ Download Only` or in-app quick URL download collect in the **Downloads Inbox** with a **5×2 full-bleed zero-black-bar Card Grid** and **Data List** toggle.
  - Trigger single or batch extraction **in-place** without leaving the inbox; press `Esc` from the workbench to return straight back.
- **Lossless MP4 Embedded Engagement Metrics & Live Refresh**
  - Embeds **likes, comments, collects, shares, author, source URL, and snapshot timestamp** inside the MP4 metadata atom via lossless FFmpeg `-c copy` (~15ms, zero re-encoding), so metrics travel with the file even when moved or dragged back into SceneGIF.
  - Single-row workbench metrics header displays the snapshot time, a clickable **`Source ↗`** link opening the original video in your system browser, and a **`↻ Refresh`** button to pull live stats from Douyin / Xiaohongshu / Bilibili and sync back into SQLite & MP4.
- **Refactored Full-Player Workbench & Golden First-3s Focus**
  - Left column pairs a **zero-black-bar adaptive full video player** with a **unified playback scrubber & cut-density rhythm track** (fast/brisk/normal/long shots visualized proportionally; clicking any block locks strictly to frame 1 of that shot).
  - Right storyboard highlights the **⚡ Golden First 3 Seconds Hook Zone**, supports smooth inline hover playback with audio toggle, and live-syncs shot merges/deletions.
- **100% Local AI Speech Recognition, Subtitle Referee & 3-Frame Visual Tagging**
  - Runs local **Qwen3-ASR** / **Paraformer** (`sherpa-onnx`) + **PP-OCRv5** hard-caption OCR completely offline with automatic phonetic calibration.
  - Unified **Qwen3.5-0.8B Native Multimodal ONNX** handles both the **ASR/OCR subtitle referee** and fast **3-frame image+script auto-tagging**.
- **SQLite History, Inspiration Library & Cross-Platform Onboarding**
  - Local SQLite powers both job history and the Inspiration Library (auto-clipped MP4 shot segments at your chosen resolution, tag filtering, custom presets, and Excel/text export).
  - Includes a full-screen welcome experience, a **6-step interactive spotlight onboarding tour**, and adaptive `16:10` window sizing across macOS and Windows displays.
- **Chrome / Edge Companion Extension (`browser_extension/`, `v1.0.19`)**
  - Includes a passive `document_start` API/SSR metrics sniffer (`metrics_sniffer.js`) capturing full likes/comments/collects/shares with zero extra requests across Douyin, TikTok, Xiaohongshu (RedNote), Bilibili, OceanEngine, and Chanmama.
  - Adds floating `⚡ Push` + `⬇ Download` controls on feed cards with live progress cards and instant embedded-metrics feedback.
- **Built-In AI Model Manager & Dual-Channel Hot Updates**
  - Lightweight no-model builds (**136–185 MB** for macOS/Windows) with an integrated **Update & Model Center** supporting fast mirrors (`ModelScope / hf-mirror / gh-proxy` + HuggingFace/GitHub failover) and ~465 KB incremental hot updates with SHA-256 verification, AST validation, and automatic boot rollback.

---

## Prebuilt Downloads (Recommended · Zero Setup)

Download the latest lightweight no-model packages from [**GitHub Releases (v1.1.0)**](https://github.com/lovelinesss/SceneGIF/releases/tag/v1.1.0) (includes FFmpeg & companion extension `v1.0.19`; download local AI models on demand inside the app's **AI Model Manager**; previous releases remain available under [All Releases](https://github.com/lovelinesss/SceneGIF/releases)):

| Platform | Package | Size | GitHub Direct | China Mirror |
| :--- | :--- | :---: | :--- | :--- |
| **Windows x64** | `SceneGIF-Windows-x64-Lite.zip` | **185.2 MB** | [Download](https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-Windows-x64-Lite.zip) | [Mirror](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-Windows-x64-Lite.zip) |
| **macOS (Apple Silicon)** | `SceneGIF-macOS-arm64-Lite.zip` | **136.3 MB** | [Download](https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-macOS-arm64-Lite.zip) | [Mirror](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-macOS-arm64-Lite.zip) |

> **macOS Gatekeeper note**: If macOS reports the unsigned app cannot be verified, drag `SceneGIF.app` into `/Applications` and run `xattr -cr /Applications/SceneGIF.app` once.

---

## Run from Source (Developers)

> **Note**: This repository contains **source code only** — offline AI model weights and FFmpeg binaries are **not** bundled in Git.
> - **Works out of the box without any models**: Scene splitting, GIF / HTML Grid / Excel export, Inspiration Library, and browser extension push/download all run cleanly without AI models.
> - To enable **offline ASR, subtitle referee & local visual+script tagging**, simply click the bottom-left version pill → **AI Model Manager** inside the app to download models with one click.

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
| **Qwen3.5-0.8B Native Multimodal** (`q4 ONNX`) | 725 MB | Subtitle referee + image+script auto-tagging | `hf-mirror.com` / HuggingFace | `models/qwen3.5-0.8b-onnx/` |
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
│   ├── excel_report.py     # Multi-sheet storyboard Excel, script & library export
│   ├── speech_recognition.py # Offline ASR (Qwen3-ASR / Paraformer)
│   ├── subtitle_ocr.py     # RapidOCR subtitle scan & phonetic calibration
│   ├── local_qwen35.py     # Shared local Qwen3.5-0.8B native multimodal ONNX engine
│   ├── text_referee.py     # Subtitle referee & script semantic classifier
│   ├── visual_tagger.py    # Fast local 3-frame image+script auto-tagging
│   ├── model_manager.py    # In-app domestic-mirror AI Model Manager
│   ├── job_store.py        # Local SQLite job history store
│   ├── favorites_db.py     # Local SQLite Inspiration Library
│   ├── video_meta.py       # Lossless MP4 embedded engagement metrics & timestamps
│   ├── url_downloader.py   # Watermark-free downloader & live metrics refresh
│   ├── updater.py          # Dual-channel (Gitee + GitHub) hot updater
│   └── job_manager.py      # Async job queue & OS sleep/throttle guard
├── frontend/               # Desktop Web UI (HTML / CSS / JS + i18n.js)
├── browser_extension/      # Chrome / Edge MV3 companion extension (v1.0.19)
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

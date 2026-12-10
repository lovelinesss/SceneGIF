<p align="center">
  <img src="frontend/icon.png" width="88" height="88" alt="SceneGIF Logo">
</p>

<h1 align="center">SceneGIF 智能分镜提取</h1>

<p align="center">
  <b>面向短视频拉片、爆款拆解与脚本复盘的纯本地离线桌面端工具 + 浏览器伴侣插件</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-blue" alt="Platform">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB" alt="Python">
  <img src="https://img.shields.io/badge/Extension-Chrome%20%7C%20Edge%20MV3-4285F4" alt="Extension">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
</p>

<p align="center">
  <b>简体中文</b> | <a href="README_EN.md">English</a>
</p>

---

## 界面预览

### 主界面 · 浅色 / 深色模式（一键点选参数栏 + 链接直达解析）

<table>
  <tr>
    <td align="center"><b>浅色外观</b></td>
    <td align="center"><b>深色外观</b></td>
  </tr>
  <tr>
    <td><img src="docs/images/01-home-light.png" alt="SceneGIF 浅色主界面"></td>
    <td><img src="docs/images/02-home-dark.png" alt="SceneGIF 深色主界面"></td>
  </tr>
</table>

### 分镜工作台（⚡ 黄金前 3 秒高亮 + 逐镜台词与悬停有声预览）

<p align="center">
  <img src="docs/images/03-workbench-hook.png" alt="分镜工作台与黄金前3秒高亮" width="100%">
</p>

### 爆款灵感库（瀑布流收藏 + 预设词库筛选 + 一键导出）

<p align="center">
  <img src="docs/images/04-favorites-library.png" alt="爆款灵感库" width="100%">
</p>

---

## 项目亮点

<table>
  <tr>
    <td width="50%">
      <b>100% 纯本地离线 · 零 API 费用</b><br>
      切分镜、语音提取、硬字幕校对、14 要素打标全部本机运行，无需配置云端 API Key，素材隐私零上传。
    </td>
    <td width="50%">
      <b>136~185 MB 轻量包 · 国内源一键下模型</b><br>
      告别 2 GB 大安装包；内置国内高速源模型管理中心（<code>ModelScope / hf-mirror / gh-proxy</code>），支持断点续传与旧模型一键清理。
    </td>
  </tr>
  <tr>
    <td>
      <b>Qwen3.5-0.8B 原生多模态 · 14 要素双维度打标</b><br>
      单模型同时完成字幕纠错裁判与「画面 + 文案」14 要素打标（需求/人群/品类PK/USP/权威背书/同框/符号动作/超级效果等）。
    </td>
    <td>
      <b>黄金前 3 秒聚焦 · 悬停有声拉片工作台</b><br>
      自动高亮黄金前 3 秒完播钩子区，鼠标悬停即播原声分镜，支持合并/删镜并实时同步 Excel 分镜表与 HTML 报告。
    </td>
  </tr>
  <tr>
    <td>
      <b>全平台浏览器插件 · 无限下滑秒推 & 无水印仅下载</b><br>
      支持抖音、TikTok、小红书、B 站、巨量创意、蝉妈妈、考古加，卡片一键静默推送带网页右上角实时进度条。
    </td>
    <td>
      <b>双源 350 KB 增量热更新 · 异常自动回滚</b><br>
      内置 Gitee + GitHub 双通道测速热更新，秒级升级新功能，绝不动本地模型、历史任务与灵感库。
    </td>
  </tr>
</table>

---

## 核心特性

- **极速智能分镜切分与动图导出**
  - 基于 FFmpeg 场景变化检测，自动将整条短视频按镜头切换拆分为独立分镜，一键输出高清封面、轻量化分镜动图（GIF）、**动态九宫格大图**、**交互式 HTML 复盘报告**与 **Excel 分镜拆解表**。
  - 左侧参数栏采用 macOS 风格横向一键点选分段按钮（敏感度、GIF 分辨率、帧率、语音引擎、字幕校对），支持磁盘偏好持久化与跟随系统深/浅色外观平滑切换。
- **纯本地离线 AI 口播提取、字幕裁判与 14 要素双维度打标**
  - 支持 **Qwen3-ASR** / **Paraformer** 本地离线语音模型（`sherpa-onnx`）+ **PP-OCRv5** 硬字幕提取，全程纯本地推理，无隐私上传。
  - 全新升级 **Qwen3.5-0.8B 原生多模态 ONNX**（单模型平替原 Qwen3-0.6B + Chinese-CLIP）：同时负责 **ASR/OCR 字幕纠错裁判** 与 **14 要素纯本地「画面 + 文案」双维度自动打标**（需求/人群/类型/特征/痛点/场景/品类PK/USP/权威背书/同框/超级效果/符号动作/实验/情绪）。
- **内置国内源「AI 模型管理中心」 & 轻量无模型安装包**
  - 提供仅 **139~196 MB** 的 Windows / macOS 轻量无模型成品包；打开软件点左下角版本号 → **「AI 模型管理」**，即可通过 `ModelScope / hf-mirror / gh-proxy` 国内高速源一键按需下载或升级本地模型（支持 HTTP Range 断点续传与旧模型一键清理）。
- **沉浸式分镜工作台 & 黄金前 3 秒重点高亮**
  - 独立分镜工作台，鼠标悬停即可有声/静音流畅预览任意分镜原片。
  - 自动高亮 **⚡ 黄金前 3 秒完播钩子区**（专属强调边框、独立筛选标签与一键复制前 3 秒钩子台词）。
- **爆款灵感库（收藏与复用）**
  - 一键收藏高价值分镜（自动裁切指定分辨率 MP4 片段与文案），支持 14 要素标签筛选、自定义标签词库，以及导出 Excel 灵感表 / 纯文案集。
- **Chrome / Edge 浏览器伴侣插件（`browser_extension/`，`v1.0.16`）**
  - 支持抖音、TikTok、小红书、B 站、巨量创意、蝉妈妈、考古加等平台，瀑布流卡片右上角自动挂载双胶囊悬浮条（无限下滑自动补挂 + 网页右上角实时下载进度卡片）：
    - **`⚡ 推送`**：一键静默送入本地 SceneGIF 队列自动拆解分镜。
    - **`⬇`（仅下载）**：不进拆解队列，直接将**无水印原片 MP4** 或**小红书整组无水印高清原图**（自动将 WebP/AVIF 转为通用高画质 `.jpg`）保存到系统 `下载/SceneGIF下载/` 目录。
  - 智能过滤主页头像与直播卡片，详情弹窗打开时自动避让隐藏，并支持弹窗批量勾选与右键菜单。
- **双源增量热更新体系**
  - 固定主程序外壳 + 约 350 KB 代码增量热更新（含 SHA-256 校验、AST 语法体检与启动崩溃自动回滚），支持国内 **Gitee** + **GitHub** 双源并行测速在线更新与离线 `.zip` 补丁导入。

---

## 直接下载成品包（推荐 · 免配环境）

前往 [**GitHub Releases (v1.0.33)**](https://github.com/lovelinesss/SceneGIF/releases/tag/v1.0.33) 下载对应平台的轻量无模型压缩包（内置 FFmpeg 与浏览器插件，打开后在「更新与模型中心 → AI 模型管理」里国内源一键下载本地模型）：

| 平台 | 成品压缩包 | 体积 | GitHub 直链 | 国内加速直链 |
| :--- | :--- | :---: | :--- | :--- |
| **Windows x64** | `SceneGIF-Windows-x64-Lite.zip` | **196.5 MB** | [下载](https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-Windows-x64-Lite.zip) | [国内加速](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-Windows-x64-Lite.zip) |
| **macOS (Apple Silicon)** | `SceneGIF-macOS-arm64-Lite.zip` | **139.4 MB** | [下载](https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-macOS-arm64-Lite.zip) | [国内加速](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.0.33/SceneGIF-macOS-arm64-Lite.zip) |

> **macOS 首次打开提示**：若提示“已损坏/无法验证开发者”，拖入「应用程序」后在终端执行一次 `xattr -cr /Applications/SceneGIF.app` 即可。

---

## 从源码运行（开发者）

> **说明**：为保持 Git 仓库轻量，本仓库**仅包含纯源码，不内置离线 AI 模型与 FFmpeg 二进制文件**。
> - **不下载任何模型**也能直接使用：智能分镜切分、动图 / 九宫格 / HTML / Excel 导出、爆款灵感库、浏览器插件一键推送与无水印仅下载。
> - 如需启用**本地离线语音识别、字幕裁判与 14 要素视觉打标**，启动软件后点击左下角版本号 → **「AI 模型管理」** 即可通过国内高速源一键下载，无需手动敲命令。

### 1. 克隆仓库并安装 Python 依赖
```bash
git clone https://github.com/lovelinesss/SceneGIF.git
cd SceneGIF
python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 安装 FFmpeg
确保系统环境变量 `PATH` 中已有 `ffmpeg` 和 `ffprobe`（或将其可执行文件放到项目 `bin/` 目录下）：
- **macOS**：`brew install ffmpeg`
- **Windows**：`winget install Gyan.FFmpeg`（或从 [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) 下载后把 `ffmpeg.exe`、`ffprobe.exe` 放入项目 `bin/` 目录）

### 3. 下载离线 AI 模型（推荐在软件内一键国内源下载）

启动软件后，点击左下角版本号 → 切到 **「AI 模型管理」** 即可通过国内高速源一键下载以下模型（支持断点续传）：

| 模型 | 体积 | 用途 | 主力国内源 | 存放目录 |
| :--- | :---: | :--- | :--- | :--- |
| **Qwen3.5-0.8B 原生多模态** (`q4 ONNX`) | 725 MB | 字幕纠错裁判 + 14 要素「画面+文案」本地打标 | `hf-mirror.com` | `models/qwen3.5-0.8b-onnx/` |
| **Qwen3-ASR 0.6B** (`int8`) | 941 MB | 主力高精度离线语音识别（方言/强 BGM） | `gh-proxy.com` | `models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/` |
| **Paraformer-zh** (`int8`) | 232 MB | 极速轻量离线语音识别（低配备用） | `hf-mirror.com` | `models/sherpa-onnx-paraformer-zh-2023-09-14/` |
| **PP-OCRv5 硬字幕识别** | 85 MB | 视频画面硬字幕高精度提取 | **阿里魔搭 `modelscope.cn`** | `models/ocr/` |

### 4. 启动应用
```bash
# 桌面窗口模式（pywebview）
python3 app.py

# 或纯浏览器 Web 模式（默认 http://127.0.0.1:8000）
python3 server.py
```

### 5. 安装浏览器伴侣插件（Chrome / Edge）
1. 浏览器地址栏打开 `chrome://extensions/`（Edge 打开 `edge://extensions/`）。
2. 打开右上角 **「开发者模式」**。
3. 点击 **「加载已解压的扩展程序」**，选择项目里的 `browser_extension` 文件夹即可使用。

---

## 目录结构

```text
SceneGIF/
├── app.py                  # 桌面端主入口（pywebview + 热更新引导器）
├── server.py               # 本地 HTTP API 与前端静态服务
├── backend/                # 核心业务引擎
│   ├── scene_detector.py   # FFmpeg 极速镜头切分
│   ├── gif_exporter.py     # 分镜 GIF 与 OpenCV 批量封面导出
│   ├── html_grid.py        # 动态九宫格生成
│   ├── html_report.py      # 交互式 HTML 复盘报告
│   ├── excel_report.py     # Excel 分镜表与灵感库导出
│   ├── speech_recognition.py # 本地离线 ASR（Qwen3-ASR / Paraformer）
│   ├── subtitle_ocr.py     # 本地 PP-OCRv5 画面字幕提取与纠错
│   ├── local_qwen35.py     # 本地 Qwen3.5-0.8B 原生多模态 ONNX 共享引擎
│   ├── text_referee.py     # 字幕纠错裁判与脚本语义分类
│   ├── visual_tagger.py    # 14 要素纯本地「画面+文案」双维度打标
│   ├── model_manager.py    # 国内源 AI 模型管理中心（断点续传/旧模型清理）
│   ├── favorites_db.py     # 爆款灵感库本地 SQLite 管理
│   ├── url_downloader.py   # 多平台无水印视频/图文解析与仅下载引擎
│   ├── updater.py          # 增量热更新与安全回滚
│   └── job_manager.py      # 异步任务队列与系统休眠/降频防护
├── frontend/               # 桌面端 UI（HTML / CSS / JS，支持深浅色主题）
├── browser_extension/      # Chrome / Edge Manifest V3 伴侣插件
├── launcher/               # Windows 无黑框启动器源码（Go）
├── build.bat / build.sh    # Windows / macOS PyInstaller 打包脚本
├── publish_update.py       # 增量热更新补丁打包与发布脚本
└── 使用说明.md              # 详细中文图文使用手册
```

---

## 开发者

- **[@lovelinesss](https://github.com/lovelinesss)** — 项目发起人、产品设计与核心开发
- **Antigravity (Google DeepMind)** — AI 协同架构与全栈工程开发

## 致谢与第三方协议

本项目构建于以下优秀开源项目之上，各组件遵循其各自原开源协议：
- [FFmpeg](https://ffmpeg.org/)
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) & Qwen3-ASR / Paraformer
- [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) & [ONNX Runtime](https://onnxruntime.ai/)
- [RapidOCR](https://github.com/RapidAI/RapidOCR) (PP-OCRv5)
- [pywebview](https://pywebview.flowrl.com/) / [XlsxWriter](https://xlsxwriter.readthedocs.io/)

## 免责声明

本项目仅供个人学习、短视频拉片拆解、剪辑结构分析与技术研究使用。使用本软件及浏览器插件解析、下载任何第三方平台（包括但不限于抖音、小红书、B 站等）的公开内容时，请严格遵守目标平台的服务条款与相关法律法规，尊重原作者版权，**严禁用于商业侵权、二次盗搬或大规模自动化抓取**。因违规使用产生的一切责任由使用者自行承担。

## 开源协议

本项目源代码基于 [MIT License](LICENSE) 开源。

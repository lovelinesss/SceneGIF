<p align="center">
  <img src="frontend/icon.png" width="88" height="88" alt="SceneGIF Logo">
</p>

<h1 align="center">SceneGIF 智能分镜提取</h1>

<p align="center">
  <b>面向短视频拉片、爆款拆解与脚本复盘的纯本地离线桌面端工具 + 浏览器伴侣插件</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v1.1.0-111827" alt="Version">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS-blue" alt="Platform">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB" alt="Python">
  <img src="https://img.shields.io/badge/Extension-v1.0.19%20MV3-4285F4" alt="Extension">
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

### 分镜工作台（左侧零黑边全画幅播放器 + 一体化节奏轨 + 实时互动数据 + 黄金前 3 秒高亮）

<p align="center">
  <img src="docs/images/03-workbench-hook.png" alt="分镜工作台与黄金前3秒高亮" width="100%">
</p>

### 爆款灵感库（瀑布流收藏 + 预设词库筛选 + 一键导出）

<p align="center">
  <img src="docs/images/04-favorites-library.png" alt="爆款灵感库" width="100%">
</p>

---

## v1.1.0 大版本亮点

<table>
  <tr>
    <td width="50%">
      <b>素材下载箱 · 5×2 无黑边选片与原地拆解</b><br>
      独立素材收件箱，支持卡片网格 / 数据列表双视图切换、无黑边全画幅预览、选中视频原地队列拆解与 <code>Esc</code> 快捷返回原页。
    </td>
    <td width="50%">
      <b>MP4 无损内置互动数据 · 一键更新与直达原链</b><br>
      插件 <code>v1.0.19</code> 启动期被动嗅探 + 后端兜底补采，下载瞬间将赞/评/藏/转、博主、原链与记录时间无损写进 MP4；工作台支持点击跳转原视频与一键拉取最新数据。
    </td>
  </tr>
  <tr>
    <td>
      <b>全画幅分镜工作台 · 一体化进度节奏轨</b><br>
      左侧零黑边大屏播放器 + 进度条/切镜节奏轨二合一（点击彩色块严格锁定分镜首帧），自动高亮黄金前 3 秒，悬停即播有声原片。
    </td>
    <td>
      <b>Qwen3.5-0.8B 3 帧提速 · 本地双维度打标</b><br>
      100% 纯本地离线零 API 费用；单模型平替完成字幕纠错裁判与 3 帧「画面 + 文案」双维度打标，标签体系去冗提准。
    </td>
  </tr>
  <tr>
    <td>
      <b>SQLite 历史库 · 多子表分镜 Excel 导出</b><br>
      历史记录全面迁移至 SQLite 数据库；脚本导出支持批量纯文案与多子表分镜 Excel（每个视频独立 Sheet，支持逐镜勾选导出）。
    </td>
    <td>
      <b>136~185 MB 轻量包 · 跨平台丝滑体验</b><br>
      内置国内源模型管理中心与双源 465 KB 增量热更新；新增 16:10 Mac/Win 自适应窗口、全屏欢迎页、交互式新手引导与深色模式全量适配。
    </td>
  </tr>
</table>

---

## 核心特性

- **极速智能分镜切分与多表脚本导出**
  - 基于 FFmpeg 场景变化检测与渐变/闪回转场优化，自动将整条短视频拆分为独立分镜，输出高清封面、轻量化动图（GIF）、**动态九宫格大图**、**交互式 HTML 复盘报告**与 **多子表分镜 Excel**（脚本导出页支持自由逐镜勾选需要导出的镜头）。
  - 侧边栏精简为三大分组（**动图 GIF 设置 / 语音识别设置 / 导出位置设置**），全套交互控件与流畅过渡动画同步适配 macOS 与 Windows，支持磁盘偏好持久化与系统深/浅色外观平滑切换。
- **全新「素材下载箱」独立工作流**
  - 插件「仅下载」与软件内「链接下载」保存的无水印原片统一汇聚在「素材下载箱」，支持 **5×2 无黑边全画幅卡片网格** 与 **数据列表视图** 一键切换。
  - 在下载箱内直接点击「立即拆解」或批量勾选拆解，任务直接在当前页原地排队完成、无需跳转页面；查看分镜后按 `Esc` 或点击返回按钮自动回到下载箱。
- **MP4 无损内置互动数据 & 一键实时更新**
  - 下载视频时通过 FFmpeg 无损流拷贝（`-c copy`，零重编码、~15ms）把 **点赞 / 评论 / 收藏 / 转发 / 博主 / 原视频链接 / 记录时间** 直接写入 MP4 文件自身元数据，文件移动到任意位置或重新拖入软件均自动识别恢复。
  - 工作台互动数据卡片采用极简单排头部，展示数据**记录时间**，点击 **`原视频 ↗`** 直接用系统浏览器打开原视频，点击 **`↻ 更新`** 一键拉取抖音 / 小红书 / B 站最新实时互动数据并同步回写 SQLite 与原片 MP4。
- **重构后的全画幅分镜工作台 & 黄金前 3 秒聚焦**
  - 左侧配备**零黑边自适应全画幅原片播放器** + **一体化播放进度与切镜节奏轨**（快切/偏快/常规/长镜等比可视化，点击任意分镜块严格锁定该镜头第一帧）。
  - 右侧分镜列表自动高亮 **⚡ 黄金前 3 秒完播钩子区**，悬停流畅播放原声分镜，支持合并/删镜并实时同步报告。
- **纯本地离线 AI 口播提取、字幕裁判与 3 帧视觉打标**
  - 支持 **Qwen3-ASR** / **Paraformer** 本地离线语音模型（`sherpa-onnx`）+ **PP-OCRv5** 硬字幕提取（自动协同纠错），全程纯本地推理、隐私零上传。
  - **Qwen3.5-0.8B 原生多模态 ONNX** 单模型同时负责 **ASR/OCR 字幕纠错裁判** 与 **3 帧「画面 + 文案」双维度自动打标**，Mac 与 Windows 保持一致的高速打标体验。
- **SQLite 历史存储、爆款灵感库 & 跨平台新手引导**
  - 历史拆解任务与爆款灵感库均基于本地 SQLite 高速存储，支持一键收藏高价值分镜（自动裁切指定分辨率 MP4 片段）、多维标签筛选与自定义词库。
  - 首次打开提供跨平台**全屏欢迎页**与 **6 步交互式聚光灯新手引导**，并按屏幕比例自动计算最佳 `16:10` 启动窗口尺寸。
- **Chrome / Edge 浏览器伴侣插件（`browser_extension/`，`v1.0.19`）**
  - 支持抖音、TikTok、小红书、B 站、巨量创意、蝉妈妈、考古加，新增 `document_start` 启动期被动接口嗅探器（`metrics_sniffer.js`），零额外请求精准捕获完整赞/评/藏/转（含抖音流式搜索与 SSR 数据）。
  - 瀑布流卡片右上角自动挂载双胶囊悬浮条（无限下滑自动补挂 + 网页右上角实时进度条与内置数据回显）：
    - **`⚡ 推送`**：一键静默送入本地 SceneGIF 队列自动拆解分镜。
    - **`⬇`（仅下载）**：直接将**无水印原片 MP4**（自动内置互动数据）或**小红书整组无水印高清原图**（自动转 `.jpg`）保存至下载目录并在「素材下载箱」即时呈现。
- **内置国内源「AI 模型管理中心」 & 双源增量热更新**
  - 仅 **136~185 MB** 轻量无模型安装包；点击左下角版本号即可进入统一的「更新与模型中心」，支持国内高速源（`ModelScope / hf-mirror / gh-proxy`）一键下载模型，以及 **Gitee + GitHub** 双源 ~465 KB 增量热更新（SHA-256 校验、AST 语法体检与启动崩溃自动回滚）。

---

## 直接下载成品包（推荐 · 免配环境）

前往 [**GitHub Releases (v1.1.0)**](https://github.com/lovelinesss/SceneGIF/releases/tag/v1.1.0) 下载最新轻量无模型压缩包（内置 FFmpeg 与浏览器插件 `v1.0.19`，打开后在「更新与模型中心 → AI 模型管理」里国内源一键下载本地模型；历史版本亦完整保留在 [所有 Releases](https://github.com/lovelinesss/SceneGIF/releases)）：

| 平台 | 成品压缩包 | 体积 | GitHub 直链 | 国内加速直链 |
| :--- | :--- | :---: | :--- | :--- |
| **Windows x64** | `SceneGIF-Windows-x64-Lite.zip` | **185.2 MB** | [下载](https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-Windows-x64-Lite.zip) | [国内加速](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-Windows-x64-Lite.zip) |
| **macOS (Apple Silicon)** | `SceneGIF-macOS-arm64-Lite.zip` | **136.3 MB** | [下载](https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-macOS-arm64-Lite.zip) | [国内加速](https://gh-proxy.com/https://github.com/lovelinesss/SceneGIF/releases/download/v1.1.0/SceneGIF-macOS-arm64-Lite.zip) |

> **macOS 首次打开提示**：若提示“已损坏/无法验证开发者”，拖入「应用程序」后在终端执行一次 `xattr -cr /Applications/SceneGIF.app` 即可。

---

## 从源码运行（开发者）

> **说明**：为保持 Git 仓库轻量，本仓库**仅包含纯源码，不内置离线 AI 模型与 FFmpeg 二进制文件**。
> - **不下载任何模型**也能直接使用：智能分镜切分、动图 / 九宫格 / HTML / Excel 导出、爆款灵感库、浏览器插件一键推送与无水印仅下载。
> - 如需启用**本地离线语音识别、字幕裁判与 AI 视觉打标**，启动软件后点击左下角版本号 → **「AI 模型管理」** 即可通过国内高速源一键下载，无需手动敲命令。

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
| **Qwen3.5-0.8B 原生多模态** (`q4 ONNX`) | 725 MB | 字幕纠错裁判 + 「画面+文案」双维度本地打标 | `hf-mirror.com` | `models/qwen3.5-0.8b-onnx/` |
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
│   ├── excel_report.py     # 多子表分镜 Excel、纯脚本与灵感库导出
│   ├── speech_recognition.py # 本地离线 ASR（Qwen3-ASR / Paraformer）
│   ├── subtitle_ocr.py     # 本地 PP-OCRv5 画面字幕提取与纠错
│   ├── local_qwen35.py     # 本地 Qwen3.5-0.8B 原生多模态 ONNX 共享引擎
│   ├── text_referee.py     # 字幕纠错裁判与脚本语义分类
│   ├── visual_tagger.py    # 纯本地 3 帧「画面+文案」双维度智能打标
│   ├── model_manager.py    # 国内源 AI 模型管理中心（断点续传/旧模型清理）
│   ├── job_store.py        # 历史任务本地 SQLite 持久化存储
│   ├── favorites_db.py     # 爆款灵感库本地 SQLite 管理
│   ├── video_meta.py       # MP4 无损流拷贝内嵌互动数据与记录时间读写
│   ├── url_downloader.py   # 多平台无水印视频/图文解析、仅下载与实时数据刷新
│   ├── updater.py          # 双源增量热更新与安全回滚
│   └── job_manager.py      # 异步任务队列与系统休眠/降频防护
├── frontend/               # 桌面端 UI（HTML / CSS / JS + 欢迎页/新手引导/下载箱/全画幅工作台）
├── browser_extension/      # Chrome / Edge MV3 伴侣插件（v1.0.19，含 metrics_sniffer.js）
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

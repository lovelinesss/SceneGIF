# SceneGIF 热更新通道

- 最新版本：`v1.0.11` (build `2026113004`)
- 发布时间：2026-11-30 10:54
- 补丁大小：268 KB
- 更新说明：彻底解决「捕捉热词（画面字幕 OCR）」在最小化/切后台时卡住不动的问题：1) 关闭 PP-OCRv5 与 CLIP 的 ONNX Runtime 自旋锁空转（allow_spinning=0），消除 Windows 后台线程自旋锁饥饿；2) 为 RapidOCR 开启 CPU 内存池（enable_cpu_mem_arena=True）减少 Windows 堆锁竞争；3) 任务期间同时对工作线程退出 Windows 11 EcoQoS 并提升为 ABOVE_NORMAL 优先级（任务结束自动恢复）；4) 优化 Gitee 更新源优先走实时接口，发布新版本秒级可见。

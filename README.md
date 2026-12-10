# SceneGIF 热更新通道

- 最新版本：`v1.0.35` (build `2026121014`)
- 发布时间：2026-12-10 14:46
- 补丁大小：364 KB
- 更新说明：彻底修复 Windows 端 OCR 中后段暴慢问题：改为包裹 OrtInferSession._init_sess_opts 与 InferenceSession 防止 enable_cpu_mem_arena 被覆盖回 False，并在日志打印真实生效的 providers 与线程参数；Windows Lite 安装包内置 onnxruntime-directml，自动启用 N 卡/A 卡/Intel 核显 GPU 加速

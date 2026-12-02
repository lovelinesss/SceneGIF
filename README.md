# SceneGIF 热更新通道

- 最新版本：`v1.0.16` (build `2026120201`)
- 发布时间：2026-12-02 17:58
- 补丁大小：271 KB
- 更新说明：修复 Windows 端在 60%（逐帧捉字幕/捕捉热词）附近卡死的根因：1) 关闭动态尺寸 PP-OCRv5 的 CPU 内存池膨胀（enable_cpu_mem_arena=False，保留 allow_spinning=0 防止后台自旋锁卡顿），避免跑到中后段内存爆表触发虚拟内存卡死；2) 加固 OpenCV 变帧率（VFR）视频安全抽帧与单镜上限并及时释放内存；3) 新增无字幕视频智能稀疏抽检，大幅提速且避免空跑；4) 增加每 5 镜进度落盘日志（data/logs/scenegif_runtime.log）。

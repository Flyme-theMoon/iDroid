# AHB 第二阶段

从[第二组](../benchmarks/README.md)开始，保持 System、60 Hz、Automatic、Linear、AFBC Allow 和 GPU memory counters 开启。固定分辨率、窗口、网页和预热，先复测第二组，再只开启 AHB 并完整重启 macOS。

检查 AHB 探针、共享池协商和 padlab-coherence 三项日志。连续拖窗、滚动系统设置、滚动同一 Edge 页面、静置各 20 秒，另测截图与重叠窗口。记录操作起止，至少保留两次完整分钟快照。若有花屏，改 AFBC Default 后两组都重测。

每轮填写 APK 哈希、源码 SHA、驱动、实际池路径、每次 present 的 reach 和 Copied 比较量、同步耗时、延迟口径、超时、画面异常与回退结果。无可靠实际呈现数据时标记缺测。

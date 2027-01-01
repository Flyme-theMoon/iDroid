# 2370 实验基线

[原始实验记录与完整表格](../padlab-experiment-settings.md) · [设备](../device.md)

2026-12-31 测试包 SHA-256 为 `d6533ca51296362ba381f52d5bcdccf5a8391ee00da65b8a96326ef4cdbd8098`。

| 组别 | AHB | 内存计数 | Flush / present | 窗口中位延迟的 P95 |
|---|---|---|---|---|
| 1 | 开 | 关 | 29.20 KB | 9.0 ms |
| 2 | 关 | 开 | 43.11 MB | 26.9 ms |

两组操作、预热及计数设置有差异，不能据此推断实际 FPS 增幅。原始日志和本机 analyze.py 未入库。2370 的 counts 与 degradation counts 需按时间合并，缺项不能填零。

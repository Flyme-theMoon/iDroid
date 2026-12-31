# Xiaomi Pad 7S Pro · 清单 B 排查产物

2026-12-25 · [清单 A 报告](../2026-12-25-xiaomi-pad-7s-pro-gpu-checklist-a.md) · [清单 B 报告](../2026-12-25-xiaomi-pad-7s-pro-gpu-checklist-b.md)

原始日志可能包含设备信息、应用路径和运行时标识。日志、构建产物和压缩包仅保留在本机，此目录的 Git 忽略规则只放行源码、说明和规则文件。

## 证据和结果

| 用途 | 文件 |
| --- | --- |
| B1 原始崩溃与独立复现 | [原始栈](pan-stack.txt) · [复现栈](pan-repro-stack.txt) · [PanVK 启动输出](panvk.txt) · [崩溃摘要](host-crashes.txt) |
| B2 macOS 样本 | [GPU Host 日志](mac-gpu-host.log) · [能力检查](mac-gpu-probe.log) · [驱动选择](mac-gpu-driver) |
| iPad 对照样本 | [GPU Host 日志](pad-gpu-host.log) · [能力检查](pad-gpu-probe.log) · [驱动选择](pad-gpu-driver) |
| 系统 Vulkan | [vkjson](vk.json) · [系统驱动探测](system.txt) · [复测](verify.txt) |
| 映射、Host 导入、Shared heap 对照 | [首次结果](check.txt) · [复测结果](check-repeat.txt) |

## 工具

[源码压缩包](checklist-b-tools.zip)包含 [Rust 探针](check.rs)、[编译脚本](build.sh)、[设备运行脚本](run.sh)、[独立 GPU Host 探测](probe.sh)和[日志分析脚本](summary.py)。解压到仓库根目录即可保留 Doc/b-check 路径。另保留本次生成的 Android arm64 可执行文件 `check` 及编译中间文件 `*.rcgu.o`。

在仓库根目录运行下列命令可离线复核原始日志。

```bash
python3 Doc/b-check/summary.py Doc/b-check/mac-gpu-host.log
```

如有同次采集的 reims-vgpu 时间线，可追加 `--trace 路径`，需要 JSON 报告时追加 `--json`。脚本逐行读取两份文件，仍会保留统计样本用于时间对齐和区间计算，内存占用会随有效样本数增长。

设备复现步骤见清单 B 报告。PanVK 探测在该系统版本上会触发独立 GPU Host 进程崩溃，查阅已有复现栈无需再次执行。

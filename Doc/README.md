# PadLab 维护指南

小米平板 7S Pro 上的 macOS 实验从 `padlab` 开始。[设备与版本](device.md) · [下一轮任务](roadmap.md) · [版本记录](changelog.md)

| 我要做什么 | 入口 |
|---|---|
| 构建 APK、重置 R1、核对开关 | [实验设置与构建](padlab-experiment-settings.md) |
| 比较共享池性能 | [2370 基线](benchmarks/README.md) · [第三组实验](experiments/README.md) |
| 检查显示页恢复 | [WindowServer 验收](padlab-windowserver-experiment.md) |
| 跟进官方更新 | [同步流程与记录](upstream-sync.md) · [补丁清单](patch-registry.md) |
| 查旧实验与工具 | [历史分支索引](archive/README.md) |

## 分支约定

- `origin` 指向 Flyme-theMoon/iDroid，`upstream` 指向 tiann/iDroid。`main` 只快进到官方提交。`padlab` 保存设备定制，实验功能通过开关隔离。
- 从最新的 `padlab` 创建临时分支。功能用 `feat/*`，修复用 `fix/*`，实验用 `exp/*`，上游合并用 `sync/*`，成组文档用 `docs/*`。PR 目标选本仓库的 `padlab`。
- 提交使用 `git commit -s`。合入前记录测试范围和未验证项。保留同步合并历史，避免重写已公开的提交。确认已合入且资料已保存后再清理临时分支。
- 实验标签用 `padlab-vX.Y.Z-exp.N`，真机验收通过的稳定版本用 `padlab-vX.Y.Z`。标签固定源码，另存 APK 哈希和测试参数。不要移动旧标签。

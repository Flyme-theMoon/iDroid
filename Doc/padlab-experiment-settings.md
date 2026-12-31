# PadLab · macOS 实验开关

在 PadLab 选中 macOS，打开 **Settings → Display and graphics → Experimental features**。也可以在设置里搜索“实验性功能”。本栏保留英文选项名，说明和提示使用简体中文。点击选择项右边的 ⓘ 即可查看测试目的和风险。

**修改后正常重启 macOS 即可生效**，无需重启平板。建议固定驱动、分辨率和刷新率，一轮只改一项。不要在启动期间切换。

如果有旧的 `files/mac/gpu-host.args`，初始状态会显示 **Use saved GPU arguments**。关闭它即可展开界面里的 GPU 选项，原文件不会被改写。重新打开后，GPU 参数完全由原文件控制。WindowServer 的设置独立生效。

| 控件 | 对照方法 |
| --- | --- |
| Window edge synchronization | 02b-03。系统 Mali 驱动下切换 Edge、系统设置和弹窗，比较黑边次数和残留时间。额外等待可能降低帧率。 |
| Full render area | 02b-02。单独打开后比较黑带，仍保留每次绘制的裁剪范围。 |
| WindowServer display surfaces | 05A。先以 Original setting 连续拖窗，再改为 Linear 重启后重复，使用相同大小的窗口和路径。Compressed 用于显式请求压缩，实际存储格式仍由底层决定。 |
| Smaller transfer ranges | 07C。对比连续滚动是否流畅，检查旧画面和闪烁。 |
| GPU stability profile | [01 / 02 四组配置](2026-12-25-xiaomi-pad-7s-pro-gpu-ab-tests.md#四组配置)。Automatic 沿用驱动默认值。D 与 C 对比内存同步，D 与 B 对比命令录制。A、B 可能触发冻结，先保存工作。 |
| GPU memory counters | 06。按内存来源统计缓存维护量。建议单独测试，记录每帧字节数。 |
| Detailed rendering log | 02b。排查时短时开启，复现后导出日志。高频记录会影响性能，测帧率时关闭。 |

**Reset to R1** 确认后选中 D 组，保留 03 保护，关闭五个实验开关，并将 WindowServer 切回 Original setting。旧参数文件会保留，只有手动打开 Use saved GPU arguments 才会再次加载。重置只影响本栏。如需对照 1697 的 R1 记录，请另行核对系统 Mali 驱动、3200 × 2136 和 60 Hz。重启一次 macOS 后，WindowServer 会恢复实验前的偏好，包括此前未设置的情况。之前已用 05A 独立分支写入的值会被视为本次的原值。先恢复并完成一次启动，再换回不带这些控件的旧包。

## 构建与检查

沿用已配置的 PadLab 构建环境和本地验证过的基准 APK。首次安装这一分支需要重新打包，之后在同一包内切换即可。

```sh
scripts/gpu-sources.sh reims-vgpu metal2vulkan
scripts/build-gpu.sh lib host
python3 scripts/build-padlab.py --gpu-host build/gpu/host
```

打包脚本检查 GPU 库中的实验参数。缺少匹配 GPU 库时，只显示 WindowServer 三档选择和上次准备结果。打包时始终编译并校验 Android fwprep。

03 保护沿用平板分支原行为，未新增独立开关，也未重新引入已经撤回的 R3 填充复用实验。原有分辨率、刷新率和性能浮窗仍在同一设置页。

## 统合版验证

[05A 启动结果和回退](padlab-windowserver-experiment.md)与 GPU 参数独立。旧综合版写在 plist 内的回退记录会先恢复，再应用当前模式。12 月 29 日独立版的开关与记录也可以沿用。切换模式、恢复 R1 后都要完整重启 macOS。安全启动临时恢复原值，不清除下一次正常启动的选择。

[离线分析工具](b-check/README.md)逐行处理 GPU Host 日志和 trace，不需要打开实时监听。

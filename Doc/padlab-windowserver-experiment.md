# PadLab：WindowServer 线性显示页实验

基于综合实验设置版，吸收 12 月 29 日独立版的恢复和诊断机制。参考 [iDroid #4850](https://github.com/tiann/iDroid/pull/4850)，仅在 PadLab 的 macOS 启动时生效。

## 使用与撤销

1. 打开 **设置 → 显示与图形 → Experimental features → WindowServer display surfaces**。默认 Original setting 保留原值。Linear 请求线性显示页，Compressed 显式请求压缩显示页。偏好只影响客体请求，实际存储布局由底层决定。
2. 保存文档后完整停止并启动 macOS，查看选项下方的准备结果。只重开 Android 页面不会生效。若上报 already-linear 或 already-compressed，本次请求与原值相同。
3. 换回旧包前选择 Original setting 并完整启动一次，确认 original 或 restored。恢复可区分原文件不存在、键缺失和显式布尔值。两档覆盖之间切换也先恢复原值。
4. 参照[综合版构建步骤](padlab-experiment-settings.md)打包。单变量对照使用同一个 APK、同一 GPU 库和同一组 GPU 设置。

## A → B → A 验收

同一设备、同一 APK、同一 macOS 安装、同一显示/驱动/诊断设置。建议保留 3200×2136、60 Hz，热状态一致，预热后重复同一窗口和相同时长的连续拖动。每轮均完整重启客体并确认日志结果。

| 轮次 | 开关 | 应看到的配置结果 |
|---|---|---|
| A1 | Original setting | `original`：未发现本实验所有权，不改基线 |
| B | Linear | `linear`：线性偏好读回通过；`already-linear` 表示原本已为 false，无开关差异 |
| A2 | Original setting | `restored`：回退到原策略；保持原设置再重启应为 `original` |

记录同场景拖窗期间独立整屏清除/等待次数、有效实际呈现 FPS 和帧间隔 P95，另记悬浮层 Deliv FPS；静止桌面/其他内容不混算。若看不到合法 present 采样，写明缺测。回归毛玻璃、窗口遮挡与菜单栏黑块、GPU device loss、内存和长时稳定性；不要仅凭“已写入”或帧率上升结案。日志包包含 `fwprep-padlab-ws.result`（协议结果）与 `fwprep-padlab-ws.log`（错误）；协议 token 只说明偏好准备，不说明 WindowServer 确实走了该路径。

## 异常与边界

- `external`：发现本实验写入后有人改过这个键；保留外部设置，不把这轮当作成功的 A2。损坏或类型不符的 plist、不可用的 helper、损坏的所有权记录会报告配置准备失败；保留原文件，独立失败不阻塞常规的 `fwprep job`。
- 所有权记录位于客体根内 `private/var/idroid/padlab-ws-v1.json`；原始键状态在改动之前落盘。恢复只处理这个键，保留后来加入的其余偏好、原 plist 格式、权限及已有 guest 元数据。文件原不存在且无其他键时才移除。外部写入恰好相同布尔值时无法区分作者。同一客体目录的 helper 串行执行；Android 会绑定 helper 的父进程并在超时后终止并等待它退出。不要在客体运行时手动执行这个命令。
- 已存在的 Apple 压缩请求归一化、GPU Host 和 staging 逻辑都未修改；本实验仅测试 WindowServer 是否会因此减少多余的工作。
- 宿主测试：`(cd tools/fwprep && CGO_ENABLED=1 ./with-apfs.sh test -run '^TestPadLabWS' -count=1)`；打包校验测试：`python3 -B -m unittest discover -s scripts/tests -p test_padlab_fwprep.py -v`。需要 Go 1.26 与本项目原有编译依赖。上述测试不代替 Android、实际数据和真机渲染验收。

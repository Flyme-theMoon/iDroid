# PadLab：WindowServer 线性显示页实验

基线：`dev/xiaomi-pad-7s-pro@196dc34a`。参考 [iDroid #4850](https://github.com/tiann/iDroid/pull/4850) 的 guest 偏好，不移植上游自动补默认值的策略。只适用于 macOS；不改 Mali/AFBC、renderArea、staging、分辨率或显示刷新率。上游 O3 的拖窗成绩不是本分支 O1 实测。

## 使用与撤销

1. 进入 **PadLab → 设置 → 显示 → 窗口合成：线性显示页（实验）**。开关默认为关。先保存客体中打开的文档；拨动开关只记录下次启动的策略，不会自动重启。
2. 完整停止并重新启动 **macOS 客体**。重开 Android Activity、重新连接尚在运行的客体或重启 GPU Host 均不足。无需重启 Android、Root、解 BL 或重装 macOS。
3. 普通启动开启时，请求将 `/Library/Preferences/com.apple.WindowServer.plist` 的布尔键 `CAEnableIOSurfaceCompression` 置为 `false`。这是让 WindowServer 按 iDroid 已提供的线性布局请求显示页，不是全局禁用宿主 Vulkan 压缩。
4. 要还原，关闭开关并**再次完整启动客体**。恢复后的原始状态可以是原值 true、原值 false 或没有该键。**先完成这一步再降级 APK**；卸载应用或清空数据不是回退实验的方式。
5. 安全启动尝试恢复原始策略；下次普通启动会按界面选择操作。设置页报告的是上次启动前的配置准备与读回，不能代替实际的合成/呈现测量。

## 构建

将此补丁应用于确认的基线，在原先能构建 PadLab 的环境运行（使用完整 Git 历史，脚本按提交数生成 Android versionCode；浅克隆可能生成低于已安装包的版本号），例如：

```sh
python3 scripts/build-padlab.py --base /path/to/verified-baseline.apk \
  --gpu-host /path/to/the-same-1697-gpu-build/host
```

**对于已有的 PadLab 1697/R1，不要省略 `--gpu-host`。** 沿用与当前安装完全相同的优化产物，逐项核对打包后的 `libgpuhost.so`、`libreims_vgpu.so`、`libreims_vgpu_compile.so` 与原包的 SHA-256；否则会退回固定基线里更早的 GPU 组件，无法作归因。若无法还原 1697 的确切产物，以同一新包的 OFF 重新建立 A1，勿与历史 R1 混算。脚本现在自动运行 `scripts/build-fwprep.sh android`，将本次 checkout 的 `build/android/fwprep` 打入 `lib/arm64-v8a/libfwprep.so`，签名后核对 ZIP 中唯一条目的 SHA-256 并打印。缺少匹配的 helper 不能静默退到旧版。包名、基础 APK SHA 白名单及其他 GPU 替换策略未变。需要原有签名材料才可覆盖升级；在原构建机上执行，勿分享私钥或密码。

## A → B → A 验收

同一设备、同一 APK、同一 macOS 安装、同一显示/驱动/诊断设置。建议保留 3200×2136、60 Hz，热状态一致，预热后重复同一窗口和相同时长的连续拖动。每轮均完整重启客体并确认日志结果。

| 轮次 | 开关 | 应看到的配置结果 |
|---|---|---|
| A1 | 关闭 | `original`：未发现本实验所有权，不改基线 |
| B | 开启 | `linear`：线性偏好读回通过；`already-linear` 表示原本已为 false，无开关差异 |
| A2 | 关闭 | `restored`：回退到原策略；再关着重启应为 `original` |

记录同场景拖窗期间独立整屏清除/等待次数、有效实际呈现 FPS 和帧间隔 P95，另记悬浮层 Deliv FPS；静止桌面/其他内容不混算。若看不到合法 present 采样，写明缺测。回归毛玻璃、窗口遮挡与菜单栏黑块、GPU device loss、内存和长时稳定性；不要仅凭“已写入”或帧率上升结案。日志包包含 `fwprep-padlab-ws.result`（协议结果）与 `fwprep-padlab-ws.log`（错误）；协议 token 只说明偏好准备，不说明 WindowServer 确实走了该路径。

## 异常与边界

- `external`：发现本实验写入后有人改过这个键；保留外部设置，不把这轮当作成功的 A2。损坏或类型不符的 plist、不可用的 helper、损坏的所有权记录会报告配置准备失败；保留原文件，独立失败不阻塞常规的 `fwprep job`。
- 所有权记录位于客体根内 `private/var/idroid/padlab-ws-v1.json`；原始键状态在改动之前落盘。恢复只处理这个键，保留后来加入的其余偏好、原 plist 格式、权限及已有 guest 元数据。文件原不存在且无其他键时才移除。外部写入恰好相同布尔值时无法区分作者。同一客体目录的 helper 串行执行；Android 会绑定 helper 的父进程并在超时后终止并等待它退出。不要在客体运行时手动执行这个命令。
- 已存在的 Apple 压缩请求归一化、GPU Host 和 staging 逻辑都未修改；本实验仅测试 WindowServer 是否会因此减少多余的工作。
- 宿主测试：`(cd tools/fwprep && CGO_ENABLED=1 ./with-apfs.sh test -run '^TestPadLabWS' -count=1)`；打包校验测试：`python3 -B -m unittest discover -s scripts/tests -p test_padlab_fwprep.py -v`。需要 Go 1.26 与本项目原有编译依赖。上述测试不代替 Android、实际数据和真机渲染验收。

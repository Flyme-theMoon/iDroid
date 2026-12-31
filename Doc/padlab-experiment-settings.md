# PadLab · macOS 实验开关

在 PadLab 选中 macOS，打开 **Settings → Display and graphics → Experimental features**。也可以在设置里搜索“实验性功能”。本栏保留英文选项名，说明和提示使用简体中文。选择项在菜单内显示说明，各开关下方显示测试目的。

**修改后正常重启 macOS 即可生效**，无需重启平板。建议固定驱动、分辨率和刷新率，一轮只改一项。不要在启动期间切换。

如果有旧的 `files/mac/gpu-host.args`，初始状态会显示 **Use saved GPU arguments**。关闭它即可展开界面里的 GPU 选项，原文件不会被改写。重新打开后，GPU 参数完全由原文件控制。WindowServer 的设置独立生效。

| 控件 | 对照方法 |
| --- | --- |
| Window edge synchronization | 02b-03。系统 Mali 驱动下切换 Edge、系统设置和弹窗，比较黑边次数和残留时间。额外等待可能降低帧率。 |
| Full render area | 02b-02。单独打开后比较黑带，仍保留每次绘制的裁剪范围。 |
| WindowServer display surfaces | 05A。先以 Original setting 连续拖窗，再改为 Linear 重启后重复，使用相同大小的窗口和路径。Compressed 用于显式请求压缩，实际存储格式仍由底层决定。 |
| Smaller transfer ranges | 07C。对比连续滚动是否流畅，检查旧画面和闪烁。 |
| GPU stability profile | 01 / 02 四组配置。Automatic 沿用驱动默认值。D 与 C 对比内存同步，D 与 B 对比命令录制。A、B 可能触发冻结，先保存工作。 |
| AFBC color compression | 临时实验。测试 Mali r49p1 在新版上游重新启用 AFBC 压缩的表现。Default 沿用上游按驱动设置的规避措施。Private 只对私有单格式、非 storage 的池内候选图放行。Allow 跳过 OptimalColorAfbc 规避，是否使用压缩由驱动决定。若出现 16×16 黑色小方块，切回 Default 重启即可。 |
| AHB zero-copy shared pool | 默认关闭。开启后传入 `M2V_SHARED_AHB_POOL=1`，优先使用原生 DMA-BUF。仅原生路径不可用时探测 AHB。固定 System、Automatic、Linear、AFBC Default，对比拖窗、快速滚动、Edge、截图。若闪烁或卡顿，关闭并重启 macOS。查看 GPU 日志的 `AHB pool` 探测结果和 `pool: shared dma-buf` 实际协商结果。`--no-pool` 仍可禁用共享池。 |
| GPU memory counters | 06。按新版运行时的 reach、retire、event、staging 记录 Flush 字节数、Invalidate 总量与耗时。查看 GPU 日志的 padlab-coherence 行。不能把它与 1704 的按来源拆分逐项对比。 |
| Detailed rendering log | 02b。排查时短时开启，复现后导出日志。高频记录会影响性能，测帧率时关闭。 |

**Reset to R1** 确认后选中 D 组，关闭所有实验开关，并将 WindowServer 切回 Original setting。旧参数文件会保留，只有手动打开 Use saved GPU arguments 才会再次加载。重置只影响本栏。如需对照 1697 的 R1 记录，请另行核对系统 Mali 驱动、3200 × 2136 和 60 Hz。重启一次 macOS 后，WindowServer 会恢复实验前的偏好，包括此前未设置的情况。之前已用 05A 独立分支写入的值会被视为本次的原值。先恢复并完成一次启动，再换回不带这些控件的旧包。

## 2026-12-31 · PadLab 2370 的 AHB 共享池实验

**进度：已验证系统驱动可以启用共享池，也能在关闭开关后恢复原路径。第三组待测，AHB 继续默认关闭。** 前两组中，开启 AHB 的样本显著减少了 Shared 内存刷新和 Copied 扫描，持续高延迟的窗口也更少。两组操作和管线缓存状态有差异，现有数据无法确定 AHB 单独带来的帧率提升。

### 设备、版本与实现

- 小米平板 7S Pro，玄戒 O1，Immortalis-G925，Android 17，macOS 客体。工作区 `iDroid-padlab`，分支 `feature/padlab-upstream`，外层基线 `c3754675`，含本地改动。
- 测试包 `build/padlab/ahb/PadLab-2370-c3754675-AHB.apk` 已覆盖安装，设备端 SHA-256 为 `d6533ca51296362ba381f52d5bcdccf5a8391ee00da65b8a96326ef4cdbd8098`。旧包同为 2370，需用哈希区分。覆盖前后应用 UID 和 macOS 根目录 inode 一致。
- [方案 A 补丁](../gpu/patches/metal2vulkan/PadLab-opt-in-to-AHB-shared-pool-fallback.patch) 对应 `metal2vulkan` 内部提交 `87a97630`。Android arm64 构建、签名和应用参数测试通过。运行时主机测试 508 项通过，2 个辅助用例默认跳过。
- 此前的独立探针显示，系统 Mali r49p1 对原始 DMA-BUF 只提供导入能力，AHB 则可导出。历史 PanVK 样本已能直接启用池，也曾在 AFBC Allow 下出现 Edge 渲染异常，原因未确认。以下两组均使用系统驱动。
- 新路径优先保留原生 DMA-BUF 导出。显式开启 AHB 且原生路径不可用时，检查扩展、可导出性、非专用分配、可映射的一致内存类型、唯一的数据 FD、映射首尾及 CPU/GPU 双向一致性。启动时能力不足或一致性校验不通过，沿用 Region + Copied。不可恢复的 GPU 同步错误仍会报错。运行中导出失败只释放失败的分配，不会热切换已发布的池地址。

### 三组设置和判定

两组实际设置均为 **System / 60 Hz / Automatic / Linear / AFBC Allow**，未使用手动参数，其他实验开关关闭。此处沿用 Allow 做对照。上表中的 Default 用于单独排查画面问题。刷新率设置为 60 Hz 时，日志仍可报告宿主屏幕在 60 和 120 Hz 间切换。

| 组别 | AHB zero-copy shared pool | GPU memory counters | 日志和状态 |
| --- | --- | --- | --- |
| 1 | 开 | 关 | 已测。`AHB pool probe passed (memory type 1)`，`pool: shared dma-buf, addressed`。2048 MiB 是地址范围，实际映射量未记录。 |
| 2 | 关 | 开 | 已测。`pool: none (shared buffers in region)`，有 `padlab-coherence` 分项。 |
| 3 | 开 | 开 | 待测。需同时看到 AHB 探针通过、共享池协商成功和分项计数。 |

### 同时长对照

每组取启动后前两次按分钟输出的完整计数快照，第一组截至平板时间 21:33:47，第二组截至 21:44:43。字节量用十进制单位，按 `rt-presents` 折算每次提交的开销。

| 指标 | 第 1 组 · AHB 开 | 第 2 组 · AHB 关 |
| --- | ---: | ---: |
| 累计 presents | 2,238 | 1,731 |
| 可写 Copied 比较量 / CPU 同步耗时 | 未见非零计数 | 69.66 GB / 7.49 s |
| 走 Copied 的导入次数 / 存活内存峰值 | 29 / 95.06 MiB | 510 / 369.44 MiB |
| Shared Flush 总范围 / 总耗时 | 65.36 MB / 2.17 ms | 74.63 GB / 1,217.46 ms |
| 每次 present 的 Flush 范围 / 耗时 | 29.20 KB / 0.00097 ms | 43.11 MB / 0.703 ms |
| 宿主发往 App 的帧数 / 已报告时长 | 2,233 / 112.76 s | 1,731 / 92.69 s |
| Swap 到画面的窗口中位数分布 P50 / P95 | 4.1 / 9.0 ms | 3.7 / 26.9 ms |
| 中位数超过 16.67 ms 的窗口 | 0 / 103 | 19 / 65 |
| 等待绘制超时 / 无确认绘制的窗口 | 23 / 0 | 146 / 2 |
| 最长一次确认绘制延迟 | 60.3 ms | 71.8 ms |
| 管线创建跨线程累计耗时 | 39.82 s | 0.91 s |

两组典型延迟接近，差别主要出现在较慢的窗口。P95 按每个统计窗口的中位数计算，无法还原逐帧 P95。超时不计入确认绘制延迟，App 收帧速度也不能代表屏幕实际显示帧率。第二组启动时已有缓存预热记录，两组均无应用操作标记。

### 第 2 组的同步开销

`GPU memory counters` 开启后通过 `REIMS_VGPU_COHERENCE_BREAKDOWN=1` 输出 `padlab-coherence`。两次快照的四项之和都与常规 Flush 总量一致。下表为第二次快照的累计量。

| 阶段 | Flush 范围 | 占比 |
| --- | ---: | ---: |
| reach，提交前刷新命令可能访问的 Shared 资源 | 73.313 GB | 98.24% |
| retire，命令完成 | 1.162 GB | 1.56% |
| event，共享事件 | 102.28 MB | 0.14% |
| staging，临时传输 | 52.16 MB | 0.07% |

- 第二组 Flush 共 8,639 次。Invalidate 共 98 次、1.264 GB、14.76 ms。Reach 占比描述刷新范围，不能推算其独占耗时。
- Copied 实际写入 464.47 MB、写回 1.55 MB。69.66 GB 是累计比较范围。第一分钟每次 present 平均扫描 14.07 MB，第二分钟增至 129.33 MB。第二分钟 Copied 同步和 Flush 分别折算为 13.39 ms 和 2.09 ms，跨线程时间可能重叠。
- 第 277–336 行连续 16 个窗口共 16.54 秒，窗口中位数为 19.8–29.3 ms。随后第 339–343 行两个窗口各超时 20 次，宿主仍在发帧，不能据此判定屏幕冻结。

### 延长观察与下一轮

第一组前四分钟有 3,182 次 presents，Flush 66.52 MB。第 321–441 行连续 58.76 秒平均发送 9.48 FPS，无法判断当时是否在持续操作。慢帧 550 次，其中 453 次归到客体提交间隔、63 次归到队列、34 次归到等待写入方。分类依据是耗时增幅最大的阶段，尚不能定位具体应用。

后续第一组也出现集中超时。现有两份原始日志均未发现 GPU 设备丢失，画面正确性、CPU 回读开销及长时间稳定性仍待验证。暂不默认启用 AHB。

1. 第三组从第二组开始，保留 GPU memory counters，只打开 AHB 并重启 macOS。固定分辨率、窗口大小、网页及预热时间。若需要严格对照，按同一流程再补测第二组。
2. 依次连续拖窗、滚动系统设置、滚动同一 Edge 页面、静置各 20 秒，再测试截图和重叠窗口。记录操作起止时间、闪烁、黑块、残影和卡顿。保留至少两个完整分钟快照。
3. 比较每次 present 的 reach、Copied 扫描和同步耗时、延迟分布及超时。若出现花屏，先回到 AFBC Default，重新测 AHB 关和开。需回退时关闭 AHB 并重启 macOS，保留其他参数。

本机记录目录为 `build/padlab/ahb/logs-20261231-213024/`，由 Git 忽略。两组对照见 `comparison-214443.md`，第一组四分钟记录见 `performance-213547.md`。原始日志为 `gpu-host-01.log` 和 `gpu-host-02.log`。本版常规计数和降级计数分两行输出，使用该目录的 `analyze.py` 按时间合并 `counts:` 和 `degradation counts:`。仅解析后者会漏掉 presents 和 Flush 等指标，缺项不可直接填零。

## 新版与 1704 的差异

启动选项继续使用 mac_experiments 和 panel 两个偏好文件。D 组指定复制堆注册及禁用二级命令缓冲。旧版 03 的两份描述符补丁未直接叠加在新版运行时上。Reset to R1 恢复的是设置组合，新旧版本要分别测量基线。T4 和 T6 在 1704 曾出现设备丢失，建议先保持关闭。

新版继续使用 dev.moon.padlab 和原签名。启动时按原路径 files/mac/root/sbin/launchd 识别已有系统，不做完整目录复制。新版运行时仍会原地更新客体辅助程序、缓存和部分系统偏好。已验证 2370 同版本覆盖安装后可启动 macOS，尚未验证从 1704 直接升级的完整流程。首次运行若出现重新下载或初始化提示，应退出核查。不要卸载旧应用或清除数据。

## 本地构建

在 WSL 使用 JDK 21、SDK 37.2、NDK r30 及项目的 GPU 构建环境。将正式版 v0.14.1 APK 放在 build/padlab/base.apk，脚本核对其固定 SHA-256 后使用其客体资源与 Vulkan 驱动。Android 端、JNI、内核、固件工具、GPU Host、GPU 运行库和编译助手从本分支构建。没有 macOS SDK 的 Linux 构建不包含该正式版之后的客体二进制变更。

```sh
export ANDROID_NDK="$ANDROID_HOME/ndk/30.0.16248370"
export ANDROID_NDK_HOME="$ANDROID_NDK"
export PADLAB_PREVIOUS_APK="$HOME/src/iDroid/build/padlab/integrated/padlab.apk"
scripts/build.sh
scripts/gpu-sources.sh reims-vgpu metal2vulkan
scripts/build-gpu.sh lib host
python3 scripts/build-padlab.py
```

默认用项目 Gradle wrapper。可通过 PADLAB_GRADLE 指定已校验的 Gradle 9.9.4 可执行文件。签名读取现有本地 PadLab 签名目录，构建不会生成签名或访问设备。保留可调试模式供 run-as 采集。构建脚本检查签名、版本、包名、实验参数和打包后的原生库。产物仅限个人本地使用。

## 统合版验证

[05A 启动结果和回退](padlab-windowserver-experiment.md)与 GPU 参数独立。旧综合版写在 plist 内的回退记录会先恢复，再应用当前模式。12 月 29 日独立版的开关与记录也可以沿用。切换模式、恢复 R1 后都要完整重启 macOS。安全启动临时恢复原值，不清除下一次正常启动的选择。

[离线分析工具](b-check/summary.py)逐行处理 GPU Host 日志和 trace，不需要打开实时监听。

# Xiaomi Pad 7S Pro GPU 清单 B 实机排查

2026-12-25 · XRing O1 · Mali-G925-Immortalis · Android 17 · OS4.0.6.0.XOTCNXM\
APK `0.12.0-194-g873056e7`，分支 `dev/xiaomi-pad-7s-pro` 的 `51020ec7` 与该提交的 GPU 代码一致。按 [sources.lock](../gpu/sources.lock) 加补丁后的本地 reims-vgpu 为 `f732936`，metal2vulkan 为 `05f587d`。下文 Rust 路径相对各仓库的 crates 目录。[清单 B 产物索引](b-check/README.md)列出原始日志、探针、测试输出和复现方法。原始日志与生成的二进制仅保存在本机。

**建议继续使用系统驱动。** PanVK 在 Android 加载器注册厂商缓存回调时崩溃。系统 Vulkan 缺少 host pointer 导入，IOSurface 还有更早的文件映射问题。两项 ARM 规避都在生效。先降低桌面像素量并测量分段开销，保留两项图形正确性保护。

## B1 · PanVK 启动崩溃

原始 Android 崩溃缓冲的 11:00:25 记录对应 `--mode 1488x2266`，与 [清单 A](2026-12-25-xiaomi-pad-7s-pro-gpu-checklist-a.md) 的 11:55 系统驱动提交崩溃、11:57 macOS 设备丢失分开处理。15:31:20 在同一 APK 的应用 UID 下，使用独立目录和抽象 socket，去掉显示、客体和固件，仅启动 PanVK gpu-host，复现同一故障地址和栈顶五帧。系统驱动对照正常进入 listening。

| 环节 | 实测依据 |
| --- | --- |
| PanVK 枚举成功 | `PanVK-G925-Immortalis MC16`、Vulkan 1.4，唯一候选。已有 [driverID 校验](../gpu/host/vulkan_shim.c#L152) 通过，shim 的 `0x17a40` 对应调用 real_create_device |
| 创建设备过程中 | Android 系统 libvulkan 的 memfd 副本 `0x1e340 → 0x2a0cc → 0x3c94c`。本机 loader 的最后一段先用 android_load_sphal_library 装入固定的 `/system/vendor/lib64/egl/libGLES_mali.so`，再用 dlsym 取 `vulkanSetBlobCacheFuncsANDROID` 并调用。已对照设备 ELF 的调用点和字符串 |
| 首次故障 | `libGLES_mali.so+0x108f988`，`vulkanSetBlobCacheFuncsANDROID+24`，BuildId `eee0421da150b98d`，SIGSEGV / SEGV_MAPERR，写 `0x10000000800`。尚未从 vkCreateDevice 返回，未开始渲染 |

可以确认 Android loader 在 PanVK 路径进入了 ARM 的私有缓存回调。跨驱动对象不兼容是首要解释，缺少厂商内部符号，无法给出具体失效成员。扩展过滤、调小工作组、延长 present 等待、修改着色器都没有针对这个调用点。不要用该崩溃推断 G925 的 PanVK 着色器或 kbase 一律不可用。

**优先做有条件的回退。** [Gpu.java](../app/src/dev/idroid/panel/Gpu.java#L232) 已用独立进程尝试多个驱动，原 pad 日志也显示之后有 host 进入 listening。建议在现有机制上，对明确识别的创建期崩溃记录 APK、系统构建、驱动版本和尝试模式，跳过本次启动后续同类 PanVK 尝试，显示原因并尝试系统驱动，允许升级后或手动重试。普通超时与能力不足分开记。若要避免首次崩溃，需确认本机 loader 与厂商回调组合，再限制此组合。不要按 GPU 型号或 Android 大版本全禁。长期修复应验证自定义驱动是否能使用匹配的 Blob Cache 注册流程，再做桌面稳定性测试。本机系统 Vulkan 可用，暂不优先重做加载器。

## B2 · 三条不同的内存路径

### 1. 95 次 buffer / heap 导入

原 macOS 日志第 329 行记录 `rt-imports 95 = region 92 + managed-unified 3`，其中 `refused 95`、`copied 95`。这是 95 个导入请求的最终去向。pad 的另一份日志中也有 213/213 回退，两个负载不能直接比较性能。

- `metal2vulkan-runtime/src/import.rs:162–191,1367–1438,1520–1536` 先看是否启用 VK_EXT_external_memory_host 且相应 buffer usage 可 IMPORTABLE。本机应用 UID 枚举该扩展为 false。用实际 runtime 对 1 MiB 对齐长度的可写共享 memfd 调用，得到 `Err(Limit(NoImport { handle: HostMemory }))`。这个结果在指针对齐、类型查询、分配和映射之前就已确定。原日志未对 95 次逐一输出错误，能力门槛适用于该设备的所有此类直接导入。
- 如果将来扩展可用，再检查最小地址和长度对齐、offered 与 listed 的交集、可见及一致性掩码。Android aarch64 的 ARM 专有驱动在 Shared 一致性跟踪开启时已可选非 coherent 类型。只有走到这一步才会检查映射原址。`memory.rs:4881–4903` 的非原址回滚也返回 ImportType，因此新驱动要在选型和映射两处分别记日志。此次上述分支均未到达。
- `reims-vgpu-vulkan/src/rt_platform/buffer.rs:1930–2016,2138–2167,2374–2408,2761–2853` 有 dma-buf 备用路径。VK_EXT_external_memory_dma_buf 与 VK_EXT_image_drm_format_modifier 都存在，但 memfd 本身不是 dma-buf。登记文件后，用 reims 的 dma_buf_of_host 实测打开 /dev/udmabuf 返回 EACCES。并且该驱动的 Shared type 2 是 DEVICE_LOCAL | HOST_VISIBLE | HOST_CACHED，缺少 HOST_COHERENT，`import.rs:743–753` 的 dma_buf_type 另有 ImportCoherence 限制。不要通过放宽权限或删除检查来解决。
- 已核对 [非一致性导入](../gpu/patches/metal2vulkan/Allow-non-coherent-host-pointer-imports-on-aarch64-A.patch)、[线性 DRM 布局](../gpu/patches/metal2vulkan/Runtime-lay-textures-over-host-memory-in-place-via-D.patch)、[逃逸地址的访问声明](../gpu/patches/reims-vgpu/Declare-escaped-non-coherent-host-pointer-imports-to.patch)。前者依赖扩展，布局补丁依赖已有导入并排除颜色附件和 STORAGE 用途，访问声明只解决导入成功后的一致性。

### 2. 305 次形状原地创建失败和 243 次下载

[Host::start](../gpu/host/gpu-host.cpp#L431) 用 `MAP_SHARED | MAP_NORESERVE` 映射 idroid-surfaces，传入 `config.memory_map`，但零初始化后的 `config.memory_files` 仍为空。reims 的 `reims-vgpu/src/platform/rt.rs:338–354` 只登记带文件的范围。对应范围在 `reims-vgpu-vulkan/src/os/linux/vm.rs:1192–1224` 无法解析文件，`graphics/decode/surface_pages.rs:3368–3385` 将这种映射失败记为 NotMapped。最后 `surface_cache.rs:11795–11830` 把 NotMapped、NoBuffer 等合并为 no-import。Android 上 `pages_memory_kind()` 返回 None，不能把这一路当成 planned buffer 的 NoImport 预检。

**应用 UID 对照**用同一块 1 MiB memfd 测试实际 OsVm。未登记时首段返回 `Err((0, KernReturn(1)))`，即 INVALID_ADDRESS。登记 fd、offset 0 后返回 Ok，别名读取正确。该结果确认现有传参足以触发映射失败。原日志没有逐次打印 NotMapped，无法断言 305 次的内部错误全部相同。243 是带该历史拒因的下载次数，不能和 305、95 相加。

补齐 memory_files 只修复视图映射。本机仍可能为整个 surface 分配 Shared 副本，使比较和缓存维护上升。需要单独实验开关，验证重复映射、释放、图像正确性及流量，不能直接当成零拷贝优化。启动日志的 `surfaces: in place, cached` 只表示启用了表面共享协议。

### 3. 17.67 GB flush 的来源

系统实测 `driverID=9`、`driverVersion=0x0c401000`、`driverInfo=v1.r49p1-04eac0.5dab4809450bcc61e00bbf2e92574c71`。与 [精确排除的两条 03bet0](../gpu/patches/metal2vulkan/Runtime-scope-Mali-r49p1-AFBC-and-Shared-heap-workar.patch) 都不同，APK 的 M2V_DUMP_SPIRV 打印 `driver_bugs=2 ([OptimalColorAfbc, DeclaredSharedHeapCoherence])`。

[AFBC 规避](../gpu/patches/metal2vulkan/Runtime-disable-AFBC-on-2D-color-OPTIMAL-images-for-.patch) 针对符合条件的池或堆上单采样 OPTIMAL 2D 彩色图像，依格式和用途支持情况规避压缩。可能增加 GPU 带宽，无法从 Shared flush 推算其代价。[Shared heap 规避](../gpu/patches/metal2vulkan/Runtime-keep-declared-Shared-heap-coherence-on-Mali-.patch) 使普通 Shared heap 即使仅被 use_heap 声明也保留整块维护。直接导入且 vk_mapped 的块仍走声明优化。见 `command.rs:3389` 和 `coherence.rs:275–311`。

实机两轮独立微测结果相同。每次仅填写另一个 4 KiB Shared buffer，额外的 1 MiB 块没有被 shader 访问。单位为字节。

| 额外声明 | 提交前 flush | 完成时 flush | 总 flush | invalidate |
| --- | ---: | ---: | ---: | ---: |
| 无，前后复测一致 | 4,096 | 4,096 | 8,192 | 4,096 |
| declare_read_block | 1,052,672 | 4,096 | 1,056,768 | 4,096 |
| use_heap | 1,052,672 | 1,052,672 | 2,105,344 | 1,052,672 |

每次仅声明 1 MiB 的普通 Shared heap，实际增加 2 MiB flush 和 1 MiB invalidate。此实验改变了声明方式，未修改或关闭驱动保护。只读路径只适用于能证明不会写入的场景。

| 原日志 | 解释 |
| --- | --- |
| 3,923,832,832 B compared，11,110 commits，1.046 s sync | 可写副本同步扫描，含提交和完成阶段。实际写入副本 33,307,405 B，回写 1,754,736 B。两者合计约为比较范围的 0.89%。sync 耗时包含同步工作，不能全算作单一 memcmp |
| 538 fills，5,279,648 KiB，1.112 s | 等于 5.406 GB 或 5.035 GiB。rt 平台主动启用 STAGED_SURFACE_COPIES，CPU 将页面装入 Shared 暂存块，GPU 再搬入缓存。另有 250 次下载，736,516 KiB，0.141 s。见 `platform/rt.rs:54` 和 `surface_cache.rs:335–354,15885–15899` |
| 8,388 flush，17,668,337,920 B，436.67 ms | 非一致性 Shared 范围对齐合并后的累计值，包括普通绑定、回退副本、堆和暂存。回退副本本身也能落在 Shared 里，两个因素可能重叠 |
| 346 invalidate，5,711,011,840 B，86.01 ms | settle 先对同一范围 flush 再 invalidate。按完整调用计算有约 5.71 GB 配对维护，余约 11.96 GB 为未配对 flush。无法由此反推出是哪类资源 |

上述字节不能相加当作 DRAM 带宽。Vulkan 调用耗时含等待，各阶段可能重叠。原始计数在 11:57:25 输出，晚于 11:57:15 的设备丢失，不能直接除以 42 秒当作稳态速率。**当前证据不能确定整段 flush 哪一个来源占多数。** 建议导出 `counters.rs:3570–3599` 的 reach、retire、event、staging 四项，再按块 ID 标识 copied、普通 heap、缓存暂存块和其他来源。对相同录制额外计算一次假设移除纯声明 heap 后的合并范围差，只计数、不改变实际维护。这样能量化规避的净增量，避免交叠重复统计。普通 rtmetrics 只有累计总量，coherence-trace 也只覆盖 settle，见 [GPU 诊断说明](../gpu/README.md#L692)。

## 分辨率、池和帧时间

- 设备 `files/mac/mac-panel` 为 `3200x2136@220`，后缀是 PPI。mac-desktop 已启用 CUSTOM，设置 3200×2136，见 [分辨率优先级](../app/src/dev/idroid/panel/MacDesktop.java#L296)。单张紧密排列的四字节图像为 26.07 MiB，三张约 78.22 MiB，不含行填充、其他窗口、临时图或压缩。主机的 surface RAM 1024 MiB 是共享表面地址范围，region 1024 MiB 是 reims 协议和资源区域，均不能直接当成独占的物理显存用量。memory_map 大小还参与限制 guest 的 host 分配。本次 rt-host-bytes-most 为 214,630,400 B。
- Private 池取块时高水位 1,153,630,208 B，含未用范围和空闲分配。纹理块高水位 1,049,559,040 B 是池的组成部分，采样时刻也可能不同。见 `rt_platform/buffer.rs:414–421` 和 `gauge_log.rs:60–70`。两者不可相加。59 次 idle frees 中 54 次 passed-over、5 次 quiet，57 次已闲置至少一秒，同尺寸 Private 在释放一秒内重建 2 次。未见 short-of-memory、spilled、over-bound。故障时 0 frees in flight，前 1 秒未释放范围，失败后的 private 拒绝日志指向设备已丢失。没有频繁驱逐或内存耗尽的正面证据。
- `rt-held-for-room 1055` 是 Vulkan 队列调度暂缓，见 `submit.rs:2747` 和 `counters.rs:3740–3743`。未发送命令缓冲峰值 2，最长 34.78 ms。9,585 次 commit-to-scheduled 观测中仅 1 次落在 33–66 ms 区间。调度延迟值得看尾部，不能据此加大内存池。
- 设备丢失前 38 个显示统计窗口合计 41.36 秒，927 次请求，927 帧送至应用，0 dropped，0 waits for release。这些计数不覆盖客体未生成的帧或 SurfaceFlinger 最终呈现。38 个 frame hint 窗口中 swap 到 picture 的窗口中位数为 0.8–11.6 ms，20 个窗口的最长值达到 15 ms。最大 42.4 ms 和 40.3 ms 在第 113、106 行，均处于第 51–165 行间的 120 Hz 段。窗口最长值不等于连续帧间隔。
- `live refresh` 只有 5 条记录，顺序为 120 → 60 → 120 → 60 → 120 Hz。客体刷新上限由 [Gpu.java](../app/src/dev/idroid/panel/Gpu.java#L821) 在启动时确定。[DisplayPace](../gpu/host/display_pace.hpp#L30) 在实际周期比客体周期长 12.5% 以上时才延迟释放。当前设置为 HZ60，设置文件在该次运行后有写入，无法据此倒推那次启动的值。若客体为 60 Hz，屏幕 60/120 的变化本身不会触发该限速。若为 120 Hz，切到 60 Hz 会触发。没有证据表明切换主导抖动。

## 建议落地顺序

| 顺序 | 改动与验证 | 收益和风险 |
| --- | --- | --- |
| 1 | 保持系统驱动。先在 macOS 桌面自定义分辨率中试 2560×1708，再试 1920×1280，保持相同刷新模式。当前开启了桌面覆盖，单改本地宽度上限可能无效 | 四字节单图像素分别少约 36%、64%，可立即恢复。实际带宽和帧率需测量，PPI 和桌面缩放也要记录 |
| 2 | 保持分辨率，单独比较 iDroid 60 Hz 与 Auto，分别重启客体。再固定客体设置，比较 HyperOS 固定 60 和动态模式，用实际 live refresh 核对 | 低风险。控制帧节奏，避免将显示上限误作渲染能力。不要先关掉 DisplayPace |
| 3 | 为 PanVK 创建期失败补充可恢复的回退记录。导出四类缓存维护计数、按来源合并后的字节和每帧耗时 | 对稳定性和后续定位有价值，直接性能收益有限 |
| 4 | 对缓存填充优先复用未改变的内容，有可靠脏区证据才缩小暂存范围。对副本先统计哪些绑定退回整段扫描，再缩小有明确读写边界的范围 | 针对 1.112 s 填充及 1.046 s 同步。已有分块比较和 host 写入通知，避免重复实现。跨进程写、GPU 地址逃逸和并发回写保留保守路径 |
| 5 | 独立实验 memory_files 登记及有证明的只读声明。观察新引入的 copied bytes、形状成功率和闪烁。长线再评估由双方共同分配并显式同步的 AHardwareBuffer 资源 | 中高风险，普通 memfd 无法直接改作外部 GPU 内存。不得默认关闭 AFBC 和 Shared 两项规避，不建议先扩大两块 1024 MiB 区域 |

建议同一预热状态进行静置、固定窗口拖动和快速滚动，每组至少三轮。保留实际面板参数、亮度和温度条件，比较每帧填充量、比较量、flush、提交等待、swap 到 picture 的 P50/P95/P99、实际呈现间隔及黑块、闪烁、设备丢失。发生设备丢失的样本截断，另列失败率。此次未改桌面设置，未重新运行整套 macOS 压测。

## WSL 复现命令

在仓库根目录使用 Bash。下列探针在本机 `Doc/b-check`，源文件另打包为 [checklist-b-tools.zip](b-check/checklist-b-tools.zip)，包含 check.rs、build.sh、run.sh、probe.sh、summary.py。重建需要与本机相同的 Android Rust release 产物及工具链。探针使用 run-as 创建独立缓存目录，退出后清理。没有对正在运行的客体注入代码。

```bash
source ~/idroid.sh
adb devices -l
p=dev.idroid.panel
o=Doc/b-check
adb shell getprop ro.build.version.incremental
adb shell cmd gpu vkjson > "$o/current.json"
grep -E 'driverID|driverInfo|driverVersion|deviceName|VK_EXT_external_memory_(host|dma_buf)|VK_EXT_image_drm_format_modifier' "$o/current.json"
adb shell run-as "$p" cat files/mac/mac-panel
adb exec-out run-as "$p" cat files/mac/gpu-host.log > "$o/current.log"
python3 "$o/summary.py" "$o/current.log"
adb logcat -b crash -d | grep -E 'libgpuhost|vulkanSetBlobCacheFuncsANDROID|libidroid_vulkan|memfd:.*libvulkan'
```

```bash
# APK 系统驱动探针，内部带 --env M2V_DUMP_SPIRV=1 --env REIMS_VGPU_LOG=info -v
# 看到 listening 后到 5 秒触发 timeout，退出码 124 属预期
bash Doc/b-check/probe.sh system
# 独立测试 reims 映射、runtime 导入及 Shared 声明。已有本机二进制时跳过 build.sh
bash Doc/b-check/build.sh && bash Doc/b-check/run.sh
# 可选，已知该构建会让独立 PanVK 进程 SIGSEGV，产生新的系统崩溃记录
bash Doc/b-check/probe.sh panvk
adb logcat -b crash -d | grep -E 'libgpuhost|vulkanSetBlobCacheFuncsANDROID|libidroid_vulkan|memfd:.*libvulkan' | tail -12
```

完整 macOS 运行需用 [Gpu.hostFlags](../app/src/dev/idroid/panel/Gpu.java#L606) 读取的 `files/mac/gpu-host.args`。以下仅是后续对照方案。先正常停止客体，使用同一个 Bash 会话。防覆盖检查失败就保留现有文件。诊断组只开一个短窗口，性能对照组去掉详细日志。

```bash
p=dev.idroid.panel
tag=bcheck-$(date +%s)
# 用 noclobber 保护已有参数，同时在文件中保留本轮唯一标识
adb shell "run-as $p sh -c 'set -Ce; cd files/mac; printf \"%s\\n\" --trace-frames --env REIMS_VGPU_LOG=info,reims_vgpu::rt_gauges=debug,reims_vgpu::graphics=debug,reims_vgpu_vulkan::os=debug --env REIMS_VGPU_TRACE=/data/user/0/$p/files/mac/$tag.trace > gpu-host.args'"
# 从应用正常启动 macOS，重复相同操作后正常停止。采集后只撤回本轮参数
adb exec-out run-as "$p" cat files/mac/gpu-host.log > "Doc/b-check/$tag.log"
adb exec-out run-as "$p" cat "files/mac/$tag.trace" > "Doc/b-check/$tag.trace"
grep -E 'no file behind|no import of its pages|imported as a copy|rt idle frees|rt private peak|live refresh|frame: op=' "Doc/b-check/$tag.log" | head -40
grep 'rtmetrics' "Doc/b-check/$tag.trace" | tail -3
adb shell "run-as $p sh -c 'cd files/mac && grep -qF $tag.trace gpu-host.args && rm gpu-host.args'"
```

rtmetrics 在同设备内做差，最后七列分别是 flush、invalidate 墙钟纳秒，两类调用各自的次数和字节，最后是失败次数。详细 debug 日志对时间有扰动。仅有 --trace-frames 时可测主机显示阶段，最终显示节奏需另取 SurfaceFlinger 数据。以上后续方案不覆盖其他机型的文件，也不更改系统刷新率。

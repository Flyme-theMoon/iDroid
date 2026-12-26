# Xiaomi Pad 7S Pro GPU 修复计划与验收清单

目标是在 Xiaomi Pad 7S Pro 上稳定运行 macOS，再降低每帧内存复制和缓存维护成本。以系统 Vulkan 驱动为主线，保留 PanVK 作为独立兼容性课题。

**第 00 项已完成双版本共存、迁移、覆盖更新和桌面登录验证。01～12 项（含新增 02b，共 13 项）中已完成修复实现 3/13（01、02、06），已验收 0/13。** 第 00 项是独立的环境准备工作，不计入主线 13 项。下文的修复开关、分支和验收阈值均为建议。

- **设备与系统**　XRing O1 / Immortalis-G925，Android 17，HyperOS `OS4.0.6.0.XOTCNXM`，Mali `v1.r49p1`（`0x0c401000`）。
- **代码基线**　`dev/xiaomi-pad-7s-pro` 的 `51020ec7`，与采样 APK `0.12.0-194-g873056e7` 的 GPU 代码一致。打补丁后的 reims-vgpu 为 `f732936`，metal2vulkan 为 `05f587d`。升级后重新记录版本和能力位。
- **排查依据**　[清单 A · 系统驱动崩溃和设备丢失](2026-12-25-xiaomi-pad-7s-pro-gpu-checklist-a.md) · [清单 B · PanVK、内存路径和帧时间](2026-12-25-xiaomi-pad-7s-pro-gpu-checklist-b.md) · [实机证据索引](b-check/README.md)。原始日志和测试二进制仅保留在本机。

## 执行顺序

按下表从上到下推进。P0 解决运行中断与严重画面异常，P1 改善启动和日常体验，P2 需要更多收益或兼容性证据，P3 留作长期评估。表中拆分**修复状态**与**验证状态**：代码改动、回退开关与本地编译/单测完成后勾选修复状态；**验证状态仅在经过手工验证及/或其他 AI 复审验证后才可勾选**。遇到暂时无法复现或缺少证据的项目，记录阻塞原因和恢复条件，保留未完成状态。

| 顺序 | 优先级 | 综合难度 | 来源 | 工作项 | 修复状态 | 验证状态 | 主要验收信号 |
| --- | --- | --- | --- | --- | :---: | :---: | --- |
| 00 | 前置 | A | 方案二 | 原版与 PadLab 实验版共存 | [x] | [x] | 独立签名、独立安装、独立 macOS 副本，覆盖更新保留数据 |
| 01 | P0 | A | A1 / B2 | Copied Heap 间接访问同步 | [x] | [ ] | CPU 与 GPU 双向读写一致 |
| 02 | P0 | A | A2 | Mali 结束命令缓冲时崩溃 | [x] | [ ] | 正常结束命令缓冲，无同栈崩溃 |
| 02b | P0 | A | 实机 / 上游 #4470 | 系统组件与动画黑块 | [ ] | [ ] | 01、02 验收后复测；系统 UI 与动画无黑块或色带 |
| 03 | P0 | A+～S | A1 | Shader 非法地址与资源生命周期 | [ ] | [ ] | 定位故障访问，压力测试无设备丢失 |
| 04 | P1 | C | B1 | PanVK 创建期崩溃回退 | [ ] | [ ] | 避免重复崩溃，可恢复重试 |
| 05 | P1 | D | B2 | 桌面分辨率和刷新率 | [ ] | [ ] | 找到画质与帧时间均可接受的配置 |
| 06 | P1 | B | B2 | 细分内存和帧时间指标 | [x] | [ ] | 能区分维护阶段和内存来源 |
| 07 | P1 | A | B2 | Surface 填充、下载与副本扫描 | [ ] | [ ] | 每帧复制或比较量下降，图像正确 |
| 08 | P2 | A+ | B2 | Shared Heap 缓存维护 | [ ] | [ ] | 减少多余维护，读写仍一致 |
| 09 | P2 | B | B2 | IOSurface 文件映射登记 | [ ] | [ ] | 视图映射正确，明确净收益 |
| 10 | P2 | S | B1 | PanVK 加载兼容性 | [ ] | [ ] | 独立创建设备并完成桌面回归 |
| 11 | P3 | S | B2 | AHardwareBuffer 共享资源原型 | [ ] | [ ] | 实证减少复制且可回退 |
| 12 | P3 | A+ | B2 | AFBC 与内存池策略复评 | [ ] | [ ] | 有证据才调整，否则维持现状 |

**难度评级**　综合考虑代码修改、根因定位和实机验证。优先级决定处理顺序，难度用于估算投入。

| 综合难度 | 评估依据 |
| --- | --- |
| D | 主要调整现有配置，验证范围小 |
| C | 局部功能修改，技术路径明确 |
| B | 涉及多个模块或资源生命周期，需要专项测试 |
| A | 涉及底层运行时、内存同步或驱动规避，需要多场景回归 |
| A+ | 根因或安全修改范围尚未完全确定，验证成本高 |
| S | 研究型任务，涉及架构设计或闭源驱动兼容性，可行性待验证 |

第 03 项暂评为 **A+～S**。若能在地址转换或资源生命周期管理中定位问题，按 A+ 处理。若需进一步研究 Mali 闭源编译器或驱动内部行为，则按 S 处理。

**实施分组**　先从第 06 项取第 01～03 项必需的最小诊断能力，完整指标仍排第 06。每轮只改变一个变量，分别保留未修改版本、单项实验版本及结果。以下分支名仅供后续开发参考。

| 阶段 | 建议分支 | 范围 |
| --- | --- | --- |
| 诊断准备 | `feature/gpu-diagnostics` | 记录基线、地址、命令缓冲及必要计数 |
| 同步正确性 | `feature/gpu-copied-coherence` | 01 |
| 系统驱动稳定性 | `feature/gpu-mali-stability` | 02、02b、03 |
| 启动回退 | `feature/gpu-driver-fallback` | 04 |
| 性能优化 | `feature/gpu-memory-performance` | 05～09，逐项验证 |
| 后续研究 | 按课题独立评估 | 10～12，不与主线实验混测 |

## 00 · 原版与实验版共存

采用方案二。原版 `dev.idroid.panel` 保留为回退环境，实验版 `dev.moon.padlab`（PadLab）使用独立 Android UID、签名和数据目录。两版可以同时安装，测试时轮流启动，避免同时运行两个桌面干扰测量。

- [x] 核对原版版本、签名、应用状态、macOS 占用及剩余空间。
- [x] 独立生成实验版标识、图标、启动画面、Java / JNI 名称、Provider、快捷方式和通信标识。签名密钥置于仓库及构建目录之外，后续沿用。
- [x] 首次安装前验证 APK 身份，安装后核对两个包和 UID。禁止对原版执行覆盖安装、卸载或清除数据。
- [x] 两端停机时，在设备本地将原版 macOS 复制到实验版私有暂存目录。保留文件、链接、权限、时间和客体扩展属性，跳过运行时套接字、共享内存与 GPU 缓存。校验后再启用副本，不重新下载固件。
- [x] 验证实验版覆盖安装后仍保留副本，移除临时复制工具。
- [x] 使用系统驱动启动实验版 macOS 到登录界面，核对显示配置与已安装的应用目录。
- [x] 用户在 PadLab 中登录并确认进入 macOS 桌面。

**应用验证范围**　登录后在 PadLab 的 UID 下确认 Finder、Dock、WindowServer、Microsoft Edge 和 Code 进程运行，GPU Host 持续送帧。未检查应用内账户和个人文件，未做长时间稳定性验证。

### 第 00 项实机记录 · 2026-12-25

| 检查项 | 结果 |
| --- | --- |
| 共存 | 原版 1692 与 PadLab 1695 同时安装，包名、签名、UID、Provider 和私有目录不同。原版 APK 校验值与安装前一致 |
| 副本 | 设备内传输 39,121,411,857 字节文件内容，保留 142,619 个客体扩展属性。发送、接收、落盘回读三次 SHA-256 一致。未重新下载 macOS |
| 更新 | 使用不含复制工具的常规 PadLab APK 覆盖临时版本。更新前后系统目录、launchd、设备选择和显示配置抽查一致。再次更新无需迁移 |
| 启动 | 实测系统 Vulkan 驱动、独立 GPU 套接字、3200×2136 @ 220 PPI，登录界面正常出图。用户已确认登录成功并进入桌面，Microsoft Edge 和 Visual Studio Code 进程已启动 |
| 边界 | 两套 macOS 独立保存，迁移时的本地账户和应用数据也已复制。该副本与原版在同一块存储上，不能替代异机备份。没有进行 GPU 稳定性或性能测试 |

### 构建与更新

- [实验版构建脚本](../scripts/build-padlab.py) 在临时目录编译本分支的 Java、JNI、资源与独立启动画面。包名、Provider、快捷方式、任务、Intent 及 GPU 抽象套接字前缀随实验版隔离。实验版不提示安装上游 APK。
- 基线使用从本机原版提取并按 SHA-256 固定的 `build/padlab/installed.apk`，复用其 ikernel、GPU Host、驱动和客体组件。仅供本机实验。标准包不含 macOS 系统、用户副本或迁移工具。换基线前复核版本、签名和协议兼容性。
- 个人签名保存在 WSL 的 `~/.local/share/padlab/signing/`，同一 WSL 内另存一份到 `~/.local/state/padlab/signing-backup/`。两者都不在项目中。删除整个 WSL 会同时丢失两份。
- 后续仅更新实验版时，先正常关闭 PadLab 内的 macOS，确认 ADB 目标是当前平板。在仓库根目录运行下列命令。若提示签名不匹配，停止并核对签名，不卸载任何一个版本。

```bash
source ~/idroid.sh
python3 scripts/build-padlab.py
apksigner verify --print-certs build/padlab/padlab.apk
aapt2 dump badging build/padlab/padlab.apk | head -1
# 确认包名为 dev.moon.padlab，且证书与已安装的 PadLab 一致后
adb install --no-incremental -r build/padlab/padlab.apk
```

**后续 GPU 实验**　默认构建始终使用原 GPU 基线。需要测试重新编译的 Host 时，先生成匹配的 Host、运行库和编译助手，再将构建命令换成 `python3 scripts/build-padlab.py --gpu-host build/gpu/host`。这不会更新客体 Metal bundle、ikernel 等其他组件。涉及这些组件时需另行核对打包路径。仓库原有 `demo.sh` 和默认应用测试目标仍指向原版，勿用它们部署 PadLab。

**首次迁移**　[设备内复制工具](../scripts/padlab-copy/main.go) 仅用于首次安装的空白 PadLab，临时构建选项为 `--with-transfer`。两个应用停止后，用各自的 `run-as` 身份经设备内管道发送和接收，接收端只在独立的 `.padlab-import` 暂存区创建副本。比较发送、接收及重新读取的 SHA-256 后才启用。只选择 macOS 及相关设置，不迁移 iPad 系统。后续更新无需再次复制。

**回退**　退出 PadLab 后使用原版。两边的文件和设置不自动同步。失败时保留原版不动，不将实验版数据反向写入原版。私钥、固件、APK 和用户数据均不进入 Git。

## P0 · 运行稳定性

### 01 · Copied Heap 间接访问同步

- [x] **修复状态（2026-12-25）**　已实现并导出补丁 [graphics-list-Copied-host-memory-and-pool-heaps-on-c.patch](../gpu/patches/reims-vgpu/graphics-list-Copied-host-memory-and-pool-heaps-on-c.patch)（`HEAP_OVER_HOST_MEMORY` / `HEAP_OVER_POOL` 改用 `heap.escaped_copy()`、`BUFFER_AT_OFFSET` 继承引用计数登记，提供回退开关 `REIMS_VGPU_COPIED_HEAP_ESCAPES=0`）；已通过宿主机 `copied::tests` 与 Android `aarch64` 编译检查。
- [ ] **验收通过**　通过地址间接读写 Heap 子 Buffer 时，GPU 读到提交前 CPU 的最新写入，CPU 在完成后读到 GPU 的正确回写。多子分配、拆分提交、销毁重用和普通 Blit 均通过回归。

**依据**　清单 B 的 macOS 样本中，95 次导入全部回退到 Copied，另有 85 次地址未固定、5 次在途地址对应的资源销毁记录。系统不支持 `VK_EXT_external_memory_host`，应用也不能打开 `/dev/udmabuf`。这些计数表明需要检查复制路径，尚不能证明它触发了 A1。

**实施步骤**

1. 在 reims-vgpu 构造最小测试。CPU 修改 Heap 内的子 Buffer，Shader 仅通过 Argument Buffer 中的 GPU 地址访问它。分别测试间接读、间接写、直接绑定和无关 Blit，先记录原版结果。
2. 核对 `graphics/decode/mod.rs:6056、6129` 的 `HEAP_OVER_HOST_MEMORY` 和 `HEAP_OVER_POOL`。两处当前只登记 `heap.non_coherent_import()`。实验改用 `heap.escaped_copy()`，让 Copied 和非一致性直接导入都能进入对应上下文的 `escapes`。核对 `BUFFER_AT_OFFSET` 子分配、登记去重及释放时机。
3. 复用 `rt_platform/command.rs` 和 `copied.rs` 的 `reads_unbound` / `writes_unbound` 判定。按实际访问执行提交前同步和完成后回写，验证无关 Blit 不额外扫描整块 Heap。
4. 对比每帧比较字节、回写、flush 和提交耗时。即使最小测试通过，也要单独复测原始桌面负载，记录 A1 是否仍出现。

**回退**　独立开关恢复原登记方式。如整块同步成本显著增加，保留正确性测试，再评估按地址首次暴露登记的可行性。

### 02 · Mali 在 vkEndCommandBuffer 崩溃

- [x] **修复状态（2026-12-25）**　已实现并导出补丁 [Runtime-record-deferred-store-render-passes-inline-o.patch](../gpu/patches/metal2vulkan/Runtime-record-deferred-store-render-passes-inline-o.patch)（新增 `DriverBug::SecondaryInRenderPass`，按 `0x0c40_1000..0x0c40_1001` 排除两条已验证 MediaTek `03bet0` 构建，覆盖 `pass.objects` 与 dynamic rendering 双分支走 inline 录制，提供运行时开关 `M2V_SECONDARY_RENDER_PASS=0|1`）；已通过 `driver_bugs`、`one_path`、`api_signatures` 及双端编译检查。
- [ ] **验收通过**　命中原可疑渲染路径，长时间运行无同栈 SIGSEGV，无新增黑块、闪烁或附件内容丢失，并记录带宽与帧时间变化。

**依据**　清单 A 将约 544 秒后的崩溃定位到 Primary Command Buffer 的 `vkEndCommandBuffer`。清单 B 实测 `render_pass_inputs=true`、`raster_order=true`、`feedback_loop=false`。崩溃位置已经定位，Secondary Command Buffer 是否为诱因仍需验证。

**实施步骤**

1. 记录发生崩溃前的 pass、Memoryless 附件、Secondary 使用次数及命令池回收情况。先验证相同负载确实经过目标路径。
2. 在 metal2vulkan 的 `driver_bugs.rs`、`render_encoder.rs:6487` 增加可回退实验。对延迟丢弃 Memoryless 附件的 pass 使用现有 inline 录制路径，同时覆盖 `pass.objects` 和 dynamic rendering 两个分支。只改 `secondary_in_dynamic_rendering` 会漏掉前者。
3. 若仍复现，恢复原录制方式，再单独验证 `record.rs` 的激进命令池资源释放和 Trim。最后独立测试关闭 Timestamp Query 的影响。每次只启用一种规避。
4. 若实验有效，先检查通用修复可能性。确需驱动规避时，依据实测版本、`driverInfo` 和复现范围限定生效条件，避免影响其他 Mali 设备。

**回退**　逐个关闭实验选项，恢复原命令录制、命令池回收和时间戳策略。保留现有 AFBC 与 Shared 一致性保护。

### 02b · 系统组件与动画黑块

- [ ] **验收通过**　在完成 01、02 实机验证的基线上，操作 macOS 系统组件（菜单栏、控制中心、Dock、系统设置、半透明/毛玻璃与窗口缩放动画）无黑块、黑色色带或残影。若 01、02 生效后该问题已不再复现，记录对照观察结果即可视为解决并勾选验收；若仍复现，则排在 01、02 验收之后、第 03 项之前优先定位与修复。

**依据**　实机进入 macOS 后，普通非系统应用窗口表现正常，但涉及系统组件和动画时容易出现黑块，与上游 Xiaomi Pad 7 Ultra / XRing O1 反馈的窗口合成黑块/色带（#4470 / #4473）及 Mali macOS 动画残影（#4059）特征吻合。当前不改代码，先随 01、02 验收复测确认是否已被顺带消除。

**实施步骤**

1. **随 01、02 验收复测（零代码改动）**　在 01、02 上机验证时同步测试系统组件和动画，结合 `M2V_SECONDARY_RENDER_PASS` 与 `REIMS_VGPU_COPIED_HEAP_ESCAPES` 开关对比表现。记录黑块形态（规则小方块 vs 边缘黑色色带/残影）、持续性（仅动画瞬间闪烁 vs 静止后残留），并在 macOS 辅助功能中临时切换“降低透明度”记录前后变化。若已完全不再复现，留档对照记录后结项。
2. **排查 AFBC 规避的潜在盲区**　核对 `texture.rs:7385-7425`：当前 `OptimalColorAfbc` 仅匹配 `Bind::Pooled | Bind::Heap { .. }`，未覆盖系统动画与毛玻璃常用的 `Bind::Transient`（Memoryless 临时附件）；同时本机 `vk.json` 报告支持 `VK_EXT_image_compression_control`（`imageCompressionControl = 1`），当前走的是 `VK_IMAGE_COMPRESSION_DISABLED_EXT` 而非原始 PR #2258 的 `STORAGE | MUTABLE_FORMAT | EXTENDED_USAGE` 路径。若黑块复现，单变量分别验证将 `Bind::Transient` 纳入禁 AFBC，以及回退对比原始 `STORAGE` 路径。
3. **排查局部裁剪与 Mali 原地读取屏障**　若 AFBC 对照无效，再单变量分别验证：临时关闭 `render_area_hint` 局部裁剪（`Narrow-render-pass-renderArea` / `honour-scissor-bounds`），以及对照关闭 `raster_order_all`（检查省略部分通道内屏障是否导致半透明/混合图层乱序）。
4. **控制变量与范围限定**　所有排查均提供独立环境变量开关并逐项对照，避免干扰第 03 项的原始高分辨率复现条件；确认根因后按 `driver_bugs.rs` 的精确驱动版本与 `driverInfo` 规则限定范围。

**回退**　关闭新增实验开关，恢复原 `OptimalColorAfbc`、局部裁剪与 `raster_order_all` 行为。

### 03 · Shader 非法地址与资源生命周期

**2026-12-26 保护逻辑已实现，长稳待验证。** [着色器及运行时补丁](../gpu/patches/metal2vulkan/Compiler-guard-set-2-and-nullDescriptor-image-access.patch) 在缺少 `nullDescriptor` 的设备上，按实际占用位检查颜色和 Alpha 的 Fetch Tail。Set 1 的尾部上限为 4,096 项，Set 2 为 256 项。分配和释放描述符时同步更新占用位，未分配、已释放和越界的槽位返回零。沿用 64 KiB 位图，编译器和运行时缓存版本分别升至 2533 和 2716。离线测试只验证保护路径，尚未确认它与设备丢失的因果关系。

**设备观察。** [R1～R3 对照记录](2026-12-25-xiaomi-pad-7s-pro-gpu-ab-tests.md) 中 R1 和 R3 未复现启动冻结，R2 在约 244.7 秒后因读取 `0x80000000` 发生设备丢失。保留描述符保护及管线名诊断，继续排查第 03 项。

- [ ] **验收通过**　有故障访问的定位证据或可重复的最小用例，修复后通过地址边界、资源复用和原桌面负载回归。仅在低分辨率下未复现时继续保留待验证状态。

**依据**　原样本运行约 44 秒后报告读取 `0x80018effd000` 时发生 `TRANSLATION_FAULT`，随后 `VK_ERROR_DEVICE_LOST`。已追踪范围没有命中该地址。地址与 `SLOT_ADDRESS_BIAS` 的算术关系无法单独证明编译器错误，在途销毁计数也无法单独证明释放后使用。

**实施步骤**

1. 按清单 A 第四节采集 `--trace-pipelines` 和 `M2V_DUMP_SPIRV=1`，将同一次运行的在途命令缓冲与 Shader 名称关联。必要时再开 `--trace-draws` 并指定可写目录，限定采集时段。保护已有参数，结束后只撤回本轮变更。
2. **含 Buffer 地址访问**　检查 PSB 常量偏移、符号扩展、`OpIAddCarry`、Wide Pointer 来源和实际分配边界。对已知边界的访问单独试验检查逻辑，用相同输入比较原始和保护版本。
3. **涉及地址复用**　检查 `RgfxBuffer.mm`、`RgfxHeap.mm`、`RgfxTexture.mm`、`surface_pages.rs` 与 `memory.rs`。关联地址返回、提交、完成、销毁及复用时间。确认提前回收后，将相关资源保留到最后一次使用完成。
4. **仅涉及纹理或附件**　检查独立 `VkImage`、Memoryless、MSAA Resolve 和原地读取。单独将可疑瞬态附件切换到普通分配做对照。
5. 将 Edge Helper 和 IconServices 故障与设备丢失时间对齐。若在丢失前出现或修复后仍独立复现，再拆为单独问题。

**回退**　分别恢复原 Shader 生成、资源回收及附件分配路径，关闭高开销日志。保留已确认的最小回归用例。

## P1 · 启动可靠性与日常体验

### 04 · PanVK 创建期崩溃回退

- [ ] **验收通过**　已识别的创建期崩溃在同次启动中不重复尝试，系统驱动可接管，失败原因可见，用户可主动重试。超时和能力不足不会被误记为崩溃。

**依据与方案**　独立 PanVK Host 已在 `vkCreateDevice` 期间进入厂商 `vulkanSetBlobCacheFuncsANDROID` 并崩溃。沿用 [Gpu.java 的驱动尝试流程](../app/src/dev/idroid/panel/Gpu.java#L232)，增加创建阶段标记和退出原因判断。按 APK、系统构建、驱动版本及尝试模式记录失败，确认前一进程退出后再尝试系统驱动。版本变化或手动重试可清除旧判断。用模拟失败覆盖崩溃、超时、能力不足及成功四条路径。

**回退**　关闭失败记录和跳过逻辑，恢复原尝试顺序。避免按 G925 型号或 Android 大版本整体禁用 PanVK。

### 05 · 桌面分辨率与刷新率

- [ ] **验收通过**　记录每档实际面板参数、缩放、画质和帧时间，选出日常配置，保留原始压力测试配置。

**实施步骤**

1. 记录 [macOS 自定义桌面设置](../app/src/dev/idroid/panel/MacDesktop.java#L296)。原始面板为 `3200×2136@220`，其中 220 是 PPI。当前启用了 CUSTOM 覆盖，调整时核对实际生效值。
2. 固定系统驱动和客体 60 Hz，依次比较 3200×2136、2560×1708、1920×1280，必要时补测 2400×1600。后三档像素量分别约少 36%、64%、44%。优先评估 2560×1708，帧率收益以实测为准。
3. 固定分辨率，分别重启客体比较 60 Hz 和 Auto。再固定客体设置，对比 HyperOS 固定 60 Hz 与动态刷新，核对 `live refresh`。保持 DisplayPace 启用。

**回退**　恢复采样前记录的分辨率、PPI、缩放与刷新设置。P0 验收仍包含原始高分辨率负载。

### 06 · 内存来源和帧时间统计

- [x] **修复状态（2026-12-26）**　已实现并导出补丁 [Runtime-attribute-Shared-coherence-bytes-by-block-so.patch](../gpu/patches/metal2vulkan/Runtime-attribute-Shared-coherence-bytes-by-block-so.patch) 与 [rt_platform-export-Shared-coherence-stage-splits-sou.patch](../gpu/patches/reims-vgpu/rt_platform-export-Shared-coherence-stage-splits-sou.patch)，并增强日志分析脚本 [Doc/b-check/summary.py](b-check/summary.py)。
  - `metal2vulkan-runtime` 与 `reims-vgpu-vulkan`：从 `counters.rs` 向 `rtmetrics`（扩展至 44 项）与 `degradation counts` 导出 `reach` / `retire` / `event` / `staging` 四阶段 flush 字节；按块来源（`Copied`、`Heap`、`SurfaceStaging`、`RuntimeStaging`、`Other`）在合并后的实际范围上归因 flush / invalidate 字节并显式记录 `overlap` 核对项；诊断开启时 `Writes::add` 提前合并与尾部去重按来源分离（`merge_by_source`），避免同分配内相邻不同来源范围提前合并丢失归因，同时最终提交给 Vulkan 的范围仍沿用原跨来源合并规则；关闭拆解时跳过 `declared_heaps` / `direct_blocks` 记录、`carry` 克隆、`signal_seen` 列表收集与 `flush_reach` 克隆，开启时将上述记录期与收集期的诊断耗时计入 `rt-shared-breakdown-ns`；为纯声明 Shared Heap 额外计算移除后的假设合并范围差（`rt-shared-pure-declared-heap-{flush,invalidate}-delta-bytes`，不改变实际维护）；记录 Surface 缓存命中率（`rt-surface-cache-{uses,hits}`）；默认关闭细粒度采集，设置 `REIMS_VGPU_COHERENCE_BREAKDOWN=1` 开启。
  - [summary.py](b-check/summary.py)：按「丢前稳态性能 / 整次运行可观测失败 / 丢后恢复阶段」三组输出，缺少丢前快照时明确显示 `N/A`（JSON 为 `null`）且不再丢弃丢后快照中的失败计数；利用 `rtcounts` 墙钟时间戳将 trace 限定到丢前快照区间。显示与 hint 日志没有时间戳，只按行筛选（`snapshot_line_filtered`），单列观察时长。每帧统计只使用同期 `rt-presents`，累计峰值单列为 `lifetime_max`；兼容真实带线程编号格式（`<ns> <thread> <kind> <values...>`）与旧合成格式，跳过不完整的记录并告警。支持 25 字段、44 字段及向后追加字段的记录，增量只取首尾共有字段，缺少两个不同时间点时显示 `N/A`；按全部 9 个 `rt-commit-to-scheduled-*` 桶计算提交等待均值分母；明确区分 Host→App 发送间隔（`avg_app_send_interval_ms`）、`rt-presents` 间隔与物理屏幕实际呈现间隔（`actual_present_interval_ms = null`）。
  - 日志中格式损坏的累计快照整行跳过并告警，保留之前有效的失败计数。Host 与 trace 的累计计数回退时按重置处理，分段累加观察到的增量并告警。重置前最后一次采样之后的事件无法补回。扫描归因核对同时计入可写页比较量和只读页复制量。
  - 离线回归用例见 [test_summary.py](b-check/test_summary.py)，运行 `python3 -B Doc/b-check/test_summary.py` 可检查截断记录、混合版本、采样边界、提交等待和丢失后失败计数。
  - **R2 实机采集结果（2026-12-26）**：丢前 180.003 秒快照区间内，Flush（149,771.74 MiB）与 Invalidate（43,786.56 MiB）按阶段及按来源核对差值均为 `0 B`，其中 `surface_staging` 占 Flush 的 **89.96%**（134,731.50 MiB）与 Invalidate 的 **96.26%**（42,149.62 MiB），`copied` 分别占 10.04% / 3.74%，`heap` 与 `pure_declared_heap` 假想差值均为 `0.00 MiB`；06 拆解自身耗时 `139.18 ms`（占 coherence 耗时 3.18%）。详见 [R2 对照记录](2026-12-25-xiaomi-pad-7s-pro-gpu-ab-tests.md#r2)。
  - 此前的本地验证包括 `metal2vulkan`（`api_signatures` 3/3、`coherence::breakdown_tests` 4/4 含 `Writes` 跨 64/128 阈值提前合并保来源回归、`--features coherence-trace` 5/5、Lavapipe `RUSTFLAGS='--cfg m2v_cpu_icd' METAL2VULKAN_TEST_UNVALIDATED=1` 下 `coherence_breakdown_attributes_sources_and_stops_when_disabled` 1/1）、`reims-vgpu-vulkan`（`rt_platform::device::tests::coherence` 2/2、`on_vulkan_a_traced_commit_writes_its_cbdone_and_rt_metrics` 1/1）、`summary.py` 已在 [mac-gpu-host.log](b-check/mac-gpu-host.log)（验证 0 丢前快照 `N/A`/`null`、1,028 次命令缓冲失败完整保留）、[pad-gpu-host.log](b-check/pad-gpu-host.log)（按行筛选 152 个显示窗口，共 199.18 秒。快照间隔 180.002 秒，`rt-presents` 增量 6,013，9 桶提交等待共 31,053 次）及真实带线程编号 25/44 字段 + `rtcounts` 墙钟对齐 / 空 trace 告警样本上通过；补丁 `patch-id` 与提交一致，Android `aarch64` release 交叉编译（`scripts/build-gpu.sh lib host`）通过；待实机验证。
- [ ] **验收通过**　同一采样区间的分类计数可与总数核对，能解释范围重叠和未归类部分，明确诊断自身的开销。

**依据与方案**　旧样本累计 flush 17.67 GB、invalidate 5.71 GB、比较 3.92 GB、填充 5.41 GB。统计跨过设备丢失时刻，部分范围重叠。不能直接相加或除以运行时长估算稳态带宽。

- 从 `counters.rs` 向 `rtmetrics` 导出 reach、retire、event、staging 四阶段的维护量。按块 ID 区分 Copied、普通 Heap、Surface 暂存和其他来源，按合并后的实际范围核算。
- 记录比较、真实修改、回写、上传、下载字节和缓存命中率。为纯声明 Heap 额外计算一次假设移除后的合并范围差，仅做统计，保持实际维护不变。
- 在同一次运行内取计数差值，关联帧数、提交等待、swap 到 picture 和实际呈现间隔。设备丢失时截断样本，失败率单列。

**回退**　关闭细粒度采集，保留原有累计指标，确认旧日志分析工具仍能读取。

### 07 · Surface 重复填充、下载与 Copied 扫描

**当前范围。** [Copied 扫描归因](../gpu/patches/reims-vgpu/rt_platform-attribute-Copied-scans-by-cause.patch) 记录局部和整段扫描量，并覆盖 Managed Buffer 的立即同步。保留原有保守同步范围和完整填充逻辑。

**实验结论。** R1～R3 未观察到整段扫描，07A 的缩窄分支未单独验证。R3 启用 07B 后累计 9,502 次填充未命中复用或局部上传。两项实验均留在本地。后续优先检查 `surface_staging` 缓存维护范围，暂缓第 08 项，除非其他负载显示纯声明 Heap 存在明显开销。

- [ ] **验收通过**　同场景下每帧比较、填充或下载量下降，帧时间无明显回退。跨进程写入、间接读写、并发回写和窗口切换均无陈旧画面。

## P2 · 内存与驱动兼容性

### 08 · Shared Heap 缓存维护

- [ ] **验收通过**　真实桌面负载下合并后的每帧维护量下降。间接写入、读写混用和完成后 CPU 读取均正确，无黑块或闪烁。

**依据与方案**　微测中额外声明 1 MiB 普通 Shared Heap，`use_heap` 增加 2 MiB flush 和 1 MiB invalidate，`declare_read_block` 只增加 1 MiB flush。先用第 06 项测出纯声明的净成本，再核对 `command.rs` 和 `coherence.rs`。仅在能证明无写入时采用只读声明，可能写入时继续使用 `use_heap`，避免重复维护重叠范围。

**回退**　恢复原声明方式。保留 `DeclaredSharedHeapCoherence` 规避。

### 09 · IOSurface 文件映射登记

- [ ] **验收通过**　重复映射、别名读写、解除映射和资源释放正确。比较形状创建成功率、复制字节、下载和帧时间，再决定是否启用。

**依据与方案**　[Host::start](../gpu/host/gpu-host.cpp#L431) 映射了 Surface memfd，但缺少 `memory_files` 登记。探针补齐 fd 和 offset 后视图映射成功，Vulkan Host Memory 直接导入仍受能力限制。原样本的 305 次创建失败与 243 次关联下载不能相加，也无法全部归因于映射缺失。

在独立开关下登记 fd、offset 和长度，明确文件描述符的所有权与有效期，细分 `NotMapped`、`NoBuffer` 和 `NoImport`。观察新增整块 Shared 副本和维护量，避免将视图映射成功等同于零拷贝。

**回退**　撤销额外登记并恢复原复制路径，不调整设备权限或放宽一致性检查。

### 10 · PanVK 加载兼容性

- [ ] **验收通过**　依次通过独立 GPU Host 创建并监听、Buffer / Texture 测试、Metal 图形测试、桌面启动和长时间压力测试。确认实际选中 PanVK。

**依据与方案**　对照 [PanVK 设计说明](../docs/gpu/mali-panvk.md) 和 [Vulkan shim](../gpu/host/vulkan_shim.c)，核对 Android Loader 注册 Blob Cache 时使用的驱动与设备对象。验证匹配的注册流程，保留驱动身份检查。跨驱动对象不兼容仍属假设，不能据此推断 G925 上的 PanVK 渲染能力。系统驱动若无法稳定工作，再复评此项优先级。

**回退**　继续使用系统驱动及第 04 项回退机制，保持自定义加载实验独立。

## P3 · 长期评估

### 11 · AHardwareBuffer 共享资源原型

- [ ] **验收通过**　至少一种目标格式完成跨进程共享、CPU 与 GPU 双向同步和反复释放，复制量确实下降。能力不足时能自动回退。

**方案**　先验证目标格式、用途、行对齐、CPU 可访问性和 Vulkan External Memory 支持。选一种 Surface 小范围验证共同分配、跨进程句柄传递、Fence 同步及生命周期，再评估扩展到 IOSurface 的成本。

**回退**　关闭原型，保留普通 memfd、Copied 和 Staging 路径。

### 12 · AFBC 与内存池策略复评

- [ ] **评估完成**　分别记录 AFBC 与内存池的证据、收益和是否维持现状。无调整依据也可结束评估。

**方案**　基线命中 `OptimalColorAfbc` 和 `DeclaredSharedHeapCoherence`。仅在有图形正确性对照及独立带宽数据后评估 AFBC。仅在有持续驱逐、快速重建、分配失败或容量受限证据时评估扩池。Surface RAM 和 Region 的两个 1024 MiB 地址范围不能相加视为独占显存，Private 池与纹理块高水位也有重叠。

**回退**　保留两项驱动规避、现有内存池大小及 DisplayPace。分别评估每个变量。

## 统一验收与记录

以下是建议目标，实际结果逐轮填写。已有清单中的观测数据只用作基线。

| 场景 | 建议验收目标 |
| --- | --- |
| 冷启动 | 连续 10 次成功，记录所选驱动、回退和失败阶段 |
| 桌面运行 | 原始分辨率下连续至少 60 分钟，无 GPU Host SIGSEGV 和 Device Lost |
| 交互负载 | 连续至少 15 分钟拖动、缩放和切换窗口，覆盖 Edge 启动、多窗口及快速滚动 |
| 画面正确性 | 无新增黑块、闪烁、纹理错乱和陈旧画面 |
| 性能对照 | 同等预热、分辨率、刷新模式、亮度和温度条件下，静置、固定拖动和滚动每组至少 3 轮。对比每帧复制与维护量、提交等待、帧时间 P50/P95/P99 和实际呈现间隔 |
| 回退 | 关闭本轮实验后复核基线。记录失败轮次和首次故障时间，避免只统计成功样本 |

**开发约束**　遵守 [AGENTS.md](../AGENTS.md) 和 [GPU 补丁流程](../gpu/README.md#the-patches)。优先通用修复，设备规避需有实证和开关。后续对 reims-vgpu、metal2vulkan 的改动按补丁系列导出，不提交 `work/`、`build/`、原始设备日志或二进制。保持免 Root、免解锁，不清除设备数据。

### 单项记录模板

每次实验复制一份，附脱敏证据位置。结论可选通过、未通过、待复现、暂缓或维持现状。

```text
日期 / 项目编号 / 负责人：
基线提交 / 实验提交 / APK / 系统与驱动版本：
实验假设 / 唯一变化 / 开关及回退方法：
复现场景 / 实际分辨率 / PPI / 刷新率 / 预热条件：
对照组与实验组轮次 / 失败次数 / 首次故障时间：
正确性与性能数据 / 证据位置：
结论 / 剩余风险 / 下一步：
```

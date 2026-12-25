# Xiaomi Pad 7S Pro（XRing O1 / Immortalis-G925）GPU 清单 A 排查记录（A1 / A2）

- **日期**：2026-12-25
- **分支**：`dev/xiaomi-pad-7s-pro`
- **基线提交**：`873056e7`（`gpu/` 与当前分支 HEAD `51020ec7` 完全一致）
- **目标设备 / 驱动**：Xiaomi Pad 7S Pro（XRing O1 / ARM Immortalis-G925，Vulkan `driverVersion = 0x0c401000`，`/vendor/lib64/egl/libGLES_mali.so` BuildId `eee0421da150b98d`）
- **GPU 上游源码锁定（[gpu/sources.lock](../gpu/sources.lock)）**：
  - `reims-vgpu`：`3b899cbdf39314775630789ea9969b660c89e82a` + `gpu/patches/reims-vgpu/series`（53 个补丁）
  - `metal2vulkan`：`2d78d33a4aeacb7a25ba39c3d42dea265a008d6a` + `gpu/patches/metal2vulkan/series`（82 个补丁）
- **前置说明**：本次排查基于用户提供的 `logcat.txt` / `ikernel.log` / `gpu-host.log` 精确摘录、完整 patched `reims-vgpu` / `metal2vulkan` 源码树，以及本地按同工具链编译的未 strip `libreims_vgpu.so` 符号结果（原始日志文件未随仓库存放）。

---

## 一、排查项 A2：`libGLES_mali.so` 空指针解引用 SIGSEGV（11:55:15，带崩整个 macOS 会话）

### 1.1 故障现象回顾

- 运行 544s 后，`libgpuhost.so`（pid 19273）的 `rvg-queue-0x150` 线程崩溃：
  - `SIGSEGV (SEGV_MAPERR), fault addr 0x18 (read), Cause: null pointer dereference`
  - `#00 pc 0x9a90d8 /vendor/lib64/egl/libGLES_mali.so`（BuildId `eee0421da150b98d`）
  - `#01 pc 0x9a8ec0 /vendor/lib64/egl/libGLES_mali.so`
  - `#02 pc 0xd1fe38` / `#03 pc 0xd1b034` / `#04 pc 0x14d2384` / `#05 pc 0x12961a0` / `#06 pc 0x10ff4fc` ... `#21 pc 0x167ba20`（均为 `libreims_vgpu.so`）
- 随后 `ikernel` socket 报 `errno 111` 超过 32,768 次，`WindowServer` 因 `WSCompositeDestinationCreateWithMetalTexture (texture != nil)` 崩溃，重启 30s 后因 `No suitable Metal devices present after 30 seconds.` 再次崩溃。

### 1.2 `libreims_vgpu.so` 崩溃栈精确符号化

在 WSL 环境使用与 [apk.yml](../.github/workflows/apk.yml) 完全一致的工具链（`RUSTUP_TOOLCHAIN=nightly-2026-11-03`、`ANDROID_NDK=29.0.14206865`、`RVG_COMMITTED_METALLIBS=1`）构建未 strip 的 `build/gpu/dist/lib/libreims_vgpu.so`（release + `debug = "line-tables-only"`，保留完整 `.symtab` 与 `.debug_line`）。

本地产物与 CI `873056e7` 产物仅存在因编译路径长度不同导致的恒定段内漂移（`metal2vulkan_runtime::command` 内 `Δ_CI = CI_PC - Local_Return_PC = +0x380`，`reims-vgpu` / `std` 内 `+0x360`）。

**0 字节残差验证**：
- 崩溃日志中 `#02 - #03 = 0xd1fe38 - 0xd1b034 = 0x4e04`。
- 本地 ELF 中 `Building::close` 调用 `vkEndCommandBuffer` 的返回地址（`0xd1fab8`）与 `CommandBuffer::commit` 调用 `Building::close` 的返回地址（`0xd1acb4`）之差为 `0xd1fab8 - 0xd1acb4 = 0x4e04`（**残差 0 字节**）。
- 同一函数 `Building::close` 内另两处 `blr` 分别为 `vkCmdPipelineBarrier2`（ret `0xd1fa6c`，`Δ_CI = +0x3cc`）与 `vkCmdWriteTimestamp2`（ret `0xd1faac`，`Δ_CI = +0x38c`），均与 `#03` 的 `+0x380` 漂移不符，已彻底排除。

| 栈帧 | CI PC | 本地匹配指令 / 返回 PC | Δ_CI | 解析符号与源码位置 |
| --- | --- | --- | --- | --- |
| `#00` | `0x9a90d8` | — | — | `/vendor/lib64/egl/libGLES_mali.so`（BuildId `eee0421da150b98d`，读 `*(NULL + 0x18)`） |
| `#01` | `0x9a8ec0` | — | — | `/vendor/lib64/egl/libGLES_mali.so` |
| `#02` | `0xd1fe38` | `blr@0xd1fab4` / ret `0xd1fab8` | `+0x380` | **`ash::Device::end_command_buffer` (`vkEndCommandBuffer`)**（`ash-0.38.0/src/device.rs:2424`）← 内联于 `metal2vulkan_runtime::record::end`（`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/record.rs:492`）← 内联于 `<metal2vulkan_runtime::command::Building>::close`（`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/command.rs:2167`） |
| `#03` | `0xd1b034` | `bl@0xd1acb0` / ret `0xd1acb4` | `+0x380` | `Building::finish`（`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/command.rs:2024`）← 内联于 `<metal2vulkan_runtime::command::CommandBuffer>::commit`（`command.rs:1463`） |
| `#04` | `0x14d2384` | `bl@0x14d2020` / ret `0x14d2024` | `+0x360` | `<RtObj<RtCommandBuffer> as CommandBuffer<RtPlatform>>::commit`（`work/src/reims-vgpu/crates/reims-vgpu-vulkan/src/rt_platform/command.rs:1664`） |
| `#05` | `0x12961a0` | `bl@0x1295db8` / ret `0x1295dbc` | `+0x3e4` | `reims_vgpu::graphics::decode::cmdbuf::commit_holding`（`work/src/reims-vgpu/crates/reims-vgpu/src/graphics/decode/cmdbuf.rs:1239`） |
| `#06` | `0x10ff4fc` | `bl@0x10ff198` / ret `0x10ff19c` | `+0x360` | `<Caches<RtPlatform>>::finish`（`work/src/reims-vgpu/crates/reims-vgpu/src/graphics/decode/surface_cache.rs:13109`）← `<GraphicsDecoder<RtPlatform>>::finish_command_buffer`（`cmdbuf.rs:2832`） |
| `#21` | `0x167ba20` | `blr@0x167b6bc` / ret `0x167b6c0` | `+0x360` | `std::sys::thread::unix::Thread::new::thread_start`（线程 `rvg-queue-0x150`） |

**核心结论**：进入 `libGLES_mali.so` 并触发 SIGSEGV 的唯一 Vulkan API 是对 **primary `VkCommandBuffer`** 调用的 **`vkEndCommandBuffer(buffer)`**（紧跟在 `record::end` 录制的 `vkCmdPipelineBarrier2` 和 `vkCmdWriteTimestamp2` 之后）。

#### 本地重建未 strip 符号命令（留档复现用）

```sh
# 1. 拉取并打齐 gpu/sources.lock + gpu/patches/ 对应的上游源码（如需代理请加代理前缀）
scripts/gpu-sources.sh reims-vgpu metal2vulkan

# 2. 编译未 strip 的 arm64 libreims_vgpu.so（产物在 build/gpu/dist/lib/libreims_vgpu.so）
scripts/build-gpu.sh lib

# 3. 结合 llvm-objdump / llvm-symbolizer 校验 Building::close 内 blr 偏移
llvm-symbolizer -e build/gpu/dist/lib/libreims_vgpu.so 0xd1fab4 0xd1acb0 0x14d2020 0x1295db8 0x10ff198
```

### 1.3 合法性审计与已排除项

- **不会传入 `VK_NULL_HANDLE` / 不会重复 `vkEndCommandBuffer`**：
  - `Building::close`（`command.rs:2127`）仅在 `self.last().command == Some(command)` 时进入 `record::end`；该字段仅由 `Buffers::start`（`record.rs:64-93`）在 `vkAllocateCommandBuffers` 与 `vkBeginCommandBuffer` 均成功后赋值。
  - `CommandBuffer::commit`（`command.rs:1443`）在互斥锁下通过 `state.building.take()` 独占接管 `Building`；`RtCommandBuffer::commit`（`rt_platform/command.rs:1525`）永久设置 `held.committed = true`，不会二次提交同一对象。
- **不存在多线程并发操作同一 `VkCommandPool`**：
  - `Recorder`（含 `primaries` 与可选 `secondaries`）在互斥锁下从 `Recorders::idle` 弹出，归单个 `Building` → `Pending` 独占，直至 GPU 退休（`complete.rs:976`）或未提交 Drop（`command.rs:721`）才归还 `Recorders::give_back`。
  - 空闲裁剪 `Recorders::cut_idle`（`record.rs:642-672`）同样先在锁内从 `idle` 移出 `recorder`，裁剪完毕再放回。
- **不存在未关闭 render pass / dynamic rendering**：
  - `CommandBuffer::commit` 在 `state.encoding == true` 时拒绝提交（`Refusal::EncoderOpen`）。
  - `RenderCommandEncoder::end()` 与 `Drop` 均在 `close_encoder` 之前确保 `execute_secondary(true)` 与 `if self.begun { self.pass.end(...) }` 成对闭合；`interrupt()` / `feedback_moves()` / `render_still()` 异常返回后 `self.begun` 与命令流状态保持一致。
- **次生级联确认**：
  - `ikernel` 报 `errno 111` 超过 32,768 次来自 [kernel/gpu.cpp](../kernel/gpu.cpp#L455-L466) 的 `std::has_single_bit(count)` 幂次去重日志（`ECONNREFUSED`），WindowServer 的 `WSCompositeDestinationCreateWithMetalTexture (texture != nil)` 与 30s 后 `No suitable Metal devices present` 均为 `libgpuhost.so` SIGSEGV 退出后的纯次生后果。

### 1.4 A2 最可疑根因假设排序

1. **[高] Mali CSF DDK (`v1.r49p1`, `0x0c401000`) 在“Secondary CB 延迟丢弃 Memoryless store + `vkCmdExecuteCommands` + 兼容但不相同的 `VkRenderPass` twin”路径下的 `vkEndCommandBuffer` 内部空解引用**
   - **源码 / 补丁位置**：
     - `work/src/metal2vulkan/crates/metal2vulkan-runtime/src/render_encoder.rs:6487-6508`（对所有 `!self.discard.is_empty()` 的 pass 开启 secondary CB，同时覆盖 `VkRenderPass` 与 dynamic rendering 双路径）
     - `work/src/metal2vulkan/crates/metal2vulkan-runtime/src/render_pass.rs:1059-1140`（`Begun::inheritance` 继承 `held.begin.pass`（`STORE`），而 `Begun::execute` 用兼容 twin `held.twin`（`DONT_CARE`）和 `area_for_stores(discard)` 调用 `vkCmdBeginRenderPass2(..., VK_SUBPASS_CONTENTS_SECONDARY_COMMAND_BUFFERS)` + `vkCmdExecuteCommands`）
     - `work/src/metal2vulkan/crates/metal2vulkan-runtime/src/render_encoder.rs:6525-6535, 4369`（Mali `raster_order_all` 路径下，首 draw 的 `in_place_first_pending` 会在 **secondary CB 内部**录制 `vkCmdPipelineBarrier2`）
     - 相关补丁：[Runtime-omit-memoryless-stores-on-dynamic-rendering-.patch](../gpu/patches/metal2vulkan/Runtime-omit-memoryless-stores-on-dynamic-rendering-.patch)、[Runtime-honour-scissor-bounds-for-final-scratch-disc.patch](../gpu/patches/metal2vulkan/Runtime-honour-scissor-bounds-for-final-scratch-disc.patch)、[Runtime-record-passes-inline-in-dynamic-rendering-on.patch](../gpu/patches/metal2vulkan/Runtime-record-passes-inline-in-dynamic-rendering-on.patch)
   - **分析依据**：PowerVR build `6967606` 已在相同机制引入后触发过驱动崩溃（`DriverBug::SecondaryInDynamicRendering`）。Mali CSF 驱动在 `vkEndCommandBuffer` 阶段执行延迟的命令流封包与 secondary CB 合并；当 secondary 继承的 `VkRenderPass` 与 primary 开启的 twin 不一致、或在 secondary 内部含 `vkCmdPipelineBarrier2` / 窄化 `renderArea` 时，极易在封包时解引用未初始化指针（`+0x18`）。
2. **[中] Mali r49p1 命令池回收（`RELEASE_RESOURCES` + `vkFreeCommandBuffers` + `vkTrimCommandPool`）状态污染，或长时间运行（544s）下内部命令流页 OOM 漏判空指针**
   - **源码位置**：`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/record.rs:593-617`（超出 `WARM = 48` 触发 `VK_COMMAND_POOL_RESET_RELEASE_RESOURCES_BIT`，且每次归还均对 `secondaries` 执行 `vkFreeCommandBuffers`）、`record.rs:642-672`（静默期在 block-maker 线程调用 `vkFreeCommandBuffers` + `vkTrimCommandPool`）。
   - **分析依据**：Vulkan 中 `vkCmd*` 无返回值，驱动通常把内部命令流 chunk 分配失败延迟到 `vkEndCommandBuffer` 上报；若 Mali r49p1 在某路径漏判 `NULL` 指针，会在 `vkEndCommandBuffer` 时稳定表现为 `fault addr 0x18`。
3. **[低] 多线程共享同一 `VkQueryPool`（`rvg-queue-*` 录制 `vkCmdWriteTimestamp2` 与完成线程 `times::recycle` -> `vkResetQueryPool`）的驱动并发缺陷**
   - **源码位置**：`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/times.rs:540-606`、`record.rs:489-492`。虽符合 Vulkan 1.2 `hostQueryReset` 规范，但紧邻崩溃点（仅提前 3 条指令）。

### 1.5 A2 缓解 / 规避策略评估

- **定性**：`metal2vulkan-runtime` 侧未发现违反 Vulkan 规范的通用合法性漏洞，应按 **XRing O1 Mali `v1.r49p1` (`0x0c401000`) 专有驱动 bug** 处理。
- **建议验证与规避路径**（遵循 `driver_bugs.rs` 现有 `0x0c40_1000..0x0c40_1001` + `driver_info_exclude` 精确限定模式，保持上游兼容与可回退开关）：
  1. 先通过下方 `M2V_DUMP_SPIRV=1` 日志确认 XRing O1 Mali r49p1 的实际能力位（`render_pass_inputs` 是否为 `true`）。
  2. **A/B 验证 1（首选）**：在 `driver_bugs.rs` 为受影响 Mali r49p1 增加开关禁用延迟 secondary CB（注意若走 `render_pass_inputs`，需在 `render_encoder.rs:6490-6503` 同时门控 `pass.objects` 分支，而不仅是 `secondary_in_dynamic_rendering`），强制 inline 录制。
  3. **A/B 验证 2（备选）**：若 A/B 1 仍复现，则针对该驱动版本跳过 `VK_COMMAND_POOL_RESET_RELEASE_RESOURCES_BIT` 与 `vkTrimCommandPool`（`record.rs:596-672`）。

---

## 二、排查项 A1：GPU 硬件页表缺页导致 `VK_ERROR_DEVICE_LOST`（11:57:15，画面永久卡死）

### 2.1 故障现象回顾

- 启动后正常渲染约 44 秒，在 `03:57:15.189Z`（GMT+8 `11:57:15`）触发 `vkWaitSemaphores -> ERROR_DEVICE_LOST`。
- `VK_EXT_device_fault`：`Exception type 0xc1: TRANSLATION_FAULT at level 1. VA: 0x80018effd000. Access type 0x2: Read. Source id 0x22d0: Shader core 17. Group 0.`
- 地址不在任何已记录存活对象 / 映射块 / 最近 1,331 条已释放记录内；最近上方为 `Shared pool allocation 4 [0x800200000000, +0x1000000)`（高出 `0x71003000`）；`0 frees in flight; no range freed in the 1 s before the loss`。
- 在途 5 个 CB 全来自 context 1（`0x10000003269` part 1~4 共 14 个 render encoder，`0x1000000326e` 1 个 render encoder；首 pipeline 为 `0x1000000001b` / `0x1000000003b`，末尾涉及 `0x1000000099a..99c`、`0x100000009a4`、`0x10000000912..916`、`0x10000000930`、`0x10000000465`、`0x10000000218` 等）。
- 同次运行计数：`rt-gpu-address-unpinned 85`（`private 14 / region 65 / managed-unified 3`），`destroys-at-rt-address-in-flight-private 1`，`destroys-at-rt-address-in-flight-region 4`。

### 2.2 地址空间与追踪边界法证结论

1. **`0x80018effd000` 不是原始 guest-picked VA**：
   - Guest 分配的 VA 区间严格限定在 `[RGFX_CONTEXT_VA_BASE, RGFX_CONTEXT_VA_END) = [0x4000_0000_0000, 0x8000_0000_0000)`（`work/src/reims-vgpu/crates/reims-vgpu-graphics/src/wire.rs:1039-1041`）。
   - `0x8001_8eff_d000` 位于 `>= 0x8000_0000_0000` 的 **ARM Mali 48-bit GPU VA 空间**，紧邻 `Shared pool allocation 4 [0x8002_0000_0000, +0x1000000)` 下方 `0x7100_3000` 字节。
   - 在 Mali 48-bit 4 级 LPAE 页表中（L0=512 GiB，**L1=1 GiB [bits 38..30]**），`0x8001_8eff_d000` 位于 `L0=0x100, L1=6`（`[0x8001_8000_0000, 0x8001_c000_0000)`），而 `Shared pool allocation 4` 起始于 `L1=8`（`0x8002_0000_0000`）；即故障时刻整个 L1=6（1 GiB）页表项为空。
2. **两条极高显著性的算术关系**：
   - **`SLOT_ADDRESS_BIAS = 1 << 31 = 0x8000_0000`**：`metal2vulkan-runtime` 推送每个绑定 buffer slot 的 `SlotGuestBase` 时，先执行 `address.wrapping_sub(1 << 31)`（`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/pipeline.rs:1124-1126`）。
     - 若真实 Mali BDA 位于 `0x8002_0eff_dxxx`（`0x8002_0000_0000` 以上约 240 MiB 的真实 pool 区间内），减 `0x8000_0000` 正好得到 **`0x8001_8eff_dxxx`**；
     - 若基址为 `0x8002_0000_0000`，biased base 为 `0x8001_8000_0000`，叠加未加回 bias 的偏移 `0x0eff_d000` 亦精确命中 **`0x8001_8eff_d000`**。
   - **有符号 32 位负偏移下溢**：`0x8001_8eff_d000 - 0x8002_0000_0000 = -0x7100_3000`（恰为 `sign_extend_32(0x8eff_d000)`），且 `metal2vulkan` 对 PSB 槽位 32 位偏移按有符号 32 位语义展开（`psb.rs:172-195`）。
3. **Fault 追踪表覆盖边界核实**：
   - Host 侧 `Releases` 容量 `RELEASES_KEPT = 4096`（`rt_platform/fault.rs:889`），本次仅记录 1,331 条（**0 条丢弃**），故开机以来所有释放过的 guest buffer / heap / texture-over-buffer / ManagedCopy 均已核对且均不包含 `0x8001_8eff_d000`。
   - **区分 host 侧与 rt 侧**：host 侧日志提示未追踪 parameter ring / exports / surfaces，但 `metal2vulkan-runtime::fault::Spans`（`work/src/metal2vulkan/crates/metal2vulkan-runtime/src/fault.rs:525-640`）**已完整追踪** `Allocation`（Shared/Private 池）、`RingBlock`（parameter ring）、`Import`、`Export`、`Surface`（surface buffer）、`Sparse`、`Preprocess` 的全部存活区和最近 1,024 条释放记录。
   - **两侧均未追踪的内存仅包括**：独立 `VkImage` 专属分配（`Backing::Own`，含 **`Bind::Transient` / `LAZILY_ALLOCATED` Memoryless 附件**、`texture.rs:7528-7561`、shadow/resolve/stand-in 图像、无 buffer 的 opaque surface 图像）、`NullFallback` 哑图像与 occupancy buffer（`arrays.rs:457-635`，设备存活期不释放）、transfer-only `zero source` / `staging`、以及 Mali 驱动内部分配。

### 2.3 A1 最可疑根因假设排序

1. **[高] 未做边界检查的 PSB 常量偏移 / Wide Pointer 越界或负偏移解引用（或 Mali 编译器误编 `OpIAddCarry` + `SLOT_ADDRESS_BIAS`）**
   - **源码位置**：
     - `work/src/metal2vulkan/crates/metal2vulkan/src/lower/access/emit.rs:398-413`：静态 PSB 槽位仅在 `variable && (speculative || leaf::known(fb, m).is_none())` 时插入 `in_buffer` 检查；**编译期常量偏移不插入边界检查**。
     - `work/src/metal2vulkan/crates/metal2vulkan/src/lower/access/dynamic.rs:27-37, 110-115`：从 argument buffer / 内存读取的 **wide pointer 除 `< 64 KiB`（`NULL_FLOOR`）外不做任何边界检查**；若从内存读到受损偏移或带符号扩展的负偏移，shader core 17 直接读到 `0x8001_8eff_d000`。
     - `work/src/metal2vulkan/crates/metal2vulkan/src/lower/access/psb.rs:70-90, 450-465` 与 `pointer.rs:870-925`：`Reach::Direct` 通过 `SlotGuestBase`（已减 `0x8000_0000`）+ `OpIAddCarry(base.lo, offset + 0x8000_0000)` + `OpBitcast(uvec2 -> u64)` 重建真实 64 位 BDA。若 Mali r49p1 编译器对 `OpIAddCarry` 进位或 bias 常量折叠出现 miscompile，结果将恰好少 `0x8000_0000`（`0x8002_0eff_dxxx` → `0x8001_8eff_dxxx`）。
2. **[高] 未 pin 地址与 Slab 逃逸同步缺口导致的“二阶悬空 / 脏指针读取”（含 `Copied` slab 未加入 `context.escapes` 与 5 次 `destroys-at-rt-address-in-flight`）**
   - **源码 / 补丁位置**：
     - `work/src/reims-vgpu/crates/reims-vgpu/src/graphics/decode/mod.rs:6056-6061, 6129-6134` 与 `work/src/reims-vgpu/crates/reims-vgpu-vulkan/src/rt_platform/heap.rs:638-652`：`HEAP_OVER_HOST_MEMORY` / `HEAP_OVER_POOL` 仅将 `heap.non_coherent_import()` 加入 `context.escapes`，**遗漏了 `heap.escaped_copy()` 的 `Copied` 分支**。
     - `work/src/reims-vgpu/guest/bundle/src/RgfxSlabs.cpp:163-170`、`RgfxBuffer.mm:439-440`、`decode/mod.rs:6251-6254`：slab 子分配（`BUFFER_AT_OFFSET`）置 `ownsAddress = false`，guest 跳过 `rgfxOwesEscapeNote`，host 也不为 `BUFFER_AT_OFFSET` 创建 `Escape`。若设备无 `VK_EXT_external_memory_host` 而回退 `Copied`（参考 [docs/gpu/soc-cpu-placement.md](../docs/gpu/soc-cpu-placement.md#L35-L40)），经 [gpu-resolve-real-host-VkDeviceAddress-for-unpinned-b.patch](../gpu/patches/reims-vgpu/gpu-resolve-real-host-VkDeviceAddress-for-unpinned-b.patch) 解析出真实 host BDA 并写入 argument buffer 的 slab 子 buffer **不会在 `commit` 时自动 `copy_in`**，GPU 可能读到该 slab 上次释放的残留脏字节并当作指针/负偏移解引用。
     - **5 次 `destroys-at-rt-address-in-flight`（1 private + 4 region）排查结论**：
       - **一阶 UAF（直接读已释放对象自身地址）已排除**：`Releases` 完整保留了 1,331 条记录且无 `0x8001_8eff_d000`，且 1s 内无释放。
       - **二阶 UAF 仍成立**：`Pool::release_marked`（`memory.rs:1837-1844, 2011-2085`）仅在当前存在 `unbound` CB 在途时延迟释放；若超过 1s 后的后续帧仍持有旧 argument buffer 中的 host BDA，被销毁的 buffer 所在的 `Shared` 池分配仍存活（因此 1s 内无 `vkFreeMemory`），但对应字节槽位已被复用覆写，shader 读出新内容当作指针或偏移即可算出非法地址 `0x8001_8eff_d000`。
     - **`gpu-resolve-real-host-VkDeviceAddress-for-unpinned-b.patch` 其余审计遗漏点**：
       - `-[RgfxHeap gpuAddress]`（`RgfxHeap.mm:305`）与 `-[RgfxTexture gpuAddress]`（`RgfxTexture.mm:3399-3411`）未打补丁，仍返回 `[0x4000_0000_0000, 0x8000_0000_0000)` 的 guest-pick 地址（不会单独直接产生 `0x8001_8eff_d000`）。
       - `bufferOverRegionAtHostAddress` / `bufferOverSurfacePagesWithContents`（`RgfxBuffer.mm:357-396`）初始化 `_gpuAddress = 0` 且 `_asksAddress = NO`（返回 `0`，受 `NULL_FLOOR` 拦截）。
       - `surface_pages.rs:3878-3882` 对 `NoCopy::HostMemory` 跳过 `escape.hand(HandedTo::Guest)`，且 `pagesBufferAddress` 不对 `Private`/`Region` buffer 增加生命周期保活。
3. **[中] 未被 fault 表追踪的 `Memoryless`（`Bind::Transient` / `LAZILY_ALLOCATED`）附件或独立 `VkImage` 在 Mali r49p1 上的后备页 / 生命周期异常**
   - **源码 / 补丁位置**：`texture.rs:2071-2210, 7528-7561`、`render_pass.rs:1073-1140`、[Guard-unowned-texture-descriptors-when-the-device-la.patch](../gpu/patches/metal2vulkan/Guard-unowned-texture-descriptors-when-the-device-la.patch)（`arrays.rs:887-890`、`submit.rs:3891-3926`）。
   - **分析依据**：在途 5 个 CB 全为 context 1（WindowServer）的 render encoder（共 15 个 render pass）。若 pass 中 `LAZILY_ALLOCATED` Memoryless 附件在 discard / 中断恢复或纹理描述符读取时发生物理页缺失，或独立 `Backing::Own` 图像被提前回收，因两者均不进入 `Spans`，日志表现与本次一致；需借助下方抓 log 方案确认具体 shader 是否涉及 PSB 或纯纹理/input attachment 访问。

---

## 三、A1 次生崩溃归属判定

| 现象 | 代码与机制依据 | 归属判定与 `ikernel.log` 核验标准 |
| --- | --- | --- |
| **Microsoft Edge Helper (Aperitif)** 连续两次 `abort()`（pid 327/328） | 1. `Aperitif` 为 Chromium/Edge 在 macOS 上的 Helper 进程沙箱/辅助标识。<br>2. `VK_ERROR_DEVICE_LOST` 后，所有后续提交的 CB 均立即以 `DeviceLost`（映射为 `MTLCommandBufferErrorInternal = 1`）结束，且失联 `VkDevice` 上的新内存/buffer 分配返回 `nil`，触发 Chromium GPU/Skia/Dawn 断言 `abort()`。<br>3. 另需注意 `RgfxMetalDevice.mm:2839-2857` 中 `newBufferWithDescriptor:` 对 `pinnedGPUAddress` / `alignment > 0x8000` / `iosurface` / `noCopy` 会直接打 `RGFX_UNSUPPORTED` 并返回 `nil`。 | **大概率为 `ERROR_DEVICE_LOST` 引发的次生崩溃**。<br>**核验**：比对 `ikernel.log` 中 pid 327/328 `abort()` 时间戳与 `03:57:15.189Z`（GMT+8 `11:57:15`）；若在 `11:57:15` 之后且之前无 `RGFX: unsupported ... buffer descriptors`，即为纯次生崩溃；若在之前则需单独排查 `newBufferWithDescriptor:` 拒绝项。 |
| **3 次 `os_fault_with_payload ns 18 code 0x5`（IconServices flatten 失败）** | [kernel/bsd_misc.cpp](../kernel/bsd_misc.cpp#L901-L914) 仅记录该非致命诊断故障并返回 `0`。macOS 27 `iconservicesagent` 的多图层图标 flatten 依赖 CoreImage / RenderBox / Metal 离屏渲染，设备丢失后离屏渲染与纹理创建全线失败即上报此 fault。 | **大概率为 `ERROR_DEVICE_LOST` 引发的次生故障**。<br>**核验**：若 3 条记录时间戳均在 `11:57:15` 之后，即可确认纯次生；若在之前出现，再核查同期 `gpu-host.log` 的 `rt-refused-*` 拒绝记录。 |

---

## 四、A1 设备端最小诊断抓 log 方案（`files/gpu-host.args` 与判读标准）

### 4.1 配置规则（已核对源码）

- [app/src/dev/idroid/panel/Gpu.java](../app/src/dev/idroid/panel/Gpu.java#L240-L245) / [L606-L608](../app/src/dev/idroid/panel/Gpu.java#L606-L608) 通过 [app/src/dev/idroid/panel/Kernel.java](../app/src/dev/idroid/panel/Kernel.java#L580-L590) 的 `Kernel.lines()` 解析 `files/gpu-host.args`：
  - **每行作为一个独立 `argv` 参数**；
  - **`Kernel.lines()` 不忽略 `#` 注释行**，文件内严禁写入注释；
  - `--env` 与 `NAME=VALUE` **必须分成两行**（见 [gpu/host/gpu-host.cpp](../gpu/host/gpu-host.cpp#L4371-L4381)）。
- `--trace-pipelines` 直接经 `say(...)` 输出到 `gpu-host.log`（[gpu/host/gpu-host.cpp](../gpu/host/gpu-host.cpp#L2867-L2885)），**无需 `-v`**，开销几乎为零且在 pipeline 创建时落盘，不受 device lost 影响。
- `M2V_DUMP_SPIRV=1`（[runtime-log-device-capabilities-on-M2V_DUMP_SPIRV.patch](../gpu/patches/metal2vulkan/runtime-log-device-capabilities-on-M2V_DUMP_SPIRV.patch) + [A-pipeline-the-driver-does-not-make-is-described-M2V.patch](../gpu/patches/metal2vulkan/A-pipeline-the-driver-does-not-make-is-described-M2V.patch)）：
  - 当值为 `"1"`（不存在的目录）时，**不会写 `.spv` 文件到磁盘**，仅在 `gpu-host.log` 打印一行设备能力（`driver_id` / `driver_version` / `feedback_loop` / `render_pass_inputs` / `tile_image_color_read` / `raster_order` / `adreno_two_subpasses`）与每个 graphics pipeline 的创建描述（`modules / colors / depth / stencil / samples / topology / pass / inputs`）。
  - 仅在阶段二需要反汇编 SPIR-V 时再改为真实可写目录。

### 4.2 阶段一：最小开销必配（首选，不扰动复现时序）

`files/gpu-host.args` 内容（3 行，无注释）：

```text
--trace-pipelines
--env
M2V_DUMP_SPIRV=1
```

免 Root 写入命令：

```sh
adb shell "run-as dev.idroid.panel sh -c 'printf \"%s\n\" --trace-pipelines --env M2V_DUMP_SPIRV=1 > files/gpu-host.args'"
```

### 4.3 阶段二：精准抓取 pass 形态与可疑 shader SPIR-V（必要时开启）

若阶段一复现后已定位到具体 `0x10000000xxx` pipeline 名称，需要进一步确认每个 render pass 的多附件 / scissor / 纹理绑定形态以及反汇编对应 SPIR-V：

```sh
adb shell "run-as dev.idroid.panel sh -c 'mkdir -p files/gpu/spirv && printf \"%s\n\" --trace-pipelines --trace-draws --env M2V_DUMP_SPIRV=/data/user/0/dev.idroid.panel/files/gpu/spirv > files/gpu-host.args'"
```

> 抓取完成后务必清理：`adb shell "run-as dev.idroid.panel rm -rf files/gpu-host.args files/gpu/spirv"`，避免大日志与大量 `.spv` 占用空间。

### 4.4 日志判读标准

1. **确认设备实际 Vulkan 能力与导入模式（同时服务 A1 与 A2）**：
   - 搜索 `metal2vulkan: device:`，记录 `feedback_loop`、`render_pass_inputs`、`tile_image_color_read`、`raster_order`。
   - 搜索 `rt-imports` / `Copied` / `external_memory_host`，确认 XRing O1 Mali r49p1 是否触发了 `Copied` 回退路径。
2. **映射故障 CB 的 pipeline ID 到具体 Metal 函数名**：
   - 从 fault 报告的 `rt's record of queue ...` 提取在途未退休 CB 的 `first` / `last` pipeline ID；
   - 执行 `grep -E 'pipeline 0x10000000(01b|03b|99a|...)' gpu-host.log`，直接对应到 `vertex <fn> fragment <fn>` 函数名。
3. **按证据分流定位 A1 最终根因**：
   - **指向假设 1（`SLOT_ADDRESS_BIAS` / `OpIAddCarry` / wide pointer 越界）**：
     - 故障 VA 再次落在某个 `Shared/Private pool allocation` 下方约 `0x8000_0000` 或 signed 32-bit 负偏移区间；
     - 阶段二对应 `.spv` 用 `spirv-dis` 反汇编后存在 `OpIAddCarry`（PSB `Reach::Direct`）或无边界检查的 `PhysicalStorageBuffer` wide pointer 解引用。
   - **指向假设 2（`Copied` slab 未同步 / 二阶悬空指针）**：
     - `gpu-host.log` 显示 `rt-imports-copied > 0`，且故障前伴随 `rt-gpu-address-unpinned-region` 与 `destroys-at-rt-address-in-flight-*`，同时可疑 shader 通过 argument buffer / `BUFFER_AT_OFFSET` 读取二级指针。
   - **指向假设 3（`Memoryless` / 未追踪 `VkImage` 异常）**：
     - `--trace-draws` 显示故障 CB 的 render pass 包含大写 kind 标记（`gpu-host.cpp:2898` 中 `toupper(kind)` 表示 `Memoryless` 附件）或多附件 in-place read / MSAA resolve，且可疑 shader 仅执行纹理采样或 `subpassLoad`、不含任何 `PhysicalStorageBuffer` 访存指令。

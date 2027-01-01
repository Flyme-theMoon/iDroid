# PadLab 自定义改动清单

基线 c3754675。用 `git diff --name-status c3754675 a96263c9` 查看初始完整列表。

| 来源与位置 | 保留目的 | 同步时验证 |
|---|---|---|
| 9fac80eb · [metal2vulkan](../gpu/patches/metal2vulkan/series) | AHB 共享池、AFBC、二级命令缓冲、写后屏障与渲染区域跟踪 | 核对实际池路径、读写一致性、黑块和设备丢失 |
| 9fac80eb · [reims-vgpu](../gpu/patches/reims-vgpu/series) | Copied 堆跟踪、同步分项、渲染范围和 staging 尾段 | 对照刷新总量，检查滚动残影和窗口边缘 |
| af922ec2 · [设置](../app/src/dev/idroid/panel/MacExperiments.java) | 控制实验参数和 R1 重置 | 检查旧参数优先级及重启后实际参数 |
| af922ec2 · [fwprep](../tools/fwprep/padlab_ws.go) | 按客体根目录恢复显示偏好 | Original → Linear → Original，核对 restored 和外部修改保护 |
| af922ec2 · [打包](../scripts/build-padlab.py) | 维持包名、签名和安装数据 | 核对版本、原生库、覆盖安装和客体启动 |
| a96263c9 · [分析工具](b-check/summary.py) | 离线解析日志 | 用分行计数样本验证缺项与时间匹配 |

上游覆盖某项功能时，在相同驱动、场景与缓存状态下单独对照。正确性、稳定性和性能均满足要求后，再移除本地补丁及关联开关、测试和说明中的过时部分，记录替代提交。保留回归用例。

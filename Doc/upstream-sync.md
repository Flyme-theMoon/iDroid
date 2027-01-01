# 上游同步

## 2027-01-01 首次整理

镜像 main 从 2dc46eac 快进到 6f3c0a6f。PadLab 的上游基线仍为 c3754675，保留 2370 的实验条件。两者相差 10 个上游提交。

试合并发现 [metal2vulkan](../gpu/patches/metal2vulkan/series) 与 [reims-vgpu](../gpu/patches/reims-vgpu/series) 的 series 同时冲突。尚未合入。优先审查 [#5948](https://github.com/tiann/iDroid/pull/5948) 的 dma-heap 导入路径与 AHB 回退顺序，并检查 [#5752](https://github.com/tiann/iDroid/pull/5752) 的双平面复制范围。即使解决了列表冲突，也要验证每个补丁能在新版源码上依次应用。

## 下次同步

在工作区干净时运行。首次克隆后若缺 upstream，先执行 `git remote add upstream https://github.com/tiann/iDroid.git`。

```sh
git fetch origin && git fetch --no-tags upstream main
git switch main && git merge --ff-only origin/main && git merge --ff-only upstream/main
git diff --exit-code upstream/main main && git push origin main
git switch padlab && git merge --ff-only origin/padlab
git log --oneline padlab..main
git merge-tree --write-tree padlab main
```

任一步异常先停下核查。最后一步只预演，返回冲突时在独立分支处理。按实际日期选择未使用的分支名。

```sh
git switch -c "sync/$(date +%F)" padlab
git merge --no-ff --no-commit main
```

按[补丁清单](patch-registry.md)核对两侧新增项，依照 [GPU 构建说明](../gpu/README.md)重放补丁并构建。放弃本轮可在合并过程中运行 `git merge --abort`。确认无遗漏后用 `git commit -s` 完成合并，在同步分支做真机回归，通过后以合并提交方式合回 padlab。避免 squash 丢失上游祖先关系。

每轮追加日期、旧/新上游 SHA、同步分支、冲突处理、补丁保留或移除理由、测试包哈希、设备回归结果和合入决定。

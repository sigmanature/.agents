# zone 隔离 / order2 kswapd 实验恢复指南（restore.md）

恢复前先读 `inventory.md`。本归档覆盖两段代码：7 个 zone 实验提交 + `pgdat_balanced` 按 zone 追踪代码（提交 f93ba2dabeb7 移除的部分）。

## 方案 A：原地恢复（推荐，当前树）

在 `~/learn_os/pixel/common_my_dec`，按序回退本次的 revert 提交（先回退最后应用的）：

```bash
# 1) 恢复 7 个 zone 提交（逆序撤销 revert，从最后应用的开始）
for c in 056f417058f8 d68a164e0cca 94a11b5a9ab2 c1ddb0841f8e \
         f19521424746 f02dc8258d63 f8afb1c90845; do
  git revert --no-edit $c
done

# 2) 恢复 pgdat_balanced 按 zone 追踪代码（撤销 f93ba2dabeb7）
git revert --no-edit f93ba2dabeb7
```

⚠️ 工作区有未提交改动（defconfig、mm/compaction.c），revert 前先 stash。

## 方案 B：干净恢复（基线重建）

把 8 个补丁按序应用到一个不包含这些代码的树上：

```bash
git am ~/.agents/archive/zone-isolation-order2-20260811/patches/0000-zone-isolation-stack.patch
```

注意：0001-0007 恢复的是 zone 实验原始提交；0008 是移除提交（恢复它 = 重新移除 pgdat_balanced 按 zone 代码）。若要完整复现 zone 实验原始形态，只应用 0001-0007，且 0008 不应用。

## 验证恢复成功

```bash
git grep -n "order0_order2_zone_isolation_key" -- include/linux/gfp.h   # zone 隔离静态键
git grep -n "kswapd_order2_wakeup_threshold" -- mm/vmscan.c            # 激进唤醒阈值
grep -n "mm_order2_kswapd_pgdat_balanced" include/trace/events/vmscan.h # 按 zone trace
```

## 配置相关

- zone 隔离有启动参数门控（61eea8e14e82），恢复后可用 `/proc/cmdline` 相关参数验证
- `kswapd_order2_wakeup_threshold`、`kswapd_order2_threshold` 为 sysctl，本次未动

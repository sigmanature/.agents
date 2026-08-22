# zone 隔离 / order2 kswapd 实验归档（2026-08-11）

## 这是什么

两段紧密相关的 order-2/zone 实验代码，已整体从 git 树移除并归档：

1. **zone 隔离实验（7 个提交）**：把 order-0 与 order-2 分配引导到不同 zone（DMA32/Normal），包括初始化时限制 DMA32 zone 容量、覆盖 Normal-zone 水线、`order0_order2_zone_isolation_key` 静态键开关、启动参数门控、与 DMA32 平衡的合并调整。
2. **`pgdat_balanced` 按 zone 区分的追踪（提交 4f6e9a7fb983 的部分）**：在 kswapd 判断节点是否平衡时，按 zone 计算 order-2 等价空闲页（`zone_free_order2_equiv`）并记录"哪个 zone 不达标"，通过 `mm_order2_kswapd_pgdat_balanced` / `mm_order2_kswapd_try_sleep` 两个 trace 事件输出。

实验目的：解决 order-2 大页分配在低水位 zone 上失败的问题（把 order-2 分配到专门 zone、并让 kswapd 按 zone 精准判断回收目标）。

## 移除内容 vs 保留内容

**移除（本归档）：**
- 7 个 zone 提交的全部代码（DMA32 容量/策略/水线/隔离/门控/合并）
- `pgdat_balanced()` 的按 zone 版本：`order2_trace` 参数、`zone_free_order2_equiv(zone)` 用法（恢复为原 `count_free_order_pages(zone,2)`）、pending trace 机制
- `struct order2_kswapd_trace_context`、`order2_kswapd_trace_seq`、`pending_trace_seq/zidx` 字段
- trace 事件 `mm_order2_kswapd_pgdat_balanced`、`mm_order2_kswapd_try_sleep`

**保留（仍在树中）：**
- 激进唤醒 kswapd：`wakeup_kswapd()` 重构（`enum kswapd_wake_result`）、每次分配检查 order2 水线、first-wake 记录机制、`mm_order2_kswapd_first_wake`/`wake_gate`/`pgoutrun`/`buddy_alloc_cross` trace
- balance_pgdat 的 order2 迭代阈值计数：`order2_iters` + `count_kswapd_order2_iters` + `KSWAPD_ORDER2_ITERS_B*` 计数器
- `order2_kswapd_account_pgoutrun()`（裸调用，wake→pgoutrun 计数）、`direct_reclaim_ring` 直接回收采样环
- 无关实验：alloc_contig 追踪、proactive compaction、f2fs 修复

## 提交与文件

完整清单见 `references/inventory.md`。核心：
- zone 实验文件：`arch/x86/mm/init.c`、`mm/page_alloc.c`、`include/linux/gfp.h`、`mm/compaction.c`、`mm/vmscan.c`
- 按 zone 追踪代码文件：`mm/vmscan.c`、`include/trace/events/vmscan.h`

## Revert 方法（本次实际执行）

1. 7 个 zone 提交逆序 `git revert --no-edit`（3c0af37c170b 最先，507a94fc9eb1 最后），全无冲突；其中 656a1bb7fb7b 的 revert 产生 "Reapply DMA32 策略"，随后 a0d0aff957e4 的 revert 再次移除，净归零
2. 4f6e9a7fb983 做手术式部分 revert（新提交 f93ba2dabeb7）：只移除 pgdat_balanced 按 zone 代码，`pgdat_balanced()` 恢复为 pre-commit 逐字节一致版本
3. 工作区改动 stash 保护，完成后恢复

## 恢复方法

见 `references/restore.md`：方案 A 原地 `git revert` 撤销 revert 提交（056f417058f8 → f8afb1c90845 → 再撤销 f93ba2dabeb7）；方案 B 基线 `git am` 补丁栈。

## 元数据

- 归档日期：2026-08-11
- 来源：`~/learn_os/pixel/common_my_dec`（branch main）
- 基线：`808d1e4f0e9c`
- 补丁：`patches/0000-zone-isolation-stack.patch`（8 个提交拼接，1372 行）
- 快照：`snapshots/`（移除前的 pgdat_balanced、两个 trace 事件、zone 时代 gfp.h net diff）
- 相关 sysctl（保留未动）：`kswapd_order2_wakeup_threshold`、`kswapd_order2_threshold`

# zone 隔离 / order2 kswapd 实验归档 — 资产清单（inventory）

归档日期：2026-08-11
来源仓库：`~/learn_os/pixel/common_my_dec`（分支 main）
基线：`808d1e4f0e9c`

## 本归档包含什么

两段被移除的代码：

1. **zone 隔离实验（7 个提交全量 revert）**：把 order-0 与 order-2 分配隔离到不同 zone 的实验，含 Cuttlefish DMA32 zone 容量限制、order-aware DMA32 策略、Normal-zone 水线覆盖、zone 隔离静态键、启动参数门控。
2. **`pgdat_balanced` 按 zone 区分的追踪代码（部分 revert）**：`4f6e9a7fb983`（order-2 kswapd 诊断）提交内、按 zone 区分并记录"哪个 zone 的 order-2 空闲不足"的代码（order2_trace 管路 + 两个按 zone 的 trace 事件 + pending_trace 机制）。该提交其余部分（激进唤醒 kswapd、order2 迭代阈值计数、direct reclaim 采样环）**保留在树中，不在本归档内**。

## 资产文件

| 文件 | 说明 |
|---|---|
| `patches/0000-zone-isolation-stack.patch` | 8 个补丁拼接（1372 行）：7 个 zone 提交 + 1 个 pgdat_balanced 按 zone 代码移除提交 |
| `patches/0000-zone-isolation-stack.log` | 8 个提交的哈希 + 标题 |
| `patches/0000-zone-isolation-stack.stat` | 每个提交的改动统计 |
| `patches/0001-0008-*.patch` | 独立补丁（详见下表） |
| `snapshots/vmscan_pgdat_balanced_perzone_before.txt` | 移除前的 `pgdat_balanced()`（按 zone 版本，含 trace 管路） |
| `snapshots/vmscan_trace_pgdat_balanced.txt` | 移除的 trace 事件 `mm_order2_kswapd_pgdat_balanced` |
| `snapshots/vmscan_trace_try_sleep.txt` | 移除的 trace 事件 `mm_order2_kswapd_try_sleep` |
| `snapshots/zone_era_net_gfp_compaction_x86init.diff` | zone 实验最终态的 net 差异（gfp.h 静态键 `order0_order2_zone_isolation_key` 等） |

## 补丁清单

| # | 哈希 | 标题 | 性质 |
|---|---|---|---|
| 0001 | 507a94fc9eb1 | x86: add Cuttlefish DMA32 capacity limit | zone 实验（arch/x86/mm/init.c，初始化时限制 DMA32 zone 容量） |
| 0002 | a0d0aff957e4 | mm: add order-aware Cuttlefish DMA32 policy | zone 实验（page_alloc.c 分配策略） |
| 0003 | d2e5eb7f7cf0 | mm: add Cuttlefish Normal-zone watermark override | zone 实验（初始化时覆盖 Normal-zone 水线） |
| 0004 | 656a1bb7fb7b | Revert "mm: add order-aware Cuttlefish DMA32 policy" | zone 实验（撤销 0002） |
| 0005 | 8e68d3d0ce61 | mm: separate order-0 and order-2 to different zones | zone 隔离核心（gfp.h 静态键 + alloc 路径分流） |
| 0006 | 61eea8e14e82 | mm: gate order zone isolation with boot parameter | zone 隔离启动参数门控 |
| 0007 | 3c0af37c170b | mm: combine DMA32 order-0 allocation with zone balancing | zone 隔离调整（与 DMA32 平衡合并） |
| 0008 | f93ba2dabeb7 | mm: remove per-zone order2 trace context from pgdat_balanced | 本次部分 revert 的移除提交（归档的是被移除的内容） |

## 被移除代码的符号清单（0008）

- `pgdat_balanced()` 的 `order2_trace` 参数、`zone_free_order2_equiv(zone)` 用法（恢复为 `count_free_order_pages(zone,2)`）
- `struct order2_kswapd_trace_context`（active/emitted）
- `order2_kswapd_trace_seq`、`order2_kswapd_wake_sample` 的 `pending_trace_seq`/`pending_trace_zidx` 字段
- trace 事件 `mm_order2_kswapd_pgdat_balanced`、`mm_order2_kswapd_try_sleep`
- `kswapd_try_to_sleep` 中按 zone 发射 pending trace 的代码块

## 保留在树中的相关代码（不在归档内）

- 激进唤醒 kswapd：`wakeup_kswapd()` 返回 `enum kswapd_wake_result`、`get_page_from_freelist_raw` 每次分配检查 order2 水线、`order2_kswapd_record_first_wake`/`mark_try_sleep`/epoch 机制、trace `mm_order2_kswapd_first_wake`/`wake_gate`/`pgoutrun`/`buddy_alloc_cross`
- balance_pgdat order2 迭代阈值计数：`order2_iters` + `count_kswapd_order2_iters()` + `KSWAPD_ORDER2_ITERS_B*` 计数器
- `order2_kswapd_account_pgoutrun()`（保留调用，去掉返回值赋值）
- `direct_reclaim_ring` 直接回收采样环、`446e672aa588`（alloc_contig 延迟追踪）
- 无关实验：proactive compaction（5514788f771d + 工作区）、f2fs 修复（eaeae9259c0b）

## 本次 revert 操作记录（2026-08-11）

- 7 个 zone 提交逆序 `git revert --no-edit`：3c0af37c170b → 61eea8e14e82 → 8e68d3d0ce61 → 656a1bb7fb7b（产生 Reapply DMA32 策略）→ d2e5eb7f7cf0 → a0d0aff957e4（再次移除策略，净归零）→ 507a94fc9eb1，全部无冲突
- `4f6e9a7fb983` 用手术式编辑做部分 revert（提交 f93ba2dabeb7，-105 行），`pgdat_balanced()` 与 pre-commit 版本逐字节一致
- 工作区未提交改动（x86/arm64 defconfig、mm/compaction.c）经 stash 保护后恢复
- shadow 仓库 `common_kernel_code` 由 post-commit 钩子自动同步收敛

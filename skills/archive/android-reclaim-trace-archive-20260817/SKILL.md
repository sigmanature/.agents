# Reclaim Trace/Counters Archive 20260817

归档：Pixel 6 (oriole) 上"回收原因分析"实验的全部 trace_printk 计数点与 cost/keep 统计代码。

## 归档内容

| 计数点 | 位置 | 类型 | 用途 |
|---|---|---|---|
| `keep_why`（8 类：RL/ACT/ANOSWAP/DIRTYWB/TRYLOCK/UNMAP/REMOVEMAP/OTHERACT，30 处分支） | mm/vmscan.c shrink_folio_list + include/linux/vmstat.h reclaim_stat.keep_why | trace_printk + 计数 | keep 原因分类（本次核心） |
| `cost`（io/rot/cost/fcost/acost/lrusize/ratio） | mm/swap.c lru_note_cost_unlock_irq | trace_printk | cost 事件拆分（io vs rot） |
| `cost_one`（scanned/reclaimed/refkeep/pageout/rot） | mm/vmscan.c shrink_inactive_list 出口 | trace_printk | 批次 keep 率 |
| `shrink_active`（taken/rotated/deactivated/activated） | mm/vmscan.c shrink_active_list | trace_printk | VM_EXEC 旋转量 |
| `shrink_one scanned/reclaimed` | mm/vmscan.c shrink_inactive_list | trace_printk | 批次扫描/回收量 |
| `gsc SB=FILE/FRACT`（reason=cache_trim_mode / no_swap_anon） | mm/vmscan.c get_scan_count | trace_printk | 扫描策略选择原因 |
| `can_reclaim_anon swap_FULL` | mm/vmscan.c can_reclaim_anon_pages | trace_printk | swap 满时 anon 可回收判定 |

## 文件

- `patches/0001-reclaim-trace-counters.patch`：3 文件精确 diff（28 hunk，142+/22-）
- `patches/0001-reclaim-trace-counters.stat`：numstat
- `snapshots/`：3 文件当前完整内容快照（保真）
- `scripts/`：分析脚本 `analyze_cost_keep.py`（出 cost_keep_analysis.md）、`verify_cost_trace.sh`（快速验证 trace 生效）
- `references/inventory.md`：每个计数点详细清单（函数/行号/字段含义）
- `references/restore.md`：恢复命令

## 排除项

- `mm/swap.c` 的 `DEFINE_STATIC_KEY_FALSE(lru_cache_large_folios_key)`（large folio 实验，非回收 trace，不在 patch 内）
- 其余 33 个文件的实验改动（mTHP/kfragd/zram 等）不在本归档范围

## 使用策略

- 正常构建**不要**应用此 patch（trace_printk 有开销）
- 恢复仅用于针对性回收分析实验
- 恢复后必须重编译、刷 boot.img（flash boot）+ 重刷 vendor_boot（launch 脚本处理）再信任数据
- 实验运行入口：`launch_baseline_4k.sh`（自动 zram8G + 参数 + 自检）；manifest 需手动注入 `sample_config.trace`（runner 会覆盖写 manifest）

## 相关实验数据

- 完整 50 轮（zram 开启）：`/home/nzzhao/learn_os/.worklog/baseline_4k_zram_keepwhy_20260817_2305/`（trace_main.txt 272MB、cost_keep_analysis.md 报告）
- 结论摘要（50 轮）：anon keep 94.8% 来自引用（RL75.2%+ACT19.6%）；file 回收率 83.9%；anon/file cost 比 0.58x，双方 cost 均 io 主导（anon swapout 90%、file refault 92%）

快速恢复：

```bash
cd /home/nzzhao/learn_os/pixel/common_my_dec
git apply /home/nzzhao/.agents/skills/archive/android-reclaim-trace-archive-20260817/patches/0001-reclaim-trace-counters.patch
```

# Inventory — 回收 trace/计数点清单

来源树：`/home/nzzhao/learn_os/pixel/common_my_dec`（当前工作树，改动未提交）
对应实验轮：`baseline_4k_zram_keepwhy_20260817_2305`（50 cycles 完整）

## 1. keep_why（8 类 keep 原因分类）— 本次核心

- **enum**：`mm/vmscan.c` shrink_folio_list 前（K_REFLOCK, K_ACTIVATE, K_ANON_NOSWAP, K_DIRTYWB, K_TRYLOCK, K_UNMAP, K_REMOVEMAP, K_OTHER_ACT）
- **字段**：`include/linux/vmstat.h` `struct reclaim_stat` 新增 `unsigned long keep_why[ANON_AND_FILE][8];`
- **统计**：shrink_folio_list 内 30 处 goto keep_locked/activate_locked 分支前累加 `stat->keep_why[is_file][K_X] += nr_pages;`
- **打印**：shrink_inactive_list 出口（cost_one 旁）：
  `keep_why file|anon reclaimed=%u RL=.. ACT=.. ANOSWAP=.. DIRTYWB=.. TRYLOCK=.. UNMAP=.. REMOVEMAP=.. OTHERACT=..`
- **含义**：
  - RL：FOLIOREF_KEEP（referenced_ptes==-1 rmap 锁 / LRU_GEN set_refs）+ `!may_unmap && mapped`
  - ACT：FOLIOREF_ACTIVATE（引用激活）+ !evictable + PAGE_ACTIVATE
  - ANOSWAP：anon 无 `__GFP_IO` / dma_pinned（swapbacked 路径）
  - DIRTYWB：脏页/写回/immediate reclaim/PAGE_KEEP/!may_enter_fs/!may_writepage
  - TRYLOCK：folio_trylock 失败
  - UNMAP：try_to_unmap 失败
  - REMOVEMAP：__remove_mapping / folio_ref_freeze 失败
  - OTHER_ACT：split 失败 / dma_pinned activate / release_folio 失败 / hwpoison / swap 成功 split
- **已验证结果（50 轮）**：anon RL 75.2% + ACT 19.6%（keep 共 94.8% 为"页被引用"）；file 回收率 83.9%

## 2. cost（cost 事件）

- **位置**：`mm/swap.c` `lru_note_cost_unlock_irq()`
- **输出**：`cost file|anon io=%u rot=%u cost=%lu fcost=%lu acost=%lu lrusize=%lu ratio=%lu`
  - io：nr_io（refault 读回页数 / pageout 写回页数）× SWAP_CLUSTER_MAX
  - rot：nr_rotated（keep 旋转页数）
  - fcost/acost：事件前 file_cost/anon_cost（衰减后）
  - lrusize：4 个 LRU 合计；ratio = cost 总和占 lrusize 百分比
- **注**：trace_printk 在锁内，高负载下事件密度高（ms 级）；分析时需按"行内 findall"解析（trace_pipe 跨行拼接）

## 3. cost_one（批次聚合）

- **位置**：`mm/vmscan.c` shrink_inactive_list 出口
- **输出**：`cost_one lru=file|anon scanned=%lu reclaimed=%lu refkeep=%u pageout=%u rot=%lu`
  - rot = nr_scanned - nr_reclaimed（批次内未回收量）
- **注意**：只覆盖 shrink_inactive_list 路径；reclaim_pages/reclaim_clean 路径不打印

## 4. shrink_active（active 收缩）

- **位置**：`mm/vmscan.c` shrink_active_list 出口
- **输出**：`shrink_active file|anon taken=%lu rotated=%lu deactivated=%lu activated=%lu`
  - rotated：VM_EXEC file 页旋转（keep active）

## 5. shrink_one（批次扫描/回收）

- **位置**：`mm/vmscan.c` shrink_inactive_list（isolate 后 / 回收后）
- **输出**：`shrink_one lru=file|anon scanned=%lu` / `reclaimed=%lu`

## 6. gsc（get_scan_count 策略）

- **位置**：`mm/vmscan.c` get_scan_count
- **输出**：
  - `gsc SB=FILE reason=no_swap_anon swap=%lu`（无 swap → anon 豁免）
  - `gsc SB=FILE reason=cache_trim_mode swappiness=%d`（cache_trim_mode → 只扫 file）
  - `gsc SB=FRACT swappiness=%d cache_trim=%d`（比例扫描）

## 7. can_reclaim_anon

- **位置**：`mm/vmscan.c` can_reclaim_anon_pages
- **输出**：`can_reclaim_anon swap_FULL nr_swap=%lu`

## 分析脚本

- `scripts/analyze_cost_keep.py <run_dir>`：解析 trace_main.txt → 输出 `cost_keep_analysis.md`
  （cost 构成 / cost_one / shrink_active / keep_why 原因分布 / anon 事件）
- `scripts/verify_cost_trace.sh`：部署 trace probe + 短压力 + 验证 3 类 trace 行出现

## 实验数据

- 完整轮：`/home/nzzhao/learn_os/.worklog/baseline_4k_zram_keepwhy_20260817_2305/`
  - `trace_main.txt`（272MB）、`trace_kswapd.txt`、`cost_keep_analysis.md`、`run_manifest.json`
- 无效轮（无 zram，勿用）：`baseline_4k_20260817_195014`（anon_cost=0 是配置缺失导致）

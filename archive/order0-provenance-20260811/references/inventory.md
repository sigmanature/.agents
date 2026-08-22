# order0 provenance 实验 — 资产清单（inventory）

归档日期：2026-08-11
来源仓库：`~/learn_os/pixel/common_my_dec`（分支 main）
基线提交：`808d1e4f0e9c`（provenance 栈起点 `e54cb638542f` 的父提交）
栈终点：`186b00d7cc31`（provenance 最后一个提交，当时 HEAD）

## 本归档包含什么

1. `patches/0000-order0-provenance-stack.patch` — 27 个 provenance 提交的完整补丁栈（按时间顺序拼接，`git am` 可一次应用）
2. `patches/0000-order0-provenance-stack.log` — 27 个提交的哈希 + 标题清单
3. `patches/0000-order0-provenance-stack.stat` — 每个提交的文件改动统计
4. `patches/0001-...-0027-*.patch` — 27 个独立补丁（可按需挑选应用）
5. `snapshots/` — 核心源码与配置快照（provenance 生效时状态）
6. `SKILL.md` — 设计意图 + 完整归档说明

## 核心资产

| 文件 | 说明 |
|---|---|
| `include/linux/order0_provenance.h` | 头文件：page_ext 扩展定义、`order0_alloc_source` 枚举、API 声明（快照于 snapshots/） |
| `mm/order0_provenance.c` | 实现：页面来源标签记录、COW/迁移/split 传播、debugfs 导出（快照于 snapshots/，659 行） |
| `mm/Kconfig` | `CONFIG_MTHP_ORDER0_PROVENANCE`，bool，依赖 `PAGE_EXTENSION`，默认 y（快照于 snapshots/） |
| `mm/Makefile` | `obj-$(CONFIG_MTHP_ORDER0_PROVENANCE) += order0_provenance.o` |

## 提交栈（27 个，按时间顺序）

| # | 哈希 | 标题 |
|---|---|---|
| 1 | e54cb638542f | mm: add order-0 provenance core |
| 2 | dc103297b71e | mm: wire order-0 provenance into allocator lifecycle |
| 3 | 082896c10b59 | mm: tag order-0 allocation sources |
| 4 | 5315e3ef609d | drm/virtio: identify order-0 backing shmem folios |
| 5 | ea9e66f67d91 | fs: tag order-0 pipe buffer allocations |
| 6 | 845efaf794b4 | binder: tag order-0 buffer allocations |
| 7 | 941d6e947147 | mm: classify order-0 COW parent provenance failures |
| 8 | cc74e4604a0f | mm: attribute page-fragment order-0 fallbacks |
| 9 | a6f894005d79 | fs: attribute splice order-0 pages |
| 10 | d9cb030c411c | mm: attribute KSM order-0 replacement pages |
| 11 | 05749c46c3b0 | mm: attribute mempool order-0 pages |
| 12 | 1b4a181af7f6 | mm: attribute balloon order-0 pages |
| 13 | c2861688b1b8 | mm: preserve order-0 provenance across migration |
| 14 | 1aa40b97bf4e | mm: preserve order-0 provenance across folio splits |
| 15 | 227373007f2f | mm: attribute swap metadata order-0 pages |
| 16 | 7d08d34c9f63 | mm: attribute secretmem order-0 pages |
| 17 | 5016d7c18008 | mm: attribute vmalloc order-0 pages |
| 18 | e7e7be519b5e | dma-buf: attribute system heap order-0 pages |
| 19 | 41754eb644d0 | mm: count order-0 pages in PCP lists |
| 20 | cdf41c1cee2d | mm: classify zero-page COW parents |
| 21 | 0d1c567041d3 | mm: attribute compaction migration pages |
| 22 | 7dde676d4e4e | mm: add residual order-0 provenance buckets |
| 23 | ed1719465afb | mm: attribute compaction cleanup order-0 pages |
| 24 | f07febba44cc | erofs: attribute order-0 decompression pages |
| 25 | bab87b73c09f | zram: attribute temporary order-0 pages |
| 26 | ed05c01e9f31 | mm: attribute CMA order-0 pages |
| 27 | 186b00d7cc31 | mm: make COW parent root tracing configurable |

## 触及文件（48 个）

新增（2）：`include/linux/order0_provenance.h`、`mm/order0_provenance.c`
配置（2）：`mm/Kconfig`、`mm/Makefile`
mm 核心：`page_alloc.c`、`page_ext.c`、`compaction.c`、`vmstat.c`、`vmscan.c`、`mm_init.c`、`internal.h`、`mmu_gather.c`、`memory.c`、`huge_memory.c`、`migrate.c`、`ksm.c`、`filemap.c`、`shmem.c`、`swapfile.c`、`swap_state.c`、`vmalloc.c`、`slub.c`、`zsmalloc.c`、`balloon_compaction.c`、`mempool.c`、`secretmem.c`、`userfaultfd.c`、`page_frag_cache.c`、`percpu-vm.c`
include：`linux/mm.h`、`linux/mmzone.h`、`linux/pagemap.h`、`linux/shmem_fs.h`、`linux/gfp.h`、`linux/vm_event_item.h`、`linux/vmstat.h`、`trace/events/kmem.h`、`trace/events/vmscan.h`
其他：`arch/x86/mm/init.c`、`drivers/android/binder_alloc.c`、`drivers/block/zram/zram_drv.c`、`drivers/dma-buf/heaps/system_heap.c`、`drivers/gpu/drm/virtio/virtgpu_object.c`、`fs/erofs/zutil.c`、`fs/pipe.c`、`fs/splice.c`、`fs/f2fs/data.c`、`fs/f2fs/file.c`

## 未归档（明确不属于 provenance，revert 时保留）

| 哈希 | 标题 | 原因 |
|---|---|---|
| 507a94fc9eb1..3c0af37c170b（9 个） | zone 隔离 / kswapd order2 / alloc_contig / DMA32 策略 | 独立实验，与 provenance 无关 |
| 5514788f771d | mm: track free pages by migratetype for proactive compaction | proactive compaction 实验 |
| eaeae9259c0b | f2fs: fix folio invalidation and clone size accounting | f2fs 修复 |

## Shadow 仓库状态

`~/learn_os/pixel/common_kernel_code`（代码同步影子仓库）已同步收敛：provenance 文件两侧均不存在。

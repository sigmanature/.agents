# common inventory

## 内容

`59b735704e0b..tmp-vma-count` 共 21 个提交：

- 前 8 个：用户既有线工作（vma/mmap/uaccess、page writeback 适配、inlinecrypt 偏移修正、get_age_segment_type 等；见 commit-list.txt 前 8 行）
- 后 13 个：本次 large folio + counters + zram 迁移链
  - 12 个移植提交（源 common_my_dec → 7.1，含逐提交 amend 归属）
  - 1 个收尾提交（readahead_upstream 门控 + folio order caps core_param + pr_debug 清理）
  - 映射与偏差详见 `/home/nzzhao/learn_os/pixel_android17/.worklog/port_large_folio_checklist.md`

## 关键 refs（归档时）

- backup/pre-amend-20261012 → `01bf2e1e04dd`（amend 前旧链顶）
- backup/pre-rebase-final-20261012 → `589fe5bcf23e`（rebase 前最终树=已编译全绿的树）
- f2fs-large-folio-port → `e7db00a4c8e1`（更早期在 6.18 基线上的移植分支，28 提交，另一条历史线）
- tmp-vma-uaccess → `81be8826ac63`
- tmp-vma-count → `ef92cd3410a7`（本条归档主线）

## 备注

- 迁移期间已做两次全绿编译（增量 10:49；清缓存全新 12:27，1905 actions / 1241.9s）。
- 迁移后的内核（含 f2fs large folio、zram multi-pages、计数）已刷机测试，出现"大 G 后回 bootloader"启动失败——本归档用于复位排查的对照实验。
- **2026-10-13 修复**：定位到 f2fs 大页移植折损——保留了两处上游 7.1 的 immutable 门控（`data.c` 读门控、`file.c` 写打开拒绝）并丢失两处 hunk（`f2fs_preallocate_blocks` 大页整段预分配、`f2fs_write_end` subrange-uptodate）；修复已 fixup 折回"大改动"提交，链顶更新为 `fb0690c70f4a`，设备验证正常启动（`boot_completed=1`，/data 正常挂载）。修复前链顶备份：`backup/pre-folio-fix-20261013`（`ef92cd3410a7`）。

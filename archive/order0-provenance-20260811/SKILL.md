# order0 provenance 实验归档（2026-08-11）

## 这是什么

一套基于 `page_ext` 的 **order-0 页面来源追踪**（order-0 page provenance）内核实验：给每个 order-0 页面记录"它是由哪个路径分配的"（COW、匿名首缺页、文件缓存、swapin、UFFD mfill、shmem、virtio-drm、页表、TLB、percpu、binder、pipe、slab、zsmalloc……），并在 COW、迁移、folio split 等场景下继承/传播来源标签，最终可通过 debugfs 查看各来源的页面数量分布。

实验目的：回答"系统中的 order-0 页面到底是谁分配的、从哪里来的"，为 order-0/大页策略优化提供归因数据。该实验已完成使命并整体 revert，归档备用。

## 配置

| 配置 | 值 | 说明 |
|---|---|---|
| `CONFIG_MTHP_ORDER0_PROVENANCE` | bool，默认 y | 总开关，依赖 `PAGE_EXTENSION`（见 `mm/Kconfig`，快照于 snapshots/） |
| `mm/Makefile` | `obj-$(CONFIG_MTHP_ORDER0_PROVENANCE) += order0_provenance.o` | 编译项 |

## 架构

```
page_ext (per-page 扩展)          allocator / COW / migrate / split 路径
┌─────────────────────┐          ┌──────────────────────────────────────┐
│ order0_alloc_source │ ←──────  │ order0_provenance_record_root()       │
│ (来源枚举)           │          │ order0_provenance_record_cow()        │
└─────────────────────┘          │ order0_provenance_inherit_root()      │
        │                        │ order0_provenance_prepare_alloc()     │
        ▼                        └──────────────────────────────────────┘
debugfs / vmstat 导出  ←─ per-cpu 计数（按来源分类的 order-0 页面计数）
```

关键点：
1. 来源标签用 `page_ext`（每页扩展字段）持久化，核心实现 `mm/order0_provenance.c`（659 行）+ `include/linux/order0_provenance.h`
2. 分配路径通过 `order0_provenance_prepare_alloc()` 预登记来源；COW 成功后 `record_cow` 传播旧页来源，失败路径归类为 COW parent provenance failures
3. 跨迁移 / folio split 用 `inherit_root` 保持标签不丢
4. 计数采用 per-cpu 累加，避免热路径锁开销

## 提交栈

27 个提交（`e54cb638542f` = core 起，`186b00d7cc31` = COW parent root tracing 配置化止），完整清单见 `references/inventory.md`。按功能分组：

| 组 | 提交 |
|---|---|
| 核心 + 生命周期 | 0001 core、0002 wire into allocator lifecycle、0003 tag allocation sources |
| 子系统来源打标 | 0004 virtio-drm、0005 pipe、0006 binder、0009 splice、0018 dma-buf heap、0024 erofs、0025 zram、0026 CMA |
| 继承与传播 | 0013 migration、0014 folio splits |
| 各 mm 路径归因 | 0007 COW failures、0008 page-fragment、0010 KSM、0011 mempool、0012 balloon、0015 swap metadata、0016 secretmem、0017 vmalloc、0019 PCP、0020 zero-page COW、0021 compaction migration、0022 residual buckets、0023 compaction cleanup、0027 COW root tracing 配置化 |

## 文件范围

48 个文件：2 个新增（core 头文件 + 实现）+ 2 个配置（Kconfig/Makefile）+ 25 个 mm 文件 + 9 个 include + 10 个其他（arch x86、binder、zram、dma-buf、virtio-drm、erofs、pipe、splice、f2fs）。完整清单见 `references/inventory.md`。

## Revert 方法（本次实际执行）

- 按**逆时间序**对 27 个 provenance 提交逐个 `git revert --no-edit`（最新提交在前），全部自动合并、零冲突
- 关键顺序：先回退 COW root tracing 配置化 → ... → 最后回退 provenance core（`fc9f7f906b78`，删除 2 个核心文件 + 575 行）
- 工作区未提交改动用 `git stash push` 保护，完成后 `git stash pop`（mm/compaction.c 自动合并成功）
- 保留：zone 隔离实验 9 个提交（507a94fc9eb1..3c0af37c170b）、proactive compaction（5514788f771d）、f2fs 修复（eaeae9259c0b）——这些与 provenance 无关，未回退
- shadow 仓库 `common_kernel_code` 的 post-commit 钩子自动前向同步失败（被删除文件无法 cp），已手动补 2 个 sync 提交（de82dad6 删 2 文件、9ff8056c 补 mmzone.h）

## 恢复方法

见 `references/restore.md`：
- 方案 A（干净恢复）：`git am` 应用 `patches/0000-order0-provenance-stack.patch` 到基线 `808d1e4f0e9c`
- 方案 B（原地恢复）：`git revert` 27 个 Revert 提交（顺序为 `fc9f7f906b78` → `85101db0f04c`），与 zone 实验共存时可能需解决冲突

## 元数据

- 归档日期：2026-08-11
- 来源：`~/learn_os/pixel/common_my_dec`（branch main）
- 基线：`808d1e4f0e9c`（ASB-2025-12-01_mainline 派生）
- 栈终点：`186b00d7cc31`（当时 HEAD）
- 补丁：`patches/0000-order0-provenance-stack.patch`（27 提交拼接，2925 行）
- 快照：`snapshots/`（core 头文件 175 行、实现 659 行、Kconfig 块、Makefile 行）
- 恢复后 HEAD 基线验证：`git grep -l "order0_provenance"` 非空

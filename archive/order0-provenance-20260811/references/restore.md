# order0 provenance 恢复指南（restore.md）

本文件说明如何把已归档的 order0 provenance 实验恢复到内核树。恢复前先读 `inventory.md` 确认资产。

## 方案 A：干净恢复（推荐，基线为 provenance 栈起点）

在 `~/learn_os/pixel/common_my_dec`（或任何基于 `808d1e4f0e9c` 的树）：

```bash
# 确认基线
git log --oneline -1 808d1e4f0e9c

# 一次性应用完整栈（27 个补丁按时间顺序）
git am ~/.agents/archive/order0-provenance-20260811/patches/0000-order0-provenance-stack.patch
```

或逐个应用：

```bash
for p in ~/.agents/archive/order0-provenance-20260811/patches/000[1-9]*.patch \
         ~/.agents/archive/order0-provenance-20260811/patches/00[1-2][0-9]*.patch; do
  git am "$p"
done
```

注意：此方案得到的树**不含** zone 隔离 / proactive compaction / f2fs 实验（那些未归档）。

## 方案 B：在当前树上原地恢复（含 zone 实验共存）

当前树中 provenance 已被 27 个 `Revert "..."` 提交移除。恢复 = 反向回退这些 Revert 提交，顺序为**先回退最新应用的那个**（`fc9f7f906b78` 开始，到 `85101db0f04c` 结束）：

```bash
for c in fc9f7f906b78 710ae3f1f8b0 4d023fd543c2 1ff8268872bf a33483b048bb \
         8bad40dba21c 6b3808942eec e420da0a9b55 e05864e8c064 f6d0562b0603 \
         db08ef22c3f6 92bd96cd0d05 fcfe3c2ed206 a9b72647d089 708a0ceb5d56 \
         49d61efd90c3 c03383c7f4d1 80150d62ec26 8155812e1040 d5f6f566650c \
         6d52fd50049f 028a32b86f4c 025a803c9ea3 803d84798dc0 6e9472d9e1bd \
         0d2e1c0ec15b 85101db0f04c; do
  git revert --no-edit $c
done
```

⚠️ zone 实验与 provenance 都改过 `mm/compaction.c`、`mm/page_alloc.c`、`mm/vmscan.c`、`include/linux/gfp.h` 等文件，恢复时可能产生冲突；冲突时保留 zone 实验代码、恢复 provenance 代码。

## 配置

`CONFIG_MTHP_ORDER0_PROVENANCE`（bool，依赖 `PAGE_EXTENSION`，默认 y）在 `mm/Kconfig` 中，与 `mm/Makefile` 的编译项一起随补丁应用自动恢复，无需手工改配置。

## 验证恢复成功

```bash
git grep -l "order0_provenance" -- '*.c' '*.h'        # 应有文件
git grep -c "MTHP_ORDER0_PROVENANCE" -- mm/Kconfig    # 应为非零
ls mm/order0_provenance.c include/linux/order0_provenance.h
```

## 本次 revert 的操作记录（2026-08-11）

- 27 个 provenance 提交在 2026-08-11 用 `git revert --no-edit` 反向逐个回退，全部无冲突
- zone 隔离（9 个）、proactive compaction、f2fs 修复提交原样保留
- 工作区未提交改动（`arch/x86/configs/gki_defconfig`、`mm/compaction.c`）经 stash 保护后原样恢复
- shadow 仓库 `common_kernel_code` 已手动补齐删除同步（de82dad6、9ff8056c）

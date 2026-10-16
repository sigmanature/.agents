---
name: pixel-common-migref-archive-20260930
description: Archived Pixel common "migref" order-0 migration-refcheck diagnostics, removed from the kernel because it allocates a ~128MB kfifo ring plus a 1M-slot watch table at boot. Contains full file snapshots and hook-site patches for restore.
---

# Pixel common migref archive 20260930

pixel-common 内核里的 `migref`（order-0 迁移 refcheck 失败归因）诊断代码。因在 `late_initcall` 一次性分配约 128MB ring + 1M 槽 watch 表（约几十 MB），已从内核中移除归档。

Kernel tree:
- `/home/nzzhao/learn_os/pixel/common_my_dec`

Archived state:
- 移除日期：2026-10-12
- 源文件最后改动：`mm/migref.c`、`include/linux/migref.h` 均为 2026-09-15
- 该代码从未提交（untracked）；移除时源仓库 HEAD：`f1ff0167039d`

Files:
- `snapshots/mm-migref.c`：完整实现快照（382 行）
- `snapshots/include-linux-migref.h`：头文件快照（32 行）
- `patches/migref-hook-sites.patch`：4 处挂钩的恢复补丁（pagemap.h ×3 + mm/Makefile ×1）
- `references/inventory.md`：机制 / 资源 / 挂钩点 / 决策历史
- `references/restore.md`：恢复命令

Use policy:
- 正常构建不要应用；仅在专门排查迁移 refcheck 多余引用问题时恢复。
- 恢复即引入约 128MB+ 常驻内核内存，以及 static-key 门控的 per-touch 开销。
- 只跟踪 order-0 folio。

Quick restore:

```bash
cd /home/nzzhao/learn_os/pixel/common_my_dec
cp /home/nzzhao/.agents/skills/archive/pixel-common-migref-20260930/snapshots/mm-migref.c mm/migref.c
cp /home/nzzhao/.agents/skills/archive/pixel-common-migref-20260930/snapshots/include-linux-migref.h include/linux/migref.h
git apply /home/nzzhao/.agents/skills/archive/pixel-common-migref-20260930/patches/migref-hook-sites.patch
```

Read `references/restore.md` before restoring into a tree that has moved forward.

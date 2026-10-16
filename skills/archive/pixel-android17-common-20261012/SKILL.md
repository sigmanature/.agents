---
name: pixel-android17-common-archive-20261012
description: Archived kernel/common work of pixel_android17 (android-mainline 7.1) before repo reset. 21 local commits on top of base 59b735704e0b (user vma/mmap work + the f2fs-large-folio / counters / zram migration with per-commit attribution). Restore from the kept branch tmp-vma-count, the thin bundle, or 21 patches.
---

# pixel_android17 common archive 20261012

pixel_android17 工作区在 2026-10-12 为"清缓存全新编译 + 设备刷机回归定位"做的仓库重置前归档。

Kernel tree:
- `/home/nzzhao/learn_os/pixel_android17/common`（kernel/common 项目）

Archived state:
- 基线（manifest 替换时的 android-mainline 点）：`59b735704e0b`
- 归档分支：`tmp-vma-count` @ `92c6a7bb7dd2`（2026-10-14：折回 f2fs 大页启动修复 + C 组 file_alloc 计数 + zram bypass sysctl 后的新链；含 23 提交）
- 提交数：相对基线 21 个（前 8 个为用户 vma/mmap/uaccess 线工作，后 13 个为 large folio + counters + zram 迁移，见 references/commit-list.txt 与 `.worklog/port_large_folio_checklist.md`）

Files:
- `patches/*.patch`：21 个提交的 format-patch（按序 `git am` 可复原）
- `tmp-vma-count.bundle`：`59b735704e0b..tmp-vma-count` 的 thin bundle
- `references/commit-list.txt`：21 提交清单
- `references/local-refs.txt`：归档时本地分支 refs（含 backup/pre-amend、backup/pre-rebase-final、f2fs-large-folio-port、tmp-vma-count、tmp-vma-uaccess）
- `references/restore.md`：三种复原路径

Use policy:
- 常规构建不要应用；仅在需要回到迁移实验树时复原。
- 复原后必须重新编译并刷机验证才能用于实验。

Quick restore（优先用分支，最快）:

```bash
cd /home/nzzhao/learn_os/pixel_android17/common
git branch -a | grep tmp-vma-count        # 分支通常仍在 .git 里
git switch tmp-vma-count                  # 直接切回
```

若分支已丢：见 `references/restore.md` 的 bundle / patches 路径。

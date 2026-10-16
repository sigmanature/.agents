# common restore

基线：`59b735704e0b`（android-mainline，manifest 替换时的点）
归档分支：`tmp-vma-count` @ `ef92cd3410a7`（21 提交）

## 路径 A：本地分支还在（最快）

```bash
cd /home/nzzhao/learn_os/pixel_android17/common
git branch | grep tmp-vma-count      # 存在则直接切
git switch tmp-vma-count
```

repo sync 不会删除本地分支；只要 .git 未被重克隆，此路径可用。

## 路径 B：thin bundle

```bash
cd /home/nzzhao/learn_os/pixel_android17/common
git bundle verify /home/nzzhao/.agents/skills/archive/pixel-android17-common-20261012/tmp-vma-count.bundle
git fetch /home/nzzhao/.agents/skills/archive/pixel-android17-common-20261012/tmp-vma-count.bundle \
    tmp-vma-count:refs/heads/tmp-vma-count-restored
git switch tmp-vma-count-restored
```

bundle 为 thin 包，需要基线 `59b735704e0b` 在库内（repo sync 的树天然满足）。

## 路径 C：patch 序列

```bash
cd /home/nzzhao/learn_os/pixel_android17/common
git checkout -B restored-$(date +%s) 59b735704e0b
git am /home/nzzhao/.agents/skills/archive/pixel-android17-common-20261012/patches/*.patch
```

## 复原后

1. 重新构建：`cd /home/nzzhao/learn_os/pixel_android17 && bash build_slider.sh`
2. 装机验证后再用于实验
3. 迁移相关文档：`/home/nzzhao/learn_os/pixel_android17/.worklog/port_large_folio_checklist.md`

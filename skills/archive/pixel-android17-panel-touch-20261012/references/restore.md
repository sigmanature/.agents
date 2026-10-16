# panel/touch restore

归档时各项目 HEAD（detached）：
见 `references/head-shas.txt`：

- display: `33e21e5361f905585a9ee22d7e877ffdfba0e9ff`
- touch/common: `6bfec1deb3ca9ca01ed5d3e4fbcbfd32edc7c4ae`
- touch/fts: `85b0e990eb140d7a90e0e8c51fe6ea9c23f18c7b`
- touch/sec: `688a2efeadfb370f8f6f954e5527bf9ff7dcab39`

## 路径 A：patch

```bash
ARC=/home/nzzhao/.agents/skills/archive/pixel-android17-panel-touch-20261012
cd /home/nzzhao/learn_os/pixel_android17
git -C private/google-modules/display      apply --check "$ARC/patches/display.patch" && git -C private/google-modules/display      apply "$ARC/patches/display.patch"
git -C private/google-modules/touch/common apply --check "$ARC/patches/touch-common.patch" && git -C private/google-modules/touch/common apply "$ARC/patches/touch-common.patch"
git -C private/google-modules/touch/fts    apply --check "$ARC/patches/touch-fts.patch" && git -C private/google-modules/touch/fts    apply "$ARC/patches/touch-fts.patch"
git -C private/google-modules/touch/sec    apply --check "$ARC/patches/touch-sec.patch" && git -C private/google-modules/touch/sec    apply "$ARC/patches/touch-sec.patch"
```

若 `apply --check` 因 repo sync 后基线移动而失败，用 `--3way` 或路径 B。

## 路径 B：快照覆盖（最稳）

```bash
ARC=/home/nzzhao/.agents/skills/archive/pixel-android17-panel-touch-20261012
cd /home/nzzhao/learn_os/pixel_android17
for p in display touch/common touch/fts touch/sec; do
  (cd "private/google-modules/$p" && cp -a "$ARC/snapshots/$p/." .)
done
git -C private/google-modules/display status --short
git -C private/google-modules/touch/common status --short
git -C private/google-modules/touch/fts status --short
git -C private/google-modules/touch/sec status --short
```

## 复原后

1. 构建：`cd /home/nzzhao/learn_os/pixel_android17 && bash build_slider.sh`
2. 如需定位启动回归：按项目逐个打回、逐次刷机（display 单独一次、touch 单独一次），观察"大 G 回 bootloader"是否复现。

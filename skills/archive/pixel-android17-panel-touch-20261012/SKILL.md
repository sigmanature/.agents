---
name: pixel-android17-panel-touch-archive-20261012
description: Archived uncommitted drm_bridge API adaptation changes to Pixel 6 vendor display (panel) + touch modules in pixel_android17, captured before repo reset. These convert embedded drm_bridge to pointer + driver_private style (7.1 kernel API), were required to build/fit the vendor modules, and are also boot-regression suspects as they were part of the flashed dist. Restore via per-project patches or file snapshots.
---

# pixel_android17 panel/touch archive 20261012

2026-10-12 仓库重置前，对 `private/google-modules/{display,touch/common,touch/fts,touch/sec}` 四个项目未提交改动的归档（工作区 diff，无本地提交；各项目当时 detached 于记录在案 HEAD）。

性质：**7.1 内核 drm_bridge API 适配族**——
- `struct drm_bridge` 从内嵌改为指针 + 包装结构（`*_panel_bridge`）
- `container_of(bridge, ...)` → `bridge->driver_private`
- `ctx->bridge.dev` → `ctx->bridge->dev`；`drm_bridge_remove(&x)` → `drm_bridge_remove(x)`

这些改动既可能是"在 7.1 上编译 vendor 模块所必需"，也是**刷机启动失败（大 G 回 bootloader）的嫌疑之一**（它们会被编进 dist 并随刷机进入设备）。

Files:
- `patches/display.patch`、`patches/touch-common.patch`、`patches/touch-fts.patch`、`patches/touch-sec.patch`
- `snapshots/<project>/...`：改动文件的完整快照（保持原目录结构）
- `references/head-shas.txt`：各项目归档时 HEAD
- `references/sha256sums.txt`：patch 校验和
- `references/inventory.md`、`references/restore.md`

Use policy:
- 复位排查期间默认不应用；若干净 7.1 构建在 display/touch 报 drm API 编译错误，按需打回对应 patch 后重建。
- 若要定位启动回归：可用"打回一/两个项目 → 构建 → 刷机"逐项二分。

Quick restore:

```bash
cd /home/nzzhao/learn_os/pixel_android17
git -C private/google-modules/display apply \
  /home/nzzhao/.agents/skills/archive/pixel-android17-panel-touch-20261012/patches/display.patch
# 其余同理；或直接拷贝 snapshots 覆盖
```

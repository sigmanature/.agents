# panel/touch inventory（2026-10-12 归档）

四个项目均为工作区未提交改动（detached HEAD，无本地提交）。

## display（private/google-modules/display）6 文件 34+/17-

- `samsung/panel/panel-samsung-drv.h`：`struct drm_bridge bridge` → `struct drm_bridge *bridge`
- `samsung/panel/panel-samsung-drv.c`(±40)：`container_of(bridge, exynos_panel, bridge)` → `bridge->driver_private`；`ctx->bridge.dev`→`ctx->bridge->dev`；`drm_bridge_remove(&ctx->bridge)`→`drm_bridge_remove(ctx->bridge)`；bridge 分配/注册配套改动
- `samsung/exynos_drm_dsim.c`：`container_of(bridge, panel, bridge)` → `bridge->driver_private`
- `samsung/panel/panel-boe-nt37290.c`、`panel-samsung-s6e3hc3-c10.c`、`panel-samsung-s6e3hc4.c`：`ctx->bridge.dev` → `ctx->bridge->dev`

## touch/common 2 文件 29+/16-

- `goog_touch_interface.c`：新增 `struct goog_panel_bridge { struct drm_bridge bridge; }`；3 处 `container_of` → `bridge->driver_private`；注册/注销适配
- `goog_touch_interface.h`：结构成员调整（panel_bridge 变指针族）

## touch/fts 4 文件 47+/26-

- `fst2/fts.c`、`ftm5/fts.c`：新增 `struct fts_panel_bridge`；`container_of` → `driver_private`；register/unregister_panel_bridge 适配
- `fst2/fts.h`、`ftm5/fts.h`：成员类型调整

## touch/sec 2 文件 24+/12-

- `sec_ts.c`：新增 `struct sec_panel_bridge`；`container_of` → `driver_private`；`unregister_panel_bridge(&ts->panel_bridge)` → `(ts->panel_bridge)`
- `sec_ts.h`：成员类型调整

## 判断

以上均为 **7.1 drm_bridge API 形态适配**（bridge 指针化 + driver_private）。两种可能：
1. 在 7.1 上编译这些 vendor 模块的**必需适配**（若干净树构建报 drm API 错误，需要打回）；
2. 或包含未被验证的实验性改动 → 启动回归嫌疑（这些模块在 dist 里、随刷机进设备）。
复位实验（干净 7.1 构建 + 刷机）可以区分这两者。

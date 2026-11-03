---
name: pixel6-kernel-flash
description: "Pixel 6 / 6 Pro (oriole/raven) 内核分档刷机：只改内核刷 boot.img；只改 zram/zsmalloc 等模块刷 vendor_boot:dlkm initramfs.img；改 CONFIG_FUNCTION_TRACER 等大型编译选项刷 boot + dtbo + vendor_boot:dlkm(--dtb dtb.img) + vendor_dlkm。Use when flashing AOSP/GKI kernel builds with fastboot on Pixel 6, choosing which partitions to reflash after kernel/module/config changes, or preserving Magisk root in vendor_boot fragment 00."
---

# Pixel 6 刷内核：按改动分三档

## 设备与内核树对应（可更新条目）

| 内核树 | dist | 设备 build ID | 序列号 |
|---|---|---|---|
| `/home/nzzhao/learn_os/pixel`（6.18） | `/home/nzzhao/learn_os/pixel/out/workspaces/slider_my_dec/out/slider/dist` | `BP4A.*` | `21121FDF600C4G` |
| `/home/nzzhao/learn_os/pixel_android17`（7.1） | `/home/nzzhao/learn_os/pixel_android17/out/slider/dist` | `CP2A.*` / `CP3A.*` | `1A071FDF600053`、`18281FDF6007HB` |

换设备或设备升级 build 后改这张表；脚本里的 `warn_build_mismatch` 两行前缀也同步改。
脚本按 dist 路径判断内核树，build id 不匹配时给 WARN，不阻断（仍允许刻意测试）。
刷之前先按这张表选好 `(dist, serial)` 组合，不同内核树的 dist 不要混用。

## 规则

| 改了什么 | 刷什么 |
|---|---|
| 只改内核代码（.config、模块、DTS 都没动） | `boot.img` |
| 只改 zram / zsmalloc 等 `=m` 模块 | `vendor_boot:dlkm initramfs.img` |
| 改大型编译选项（如 `CONFIG_FUNCTION_TRACER`）或 ABI 级改动 | `boot.img` + `dtbo.img` + `--dtb dtb.img vendor_boot:dlkm initramfs.img`，重启 fastbootd 后 + `vendor_dlkm.img` |

zram 这类模块打包在 `initramfs.img` 里，早启动加载，所以只刷 `vendor_boot:dlkm`。
可用 `lz4 -l -d initramfs.img | cpio -t | grep zram` 确认；`vendor_dlkm.modules.load`
里没有 zram。

## 脚本

`/home/nzzhao/.agents/skills/pixel6-kernel-flash/scripts/flash_pixel6.sh`

```bash
SKILL=/home/nzzhao/.agents/skills/pixel6-kernel-flash
DIST=/home/nzzhao/learn_os/pixel_android17/out/slider/dist
S=18281FDF6007HB

"$SKILL/scripts/flash_pixel6.sh" kernel "$DIST" "$S"   # 只刷 boot.img
"$SKILL/scripts/flash_pixel6.sh" module "$DIST" "$S"   # 只刷 vendor_boot:dlkm
"$SKILL/scripts/flash_pixel6.sh" full   "$DIST" "$S"   # 全量四件套
```

序列号必须显式给出，脚本不再自动选设备；本机常挂 3 台，刷错代价很高。

## 手工命令

只改内核：

```bash
adb -s "$S" reboot bootloader
fastboot -s "$S" flash boot "$DIST/boot.img"
fastboot -s "$S" reboot
```

只改 zram 模块：

```bash
adb -s "$S" reboot bootloader
fastboot -s "$S" flash vendor_boot:dlkm "$DIST/initramfs.img"
fastboot -s "$S" reboot
```

大型编译选项 / ABI 变化：

```bash
adb -s "$S" reboot bootloader
fastboot -s "$S" flash boot "$DIST/boot.img"
fastboot -s "$S" flash dtbo "$DIST/dtbo.img"
fastboot -s "$S" flash --dtb "$DIST/dtb.img" vendor_boot:dlkm "$DIST/initramfs.img"
fastboot -s "$S" reboot fastboot
fastboot -s "$S" flash vendor_dlkm "$DIST/vendor_dlkm.img"
fastboot -s "$S" reboot
```

## 铁律

1. 不要刷整个 `vendor_boot.img`。会覆盖 fragment 00（Magisk root）和 dlkm。
2. 不要用 `vendor_boot:default`，可能把 dlkm 丢掉。
3. 不要加 `fastboot -w`。
4. `fastboot oem disable-verification` 只在 factory/OTA 整包刷机后执行一次。
5. `boot`、`dtbo`、`vendor_boot:dlkm` 在 bootloader 刷；`vendor_dlkm` 必须进 fastbootd 刷。
6. 每次都显式带 `-s <serial>`，不管当前连了几台设备。
7. 内核和模块要来自同一次构建，跨批混刷会导致模块加载失败。

## 刷后验证

```bash
S=<serial>
adb -s "$S" wait-for-device
adb -s "$S" shell getprop sys.boot_completed          # 1
adb -s "$S" shell uname -r
adb -s "$S" shell 'test -d /sys/module/zram && echo zram-loaded'
adb -s "$S" shell "su -c 'dmesg | grep -E \"disagrees about version|Unknown symbol\"'"
adb -s "$S" shell 'su -c id'                          # uid=0(root)，root 还在
```

## 常见故障

| 症状 | 处理 |
|---|---|
| 刷完停在 bootloader | 重刷同批 `boot.img`；仍失败 `fastboot --set-active=<另一slot>` 回退，再不行 factory `flash-all.sh` |
| 能开机但 zram 没加载 | 重刷同批 `vendor_boot:dlkm initramfs.img`，确认 `uname -r` 与模块 vermagic 一致 |
| `vendor_dlkm` 刷不进去 | 还在 bootloader，先 `fastboot reboot fastboot` |
| `reboot fastboot` 又回 bootloader | verification 没关；factory 刷机后执行过 `fastboot oem disable-verification` |
| 找不到 `vendor_boot:dlkm` | fastboot 太旧（需 platform-tools 36+），或误在 fastbootd 刷 |
| Magisk 丢了 | 误刷了整个 `vendor_boot.img`，按 `pixel6-vendorboot-magisk-root` 重建 fragment 00 |
| 重编后仍起不来 | 删 Bazel 缓存 `rm -rf out/bazel out/cache` 后重编 |

## 资料

- 构建与首次刷入：`/home/nzzhao/learn_os/pixel_android17/pixel6刷入7.1内核指南.md`
- Magisk / fragment 00：`/home/nzzhao/.agents/skills/pixel6-vendorboot-magisk-root/SKILL.md`

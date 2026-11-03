#!/usr/bin/env bash
# Pixel 6 (oriole/raven) 分档刷内核。
# 用法: flash_pixel6.sh <kernel|module|full> <dist> <serial>
set -euo pipefail

usage() {
  cat <<'EOF'
用法: flash_pixel6.sh <kernel|module|full> <dist> <serial>

  kernel  只刷 boot.img
  module  只刷 vendor_boot:dlkm initramfs.img（zram/zsmalloc 等）
  full    boot + dtbo + --dtb dtb.img vendor_boot:dlkm + vendor_dlkm

serial 必须显式给出，不自动选择设备。
EOF
}

[[ $# -eq 3 ]] || { usage; exit 1; }

TIER=$1
DIST=${2%/}
SERIAL=$3

case "$TIER" in
  kernel|module|full) ;;
  *) usage; exit 1 ;;
esac

[[ -d "$DIST" ]] || { echo "dist 不存在: $DIST" >&2; exit 1; }

need() {
  [[ -f "$DIST/$1" ]] || { echo "缺少文件: $DIST/$1" >&2; exit 1; }
}

need boot.img
if [[ "$TIER" == module || "$TIER" == full ]]; then need initramfs.img; fi
if [[ "$TIER" == full ]]; then
  need dtbo.img
  need dtb.img
  need vendor_dlkm.img
fi

adb_() { adb -s "$SERIAL" "$@"; }
fb()   { fastboot -s "$SERIAL" "$@"; }

connected_devices() {
  {
    adb devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }'
    fastboot devices 2>/dev/null | awk '{ print $1 }'
  } | sort -u
}

connected_devices | grep -qx "$SERIAL" || {
  echo "设备 $SERIAL 不在 adb/fastboot 列表；当前: $(connected_devices | paste -sd' ' -)" >&2
  exit 1
}

# 设备与内核树的 build id 对应关系（可更新条目，见 SKILL.md）。
warn_build_mismatch() {
  local expect id
  case "$DIST" in
    */pixel_android17/*) expect="CP2A/CP3A" ;;
    */learn_os/pixel/*)  expect="BP4A" ;;
    *) return 0 ;;
  esac
  id=$(adb_ shell getprop ro.build.id 2>/dev/null | tr -d '\r' | head -n 1)
  [[ -n "$id" ]] || return 0
  case "$expect:$id" in
    CP2A/CP3A:CP2A*|CP2A/CP3A:CP3A*|BP4A:BP4A*) ;;
    *) echo "WARN: dist 属于 $expect 设备，但 $SERIAL 的 build id 是 $id" >&2 ;;
  esac
}

warn_build_mismatch

fb_mode() {
  fb getvar is-userspace 2>&1 | sed -n 's/^.*is-userspace: //p' | head -n 1
}

wait_mode() {
  local want=$1 i
  for i in $(seq 1 60); do
    [[ "$(fb_mode)" == "$want" ]] && return 0
    sleep 2
  done
  return 1
}

# 先回 bootloader；fastbootd 不能刷 boot/dtbo/vendor_boot。
if adb_ get-state 2>/dev/null | grep -q '^device$'; then
  adb_ reboot bootloader
  sleep 2
elif [[ "$(fb_mode)" == fastbootd ]]; then
  fb reboot bootloader
  sleep 2
fi

wait_mode no || {
  echo "设备未进入 bootloader（当前 is-userspace=$(fb_mode)）" >&2
  exit 1
}

run() {
  echo "+ fastboot -s $SERIAL $*"
  fb "$@"
}

case "$TIER" in
  kernel)
    run flash boot "$DIST/boot.img"
    ;;
  module)
    run flash vendor_boot:dlkm "$DIST/initramfs.img"
    ;;
  full)
    run flash boot "$DIST/boot.img"
    run flash dtbo "$DIST/dtbo.img"
    run flash --dtb "$DIST/dtb.img" vendor_boot:dlkm "$DIST/initramfs.img"

    echo "+ fastboot -s $SERIAL reboot fastboot"
    fb reboot fastboot
    wait_mode yes || { echo "未进入 fastbootd，vendor_dlkm 未刷" >&2; exit 1; }
    run flash vendor_dlkm "$DIST/vendor_dlkm.img"
    ;;
esac

echo "+ fastboot -s $SERIAL reboot"
fb reboot
echo "完成。刷后自检: adb -s $SERIAL shell getprop sys.boot_completed"

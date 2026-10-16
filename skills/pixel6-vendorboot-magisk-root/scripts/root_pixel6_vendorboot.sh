#!/usr/bin/env bash
# Pixel 6 vendor_boot fragment00 Magisk root - one-shot full pipeline
# Usage: ./root_pixel6_vendorboot.sh <serial>
# Pipeline (6 stages): precheck -> fetch device's own vendor_boot ->
#   unpack -> patch fragment00 -> flash vendor_boot: (dlkm untouched) ->
#   reboot + verify root (auto install Magisk app, guide su grant)
# Optional env overrides (relative paths are resolved against this script's dir):
#   MAGISK_DIR=./magi_extract        (default: scripts/magi_extract)
#   UNPACK_TOOL=./unpack_bootimg.py  (default: scripts/unpack_bootimg.py)

set -u -o pipefail

SERIAL="${1:-}"
if [ -z "$SERIAL" ]; then
  echo "usage: $0 <serial>" >&2
  exit 1
fi

SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_DIR="$(cd "$SCRIPTS_DIR/.." && pwd)"
MAGISK_DIR="${MAGISK_DIR:-$SCRIPTS_DIR/magi_extract}"
UNPACK_TOOL="${UNPACK_TOOL:-$SCRIPTS_DIR/unpack_bootimg.py}"

TS="$(date +%Y%m%d_%H%M%S)"
RUN="/home/nzzhao/learn_os/event_layer/pixel6_magisk_${SERIAL}_${TS}"
LOG="$RUN/run.log"
mkdir -p "$RUN"

say()  { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }
die()  { say "FATAL: $*"; exit 1; }
run()  { say ">> $*"; "$@" 2>&1 | tee -a "$LOG"; return "${PIPESTATUS[0]}"; }

wait_fastboot() {
  for _ in $(seq 1 60); do
    fastboot devices | grep -q "^${SERIAL}[[:space:]]" && return 0
    sleep 1
  done
  return 1
}

wait_boot_completed() {
  for _ in $(seq 1 60); do
    V="$(adb -s "$SERIAL" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r\n')"
    [ "$V" = "1" ] && return 0
    sleep 5
  done
  return 1
}

say "=== Pixel 6 vendor_boot Magisk root pipeline ==="
say "serial=$SERIAL run=$RUN magisk_dir=$MAGISK_DIR"

# ---------- stage 1: precheck ----------
say "== [1/6] precheck =="
for t in adb fastboot python3 lz4 xz; do command -v "$t" >/dev/null || die "missing host tool: $t"; done
[ -f "$UNPACK_TOOL" ] || die "unpack tool not found: $UNPACK_TOOL"
[ -f "$SKILL_DIR/scripts/unpack_vendor_boot.py" ] || die "missing skill script unpack_vendor_boot.py"
[ -f "$SKILL_DIR/scripts/patch_vendor_ramdisk00_magisk.py" ] || die "missing skill script patch_vendor_ramdisk00_magisk.py"
for f in magiskboot magiskinit magisk64.xz init-ld.xz stub.xz stub.apk; do
  [ -e "$MAGISK_DIR/$f" ] || die "missing magisk artifact: $MAGISK_DIR/$f"
done

MODE=unknown
if adb -s "$SERIAL" get-state >/dev/null 2>&1; then
  MODE=adb
  SLOT="$(adb -s "$SERIAL" shell getprop ro.boot.slot_suffix | tr -d '\r\n')"
  VBSTATE="$(adb -s "$SERIAL" shell getprop ro.boot.verifiedbootstate | tr -d '\r\n')"
  say "current slot=$SLOT verifiedbootstate=$VBSTATE (need orange)"
  [ "$VBSTATE" = "orange" ] || die "bootloader not unlocked (orange), aborting"
elif fastboot devices | grep -q "^${SERIAL}[[:space:]]"; then
  MODE=fastboot
  SLOT="$(fastboot -s "$SERIAL" getvar current-slot 2>/dev/null | tr -d '\r' | awk '/current-slot/{print $NF}')"
  [ -n "$SLOT" ] && SLOT="_$SLOT"
  say "serial $SERIAL already in fastboot mode (resume), slot=$SLOT"
else
  die "serial $SERIAL not reachable via adb or fastboot"
fi

# ---------- stage 2: reboot to bootloader, fetch device's own vendor_boot ----------
say "== [2/6] reboot to bootloader + fetch vendor_boot =="
if [ "$MODE" = adb ]; then
  run adb -s "$SERIAL" reboot bootloader || die "adb reboot bootloader failed"
fi
wait_fastboot || die "device never appeared in fastboot"
# Use the base partition name; the bootloader resolves it to the current slot.
# A slot-suffixed name (e.g. vendor_boota) can make the bootloader return
# partition-size 0 and fail fetch (seen on 1A071FDF600053, 2026-08-20).
VB_PART="vendor_boot"
say "fetching $VB_PART (device's own image, bootloader resolves current slot ${SLOT:-_a/_b})"
run fastboot -s "$SERIAL" fetch "$VB_PART" "$RUN/vendor_boot.img" || die "fastboot fetch failed"
[ -s "$RUN/vendor_boot.img" ] || die "fetched vendor_boot.img is empty"
say "fetched: $(stat -c %s "$RUN/vendor_boot.img") bytes, sha256=$(sha256sum "$RUN/vendor_boot.img" | cut -d' ' -f1)"

# ---------- stage 3: unpack ----------
say "== [3/6] unpack vendor_boot =="
run python3 "$SKILL_DIR/scripts/unpack_vendor_boot.py" \
  --vendor-boot "$RUN/vendor_boot.img" \
  --out "$RUN/out_vendor_boot" \
  --unpack-tool "$UNPACK_TOOL" || die "unpack failed"

BYNAME="$RUN/out_vendor_boot/vendor-ramdisk-by-name"
[ -e "$BYNAME/ramdisk_" ] || die "fragment ramdisk_ (main) not found in unpacked output"
[ -e "$BYNAME/ramdisk_dlkm" ] && say "dlkm fragment present: $(readlink "$BYNAME/ramdisk_dlkm") (will stay untouched)"
sha256sum "$RUN/out_vendor_boot"/vendor_ramdisk* 2>/dev/null | tee -a "$LOG" > "$RUN/sha256_original.txt"

# ---------- stage 4: patch fragment00 with magisk ----------
say "== [4/6] patch main ramdisk (fragment00) with Magisk =="
run python3 "$SKILL_DIR/scripts/patch_vendor_ramdisk00_magisk.py" \
  --vendor-boot-out "$RUN/out_vendor_boot" \
  --magisk-dir "$MAGISK_DIR" \
  --out "$RUN/out_magisk" || die "magisk patch failed"
[ -s "$RUN/out_magisk/vendor_ramdisk.magisk.lz4" ] || die "patched lz4 missing"
say "patched: $(stat -c %s "$RUN/out_magisk/vendor_ramdisk.magisk.lz4") bytes, sha256=$(sha256sum "$RUN/out_magisk/vendor_ramdisk.magisk.lz4" | cut -d' ' -f1)"

# ---------- stage 5: flash only the main ramdisk fragment ----------
say "== [5/6] flash vendor_boot: (main fragment only) =="
run fastboot -s "$SERIAL" flash vendor_boot: "$RUN/out_magisk/vendor_ramdisk.magisk.lz4" || die "flash failed"
run fastboot -s "$SERIAL" reboot || say "fastboot reboot rc=$? (device may reboot anyway)"

# ---------- stage 6: wait boot + verify root ----------
say "== [6/6] reboot, wait boot, verify root =="
adb -s "$SERIAL" wait-for-device || die "device never came back on adb"
wait_boot_completed || die "sys.boot_completed not seen within 300s"
say "boot completed"

say "-- magiskd process --"
adb -s "$SERIAL" shell ps -A | grep magiskd | tee -a "$LOG" || die "magiskd NOT running"
say "-- /debug_ramdisk/su probe --"
adb -s "$SERIAL" shell ls /debug_ramdisk/su 2>&1 | tee -a "$LOG" || true

say "-- magisk app install (if missing) --"
if ! adb -s "$SERIAL" shell pm list packages 2>/dev/null | grep -q topjohnwu; then
  APK="$(ls "$MAGISK_DIR"/Magisk-*.apk 2>/dev/null | head -1)"
  if [ -n "$APK" ]; then
    run adb -s "$SERIAL" install -r "$APK" || say "app install failed (non-fatal)"
  else
    say "no Magisk apk found in $MAGISK_DIR (non-fatal)"
  fi
else
  say "magisk app already installed"
fi

say "-- su -c id --"
SU_OUT="$(adb -s "$SERIAL" shell /debug_ramdisk/su -c id 2>&1 | tr -d '\r')"
echo "$SU_OUT" | tee -a "$LOG"
case "$SU_OUT" in
  *uid=0*)
    say "ROOT OK"
    ;;
  *)
    say "ROOT PENDING: su exists but not yet granted."
    say "Manual step on device: wake screen -> open Magisk app -> Superuser tab ->"
    say "grant Shell, then confirm: adb -s $SERIAL shell /debug_ramdisk/su -c id"
    ;;
esac

say "=== done. artifacts in: $RUN (log: $LOG) ==="

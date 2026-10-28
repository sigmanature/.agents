#!/usr/bin/env bash
# Host wrapper: disable MagiskSU logging, reboot, verify no helper appears.
# usage: adb_magisk_su_off.sh <serial>
set -euo pipefail

SERIAL=${1:?usage: $0 <serial>}
DEV=/data/local/tmp
HERE=$(cd "$(dirname "$0")" && pwd)

adb -s "$SERIAL" push "$HERE/magisk_su_logging.sh" "$DEV/magisk_su_logging.sh" >/dev/null
adb -s "$SERIAL" push "$HERE/check_magisk_su_helpers.sh" "$DEV/check_magisk_su_helpers.sh" >/dev/null
adb -s "$SERIAL" shell "chmod 755 $DEV/magisk_su_logging.sh $DEV/check_magisk_su_helpers.sh"

echo "== before =="
adb -s "$SERIAL" shell "sh $DEV/check_magisk_su_helpers.sh" || true

echo "== disable =="
adb -s "$SERIAL" shell 'su -c "sh /data/local/tmp/magisk_su_logging.sh off"'

echo "== reboot =="
adb -s "$SERIAL" reboot
adb -s "$SERIAL" wait-for-device

for _ in $(seq 1 60); do
    b=$(adb -s "$SERIAL" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')
    [ "$b" = "1" ] && break
    sleep 3
done

echo "== after boot =="
adb -s "$SERIAL" shell 'su -c id' >/dev/null
sleep 2
adb -s "$SERIAL" shell "sh $DEV/check_magisk_su_helpers.sh"
echo "OK: MagiskSU logging/notification off and no helper accumulated"

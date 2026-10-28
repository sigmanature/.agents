#!/system/bin/sh
# MagiskSU logging/notification control.
# usage: magisk_su_logging.sh status|off|on
set -u

[ "$(id -u)" = "0" ] || { echo "ERROR: need root" >&2; exit 1; }

case "${1:-status}" in
    status)
        magisk --sqlite "SELECT uid,policy,until,logging,notification FROM policies;"
        ;;
    off)
        magisk --sqlite "UPDATE policies SET logging=0, notification=0;"
        echo "magisk_su_logging=off; reboot is required for magiskd to reload policies"
        ;;
    on)
        magisk --sqlite "UPDATE policies SET logging=1, notification=1;"
        echo "magisk_su_logging=on; reboot is required"
        ;;
    *)
        echo "usage: $0 status|off|on" >&2
        exit 2
        ;;
esac

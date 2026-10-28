#!/system/bin/sh
# Count stuck MagiskSU logging helpers. Safe as non-root shell.
# Exit 0 only when count is 0.
set -u

count=$(ps -A -o ARGS 2>/dev/null \
    | grep 'com.android.commands.am.Am start -p com.topjohnwu.magisk' \
    | grep -v grep \
    | grep -v check_magisk_su_helpers \
    | wc -l | tr -d ' ')
loadavg=$(cat /proc/loadavg 2>/dev/null || true)

echo "magisk_su_helpers=$count"
echo "loadavg=$loadavg"

[ "$count" -eq 0 ]

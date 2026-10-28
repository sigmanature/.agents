#!/system/bin/sh
# Kill stuck MagiskSU logging helpers (root). Run only after logging is off,
# otherwise new helpers will be spawned by future su commands.
set -u

[ "$(id -u)" = "0" ] || { echo "ERROR: need root" >&2; exit 1; }

ps -A -o PID,ARGS 2>/dev/null \
    | grep 'com.android.commands.am.Am start -p com.topjohnwu.magisk' \
    | grep -v grep \
    | grep -v kill_magisk_su_helpers \
    | awk '{print $1}' \
    | while read -r pid; do
        [ -n "$pid" ] && kill -9 "$pid" 2>/dev/null || true
      done

sleep 1
left=$(ps -A -o ARGS 2>/dev/null \
    | grep 'com.android.commands.am.Am start -p com.topjohnwu.magisk' \
    | grep -v grep \
    | grep -v kill_magisk_su_helpers \
    | wc -l | tr -d ' ')
echo "magisk_su_helpers=$left"

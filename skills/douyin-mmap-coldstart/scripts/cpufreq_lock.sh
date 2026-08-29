#!/system/bin/sh
# lock all cores' frequency to cpuinfo_max_freq via custom node
# /sys/devices/system/cpu/cpuN/cpufreq/global_freq_lock
# Usage: cpufreq_lock.sh <enable|disable>   (runs as root: su -c)
#   enable : write cpuinfo_max_freq per CPU, verify read-back
#   disable: write 0 per CPU (idempotent)

CPU_LIST=${CPU_LIST:-0,1,2,3,4,5,6,7}
set_locked=0
for n in $(echo "$CPU_LIST" | tr ',' ' '); do
  NODE=/sys/devices/system/cpu/cpu$n/cpufreq/global_freq_lock
  [ -w "$NODE" ] || continue
  if [ "$1" = "enable" ]; then
    MAX=$(cat "/sys/devices/system/cpu/cpu$n/cpufreq/cpuinfo_max_freq")
    echo "$MAX" > "$NODE" || continue
    GOT=$(cat "$NODE")
    if [ "$GOT" = "$MAX" ]; then
      echo "cpu$n locked=$GOT kHz"
      set_locked=1
    else
      echo "cpu$n LOCK MISMATCH got=$GOT want=$MAX"
    fi
  else
    echo 0 > "$NODE"
    echo "cpu$n unlocked=$(cat "$NODE")"
  fi
done
[ "$1" = "enable" ] && [ "$set_locked" = "1" ] && exit 0
[ "$1" = "enable" ] && exit 1
exit 0

#!/bin/bash
# One run (auto run-id = timestamp): lock cpufreq -> storm 8 apps (15ms
# cadence) -> douyin LAST (am start -W) -> captures (perfetto + ftrace stack
# instance + simpleperf douyin-only + dstate sampler) for CAPTURE_S from
# douyin pid -> kill douyin -> evict its page cache with EVICT_APPS.
# Usage: env ROOTDIR=... run_round.sh
set -u

ROOTDIR=${ROOTDIR:-$(dirname "$0")}
source "$ROOTDIR/config.env"
RID=$(date +%Y%m%d_%H%M%S)
RDIR=$ROOTDIR/results/$RID
mkdir -p "$RDIR"

log(){ echo "[$RID $(date +%H:%M:%S)] $*" | tee -a "$ROOTDIR/logs/driver.log"; }

MSTACK=/sys/kernel/tracing/instances/mmstack/trace_marker
MAIN_MARK=/sys/kernel/tracing/trace_marker
marker(){
  # write marker to BOTH rings: instance (rawlog) and main (perfetto)
  adb shell "su -c 'echo $1 > $MSTACK; echo $1 > $MAIN_MARK'" 2>/dev/null
}

FT_PIPE=""
DS_PID=""
SP_PID=""
SEQ_PID=""
cleanup(){
  log "cleanup: stopping helpers"
  [ -n "$FT_PIPE" ] && kill "$FT_PIPE" 2>/dev/null
  [ -n "$DS_PID" ] && kill "$DS_PID" 2>/dev/null
  if [ -n "$SP_PID" ]; then
    kill -TERM "$SP_PID" 2>/dev/null; sleep 3; kill -KILL "$SP_PID" 2>/dev/null
  fi
  [ -n "$SEQ_PID" ] && kill "$SEQ_PID" 2>/dev/null
  adb shell "su -c '/data/local/tmp/ftrace_stack_setup.sh disable'" >/dev/null 2>&1
  adb shell "su -c '/data/local/tmp/cpufreq_lock.sh disable'" >/dev/null 2>&1
  adb shell "su -c 'pkill -f perfetto'" >/dev/null 2>&1
}
trap cleanup EXIT

vmstat_snapshot(){
  # allocstall_* and pgscan_direct_* tell us if direct reclaim (alloc stall)
  # is triggered during the window
  adb shell "su -c 'cat /proc/vmstat'" 2>/dev/null | \
    egrep "allocstall_|pgscan_direct_|pgmajfault" | tr '\n' ' '
}

log "== RUN $RID begin =="
log "meminfo baseline: $(adb shell cat /proc/meminfo | egrep 'MemFree|^Cached' | tr '\n' ' ')"
VMS_BEFORE=$(vmstat_snapshot)
log "vmstat before: $VMS_BEFORE"

log "force-stop ALL apps (storm + douyin + evict) for clean baseline"
PKGS=""
for e in $STORM_APPS $EVICT_APPS; do PKGS="$PKGS ${e%%/*}"; done
PKGS="$PKGS $DOUYIN_PKG"
adb shell "for p in $PKGS; do am force-stop \$p; done"
sleep "$SETTLE_S"

log "lock cpufreq to max (global_freq_lock, all cores)"
adb push "$ROOTDIR/cpufreq_lock.sh" /data/local/tmp/cpufreq_lock.sh >/dev/null
adb shell "su -c 'chmod 755 /data/local/tmp/cpufreq_lock.sh'"
adb shell "su -c 'CPU_LIST=$CPU_LIST /data/local/tmp/cpufreq_lock.sh enable'" | tee "$RDIR/cpufreq_lock.txt"

log "push helpers+config"
adb push "$ROOTDIR/perfetto_round.cfg.txt" /data/local/tmp/p.cfg >/dev/null
adb push "$ROOTDIR/ftrace_stack_setup.sh" /data/local/tmp/ftrace_stack_setup.sh >/dev/null
adb shell "su -c 'chmod 755 /data/local/tmp/ftrace_stack_setup.sh'"
adb shell "su -c 'mkdir -p /data/misc/perfetto-configs /data/misc/perfetto-traces; cp /data/local/tmp/p.cfg /data/misc/perfetto-configs/p.cfg; chmod 644 /data/misc/perfetto-configs/p.cfg'"

log "start ftrace stack window (instance mmstack, BEFORE storm)"
adb shell "su -c '/data/local/tmp/ftrace_stack_setup.sh enable'"
adb shell "su -c 'cat /sys/kernel/tracing/instances/mmstack/trace_pipe'" > "$ROOTDIR/ftrace/$RID.rawlog" 2>/dev/null &
FT_PIPE=$!
sleep 1

log "start perfetto (shell user, BEFORE storm)"
adb shell "perfetto --txt --background -c /data/misc/perfetto-configs/p.cfg -o /data/misc/perfetto-traces/$RID.pftrace"
sleep 1

N_STORM=$(echo $STORM_APPS | wc -w)
log "launch sequence: ${N_STORM} storm apps @${STORM_STEP_S}s cadence, douyin LAST"
marker "C|1|S_SEQ_START"
adb shell "for e in $STORM_APPS; do am start -n \"\$e\" >/dev/null 2>&1 & sleep $STORM_STEP_S; done; wait" &
sleep 1
marker "C|1|S_AM_AWEME"
timeout 30 adb shell "am start -W -n \"$DOUYIN_ENTRY\"" > "$RDIR/coldstart.txt" 2>&1 &
SEQ_PID=$!

log "poll douyin pid (max 30s)"
DYPID=""
for i in $(seq 1 150); do
  DYPID=$(adb shell pidof "$DOUYIN_PKG" 2>/dev/null | tr -d '\r')
  [ -n "$DYPID" ] && break
  sleep 0.2
done
if [ -z "$DYPID" ]; then
  log "ERROR: douyin pid not found"; exit 1
fi
log "douyin pid=$DYPID"

T_PID=$(date +%s%3N)
END_MS=$((T_PID + CAPTURE_S * 1000))

log "start dstate sampler (hz=$DSTATE_HZ, ${CAPTURE_S}s)"
SAMP=$((CAPTURE_S * DSTATE_HZ))
DSTATE_DEV=$ROOTDIR/dstate/$RID.tsv
adb shell "su -c 'for i in \$(seq 1 $SAMP); do
  ts=\$(date +%s.%N)
  ps -T -o TID=,STAT=,WCHAN= -p $DYPID 2>/dev/null | while read -r tid st wc; do
    echo \"\$i \$ts \$tid \${st:0:1} \$wc\"
  done
  sleep 0.2
done'" > "$DSTATE_DEV" &
DS_PID=$!

if [ -n "${DOUYIN_AFFINITY:-}" ]; then
  # app often stays in /background cpuset (0-3) on this device; promote to
  # top-app repeatedly so affinity to big cores is allowed. printf with \n
  # mandatory for cgroup.procs.
  for try in 1 2 3 4; do
    adb shell "su -c 'printf \"%s\\n\" $DYPID > /dev/cpuset/top-app/cgroup.procs' 2>/dev/null; cat /proc/$DYPID/cpuset" 2>/dev/null | tr -d '\r' | tr -d ' \t' | grep -q '^/top-app$' && break
    sleep 2
  done
  CPUSET=$(adb shell "su -c 'cat /proc/$DYPID/cpuset'" 2>/dev/null | tr -d '\r')
  log "douyin cpuset after promote: $CPUSET"
  log "bind douyin threads to affinity ${DOUYIN_AFFINITY} (pass1 early)"
  adb shell "su -c 'for t in /proc/$DYPID/task/*; do taskset -p $DOUYIN_AFFINITY \${t##*/}; done'" >/dev/null 2>&1
  # cpuset may move app again shortly after launch; re-bind once it settles
  sleep 3
  log "bind douyin threads to affinity ${DOUYIN_AFFINITY} (pass2 after cpuset settle)"
  adb shell "su -c 'for t in /proc/$DYPID/task/*; do taskset -p $DOUYIN_AFFINITY \${t##*/}; done'" >/dev/null 2>&1
  AFF=$(adb shell "su -c 'grep Cpus_allowed_list /proc/$DYPID/status'" 2>/dev/null | tr -d '\r')
  log "douyin main Cpus_allowed_list: $AFF"
fi

if [ -n "$DYPID" ]; then
  log "start simpleperf (douyin pid=$DYPID, su mode, offcpu, ${CAPTURE_S}s)"
  adb shell "su -c 'simpleperf record -o /data/local/tmp/${RID}_douyin.data -e cpu-clock -g --call-graph $SIMPLEPERF_CG --trace-offcpu --duration $CAPTURE_S -p $DYPID 2> /data/local/tmp/simpleperf_${RID}.err'" >/dev/null 2>&1 &
  SP_PID=$!
fi

log "wait am start -W (cold start) to finish"
wait "$SEQ_PID" 2>/dev/null; SEQ_PID=""
marker "C|1|S_AM_AWEME_DONE"
LAUNCH_STATE=$(awk '/LaunchState/{print $2}' "$RDIR/coldstart.txt")
TOTALTIME=$(awk '/TotalTime/{print $2}' "$RDIR/coldstart.txt")
DISP=$(adb logcat -d -v time | grep "Displayed" | tail -1 | python3 -c "
import sys, re
s = sys.stdin.read()
m = re.search(r'\+(\d+)(?:s(\d+)ms|ms)', s)
print(int(m.group(1)) * 1000 + int(m.group(2)) if m.group(2) else int(m.group(1)) if m else '')" | tr -d '\r')
CS_SRC="am_w_total"
if [ -z "$TOTALTIME" ]; then
  if [ -n "$DISP" ]; then
    TOTALTIME="$DISP"; CS_SRC="displayed"
    log "douyin am LaunchState=${LAUNCH_STATE:-unknown} -> using logcat Displayed=${DISP}ms (src=displayed)"
  else
    CS_SRC="invalid"
    log "douyin am LaunchState=${LAUNCH_STATE:-unknown} NO_TotalTime NO_Displayed -> round cold start INVALID"
  fi
else
  if [ -n "$DISP" ]; then CS_SRC="am_w_total+displayed"; fi
  log "douyin am LaunchState=$LAUNCH_STATE TotalTime=${TOTALTIME}ms Displayed=${DISP}ms (src=$CS_SRC)"
fi
echo "state=${LAUNCH_STATE:-unknown} src=$CS_SRC value_ms=$TOTALTIME displayed_ms=$DISP" > "$RDIR/coldstart_meta.txt"

NOW_MS=$(date +%s%3N)
REMAIN_MS=$((END_MS - NOW_MS))
if [ "$REMAIN_MS" -gt 0 ]; then
  log "capture window remaining ${REMAIN_MS}ms (from douyin pid ${CAPTURE_S}s total)"
  sleep "$(((REMAIN_MS + 500) / 1000))"
else
  log "capture window already elapsed"
fi

log "stop captures"
wait "$SP_PID" 2>/dev/null; SP_PID=""
wait "$DS_PID" 2>/dev/null; DS_PID=""
adb shell "su -c 'pkill -f perfetto'" >/dev/null 2>&1
adb shell "su -c '/data/local/tmp/ftrace_stack_setup.sh disable'" >/dev/null
sleep 1
kill "$FT_PIPE" 2>/dev/null; wait "$FT_PIPE" 2>/dev/null; FT_PIPE=""

VMS_AFTER=$(vmstat_snapshot)
echo "vmstat before: $VMS_BEFORE" > "$RDIR/allocstall.txt"
echo "vmstat after : $VMS_AFTER" >> "$RDIR/allocstall.txt"
python3 - "$VMS_BEFORE" "$VMS_AFTER" >> "$RDIR/allocstall.txt" <<'PY'
import sys, re
def parse(s):
    d={}
    for kv in re.findall(r'(\w+)\s+(\d+)', s):
        d[kv[0]]=int(kv[1])
    return d
a,b=parse(sys.argv[1]),parse(sys.argv[2])
print("delta:")
for k in sorted(set(a)&set(b)):
    if k.startswith("allocstall_") or k=="pgmajfault" or k.startswith("pgscan_direct"):
        print(f"  {k}: {b[k]-a[k]}")
PY
log "collect artifacts"
adb pull /data/misc/perfetto-traces/$RID.pftrace "$ROOTDIR/traces/$RID.pftrace" >/dev/null 2>&1 \
  && log "perfetto pulled" || log "perfetto pull FAILED"
adb pull /data/local/tmp/${RID}_douyin.data "$ROOTDIR/perf/${RID}_douyin.data" >/dev/null 2>&1 \
  && log "simpleperf data pulled" || { log "simpleperf pull FAILED"; adb pull /data/local/tmp/simpleperf_${RID}.err "$RDIR/simpleperf.err" >/dev/null 2>&1 && log "simpleperf err:" && head -5 "$RDIR/simpleperf.err"; }
mv "$DSTATE_DEV" "$RDIR/dstate.tsv" 2>/dev/null || true

adb logcat -d -v time | grep -E "Displayed|aweme" | tail -30 > "$RDIR/logcat_displayed.txt"

log "kill douyin (storm apps stay alive - their file pages must NOT be evicted here)"
adb shell am force-stop "$DOUYIN_PKG"
sleep 1

if [ "${REBOOT_PER_ROUND:-0}" = "1" ]; then
  log "REBOOT_PER_ROUND: skipping evict phase, rebooting device for true cold start next round"
  adb shell "su -c 'CPU_LIST=$CPU_LIST /data/local/tmp/cpufreq_lock.sh disable'" >/dev/null 2>&1
  adb reboot
  log "reboot issued, waiting for boot..."
  adb wait-for-device
  n=0
  while [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; do
    sleep 3; n=$((n+1)); [ "$n" -ge 60 ] && { log "WARNING: boot not completed after 180s"; break; }
  done
  log "boot completed after reboot"
else
  log "evict baseline: $(adb shell cat /proc/meminfo | egrep 'MemFree|^Cached' | tr '\n' ' ')"
  for e in $EVICT_APPS; do
    adb shell "am start -n '$e'" >/dev/null 2>&1
    sleep 0.15
  done
  sleep "$EVICT_WAIT_S"
  log "evict after ${EVICT_WAIT_S}s: $(adb shell cat /proc/meminfo | egrep 'MemFree|^Cached' | tr '\n' ' ')"
  log "unlock cpufreq"
  adb shell "su -c 'CPU_LIST=$CPU_LIST /data/local/tmp/cpufreq_lock.sh disable'" >/dev/null 2>&1
fi

log "== RUN $RID done =="
if [ "$CS_SRC" = "invalid" ]; then
  log "round INVALID (no TotalTime/Displayed), returning exit=2 to trigger retry"
  trap - EXIT
  exit 2
fi
trap - EXIT
exit 0

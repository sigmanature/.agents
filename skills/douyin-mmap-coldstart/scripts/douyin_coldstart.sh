#!/bin/bash
# Standalone douyin cold-start loop: reboot -> killall (NOT force-stop) ->
# lock cpufreq -> bind douyin to big cores -> cold start douyin (am start -W).
# Usage: ./douyin_coldstart.sh [N]   (default ROUNDS, ~2min per round)
set -u

ROOTDIR=$(cd "$(dirname "$0")" && pwd)
source "$ROOTDIR/config.env"
SERIAL=${SERIAL:-${DEVICE_SERIAL:-}}
[ -n "$SERIAL" ] && A=" -s $SERIAL" || A=""
N=${1:-${ROUNDS:-5}}
mkdir -p "$ROOTDIR/logs" "$ROOTDIR/dstate" "$ROOTDIR/ftrace" "$ROOTDIR/mmaplock"
OUT=$ROOTDIR/results/coldstart_$(date +%Y%m%d_%H%M%S).csv
echo "round,ts,launch_state,total_ms,wait_ms,displayed_ms,cpuset,cpus_allowed,comment" > "$OUT"

log(){ echo "[coldstart $(date +%H:%M:%S)] $*" | tee -a "$ROOTDIR/logs/coldstart.log"; }

reboot_and_killall(){
  log "rebooting device..."
  adb$A reboot
  adb$A wait-for-device
  n=0
  while [ "$(adb$A shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; do
    sleep 3; n=$((n+1))
    [ "$n" -ge 60 ] && { log "ERROR: boot not completed in 180s"; exit 1; }
  done
  log "boot completed"
  # lock cpufreq IMMEDIATELY after boot (short tests: no governor/freq drift
  # during unlock+settle window; frequency max-locked from the very start)
  lock_cpufreq
  log "cpufreq locked to max right after boot"
  # SOFT GATE: report whether douyin self-started after boot, do NOT abort
  if [ "${GATE_CHECK:-1}" = "1" ]; then
    sleep 5
    DYSELF=$(adb$A shell pidof "$DOUYIN_PKG" 2>/dev/null | tr -d '\r')
    if [ -n "$DYSELF" ]; then
      log "note: douyin SELF-STARTED after boot (pid=$DYSELF) - AuthenticatorService disable not holding"
    else
      log "gate ok: douyin not self-started after boot"
    fi
  fi
  # unlock keyguard OFF by default: unlock pulls in lockscreen UI + system
  # service/launcher loading that pollutes the cold-start condition. When
  # ON, wait UNLOCK_SETTLE_S for that noise to settle before cleaning.
  if [ "${UNLOCK:-0}" = "1" ]; then
    log "unlock keyguard (keyevent82 + dismiss-keyguard)"
    adb$A shell "input keyevent 82" >/dev/null 2>&1
    adb$A shell "cmd window dismiss-keyguard" >/dev/null 2>&1
    adb$A shell "input keyevent 224" >/dev/null 2>&1
    log "unlock settle wait ${UNLOCK_SETTLE_S}s"
    sleep "$UNLOCK_SETTLE_S"
  else
    log "keyguard untouched (UNLOCK=0, avoids unlock-path pollution)"
  fi
  # killall app processes incl. zygote-preloaded apps (NOT am force-stop).
  # SKIPPED when KILLALL=0 (e.g. douyin self-start service already disabled).
  if [ "${KILLALL:-1}" = "1" ]; then
    log "killall: am kill-all + pkill douyin/wechat preloads"
    adb$A shell "am kill-all" >/dev/null 2>&1
    for p in com.ss.android.ugc.aweme com.tencent.mm com.xingin.xhs com.smile.gifmaker tv.danmaku.bili com.qiyi.video com.android.chrome; do
      adb$A shell "su -c 'pkill -9 -f $p'" >/dev/null 2>&1
    done
  else
    log "killall skipped (KILLALL=0)"
  fi
  # drop caches so page cache is truly cold (so/dex pages from any preload gone)
  if [ "${DROP_CACHE:-1}" = "1" ]; then
    log "drop_caches (echo 3 > /proc/sys/vm/drop_caches)"
    adb$A shell "su -c 'echo 3 > /proc/sys/vm/drop_caches'" >/dev/null 2>&1
  else
    log "drop_caches skipped (DROP_CACHE=0)"
  fi
}

lock_cpufreq(){
  adb$A push "$ROOTDIR/cpufreq_lock.sh" /data/local/tmp/cpufreq_lock.sh >/dev/null 2>&1
  adb$A shell "su -c 'chmod 755 /data/local/tmp/cpufreq_lock.sh'"
  adb$A shell "su -c 'CPU_LIST=$CPU_LIST /data/local/tmp/cpufreq_lock.sh enable'" 2>/dev/null | tr '\n' ' '
  adb$A push "$ROOTDIR/ftrace_stack_setup.sh" /data/local/tmp/ftrace_stack_setup.sh >/dev/null 2>&1
  adb$A shell "su -c 'chmod 755 /data/local/tmp/ftrace_stack_setup.sh'"
  adb$A push "$ROOTDIR/mmaplockdist" /data/local/tmp/mmaplockdist >/dev/null 2>&1
  adb$A shell "su -c 'chmod 755 /data/local/tmp/mmaplockdist'"
}

bind_douyin(){
  # promote from /background to /top-app (printf + \n mandatory), then bind
  # threads; verify readback shows 6-7, retry up to 3 times.
  local cs="" aff="" result="|"
  for attempt in 1 2 3; do
    for try in 1 2 3; do
      adb$A shell "su -c 'printf \"%s\\n\" $DYPID > /dev/cpuset/top-app/cgroup.procs'" 2>/dev/null
      cs=$(adb$A shell "su -c 'cat /proc/$DYPID/cpuset'" 2>/dev/null | tr -d '\r' | tr -d ' \t')
      [ "$cs" = "/top-app" ] && break
      sleep 2
    done
    adb$A shell "su -c 'for t in /proc/$DYPID/task/*; do taskset -p $DOUYIN_AFFINITY \${t##*/}; done'" >/dev/null 2>&1
    sleep 2
    adb$A shell "su -c 'for t in /proc/$DYPID/task/*; do taskset -p $DOUYIN_AFFINITY \${t##*/}; done'" >/dev/null 2>&1
    aff=$(adb$A shell "su -c 'grep Cpus_allowed_list /proc/$DYPID/status'" 2>/dev/null | tr -d '\r')
    if echo "$aff" | grep -q '6-7'; then
      result="${cs}|${aff}"
      break
    fi
    log "bind attempt $attempt failed (aff=$aff), retrying"
    sleep 2
  done
  echo "$result"
}

for i in $(seq 1 "$N"); do
  RID=$(date +%Y%m%d_%H%M%S)
  log "==== round $i (rid=$RID) ===="
  reboot_and_killall

  log "wake + stay-on (stable display signals)"
  adb$A shell "input keyevent 224" >/dev/null 2>&1
  adb$A shell "su -c 'svc power stayon true'" >/dev/null 2>&1

  adb$A logcat -c >/dev/null 2>&1
  # storm: launch all STORM_APPS in 15ms fast-switch, douyin LAST (contention context)
  N_STORM=$(echo $STORM_APPS | wc -w)
  if [ "$N_STORM" -gt 0 ]; then
    log "launch storm apps (${N_STORM} @${STORM_STEP_S}s cadence) then douyin LAST"
    # 15ms fast-switch: each am start request enqueued 15ms apart, douyin
    # am start -W follows immediately (NO wait) so it queues after them.
    # NOTE: "$e" MUST be double-quoted - device sh does NOT expand '$e'.
    CMD="for e in"
    for e in $STORM_APPS; do CMD="$CMD '$e'"; done
    CMD="$CMD; do am start -n \"\$e\" >/dev/null 2>&1 & sleep $STORM_STEP_S; done; wait"
    adb$A shell "$CMD" >/dev/null 2>&1 &
    log "storm fast-switch enqueued; launching douyin immediately"
  fi
  log "am start -W douyin (cold start)"
  adb$A shell "am start -W -n \"$DOUYIN_ENTRY\"" > "$ROOTDIR/logs/coldstart_$i.txt" 2>&1 &
  SEQ_PID=$!

  log "poll douyin pid (max 30s)"
  DYPID=""
  for k in $(seq 1 150); do
    DYPID=$(adb$A shell pidof "$DOUYIN_PKG" 2>/dev/null | tr -d '\r')
    [ -n "$DYPID" ] && break
    sleep 0.2
  done
  if [ -z "$DYPID" ]; then
    log "ERROR: douyin pid not found"; echo "$i,$(date +%s),pidna,,,,,no_pid" >> "$OUT"; continue
  fi
  log "douyin pid=$DYPID"
  # start dstate sampler (5Hz snapshots of all douyin threads) + mmap_lock
  # ftrace instance capture + perfetto (sched_switch -> D state in UI),
  # all covering the cold-start window
  SAMP=$((CAPTURE_S * DSTATE_HZ))
  adb$A shell "su -c 'for i in \$(seq 1 $SAMP); do
    ts=\$(date +%s.%N)
    ps -T -o TID=,STAT=,WCHAN= -p $DYPID 2>/dev/null | while read -r tid st wc; do
      echo \"\$i \$ts \$tid \${st:0:1} \$wc\"
    done
    sleep 0.2
  done'" > "$ROOTDIR/dstate/$RID.tsv" 2>/dev/null &
  DS_PID=$!
  adb$A shell "su -c '/data/local/tmp/ftrace_stack_setup.sh enable'" >/dev/null 2>&1
  adb$A shell "su -c 'cat /sys/kernel/tracing/instances/mmstack/trace_pipe'" > "$ROOTDIR/ftrace/$RID.rawlog" 2>/dev/null &
  FT_PIPE=$!
  # perfetto: sched_switch/wakeup + mmap_lock -> .pftrace viewable in perfetto UI
  adb$A push "$ROOTDIR/perfetto_round.cfg.txt" /data/local/tmp/p.cfg >/dev/null 2>&1
  adb$A shell "su -c 'mkdir -p /data/misc/perfetto-configs /data/misc/perfetto-traces; cp /data/local/tmp/p.cfg /data/misc/perfetto-configs/p.cfg; chmod 644 /data/misc/perfetto-configs/p.cfg'" >/dev/null 2>&1
  adb$A shell "perfetto --txt --background -c /data/misc/perfetto-configs/p.cfg -o /data/misc/perfetto-traces/$RID.pftrace" >/dev/null 2>&1
  sleep 1
  # mmaplockdist (BPF): per-process mmap_lock latency/hold log2 histogram
  # -T 1 1 = one-second summary (fast, completes before we stop it)
  adb$A shell "su -c '/data/local/tmp/mmaplockdist -p $DYPID -T 1 1'" > "$ROOTDIR/mmaplock/$RID.txt" 2>/dev/null &
  MMP_PID=$!

  if [ -n "${DOUYIN_AFFINITY:-}" ]; then
    log "binding threads to affinity $DOUYIN_AFFINITY..."
    BIND=$(bind_douyin)
    CPUSET=$(echo "$BIND" | cut -d'|' -f1)
    AFF=$(echo "$BIND" | cut -d'|' -f2)
    log "cpuset=$CPUSET aff=$AFF"
  else
    BIND="|"; CPUSET="n/a"; AFF="n/a"
    log "affinity disabled (DOUYIN_AFFINITY empty), skip binding"
  fi

  wait "$SEQ_PID" 2>/dev/null
  STATE=$(awk '/LaunchState/{print $2}' "$ROOTDIR/logs/coldstart_$i.txt")
  TT=$(awk '/TotalTime/{print $2}' "$ROOTDIR/logs/coldstart_$i.txt")
  WT=$(awk '/WaitTime/{print $2}' "$ROOTDIR/logs/coldstart_$i.txt")
  DISP=$(adb$A logcat -d -v time | grep "Displayed" | tail -1 | python3 -c "
import sys, re
s = sys.stdin.read()
m = re.search(r'\+(\d+)(?:s(\d+)ms|ms)', s)
if not m:
    print('')
elif m.group(2) is not None:
    print(int(m.group(1)) * 1000 + int(m.group(2)))
else:
    print(int(m.group(1)))" | tr -d '\r')

  # let dstate/ftrace/perfetto capture the remaining cold-start window, then stop
  sleep "${DSTATE_FINISH_S:-10}"
  adb$A shell "su -c '/data/local/tmp/ftrace_stack_setup.sh disable'" >/dev/null 2>&1
  # perfetto: flush session to disk BEFORE killing, give it a beat, then pull
  adb$A shell "perfetto --flush -c /data/misc/perfetto-configs/p.cfg" >/dev/null 2>&1 || true
  sleep 2
  adb$A shell "su -c 'pkill -f perfetto'" >/dev/null 2>&1
  sleep 2
  kill "$FT_PIPE" 2>/dev/null; wait "$FT_PIPE" 2>/dev/null; FT_PIPE=""
  kill "$DS_PID" 2>/dev/null; wait "$DS_PID" 2>/dev/null; DS_PID=""
  kill "$MMP_PID" 2>/dev/null; wait "$MMP_PID" 2>/dev/null; MMP_PID=""
  mkdir -p "$ROOTDIR/results/$RID"
  mv "$ROOTDIR/dstate/$RID.tsv" "$ROOTDIR/results/$RID/dstate.tsv" 2>/dev/null || true
  mv "$ROOTDIR/ftrace/$RID.rawlog" "$ROOTDIR/results/$RID/rawlog.txt" 2>/dev/null || true
  mv "$ROOTDIR/mmaplock/$RID.txt" "$ROOTDIR/results/$RID/mmaplock.txt" 2>/dev/null || true
  adb$A pull /data/misc/perfetto-traces/$RID.pftrace "$ROOTDIR/results/$RID/trace.pftrace" >/dev/null 2>&1 \
    && log "perfetto trace pulled ($RID)" || log "perfetto pull FAILED"

  log "round $i: LaunchState=$STATE TotalTime=${TT:-NA}ms WaitTime=${WT:-NA}ms Displayed=${DISP:-NA}ms"
  echo "$i,$(date +%s),${STATE},${TT},${WT},${DISP},$CPUSET,$AFF," >> "$OUT"
done

log "==== done, results: $OUT ===="

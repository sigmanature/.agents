#!/bin/bash
# Standalone douyin cold-start loop: reboot -> killall (NOT force-stop) ->
# lock cpufreq -> bind douyin to big cores -> cold start douyin (am start -W).
# Usage: ./douyin_coldstart.sh [N]   (default ROUNDS, ~2min per round)
set -u

ROOTDIR=$(cd "$(dirname "$0")" && pwd)
source "$ROOTDIR/config.env"
SERIAL=${SERIAL:-${DEVICE_SERIAL:-}}
[ -n "$SERIAL" ] && A=" -s $SERIAL" || A=""
N=${1:-${ROUNDS:-1}}
mkdir -p "$ROOTDIR/logs" "$ROOTDIR/dstate" "$ROOTDIR/ftrace" "$ROOTDIR/mmaplock" "$ROOTDIR/results"
OUT=$ROOTDIR/results/coldstart_$(date +%Y%m%d_%H%M%S).csv
echo "round,ts,launch_state,total_ms,wait_ms,displayed_ms,cpuset,cpus_allowed,comment,vma_success,vma_retry,vma_fallback,vma_abort,storm_total_ms" > "$OUT"
# package names from config (storm + evict + douyin), used by both killall paths
KILLPKGS=$(echo "$DOUYIN_PKG $STORM_APPS $EVICT_APPS" | tr ' ' '\n' | sed 's|/.*||' | sort -u)

log(){ echo "[coldstart $(date +%H:%M:%S)] $*" | tee -a "$ROOTDIR/logs/coldstart.log"; }

# thermal cooldown gate via exp_framework's mature wait_for_cool_down.
# Serial must be non-empty (adb_base always appends -s); derive from adb
# devices when SERIAL not set.
group_cool_down(){
  local serial="${SERIAL:-${DEVICE_SERIAL:-}}"
  if [ -z "$serial" ]; then
    serial=$(adb devices 2>/dev/null | awk 'NR>1 && $2=="device"{print $1; exit}')
  fi
  [ -z "$serial" ] && { log "cooldown: no device serial, skipping"; return 1; }
  log "cooldown: exp_framework wait_for_cool_down (serial=$serial, max ${COOLDOWN_MAX_S}s)"
  PYTHONPATH="$EXPFW_SRC" python3 -c "
from exp_framework.utils import adb_utils
from exp_framework.utils.device_prep import wait_for_cool_down
adb_utils.ensure_privilege('$serial')
t = wait_for_cool_down('$serial', max_wait_s=${COOLDOWN_MAX_S:-600})
print('[cooldown] done:', {k: round(v,1) for k,v in t.items()})" 2>&1 | tee -a "$ROOTDIR/logs/coldstart.log"
}

# robust unlock: wake -> dismiss-keyguard -> swipe up, then VERIFY via
# dumpsys that keyguard is really gone (isKeyguardShowing=false); retry.
unlock_keyguard(){
  log "unlock: wake + dismiss-keyguard + swipe, verify isKeyguardShowing"
  adb$A shell "input keyevent 224" >/dev/null 2>&1
  sleep 1
  local t=0 KG=""
  while [ "$t" -lt 8 ]; do
    t=$((t+1))
    adb$A shell "cmd window dismiss-keyguard" >/dev/null 2>&1
    adb$A shell "wm dismiss-keyguard" >/dev/null 2>&1
    adb$A shell "input swipe 540 2000 540 500 200" >/dev/null 2>&1
    sleep 2
    KG=$(adb$A shell "dumpsys window 2>/dev/null | grep -o 'isKeyguardShowing=[a-z]*' | head -1" | tr -d '\r')
    [ "$KG" = "isKeyguardShowing=false" ] && { log "unlock ok (${KG})"; return 0; }
  done
  log "WARNING: keyguard STILL showing (KG=$KG) - PIN/secure lock? launch will be polluted"
  return 1
}

reboot_and_killall(){
  if [ "${SKIP_REBOOT:-0}" = "1" ]; then
    log "SKIP_REBOOT=1: skipping reboot (device already booted)"
  else
    log "rebooting device..."
    adb$A reboot
    adb$A wait-for-device
    n=0
    while [ "$(adb$A shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; do
      sleep 3; n=$((n+1))
      [ "$n" -ge 60 ] && { log "ERROR: boot not completed in 180s"; exit 1; }
    done
    log "boot completed"
  fi
  # lock cpufreq IMMEDIATELY after boot (short tests: no governor/freq drift
  # during unlock+settle window; frequency max-locked from the very start)
  lock_cpufreq
  log "cpufreq locked to max right after boot"
  # GATE (soft): report whether target self-started after boot, do NOT abort.
  # Hard block was removed: AccountManagerService caches the authenticator
  # component and binds it at boot bypassing PMS enabled checks, so pm
  # disable cannot stop it; killall below cleans the process anyway.
  if [ "${GATE_CHECK:-1}" = "1" ]; then
    sleep 5
    DYSELF=$(adb$A shell pidof "$DOUYIN_PKG" 2>/dev/null | tr -d '\r')
    if [ -n "$DYSELF" ]; then
      log "note: $DOUYIN_PKG SELF-STARTED after boot (pid=$DYSELF) - killall below will clean it"
    else
      log "gate ok: $DOUYIN_PKG not self-started after boot"
    fi
  fi
  # unlock keyguard OFF by default: unlock pulls in lockscreen UI + system
  # service/launcher loading that pollutes the cold-start condition. When
  # ON, wait UNLOCK_SETTLE_S for that noise to settle before cleaning.
  if [ "${UNLOCK:-0}" = "1" ]; then
    unlock_keyguard
    log "unlock settle wait ${UNLOCK_SETTLE_S}s"
    sleep "$UNLOCK_SETTLE_S"
  else
    log "keyguard untouched (UNLOCK=0, avoids unlock-path pollution)"
  fi
  # killall app processes incl. zygote-preloaded apps (NOT am force-stop).
  # SKIPPED when KILLALL=0 (e.g. douyin self-start service already disabled).
  if [ "${KILLALL:-1}" = "1" ]; then
    log "killall: am kill-all + pkill preloads (pkgs from config)"
    adb$A shell "am kill-all" >/dev/null 2>&1
    for p in $KILLPKGS; do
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
  adb$A push "$ROOTDIR/sqlite3" /data/local/tmp/sqlite3 >/dev/null 2>&1
  adb$A shell "su -c 'chmod 755 /data/local/tmp/sqlite3'"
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
  if [ "${NO_REBOOT_LOOP:-0}" = "1" ]; then
    log "NO_REBOOT_LOOP=1: no reboot; storm->${STORM_SETTLE_S}s->douyin->killall->idle"
  else
    reboot_and_killall
  fi

  log "wake + stay-on (stable display signals)"
  adb$A shell "input keyevent 224" >/dev/null 2>&1
  adb$A shell "su -c 'svc power stayon true'" >/dev/null 2>&1

  adb$A logcat -c >/dev/null 2>&1
  # ensure douyin is dead so this round is a cold process start
  adb$A shell "am force-stop $DOUYIN_PKG" >/dev/null 2>&1

  # thermal gate: COOLDOWN=1 -> cool before EVERY round (low variance, but
  # long settle kills contention -> patch invisible). GROUP_COOLDOWN=1 -> cool
  # only before round 1 (group start temp consistent; rounds run back-to-back
  # at working temperature, keeping contention so kernel differences show).
  # ROUND_GAP_COOLDOWN=1 -> cool AFTER each round (idle, post-measurement),
  # then reboot; the pre-storm check below then passes fast (device already
  # cool) without long settled waits, so contention survives.
  if [ "${COOLDOWN:-0}" = "1" ] || { [ "${GROUP_COOLDOWN:-0}" = "1" ] && [ "$i" -eq 1 ]; } \
     || [ "${ROUND_GAP_COOLDOWN:-0}" = "1" ]; then
    group_cool_down
  fi
  TBIG=$(adb$A shell "su -c 'cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null'" 2>/dev/null | tr -d '\r')
  TBAT=$(adb$A shell "su -c 'cat /sys/class/thermal/thermal_zone25/temp 2>/dev/null'" 2>/dev/null | tr -d '\r')
  log "round $i temps: BIG=$((TBIG / 1000)).$((TBIG % 1000 / 100))C battery=$((TBAT / 1000)).$((TBAT % 1000 / 100))C"
  # vma_lock counter snapshot (before storm) + device uptime (storm start).
  # storm_total_ms = Displayed uptime - storm start uptime (both device clock).
  VMAB=$(adb$A shell "su -c 'grep vma_lock /proc/vmstat'" 2>/dev/null | tr -d '\r')
  # uptime read can occasionally return empty under heavy adb load; retry
  UPT0=""
  for _u in 1 2 3; do
    UPT0=$(adb$A shell "cat /proc/uptime 2>/dev/null" 2>/dev/null | awk '{print int($1*1000)}' | tr -d '\r')
    [ -n "$UPT0" ] && break
    sleep 0.5
  done
  # storm: launch all STORM_APPS at STORM_STEP_S cadence, douyin -W LAST.
  # ONE device-side shell: N serial am start (no -W, each exits after the
  # binder request) + sleep STORM_STEP_S, then douyin am start -W as the
  # FINAL statement (no settle) - douyin cold-starts together with the storm.
  N_STORM=$(echo $STORM_APPS | wc -w)
  CMD=""
  for e in $STORM_APPS; do
    CMD="$CMD am start -n '$e' >/dev/null 2>&1; sleep $STORM_STEP_S;"
  done
  CMD="$CMD am start -W -n \"$DOUYIN_ENTRY\""
  log "one-shell storm: ${N_STORM} apps @${STORM_STEP_S}s + douyin -W LAST (no settle)"
  adb$A shell "$CMD" > "$ROOTDIR/logs/coldstart_$i.txt" 2>&1 &
  SEQ_PID=$!

  # poll pids for ALL apps (storm + douyin): each pid as it appears gets its
  # own mmaplockdist instance immediately (covers its cold-start window).
  ALLPKGS=""
  for e in $STORM_APPS; do ALLPKGS="$ALLPKGS ${e%%/*}"; done
  ALLPKGS="$ALLPKGS $DOUYIN_PKG"
  declare -A APID=() AMPID=()
  log "poll pids for ${N_STORM}+1 apps (max 30s)"
  for k in $(seq 1 150); do
    for pkg in $ALLPKGS; do
      [ -n "${APID[$pkg]:-}" ] && continue
      P=$(adb$A shell pidof "$pkg" 2>/dev/null | tr -d '\r')
      [ -n "$P" ] || continue
      APID[$pkg]=$P
      log "pid $pkg=$P -> start mmaplockdist"
      adb$A shell "su -c '/data/local/tmp/mmaplockdist -p $P -T 1 15'" \
        > "$ROOTDIR/mmaplock/${RID}_${pkg}.txt" 2>/dev/null &
      AMPID[$pkg]=$!
    done
    DONE=1
    for pkg in $ALLPKGS; do [ -n "${APID[$pkg]:-}" ] || { DONE=0; break; }; done
    [ "$DONE" = "1" ] && break
    sleep 0.2
  done
  DYPID=${APID[$DOUYIN_PKG]:-}
  if [ -z "$DYPID" ]; then
    log "ERROR: douyin pid not found"; echo "$i,$(date +%s),pidna,,,,,no_pid" >> "$OUT"; continue
  fi
  log "douyin pid=$DYPID (all-pkg pids: $(for p in $ALLPKGS; do echo -n "$p=${APID[$p]:-NA} "; done))"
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
  # FTRACE_STACK=0: skip ftrace mmstack (stacktrace per event is a heavy
  # interferer on the mmap_lock path) - isolation experiment: BPF only.
  if [ "${FTRACE_STACK:-1}" = "1" ]; then
    adb$A shell "su -c '/data/local/tmp/ftrace_stack_setup.sh enable'" >/dev/null 2>&1
    adb$A shell "su -c 'cat /sys/kernel/tracing/instances/mmstack/trace_pipe'" > "$ROOTDIR/ftrace/$RID.rawlog" 2>/dev/null &
    FT_PIPE=$!
  else
    log "FTRACE_STACK=0: ftrace stack capture disabled (BPF-only round)"
  fi
  # perfetto: sched_switch/wakeup + mmap_lock -> .pftrace viewable in perfetto UI
  # (placeholder __DOUYIN_PKG__ substituted from config at push time)
  sed "s#__DOUYIN_PKG__#$DOUYIN_PKG#g" "$ROOTDIR/perfetto_round.cfg.txt" | adb$A shell "cat > /data/local/tmp/p.cfg" >/dev/null 2>&1
  adb$A shell "su -c 'mkdir -p /data/misc/perfetto-configs /data/misc/perfetto-traces; cp /data/local/tmp/p.cfg /data/misc/perfetto-configs/p.cfg; chmod 644 /data/misc/perfetto-configs/p.cfg'" >/dev/null 2>&1
  adb$A shell "perfetto --txt --background -c /data/misc/perfetto-configs/p.cfg -o /data/misc/perfetto-traces/$RID.pftrace" >/dev/null 2>&1
  sleep 1

  # per-app mmaplockdist instances were started in the pid-poll loop above
  # (one BPF sampler per app, -p <pid> -T 1 15); nothing more to start here.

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

  # PRIMARY metric = logcat Displayed (first frame of DISPLAYED_PKG_FILTER).
  # am start -W can return early (LaunchState=UNKNOWN, no TotalTime) under
  # storm load before the app actually displays, so poll logcat for up to
  # DISP_WAIT_S seconds instead of reading it once.
  # Fetch with -v monotonic ONCE: the same line yields both the +XsYms
  # (first-frame delta, DISP) and the uptime timestamp (DISP_UPT for
  # storm_total). A separate second logcat dump was unreliable: under storm
  # load the Displayed line scrolled out of the buffer between the two grabs.
  DISP=""
  DISPLINE=""
  DISP_UPT=""
  for k in $(seq 1 "${DISP_WAIT_S:-60}"); do
    DISPLINE=$(adb$A logcat -d -v monotonic | grep "Displayed" | grep "$DISPLAYED_PKG_FILTER" | head -1)
    [ -n "$DISPLINE" ] && break
    sleep 1
  done
  if [ -n "$DISPLINE" ]; then
    DISP_UPT=$(echo "$DISPLINE" | awk '{split($1,u,"."); print u[1]*1000 + u[2]}' | tr -d '\r')
    [ -z "$DISP_UPT" ] && log "WARNING: DISP_UPT parse failed: $DISPLINE"
    DISP=$(echo "$DISPLINE" | python3 -c "
import sys, re
s = sys.stdin.read()
m = re.search(r'\+(\d+)(?:s(\d+)ms|ms)', s)
if not m:
    print('')
elif m.group(2) is not None:
    print(int(m.group(1)) * 1000 + int(m.group(2)))
else:
    print(int(m.group(1)))" | tr -d '\r')
  fi

  if [ -n "$DISPLINE" ]; then
    log "douyin first frame line: $DISPLINE"
  else
    log "WARNING: no Displayed line for $DISPLAYED_PKG_FILTER within ${DISP_WAIT_S:-60}s"
  fi

  # let dstate/ftrace/perfetto capture the remaining cold-start window, then stop
  sleep "${DSTATE_FINISH_S:-10}"
  if [ "${FTRACE_STACK:-1}" = "1" ]; then
    adb$A shell "su -c '/data/local/tmp/ftrace_stack_setup.sh disable'" >/dev/null 2>&1
  fi
  # perfetto: flush session to disk BEFORE killing, give it a beat, then pull
  adb$A shell "perfetto --flush -c /data/misc/perfetto-configs/p.cfg" >/dev/null 2>&1 || true
  sleep 2
  adb$A shell "su -c 'pkill -f perfetto'" >/dev/null 2>&1
  sleep 2
  kill "${FT_PIPE:-}" 2>/dev/null; wait "${FT_PIPE:-}" 2>/dev/null; FT_PIPE=""
  kill "$DS_PID" 2>/dev/null; wait "$DS_PID" 2>/dev/null; DS_PID=""
  for pkg in $ALLPKGS; do
    [ -n "${AMPID[$pkg]:-}" ] && kill "${AMPID[$pkg]}" 2>/dev/null
  done
  sleep 1
  mkdir -p "$ROOTDIR/results/$RID"
  # all Displayed lines (storm apps + douyin) for debugging which apps came up
  adb$A logcat -d -v time | grep "Displayed" | tail -30 > "$ROOTDIR/results/$RID/logcat_displayed.txt" 2>/dev/null || true
  mv "$ROOTDIR/dstate/$RID.tsv" "$ROOTDIR/results/$RID/dstate.tsv" 2>/dev/null || true
  mv "$ROOTDIR/ftrace/$RID.rawlog" "$ROOTDIR/results/$RID/rawlog.txt" 2>/dev/null || true
  # per-app mmaplock histograms: douyin keeps mmaplock.txt (compat), others
  # mmaplock_<pkg>.txt; missing pid (LMK-killed early) -> no file, noted below
  for pkg in $ALLPKGS; do
    if [ "$pkg" = "$DOUYIN_PKG" ]; then
      mv "$ROOTDIR/mmaplock/${RID}_${pkg}.txt" "$ROOTDIR/results/$RID/mmaplock.txt" 2>/dev/null || true
    else
      mv "$ROOTDIR/mmaplock/${RID}_${pkg}.txt" "$ROOTDIR/results/$RID/mmaplock_${pkg}.txt" 2>/dev/null \
        || log "note: no mmaplock for $pkg (pid missing / LMK-killed)"
    fi
  done
  adb$A pull /data/misc/perfetto-traces/$RID.pftrace "$ROOTDIR/results/$RID/trace.pftrace" >/dev/null 2>&1 \
    && log "perfetto trace pulled ($RID)" || log "perfetto pull FAILED"

  log "---- all Displayed lines from logcat ----"
  adb$A logcat -d -v time | grep "Displayed" | tail -30 | while IFS= read -r dl; do log "  $dl"; done
  log "---- end Displayed ----"

  # vma_lock counter deltas over the round (sensitive kernel-diff signal)
  VMAA=$(adb$A shell "su -c 'grep vma_lock /proc/vmstat'" 2>/dev/null | tr -d '\r')
  VMADELTA=$(python3 - "$VMAB" "$VMAA" "$UPT0" "$DISP_UPT" <<'PY'
import sys
def parse(s):
    d = {}
    for ln in (s or '').splitlines():
        p = ln.split()
        if len(p) == 2:
            d[p[0]] = int(p[1])
    return d
b = parse(sys.argv[1]); a = parse(sys.argv[2])
up0 = int(sys.argv[3] or 0); disp = int(sys.argv[4] or 0)
st = (disp - up0) if (disp and up0 and disp >= up0) else ''
print(a.get('vma_lock_success',0)-b.get('vma_lock_success',0),
      a.get('vma_lock_retry',0)-b.get('vma_lock_retry',0),
      a.get('vma_lock_fallback',0)-b.get('vma_lock_fallback',0),
      a.get('vma_lock_abort',0)-b.get('vma_lock_abort',0), st)
PY
)
  VS=$(echo "$VMADELTA" | awk '{print $1}'); VR=$(echo "$VMADELTA" | awk '{print $2}')
  VF=$(echo "$VMADELTA" | awk '{print $3}'); VA=$(echo "$VMADELTA" | awk '{print $4}')
  ST=$(echo "$VMADELTA" | awk '{print $5}')
  log "round $i vma_delta success=$VS retry=$VR fallback=$VF abort=$VA storm_total=${ST}ms"
  log "round $i: LaunchState=$STATE TotalTime=${TT:-NA}ms WaitTime=${WT:-NA}ms Displayed=${DISP:-NA}ms (pkg_filter=$DISPLAYED_PKG_FILTER)"
  echo "$i,$(date +%s),${STATE},${TT},${WT},${DISP},$CPUSET,$AFF,,$VS,$VR,$VF,$VA,$ST" >> "$OUT"

  if [ "${NO_REBOOT_LOOP:-0}" = "1" ]; then
    # force-stop: kills ALL processes of the package + prevents AMS from
    # restarting them (pkill alone leaves a restart window - youtube bug).
    # pkill afterwards is a belt-and-suspenders pass for stragglers.
    log "NO_REBOOT_LOOP: force-stop all apps after round"
    adb$A shell "am force-stop $DOUYIN_PKG" >/dev/null 2>&1
    for p in $STORM_APPS; do
      adb$A shell "am force-stop ${p%%/*}" >/dev/null 2>&1
    done
    sleep 2
    for p in $KILLPKGS; do
      adb$A shell "su -c 'pkill -9 -f $p'" >/dev/null 2>&1
    done
    log "idle ${ROUND_IDLE_S}s before next round"
    sleep "${ROUND_IDLE_S:-45}"
  fi

  # ROUND_GAP_COOLDOWN: measurement is DONE -> cool down now (device idle),
  # so the NEXT round reboots from a cool state and its pre-storm threshold
  # check passes fast without a long settled wait (contention preserved).
  if [ "${ROUND_GAP_COOLDOWN:-0}" = "1" ] && [ "$i" -lt "$N" ]; then
    log "round gap cooldown (post-measurement, before next reboot)"
    group_cool_down
  fi

  # DELETE_ACCOUNT: the target app re-registers its system account when it
  # runs (AccountManager boots it next round -> self-start). Delete the
  # account at round end so the NEXT boot is clean.
  if [ "${DELETE_ACCOUNT:-1}" = "1" ]; then
    adb$A shell "su -c '/data/local/tmp/sqlite3 /data/system_de/0/accounts_de.db \"DELETE FROM accounts WHERE type=\\\"$DOUYIN_PKG\\\";\"'" >/dev/null 2>&1 \
      && log "deleted $DOUYIN_PKG system account (prevents next-boot self-start)" \
      || log "WARNING: account delete failed for $DOUYIN_PKG"
  fi
done

log "==== done, results: $OUT ===="

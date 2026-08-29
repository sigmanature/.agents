#!/bin/bash
# long-running loop body (invoked under setsid by run_all.sh)
# Usage: run_all_loop.sh <N>   -> N consecutive runs, each with own run-id
set -u
ROOTDIR=$(cd "$(dirname "$0")" && pwd)
N=${1:-5}
DRIVER_LOG="$ROOTDIR/logs/driver.log"

log(){ echo "[loop $(date +%H:%M:%S)] $*" >> "$DRIVER_LOG"; }

cleanup_loop(){
  log "loop received stop signal"
  exit 0
}
trap cleanup_loop INT TERM HUP

log "==== run_all start total_runs=$N ===="
for r in $(seq 1 "$N"); do
  if [ -f "$ROOTDIR/logs/stop.flag" ]; then
    log "stop.flag present, aborting remaining runs"
    break
  fi
  attempt=0
  while :; do
    attempt=$((attempt+1))
    ROOTDIR=$ROOTDIR bash "$ROOTDIR/run_round.sh" >/dev/null 2>&1
    ec=$?
    RID=$(ls -t "$ROOTDIR/results" | head -1)
    if [ "$ec" = "0" ]; then
      log "==== run #$r attempt$attempt ok rid=$RID $(date +%T) ===="
      break
    fi
    if [ "$attempt" -ge 3 ]; then
      log "==== run #$r exceeded retries (rid=$RID) $(date +%T) ===="
      break
    fi
    log "==== run #$r attempt$attempt failed (exit=$ec rid=$RID), retrying $(date +%T) ===="
    sleep 10
  done
  sleep 5
done
log "==== run_all done $(date +%F_%T) ===="

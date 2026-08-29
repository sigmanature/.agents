#!/bin/bash
# controller: ./run_all.sh start [N] | stop | status
#   N = total rounds (default config.env ROUNDS)
set -u
ROOTDIR="$(cd "$(dirname "$0")" && pwd)"
RUN_DIR="$ROOTDIR/logs"
PIDFILE="$RUN_DIR/driver.pid"
DRIVER_LOG="$RUN_DIR/driver.log"
mkdir -p "$RUN_DIR"

start(){
  N=${2:-$(grep '^ROUNDS' "$ROOTDIR/config.env" | cut -d= -f2)}
  [ -s "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null && { echo "already running pid=$(cat "$PIDFILE")"; exit 1; }
  rm -f "$RUN_DIR/stop.flag"
  cat > "$RUN_DIR/log_paths.json" <<JSON
{"run_dir":"$RUN_DIR","logs":{"driver":"$DRIVER_LOG","per_round":"$ROOTDIR/results/round_*/"}}
JSON
  setsid bash -c 'exec "$1" "$2"' _ "$ROOTDIR/run_all_loop.sh" "$N" >> "$DRIVER_LOG" 2>&1 &
  echo $! > "$PIDFILE"
  sleep 1
  kill -0 "$(cat "$PIDFILE")" 2>/dev/null || { echo "startup FAILED (see $DRIVER_LOG)"; rm -f "$PIDFILE"; exit 1; }
  echo "started pid=$(cat "$PIDFILE") rounds_total=$N"
  echo "log_paths: $RUN_DIR/log_paths.json"
  echo "watch: tail -F $DRIVER_LOG"
}

stop(){
  if [ -s "$PIDFILE" ]; then
    kill -TERM "$(cat "$PIDFILE")" 2>/dev/null && echo "TERM->$(cat "$PIDFILE")"
    touch "$RUN_DIR/stop.flag"
  else
    echo "not running (no pidfile)"
  fi
}

status(){
  if [ -s "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "running pid=$(cat "$PIDFILE")"
  else
    echo "not running"
  fi
}

case "${1:-start}" in
  start) start "$@" ;;
  stop) stop ;;
  status) status ;;
  *) echo "usage: run_all.sh start [N] | stop | status"; exit 1 ;;
esac

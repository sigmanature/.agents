#!/system/bin/sh
# per-round root helper - stack window on an ISOLATED tracefs instance.
# The instance owns its ring + triggers; perfetto uses the main ring.
# Instance events: mmap_lock_start_locking / mmap_lock_acquire_returned
# with stacktrace triggers, plus print (trace_marker) for round markers.
# Usage: ftrace_stack_setup.sh <enable|disable>

INST=mmstack
TR_ROOT=""
if [ -f /sys/kernel/tracing/tracing_on ]; then
  TR_ROOT=/sys/kernel/tracing
elif [ -f /sys/kernel/debug/tracing/tracing_on ]; then
  TR_ROOT=/sys/kernel/debug/tracing
fi
[ -z "$TR_ROOT" ] && exit 1
INST_DIR=$TR_ROOT/instances/$INST
LOG=${SETUP_LOG:-/data/local/tmp/ftrace_setup.log}
echo "setup state=$(date +%H:%M:%S) inst=$INST_DIR" >> "$LOG"

mode=$1
case "$mode" in
enable)
  if [ ! -d "$INST_DIR" ]; then
    mkdir -p "$INST_DIR" 2>>"$LOG" || exit 1
  fi
  chmod 777 "$INST_DIR" 2>>"$LOG"
  echo 0 > "$INST_DIR/tracing_on" 2>>"$LOG"
  : > "$INST_DIR/trace" 2>>"$LOG"
  # both events enabled (pairing needs acquire); stacktrace trigger only on
  # start_locking (halves rawlog volume; acquire stacks are redundant)
  for ev in mmap_lock_start_locking mmap_lock_acquire_returned; do
    echo 1 > "$INST_DIR/events/mmap_lock/$ev/enable" 2>>"$LOG"
  done
  echo 'stacktrace' > "$INST_DIR/events/mmap_lock/mmap_lock_start_locking/trigger" 2>>"$LOG"
  echo "trigger[start_locking]=$(cat "$INST_DIR/events/mmap_lock/mmap_lock_start_locking/trigger")" >> "$LOG"
  # trace_marker (round markers S_SEQ_START / S_AM_AWEME / S_AM_AWEME_DONE)
  # note: trace_marker is a built-in pseudo-event - no events/print/print
  # to enable; it lands in the ring whenever tracing_on=1.
  echo 1 > "$INST_DIR/tracing_on" 2>>"$LOG"
  echo "enabled rc=$?" >> "$LOG"
  ;;
disable)
  echo 0 > "$INST_DIR/tracing_on" 2>>"$LOG"
  echo '!stacktrace' > "$INST_DIR/events/mmap_lock/mmap_lock_start_locking/trigger" 2>>"$LOG"
  for ev in mmap_lock_start_locking mmap_lock_acquire_returned; do
    echo 0 > "$INST_DIR/events/mmap_lock/$ev/enable" 2>>"$LOG"
  done
  echo "disabled rc=$?" >> "$LOG"
  ;;
esac

#!/usr/bin/env bash
# defer — 推迟任务：到点 → 轮询设备空闲 → 双窗格 tmux 启动实验 agent → 通知。
#
# 用法:
#   defer <时刻> --domain <域> --device <serial> \
#         --session <opencode-session-id> [--prompt <消息>] \
#         [--after <exp_id>] [--max-wait 12h] [--stale 900s] [--tmux <会话名>] [--out <run_dir>]
#
# <时刻> 格式：HH:MM（今天/明天）| +30m | +2h
# 体验：排定后立即收到通知；到点设备空闲才启动；启动后 tmux attach -t <会话名>
#       左窗格放实验脚本、右窗格是 agent TUI；实验结束后 release 游标并通知完成/失败。
#
# 依赖：lib/registry.sh（游标）、lib/poll.sh（轮询）、tmux、notify-send、opencode。
set -u -o pipefail

EXP_SKILL_DIR="${EXP_SKILL_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
source "$EXP_SKILL_DIR/lib/registry.sh"
source "$EXP_SKILL_DIR/lib/poll.sh"

usage() {
  sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit 64
}

[ $# -ge 1 ] || usage
WHEN=$1; shift

DOMAIN="" DEVICE="" SESSION_ID="" PROMPT="" AFTER="" MAX_WAIT="12h" STALE="900"
TMUX_NAME="" RUN_DIR="" PLATFORM="pixel"
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN=$2; shift 2 ;;
    --device) DEVICE=$2; shift 2 ;;
    --session) SESSION_ID=$2; shift 2 ;;
    --prompt) PROMPT=$2; shift 2 ;;
    --after) AFTER=$2; shift 2 ;;
    --max-wait) MAX_WAIT=$2; shift 2 ;;
    --stale) STALE=$2; shift 2 ;;
    --tmux) TMUX_NAME=$2; shift 2 ;;
    --out) RUN_DIR=$2; shift 2 ;;
    --platform) PLATFORM=$2; shift 2 ;;
    *) echo "未知参数: $1"; usage ;;
  esac
done
[ -n "$DOMAIN" ] || { echo "缺 --domain"; usage; }
[ -n "$DEVICE" ] || { echo "缺 --device"; usage; }
[ -n "$SESSION_ID" ] || { echo "缺 --session"; usage; }

# ---- 时刻解析（HH:MM / +30m / +2h）----
sleep_until() {
  local target now num
  case "$1" in
    +*)
      num=${1#+}
      case "$num" in
        *m) target=$(( $(date +%s) + ${num%m} * 60 )) ;;
        *h) target=$(( $(date +%s) + ${num%h} * 3600 )) ;;
        *s) target=$(( $(date +%s) + ${num%s} )) ;;
        *) echo "无法解析时刻 $1"; exit 2 ;;
      esac ;;
    *:*) target=$(date -d "$1" +%s 2>/dev/null) || { echo "无法解析时刻 $1"; exit 2; }
         if [ "$target" -le "$(date +%s)" ]; then target=$(date -d "tomorrow $1" +%s); fi ;;
    *) echo "无法解析时刻 $1"; exit 2 ;;
  esac
  while :; do
    now=$(date +%s)
    [ "$now" -ge "$target" ] && return 0
    if [ $(( target - now )) -le 60 ]; then
      sleep 1
    else
      sleep 30
    fi
  done
}

# ---- 排定通知 ----
EXP_ID="${TMUX_NAME:-${DOMAIN}_${DEVICE}}"
notify_alert "defer 已排定" "($DOMAIN,$DEVICE) 于 $WHEN 启动实验（session=$SESSION_ID）"
echo "defer: 排定 ($DOMAIN,$DEVICE) 于 $WHEN，等到点后检查设备空闲"

sleep_until "$WHEN"

# ---- 到点：轮询设备空闲 ----
echo "defer: 到点，轮询 ($DOMAIN,$DEVICE) 是否空闲（max-wait=$MAX_WAIT）"
if ! poll_until_free "$DOMAIN" "$DEVICE" --after "$AFTER" \
     --max-wait "$MAX_WAIT" --stale "$STALE"; then
  notify_alert "defer: 放弃启动" "($DOMAIN,$DEVICE) 等待超时，实验未启动"
  exit 1
fi

# ---- 启动双窗格 tmux：左 bash（放实验），右 opencode agent TUI ----
TMUX_NAME="${TMUX_NAME:-exp_${DOMAIN}_${DEVICE}}"
RUN_DIR="${RUN_DIR:-$HOME/learn_os/.worklog/${EXP_ID}_$(date +%Y%m%d_%H%M%S)}"
mkdir -p "$RUN_DIR/logs"

if tmux has-session -t "$TMUX_NAME" 2>/dev/null; then
  echo "defer: tmux 会话 $TMUX_NAME 已存在，复用"
else
  tmux new-session -d -s "$TMUX_NAME" "bash -l" || { echo "defer: tmux new-session 失败"; exit 3; }
  tmux split-window -h -t "$TMUX_NAME" \
    "opencode --session '$SESSION_ID' --auto --dir '$PWD'" || { echo "defer: split-window 失败"; exit 3; }
  tmux select-pane -t "$TMUX_NAME":0.1 || true
fi

# ---- 登记游标（原子 claim，防并发抢设备）----
OPTDIR=""
if command -v opencode >/dev/null 2>&1; then
  OPTDIR="opencode"
fi
if ! cursor_claim "$DOMAIN" "$DEVICE" "$EXP_ID" "$RUN_DIR" \
     "$TMUX_NAME" "$SESSION_ID" "$OPTDIR"; then
  notify_alert "defer: 设备被占用" "($DOMAIN,$DEVICE) 已有 running 实验，未启动"
  exit 2
fi

# ---- 通知 + 输出接管命令 ----
notify_alert "defer: 实验已启动" "($DOMAIN,$DEVICE) tmux attach -t $TMUX_NAME"
echo
echo "================ defer 启动完成 ================"
echo "设备:    ($DOMAIN,$DEVICE)"
echo "实验:    $EXP_ID"
echo "运行目录: $RUN_DIR"
echo "游标:    $CURSOR_FILE"
echo
echo "一键接管（左窗格实验 / 右窗格 agent，Ctrl-B 左右切）:"
echo "  tmux attach -t $TMUX_NAME"
echo "观察 agent:"
echo "  tmux capture-pane -p -t $TMUX_NAME:0.1 | tail -20"
echo "=================================================="

# ---- 前台等待实验结束（Ctrl-C 或实验完成退出）----
trap 'cursor_release "$DOMAIN" "$DEVICE" failed "defer 中断"; exit 130' INT TERM HUP
echo "defer: 监控中（实验结束自动释放游标并通知）"
while :; do
  entry=$(cursor_get "$DOMAIN" "$DEVICE")
  state=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('state',''))" 2>/dev/null)
  if [ "$state" != "running" ]; then
    reason=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('exit_reason',''))" 2>/dev/null)
    notify_alert "defer: 实验结束" "($DOMAIN,$DEVICE) state=$state reason=$reason"
    echo "defer: 实验结束 state=$state"
    exit 0
  fi
  sleep 30
done

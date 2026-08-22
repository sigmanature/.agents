#!/usr/bin/env bash
# poll.sh — 轮询库：等待 (domain, device) 空闲（同键 running 实验结束）。
#
# 判定规则（简单版，用户确认）：
#   - 游标无该键或 state != running          → 空闲，立即放行
#   - state=running：轮询该实验目录的 state/exit_code
#       * exit_code 有值（0=done / 非0=failed）→ 实验结束，放行
#       * 无值但心跳超时（heartbeat_ts / 目录心跳文件超 stale_timeout）→ notify 告警一次，继续等
#       * 超过 max_wait → 失败退出（notify），由人决策
#   - --after <exp_id>：即使游标空闲，也等到指定 exp_id 的条目出现并结束（串行依赖）。
set -u -o pipefail

# 依赖 registry.sh（source 前先 source registry.sh）

# notify_alert <title> <body>：系统通知；DISPLAY/DBUS 由调用方环境继承
#（定时/后台场景需显式 export，见 README）。
notify_alert() {
  local title=$1 body=$2
  if command -v notify-send >/dev/null 2>&1; then
    notify-send -u normal -a defer "$title" "$body" 2>/dev/null || true
  fi
  echo "[notify] $title — $body"
}

# _heartbeat_age_s <run_dir> <stale_hint>：返回"最后心跳距今秒数"（目录心跳文件 mtime 优先）。
_heartbeat_age_s() {
  local run_dir=$1
  local hb_file=""
  if [ -n "$run_dir" ] && [ -f "$run_dir/state/heartbeat" ]; then
    hb_file="$run_dir/state/heartbeat"
  fi
  if [ -z "$hb_file" ]; then
    echo -1
    return 0
  fi
  local mtime now
  mtime=$(stat -c %Y "$hb_file" 2>/dev/null || echo 0)
  now=$(date +%s)
  echo $((now - mtime))
}

# poll_until_free <domain> <device> [--after <exp_id>] [--max-wait <sec|h|m>] [--stale <sec>]
# 返回：0=空闲可启动；1=超时（--max-wait 到）；2=--after 指定实验结束但已失败（仍放行，rc=0? 否）
poll_until_free() {
  local domain=$1 device=$2
  local after="" max_wait=0 stale=900
  shift 2
  while [ $# -gt 0 ]; do
    case "$1" in
      --after) after=$2; shift 2 ;;
      --max-wait) max_wait=$2; shift 2 ;;
      --stale) stale=$2; shift 2 ;;
      *) shift ;;
    esac
  done
  # 时间单位换算：12h / 30m / 300（秒）
  case "$max_wait" in
    *h) max_wait=$(( ${max_wait%h} * 3600 )) ;;
    *m) max_wait=$(( ${max_wait%m} * 60 )) ;;
    *s) max_wait=${max_wait%s} ;;
  esac

  local waited=0 alerted=0
  while :; do
    local entry exp_id state run_dir
    entry=$(cursor_get "$domain" "$device")
    if [ -z "$entry" ]; then
      echo "poll: ($domain,$device) 无游标条目 → 空闲"
      return 0
    fi
    exp_id=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('exp_id',''))")
    state=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('state',''))")
    run_dir=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('run_dir',''))")
    if [ "$state" != "running" ]; then
      echo "poll: ($domain,$device) state=$state → 空闲"
      return 0
    fi
    if [ -n "$after" ] && [ -n "$exp_id" ] && [ "$exp_id" != "$after" ]; then
      echo "poll: 当前实验 $exp_id != 指定 $after，继续等"
    fi
    # 实验目录 exit_code 有值 = 实验结束
    local exit_file=""
    [ -n "$run_dir" ] && [ -f "$run_dir/state/exit_code" ] && exit_file="$run_dir/state/exit_code"
    if [ -n "$exit_file" ] && [ -s "$exit_file" ]; then
      echo "poll: 实验 $exp_id 已结束 (exit_code=$(cat "$exit_file")) → 空闲"
      return 0
    fi
    # 心跳超时告警（只告警一次）
    local age
    age=$(_heartbeat_age_s "$run_dir")
    if [ "$age" -ge 0 ] && [ "$age" -gt "$stale" ] && [ "$alerted" -eq 0 ]; then
      notify_alert "defer: 设备疑似卡死" \
        "($domain,$device) 实验 $exp_id 心跳 ${age}s 未更新（目录 $run_dir）"
      alerted=1
    fi
    if [ "$max_wait" -gt 0 ] && [ "$waited" -ge "$max_wait" ]; then
      notify_alert "defer: 等待超时" \
        "($domain,$device) 等 ${max_wait}s 后实验仍未结束（$exp_id）"
      return 1
    fi
    sleep 10
    waited=$((waited + 10))
  done
}

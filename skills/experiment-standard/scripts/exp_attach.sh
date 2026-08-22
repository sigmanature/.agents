#!/usr/bin/env bash
# exp-attach — 从游标一键连到正在运行的实验 tmux 会话。
#
# 用法: exp-attach <domain> <device>
# 读 run_cursor.json 找到 (domain, device) 的 tmux_session → tmux attach。
# 无 running 实验时打印游标状态后退出。
set -u -o pipefail

EXP_SKILL_DIR="${EXP_SKILL_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
source "$EXP_SKILL_DIR/lib/registry.sh"

DOMAIN="${1:-}"
DEVICE="${2:-}"
if [ -z "$DOMAIN" ] || [ -z "$DEVICE" ]; then
  echo "用法: exp-attach <domain> <device>"
  echo "示例: exp-attach pixel 21121FDF600C4G"
  exit 64
fi

entry=$(cursor_get "$DOMAIN" "$DEVICE")
if [ -z "$entry" ]; then
  echo "($DOMAIN,$DEVICE) 无游标条目"
  exit 1
fi

state=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('state',''))")
tmux_session=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('tmux_session',''))")
exp_id=$(printf '%s' "$entry" | python3 -c "import json,sys;print(json.load(sys.stdin).get('exp_id',''))")

echo "($DOMAIN,$DEVICE) state=$state exp=$exp_id tmux=$tmux_session"
if [ "$state" != "running" ]; then
  echo "实验不在运行中，不 attach。完整状态："
  printf '%s' "$entry" | python3 -m json.tool
  exit 0
fi
if [ -z "$tmux_session" ] || ! tmux has-session -t "$tmux_session" 2>/dev/null; then
  echo "tmux 会话 $tmux_session 不存在（可能已关闭）"
  exit 1
fi
exec tmux attach -t "$tmux_session"

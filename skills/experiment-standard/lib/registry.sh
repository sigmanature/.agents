#!/usr/bin/env bash
# registry.sh — 实验游标（run_cursor.json）读写库。
#
# 游标 = 全局注册表，键 (domain, device) → 当前 running 实验信息。
# 串行规则：同一 (domain, device) 下同一时刻最多一个 running 实验；
# 不同键互不阻塞（并行）。claim 用 flock 保证原子性（防两个会话同时抢同一设备）。
#
# 位置：~/.worklog/run_cursor.json（.worklog 是状态机地盘）
# 字段：domain / device / state(running|done|failed) / exp_id / run_dir /
#       tmux_session / session_id / agent_tool / pid / heartbeat_ts / claimed_at
set -u -o pipefail

CURSOR_FILE="${CURSOR_FILE:-$HOME/.worklog/run_cursor.json}"
CURSOR_LOCK="${CURSOR_FILE}.lock"

_cursor_init() {
  mkdir -p "$(dirname "$CURSOR_FILE")"
  [ -f "$CURSOR_FILE" ] || printf '{"entries": {}}\n' >"$CURSOR_FILE"
}

_cursor_key() { printf '%s:%s' "$1" "$2"; }

# cursor_claim <domain> <device> <exp_id> <run_dir> <tmux_session> <session_id> <agent_tool>
# 同键已有 running → rc=2（拒绝，防止同一设备两个实验并发）；成功 → rc=0。
cursor_claim() {
  local domain=$1 device=$2 exp_id=$3 run_dir=$4 tmux_session=$5 session_id=$6 agent_tool=$7
  local key
  key=$(_cursor_key "$domain" "$device")
  _cursor_init
  exec 9>"$CURSOR_LOCK"
  flock -x 9 || return 9
  if python3 - "$CURSOR_FILE" "$key" <<'PY'
import json, sys
f, key = sys.argv[1], sys.argv[2]
d = json.load(open(f))
e = d["entries"].get(key)
sys.exit(2 if e and e.get("state") == "running" else 0)
PY
  then
    :
  else
    local rc=$?
    flock -u 9 2>/dev/null
    echo "cursor_claim REFUSED: ($domain,$device) 已有 running 实验"
    return $rc
  fi
  python3 - "$CURSOR_FILE" "$key" "$domain" "$device" "$exp_id" "$run_dir" \
    "$tmux_session" "$session_id" "$agent_tool" "$$" <<'PY'
import json, sys
from datetime import datetime, timezone
f, key, domain, device = sys.argv[1:5]
exp_id, run_dir, tmux_session, session_id, agent_tool, pid = sys.argv[5:12]
d = json.load(open(f))
now = datetime.now(timezone.utc).isoformat(timespec="seconds")
d["entries"][key] = {
    "domain": domain, "device": device, "state": "running",
    "exp_id": exp_id, "run_dir": run_dir,
    "tmux_session": tmux_session, "session_id": session_id,
    "agent_tool": agent_tool, "pid": pid,
    "heartbeat_ts": now, "claimed_at": now,
}
json.dump(d, open(f, "w"), ensure_ascii=False, indent=1)
print(f"cursor_claim OK ({domain},{device}) exp={exp_id}")
PY
  local rc=$?
  flock -u 9 2>/dev/null
  return $rc
}

# cursor_release <domain> <device> <state(done|failed)> [exit_reason]
cursor_release() {
  local domain=$1 device=$2 state=$3 reason=${4:-}
  local key
  key=$(_cursor_key "$domain" "$device")
  _cursor_init
  exec 9>"$CURSOR_LOCK"
  flock -x 9 || return 9
  python3 - "$CURSOR_FILE" "$key" "$state" "$reason" <<'PY'
import json, sys
from datetime import datetime, timezone
f, key, state, reason = sys.argv[1:5]
d = json.load(open(f))
e = d["entries"].get(key)
if e:
    e["state"] = state
    e["exit_reason"] = reason or ""
    e["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    json.dump(d, open(f, "w"), ensure_ascii=False, indent=1)
    print(f"cursor_release OK ({key}) -> {state}")
else:
    print(f"cursor_release WARN: 无条目 {key}")
PY
  local rc=$?
  flock -u 9 2>/dev/null
  return $rc
}

# cursor_heartbeat <domain> <device>：实验侧周期调用，刷新 heartbeat_ts。
cursor_heartbeat() {
  local domain=$1 device=$2 key
  key=$(_cursor_key "$domain" "$device")
  _cursor_init
  exec 9>"$CURSOR_LOCK"
  flock -x 9 || return 9
  python3 - "$CURSOR_FILE" "$key" <<'PY'
import json, sys
from datetime import datetime, timezone
f, key = sys.argv[1], sys.argv[2]
d = json.load(open(f))
e = d["entries"].get(key)
if e and e.get("state") == "running":
    e["heartbeat_ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    json.dump(d, open(f, "w"), ensure_ascii=False, indent=1)
PY
  flock -u 9 2>/dev/null
}

# cursor_get <domain> <device>：打印该键 JSON（无则空）。
cursor_get() {
  local key
  key=$(_cursor_key "$1" "$2")
  _cursor_init
  python3 - "$CURSOR_FILE" "$key" <<'PY'
import json, sys
f, key = sys.argv[1], sys.argv[2]
d = json.load(open(f))
e = d["entries"].get(key)
print(json.dumps(e, ensure_ascii=False) if e else "")
PY
}

# cursor_list：打印全部条目 JSON（游标 UI 数据源）。
cursor_list() {
  _cursor_init
  cat "$CURSOR_FILE"
}

#!/usr/bin/env bash
# experiment_lib.sh — 长测实验公共库（D2 域交付物）。
# 接口一律 exp_*。被 source 使用（薄壳见 scripts/run_topic_longtest.sh）。
# 本库是从 run_order0_distribution_longtest.sh 抽取的通用逻辑：
#   setsid+PID/PGID+trap 生命周期、log_paths.json、进度、指纹幂等、
#   FAIL.json 失败信物与失败链汇总、gate 自检、单轮编排。
# 约定（§1）：库本身与薄壳均为 bash，set -u -o pipefail；主长测脚本禁 set -e。
# params_lib（D1 交付）按 §3 固定签名经 python3 桥接调用，此处不依赖其实现；
#   可用 EXP_PARAMS_PY / EXP_CHECK_LAYOUT_PY 覆盖（测试用 fake）。

set -u -o pipefail

# 每个模块的"眼"（T1）：诊断日志默认 event_layer/toollog/exp_lib.log（相对 CWD），
# 可被 EXP_TOOLLOG 覆盖（测试用临时目录）。
EXP_TOOLLOG=${EXP_TOOLLOG:-event_layer/toollog/exp_lib.log}
# 桥接 D1 产物的脚本路径（可被测试覆盖）。
EXP_SKILL_DIR=${EXP_SKILL_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
EXP_PARAMS_PY=${EXP_PARAMS_PY:-$EXP_SKILL_DIR/lib/params_lib.py}
EXP_CHECK_LAYOUT_PY=${EXP_CHECK_LAYOUT_PY:-$EXP_SKILL_DIR/lib/check_layout.py}
# verify_runtime 的 runner（params_lib 契约里的注入可调用）；真实环境是 adb 包装，
# 测试用 fake；默认 cat（空转）。
EXP_PROBE_RUNNER_CMD=${EXP_PROBE_RUNNER_CMD:-cat}
# 实验后端分发（可选）：薄壳设 EXP_BACKEND=<名> + EXP_BACKEND_MODULE=<backend.py 路径>，
# 打开后 gate 的 verify 与每轮 manifest 语义化整体走后端；不设则行为与旧版完全一致。
EXP_BACKEND=${EXP_BACKEND:-}
EXP_BACKEND_MODULE=${EXP_BACKEND_MODULE:-}
# 后端 device_ctx（verify 用）：serial / domain / use_su。
EXP_SERIAL=${EXP_SERIAL:-${FOLIO_S:-}}
EXP_DOMAIN=${EXP_DOMAIN:-pixel}
EXP_USE_SU=${EXP_USE_SU:-true}
# 薄壳自动登记游标（实验域+设备号）：EXP_SERIAL 空则跳过（无设备场景保持旧行为）。
# EXP_EXP_ID 可覆盖实验名（默认轮次目录名）；EXP_SESSION_ID/EXP_AGENT_TOOL 供游标展示。
EXP_EXP_ID=${EXP_EXP_ID:-}
EXP_SESSION_ID=${EXP_SESSION_ID:-}
EXP_AGENT_TOOL=${EXP_AGENT_TOOL:-opencode}
# 游标库（registry.sh）存在则 source（claim/release/heartbeat 自动接入）。
if [ -f "$EXP_SKILL_DIR/lib/registry.sh" ]; then
  # shellcheck source=/dev/null
  source "$EXP_SKILL_DIR/lib/registry.sh"
fi

EXP_ACTIVE_PIDS=""
EXP_CLEANUP_DONE=0

exp_tool_log() {
  mkdir -p "$(dirname "$EXP_TOOLLOG")"
  printf '%s %s\n' "$(date -Is)" "$*" >>"$EXP_TOOLLOG"
}

# --- 实验后端注册（可选分发） ---

# exp_backend_register：EXP_BACKEND + EXP_BACKEND_MODULE 齐时注册后端模块。
# 幂等（已注册跳过）；未配置时静默返回 0（保持旧行为）。
exp_backend_register() {
  [ -n "$EXP_BACKEND" ] || return 0
  [ -n "$EXP_BACKEND_MODULE" ] || {
    exp_tool_log "exp_backend_register SKIP: EXP_BACKEND=$EXP_BACKEND 但 EXP_BACKEND_MODULE 未设置"
    return 1
  }
  python3 -c "
import os, sys
sys.path.insert(0, '$EXP_SKILL_DIR/lib')
import backend_registry
name = os.environ.get('EXP_BACKEND', '')
mod = os.environ.get('EXP_BACKEND_MODULE', '')
if not backend_registry.is_registered(name):
    backend_registry.register(name, mod)
" 2>&1 | sed 's/^/backend: /'
  exp_tool_log "exp_backend_register name=$EXP_BACKEND module=$EXP_BACKEND_MODULE"
}

# exp_backend_device_ctx：薄壳可覆盖返回 JSON；默认从 EXP_SERIAL/EXP_DOMAIN/EXP_USE_SU 构造。
exp_backend_device_ctx() {
  printf '{"serial": "%s", "platform": "%s", "domain": "%s", "use_su": %s}' \
    "${EXP_SERIAL:-}" "${EXP_DOMAIN:-pixel}" "${EXP_DOMAIN:-pixel}" "${EXP_USE_SU:-true}"
}

# exp_device_register：薄壳运行即登记游标（实验域+设备号）。
#   - EXP_SERIAL 空 → 跳过（无设备场景保持旧行为）
#   - 同键已有 running 且 run_dir 相同 → 幂等跳过（自己重入）
#   - 同键已有 running 且 run_dir 不同 → 拒绝（串行互斥保护，return 2）
#   - 在 tmux 内运行 → 自动记录当前 tmux 会话名（exp_attach 可一键连）
exp_device_register() {
  [ -n "${EXP_SERIAL:-}" ] || return 0
  [ -n "$EXP_RUN_ROOT" ] || return 0
  local exp_id tmux_name
  exp_id=${EXP_EXP_ID:-$(basename "$EXP_RUN_ROOT")}
  tmux_name=""
  if [ -n "${TMUX:-}" ] && command -v tmux >/dev/null 2>&1; then
    tmux_name=$(tmux display-message -p '#S' 2>/dev/null || true)
  fi
  local existing
  existing=$(cursor_get "$EXP_DOMAIN" "$EXP_SERIAL")
  if [ -n "$existing" ]; then
    local e_state e_run
    e_state=$(printf '%s' "$existing" | python3 -c "import json,sys;print(json.load(sys.stdin).get('state',''))")
    e_run=$(printf '%s' "$existing" | python3 -c "import json,sys;print(json.load(sys.stdin).get('run_dir',''))")
    if [ "$e_state" = "running" ] && [ "$e_run" = "$EXP_RUN_ROOT" ]; then
      exp_tool_log "exp_device_register SKIP 幂等 (同 run_dir)"
      return 0
    fi
    if [ "$e_state" = "running" ]; then
      echo "exp_device_register REFUSED: ($EXP_DOMAIN,$EXP_SERIAL) 已有另一实验在跑（$e_run），串行互斥"
      exp_tool_log "exp_device_register REFUSED running run_dir=$e_run"
      return 2
    fi
  fi
  cursor_claim "$EXP_DOMAIN" "$EXP_SERIAL" "$exp_id" "$EXP_RUN_ROOT" \
    "${tmux_name:-}" "${EXP_SESSION_ID:-}" "${EXP_AGENT_TOOL:-}"
  exp_tool_log "exp_device_register OK domain=$EXP_DOMAIN serial=$EXP_SERIAL exp_id=$exp_id"
}

# exp_device_release：driver 结束时释放游标（exit_code 判定 done/failed）。
exp_device_release() {
  [ -n "${EXP_SERIAL:-}" ] || return 0
  local rc_file="$EXP_RUN_ROOT/state/exit_code" rc=0
  [ -s "$rc_file" ] && rc=$(cat "$rc_file" 2>/dev/null || echo 0)
  local state=done; [ "$rc" -ne 0 ] && state=failed
  cursor_release "$EXP_DOMAIN" "$EXP_SERIAL" "$state" "exit_rc=$rc"
  exp_tool_log "exp_device_release OK state=$state rc=$rc"
}

# --- 生命周期：start / run / stop / status ---

# exp_start <run_root> -- <cmd...>：setsid 后台启动，PID/PGID 落盘，幂等（已运行则跳过）。
exp_start() {
  local run_root=$1; shift
  [ "$1" = "--" ] && shift
  if [ -z "$run_root" ]; then exp_tool_log "exp_start FAIL: no run_root"; return 2; fi
  if [ $# -eq 0 ]; then exp_tool_log "exp_start FAIL: no command"; return 2; fi
  local state_dir="$run_root/state" log_dir="$run_root/logs"
  mkdir -p "$state_dir" "$log_dir"
  local pid_file="$state_dir/driver.pid" pgid_file="$state_dir/driver.pgid"
  local old_pid=""
  if [ -s "$pid_file" ]; then
    old_pid=$(cat "$pid_file" 2>/dev/null || true)
    if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
      echo "already-running pid=$old_pid pgid=$(cat "$pgid_file" 2>/dev/null || true)"
      exp_print_log_paths "$run_root"
      exp_tool_log "exp_start SKIP already-running pid=$old_pid run_root=$run_root"
      return 0
    fi
  fi
  local driver_log="$log_dir/driver.log"
  exp_write_log_paths "$run_root"
  : >"$driver_log"
  setsid "$@" </dev/null >>"$driver_log" 2>&1 &
  local pid=$!
  printf '%s\n' "$pid" >"$pid_file"
  sleep 1
  ps -o pgid= -p "$pid" | tr -d ' ' >"$pgid_file" 2>/dev/null || true
  echo "started pid=$pid pgid=$(cat "$pgid_file" 2>/dev/null || true)"
  exp_print_log_paths "$run_root"
  exp_tool_log "exp_start OK pid=$pid run_root=$run_root cmd=$*"
  return 0
}

# exp_run_driver <run_root> [main_fn]：driver 入口；装 trap(INT TERM HUP EXIT)，
# 调主函数（薄壳回调，默认 exp_driver_main），退出码/停止原因落盘。
exp_run_driver() {
  local run_root=$1 main_fn=${2:-exp_driver_main}
  EXP_RUN_ROOT=$run_root
  exp_backend_register || true
  exp_device_register || {
    exp_tool_log "exp_run_driver REFUSED: 设备登记失败 rc=$?"
    return 2
  }
  local state_dir="$run_root/state"
  mkdir -p "$state_dir"
  : >"$state_dir/exit_code"
  exp_write_status "$run_root" starting "driver"
  trap 'exp_cleanup_driver "$EXP_RUN_ROOT"' EXIT
  trap 'exp_on_signal "$EXP_RUN_ROOT" INT' INT
  trap 'exp_on_signal "$EXP_RUN_ROOT" TERM' TERM
  trap 'exp_on_signal "$EXP_RUN_ROOT" HUP' HUP
  local rc=127
  if declare -F "$main_fn" >/dev/null 2>&1; then
    "$main_fn" "$run_root"
    rc=$?
  else
    exp_tool_log "exp_run_driver FAIL: main_fn=$main_fn not defined"
  fi
  printf '%s\n' "$rc" >"$state_dir/exit_code"
  exp_tool_log "exp_run_driver DONE rc=$rc run_root=$run_root"
  return "$rc"
}

# exp_cleanup_driver <run_root>：EXIT trap；幂等（EXP_CLEANUP_DONE 防重入）。
exp_cleanup_driver() {
  local run_root=$1 state_dir="$1/state" rc=$?
  if [ "$EXP_CLEANUP_DONE" -eq 1 ]; then return; fi
  EXP_CLEANUP_DONE=1
  trap - EXIT INT TERM HUP
  exp_stop_active_children
  if [ ! -s "$state_dir/exit_code" ]; then
    printf '%s\n' "$rc" >"$state_dir/exit_code"
  fi
  if [ "$rc" -ne 0 ] && [ ! -s "$state_dir/stop_reason" ]; then
    printf 'exit_rc=%s %s\n' "$rc" "$(date -Is)" >"$state_dir/stop_reason"
  fi
  exp_device_release || true
  exp_tool_log "exp_cleanup_driver rc=$rc run_root=$run_root"
}

exp_on_signal() {
  local run_root=$1 sig=$2
  printf 'signal=%s %s\n' "$sig" "$(date -Is)" >"$run_root/state/stop_reason"
  exp_stop_active_children
  exit 143
}

# exp_write_status <run_root> <phase> [detail]：status.env + heartbeat。
exp_write_status() {
  local run_root=$1 phase=$2 detail=${3:-}
  local state_dir="$run_root/state"
  mkdir -p "$state_dir"
  {
    printf 'phase=%s\n' "$phase"
    printf 'detail=%s\n' "$detail"
    printf 'updated=%s\n' "$(date -Is)"
    printf 'run_root=%s\n' "$run_root"
  } >"$state_dir/status.env"
  printf '%s phase=%s detail=%s\n' "$(date -Is)" "$phase" "$detail" >"$state_dir/heartbeat"
  if [ -n "${EXP_SERIAL:-}" ] && declare -F cursor_heartbeat >/dev/null 2>&1; then
    cursor_heartbeat "$EXP_DOMAIN" "$EXP_SERIAL" 2>/dev/null || true
  fi
}

# exp_stop <run_root>：PGID TERM → 超时 → KILL（参考原脚本 stop_cmd）。
exp_stop() {
  local run_root=$1 state_dir="$1/state" pid="" pgid="" waited=0
  [ -s "$state_dir/driver.pid" ] && pid=$(cat "$state_dir/driver.pid" 2>/dev/null || true)
  [ -s "$state_dir/driver.pgid" ] && pgid=$(cat "$state_dir/driver.pgid" 2>/dev/null || true)
  printf 'manual-stop %s\n' "$(date -Is)" >"$state_dir/stop_reason"
  if [ -n "$pgid" ]; then
    kill -TERM -- "-$pgid" 2>/dev/null || true
    while [ "$waited" -lt 30 ]; do
      if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then break; fi
      sleep 1; waited=$((waited + 1))
    done
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill -KILL -- "-$pgid" 2>/dev/null || true
    fi
  elif [ -n "$pid" ]; then
    kill -TERM "$pid" 2>/dev/null || true
  fi
  exp_status "$run_root"
}

# exp_status <run_root>：PID/PGID + 状态/心跳（参考原脚本 status_cmd）。
exp_status() {
  local run_root=$1 state_dir="$1/state"
  echo "run_root=$run_root"
  echo "log_paths=$run_root/log_paths.json"
  if [ -s "$state_dir/driver.pid" ]; then
    local pid
    pid=$(cat "$state_dir/driver.pid" 2>/dev/null || true)
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      echo "running=1 pid=$pid pgid=$(cat "$state_dir/driver.pgid" 2>/dev/null || true)"
    else
      echo "running=0 stale_pid=$pid pgid=$(cat "$state_dir/driver.pgid" 2>/dev/null || true)"
    fi
  else
    echo "running=0"
  fi
  [ -s "$state_dir/status.env" ] && cat "$state_dir/status.env" || true
  [ -s "$state_dir/heartbeat" ] && echo "heartbeat=$(cat "$state_dir/heartbeat")" || true
  [ -s "$state_dir/stop_reason" ] && echo "stop_reason=$(cat "$state_dir/stop_reason")" || true
  [ -s "$state_dir/exit_code" ] && echo "exit_code=$(cat "$state_dir/exit_code")" || true
  exp_print_log_paths "$run_root"
}

# --- 子进程：spawn / stop_child / stop_active ---

# exp_spawn <logfile> -- <cmd...>：后台启动并把 pid 记入 EXP_ACTIVE_PIDS（供 driver 清理）。
exp_spawn() {
  local logfile=$1; shift
  [ "$1" = "--" ] && shift
  mkdir -p "$(dirname "$logfile")"
  "$@" >>"$logfile" 2>&1 &
  local pid=$!
  EXP_ACTIVE_PIDS="${EXP_ACTIVE_PIDS:-} $pid"
  exp_tool_log "exp_spawn pid=$pid logfile=$logfile cmd=$*"
  printf '%s\n' "$pid"
}

# exp_stop_child <pid> <label>：TERM → 30s 超时 → KILL（参考原脚本 stop_child）。
exp_stop_child() {
  local pid=$1 label=${2:-child}
  [ -n "$pid" ] || return 0
  if ! kill -0 "$pid" 2>/dev/null; then
    wait "$pid" 2>/dev/null || true
    return 0
  fi
  local waited=0
  kill -TERM "$pid" 2>/dev/null || true
  while [ "$waited" -lt 30 ]; do
    if ! kill -0 "$pid" 2>/dev/null; then
      wait "$pid" 2>/dev/null || true
      return 0
    fi
    sleep 1; waited=$((waited + 1))
  done
  kill -KILL "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  exp_tool_log "exp_stop_child KILLED pid=$pid label=$label"
  return 0
}

exp_stop_active_children() {
  local pid
  for pid in ${EXP_ACTIVE_PIDS:-}; do
    exp_stop_child "$pid" "spawned"
  done
  EXP_ACTIVE_PIDS=""
}

# --- 日志运行 / 日志清单 ---

# exp_run_logged <label> <logfile> -- <cmd...>：前台跑命令；失败自动 tail 取证（写 stderr+toollog）。
exp_run_logged() {
  local label=$1 logfile=$2; shift 2
  [ "$1" = "--" ] && shift
  mkdir -p "$(dirname "$logfile")"
  exp_tool_log "exp_run_logged START label=$label logfile=$logfile cmd=$*"
  "$@" >"$logfile" 2>&1
  local rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "FAIL $label rc=$rc log=$logfile" >&2
    tail -n 30 "$logfile" >&2 || true
    exp_tool_log "exp_run_logged FAIL label=$label rc=$rc logfile=$logfile (tail below)"
    return "$rc"
  fi
  exp_tool_log "exp_run_logged OK label=$label rc=0 logfile=$logfile"
  return 0
}

# exp_write_log_paths <dir> [name=path ...]：写 dir/log_paths.json（run_dir + 全部日志绝对路径）。
exp_write_log_paths() {
  local dir=$1; shift
  mkdir -p "$dir" "$dir/logs"
  local args=() spec name path
  for spec in "$@"; do
    name=${spec%%=*}
    path=${spec#*=}
    args+=("$name" "$path")
  done
  local driver_log="$dir/logs/driver.log"
  python3 - "$dir/log_paths.json" "$dir" "$driver_log" "${args[@]}" <<'PY'
import json, os, sys
out_path, run_dir, driver_log = sys.argv[1:4]
pairs = sys.argv[4:]
logs = {"driver": os.path.abspath(driver_log)}
for i in range(0, len(pairs), 2):
    logs[pairs[i]] = os.path.abspath(pairs[i + 1])
payload = {"run_dir": os.path.abspath(run_dir), "logs": logs}
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)
    f.write("\n")
PY
  exp_tool_log "exp_write_log_paths dir=$dir names=${*:-driver}"
}

# exp_print_log_paths <dir>：打印 log_paths.json 每行 + tail -F 观察命令。
exp_print_log_paths() {
  local dir=$1
  echo "run_dir=$(readlink -m "$dir")"
  echo "log_paths=$(readlink -m "$dir/log_paths.json")"
  if [ -f "$dir/log_paths.json" ]; then
    python3 - "$dir/log_paths.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1], encoding="utf-8"))
for name, path in p.get("logs", {}).items():
    print(f"log[{name}]={path}")
print(f"tail -F {p['logs']['driver']}")
PY
  fi
  exp_tool_log "exp_print_log_paths dir=$dir"
}

# --- 进度 ---

# exp_progress <run_root> <round_name> <phase> <pct>：写轮次层 progress.json
#   （ARCHITECT 硬约定：rounds/<轮次>/progress.json，供看板按轮次扫描）。
exp_progress() {
  local run_root=$1 round_name=$2 phase=$3 pct=$4
  local now started_at progress_file
  now=$(date -Is)
  started_at=${EXP_PROGRESS_STARTED_AT:-$now}
  EXP_PROGRESS_STARTED_AT=$started_at
  progress_file="$run_root/rounds/$round_name/progress.json"
  mkdir -p "$(dirname "$progress_file")"
  python3 - "$progress_file" "$round_name" "$phase" "$pct" "$now" "$started_at" <<'PY'
import json, os, sys
out_path, round_name, phase, pct, now, started_at = sys.argv[1:]
payload = {
    "round_name": round_name, "phase": phase, "pct": int(pct),
    "updated_at": now, "started_at": started_at,
}
tmp = out_path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)
    f.write("\n")
os.replace(tmp, out_path)
PY
  exp_tool_log "exp_progress round=$round_name phase=$phase pct=$pct"
}

# exp_progress_bar <pct> [width]：渲染 [####----]NN% 条形。
exp_progress_bar() {
  local pct=$1 width=${2:-20}
  local filled empty i
  filled=$((pct * width / 100))
  empty=$((width - filled))
  [ "$filled" -lt 0 ] && filled=0
  [ "$empty" -lt 0 ] && empty=0
  printf '['
  for ((i = 0; i < filled; i++)); do printf '#'; done
  for ((i = 0; i < empty; i++)); do printf -- '-'; done
  printf ']%3d%%\n' "$pct"
}

# --- 指纹幂等 ---

# exp_is_done <config_fingerprint> [run_root]：marker 在 <run_root>/state/done/<fp>；
# 配置变（指纹变）则自动重跑。run_root 默认取 EXP_RUN_ROOT。
exp_is_done() {
  local fp=$1 run_root=${2:-${EXP_RUN_ROOT:-}}
  if [ -z "$run_root" ]; then exp_tool_log "exp_is_done FAIL: no run_root"; return 2; fi
  if [ -f "$run_root/state/done/$fp" ]; then
    exp_tool_log "exp_is_done YES fp=$fp"
    return 0
  fi
  exp_tool_log "exp_is_done NO fp=$fp"
  return 1
}

# exp_mark_done <config_fingerprint> [run_root]：写幂等 marker。
exp_mark_done() {
  local fp=$1 run_root=${2:-${EXP_RUN_ROOT:-}}
  if [ -z "$run_root" ]; then exp_tool_log "exp_mark_done FAIL: no run_root"; return 2; fi
  mkdir -p "$run_root/state/done"
  {
    printf 'fingerprint=%s\n' "$fp"
    printf 'round=%s\n' "${EXP_CURRENT_ROUND:-}"
    printf 'marked_at=%s\n' "$(date -Is)"
  } >"$run_root/state/done/$fp"
  exp_tool_log "exp_mark_done fp=$fp round=${EXP_CURRENT_ROUND:-}"
}

# --- 失败信物与失败链 ---

# exp_fail <rc> <reason> <log_file> [pattern]：写 $EXP_FAIL_DIR/FAIL.json
#   {rc, reason, evidence{log_file,line_range,excerpt}, child_fail_ref}。
#   evidence 优先取 pattern 首个匹配行 ± 邻域（带行号原文），无匹配则取文件尾部。
#   child_fail_ref 来自 EXP_CHILD_FAIL_REF（上层编排预置）。
exp_fail() {
  local rc=$1 reason=$2 log_file=$3 pattern=${4:-}
  local fail_dir=${EXP_FAIL_DIR:-${EXP_RUN_ROOT:-.}/state}
  mkdir -p "$fail_dir"
  local line_range="" excerpt="" line_no="" start="" end="" total="" n=""
  if [ -n "$log_file" ] && [ -f "$log_file" ]; then
    if [ -n "$pattern" ]; then
      line_no=$(grep -n -E "$pattern" "$log_file" 2>/dev/null | head -1 | cut -d: -f1 || true)
      if [ -n "$line_no" ]; then
        start=$((line_no - 2)); [ "$start" -lt 1 ] && start=1
        end=$((line_no + 3))
        line_range="$start-$end"
        excerpt=$(sed -n "${start},${end}p" "$log_file" 2>/dev/null)
      fi
    fi
    if [ -z "$line_range" ]; then
      n=$(wc -l <"$log_file" 2>/dev/null || echo 0)
      n=${n:-0}
      start=$((n - 9)); [ "$start" -lt 1 ] && start=1
      line_range="$start-$n"
      excerpt=$(sed -n "${start},${n}p" "$log_file" 2>/dev/null)
    fi
  fi
  local excerpt_file
  excerpt_file=$(mktemp)
  printf '%s\n' "$excerpt" >"$excerpt_file"
  python3 - "$fail_dir/FAIL.json" "$rc" "$reason" "$log_file" "$line_range" "$excerpt_file" "${EXP_CHILD_FAIL_REF:-}" <<'PY'
import json, os, sys
out_path, rc, reason, log_file, line_range, excerpt_file, child_ref = sys.argv[1:]
excerpt = open(excerpt_file, encoding="utf-8").read().rstrip("\n")
os.unlink(excerpt_file)
evidence = {
    "log_file": os.path.abspath(log_file) if log_file else None,
    "line_range": line_range,
    "excerpt": excerpt,
}
payload = {"rc": int(rc), "reason": reason, "evidence": evidence}
if child_ref:
    payload["child_fail_ref"] = child_ref
tmp = out_path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(payload, f, indent=2)
    f.write("\n")
os.replace(tmp, out_path)
PY
  exp_tool_log "exp_fail rc=$rc reason=$reason log=$log_file line_range=$line_range child_ref=${EXP_CHILD_FAIL_REF:-}"
}

# exp_render_fail_chain <round_dir>：从该轮 FAIL.json 顺 child_fail_ref 串成
#   FAIL_SUMMARY.md（round 级覆盖写 + 主题顶层追加，带防重复 marker）。
exp_render_fail_chain() {
  local round_dir=$1
  if [ ! -f "$round_dir/FAIL.json" ]; then
    exp_tool_log "exp_render_fail_chain SKIP: no FAIL.json in $round_dir"
    return 1
  fi
  local topic_dir
  topic_dir=$(dirname "$(dirname "$round_dir")")
  python3 - "$round_dir" "$round_dir/FAIL_SUMMARY.md" "$topic_dir/FAIL_SUMMARY.md" <<'PY'
import json, os, sys
round_dir, chain_out, top_out = sys.argv[1:]

def render_node(fail_dir, depth):
    p = os.path.join(fail_dir, "FAIL.json")
    if not os.path.isfile(p):
        return [], None
    data = json.load(open(p, encoding="utf-8"))
    h = "#" * min(depth + 1, 6)
    lines = [f"{h} {fail_dir}",
             f"- rc={data.get('rc')} reason={data.get('reason')}"]
    ev = data.get("evidence") or {}
    if ev.get("log_file"):
        lines.append(f"- evidence: {ev['log_file']} [{ev.get('line_range', '')}]")
        for line in (ev.get("excerpt") or "").splitlines():
            lines.append(f"  | {line}")
    lines.append("")
    ref = data.get("child_fail_ref")
    child_dir = os.path.abspath(os.path.join(fail_dir, ref)) if ref else None
    return lines, child_dir

out = [f"# FAIL chain: {os.path.basename(round_dir)}", ""]
queue = [(round_dir, 0)]
while queue:
    cur, depth = queue.pop(0)
    lines, child = render_node(cur, depth)
    out.extend(lines)
    if child:
        queue.insert(0, (child, depth + 1))

with open(chain_out, "w", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
name = os.path.basename(round_dir)
marker = f"FAIL chain: {name}"
if os.path.isfile(top_out):
    if marker in open(top_out, encoding="utf-8").read():
        print("skip_top")
        raise SystemExit(0)
with open(top_out, "a", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
print("ok")
PY
  exp_tool_log "exp_render_fail_chain round_dir=$round_dir chain=$round_dir/FAIL_SUMMARY.md topic=$topic_dir/FAIL_SUMMARY.md"
}

# --- params_lib 桥接（D1 契约，按 §3 签名调用，可 mock） ---

# exp_params <fn> [args...]：fn ∈ expand_rounds(输出轮次名) | fingerprint <round> |
#   to_manifest <round> <out_dir>。读取 $EXP_PARAMS_MD。
exp_params() {
  local fn=$1; shift
  PARAMS_LIB_PY="$EXP_PARAMS_PY" EXP_PARAMS_MD="${EXP_PARAMS_MD:-}" \
    EXP_BACKEND="${EXP_BACKEND:-}" EXP_BACKEND_MODULE="${EXP_BACKEND_MODULE:-}" \
    EXP_DOMAIN="${EXP_DOMAIN:-pixel}" EXP_SERIAL="${EXP_SERIAL:-}" \
    python3 - "$fn" "$@" <<'PY'
import importlib.util, json, os, sys
sys.path.insert(0, os.path.dirname(os.environ["PARAMS_LIB_PY"]))
import params_lib

def _load_backend():
    mod_path = os.environ.get("EXP_BACKEND_MODULE", "")
    if not mod_path:
        return None
    name = os.environ.get("EXP_BACKEND", "backend")
    spec = importlib.util.spec_from_file_location(name, mod_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

fn = sys.argv[1]
args = sys.argv[2:]
parsed = params_lib.parse(os.environ["EXP_PARAMS_MD"])
backend = _load_backend()
for r in params_lib.expand_rounds(parsed):
    if fn == "expand_rounds":
        print(r["round_name"])
    elif fn == "fingerprint" and r["round_name"] == args[0]:
        config = params_lib.semanticize(r["full_config"], backend,
                                        parsed.get("probes", []))
        print(params_lib.config_fingerprint(config))
        break
    elif fn == "to_manifest" and r["round_name"] == args[0]:
        config = params_lib.semanticize(r["full_config"], backend,
                                        parsed.get("probes", []))
        device = None
        if os.environ.get("EXP_SERIAL"):
            device = {"domain": os.environ.get("EXP_DOMAIN", ""),
                      "serial": os.environ["EXP_SERIAL"]}
        print(params_lib.to_manifest(args[0], config, args[1], device=device))
        break
PY
}

# --- gate：拒启动检查 ---

# exp_gate <run_root> <topic_dir> <params_md>：依次执行
#   (0) 薄壳 preflight_domain 回调（若定义）
#   (1) check_layout <topic_dir>
#   (2) params_lib.parse + verify_runtime（runner=EXP_PROBE_RUNNER_CMD，
#       probes = PARAMS.md 自带 + 薄壳 runtime_probes() 补充行）
#   (3) log_paths.json 完整性（存在、run_dir 一致、日志全为绝对路径）
#   任一失败打印详细原因并 return 1。
exp_gate() {
  local run_root=$1 topic_dir=$2 params_md=$3
  local ok=1 out="" rc=0
  exp_backend_register || true
  # (0) 薄壳域前置检查
  if declare -F preflight_domain >/dev/null 2>&1; then
    if ! preflight_domain; then
      echo "GATE-FAIL preflight_domain"
      ok=0
    fi
  fi
  # (1) check_layout
  if [ "$ok" -eq 1 ]; then
    if [ -f "$EXP_CHECK_LAYOUT_PY" ]; then
      out=$(python3 "$EXP_CHECK_LAYOUT_PY" "$topic_dir" 2>&1)
      rc=$?
      if [ "$rc" -ne 0 ]; then
        echo "GATE-FAIL check_layout rc=$rc"
        printf '%s\n' "$out" | sed 's/^/  layout: /'
        ok=0
      fi
    else
      echo "GATE-FAIL check_layout missing: $EXP_CHECK_LAYOUT_PY"
      ok=0
    fi
  fi
  # (2) verify_runtime
  if [ "$ok" -eq 1 ]; then
    local probes_extra=""
    if declare -F runtime_probes >/dev/null 2>&1; then
      probes_extra=$(runtime_probes) || true
    fi
    out=$(PARAMS_LIB_PY="$EXP_PARAMS_PY" EXP_PARAMS_MD="$params_md" \
      PROBE_RUNNER_CMD="$EXP_PROBE_RUNNER_CMD" RUNTIME_PROBES_EXTRA="$probes_extra" \
      EXP_BACKEND="${EXP_BACKEND:-}" EXP_BACKEND_MODULE="${EXP_BACKEND_MODULE:-}" \
      EXP_DEVICE_CTX_JSON="$(exp_backend_device_ctx)" \
      python3 - <<'PY'
import importlib.util, json, os, shlex, subprocess, sys
sys.path.insert(0, os.path.dirname(os.environ["PARAMS_LIB_PY"]))
import params_lib
parsed = params_lib.parse(os.environ["EXP_PARAMS_MD"])
probes = list(parsed.get("probes", []))
for line in os.environ.get("RUNTIME_PROBES_EXTRA", "").splitlines():
    line = line.strip()
    if not line:
        continue
    parts = line.split("\t")
    if len(parts) >= 4:
        probes.append({"param": parts[0], "domain": parts[1],
                       "check": parts[2], "owner": parts[3]})
mod_path = os.environ.get("EXP_BACKEND_MODULE", "")
backend = None
if mod_path:
    name = os.environ.get("EXP_BACKEND", "backend")
    spec = importlib.util.spec_from_file_location(name, mod_path)
    backend = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backend)
runner_cmd = os.environ["PROBE_RUNNER_CMD"]
def runner(*args):
    cmd = shlex.split(runner_cmd) + [json.dumps(a, ensure_ascii=False) for a in args]
    out = subprocess.run(cmd, capture_output=True, text=True)
    return out.stdout.strip()
device_ctx = {}
ctx_raw = os.environ.get("EXP_DEVICE_CTX_JSON", "{}")
try:
    device_ctx = json.loads(ctx_raw)
except ValueError:
    pass
results = params_lib.verify_runtime(parsed.get("defaults", {}), probes, runner,
                                    backend=backend, device_ctx=device_ctx)
all_ok = True
for param, expected, actual, ok in results:
    print(f"probe param={param} expected={expected} actual={actual} ok={ok}")
    if not ok:
        all_ok = False
sys.exit(0 if all_ok else 1)
PY
)
    rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "GATE-FAIL verify_runtime rc=$rc"
      printf '%s\n' "$out" | sed 's/^/  probe: /'
      ok=0
    else
      printf '%s\n' "$out" | sed 's/^/  /'
    fi
  fi
  # (3) log_paths 完整性
  if [ "$ok" -eq 1 ]; then
    out=$(python3 - "$run_root/log_paths.json" "$run_root" <<'PY'
import json, os, sys
p, run_root = sys.argv[1:]
try:
    data = json.load(open(p, encoding="utf-8"))
except Exception as e:
    print(f"json_error: {e}")
    sys.exit(1)
errors = []
if data.get("run_dir") != os.path.abspath(run_root):
    errors.append(f"run_dir mismatch: {data.get('run_dir')} != {os.path.abspath(run_root)}")
for name, path in (data.get("logs") or {}).items():
    if not os.path.isabs(path):
        errors.append(f"log {name} not absolute: {path}")
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("log_paths_ok")
PY
)
    rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "GATE-FAIL log_paths rc=$rc"
      printf '%s\n' "$out" | sed 's/^/  logs: /'
      ok=0
    else
      echo "  $out"
    fi
  fi
  if [ "$ok" -eq 1 ]; then
    echo "GATE-OK"
    exp_tool_log "exp_gate OK run_root=$run_root topic=$topic_dir"
    return 0
  fi
  exp_tool_log "exp_gate FAIL run_root=$run_root topic=$topic_dir"
  return 1
}

# --- 单轮编排 ---

# exp_run_round <round_name>：一轮 = manifest 快照 → launch → ready → workload → collect；
#   步骤回调（exp_round_launch/ready/workload/collect "$round_dir"）由薄壳可选覆盖，
#   未定义则跳过；配置指纹命中 done marker 则 SKIP；任一步失败 → exp_fail + 失败链。
exp_run_round() {
  local round_name=$1
  local run_root=${EXP_RUN_ROOT:?exp_run_round: EXP_RUN_ROOT unset}
  local params_md=${EXP_PARAMS_MD:?exp_run_round: EXP_PARAMS_MD unset}
  local round_dir="$run_root/rounds/$round_name"
  EXP_CURRENT_ROUND=$round_name
  EXP_FAIL_DIR=$round_dir
  mkdir -p "$round_dir/logs"
  exp_tool_log "exp_run_round START round=$round_name dir=$round_dir"
  local fp
  fp=$(exp_params fingerprint "$round_name" || true)
  if [ -n "$fp" ] && exp_is_done "$fp"; then
    echo "SKIP round=$round_name fp=$fp (already done)"
    exp_tool_log "exp_run_round SKIP round=$round_name fp=$fp"
    return 0
  fi
  exp_params to_manifest "$round_name" "$round_dir" >/dev/null || true
  local rc=0
  exp_progress "$run_root" "$round_name" launch 5
  if declare -F exp_round_launch >/dev/null 2>&1; then
    exp_run_logged launch "$round_dir/logs/launch.log" -- exp_round_launch "$round_dir" || rc=$?
  fi
  if [ "$rc" -eq 0 ]; then
    exp_progress "$run_root" "$round_name" ready 30
    if declare -F exp_round_ready >/dev/null 2>&1; then
      exp_run_logged ready "$round_dir/logs/ready.log" -- exp_round_ready "$round_dir" || rc=$?
    fi
  fi
  if [ "$rc" -eq 0 ]; then
    exp_progress "$run_root" "$round_name" workload 60
    if declare -F exp_round_workload >/dev/null 2>&1; then
      exp_run_logged workload "$round_dir/logs/workload.log" -- exp_round_workload "$round_dir" || rc=$?
    fi
  fi
  if [ "$rc" -eq 0 ]; then
    exp_progress "$run_root" "$round_name" collect 90
    if declare -F exp_round_collect >/dev/null 2>&1; then
      exp_run_logged collect "$round_dir/logs/collect.log" -- exp_round_collect "$round_dir" || rc=$?
    fi
  fi
  if [ "$rc" -ne 0 ]; then
    local last_log
    last_log=$(ls -t "$round_dir"/logs/*.log 2>/dev/null | head -1 || true)
    exp_fail "$rc" "round_failed" "${last_log:-$round_dir/logs/driver.log}"
    exp_render_fail_chain "$round_dir" || true
    exp_tool_log "exp_run_round FAIL round=$round_name rc=$rc"
    return "$rc"
  fi
  exp_mark_done "$fp"
  exp_progress "$run_root" "$round_name" done 100
  echo "DONE round=$round_name fp=$fp"
  exp_tool_log "exp_run_round DONE round=$round_name fp=$fp"
  return 0
}

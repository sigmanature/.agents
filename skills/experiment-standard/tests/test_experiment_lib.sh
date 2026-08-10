#!/usr/bin/env bash
# test_experiment_lib.sh — D2 域 experiment_lib.sh 单测。
# 全部用 fake 命令/临时目录，不碰真实 adb/设备；结果写 tests/results/D2/SMOKE.txt。
set -u -o pipefail

LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib" && pwd)"
TEST_ROOT=$(mktemp -d /tmp/exp_lib_test.XXXXXX)
PASS=0
FAIL=0
FAILURES=()

cleanup() {
  rm -rf "$TEST_ROOT"
}
trap cleanup EXIT

# ---------- fake 组件（按 §3 params_lib 契约签名 mock，不依赖 D1 实现） ----------
FAKE_LIB=$TEST_ROOT/fake
mkdir -p "$FAKE_LIB" "$TEST_ROOT/bin" "$TEST_ROOT/topic"
: >"$TEST_ROOT/topic/PARAMS.md"

cat >"$FAKE_LIB/params_lib.py" <<'PY'
import hashlib, json, os, sys

def parse(path):
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    return {
        "defaults": {"kfragd_enabled": "0"},
        "rounds": [
            {"name": "baseline", "overrides": {"kfragd_enabled": "0"}},
            {"name": "aggressive", "overrides": {"kfragd_enabled": "1"}},
        ],
        "probes": [{"param": "kfragd_enabled", "domain": "guest sysctl",
                    "check": "sysctl match", "owner": "fake"}],
    }

def expand_rounds(parsed):
    out = []
    for r in parsed["rounds"]:
        cfg = dict(parsed["defaults"]); cfg.update(r["overrides"])
        out.append({"round_name": r["name"], "full_config": cfg})
    return out

def config_fingerprint(cfg):
    s = json.dumps(cfg, sort_keys=True)
    return hashlib.sha256(s.encode()).hexdigest()[:12]

def to_manifest(name, cfg, out_dir):
    p = os.path.join(out_dir, "manifest.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"round_name": name, "config": cfg}, f, indent=2)
    return p

def from_manifest(p):
    return json.load(open(p, encoding="utf-8"))

def verify_runtime(full_config, probes, runner):
    out = []
    for pr in probes:
        actual = runner(pr["param"], pr["domain"])
        expected = str(full_config.get(pr["param"], ""))
        out.append((pr["param"], expected, actual, actual == expected))
    return out
PY

cat >"$FAKE_LIB/check_layout.py" <<'PY'
import os, sys
if os.environ.get("CHECK_LAYOUT_RC", "0") == "0":
    sys.exit(0)
print(f"violation: {sys.argv[1]} lacks PARAMS.md")
sys.exit(1)
PY

cat >"$TEST_ROOT/bin/probe_value.sh" <<'SH'
#!/usr/bin/env bash
case "$1" in
  kfragd_enabled) echo "${FAKE_KFRAGD:-0}" ;;
  *) echo "unknown" ;;
esac
SH
chmod +x "$TEST_ROOT/bin/probe_value.sh"

# ---------- 库装配（fake 环境） ----------
export EXP_SKILL_DIR="$(cd "$LIB_DIR/.." && pwd)"
export EXP_TOOLLOG="$TEST_ROOT/toollog/exp_lib.log"
export EXP_PARAMS_PY="$FAKE_LIB/params_lib.py"
export EXP_CHECK_LAYOUT_PY="$FAKE_LIB/check_layout.py"
export EXP_PROBE_RUNNER_CMD="$TEST_ROOT/bin/probe_value.sh"
export EXP_PARAMS_MD="$TEST_ROOT/topic/PARAMS.md"
# shellcheck source=/dev/null
source "$LIB_DIR/experiment_lib.sh"

t_result() {
  local name=$1
  shift
  if "$@" 2>"$TEST_ROOT/$name.err" >"$TEST_ROOT/$name.out"; then
    PASS=$((PASS + 1)); echo "PASS: $name"
  else
    FAIL=$((FAIL + 1)); FAILURES+=("$name"); echo "FAIL: $name"
    echo "--- $name.out (head) ---"; head -5 "$TEST_ROOT/$name.out" 2>/dev/null
    echo "--- $name.err (head) ---"; head -10 "$TEST_ROOT/$name.err" 2>/dev/null
  fi
}

# ---------- 用例 1：exp_run_logged 失败自动 tail 取证 ----------
test_run_logged() {
  local r=$TEST_ROOT/r_logged
  mkdir -p "$r"
  exp_run_logged smoke "$r/smoke.log" -- bash -c 'echo hello-world; exit 3' 2>"$r/err.txt"
  local rc=$?
  [ "$rc" -eq 3 ] || return 1
  grep -q "FAIL smoke" "$r/err.txt" || return 1
  grep -q "hello-world" "$r/err.txt" || return 1
  exp_run_logged good "$r/good.log" -- true || return 1
}

# ---------- 用例 2：exp_write/print_log_paths ----------
test_log_paths() {
  local r=$TEST_ROOT/r_lp
  mkdir -p "$r"
  exp_write_log_paths "$r" runner="$r/runner.log"
  python3 - "$r/log_paths.json" "$r" <<'PY' || return 1
import json, os, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert os.path.isabs(d["run_dir"])
assert os.path.isabs(d["logs"]["driver"])
assert d["logs"]["runner"] == os.path.abspath(sys.argv[2] + "/runner.log")
PY
  exp_print_log_paths "$r" >"$r/print.txt"
  grep -q "tail -F" "$r/print.txt" || return 1
  grep -q "log\[runner\]=" "$r/print.txt" || return 1
}

# ---------- 用例 3：exp_progress / exp_progress_bar ----------
test_progress() {
  local r=$TEST_ROOT/r_prog
  mkdir -p "$r"
  exp_progress "$r" baseline launch 5
  python3 - "$r/rounds/baseline/progress.json" <<'PY' || return 1
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["round_name"] == "baseline" and d["phase"] == "launch" and d["pct"] == 5
assert d["updated_at"] and d["started_at"]
PY
  local bar
  bar=$(exp_progress_bar 50)
  echo "$bar" | grep -q '50%' || return 1
}

# ---------- 用例 4：指纹幂等（marker 幂等 / 删除后重跑） ----------
test_idempotent() {
  local r=$TEST_ROOT/r_idem fp=dummy-fp
  mkdir -p "$r/state/done"
  export EXP_RUN_ROOT="$r"
  exp_is_done "$fp" && return 1
  exp_mark_done "$fp" || return 1
  exp_is_done "$fp" || return 1
  exp_mark_done "$fp" || return 1
  rm -f "$r/state/done/$fp"
  exp_is_done "$fp" && return 1
  return 0
}

# ---------- 用例 5：exp_run_round 首跑 DONE + 再跑 SKIP（指纹幂等） ----------
test_round_skip() {
  local r=$TEST_ROOT/r_round fp
  mkdir -p "$r/rounds"
  export EXP_RUN_ROOT="$r"
  export EXP_FAIL_DIR="$r/state"
  local out
  out=$(exp_run_round baseline) || return 1
  echo "$out" | grep -q "DONE round=baseline" || return 1
  fp=$(exp_params fingerprint baseline)
  [ -f "$r/state/done/$fp" ] || return 1
  [ -f "$r/rounds/baseline/manifest.json" ] || return 1
  out=$(exp_run_round baseline)
  echo "$out" | grep -q "SKIP round=baseline" || return 1
}

# ---------- 用例 6：exp_fail 写 FAIL.json（行号 + 原文） ----------
test_fail_json() {
  local r=$TEST_ROOT/r_fail log=$TEST_ROOT/bad.log
  mkdir -p "$r"
  printf 'line1 ok\nline2 BOOM broken\nline3 tail\n' >"$log"
  export EXP_FAIL_DIR="$r"
  export EXP_CHILD_FAIL_REF=""
  exp_fail 7 boom_reason "$log" "BOOM"
  python3 - "$r/FAIL.json" <<'PY' || return 1
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["rc"] == 7 and d["reason"] == "boom_reason"
ev = d["evidence"]
start, end = (int(x) for x in ev["line_range"].split("-"))
assert start <= 2 <= end, ev["line_range"]
assert "BOOM" in ev["excerpt"], ev["excerpt"]
assert ev["excerpt"].startswith("line1 ok") or "line1 ok" in ev["excerpt"]
assert "child_fail_ref" not in d
PY
}

# ---------- 用例 7：exp_render_fail_chain 串链正确 + 顶层防重复 ----------
test_fail_chain() {
  local r=$TEST_ROOT/r_chain
  mkdir -p "$r/rounds/baseline/cells/c1"
  cat >"$r/rounds/baseline/FAIL.json" <<'EOF'
{"rc": 7, "reason": "launch_failed", "evidence": {"log_file": "/x/launch.log", "line_range": "1-5", "excerpt": "boom line"}, "child_fail_ref": "cells/c1"}
EOF
  cat >"$r/rounds/baseline/cells/c1/FAIL.json" <<'EOF'
{"rc": 3, "reason": "inner_broken", "evidence": {"log_file": "/x/c1.log", "line_range": "2-8", "excerpt": "inner fail"}}
EOF
  exp_render_fail_chain "$r/rounds/baseline" || return 1
  grep -q "launch_failed" "$r/rounds/baseline/FAIL_SUMMARY.md" || return 1
  grep -q "inner_broken" "$r/rounds/baseline/FAIL_SUMMARY.md" || return 1
  grep -q "inner_broken" "$r/FAIL_SUMMARY.md" || return 1
  local before
  before=$(wc -l <"$r/FAIL_SUMMARY.md")
  exp_render_fail_chain "$r/rounds/baseline" || return 1
  [ "$before" -eq "$(wc -l <"$r/FAIL_SUMMARY.md")" ] || return 1
}

# ---------- 用例 8：exp_gate 各失败分支拒启动 + 全过 GATE-OK ----------
test_gate_preflight() {
  local r=$TEST_ROOT/r_gate0
  mkdir -p "$r"
  exp_write_log_paths "$r"
  preflight_domain() { return 1; }
  local rc=0
  exp_gate "$r" "$TEST_ROOT/topic" "$EXP_PARAMS_MD" >"$r/out.txt" 2>&1 || rc=$?
  unset -f preflight_domain
  [ "$rc" -eq 1 ] || return 1
  grep -q "GATE-FAIL preflight_domain" "$r/out.txt" || return 1
}

test_gate_layout() {
  local r=$TEST_ROOT/r_gate1
  mkdir -p "$r"
  exp_write_log_paths "$r"
  CHECK_LAYOUT_RC=1 exp_gate "$r" "$TEST_ROOT/topic" "$EXP_PARAMS_MD" >"$r/out.txt" 2>&1
  local rc=$?
  [ "$rc" -eq 1 ] || return 1
  grep -q "GATE-FAIL check_layout" "$r/out.txt" || return 1
  grep -q "layout:" "$r/out.txt" || return 1
}

test_gate_verify() {
  local r=$TEST_ROOT/r_gate2
  mkdir -p "$r"
  exp_write_log_paths "$r"
  FAKE_KFRAGD=1 CHECK_LAYOUT_RC=0 exp_gate "$r" "$TEST_ROOT/topic" "$EXP_PARAMS_MD" >"$r/out.txt" 2>&1
  local rc=$?
  [ "$rc" -eq 1 ] || return 1
  grep -q "GATE-FAIL verify_runtime" "$r/out.txt" || return 1
  grep -q "ok=False" "$r/out.txt" || return 1
}

test_gate_logpaths() {
  local r=$TEST_ROOT/r_gate3
  mkdir -p "$r"
  FAKE_KFRAGD=0 CHECK_LAYOUT_RC=0 exp_gate "$r" "$TEST_ROOT/topic" "$EXP_PARAMS_MD" >"$r/out.txt" 2>&1
  local rc=$?
  [ "$rc" -eq 1 ] || return 1
  grep -q "GATE-FAIL log_paths" "$r/out.txt" || return 1
}

test_gate_ok() {
  local r=$TEST_ROOT/r_gate4
  mkdir -p "$r"
  exp_write_log_paths "$r"
  FAKE_KFRAGD=0 CHECK_LAYOUT_RC=0 exp_gate "$r" "$TEST_ROOT/topic" "$EXP_PARAMS_MD" >"$r/out.txt" 2>&1
  local rc=$?
  [ "$rc" -eq 0 ] || return 1
  grep -q "GATE-OK" "$r/out.txt" || return 1
}

# ---------- 用例 9：生命周期 start/status/stop（fake 长跑命令） ----------
test_lifecycle() {
  local r=$TEST_ROOT/r_life
  mkdir -p "$r"
  exp_start "$r" -- bash -c 'echo driver-alive; sleep 30' || return 1
  sleep 1
  local out
  out=$(exp_status "$r")
  echo "$out" | grep -q "running=1" || return 1
  grep -q "driver-alive" "$r/logs/driver.log" || return 1
  exp_stop "$r" >"$r/stop.out" 2>&1
  out=$(exp_status "$r")
  echo "$out" | grep -q "running=0" || return 1
  grep -q "manual-stop" "$r/state/stop_reason" || return 1
}

# ---------- 执行 ----------
t_result run_logged test_run_logged
t_result log_paths test_log_paths
t_result progress test_progress
t_result idempotent test_idempotent
t_result round_skip test_round_skip
t_result fail_json test_fail_json
t_result fail_chain test_fail_chain
t_result gate_preflight test_gate_preflight
t_result gate_layout test_gate_layout
t_result gate_verify test_gate_verify
t_result gate_logpaths test_gate_logpaths
t_result gate_ok test_gate_ok
t_result lifecycle test_lifecycle

# ---------- 汇总 ----------
echo "=============================="
echo "TOTAL PASS=$PASS FAIL=$FAIL"
if [ "$FAIL" -gt 0 ]; then
  echo "FAILED: ${FAILURES[*]}"
fi

RESULTS_DIR="$(dirname "${BASH_SOURCE[0]}")/results/D2"
mkdir -p "$RESULTS_DIR"
{
  echo "experiment_lib.sh 单测（D2 域，fake 环境）"
  echo "运行时间: $(date -Is)"
  echo "PASS=$PASS FAIL=$FAIL"
  if [ "$FAIL" -gt 0 ]; then
    echo "失败项: ${FAILURES[*]}"
  fi
  echo "toollog 抽样: $EXP_TOOLLOG"
} >"$RESULTS_DIR/SMOKE.txt"

exit 0

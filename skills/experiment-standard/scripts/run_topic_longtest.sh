#!/usr/bin/env bash
# run_topic_longtest.sh — 长测薄壳示例（D2 域交付物，<80 行）。
# 用法：run_topic_longtest.sh {start|run|status|stop} [TOPIC_DIR]
# 体验：gate 先自检（布局/参数表↔现实/log_paths）→ 按 PARAMS.md 轮次逐个跑，
#       每轮 launch→ready→workload→collect，失败写 FAIL.json 并汇总 FAIL_SUMMARY.md。
# 回调：preflight_domain / runtime_probes / exp_round_launch|ready|workload|collect
#       均可按主题覆盖；本文件给出最小示例（echo 占位 + 幂等指纹已由库自动处理）。
set -u -o pipefail

EXP_SKILL_DIR=${EXP_SKILL_DIR:-/home/nzzhao/.agents/skills/experiment-standard}
TOPIC_DIR=${TOPIC_DIR:-${2:-.worklog/demo-topic}}
PARAMS_MD=${PARAMS_MD:-$TOPIC_DIR/PARAMS.md}
RUN_ROOT=${RUN_ROOT:-$TOPIC_DIR}
EXP_PARAMS_MD=${EXP_PARAMS_MD:-$PARAMS_MD}
EXP_TOOLLOG=${EXP_TOOLLOG:-$TOPIC_DIR/event_layer/toollog/exp_lib.log}
# 真实环境指向 adb 包装脚本（get <param> <domain> 输出实际值）；示例用 cat。
EXP_PROBE_RUNNER_CMD=${EXP_PROBE_RUNNER_CMD:-cat}
# shellcheck source=/dev/null
source "$EXP_SKILL_DIR/lib/experiment_lib.sh"

# 域前置检查（gate 第 0 步）：PARAMS.md 必须存在。
preflight_domain() {
  [ -s "$PARAMS_MD" ]
}

# 补充 probe（PARAMS.md 之外按域追加）：param<TAB>domain<TAB>check<TAB>owner
runtime_probes() {
  printf 'kfragd_enabled\tguest sysctl\tsysctl 值与期望一致\tthin-shell\n'
}

# 四个阶段回调：每阶段日志由 exp_run_round 自动落 logs/<阶段>.log
exp_round_launch() { echo "launch $1"; }
exp_round_ready() { echo "ready $1"; }
exp_round_workload() { echo "workload $1"; }
exp_round_collect() { echo "collect $1"; }

# driver 主函数：gate 拒启动 → 逐轮跑
exp_driver_main() {
  exp_gate "$RUN_ROOT" "$TOPIC_DIR" "$PARAMS_MD" || return 1
  local round
  for round in $(exp_params expand_rounds); do
    exp_run_round "$round" || return 1
  done
}

cmd=${1:-status}
case "$cmd" in
  start)  exp_start "$RUN_ROOT" -- bash "$0" run "${2:-}" ;;
  run)    exp_run_driver "$RUN_ROOT" exp_driver_main ;;
  status) exp_status "$RUN_ROOT" ;;
  stop)   exp_stop "$RUN_ROOT" ;;
  *) echo "usage: $0 {start|run|status|stop} [TOPIC_DIR]" >&2; exit 64 ;;
esac

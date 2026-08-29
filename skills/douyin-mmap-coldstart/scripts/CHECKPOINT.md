# TASK_CHECKPOINT — mmap_lock_douyin 简单测试（非 exp 框架）

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| RUN 编号 | 时间戳（无重复，无手工递增） | run_round.sh 内 `RID=$(date +%Y%m%d_%H%M%S)` | logs/driver.log `RUN <RID> begin/done`；产物目录 `results/<RID>/` | run_round.sh | missing_log |
| 总次数 N（单参数） | 5 | config.env ROUNDS / `run_all.sh start N` | start 输出 `rounds_total=N`；loop 日志 `total_runs=N` | run_all.sh | missing_log |
| STORM 顺序 | 8 应用 STORM_STEP_S=0.015 快切在前，抖音 `am start -W` 收尾 | config.env | rawlog: S_SEQ_START → 8×task_newtask → S_AM_AWEME 时间递增 | run_round.sh | missing_log |
| CAPTURE_S | 45（抖音 pid 出现起算） | config.env | `results/<RID>/dstate.tsv` 行数≈45×5×线程数；simpleperf duration=45 | run_round.sh | missing_log |
| EVICT_APPS / EVICT_WAIT_S | 7 应用 / 60s | config.env | 日志 evict baseline/after 两行 | run_round.sh | missing_log |
| 锁频 | CPU 0-7 global_freq_lock=cpuinfo_max_freq | cpufreq_lock.sh enable | `results/<RID>/cpufreq_lock.txt` 每行 `locked=` 与读回一致；结束 disable 写0 | cpufreq_lock.sh | missing_log |
| perfetto 事件 | mmap_lock_* + sched/* + task/{newtask,rename} + print/print | perfetto_round.cfg.txt | `traces/<RID>.pftrace` pull 成功 size>0 | run_round.sh | missing_log |
| ftrace 栈实例 | instances/mmstack：栈 trigger + print | ftrace_stack_setup.sh | `<RID>.rawlog` 含 mmap_lock_start_locking + 缩进栈行 + S_* markers | ftrace_stack_setup.sh | missing_log |
| 抖音冷启动 | am -W TotalTime（host）+ S_AM_AWEME→S_AM_AWEME_DONE（trace 内） | `results/<RID>/coldstart.txt` / `<RID>.rawlog` | 两值相差 <1s 量级 | run_round.sh + analyze_rounds.py | missing_log |
| memcg page cache | 不可用（cmdline `cgroup_disable=memory`，无 memory.stat/current），用 7 应用挤 | 自检：`cat /proc/cmdline \| grep cgroup_disable` | meminfo Cached 前后对比行 | run_round.sh | ok（已确认） |

审计：每批跑完 `python3 analyze_rounds.py`；若 mmap_lock_waits 为空 → 查 rawlog 事件量 + ftrace_setup.log trigger 行；若冷启动 trace/host 差 >2s → 查 marker 是否写入实例 trace_marker（setup 日志 print enable 行）。

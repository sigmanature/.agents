# TASK_CHECKPOINT — mmap_lock_douyin 简单测试（主脚本 douyin_coldstart.sh）

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| RUN 编号 | 时间戳 rid（每轮 `RID=$(date +%Y%m%d_%H%M%S)`） | douyin_coldstart.sh | 日志 `==== round i (rid=...) ====`；产物 `results/<RID>/` | douyin_coldstart.sh | missing_log |
| 总轮数 N | 1（默认；`douyin_coldstart.sh N` 可改） | config.env ROUNDS | 脚本头日志 `round i` 共 N 轮 | douyin_coldstart.sh | ok |
| STORM 顺序 | 10 应用 STORM_STEP_S=0.1 快切在前，抖音 `am start -W` 收尾 | config.env STORM_APPS | 日志 storm 启动行 + 抖音 pid 行时间递增 | douyin_coldstart.sh | ok |
| CAPTURE_S | 5（抖音 pid 出现起算） | config.env | `results/<RID>/dstate.tsv` 行数≈5×5×线程数 | douyin_coldstart.sh | missing_log |
| EVICT_APPS / EVICT_WAIT_S | 9 应用 / 6s | config.env | 日志 evict baseline/after 两行 | douyin_coldstart.sh | missing_log |
| 锁频 | CPU 0-7 global_freq_lock=cpuinfo_max_freq | cpufreq_lock.sh enable | `results/<RID>/cpufreq_lock.txt` 读回一致 | douyin_coldstart.sh | missing_log |
| perfetto 事件 | mmap_lock_* + sched/* + task/* + print，SF 层过滤 __DOUYIN_PKG__ | perfetto_round.cfg.txt | `results/<RID>/trace.pftrace` pull 成功 size>0 | douyin_coldstart.sh | missing_log |
| ftrace 栈实例 | instances/mmstack：栈 trigger + print | ftrace_stack_setup.sh | `<RID>.rawlog` 含 mmap_lock 事件+栈行 | ftrace_stack_setup.sh | missing_log |
| 抖音冷启动 | am -W TotalTime（host）+ logcat Displayed（包名过滤首条） | `logs/coldstart_$i.txt` + CSV displayed_ms | CSV displayed_ms 与 logcat `Displayed +XsYms` 首条一致 | douyin_coldstart.sh | ok |
| DISPLAYED_PKG_FILTER | com.ss.android.ugc.aweme | config.env | 日志 `Displayed=... (pkg_filter=...)` 与 raw logcat 首条含包名 Displayed 行一致 | douyin_coldstart.sh | ok |
| UNLOCK | 0（默认不解锁）；=1 时解锁并验证 keyguard 消失 | config.env + unlock_keyguard() | 日志 `unlock ok (mKeyguardShowing=false)`；失败打 WARNING | douyin_coldstart.sh | ok |
| memcg page cache | 不可用（cmdline `cgroup_disable=memory`，无 memory.stat/current），用 9 应用挤 | 自检：`cat /proc/cmdline \| grep cgroup_disable` | meminfo Cached 前后对比行 | douyin_coldstart.sh | ok（已确认） |

审计：每批跑完看 results CSV（displayed_ms 列）；若 Displayed 为空 → 查 logcat 是否有 `Displayed` 行 + `DISPLAYED_PKG_FILTER` 是否匹配；若 `unlock ok` 缺失 → 设备有 PIN/安全锁，需先手动解锁一次或关掉锁屏。

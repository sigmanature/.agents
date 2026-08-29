# Skill: douyin-mmap-coldstart

抖音（com.ss.android.ugc.aweme）冷启动 + mmap_lock 竞争测试工具链。
用于 A/B 对照（baseline 内核 vs 带 mmap lock 优化补丁内核），产出三类指标：
冷启动时间（COLD TotalTime/Displayed）、D 状态、mmap_lock 等待分布（log2 直方图长尾）。

前置条件：
- Pixel 6（oriole）Magisk root（su 可用）
- 内核带自定义节点：`/sys/devices/system/cpu/cpuN/cpufreq/global_freq_lock`（锁频），无则锁频步骤自动跳过
- 抖音开机自启服务建议先禁用（避免 boot 后进程被拉起，污染冷启动）：
  `adb shell su -c 'pm disable com.ss.android.ugc.aweme/com.bytedance.sdk.account.sync.AuthenticatorService'`
- 强制指定设备：`SERIAL=1A071FDF600053`（多设备时必须，脚本已带 -s 支持）

## 三种运行模式（核心区分）

### 模式 A：单应用重启模式（轻量、权威口径、默认推荐）
每轮：reboot → boot 完成立即锁频 → 安全检查（抖音是否自启，只打印不阻断）→
解锁屏幕（keyevent82+dismiss-keyguard）→ 等待 60 秒系统稳定（`UNLOCK_SETTLE_S=60`）→
killall 全部 app 进程（不用 force-stop）→ drop_caches → 锁频已经生效 → **只启动抖音** `am start -W`。
适用于抖音单独冷启动 A/B 与 mmaplock 分布对比。

示例：
```bash
SERIAL=1A071FDF600053 UNLOCK=1 UNLOCK_SETTLE_S=60 DROP_CACHE=1 KILLALL=1 \
  bash douyin_coldstart.sh 5      # 5 轮，每轮独立 RID 目录输出
```

关键环境变量：
- `UNLOCK=1` 解锁；`UNLOCK_SETTLE_S=60` 解锁后等待 60s（系统稳定，消掉解锁/launcher 加载噪声）
- `STORM_APPS=""`（config.env 置空 = 只测抖音）
- `DOUYIN_AFFINITY=""`（默认不绑核；绑到 c0 即 cpu6-7 大核）
- `GATE_CHECK=1`：boot 后打印抖音是否自启（soft，不阻断）

### 模式 B：8 应用风暴启动 + 应用挤文件页模式（竞争实验）
每轮：reboot → 解锁+settle + killall + 锁频 → **8 个应用 100ms 快切风暴**（请求先排队，
抖音 am start -W 最后）→ 抓取窗口 → **只 kill 抖音**（风暴应用保持存活，
文件页不被误挤）→ 启动 EVICT_APPS 挤掉抖音文件页（制造真冷启动）。

示例：
```bash
# config.env 里：
STORM_APPS="com.xingin.xhs/.index.v2.IndexActivityV2 ... com.google.android.youtube/.app.honeycomb.Shell\$HomeActivity"  # 8个
EVICT_APPS="com.xingin.xhs/.index.v2.IndexActivityV2 ..."  # 挤缓存应用
REBOOT_PER_ROUND=0   # 关闭重启模式

SERIAL=1A071FDF600053 UNLOCK=1 UNLOCK_SETTLE_S=60 KILLALL=1 \
  bash douyin_coldstart.sh 3      # 3-5 轮
```

注意：storm 列表里别放超重 app（如原神启动几十秒，会把抖音的启动窗口挤掉）；
风暴快切间隔 `STORM_STEP_S=0.1`（100ms 串行排队，不可并行砸）。

### 模式 C：启动 N 个应用之后再重启模式（风暴 + 重启，每轮真冷）
每轮与 B 相同，但 **不做挤文件页**，每轮末尾 `adb reboot`，boot 完成自动重启后进入下一轮。
用重启保证每轮抖音都是"当前系统最冷状态"（不依赖挤缓存）。

示例：
```bash
STORM_APPS="..." ; REBOOT_PER_ROUND=1
SERIAL=1A071FDF600053 UNLOCK=1 DROP_CACHE=1 KILLALL=1 \
  bash douyin_coldstart.sh 5
```

注意：App 自启服务 + REBOOT 模式 = 每轮重启后 App 进程被 zygote/账号机制拉起的可能大，
KILLALL=1 会兜底清掉；GATE_CHECK soft 只记录。

## 指标采集（每轮自动落盘 results/<RID>/）

| 产物 | 说明 |
|---|---|
| `coldstart.txt` | `am start -W` 原始输出（LaunchState/TotalTime/WaitTime） |
| `coldstart_meta.txt` | 解析后的 state/src/value（am_w_total / displayed / invalid） |
| `mmaplock.txt` | mmaplockdist（BPF）log2 直方图：read/write 锁获取延迟+持锁时长 |
| `dstate.tsv` | 5Hz 抖音线程状态采样（D 状态均值/方差 + wchan） |
| `rawlog.txt` | ftrace instance mmap_lock 事件 + 栈（分析卡锁调用栈） |
| `trace.pftrace` | perfetto trace（sched_switch/wakeup + mmap_lock，perfetto UI 打开看 D 状态与锁事件） |

汇总 CSV：`results/coldstart_<时间戳>.csv`（每轮一行：round,ts,state,total_ms,wait_ms,displayed_ms）。

## mmaplockdist（最重要工具）

```bash
adb push mmaplockdist /data/local/tmp/ 2>/dev/null
adb shell su -c 'chmod 755 /data/local/tmp/mmaplockdist'
# 手动单测（-p 只跟踪某进程；-T 1 1 = 1 秒汇总一次打印，会一直采集到 Ctrl-C）
adb shell su -c '/data/local/tmp/mmaplockdist -p <DYPID> -T 1 1'
```

脚本内实测：`mmaplockdist -p $DYPID -T 1 1` 后台启动，`am start -W` 返回后
`sleep DSTATE_FINISH_S=10` 再 kill——覆盖窗口 = 抖音 pid 出现 → 冷启动完成 +10s。
注意：mmaplockdist 每轮采集窗口必须一致，A/B 不可混用不同窗口。

hold interval 与外因：mmaplockdist 输出"持锁时长"短（4-15us 众数），长尾在"获取延迟"，即排队。
`-p` 过滤保证所有事件都发生在抖音进程自己的线程上。

## 常见坑（重要）

1. **`am start -W` 的 LaunchState=UNKNOWN**：锁屏未解锁时 AM 判定不出 COLD/WARM，
   TotalTime 缺失，只有 WaitTime——务必模式 A 用 `UNLOCK=1`，解锁后能拿 COLD+TotalTime。
2. **抖音包被误禁用**：出现 `Error type 3 Activity class ... does not exist` =
   整包被 `pm disable-user` 禁了，必须 `su -c 'pm enable com.ss.android.ugc.aweme'`。
3. **锁频节点**：解锁/风暴后锁频；脚本在 boot 完成即锁频（模式 A/B/C 相同）。
4. **温度**：重复重启+全核高频会升温（BIG 到 62°C 以上冷启动波动放大），此时等降温或隔轮再测。
5. **mmaplockdist 被截断**：窗口太短/过早 kill 会输出不完整（读段有了 write 段没了），
   保持 `DSTATE_FINISH_S=10` 与 `-T 1 1`。
6. **原神不能入风暴**（启动几十秒拖垮窗口），参考模式 B 注意。
7. **`echo $PID > cgroup.procs` 无效**（需 `printf "%s\n"`，带换行）；绑核需先提升到 top-app：
   写 `/dev/cpuset/top-app/cgroup.procs`（printf），再 `taskset -p c0 <tid>`（mask 无 0x 前缀）。

## 复现/手动命令

一键 5 轮 A/B 对比（模式 A）：
```bash
# baseline 5 轮
SERIAL=1A071FDF600053 UNLOCK=1 UNLOCK_SETTLE_S=60 DROP_CACHE=1 KILLALL=1 \
  bash douyin_coldstart.sh 5
# 刷补丁内核后同样 5 轮
fastboot flash boot dist/boot_patched.img && fastboot reboot
SERIAL=1A071FDF600053 UNLOCK=1 UNLOCK_SETTLE_S=60 DROP_CACHE=1 KILLALL=1 \
  bash douyin_coldstart.sh 5
# 分析（读 results/ 各目录 mmaplock/dstate/coldstart）
python3 analyze_rounds.py
```
# defer — 推迟任务 + 设备游标（串行实验调度）

## 这是什么（中文解释）

同一台 Pixel（或任意实验设备）上的实验是**串行**的：一次只能跑一个。defer 让你
提前和 agent 规划好第二个实验、定个时间，到点后它自动检查设备是否空闲，空闲才启动，
并给你一条"一键接管"命令直接连到正在跑的实验界面。

三个组成部分：

| 组件 | 文件 | 职责 |
|---|---|---|
| 游标 | `lib/registry.sh` + `~/.worklog/run_cursor.json` | 全局注册表：`(实验域, 设备)` → 当前 running 实验。同键互斥（串行），不同键并行。flock 原子写，防两个会话抢同一设备 |
| 轮询 | `lib/poll.sh` | 等设备空闲：游标无 running → 放行；running → 等该实验目录 `state/exit_code` 有值；心跳超时（卡死）→ 通知告警一次继续等；超 `--max-wait` → 放弃 |
| 入口 | `defer.sh` / `exp-attach.sh` | 排定、到点轮询、双窗格 tmux 启动（左=实验脚本，右=agent TUI）、通知、实验结束释放游标；exp-attach 一键 attach |

## 用法

```bash
# 排定：今晚 22:00 跑规划好的实验（opencode 会话 s-abc 是之前规划的）
defer 22:00 --domain pixel --device 21121FDF600C4G \
      --session s-abc --after baseline_4k_20260814_223927

# 或 30 分钟后
defer +30m --domain pixel --device 21121FDF600C4G --session s-abc

# 一键连到正在跑的实验（左窗格实验输出，右窗格 agent，Ctrl-B 左右切）
exp-attach pixel 21121FDF600C4G
```

参数：

| 参数 | 含义 |
|---|---|
| `<时刻>` | `HH:MM`（今天，过了则明天）或 `+30m` / `+2h` |
| `--domain` | 实验域（pixel / cuttlefish / qemu……），串行互斥的键之一 |
| `--device` | 设备实例（序列号），串行互斥的键之一 |
| `--session` | opencode 会话 ID（预先规划好的实验2） |
| `--after <exp_id>` | 等指定实验结束才启动（即使游标暂时空闲） |
| `--max-wait` | 轮询上限（默认 12h），超时通知后放弃 |
| `--stale` | 心跳超时秒数（默认 900），超时通知"疑似卡死" |
| `--tmux` / `--out` / `--platform` | tmux 会话名 / 运行目录 / 平台（pixel 默认） |

## 与实验状态机的关系

- 实验结束与否的权威 = 实验目录 `state/exit_code`（experiment-standard 薄壳写）
- 设备空闲与否的权威 = 游标（claim/release 写）
- defer 两个都只读 + 通知，不推断

## 通知注意事项

定时/后台场景（systemd、cron）没有桌面环境变量，notify-send 会静默失败。
此时显式导出：

```bash
export DISPLAY=:1
export DBUS_SESSION_BUS_ADDRESS="$(grep -z DBUS_SESSION_BUS_ADDRESS /proc/$(pgrep -u $USER gnome-session | head -1)/environ | tr '\0' '\n' | cut -d= -f2-)"
```

## 实验侧约定（agent 会话遵守）

1. 启动实验前：`cursor_claim`（defer 已做），运行中周期 `cursor_heartbeat`
2. 实验结束（trap EXIT）：`cursor_release <domain> <device> done|failed`
3. 实验脚本放 **tmux 左窗格**跑：`tmux send-keys -t <会话名>:0.0 "bash launch_xxx.sh 2>&1 | tee <run_dir>/logs/driver.log" Enter`
4. 日志落盘（log_view / 轮询依赖文件），窗格只是实时眼睛

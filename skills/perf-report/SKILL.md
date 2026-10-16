---
name: perf-report
description: >
  One-shot simpleperf perf.data reporting for Android app-launch A/B studies.
  Discovers run directories and packages automatically, then produces, for every
  app x config group: on-CPU/off-CPU x main/all-thread x launch/full-window symbol
  tables (.tsv) and flame graphs (.svg), plus pairwise delta tables and red/blue
  differential flame graphs. Use when asked to analyze simpleperf recordings
  (perf_<pkg>.data), compare 16K vs 4K app-launch behavior, build flame graphs or
  perf-style self/total percentage tables, or find what got heavier/lighter in a
  config (e.g., futex, f2fs writeback wait, epoll idle, page faults, reclaim).
---

# perf-report

统一入口：`scripts/perf_report.py`。扫描实验目录里的 `perf_<pkg>.data`，一次产出
"符号占比表 + 火焰图 + 组间差分"，无需手写参数矩阵。

## 采集前提

perf.data 由 simpleperf 以 app 监控模式录制，例如：

```bash
adb shell 'su -c "simpleperf record --app <pkg> -e cpu-clock -f 100 \
  --trace-offcpu --call-graph fp --duration 10 -o /data/local/tmp/perf_<pkg>.data"'
```

- 需要 simpleperf 的 python 报告库：`~/learn_os/android17/system/extras/simpleperf/scripts/simpleperf_report_lib.py`
  （脚本内已写死该路径；环境不同改 `SIMPLEPERF_SCRIPTS`）。
- 运行目录约定：`<dir>/<group>_<YYYYmmdd_HHMMSS>/perf_<pkg>.data`，
  启动窗口来自同目录 `memstress/device_events.tsv`（=每个 app 的启动秒数 + 0.3s）。
- 内核符号：录制时 `kptr_restrict=0`，simpleperf 会把 kallsyms 写进 perf.data，
  报告端无需额外符号文件。

## 用法

```bash
python3 ~/.agents/skills/perf-report/scripts/perf_report.py \
  [--dir /home/nzzhao/learn_os/.worklog/compact_mthp_debug] \
  [--package com.youku.phone --package com.xs.fm] \
  [--delta c8_16k_full_mthp_boot c8_4k]
```

- `--dir`：扫描根目录（缺省 `.worklog/compact_mthp_debug`）。
- `--package`：可重复；缺省=自动发现全部包。包名必须是标准 Android 包名，
  与 `perf_<pkg>.data` 文件名一致；不存在会报错并列出可用包名。
- `--delta A B`：只做这一组的差分；缺省=发现到的所有组两两差分。

## 产物（写死，全部生成）

`<dir>/report_perf/<pkg>/<group>/`：

| 文件 | 含义 |
|---|---|
| `table_<on\|off>_<main\|all>_launch.tsv` | 每符号 `self_ms/self_pct/total_ms/total_pct` |
| `flame_<on\|off>_<main\|all>_launch.svg` | 火焰图（浏览器直接打开） |

`<dir>/report_perf/<pkg>/delta/`：

| 文件 | 含义 |
|---|---|
| `delta_<A>-<B>_<on\|off>_<main\|all>_launch.tsv` | Top-N 栈级差值表（A−B） |
| 同名 `.svg` | 差分火焰图：宽度=\|A−B\|，红=A 更重，蓝=B 更重 |

默认只出 **launch** 窗口（每个 app 共 48 个产物：3 组 ×8 + 3 差分对 ×8）。
若确实需要整段窗口（含启动后 idle），把脚本里 `WINDOWS = ("launch",)` 改成
`("launch", "full")` 即可；其余不用动。

## 口径（必须向使用者解释）

- **on-CPU**：`cpu-clock` 采样，宽度=CPU 时间；`all` 线程时单位是 **CPU-seconds**（多核累加）。
- **off-CPU**：`sched:sched_switch` 采样，宽度=阻塞时长；`main` 线程≈墙钟（贴近 `am start -W`），
  `all` 线程是 **thread-seconds**（多线程并行阻塞会叠加，可超过墙钟）。
- **main**：只保留 `tid==pid`（每进程主线程，多进程包=各进程主线程）；
  **all**：该包全部进程/线程（内核线程 kswapd/kcompactd/kfragd 不在此数据里）。
- **launch**：app 进程出现→启动结束（`device_events` 秒数）+0.3s；**full**：整段录制（约10s，
  含启动后 idle，如 epoll 等消息循环）。
- `mix`（on+off 混在一张图）不做；要看 CPU 与阻塞分别读 `on`/`off` 文件。
- 火焰图是采样加权（period），不是事件计数；f2fs/回收/迁移等现象按"阻塞在哪个栈"呈现。

## 典型工作流

1. 先看 `flame_off_main_launch.svg`（用户可见卡点）与 `flame_off_all_launch.svg`（全线程阻塞总量）。
2. 再看 `delta_<16K组>-<4K组>_off_main_launch.tsv`：Top 差值栈。
   红蓝差分图用于一眼定位 16K 下变重/变轻的子树（如 futex 等待、f2fs 写回、page fault、reclaim）。
3. CPU 角度用 `table_on_*_launch.tsv` 对比 CPU 时间是否下降（file large folio 的预期收益）。

## 备注

- **性能**：符号名按 frame ip 缓存；符号统计从折叠栈一次算出；folding 结果缓存在
  `<perf.data>.cache.pkl`（按文件 size/mtime + 窗口失效）。冷跑（36 个 perf.data）
  约 19s，热跑约 6s。要强制重解析就删掉对应 `*.cache.pkl`。
- 脚本自包含（python 标准库 + simpleperf report lib），SVG 用内置渲染器生成。
- 首次使用若报 `simpleperf_report_lib` 导入失败，检查 `SIMPLEPERF_SCRIPTS` 路径。

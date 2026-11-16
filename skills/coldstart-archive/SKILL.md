---
name: coldstart-archive
description: >
  查找和读取已从 /home/nzzhao/learn_os/.worklog 迁到 /mnt/hdd 的 Android 单应用冷启动实验数据
  （每轮 smaps 快照、perfetto trace.pftrace、mmaplock 延迟、pg_lifecycle CSV、logcat、vmstat）。
  这些数据按 zstd 逐文件压缩、保留原目录结构，用 csq 命令按 app/4k-16k 配置定位并直接 grep 压缩内容。
  Use when asked to find historical cold-start smaps/trace data, compare 4k vs 16k cold-start runs,
  inspect Pss/SwapPss of an app launch round, or when a path under .worklog no longer exists because
  it was archived. Trigger words: 冷启动、smaps 归档、coldstart archive、douyin_4k_fadv1、
  douyin_16k_fadv1、pftrace、mmaplock_latency、之前那批 smaps 数据在哪。
---

# coldstart-archive

单应用冷启动实验的数据（每轮 10~40 个 smaps 快照 + 1 个 pftrace + CSV）在 `.worklog` 里非常散，
已经归档到 HDD 并逐文件压缩。本 skill 的作用就一件事：**先查索引，再用 csq 就地读，不要把数据解压回来**。

## 0. 一分钟上手

```bash
# csq 已软链到 ~/.local/bin/csq；下面是等价写法，PATH 里没有时用完整路径
CSQ=$(command -v csq || echo /home/nzzhao/.agents/skills/coldstart-archive/scripts/csq)

$CSQ list                       # 所有已归档 run（run / app / 4k|16k / 轮数 / 原始与压缩体积）
$CSQ list --app com.tencent.mm --cfg 16k
$CSQ path  --run douyin_16k_fadv1_com.tencent.mm   # 该 run 的绝对路径
$CSQ tree  --run douyin_16k_fadv1_com.tencent.mm --depth 5
$CSQ cat   --run douyin_16k_fadv1_com.tencent.mm round_3/douyin_coldstart/.../vmstat_after.txt
$CSQ grep '^Rss:' --run douyin_16k_fadv1_com.tencent.mm --type smaps -m 3
$CSQ grep -l 'SwapPss:  *[1-9]' --run douyin_16k --type smaps
```

`--run / --app / --cfg / --family` 四个筛选器所有子命令通用，值是子串/通配匹配。

## 1. 归档位置和布局

```
/mnt/hdd/.worklog/archive_runs/
├── INDEX.tsv                     # 全局索引：一行一个 run（所有 family 共用）
├── README.md                     # 人类可读的归档台账
├── coldstart_perapp_20261106/     # family
│   └── douyin_16k_fadv1_com.tencent.mm_20261106_174821/   # run，名字 = 原 .worklog 目录名
│       ├── ARCHIVE.json          # 原始路径 / 文件数 / 压缩前后字节 / 归档时间
│       ├── run_manifest.json.zst # 该次实验的完整配置（app_pkg、group=4k|16k、rounds、sysctl）
│       └── round_1 .. round_10/
└── (legacy) compact_mthp_debug/、mmap_lock_douyin/、kexp-20261016/   # 2026-10 之前的老归档，未压缩、未入 INDEX
```

**关键约定：每个文件都在原文件名后加 `.zst`，目录结构完全不变。** 因此：

- 找文件：路径就是把原 `.worklog` 路径里的目录名换成归档路径，文件名加 `.zst`
- 读文件：`csq cat`，或 `zstd -dc <file>.zst`
- 搜索：`rg -z`（csq grep 已经带 `-z`）；直接 `grep` 读到的是压缩字节，无效

## 2. 每个 round 里有什么（coldstart 数据语义）

```
round_N/
├── run_manifest.json                                  # 该轮实际生效的配置
└── douyin_coldstart/douyin_coldstart/
    ├── work/config.env, douyin_coldstart.sh           # 当轮脚本与参数（排查“这轮怎么跑的”先看这里）
    ├── logs/, run.log, stdout.log, exit_code          # 执行记录
    └── results/<时间戳>/
        ├── smaps/smaps_<时间戳>/                       # 冷启动过程中的快照序列
        │   ├── smaps_<n>_<monotonic_ns>_<pid>.txt     # 第 n 个快照的完整 /proc/pid/smaps
        │   └── status_<n>_<monotonic_ns>_<pid>.txt    # 同一时刻的 /proc/pid/status
        ├── trace.pftrace                              # 二进制 perfetto proto（28~39MB/轮，rg 读不了，见第 4 节）
        ├── mmaplock_latency.txt                       # mmap_lock 等待延迟采样
        ├── pg_lifecycle/*.csv                         # 页生命周期：alloc_free_by_tgid、madvise_dontneed
        ├── vmstat_before.txt / vmstat_after.txt        # 冷启动前后全局内存状态
        ├── logcat_displayed.txt                       # 首帧显示相关 logcat
        └── coldstart_<时间戳>.csv                     # 当轮汇总（启动耗时等）
```

- `smaps_<n>_...txt` 里 `n` 是快照序号，`<monotonic_ns>` 是相对时间基准（可跨快照排序，也可和 pftrace 时间对齐）
- 一个 app 的 4k/16k 两组数据是**不同 run 目录**，用 `--cfg 4k|16k` 区分；A/B 对比时要成对取

## 3. 常用查询配方

```bash
# 某 app 两档配置下的全部 run
$CSQ list --app zhihu

# 某轮 smaps 里 anonymous/dalvik 空间的 Pss
$CSQ grep -C 3 '\[anon:dalvik-main space\]' --run zhihu --cfg 16k --type smaps -m 2

# 只要命中文件列表（-l），例如哪些快照里有 dalvik space
$CSQ grep -l 'anon:dalvik-main space' --run zhihu --cfg 16k --type smaps | head

# 先看某个 run 里真实路径，再按相对路径读文件
$CSQ tree --run douyin_4k_fadv1_com.tencent.mm_20261106_174821 --depth 8 | rg vmstat
$CSQ cat  --run douyin_4k_fadv1_com.tencent.mm_20261106_174821 \
  round_1/douyin_coldstart/douyin_coldstart/results/<时间戳>/vmstat_after.txt

# 二进制 trace 用 SQL（见第 4 节）
$CSQ sql --run douyin_16k_fadv1_com.tencent.mm --round 1 \
  -Q 'select name, count(*) c, sum(dur)/1e6 ms from slice group by name order by ms desc limit 10;'
```

## 4. 二进制 pftrace 怎么查

`trace.pftrace` 是 **Perfetto proto 二进制**（不是文本），`rg` 直接搜会报 "binary file matches"。两条路：

```bash
# 路线 A：Trace Processor SQL（推荐，已装好在 ~/.local/bin/trace_processor_shell，Perfetto v54）
$CSQ sql --run douyin_16k_fadv1_com.zhihu.android --round 3 \
  -Q 'select name, count(*) c, sum(dur)/1e6 ms from slice group by name order by ms desc limit 10;'

# 常用表：slice（带 name/dur/ts 的区间事件）、counter、thread、process、
#         sched_slice、ftrace_event；时间单位 ns，dur/1e6 = 毫秒

# 路线 B：只想要文件，自己用 perfetto/traceconv 处理
$CSQ pftrace --run douyin_16k_fadv1_com.zhihu.android --round 3
# -> /tmp/coldstart-pftrace/<run>-round_3.pftrace（解压约 0.2s，已缓存，可重复用）
#    traceconv json <file> / trace_processor_shell -q query.sql <file>
```

- 解压缓存目录 `/tmp/coldstart-pftrace`，可用 `CS_PFTRACE_DIR` 改；重启后自动重建
- 不带 `--round` 且命中多个 trace 时，csq 会列出候选并退出（防止误读）
- 想还原成 Android 侧的 perfetto 查询口径，参考 skill `offcpu-perfetto` / `perf-report`

## 5. 归档新数据

```bash
$CSQ archive /home/nzzhao/learn_os/.worklog/<某个 run 目录> --family <族名> [--dry-run]
```

会做四件事：逐文件 `zstd -12` 压缩到 `/mnt/hdd/.worklog/archive_runs/<family>/<run>/`、
写 `ARCHIVE.json`、追加 `INDEX.tsv`、**删除源目录**（所以先 `--dry-run` 看体量和目标路径）。
中途失败的文件不会删源，脚本会非零退出并列出失败文件。

`csq reindex` 可以从磁盘现状重建 `INDEX.tsv`（只认带 `ARCHIVE.json` 的目录，老归档不受影响）。

## 6. 坑

| 坑 | 说明 |
|---|---|
| 直接用 `cat`/`grep` 读 | 读到压缩字节。用 `csq cat` / `rg -z` / `zstd -dc` |
| 解压整个族 | 8GB→1.2GB 的压缩就没意义了；就地读，别 restore |
| 删归档 | 源目录已删，归档是唯一副本，`rm` 即永久丢失 |
| 路径对不上 | 原 `.worklog` 路径换成归档路径 + 文件名加 `.zst`；`csq tree` 看真实结构 |
| `rg` 忘了 `-z` | 普通 rg 不会解压，必须 `-z`（csq grep 已内置） |
| 老归档没索引 | `compact_mthp_debug/`、`mmap_lock_douyin/`、`kexp-20261016/` 是 2026-10 的老归档，未压缩、不在 INDEX.tsv，直接按路径访问 |

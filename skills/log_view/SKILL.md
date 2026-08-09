---
name: log_view
description: >
  Log View — unified workspace log/result dashboard. Track, browse, search
  and download all workspace logs (logcat, kernel, CVD, xfstests, build) and
  experiment results (.tsv/.csv) in a self-contained HTML dashboard.
  Use when the user needs to start the dashboard, register a log, open the
  dashboard, search log content, preview result tables, or share the dashboard
  over LAN. After user-level install, type `log_view` (or `log_view .`) to
  start the current workspace dashboard and open the browser automatically.
---

# Log View

Workspace-wide log & result file dashboard with a self-contained HTML page.
`log_view` 一条命令完成三件事：启动 HTTP 看板服务、启动自动文件监视器（watcher）、
自动打开浏览器。看板自动发现工作区里的日志和实验结果文件，无需手动登记。

## 安装（一次，用户级）

不碰系统目录，全部装在用户目录：

```bash
# 1. 注册 skill（在各 agent 厂商目录建 log_view 软链）
python3 ~/.agents/install_skills.py ~/.agents/skills/log_view --scope user

# 2. 安装 PATH 命令（装到 ~/.local/bin/log_view）
bash ~/.agents/skills/log_view/install.sh
```

安装后直接在终端敲 `log_view` 即可。卸载：`rm ~/.local/bin/log_view`。

## 日常唯一要敲的命令

```bash
log_view          # 在当前工作区启动看板（或复用已运行的服务），自动打开浏览器
log_view .        # 同上，显式指定当前目录为工作区
log_view <dir>    # 用指定目录作为工作区启动
```

启动后终端会打印访问地址和浏览器状态：

```text
[log_view] {"started": true, "pid": 20442, "port": 8765}
[log_view] dashboard: http://192.168.1.5:8765/
[log_view] browser opened
```

默认绑定**本机局域网 IP**（自动探测）和端口 8765，同局域网设备可直接打开该地址。

### 工作区如何确定

`--workspace` 不传时，从**进程当前目录**开始自动探测工作区：

1. 先看当前目录，再看它的**父目录**（最多向上找一层，共两层）。
2. 两个目录里**任何一个存在以下任一标记**即定为工作区：`event_layer`、`.worklog`、`.vars.sh`、`scripts`、`AGENTS.md`。
3. 两层都没有标记：把当前目录本身当工作区。

```bash
cd /home/nzzhao/learn_os        # 这里有 .worklog → 工作区 = /home/nzzhao/learn_os
log_view                        # 无需 --workspace

cd /home/nzzhao/learn_os/scripts   # 自己无标记，但父目录有 → 工作区 = /home/nzzhao/learn_os
log_view

cd /tmp/random                  # 两层内都无标记 → 工作区 = /tmp/random
```

自动化或跨目录调用**必须显式传**：`log_view --workspace <绝对路径>` 或 `log_view <目录>`。

## 停止与状态

```bash
log_view --stop        # 停止服务（纯信号操作，不碰数据库）
log_view --status      # 查看运行状态/端口/健康
```

`--stop` 之后实时看板地址 `http://<ip>:8765/` 打不开；要看历史内容用
`log_view open`（服务没跑时自动回退打开离线静态快照），或 `log_view html`
重新生成快照。只想停止自动发现但继续浏览网页：`log_view --no-watch`。

## 其他启动选项

| 选项 | 作用 |
|---|---|
| `--host <IP>` | 绑定网卡（默认本机局域网 IP）；`127.0.0.1` 仅本机，`0.0.0.0` 所有网卡 |
| `--port <P>` | 端口（默认 8765） |
| `--no-open` | 启动后不自动开浏览器 |
| `--no-watch` | 不起监视器（只服务已入库文件） |
| `--foreground` | 前台运行（测试用） |
| `--watch-interval <秒>` | 监视防抖周期（默认 1.0） |

## 文件自动进看板，不用手动登记

把实验输出（`.log` `.txt` `.csv` `.tsv` `.json` `.md`）放进 `.worklog/`、`event_layer/`
或 `source-dirs --add` 过的目录，监视器会自动发现、分类、入库。浏览器刷新或点**刷新**按钮即可看到。

## Invocation Contract

`~/.agents/skills/log_view/log_registry.py` 是**唯一**的 CLI 程序。它刻意住在 skill 目录里，
同一份实现可用于任何装了这个 skill 的工作区；**不在** `<workspace>/scripts/` 里放包装脚本。
用户级安装后日常用 `log_view`，也可以直接用 Python 调用：

```bash
REGISTRY="$HOME/.agents/skills/log_view/log_registry.py"
python3 "$REGISTRY" --workspace "$WORKSPACE" --status
```

## Command Reference（每个命令和每个参数）

| 命令 | 作用 | 参数 |
|---|---|---|
| （无参数） | 启动 HTTP 看板 + 监视器，自动开浏览器，打印访问链接 | `--host`、`--port`、`--no-open`、`--no-watch`、`--foreground`、`--watch-interval`（见上表） |
| `--stop` | 停止服务（纯信号操作，不碰数据库） | 无 |
| `--status` | 查看运行状态/端口/健康 | 无 |
| `open` | 打开看板（服务在则开 HTTP，否则开离线快照） | 无 |
| `add <path> --purpose "..."` | 手动登记一个文件 | `--purpose`（必填）人工用途；`--category <类>` 指定分类；`--file-type <log/result/document/config>` 覆盖类型；`--tags "a,b"` 标签 |
| `refresh` | 手动全扫一次并入库（监视器开着时不需要） | 无 |
| `list` | 列出登记条目 | `--category <类>`；`--file-type <类型>`；`--since <YYYY-MM-DD>`；`--until`；`--tag` |
| `search <关键词>` | 在全部登记文件**内容**里全文搜索（优先用 ripgrep，没有则回退 grep），打印命中行 | `--max-count N`：每个文件最多显示 N 行命中（防止日志文件命中几千行刷屏，默认不限制） |
| `tail <id>` / `head <id>` | 查看某条目文件的内容（id 是 12 位十六进制，来自 `list`） | `-n N` 行数（默认 20） |
| `rm <id>` | 删除一个条目 | 无 |
| `source-dirs --add <dir>` | 增加监视目录 | `--list` 查看（✓ 存在 / ✗ 已失效）；`--rm <dir>` 移除 |
| `purposes` | 用 LLM 给自动发现且无 purpose 的文件批量补中文用途 | `--status` 查看进度；`--batch-size N`（默认 30）；`--max-entries N` |
| `html [--static]` | 生成离线静态看板快照（不用服务也能看，但不自动更新） | `--static` 用 file:// 链接 |

### Categories（分类，看板顶部的筛选胶囊）

logcat | kernel_log | cvd_boot | qemu_launch | worklog | script_log |
build_log | event_layer | xfstests | fio_bench | experiment | system | other

### File Types（文件类型，只有四种）

| Type | Suffixes | Behavior |
|------|----------|----------|
| `log` | `.log`, `.txt` | Open/download as text log |
| `result` | `.tsv`, `.csv` | Click-to-expand table preview (<500KB) plus download |
| `document` | `.md`, `.markdown` | Open/download as experiment summary, checkpoint, or note |
| `config` | `.json` | Open/download JSON manifests and metadata; JSON preview is retained |

## HTML Dashboard Features

- Category filter pills and one simple type filter: log / result / document / config
- Text search (Ctrl+F), sortable columns, date range, and 50-row pagination
- Four views: flat, date-grouped, experiment tree, and personal **Recent**
- Recent stores the most recently opened 300 files in the current browser; revisiting a file moves it to the top
- Revision/IndexedDB cache: reload and refresh fetch only new/changed registry records
- Click-to-expand TSV/CSV preview and JSON configuration preview
- A download action on every file row
- Existing compact GitHub-style dark theme

## Time and Sync Contract

- `created_at` is the stable user sort time: the owning experiment/trial directory birth time for worklog output, or the source file birth time for standalone files.
- `updated_at` is the source file content-modification time and orders files inside an expanded experiment.
- `added_at` is not part of the registry API or UI. First-ingestion audit, when needed, comes from the earliest revision-journal change.
- The watcher-private `(mtime_ns, size)` signature prevents reclassifying or re-upserting an unchanged published file; it is not a user timestamp.
- `revision` is delta-sync metadata, and daemon heartbeats/start times are operational metadata—not user sort keys.

## Serve Daemon

- Single-instance via `flock`, with PID/PGID, durable state, heartbeat, readiness check, and signal-safe stop
- Default bind: this machine's LAN IP plus loopback, so both `http://<LAN_IP>:<port>/` and `http://localhost:<port>/` work on this machine. `--host 127.0.0.1` for local-only, `--host 0.0.0.0` for all interfaces.
- Scan/watch pruning: subtrees deeper than 10 levels under a scan root are skipped entirely (worklog trees are at most ~7 levels; embedded source/build trees are 15-30 levels and are never registry content). If the watched tree still exceeds the inotify watch limit, change detection falls back to periodic full scans.
- Deleted source files are removed from the registry: file deletion/rename events trigger a reconciliation, and after each full pass entries whose source file is confirmed gone (missing on disk and absent from the active set) are dropped via the revision journal.
- On Linux, normal discovery uses inotify changed paths plus a bounded startup scan and low-frequency reconciliation; unsupported platforms retain the safe polling fallback. A file is published only after the configured stability window.
- SQLite/WAL at `<workspace>/event_layer/log_registry.sqlite3` is the shared source of truth for watcher, CLI, and HTTP server
- Browser clients poll `/api/meta`, then request `/api/sync` revision deltas into IndexedDB. Repeated API reads do not delay source-file stability publication.
- Route roles: `/health` is readiness only; `/api/meta` is lightweight global metadata; `/api/sync` transports revision deltas; `/api/query` is filtered/paginated data; `/api/entries` returns the full registry; `/_refresh` is compatibility/manual scan only.
- LAN access: `http://<host-ip>:<port>/`
- Files are served at `/files/<workspace-relpath>`; per-entry download uses an attachment endpoint
- `POST /_refresh` performs an immediate source scan for compatibility/manual use

## Files

| Path | Purpose |
|------|---------|
| `~/.agents/skills/log_view/log_registry.py` | The sole portable CLI tool |
| `~/.agents/skills/log_view/install.sh` | User-level PATH install: creates `~/.local/bin/log_view` |
| `~/.agents/skills/log_view/SKILL.md` | This file |
| `~/.local/bin/log_view` | User-level command (after `install.sh`) |
| `<workspace>/event_layer/log_registry.sqlite3` | Shared SQLite/WAL registry and revision journal |
| `<workspace>/event_layer/log_registry.json` | Legacy v1 import source; retained as a backup/reference |
| `<workspace>/event_layer/log_registry.html` | Offline static dashboard snapshot |
| `<workspace>/event_layer/log_source_dirs.txt` | Additional watcher/scan roots |
| `<workspace>/event_layer/log_registry.pid` | Daemon PID |
| `<workspace>/event_layer/log_registry.port` | Daemon port |
| `<workspace>/event_layer/log_registry.state.json` | Durable daemon state and heartbeat |

No per-workspace script wrapper is installed or required.

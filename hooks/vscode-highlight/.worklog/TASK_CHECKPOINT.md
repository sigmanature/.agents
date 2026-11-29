# TASK_CHECKPOINT.md — VSCode 崩溃排查自检参数表

## 动态参数表

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| 扩展启用状态 | enabled（fix2 已移回原目录） | `~/.vscode/extensions/opencode-local.opencode-code-highlight-0.0.1` | 重启 VSCode 后日志首行含 `extVersion: 0.0.1-fix2` | 本会话（手工 mv） | missing_log（待重启验证） |
| 扩展禁用方式（失效，已查明原因） | `extensions.disabledExtensions` settings.json 条目 | VSCode 用户设置 | 实测无效；源码证实 VSCode1.127 已移除该设置键，禁用状态改存应用级 storage（storageManager scope0），仅 UI 可写 | 本会话 | failed（已移除无效配置） |
| 扩展代码版本 | 0.0.1-fix2（已写入 .disabled- 目录，语法验证通过；待用户移回+激活） | extension.js | 日志首行含 `version: 0.0.1-fix2` | extension.js `activate()` 日志 | missing_log |
| 请求串行化 | enqueue 队列，杜绝并发请求交错 | extension.js HTTP handler | fix2 日志含 `queued <ms>`（排队>10ms 时） | extension.js | 代码已改，待激活验证 |
| 单次装饰上限 | 15 文件（超限跳过装饰仅打开） | extension.js `handleHighlight` | fix2 日志含 `decoration skipped` | extension.js | 代码已改，待激活验证 |
| 降级模式 minimal | `OPENCODE_HIGHLIGHT_MINIMAL=1`：跳过 decoration+reveal 仅定位 | extension.js env | 激活日志 `minimal: true` | extension.js | 代码已改，待激活验证 |
| 统一日志文件 | `~/.config/opencode/vscode-highlight.log` | 文件系统 | `tail -F` 观察 | extension.js + index.ts `log()` | ok |
| 日志轮转阈值 | 10MB（轮转到 .log.1） | extension.js | 文件 >10MB 时出现 .log.1 | extension.js `log()` | ok |
| 证据收集脚本 | `collect-crash-evidence.sh [天数]` | ~/.agents/hooks/vscode-highlight/ | 运行输出摘要 | 该脚本 | ok |
| 崩溃类型判定 | strings+dmp 分类（renderer/gpu/extensionHost） | Crashpad/completed | 摘要时间线每行有类型 | 收集脚本 | ok |
| 渲染器压力点：endCharacter | 真实行尾（弃用 MAX_SAFE_INTEGER） | extension.js `handleHighlight` | fix1 日志含 `endChar=` 值 | extension.js | 代码已改，待激活验证 |
| 渲染器压力点：revealRange | 仅 reveal 起始行（弃用整段大范围） | extension.js `handleHighlight` | fix1 日志含 reveal 目标行 | extension.js | 代码已改，待激活验证 |
| 标签页抖动：editor 复用 | 已显示文档直接复用，不重开 | extension.js `handleHighlight` | fix1 日志含 `reused editor` 分支 | extension.js | 代码已改，待激活验证 |

## 2026-09-15 本次修复自检

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| 扩展代码版本 | `0.0.1-fix5-comments-port-leases` | `extension.js` | `vscode-highlight.log` 的 `extension activating` 含该版本 | `extension.js` `activate()` | ok |
| canonical 端口指针 | `36831`（当前运行值） | `~/.config/opencode/vscode-highlight.port` | `cat` 后对 `GET /health` 请求 | `extension.js` `writePort()` | ok |
| 实例端口租约 | `vscode-highlight.port.3386199.mu2k399r.nqby0rvm` | `~/.config/opencode/` | `find` 租约文件并请求其端口的 `/health` | `extension.js` `writePort()` | ok |
| 多窗口退出接管 | 双实例：先退出者只删自身租约，后退出者才删 canonical | 扩展生命周期 | 双实例冒烟测试：另一端口继续返回 200 | `extension.js` `deactivate()` | ok |
| `fs.inotify.max_user_instances` | `128`（目标 `1024`，未生效） | 内核 sysctl | `sysctl fs.inotify.max_user_instances` | `/etc/sysctl.d/99-inotify.conf`（需管理员写入） | failed |
| `fs.inotify.max_user_watches` | `2097152` | 内核 sysctl | `sysctl fs.inotify.max_user_watches` | `/etc/sysctl.d/99-inotify.conf` | ok |
| 真实高亮与批注 | `ok: true`、`annotated: true` | 扩展 HTTP `/highlight` | `curl` 返回结果和扩展日志 | `extension.js` `handleHighlight()` | ok |

## 基线数据（禁用前，2026-08-12）

- 当日崩溃 14 次，全部 `renderer`/`gpu` 进程，退出码 132（SIGILL）
- 崩溃时刻：13:00, 13:03, 15:09, 15:12, 15:24, 16:05, 16:17, 16:27, 16:49, 16:51, 17:27, 20:57, 21:00, 21:03
- 扩展宿主独立崩溃：无（最近一次 2026-06-16，早于扩展安装 8-09）
- 崩溃前兆：扩展宿主 unresponsive（20:57:36）+ Claude Code `WebSocket is not open` 错误风暴

## 对照观察记录

| 日期 | 阶段 | 崩溃次数 | 崩溃类型 | 备注 |
|---|---|---|---|---|
| 2026-08-12 | 禁用前基线 | 14 | renderer/gpu SIGILL | 计入上方时间线 |
| 2026-08-12 21:07-21:13 | 无效禁用期（settings.json 方式，扩展仍在运行） | 4（21:05/21:07/21:11/21:13） | renderer/gpu SIGILL | 数据作废：禁用未生效，扩展全程运行；21:09 新实例 exthost.log 仍激活扩展 |
| 2026-08-12 21:14 | 止血生效（扩展目录移出为 `.disabled-` 前缀） | — | — | 需重启 VSCode 后确认 |
| 2026-08-12 21:14 之后 | 禁用期（目录移出） | （待填） | （待填） | 用户重启 VSCode 后观察 |
| 2026-08-12 21:40 | fix2 移回启用（请求串行/装饰上限/minimal 模式） | — | — | 等用户重启 VSCode 验证激活 |
| 2026-08-12 21:18:57 | 最后一次崩溃（+0x6b9255f，fix1 运行期） | — | — | 之后 0 崩溃（截至 8/13 14:45，约 17.5h） |
| 2026-08-13 06:42 | fix2 激活（extVersion 0.0.1-fix2, minimal=false） | 0 | — | 至 14:45 高亮请求数=0（空载期，未触发验证） |
| （待填） | 重新启用 fix1 | （待填） | （待填） | 移回目录 + UI 管理（新机制） |

## 已知问题（非崩溃源）

- 多窗口端口竞争：已在 2026-09-15 修复为每个扩展实例独立租约，并由 OpenCode 探测活端口；不再把该项列为未修复问题。

## 崩溃根因分析（minidump 解析，2026-08-12 21:30）

### 方法
- 用 python `minidump` 库解析全部 34 个 Crashpad 转储：异常码 + 崩溃线程 RIP（x64 CONTEXT 偏移 0xF8）+ 相对 `/usr/share/code/code` 基址偏移；objdump 反汇编崩溃点。

### 结论
1. **主崩溃点 `+0x6b9255f`（24/34 次，含 8/12 当天 18 次）**：指令 `ud2`（未定义指令 = V8 内部 FATAL/UNREACHABLE），紧邻调用 `v8::BackingStore::EmptyDeleter`（ArrayBuffer 底层存储释放器），函数引用 cppgc（V8 C++ 对象 GC）`CagedHeapBase::g_age_table_size_` 全局 → **V8 ArrayBuffer/BackingStore + CagedHeap 生命周期路径的确定性崩溃**。
2. **不是 GPU 驱动问题**：转储模块列表无 libEGL/GLES/mesa；异常码为 SIGTRAP/SIGILL（CHECK/ud2），非 GPU 常见 SIGSEGV。
3. **时间相关性**：`+0x6b9255f` 崩溃在扩展安装（8/9）前仅 2 次（7/29），安装后 8/12 当天 18 次 → 该 V8 路径在扩展之前就存在（低频），扩展的高频渲染操作（setDecorations/revealRange/标签页切换）显著提高触发频率。
4. 扩展宿主独立崩溃（`+0x66be6ed`，6 次）集中在 4-6 月，早于扩展安装，与本次问题无关。

### 待禁用期数据回答的问题
- 禁用扩展后崩溃是否消失：消失 → 扩展是必要触发者（fix1 修复方向正确）；仍崩 → V8 路径本身故障（需升级/降级 VSCode 或上报），扩展只是放大器。

### 假设修正（2026-08-13 14:50，用户观察+日志核实）
- **"扩展高亮操作放大崩溃"假设已被证伪**：fix1 激活后（21:12/21:15）至 21:18:57 崩溃之间，日志零高亮请求（仅 activating + Canceled）；21:13:53 同。用户未触发任何高亮也崩溃。
- 剩余假设：
  - H1（证据较强）：V8 `+0x6b9255f` 缺陷自发触发（7/29 扩展安装前已崩 2 次；8/12 崩溃 13:00-21:18 全天散布，其中 13:00-17:27 时段扩展为 8/9 老版本，无日志可查）
  - H2（证据弱）：扩展激活副作用（createTextEditorDecorationType/server 注册）微调渲染器状态后触发缺陷——21:12 激活→21:13:53 崩（1.5min）、21:15 激活→21:18:57 崩（3.5min），时序相关但窗口归属未确认
- 判定实验：fix2 运行中高强度使用+触发高亮，观察崩溃率；若怀疑 H2，目录移出对照 1 天。

### 实验建议（禁用期可做）
- 禁用期高强度使用 VSCode（大文件、快速切换标签、滚动长文档），观察是否触发同点崩溃 → 判断"高强度渲染"本身是否充分条件。

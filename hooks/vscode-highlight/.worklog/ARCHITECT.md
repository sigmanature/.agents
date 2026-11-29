# ARCHITECT.md — VSCode 崩溃排查（opencode-code-highlight 扩展）

## 1. 最小用户需求集合

用户发现 VSCode 崩溃次数在 highlight 扩展安装后明显变多（2026-08-12 当天 14 次渲染器/GPU 崩溃）。要求：

- 禁用扩展作为止血 + 对照实验（已执行：settings.json 加入 disabledExtensions）
- 修复扩展代码中可能触发渲染器崩溃的压力点，且**每个修复点必须留日志**
- 崩溃证据可一键收集、可对照（禁用前基线 vs 禁用后）
- 日志必须能区分"修复前/修复后"代码版本（版本标记）

## 2. 最终交互体验（用户视角）

1. 用户 Reload Window（VSCode 内 Ctrl+Shift+P → Reload Window）→ 扩展停用，崩溃不再由 highlight 触发
2. 用户照常用 VSCode 1-2 天 → 崩溃若消失，证明扩展是触发者；若仍崩，说明另有根源（GPU 路径）
3. 期间每次崩溃后运行 `collect-crash-evidence.sh` → 得到带时间线摘要的证据包
4. 用户重新启用扩展（移除 settings.json 条目）→ Reload → 日志首行出现 `version: 0.0.1-fix1`，确认修复版在跑
5. 对比崩溃频率判断修复是否有效

## 3. 需求到架构的映射

| 用户需求 | 文件 | 职责 | 为什么必需 |
|---|---|---|---|
| 禁用扩展 | `~/.config/Code/User/settings.json` | `extensions.disabledExtensions` 条目 | 止血 + 对照实验 |
| 扩展侧日志（含修复点） | `~/.vscode/extensions/opencode-local.opencode-code-highlight-0.0.1/extension.js` | 文件日志 + 崩溃捕获 + 版本标记 + 每请求/每文件/修复分支日志 | 崩溃时刻现场证据 |
| opencode 侧日志（时间线对齐） | `~/.agents/hooks/vscode-highlight/index.ts` | `[oc-plugin]` 前缀日志 | 请求→响应全链路可对照 |
| 崩溃证据一键收集 | `~/.agents/hooks/vscode-highlight/collect-crash-evidence.sh` | 打包 dmp/日志/扩展代码版本 + 摘要 | 无需手动翻目录 |
| 实验状态权威记录 | `~/.agents/hooks/vscode-highlight/.worklog/TASK_CHECKPOINT.md` | 动态参数表 + 基线/对照数据 | 跨会话可恢复、审计 |

## 4. 最小数据与状态

- `~/.config/opencode/vscode-highlight.log`：两侧共享的日志时间线（>10MB 轮转）。用户观察命令 `tail -F`。
- `~/.config/opencode/vscode-highlight.port`：当前推荐端口指针；另有 `vscode-highlight.port.<实例标识>` 作为每个扩展实例的独立租约。
- `.worklog/TASK_CHECKPOINT.md`：参数表 + 基线数据 + 对照观察记录。实验期间持续维护，结束后保留作审计。
- `collect-crash-evidence.sh` 输出 `~/vscode-crash-evidence-<时间戳>.tar.gz` + summary.txt。

## 5. 可行性边界与取舍

- 可机械验证：崩溃类型/时间线（dmp 类型分类 + main.log 记录）、修复版是否激活（日志版本标记）、语法检查。
- 不能机械证明：扩展与崩溃的因果关系（需要禁用/启用对照的时间观察）；渲染器 SIGILL 的 GPU 侧根因（需 `code --disable-gpu` 对照，或由用户决定是否上报 VSCode）。
- 取舍：修复点是"降低已知渲染器压力"（MAX_SAFE_INTEGER 行尾、大范围 revealRange、重复打开标签页），不承诺根治；结论以对照数据为准。

## 6. 当前状态

- 已存在：日志增强版 extension.js（21:03 已生效）、oc-plugin 日志、收集脚本、settings.json 禁用条目。
- 本次新增：修复版 extension.js（fix1：真实行尾位置、缩小 reveal、复用编辑器、版本标记）。
- 下一步：用户 Reload Window → 观察禁用期崩溃 → 重新启用验证 fix1。

---

# 追加改造（2026-08-19）：强制高亮 + 全链路高亮

## 1. 新需求

用户观察到本插件提供的 `vscode_highlight` 工具被 AI 调用不积极，且高亮时只覆盖链路上的一两处代码，不会把整条链路的代码全部高亮。要求把该工具的使用改造为强制性，并让模型解释与高亮范围绑定批注。

## 2. 最终交互体验

1. 用户要求解释/总结一段代码或一条调用链（跨多个文件）
2. 我（opencode 主 agent）在回答中讲解代码时，VS Code 自动打开相关文件并高亮整条链路的**每一段关键代码**：入口 → 中间每个环节 → 出口，单次批量完成
3. 不再出现"讲解了代码却不高亮"或"只高亮一两处"的情况
4. 规则随会话压缩保留，长会话不会丢失

## 3. 实现映射

| 机制 | 文件 | 职责 |
|---|---|---|
| 系统提示强制规则 | `~/.agents/hooks/vscode-highlight/index.ts` 的 `MANDATORY_RULE` 常量 | 注入 `experimental.chat.system.transform`，每次请求模型必须读到"讲解代码必须调用 + 整条链路全部高亮 + 单次批量" |
| 工具描述强化 | 同上，`tool({ description })` | 工具定义层面用 MANDATORY 语气 + 链路要求（模型选工具时可见） |
| 跨压缩保留 | 同上，`experimental.session.compacting` | 上下文压缩时把规则写进压缩上下文，压缩后不丢 |
| 生效审计 | 同上，`system-rule-injected` 日志行 | `tail -F ~/.config/opencode/vscode-highlight.log` 可见规则注入记录，便于验证生效 |

## 4. 关键取舍

- 子代理（explore/general task 工具集无 `vscode_highlight`）也会收到规则注入，规则内已注明"工具不可用时忽略"，避免子代理收到无法执行的指令
- 批注功能已实现：每个连续高亮块最多对应一个 OpenCode 批注线程；同一块的多轮交流使用同一线程回复，不创建多个独立批注框
- 强制规则只约束行为（必须调用工具），无法机械验证"高亮是否真的覆盖整条链路"——覆盖完整性依赖模型理解，属于可谨慎表达的边界

## 5. 验证记录（2026-08-19）

- `opencode run "..."` 冒烟通过，插件加载无语法错误
- 日志出现 `system-rule-injected {"ruleLen":906,"systemLen":2}`：规则注入成功，`systemLen: 2` 证明原有系统提示保留（未覆盖），每次请求从原始系统提示重建（不累积）

---

# 追加改造（2026-08-27）：插件修复 + 路径迁移

## 1. 变更

- 插件位置从 `~/.agents/hooks/vscode-highlight/index.ts` 迁移到 `~/.config/opencode/plugins/vscode-highlight/index.ts`（opencode 插件目录，经 `opencode.json` 的 `plugin` 数组加载）。
- 今日诊断：扩展今早 01:21/01:22 两次 `deactivating` 后未再 activating，端口文件被删（当前扩展未激活）。日志 13 天累计 4383 条 `system-rule-injected`（每次 LLM 请求同步写一条）。每次 deactivate 刷 10+ 条 `unhandledRejection {"name":"Canceled"}` 误报。

## 2. 本次修复（fix3 / index.ts 相同日期备份可 diff）

| 修复 | 文件 | 效果 |
|---|---|---|
| no-port-file（扩展未激活）也回落 `code --goto` | plugins/vscode-highlight/index.ts | 高亮链路断了时光标定位仍可用，不再只返回提示 |
| `system.transform` 注入前去重 + 日志 10s 限频 | plugins/vscode-highlight/index.ts | 消除 4383 条/13 天的重复日志与同步写文件开销 |
| `session.compacting` 注入前去重 | plugins/vscode-highlight/index.ts | 防压缩上下文重复累积 |
| `unhandledRejection` 忽略 Canceled | extension.js（version 0.0.1-fix3） | deactivate 竞态不再刷 error 日志 |

备份：`index.ts.bak-20260827`、`extension.js.bak-20260827`。

## 3. 当前状态

- 插件侧代码已改完并通过 tsc。插件是启动时加载，**下次 opencode 会话生效**（当前会话不受影响）。
- 扩展侧代码已改完（node --check 通过），需要用户在 VS Code 执行 **Reload Window** 激活 fix3，日志应出现 `version: 0.0.1-fix3`。
- VS Code 扩展安装目录没有独立源码包；源 hook 在启动时检查并补齐 `untrustedWorkspaces.supported`，当前安装副本已包含该字段。

---

# 追加改造（2026-09-06）：连续高亮块批注

## 1. 最小用户需求

- 模型解释代码时，VS Code 同时显示对应的连续代码高亮和模型批注。
- 一个连续高亮块只允许一个批注线程，避免同一范围出现多个独立批注框。
- 新一批模型结果替换旧高亮和旧批注；纯高亮请求仍然可不带批注。

## 2. 最终交互体验

1. 模型调用 `vscode_highlight`，每个 `files` 条目代表一段连续行范围。
2. 条目带 `comment` 时，VS Code 对同一 `Range` 创建一个原生 Comments 批注线程。
3. 用户可以在 VS Code 编辑器批注区查看模型说明，也可以在同一线程回复。
4. 下一次调用先清理旧装饰和旧批注，再显示新的范围；同一请求中的重复范围只保留第一次。

## 3. 需求到架构映射

| 用户需求 | 文件 | 职责 | 为什么必需 |
|---|---|---|---|
| 模型传递批注 | `~/.agents/hooks/vscode-highlight/index.ts` | `HighlightTarget.comment`、工具 schema 和模型规则 | 没有该字段，模型解释无法与具体范围绑定 |
| 编辑器显示批注 | `~/.vscode/extensions/opencode-local.opencode-code-highlight-0.0.1/extension.js` | 创建/保存/清理 `CommentThread` | 原生 Comments UI 负责显示右侧批注和线程 |
| 保持 Restricted Mode | 扩展 `package.json` | 声明 `untrustedWorkspaces.supported` | 不信任工作区也能运行本功能 |

## 4. 最小数据与状态

- `comment`：当前连续高亮块的一条模型说明；为空时只高亮，不创建空批注。
- `CommentThread`：VS Code 原生批注线程，按范围保存一条模型批注，并允许用户回复；新请求清理，不做跨重启持久化。
- `decorated[uri].threads`：当前请求中每个文件的批注线程引用，用于和高亮一起清除；仅运行时存在。
- 重复块键 `uri:start-end`：防止同一请求为同一连续范围创建多个批注线程；请求结束后删除。

## 5. 可行性边界与取舍

- 机械保证：每个 `files` 条目最多创建一个线程；完全相同的范围在同一请求中去重；新请求同时清理高亮和批注。
- VS Code 控制批注气泡布局，不能保证完全复刻 WPS 的固定右侧卡片。
- 当前不做批注跨 Reload 持久化、代码编辑后的自动重定位、跨多个不连续范围的单一批注。

## 6. 当前状态

- OpenCode 工具协议已支持 `comment`。
- VS Code 扩展已使用原生 `CommentController` / `CommentThread` 创建批注。
- 扩展版本日志标记为 `0.0.1-fix4-comments`。

---

# 追加改造（2026-09-03）：Restricted Mode 支持持久化

## 1. 变更

- 当前 VS Code 扩展没有独立源码包，实际安装清单位于 `~/.vscode/extensions/opencode-local.opencode-code-highlight-0.0.1/package.json`。
- 源 hook `~/.agents/hooks/vscode-highlight/index.ts` 在 OpenCode 启动时检查匹配的扩展清单，并补齐 `capabilities.untrustedWorkspaces.supported: true`。

## 2. 用户可见效果

- VS Code 仍可保持 `Restricted Mode`，不需要关闭整个工作区信任保护。
- 当前安装副本已支持 Restricted Mode；即使后续重新安装扩展覆盖清单，下次 OpenCode 启动也会自动补齐该声明。

## 3. 验证

- 当前扩展清单 JSON 解析通过。
- 当前扩展 `extension.js` 的 Node 语法检查通过。
- 源 `index.ts` 使用 Node 25 的 TypeScript 类型剥离模式加载通过。

---

# 追加改造（2026-09-15）：多窗口端口租约与恢复

## 1. 最终交互体验

用户在任意 VS Code 窗口调用高亮工具时，系统自动找到仍存活的高亮扩展实例，连续高亮和对应批注正常显示；关闭一个窗口不会让其他窗口退回 `code --goto` 降级。用户不需要手工删除端口文件。

## 2. 需求到架构映射

| 用户需求 | 文件 | 职责 | 为什么必需 |
|---|---|---|---|
| 多窗口同时可用 | `~/.vscode/extensions/opencode-local.opencode-code-highlight-0.0.1/extension.js` | 为每个扩展实例写独立端口租约，并维护 canonical（当前推荐）端口指针 | 关闭一个窗口时只删除自己的租约，不能误删其他窗口的入口 |
| 清理后仍能找到活实例 | 同上 | 暴露 `GET /health` 健康检查，退出时选举替代实例 | 端口文件存在不等于服务仍存活；健康检查避免使用陈旧端口 |
| OpenCode 能跨窗口恢复 | `/home/nzzhao/.agents/hooks/vscode-highlight/index.ts` | 读取 canonical 端口并扫描 `vscode-highlight.port.*` 租约，逐个探测后发送高亮请求 | canonical 丢失或指向旧实例时仍可找到其他活实例 |
| Restricted Mode（受限模式）继续支持 | 同上 `ensureRestrictedModeSupport()` | 保持扩展清单的 `untrustedWorkspaces.supported=true` | 受限工作区仍能加载高亮扩展 |

## 3. 最小数据与状态

- `vscode-highlight.port`：只保存一个纯端口号，供旧版和新版 OpenCode 读取；只在它仍指向退出实例时被替换或删除。
- `vscode-highlight.port.<实例标识>`：每个扩展实例的独立租约，只保存该实例的端口号；实例退出时只删除自己的文件。
- `/health` 返回端口、进程号、实例标识和扩展版本；这是运行时验证服务存活所必需的，不保存用户代码或批注内容。
- 高亮范围与批注仍是一一对应关系：一个连续范围最多创建一个批注线程；新请求继续清理旧范围和旧线程。

## 4. 可行性边界与取舍

- 可以机械验证：租约文件是否存在、canonical 是否指向存活端口、`/health` 是否返回成功、真实请求是否返回 `annotated: true`。
- 进程异常退出时可能留下陈旧租约文件；OpenCode 会先探测端口再发送请求，因此陈旧文件不会被当作活实例使用。
- `fs.inotify.max_user_instances` 当前仍为 128；本次会话没有免密管理员权限，未宣称已把它改为 1024。现有 `max_user_watches=2097152` 已生效。

## 5. 当前状态

- 已完成：扩展版本 `0.0.1-fix5-comments-port-leases` 已加载；双实例退场测试通过；真实高亮+批注请求返回 `ok: true` 与 `annotated: true`。
- 已完成：重启 VS Code 扩展宿主，当前 canonical 端口和实例租约均存在。
- 未完成：把 `fs.inotify.max_user_instances` 持久化到系统，需要管理员执行 `sudo` 命令；这不是端口修复的前置条件。

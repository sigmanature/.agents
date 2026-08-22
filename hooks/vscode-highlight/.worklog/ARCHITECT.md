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
- `~/.config/opencode/vscode-highlight.port`：扩展监听端口（每次激活重写）。无新文件。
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

用户观察到本插件提供的 `vscode_highlight` 工具被 AI 调用不积极，且高亮时只覆盖链路上的一两处代码，不会把整条链路的代码全部高亮。要求把该工具的使用改造为强制性。批注功能（对高亮部分代码加批注）用户明确表示后续再议，本次不实现。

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
- 批注功能（扩展端高亮时附带注释文本）未实现，待用户后续提出
- 强制规则只约束行为（必须调用工具），无法机械验证"高亮是否真的覆盖整条链路"——覆盖完整性依赖模型理解，属于可谨慎表达的边界

## 5. 验证记录（2026-08-19）

- `opencode run "..."` 冒烟通过，插件加载无语法错误
- 日志出现 `system-rule-injected {"ruleLen":906,"systemLen":2}`：规则注入成功，`systemLen: 2` 证明原有系统提示保留（未覆盖），每次请求从原始系统提示重建（不累积）

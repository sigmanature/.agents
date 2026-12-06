# hot-hook-shim（已退役，2026-12-06）

它原本做三件事：按 `~/.opencode/hot-hooks.json` 把工具事件路由到外部脚本、支持改脚本即生效、
提供 `hot-hook` 管理工具。v2 的插件本身就会按配置热重载，因此这层调度没有继续存在的价值。

退役时 21 条条目按去向拆分：

| 原条目 | 现在的位置 |
|---|---|
| `search-guard-bash` | 早已迁到 `plugins-v2/search-guard`（TS） |
| `no-bare-pkill-pgrep-f`、`no-bare-patterns-after-*` | `plugins-v2/ps-kill-audit`（TS 直译） |
| `tmp-path-guard-*` | `plugins-v2/tmp-path-guard`（TS 直译） |
| `comment-polish-*`、`commit-polish-bash`、`code-review-*` | `plugins-v2/code-review`（调用原 python 脚本） |
| `diff-preview-hint-*` | `plugins-v2/diff-preview-hint`（调用原 python 脚本） |
| `report-gate-review-*` | `plugins-v2/report-gate-review`（调用原 python 脚本） |
| `abs-path-rule`、`git-commit-rule`、`tmp-path-rule` | 删除：规则文本与 `~/.agents/AGENTS.md` 逐字重复 |
| `exp-lock-gate` | 删除：退役前就是 disabled |

本目录只保留源码备查，不参与加载。恢复方式：把 `index.ts` 放回
`~/.config/opencode-v2/plugins-v2/hot-hook-shim/` 并在 `opencode.json` 的 `plugins` 里加回该路径。

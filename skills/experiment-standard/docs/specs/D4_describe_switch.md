# D4 描述架构切换规格（C16）— describe_round 与旧后台扫的衔接

## 1. 背景与目标

log_view 现有 `cmd_purposes`（`~/.agents/skills/log_view/registry_cli.py:255`）在
后台对 store 中打 `auto` 标签、且尚无 `purpose` 的条目**逐个批量**生成用途说明。
它的输入只有文件路径列表（无轮次上下文），且运行时机与实验无关。

D4 交付的 `scripts/describe_round.py` 把用途生成**切换到实验后流程**：

- 输入是一整个轮次目录：读该轮 `manifest.json` + 主题 `ARCHITECT.md` +
  （若有）`FAIL_SUMMARY.md` 作上下文，再列出该轮全部文件；
- 带上下文**一次性**交 DeepSeek V4 Flash 生成每文件用途；
- 写回同一个 log_view store（复用 `store.update_entry`，路径为相对 workspace）。

切换后，新文件的用途说明由 describe_round 在轮次结束后立即产生；旧的
`cmd_purposes` 后台扫**保留作兜底**，只处理 describe_round 尚未覆盖的旧条目。

## 2. 用户最终体验（先讲体验，再讲机制）

1. 实验某轮跑完（或失败链汇总生成后），用户或主 agent 执行一行命令：
   `python describe_round.py <轮次目录> [--workspace <ws>]`。
2. 数秒后用户打开 log_view 看板，该轮每个文件旁已出现 ≤20 字的中文用途说明，
   且标签带 `purposed`（已描述过）。
3. 历史遗留的、从未被描述过的旧文件仍会被 log_view 后台扫逐个补齐
   （兜底路径不变，用户无需感知）。
4. 描述失败（模型不可用/返回畸形 JSON）时，看板不写回任何内容，
   错误写入 toollog（`event_layer/toollog/describe_round.log`），用户可据此定位。

## 3. 切换点与新旧共存规则

| 项 | 旧后台扫（cmd_purposes） | 新实验后流程（describe_round） |
|---|---|---|
| 触发 | log_view 手动命令 | 轮次结束后显式调用 |
| 输入 | store 中 `"auto" in tags and not purpose` 的条目 | 轮次目录 + 上下文 |
| 上下文 | 无 | manifest + ARCHITECT.md + FAIL_SUMMARY.md |
| 写回 | `store.update_entry(id, purpose, tags+["purposed"])` | 同左（同一 store） |
| 幂等 | 已有 purpose 的条目天然被过滤 | 已有 purpose 的条目会被重新生成并覆盖 |

**共存规则**：

1. `cmd_purposes` 的过滤条件（`not entry.get("purpose")`）保证：describe_round
   写回过的条目（有 purpose + `purposed` 标签）不会再被后台扫重复处理 —— 二者天然互补。
2. describe_round 对**已存在 purpose** 的条目也会覆盖更新（轮次上下文更准）。
   这是有意为之：实验后流程的上下文优于后台扫，覆盖旧值是预期行为。
3. describe_round 找不到 store 条目时（文件未被 scan），把该路径记入返回的
   `skipped` 列表并写 toollog，不自动 upsert —— 新文件仍由 log_view 扫描器
   （或 `log_view refresh`）入库后再描述。避免 describe_round 越权改写 store 分类。
4. 不修改 log_view 任何源码（遵守 §1.7）。cmd_purposes 一行不改。

## 4. 调用方式与参数

```
python scripts/describe_round.py <轮次目录> [--workspace <ws>] \
    [--registry-dir <dir>] [--toollog <path>] [--dry-run]
```

- `--workspace`：log_view workspace（含 `event_layer/log_registry.sqlite3`）。
  缺省时向上推断：轮次目录 `.worklog/<主题>/rounds/<轮次>` 的主题两级之上。
- `--registry-dir`：`registry_store.py` 所在目录（默认
  `~/.agents/skills/log_view`）。动态导入，本模块零第三方依赖。
- `--dry-run`：只生成用途，不写回（用于试跑/测试）。
- 输出 JSON：`{"round_dir","files","purposes","written","skipped"}`。

## 5. 模型网关

抄 report_hook.py 的 internal 网关读取逻辑：`tomllib` 读 `~/.codex/config.toml`
的 `[model_providers.internal]`（base_url + env_key），环境变量取 key，
POST `{base_url}/chat/completions`，model 固定 `deepseek/deepseek-v4-flash`。

## 6. 回滚

回滚 = 停用 describe_round、继续只用 cmd_purposes：两者写同一 store、
同一字段，互不冲突；无迁移、无破坏性结构变化。

---

## 7. 待接线清单（opencode hook 事件名不确定处，不臆造）

params_maintain_hook.py 已提供 `opencode` 入口（stdin JSON 事件，调用与
codex 相同的核心函数 `handle_opencode`）。**具体绑定到 opencode 的哪个 hook
事件、事件 dict 的实际字段名（如 prompt/cwd/session_id 是否如此命名），
需要接线方读取 opencode 的 hook 文档后确认**，本域不臆造事件名。候选事件点：

| 候选接线点 | 说明 | 状态 |
|---|---|---|
| 用户提示提交类事件 | 检测"要改 PARAMS.md"意图，注入指引 | 待接线方确认事件名 |
| 会话结束类事件 | 执行维护 + params_lib 回验 + 写回 | 待接线方确认事件名 |
| codex（report_hook 同款） | `user-prompt` / `stop` 已实现并测试 | 已接线 |

接线验收标准（D1 契约落地后）：改 PARAMS.md 意图触发后，PARAMS.md 被模型
维护并通过 `params_lib.parse` 回验；畸形表返回 block 且原文件字节不变。

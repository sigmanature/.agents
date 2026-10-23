# code-review-hook

审核与润色钩子的统一目录。三个执行体共享同一套规则、日志和状态目录。

## 目录

```
code-review-hook/
├── code_review_hook.py      # after: 代码/提交信息审核 (deepseek, 只读, 注入摘要)
├── gemini_client.py         # before: 两个润色 stage 共用的 Gemini 客户端
├── config.json              # 审核引擎配置
├── stages/
│   ├── comment/
│   │   ├── hook.py          # before: write/edit 注释润色
│   │   ├── polish.py        # C 注释扫描 + 改写 + 自检
│   │   └── rules.md         # 注释风格规则
│   └── commit/
│       ├── hook.py          # before: git commit -m 提交信息润色
│       └── rules.md         # 提交信息风格规则
├── packs/                   # 审核场景包: default/kernel/shell/commitmsg
├── reviews/                 # 审核结果 (运行时)
├── commit_state/            # before 阶段写入的 pre-commit HEAD (运行时)
├── seen.json                # 审核去重 (运行时)
└── review_hook.log          # 审核日志 (运行时)
```

## 注册 (opencode hot-hooks)

| id | 事件 | 脚本 |
| --- | --- | --- |
| `comment-polish-write` / `comment-polish-edit` | `tool.execute.before` | `stages/comment/hook.py` |
| `commit-polish-bash` | `tool.execute.before` | `stages/commit/hook.py` |
| `code-review-write` / `code-review-edit` / `code-review-bash` | `tool.execute.after` | `code_review_hook.py` |

开关仍在 `/home/nzzhao/.opencode/hot-hooks.json` 的 `enabled` 字段；润色与审核
的模型、超时、规则路径分别由脚本常量和 `config.json` 决定。

## 协议

- before 阶段: stdin 收 `{"tool":...,"input":{...}}`，stdout 返回
  `{"args":{...}}` 覆盖工具参数；失败一律返回空 args (fail-open)。
- after 阶段: stdin 收 `{"tool":...,"input":{"args":{...}}}`，stdout 返回
  `{"output":"..."}` 注入摘要；不返回则不注入。

## 自检

```bash
python3 stages/comment/polish.py --selftest
COMMIT_POLISH_FAKE=1 printf '%s' \
  '{"tool":"bash","input":{"command":"git commit -m \"test\""}}' \
  | python3 stages/commit/hook.py
```

## 规则来源

- 注释: `stages/comment/rules.md`（被 `packs/default/rules.md` 引用）
- 提交信息: `stages/commit/rules.md`（润色）与 `packs/commitmsg/rules.md`（审核）

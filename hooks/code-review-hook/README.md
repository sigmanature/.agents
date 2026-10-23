# code-review-hook

审核与润色钩子的统一入口。所有能力都是 `packs/<name>/` 场景包，由
`code_review_hook.py` 按 `stage × tool × selector` 路由；不再有独立 stage 目录。

## 目录

```
code-review-hook/
├── code_review_hook.py      # 唯一入口: before 改参数 / after 注入审核
├── gemini_client.py         # comment/commit 两个 mutate 包共用
├── config.json              # 单元开关 + 审核引擎参数
├── packs/
│   ├── default/             # after review: 恒真兜底
│   ├── kernel/              # after review: 内核代码
│   ├── shell/               # after review: shell 脚本
│   ├── commitmsg/           # after review: git commit 信息
│   ├── comment-polish/      # before mutate: 注释改写
│   │   ├── pack.yaml
│   │   ├── handler.py       # mutate(args, pack, ctx)
│   │   ├── polish.py        # C 注释扫描/改写/自检
│   │   └── rules.md
│   └── commit-polish/       # before mutate: 提交信息改写
│       ├── pack.yaml
│       ├── handler.py       # mutate(args, pack, ctx)
│       └── rules.md
├── reviews/                 # 审核结果 (运行时)
├── commit_state/            # pre-commit HEAD (运行时)
├── seen.json                # 审核去重 (运行时)
└── review_hook.log          # 审核日志 (运行时)
```

## pack.yaml

```yaml
name: comment-polish      # 单元名, 也是 config.units 的 key
stage: before             # before | after (缺省 after)
order: 20                 # 同阶段内执行顺序
tools: write,edit         # 逗号分隔; 缺省不限
action: mutate            # review | mutate
rules: rules.md           # 规则文件名
timeout: 8                # mutate 包的模型超时秒数
detect:                   # 声明式识别器, require: any|all
  path_glob: ["*.c", "*.h"]
```

after/review 包按现有逻辑聚合规则；before/mutate 包调用包内
`handler.py` 的 `mutate(args, pack, ctx)`，返回要覆盖的工具参数。

## 路由

```
opencode 事件
└── hot-hooks.json (只负责事件→脚本, 不放业务开关)
    ├── before + write|edit|bash → code_review_hook.py (hook=tool.execute.before)
    │   └── packs with stage=before, tool 命中, action=mutate, detect 命中
    └── after  + write|edit|bash → code_review_hook.py (hook=tool.execute.after)
        └── packs with stage=after, detect 命中 + default 兜底
```

`stage` 由请求里的 `hook` 字段决定，不需要命令行参数。

## 开关

业务开关统一在 `config.json`：

```json
"units": {
  "comment-polish": {"enabled": true, "disabled_tools": ["edit"]},
  "commit-polish": {"enabled": true},
  "review-code": {"enabled": false},
  "review-commit": {"enabled": false}
}
```

`hot-hooks.json` 的 6 条注册保持 `enabled: true`，只做路由；要停某个能力，
改 `config.json` 的 `units`，不用动注册表。

## 自检

```bash
cd /home/nzzhao/.agents/hooks/code-review-hook

# 注释改写 (假模型)
printf '%s' '{"hook":"tool.execute.before","tool":"write","input":{"filePath":"/tmp/x.c","content":"int x;\n/* add a thing */\nint y;\n"}}' \
  | COMMENT_POLISH_FAKE=1 python3 code_review_hook.py

# 提交信息改写 (假模型)
printf '%s' '{"hook":"tool.execute.before","tool":"bash","input":{"command":"git commit -m \"added a thing\""}}' \
  | COMMIT_POLISH_FAKE=1 python3 code_review_hook.py

# 注释规则单测
python3 packs/comment-polish/polish.py --selftest
```

## 规则来源

- 注释: `packs/comment-polish/rules.md`（被 `packs/default/rules.md` 引用）
- 提交信息改写: `packs/commit-polish/rules.md`
- 提交信息审核: `packs/commitmsg/rules.md`

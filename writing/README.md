# writing/ —— 技术写作规范与例子库

本目录是工作区中所有技术文档、源码剖析、实验报告与文案表达的统一规范中枢。

---

## 目录组织

```text
writing/
├── STANDARD.md          # 核心母本（正向流水线 + 原地具象化 + R1/R2/R3 + U6~U13 清单）
├── EXAMPLES.tsv         # 持续演进的例子库（机器读写，按规则 ID 索引）
├── scenes/              # 场景特定增量规范
│   ├── tech-study.md    # 源码研读 / 算法剖析
│   └── handoff-doc.md   # 交接文档 / 实验报告
├── tools/
│   ├── ws.py            # 命令行入口（brief / check / review / log / add / examples / stats）
│   └── review.py        # 独立模型审稿：拼提示词、调模型、统计等级
└── README.md            # 本文件
```

---

## 核心工作流

四步，每步都是一条 `ws` 命令（`ws` 是 `~/.local/bin/ws`，指向 `tools/ws.py`）。每次调用都会往 `~/.cache/writing/ws.log` 追加一行记录，用 `ws log` 查看。

### 1. 动笔前：`ws brief <scene>`
输出完整规则，三部分：`STANDARD.md` 全文、`scenes/<scene>.md`、例子库里该场景的正反例。
场景名：`tech-study`、`handoff-doc`、`report-ppt`、`technical-review`、`code-comment`、`kernel-email`。

### 2. 写完后：`ws check <file.md>`
机械检查，只认固定句式，通过不等于符合规范：
- 倒装补丁（“为什么……呢？因为……”“。这是因为”“。之所以……是因为”），报 BLOCKER；
- 疑似后置理由（“，是为了”“原因是”“这样写避免”“有 N 个收益”），报 MINOR；
- 否定式对照（“不是……而是”“而不是”“而非”“并非”“不在……而在”），报 MINOR，由作者确认是不是对照修辞（U11）；
- 配图在正文里没有被指认，报 MAJOR；
- 单行超过 350 字符，报 MINOR。

### 3. 交付前：`ws review <scene> <file.md>`
独立模型按三层规范审稿：通用规范（`STANDARD.md` 全文）、场景规范、例子库。输出一张表：等级、层、位置、原句、违反的规则、建议改法。
- 退出码：有 blocker 为 2，有 major 为 1，其余为 0，调用失败为 3。
- 处理方式：blocker 和 major 逐条核对原句，成立的改掉；最多复审两轮；minor 自行取舍。审稿模型会误报，例如把“约束在前、所以……”的正向写法也标成后置理由，所以每一条都要回到原文核对。
- 模型默认 `gemini-3.8-flash`（沿用原 report-gate）。环境变量：`WRITING_REVIEW_MODEL`、`WRITING_REVIEW_URL`、`WRITING_REVIEW_API_KEY`（默认读 opencode 的 `auth.json`）、`WRITING_REVIEW_THINKING`（思考 token 预算，默认 0）。
- 审稿提示词里有一段“审阅补充提示”（后置补丁的变体、规范外泄、图文脱节、概念悬空），在 `tools/review.py` 的 `HINTS` 常量里，还没有写进 `STANDARD.md`。

### 4. 长效演进：`ws add`
凡是用户指出的任何文案或推导问题，必须提取出要素追加进库：
```bash
python3 ~/.agents/writing/tools/ws.py add \
  --rule <U2|R1|R2|R3|U6|U11> \
  --scene <tech-study|handoff-doc> \
  --before "<AI 糟糕写法>" \
  --why "<坏在哪里>" \
  --after "<人类工程师改写>" \
  --pattern "<提炼句式模板>" \
  --source "<文件来源>"
```

当某类反例累计出现 $\ge 3$ 次时，必须升级写入 `STANDARD.md` 或对应 `scenes/` 文件中。

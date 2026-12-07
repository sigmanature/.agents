# writing/ —— 技术写作规范与例子库

本目录是工作区中所有技术文档、源码剖析、实验报告与文案表达的统一规范中枢。

---

## 目录组织

```text
writing/
├── STANDARD.md          # 核心母本（正向流水线 + 原地具象化 + R1/R2/R3 + U6~U13 清单）
├── EXAMPLES.tsv         # 持续演进的例子库（机器读写，按规则 ID 索引）
├── eval/                # 带标签评测集（ws eval 用）
│   └── tech-study.tsv
├── scenes/              # 场景特定增量规范
│   ├── tech-study.md    # 源码研读 / 算法剖析
│   └── handoff-doc.md   # 交接文档 / 实验报告
├── tools/
│   ├── ws.py            # 命令行入口（brief / check / review / eval / log / add / examples / stats）
│   └── review.py        # 独立模型审稿：拼提示词、初审、复核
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
独立模型按三层规范审稿：通用规范（`STANDARD.md` 全文）、场景规范、例子库。分两步：
1. 初审：输出一张表，列为等级、层、位置、原句、违反的规则、建议改法。
2. 复核：同一模型逐条回头核对初审意见，对“理由后置”的条目先做顺序核对（被解释的事实在前还是理由在前），不成立的剔除，并列出剔除理由。复核失败时保留全部初审意见。`--no-verify` 可以跳过复核。

- 退出码：复核后有 blocker 为 2，有 major 为 1，其余为 0，调用失败为 3。
- 处理方式：blocker 和 major 逐条核对原句，成立的改掉；最多复审两轮；minor 自行取舍。复核后仍可能有误报，每条仍要回到原文核对。
- 模型默认 `gemini-3.8-flash`（沿用原 report-gate）。环境变量：`WRITING_REVIEW_MODEL`、`WRITING_REVIEW_URL`、`WRITING_REVIEW_API_KEY`（默认读 opencode 的 `auth.json`）、`WRITING_REVIEW_THINKING`（初审思考预算，默认 0）、`WRITING_VERIFY_THINKING`（复核思考预算，默认 1024）。
- 审稿提示词里有一段“审阅补充提示”（后置补丁的变体、规范外泄、图文脱节、概念悬空），在 `tools/review.py` 的 `HINTS` 常量里，还没有写进 `STANDARD.md`。

### 3b. 度量：`ws eval <scene>` 与 `ws log`
- `ws eval tech-study`：在 `eval/tech-study.tsv` 的带标签评测集上跑一遍审稿，分别给出初审和复核后的召回率（有问题的句子被标出的比例）、误报率（没问题的句子被误标的比例）、精确率，并列出漏标和误标的编号。
- 评测集的标签来自人工判断：`bad` 是确认有问题的句子（改写前的原句），`ok` 是确认没问题的句子（改写后的正向写法和陈述事实的否定句）。新发现的问题句子应追加进去，用户判定为误报的也应追加为 `ok`。
- 评测集是一段一段孤立的短句，对应的是“句子本身能不能判对”。整章长文里的误报率要另看：`ws log` 里每次 `review` 都记录了初审条数（`raw_total`）和复核剔除条数（`dropped`）。
- 评测集只有几十条，数字会随模型随机性波动；调提示词时不要用评测集里的句子做针对性修改，否则召回率会虚高。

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

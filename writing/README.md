# writing/ —— 技术写作规范与例子库

本目录是工作区中所有技术文档、源码剖析、实验报告与文案表达的统一规范中枢。

---

## 目录组织

```text
writing/
├── STANDARD.md          # 核心母本（正向流水线 + 原地具象化 + R1/R2/R3 + U6~U10 清单）
├── EXAMPLES.tsv         # 持续演进的例子库（机器读写，按规则 ID 索引）
├── scenes/              # 场景特定增量规范
│   ├── tech-study.md    # 源码研读 / 算法剖析
│   └── handoff-doc.md   # 交接文档 / 实验报告
├── tools/
│   └── ws.py            # 工具脚本（brief / check / add / examples / stats）
└── README.md            # 本文件
```

---

## 核心工作流

### 1. 动笔前：获取写作上下文
Agent 在撰写成段正文、文档或报告前，必须调用：
```bash
python3 ~/.agents/writing/tools/ws.py brief <scene>
```
输出内容包含：
- `STANDARD.md` 的核心叙事引擎与句法模板；
- 当前场景特定的 5 条增量规则；
- 例子库中与当前场景规则绑定的最典型 `❌ 反例 ➔ ✅ 正例` 对照。

### 2. 交付前：机械自检
完成草稿后，执行：
```bash
python3 ~/.agents/writing/tools/ws.py check <draft_file.md>
```
检查项包括：
- 倒装打补丁检测（“为什么呢”、“这是因为”）；
- 未解释缩写（首次出现的大写缩写无括号解释）；
- 图文两张皮（正文未引用图中标记的图元）；
- 缺少单位/口径的裸数字。

### 3. 长效演进：追加新例子
凡是用户指出的任何文案或推导问题，必须提取出要素追加进库：
```bash
python3 ~/.agents/writing/tools/ws.py add \
  --rule <U2|R1|R2|R3|U6> \
  --scene <tech-study|handoff-doc> \
  --before "<AI 糟糕写法>" \
  --why "<坏在哪里>" \
  --after "<人类工程师改写>" \
  --pattern "<提炼句式模板>" \
  --source "<文件来源>"
```

当某类反例累计出现 $\ge 3$ 次时，必须升级写入 `STANDARD.md` 或对应 `scenes/` 文件中。

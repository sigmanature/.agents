# Importing reviews

`rt` 的 item 是来源无关的；导入只是把不同渠道的原文整理成 item 的一种方式。
无论哪种来源，导入后都遵守同一条规则：`original` 逐字、`understanding` 必须是我们自己的代码解释。

## 1. 通用导入（任何来源）

适合：GitHub/GitLab/Gerrit PR 评论、人工邮件、会议记录、内部评审文档、AI 自审。

把意见整理成 YAML/JSON 列表：

```yaml
- id: H-1
  kind: original
  source: github
  reviewer: alice
  uri: https://github.com/owner/repo/pull/123#discussion_r456
  patch: "1/4"
  title: "zram_write_page() 的 folio_size 判断和 I/O 长度不一致"
  status: pending
  direction: zram-routing
  original: |
    The write path uses folio_size() but the bio may only cover one page...
```

```bash
rt import comments.yaml
# 或
rt import - <<'EOF'
- id: M-1
  source: meeting
  reviewer: "mm sync"
  title: "..."
  direction: zram-lock-race
  original: |
    2026-11-25 评审会：...
EOF
```

缺省值：

- `kind=original`
- `source=other`
- `status=pending`
- `direction=unassigned`
- `title` 不填时自动取 `original` 的第一句

已存在的 ID 默认跳过；`--force` 覆盖（会丢掉后续手工内容，慎用）。

## 2. Sashiko 邮件适配器

Sashiko 的 Review 邮件有两个容易踩的点：

1. 邮件是 **public-inbox mbox**，lore.kernel.org 前面有 Anubis；用 `curl`（不是浏览器 UA）直接取。
2. 邮件正文里的 **TOC 顺序** 和 **comment block 顺序** 不一样：
   - TOC 是 issue 列表（按主题排列）；
   - `[Severity: ...]` block 是跟着 diff hunk 走的（按代码位置排列）。
   所以导入 map 必须按 **block 顺序** 给 ID，而不是按 TOC 顺序。

### 2.1 抓线程

```bash
mkdir -p /tmp/opencode/review
curl -sL "https://lore.kernel.org/all/<cover-message-id>/t.mbox.gz" \
  | gunzip > /tmp/opencode/review/series.mbox
```

如果 curl 被挡，用 `lore-kernel-retrieval` skill 的方式（curl/wget 默认 UA 在 Anubis 白名单里）。

### 2.2 看 block 顺序，写 map

先打印每个 patch 的 comment block 首行，确认顺序：

```bash
python3 - <<'EOF'
import mailbox, re
for msg in mailbox.mbox('/tmp/opencode/review/series.mbox'):
    if 'sashiko' not in (msg.get('From') or '').lower():
        continue
    body = msg.get_payload(decode=True).decode('utf-8', 'replace')
    patch = re.search(r'\[(?:RFC )?PATCH[^\]]*?(\d+)/\d+\]', msg.get('Subject', ''))
    print('=' * 20, patch.group(1) if patch else '?')
    blocks = re.split(r'(?m)^\[Severity: (Critical|High|Medium|Low)\]\n', body)
    for i in range(1, len(blocks), 2):
        first = [l for l in blocks[i + 1].splitlines() if l.strip()][:1]
        print(f'{(i + 1) // 2:2d} [{blocks[i]}] {first[0] if first else ""}')
EOF
```

然后写 `raw/import-map.yaml`：

```yaml
patches:
  "2/4":
    blocks: [P2-1, P2-2, ..., P2-13]
    toc_only:
      10:
        id: P2-14
        kind: duplicate
        duplicate_of: [P1-4, P1-6]
        direction: zsmalloc-generic
        understanding: "..."
directions:
  P2-1: zram-lock-race
  P2-6: zram-routing
```

`blocks` 的数量必须和该 patch 的 comment block 数量一致；数量不一致时 `rt` 会直接报错，不会猜。

### 2.3 导入

```bash
rt -d <set> import-sashiko /tmp/opencode/review/series.mbox \
  --map <set>/raw/import-map.yaml
```

导入会做：

- 每个 Sashiko 邮件存到 `raw/sashiko_p<N>.eml`（原始邮件）和 `raw/sashiko_p<N>.txt`（解码后的正文）；
- 每条 block 生成一个 item：`original` 是逐字 block（含 `[Severity: ...]` 行），
  `source=sashiko`、`reviewer=Sashiko AI`、`uri=<lore 邮件链接>`、`status=pending`、`understanding` 为空；
- `meta.sashiko["<n>/4"].toc` 保存 TOC 原文；
- `toc_only` 生成重复项或 TOC-only 条目。

### 2.4 重复项

Sashiko 有时在后续 patch 的 TOC 里重复列出前面 patch 的问题，但**没有单独的 comment block**。
处理方式：

- 在 `toc_only` 里用一个独立 ID（如 `P2-14`）记录；
- `kind: duplicate`；
- `duplicate_of: [P1-4, P1-6]`；
- `original` 放 TOC 标题 + 一句说明“无独立 block”；
- `stats` 默认不计入 actionable。

不要直接丢掉：否则“评审提过、但我们没跟”无法回答。

## 3. 升级旧表（`import-legacy-table`）

如果已有一张 Markdown 状态表（列：`ID | Patch | 问题 | 状态 | 结论 | 下一步`）：

```bash
rt -d <set> import-legacy-table OLD_STATUS.md
```

行为：

- 按 `ID` 找 item；
- `understanding` ← 旧“结论/口径”列（这是 AI 当时的分析，先放理解位，后续可细化）；
- `conclusion` ← 旧结论的第一句（用于 `已审阅未落方案` / `已定方案` 的校验）；
- `plan` ← 旧“下一步”列（仅 `已定方案` 且 `plan` 为空时）；
- 其余旧“下一步”追加到 `notes`；
- 状态按内置映射归一化到四态（未知状态会提示并默认 `pending`）；
- 旧状态写进 `notes`（`迁移自旧表（原状态：...）`）。

常用映射：

```text
待核对                              -> pending
已核对、待拍板                      -> 待决
已核对（方案未定，归 D1）           -> 待决
已核对（结论已定）                  -> 已审阅未落方案
已核对（真阳，必修/Critical）       -> 已审阅未落方案
已核对（方案已定，待实施）          -> 已定方案
已定案（待实施）/ 已定案：必修      -> 已定方案
方向已定（待实施）                  -> 已审阅未落方案
```

映射不是永久的：迁移后在 `rt set` 里按实际结论调整。

## 4. 导入后必做

```bash
rt validate               # 看有没有缺 original/source/understanding/conclusion/plan
rt pending                # 看还剩哪些没审
rt stats                  # 看四态分布
```

然后按 `SKILL.md` 的流程逐条补 `understanding`；不要停留在“只有一句初判”的状态。

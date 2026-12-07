# Schema reference

`rt` 的存储是“一个 set 目录 + 一条意见一个 YAML + 两个生成视图”。
本文件是字段和校验的完整定义；`SKILL.md` 只讲工作流。

## 1. 目录

```text
<set>/
├── meta.yaml
├── items/<ID>.yaml
├── raw/
├── TRACKER.md          # generated
└── BY_DIRECTION.md     # generated
```

- `<set>` 通常放在 `<项目>/.review/<名字>`，例如
  `/home/nzzhao/learn_os/.worklog/mmnew74_zram_arm64def/.review/rfc-v4`。
- `rt` 从当前目录向上搜 `.review/*/meta.yaml`；多个 set 用 `--set <名字>` 或 `-d <set目录>`。

## 2. `meta.yaml`

```yaml
series: "RFC v4: mTHP-friendly compression in zsmalloc and zram"
url: "https://lore.kernel.org/all/20261115024455.1465726-1-zhaonanzhe@xiaomi.com/"
reviewer: "Sashiko AI"

statuses: [pending, 待决, 已审阅未落方案, 已定方案]
kinds: [original, derived, new, duplicate]

directions:
  unassigned: 未归类
  compression-unit: 压缩单元 / order 边界
  zram-routing: bio/slot 路由与 partial IO
  # ...

patches:
  "1/4": "mm: zsmalloc: support objects compressed based on multiple pages"
  "2/4": "zram: support compression at the granularity of multi-pages"
  # ...
```

| 字段 | 作用 |
|---|---|
| `series` | 报告/系列的显示名，渲染标题用 |
| `url` | 原始 review 线程，审计用 |
| `reviewer` | 默认评审人/工具（可被 item 覆盖） |
| `statuses` | 允许的状态（默认四态，不建议改） |
| `kinds` | 允许的条目类型 |
| `directions` | 方向词表；**顺序就是渲染顺序** |
| `patches` | patch 序数 → patch 标题；可选，文档 review 可以不配 |

## 3. `items/<ID>.yaml`

### 3.1 必填

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 唯一；`P<patch>-<n>`，衍生 `P2-6-1`，新问题 `H-1`/`N-1` |
| `kind` | enum | `original` / `derived` / `new` / `duplicate` |
| `source` | string | 渠道：`sashiko` / `human` / `ai` / `github` / `gitlab` / `gerrit` / `lore` / `email` / `syzbot` / `meeting` / `doc` / `other` |
| `status` | enum | 四态之一 |
| `direction` | string | 必须是 `meta.directions` 的 key |
| `original` | string | 原文/原始发现，逐字；非空 |

### 3.2 按状态必填

| 字段 | 条件 |
|---|---|
| `understanding` | `status != pending` |
| `conclusion` | `status in {已审阅未落方案, 已定方案}` |
| `plan` | `status == 已定方案` |

### 3.3 可选 / 条件

| 字段 | 说明 |
|---|---|
| `reviewer` | 谁说的：`Sashiko AI`、`Barry Song`、GitHub 用户名 |
| `patch` | 如 `2/4`；文档 review 可空 |
| `title` | 一句话问题；不填自动取 `original` 首句 |
| `parent` | `kind=derived` 必填，指向存在的 item |
| `duplicate_of` | `kind=duplicate` 必填，列表，指向存在的 item |
| `notes` | 额外证据、待决问题、历史决定 |
| `uri` | 原始评论链接 |

### 3.4 不要有的字段

这些字段在旧设计里出现过，现已删除：

- `severity`：策略是全部要修，严重度不影响做不做；Sashiko 的 `[Severity: ...]` 逐字留在 `original` 里。
- `reviewer` 之外的身份字段（`thread`、`reviewed_at`）：渠道由 `source` 表达，链接由 `uri` 表达。
- `next_action`：并进 `plan`（已定方案）或 `notes`（还没定方案）。
- `created` / `updated`：文件 mtime 和 git 记录足够；渲染头有生成日期。
- `legacy_status` / `legacy_question`：旧表迁移的临时字段，迁移后不再保留。

### 3.5 示例

```yaml
id: P2-6
kind: original
source: sashiko
reviewer: Sashiko AI
patch: 2/4
uri: https://lore.kernel.org/all/sashiko-outbox-216089@kernel.org/
title: Can routing the entire bio through the multi-page or single-page path
  based only on the first sector crash or corrupt data?
status: 已审阅未落方案
direction: zram-routing
original: |-
  [Severity: Critical]
  Can routing the entire bio through the multi-page or single-page path
  based only on the first sector crash or corrupt data?

  want_multi_pages_comp() and test_multi_pages_comp() inspect only the bio's
  initial sector and bio->bi_io_vec->bv_len before iterating the bio. ...
understanding: |-
  Sashiko 说的是 bio-wide routing：读路径 test_multi_pages_comp() 只看第一个
  sector 所在的组（zram_drv.c:2860-2865），写路径 want_multi_pages_comp()
  还看 bio->bi_io_vec->bv_len（zram_drv.c:2843-2858）。整条 bio 二选一。
conclusion: 真阳（order≥3）；order≤2 天然安全。
plan: |-
  1) 读/写循环里按 16K 组重新 __test_multi_pages_comp()，或在
     zram_submit_bio() 入口按组边界切 bio；
  2) bio->bi_io_vec->bv_len 改为 bio_iter_len(bio, bio->bi_iter)；
  3) lockdep/KASAN + order2/order3 swapin/swapout 验证。
```

## 4. 状态机

```text
pending ──► 待决 ──► 已审阅未落方案 ──► 已定方案
   │           │              │
   └───────────┴──────────────┘
        （允许直接跳到任意后继状态，
          但目标状态要求的字段必须已填）
```

| 状态 | 允许的字段状态 | 典型动作 |
|---|---|---|
| `pending` | `understanding` 可为空或只有初判 | 读原文、定位代码 |
| `待决` | `understanding` 非空；`conclusion`/`notes` 写明要谁决定什么 | 找人拍板 |
| `已审阅未落方案` | `understanding` + `conclusion` 非空 | 写 `plan` |
| `已定方案` | `understanding` + `conclusion` + `plan` 非空 | 实施、验证 |

`rt set --status ...` 会在写盘前调用同一套校验；不满足时拒绝写入（`--force` 可绕过，仅用于迁移/纠错）。

## 5. 校验规则（`rt validate`）

错误（拒绝写入 / 退出码 1）：

1. `id` 唯一、非空；
2. `title` 非空（`rt add`/`rt import` 会自动从 `original` 提取）；
3. `status` ∈ 四态；
4. `kind` ∈ 四类；
5. `direction` 非空且在 `meta.directions`；
6. `original` 非空；
7. `source` 非空；
8. `original`/`duplicate` 的 `patch` 缺失只警告；
9. `derived` 必须有存在的 `parent`；
10. `duplicate` 必须有存在的 `duplicate_of`；
11. `status != pending` 必须有 `understanding`；
12. `status in {已审阅未落方案, 已定方案}` 必须有 `conclusion`；
13. `status == 已定方案` 必须有 `plan`。

警告（不阻止写入）：

- `understanding` 没有匹配 `file:line` 的引用；
- `patch` 不在 `meta.patches` 里；
- `original` 没有 `reviewer`；
- `source` 不在推荐列表里（允许自定义）。

## 6. ID 约定

| 类型 | 格式 | 例 |
|---|---|---|
| Sashiko 原意见 | `P<patch>-<n>` | `P2-6` |
| 由原意见衍生 | `<parent>-<n>` | `P2-6-1` |
| 人和 AI 新发现 | `H-<n>` / `N-<n>` / 自定义 | `H-1` |
| 重复项 | `P<patch>-<n>`（不占用真实序号） | `P2-14` |

ID 一旦被对话/文档引用就不要改；需要重命名时改 `title`，不要改 ID。

## 7. 渲染

`rt render` 生成：

- `TRACKER.md`
  - 进度表：四态计数（重复项不计入 actionable）；
  - 索引表：ID / patch / 来源 / 标题 / 状态 / 方向 / 类型 / 父项；
  - 按方向聚类：每个方向的 ID 列表；
  - 明细：每条 item 的原文、AI 理解、结论、方案、备注。
- `BY_DIRECTION.md`
  - 按方向分组的精简表，适合会上扫读。

生成物头部有 `<!-- generated by rt; do not edit -->`；手改会被下一次渲染覆盖。

## 8. 导入 map（`import-sashiko --map`）

```yaml
patches:
  "2/4":
    blocks: [P2-1, P2-2, ..., P2-13]   # 按 comment block 在邮件里的出现顺序
    toc_only:
      10:
        id: P2-14
        kind: duplicate
        duplicate_of: [P1-4, P1-6]
        direction: zsmalloc-generic
        understanding: "..."
        notes: "TOC 里重复列出，无独立 comment block"

directions:
  P2-1: zram-lock-race
  P2-6: zram-routing
```

- `blocks`：**comment block 顺序**，不是 TOC 顺序。
- `toc_only`：Sashiko 在 TOC 里列了、但没有单独 comment block 的条目（通常是重复项）。
- `directions`：导入时给每条 item 的初始方向；后续可用 `rt set` 改。

## 9. 通用导入（`rt import`）

输入是 YAML/JSON 列表（或 `{items: [...]}`）：

```yaml
- id: H-1
  kind: original
  source: github
  reviewer: alice
  uri: https://github.com/owner/repo/pull/123#discussion_r456
  patch: "1/4"
  title: "..."
  status: pending
  direction: zram-routing
  original: |
    ...
```

缺省值：`kind=original`、`source=other`、`status=pending`、`direction=unassigned`；
`title` 不填自动取 `original` 首句；已存在的 ID 默认跳过，`--force` 覆盖。

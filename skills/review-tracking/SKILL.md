---
name: review-tracking
description: >
  把任何来源的代码评审意见（Sashiko、lore/邮件、GitHub/GitLab/Gerrit、人工 review、
  会议记录、AI 自审）当成一等公民跟踪：每条意见保留原文，写清 AI/人对它的具体理解
  （带 file:line），用四态状态机（pending / 待决 / 已审阅未落方案 / 已定方案）管理，
  关联到具体 patch，按方向聚类，并允许追加从原意见衍生出的更深问题或新发现的问题。
  提供 `rt` 命令行做形式化更新和常用查询（还剩多少 pending、哪些待拍板、按方向看、
  某条原文是什么）。
  触发词：review 跟踪、评审意见、Sashiko、review comments、剩余 pending、待拍板、
  按方向聚类、review 状态表、patch review、RFC review、PR review。
---

# Review Tracking

这个 skill 只管一件事：**每条评审意见都是一个可查询、可更新、有原文、有理解、有状态、有归属的条目**。
它不负责修代码，也不替人做范围决策；它负责让“还剩哪些、卡在谁、原文是什么、我们怎么理解”永远有唯一答案。

来源是通用的：Sashiko、邮件列表、GitHub/GitLab/Gerrit、人工评审、会议记录、AI 自审，都走同一套 item。

## 1. 你会怎么用它（先看体验）

| 你想知道 | 命令 |
|---|---|
| 还剩多少条 pending？ | `rt pending --count` |
| 哪些在等人拍板？ | `rt ls --status 待决` |
| P2-6 的原文是什么？ | `rt show P2-6 --raw` |
| zram-routing 方向还有哪些没处理？ | `rt ls --direction zram-routing --status pending 待决` |
| 某个 patch 的意见全貌？ | `rt ls --patch 2/4` |
| 只看人工评审的意见？ | `rt ls --source human` |
| 全局分布？ | `rt stats` |
| 机器可读结果？ | 任意查询加 `--json` |

人看的全表在 `<set>/TRACKER.md`：顶部是索引表，下面是每条意见的**原文 + AI 理解 + 结论 + 方案**。
按方向看的精简表在 `<set>/BY_DIRECTION.md`。

## 2. 文件布局

```text
<项目>/.review/<set>/
├── meta.yaml              # 系列名、URL、patch 列表、方向词表
├── items/<ID>.yaml        # 唯一真源：一条意见一个文件
├── raw/                   # 原始邮件/导入映射，只追加不修改
├── TRACKER.md             # 生成物：索引 + 全部明细
└── BY_DIRECTION.md        # 生成物：按方向聚类
```

- **`items/*.yaml` 是唯一真源**。可以手改，也可以走 `rt set` / `rt add`。
- **`TRACKER.md` / `BY_DIRECTION.md` 是生成物**，不要手改；改完 item 后跑 `rt render`（`rt set`/`rt add` 会自动重渲染）。
- `rt` 不带 `-d` 时会从当前目录向上找 `.review/*/meta.yaml`；有多个 set 时用 `--set <名字>` 或 `-d <set目录>`。

## 3. 四个状态（唯一的推进规则）

| 状态 | 含义 | 进入/停留条件 | 离开前必须补 |
|---|---|---|---|
| `pending` | 原意见已入库，但还没形成自己的理解 | `original` 已存；`understanding` 可以为空或只有初判 | 具体理解（触发条件、函数、file:line） |
| `待决` | 已看懂，卡在人拍板（范围、取舍、是否接受） | `understanding` 必须写清；`conclusion`/`notes` 写明待决问题 | 人的决定 |
| `已审阅未落方案` | 结论已定（真阳 / 假阳 / 降级 / 重复），但还没有可执行修法 | `understanding` + `conclusion` 必须写清 | 改动点 + 验证方式的 `plan` |
| `已定方案` | 修法、改动点、验证方式都已写清，等实施 | `understanding` + `conclusion` + `plan` 必须写清 | 实施与验证 |

**状态不是感觉，是“所需字段已填满”的声明。** `rt set` 会在写盘前跑校验，缺字段直接拒绝（除非 `--force`）。

## 4. 字段定义

`source` 和 `reviewer` 是拆开的：

- `source` = **渠道/类型**：这条意见从哪来（Sashiko、人工、GitHub、会议……）；
- `reviewer` = **具体是谁**：人或工具的名字（可选）；
- `uri` = 原文链接（可选）。

| 字段 | 必填？ | 含义 / 何时用 |
|---|---|---|
| `id` | 必填 | 稳定 ID，如 `P2-6`；衍生项 `P2-6-1`；新问题可用 `H-1`/`N-1` |
| `kind` | 必填 | `original` / `derived` / `new` / `duplicate` |
| `source` | 必填 | 渠道：`sashiko`、`human`、`ai`、`github`、`gitlab`、`gerrit`、`lore`、`email`、`syzbot`、`meeting`、`doc`、`other` |
| `reviewer` | 可选 | 谁说的：`Sashiko AI`、`Barry Song`、GitHub 用户名等 |
| `patch` | 可选 | 如 `2/4`；文档评审/会议 review 可以留空 |
| `title` | 可选 | 一句话问题；不填就自动取 `original` 的首句 |
| `status` | 必填 | 四态之一 |
| `direction` | 必填 | 方向聚类 key，必须在 `meta.yaml` 词表里 |
| `original` | 必填 | **原文，逐字**；`derived`/`new` 项放原始发现文本 |
| `understanding` | 非 pending 必填 | **我们自己的理解**：触发条件、涉及函数、file:line、成立/不成立的分支 |
| `conclusion` | `已审阅未落方案` / `已定方案` 必填 | 结论：真阳 / 假阳 / 降级 / 重复 + 范围 |
| `plan` | `已定方案` 必填 | 可执行修法：改哪个函数、怎么改、怎么验证 |
| `parent` | `derived` 必填 | 父项 ID |
| `duplicate_of` | `duplicate` 必填 | 真实跟踪的条目 ID 列表 |
| `notes` | 可选 | 额外证据、待决问题、历史决定 |
| `uri` | 可选 | 原始评论链接（lore 邮件、GitHub comment、文档 URL） |

### 没有 `severity`

这个 tracker 不存严重度。理由是：策略是“全部都要修”，严重度只影响排序，不影响做不做；排序真正该看的是依赖关系（哪个方向先定、哪个问题先落）。Sashiko 邮件里的 `[Severity: ...]` 仍然逐字保留在 `original` 里，信息没丢，只是不单独占字段、不进索引表、不参与排序。

### `original` 和 `understanding` 的区别（最重要）

- `original`：评审人**写了什么**。不改标点、不改措辞、不删段落；多段原文直接放 YAML 的 `|` 块。
- `understanding`：**我们读出了什么**。必须回答“在什么条件下、走哪条代码路径、为什么成立/不成立”，至少带一个 `file:line`。
  如果还只是“初判：真阳”，状态就留在 `pending`，不要往上写。

## 5. 追加两类新问题

### 5.1 从原意见继续解读出的更深问题（derived）

```bash
rt add --kind derived --parent P2-6 --source ai \
  --title "order3 混合组时第二组被按 16K 解压" \
  --direction zram-routing \
  --original-file - --understanding-file - <<'EOF'
...原始发现/推导记录...
EOF
```

- 自动继承父项的 `patch`；ID 默认 `P2-6-1`、`P2-6-2`。
- `original` 放**原始发现文本**（谁在什么分析里写下的），`understanding` 放落地后的代码解释。
- 父项和子项都要保留：父项是“评审原话”，子项是“我们由此确认的更具体缺陷”。

### 5.2 人和 AI 直接发现的新问题（new）

```bash
rt add --kind new --id H-1 --source human --reviewer "Barry Song" --patch 2/4 \
  --title "..." --direction zram-lock-race \
  --original-file - --understanding-file -
```

- `new` 不要求有父项；`patch` 可以留空（表示不属于某个 patch 的 review）。
- 在 `notes` 里写清“在哪次 review / 哪段代码 / 哪个实验发现的”，否则以后无法追溯。

### 5.3 重复项（duplicate）

```bash
rt add --kind duplicate --id P2-14 --duplicate-of P1-4 P1-6 \
  --source sashiko --reviewer "Sashiko AI" \
  --title "Sashiko 在 2/4 重复列出 1/4 的 zsmalloc 问题" ...
```

- 重复项保留原文，但不算进 `stats` 的 actionable 计数。
- 不要因为重复就删掉；否则“评审提过但被我们忽略”会无法回答。

## 6. 按方向聚类

`direction` 是**工作流方向**，不是严重级别，也不是 patch：

- 默认词表在 `meta.yaml` 的 `directions:` 下（如 `compression-unit`、`zram-routing`、`zram-lock-race`、`swap-gfp`）。
- 新方向先改 `meta.yaml`，再用；不要临时造字符串，否则聚类会碎。
- 查询：`rt ls --direction zram-routing`；统计：`rt stats`；人看：`BY_DIRECTION.md`。

## 7. 常用命令

```bash
# 查询
rt pending                    # pending，按 patch/ID 排序
rt pending --count            # 只要数字
rt todo                       # pending + 待决
rt ls --status 待决
rt ls --patch 2/4 --status pending 待决
rt ls --direction zram-routing
rt ls --source human --reviewer "Barry"
rt ls --kind derived --parent P2-6
rt ls --match "bio-wide" --json
rt stats
rt stats --json

# 单条
rt show P2-6
rt show P2-6 --raw            # 只要原文
rt show P2-6 --json

# 更新（会自动重渲染并校验）
rt set P2-6 --status 待决
rt set P2-6 --status 已定方案 --plan-file plan.md
rt set P2-6 --conclusion "真阳；order≤2 天然安全。" --plan "按组路由，或入口切 bio。"
rt set P2-6 --understanding-file understanding.md
rt set P2-6 --direction zram-routing
rt set P2-6 --append-note "2026-11-25：确认 order≤2 安全"

# 新增
rt add --kind derived --parent P2-6 --title "..." \
  --direction zram-routing --original-file - --understanding-file -
rt add --kind new --id H-1 --source human --reviewer "Barry" \
  --title "..." --direction zram-lock-race --original-file - --understanding-file -

# 校验 / 渲染
rt validate
rt render
```

`rt set` 的文本参数支持 `-`（从 stdin 读），也可以传文件路径。传文件更适合长段落和中文。

## 8. 新建一套 review set / 导入

```bash
rt init <项目>/.review/<set> \
  --series "RFC v4: ..." \
  --url "https://lore.kernel.org/all/<message-id>/"
```

### 8.1 通用导入（任何来源）

把评审意见整理成一个 YAML/JSON 列表，然后一次导入：

```bash
rt import - <<'EOF'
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
EOF
```

字段缺省：`kind=original`、`source=other`、`status=pending`、`direction=unassigned`；`title` 不填自动取 `original` 首句。

### 8.2 Sashiko 邮件

```bash
curl -sL "https://lore.kernel.org/all/<message-id>/t.mbox.gz" | gunzip > /tmp/opencode/rfc.mbox
rt import-sashiko /tmp/opencode/rfc.mbox --map <set>/raw/import-map.yaml
```

Sashiko 的导入细节（TOC 顺序 ≠ comment block 顺序、重复项、`--force` 语义）见 `references/IMPORT.md`。

### 8.3 升级旧 Markdown 状态表

```bash
rt import-legacy-table OLD_STATUS.md
```

按 ID 合并旧状态/旧结论/旧下一步；旧状态归一化到四态。细节见 `references/IMPORT.md`。

## 9. 写作/更新硬规则

1. **`original` 逐字**：不改、不删、不“优化”评审人的英文/中文；多段原文用 YAML `|` 块。
2. **`understanding` 必须是我们的解释**：不能复制原文；至少一个 `file:line`；说不清就留在 `pending`。
3. **状态推进 = 字段补齐**：`待决`/`已审阅未落方案` 没有 `understanding` 不允许；`已审阅未落方案`/`已定方案` 没有 `conclusion` 不允许；`已定方案` 没有 `plan` 不允许。
4. **一条 item 只对应一条评审意见**：一条意见里有两个独立失败模式时，保留一条主 item，用 `derived` 拆子项。
5. **不要用“可能/大概/看起来”收尾**：要么写出缺失的因果边，要么保持 `pending`（和 `bug-possibility-matrix` 同一标准）。
6. **方向词表归 `meta.yaml` 管**：新增方向先改词表，再改 item。
7. **生成物只读**：`TRACKER.md` / `BY_DIRECTION.md` 由工具生成；手改会在下一次 `rt render` 时丢失。
8. **批量改动后跑 `rt validate`**：校验 original/source/status/kind/direction/parent/duplicate_of/conclusion/plan 的完整性。

## 10. 例子：P2-6 长什么样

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
  ...
understanding: |-
  Sashiko 说的是 bio-wide routing：want_multi_pages_comp()（写）和
  test_multi_pages_comp()（读）在进循环前只看第一个 sector 所在的组和
  bio->bi_io_vec->bv_len，然后整条 bio 二选一。...
  order≤2 一条 bio 最多覆盖一个组，天然安全；order≥3 才可能触发。...
conclusion: 真阳（order≥3），不是 v4 回归；order≤2 天然安全。
plan: 按压缩单元路由，或入口按组边界切 bio；bv_len 换成当前 bvec。
```

完整版本在 `items/P2-6.yaml`，渲染后在 `TRACKER.md` 里可直接读原文和理解。

## 11. 边界

- 这个 skill 不修代码、不替你拍板、不判断优先级；它只保证记录和查询不失真。
- 需要“假设矩阵/真阳判定”时，配合 `bug-possibility-matrix`；需要抓 lore 原文时，配合 `lore-kernel-retrieval`。
- 旧表（`SASHIKO_V4_STATUS.md` 这类）可以保留，但应以 `TRACKER.md` 为唯一可查询视图；旧表只做历史存档。

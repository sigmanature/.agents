---
name: kernel-email-style
description: Linux 内核邮件、RFC/PATCH 补丁集 Cover Letter、review 回复的写作与排版规范。写或修改发往 LKML / linux-mm / linux-block 的邮件时使用：强制分点闭环（问题-调研-结论）、紧凑表格（内嵌 delta、列宽受限、指标必须释义）、平实的地道英文，以及纯 ASCII 纯文本格式（禁 markdown 围栏、禁 ± 等 8-bit 字符）。也用于面向上游发送前的 rebase/bisectability 检查（每个 commit 单独编译）。
---

# Linux 内核邮件写作规范

## 适用与不适用

- 适用：RFC / PATCH 补丁集的 Cover Letter（0/N）、对 LKML 评审意见的技术回复、给 subsystem maintainer 的设计讨论邮件。
- 适用：面向上游发送前的 rebase / 补丁拆分检查（每个 commit 单独编译，保证 bisectability）。
- 不适用：代码注释（见 `comment-style`）、汇报 PPT 文案（见 `zh-slide-wording`）、对外交接文档（见 `handoff-doc-style`）、内部技术评审文档（见 `technical-review`）。

## 核心原则

> **事实驱动、分点闭环、视觉紧凑、纯 ASCII。**

评审者每天读大量邮件。最反感三件事：空转的套话、折行的超宽表格、看不明白的用词。用最少的行数把机理、验证方法和数据讲透。

## 1. 多议题：先总后分，每个问题三段闭环

- 开头先声明总数：`vX left two issues to discuss:`。不要一上来就写 `The first concern, raised by ...`，读者不知道后面还有几个。
- 每个问题按三层展开，且只写这三层：

  1. **问题是什么**：精确到内核机制。
     - ✗ "performance gets worse"
     - ✓ "a 4 KiB swapin decompresses the whole 16 KiB block"
  2. **怎么调研的**：一到两句，写清测试入口。
     - ✓ `we allocate a buffer via mmap(MAP_PRIVATE | MAP_ANONYMOUS), populate it with the captured pages, and invoke madvise(MADV_PAGEOUT) ... then touch every 4 KiB page`
  3. **实测发现了什么**：直接给数据和结论。先承认代价，再给总账。
     - ✓ "unused pages increase by ~1.8 to 2.4 MiB, but total rounding waste falls by 13% to 31% and mem_used_total drops"

- 禁止空转：不要先念一遍标签，再解释一遍标签，也不要预告"接下来要讨论什么"。

## 2. 表格：紧凑、可读、可解释

- **不要照搬实验大表**。多应用、多算法的结果用一段文字概括，正文只放一张聚合后的表。
- **delta 内嵌在括号里**，不单开一列：
  `0.210 (-14.8%)`、`27,530 -> 7,285 (-73.5%)`。
- **控制宽度**：单表不超过 110 列，避免邮件客户端自动折行。
- **每个指标都要解释**，表下加一句：
  `Here, objects is obj_allocated, partial reads is the zram_bio_read_multi_pages_partial counter.`
- 表头带单位，例如 `pageout w/o (s)`、`mem_used_total (MiB)`。

## 3. 语言：平实、地道、不造词

- 用常见动词，不用生僻或生造的：
  - ✗ `replaying the corpus`
  - ✓ `testing the corpus` / `on the corpus`
- 不写没有信息量的抽象名词：
  - ✗ `We measured the cost on four applications`
  - ✓ `To evaluate its real-world impact, we ...`
- 代码前用一句话引入即可，不要贴完代码再写一段重复解释：
  - ✓ `Below is the code to generate this pattern:`
- 一句话只表达一件事；避免 which -> that -> which 的连环从句。

## 4. 纯文本物理格式（硬性）

- 禁止 markdown 代码围栏和行内反引号：` ```c `、`` `nr_pages` `` 在邮件里会原样显示。代码直接贴，或用缩进区分。
- **禁止 8-bit / 非 ASCII 字符**：`±`、`→`、中文标点都会触发 `git send-email` 的编码询问，或在部分客户端显示为乱码。
  - ✗ `24.85 ± 0.56`
  - ✓ `24.85 +/- 0.56`
- 建议改动时用纯文本 mini-diff：
  `--- a/mm/zsmalloc.c` / `+++ b/mm/zsmalloc.c` / `@@ fn() @@` / `+code`
- 发前自检：
  ```bash
  grep -nP '[\x80-\xFF]' *.patch    # 必须无输出
  ```

## 5. 署名与版本变更

- 作者、共同开发者、发送者都要有 `Signed-off-by`；发送者必须在每个 patch 上带自己的 SoB。
- `Co-developed-by` 必须紧跟同一个人的 `Signed-off-by`，交错排列是正确写法。
- `Changes since vX` 用 `* Patch N: ...` 分条，只写本版真实改动，不要把基线已有的历史写进来。

## 6. 发送前自检清单

- [ ] 是否先说明一共有几个问题？
- [ ] 每个问题是否都有"问题 - 方法 - 结论"三层？
- [ ] 是否删掉了重复标签、预告式空转句？
- [ ] 表格是否不超过 110 列、delta 内嵌、指标有释义和单位？
- [ ] 动词是否平实（testing，而不是 replaying）？
- [ ] 是否完全没有 markdown 围栏、反引号、非 ASCII 字符？
- [ ] 每个 patch 的 SoB / Co-developed-by 是否成对且完整？
- [ ] 面向上游时，每个 commit 是否都能单独编译（PASS1..PASSN 全绿）？

## 7. Rebase 与 bisectability（面向上游时强制）

**触发条件**：这个 series 会 `git send-email` / 以 RFC 或 PATCH 发到 lore，而不是只在本地方便开发的分支。

**硬性规则**：每一个 commit 必须能单独编译。即对 N 个 patch 的 series，下面 N 个前缀全部要过：

```text
base + patch1
base + patch1 + patch2
...
base + patch1 + ... + patchN
```

只验证“整个 series 能编过”不够；bisect 会落在中间某个 commit 上。

**做法**：

1. 记录 base commit（`git rev-parse`）。
2. 从 base 建临时分支，按顺序 `git am` / `git apply` 每个 patch。
3. 每加一个 patch，编译受影响的对象（至少 `make mm/zsmalloc.o` 这类；能全量更好），记录 `PASS1..PASSN`。
4. 任一前缀失败，修**引入问题的那一个 patch**，不要把修复挪到后面的 patch。
5. `git format-patch` 重新生成后，再跑一遍前缀编译；不要用旧 patch 的编译结果。

**冲突解决规则**：

- rebase 时遇到的 API / 结构体 / 函数签名变化，适配必须放在**最早触及该行的 patch**里。
- 如果后面的 patch 里出现一个 hunk，只是把前面 patch 的冲突解决改回去/修回来，把它折回前面的 patch。
- 典型反例：`obj_allocated()` 从 3 参 bool 版本变成 2 参返回 handle；patch1 保留了 3 参调用，patch2 又改回 2 参。整个 series 能编过，但 patch1 单独编译失败，bisect 断在 patch1。

**发送前检查**：

- [ ] `git log --oneline base..HEAD` 的 commit 数等于 patch 数。
- [ ] 每个 patch 在上一前缀上 `git apply --check` 通过。
- [ ] `PASS1..PASSN` 全绿，记录在 series notes 里。
- [ ] 没有“后面的 patch 只修前面 patch 的冲突”的 hunk。

## 示例

- `examples/rfc-v4-zram-cover-letter.txt`：一份完整的 RFC v4 cover letter，覆盖了多问题分点、紧凑表格、纯文本格式和 Changes 列表。

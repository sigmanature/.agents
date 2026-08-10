# D5 补丁规格：log_view 树视图（C9/C10/C11）

- 域：D5（只产规格文档，不改 log_view 源码）
- 目标文件（只读参考，实施时才改）：
  - `~/.agents/skills/log_view/registry_dashboard.py`（DASHBOARD_TEMPLATE 内联 JS + CSS）
  - `~/.agents/skills/log_view/registry_classify.py`
- 本规格给出的行号以 2026-08-09 读取的现状为准；实施时若行号漂移，按函数名定位。

---

## C9 树递归：主题→轮次→cells→文件 递归渲染

### 现状（registry_dashboard.py）

`experimentHTML(rows)` 在 line 96（DASHBOARD_TEMPLATE 内联 JS 的单行函数）：
- 分组 key = `[p.root, p.exp, p.trial||'']`，即只分到 **轮次** 一层；
- `p.cell` 字段虽已被 `parseExperiment`（line 95）解析出来，但**未参与分组、未渲染**；
- 每个分组把其下所有文件**平铺**到 `<div class="tree-children">`，无多级嵌套。

CSS 现状（line 43）已天然支持多级嵌套：
`.tree-node .tree-children{display:none;padding-left:18px}` 与 `.tree-node.open>.tree-children{display:block}` 的 `>` 相邻选择器会逐级递归生效，无需改 CSS 结构。

### 改动目标

`experimentHTML` 改为递归渲染四级：主题（topic=root/exp）→ 轮次（round，现字段 trial）→ cells（可选）→ 文件。

### 精确改动位置

**文件**：`registry_dashboard.py`，`DASHBOARD_TEMPLATE` 内联 JS。

1. **整体替换** `experimentHTML`（line 96）为一个纯函数，只负责入口：
   - 遍历 `rows`，调 `parseExperiment(e)`；
   - 无 `p` 或无 `p.exp` → 丢进 `other`（行为不变）；
   - 其余按 `experiment_path` 的字段分层喂给递归构造函数（见下）；
   - 输出结构不变：仍包在 `<tr><td colspan="6"><div class="tree-root">…</div></td></tr>` 里返回。

2. **新增递归构造函数 `renderTreeNodes(nodes, depth)`**（伪代码级）：

```
// nodes: 该层节点数组，每节点形如
//   { key, label, children: [...] | null, files: [...] | null }
// 返回该层拼接的 HTML 字符串。

renderTreeNodes(nodes):
  html = ""
  for node in nodes:
    # key 是分层路径的 "|" 连接，例如：
    #   主题层: root|exp
    #   轮次层: root|exp|trial
    #   cell 层: root|exp|trial|cell
    storeKey = 'log-registry:tree-open:' + state.workspaceId + ':' + node.key
    open = sessionStorage.getItem(storeKey) === '1' ? ' open' : ''
    html += '<div class="tree-node' + open + '" data-tree-key="' + esc(node.key)
         + '" data-tree-store-key="' + esc(storeKey) + '">'
    if node.children:                       # 有子节点 → 可展开的目录节点
      html += '<span class="tree-toggle" data-tree-toggle onclick="…现有折叠逻辑原样…">▶</span>'
      html += '<span class="tree-label" style="color:#aaffaa">' + esc(node.label) + '</span>'
      html += '<span style="color:#8b949e;font-size:.65rem;margin-left:6px">'
            + 子树文件计数 + ' 个文件</span>'        # 计数 = 该子树所有文件的个数（递归汇总）
      if 该轮次存在徽章:                        # ← C11 的钩子，见 C11 节
        html += badgeHTML(...)
      html += '<div class="tree-children">' + renderTreeNodes(node.children, depth+1) + '</div>'
    else:                                   # 叶子层 = 文件层
      html += node.files.map(e =>
        '<div class="tree-file">' + pathLink(e,true) + ' <span class="size">'
        + h(e.size_bytes) + '</span><span class="purpose" style="opacity:.6">'
        + esc(e.purpose||'') + '</span></div>').join('')
    html += '</div>'
  return html
```

3. **新增分组构造函数 `buildExperimentTree(rows)`**（分层依据 = `experiment_path` 各字段）：

```
// 主题层 key:  [p.root, p.exp]
// 轮次层 key:  [p.root, p.exp, p.trial || '']
// cell 层 key: [p.root, p.exp, p.trial || '', p.cell]   ← 仅当 p.cell 非空
// 文件挂在最深层节点；cell 为空时文件直接挂轮次节点。
// 聚合规则：
//   - 主题节点 label = [p.root, p.exp_label || p.exp].join(' / ')（沿用现 line 96 的 title 拼法）
//   - 轮次节点 label = p.trial；cell 节点 label = p.cell
//   - 排序：主题层按组内最早 created_at 倒序（沿用现行为）；
//     轮次/cell 层按组内文件 updated_at 倒序；文件层按 updated_at 倒序。
```

4. **保持不动**：折叠状态读写（`sessionStorage` + `data-tree-store-key`）沿用 line 96 现逻辑；
   展开/收起 onclick 内联逻辑原样复制到递归生成处。

### 验收断言（供 C9 自测，详见 D5_test_spec.md）

- `.worklog/<主题>/rounds/<轮次>/results.csv`（无 cells）→ 主题→轮次→文件 三层嵌套；
- 带 `cells/A/…` 的路径 → 主题→轮次→cells→文件 四层嵌套；
- 展开状态在增量刷新（after_tree_expand 场景，见 visual.spec.js line 33-39）后保持；
- 无 experiment_path 的条目仍进"其他文件"区，不影响嵌套树。

---

## C10 认 rounds：extract_experiment_path / experiment_owner_directory 兼容认 rounds

### 现状（registry_classify.py）

- `extract_experiment_path`（line 90-122）只认 `"trials"` 段：line 106 `if "trials" in parts:`，line 107 `trial_index = parts.index("trials")`；
- `experiment_owner_directory`（line 125-139）同样只认 `"trials"`：line 135 `if "trials" in after:`；
- 另外 `guess_category`（line 71-87）line 78 也硬编码 `/trials/`。

### 改动目标

`rounds/` 与 `trials/` **两者都认**，兼容旧数据（存量 `.worklog/<主题>/trials/…` 目录不被重扫破坏）。

### 精确改动位置

**文件**：`registry_classify.py`。

1. **`extract_experiment_path`**（line 90-122）：
   - line 106-110 替换为：
     ```
     segment = "rounds" if "rounds" in parts else ("trials" if "trials" in parts else "")
     if segment:
         seg_index = parts.index(segment)
         if seg_index + 1 >= len(parts): return ""
         exp, trial, file_start = "/".join(parts[:seg_index]), parts[seg_index+1], seg_index+2
     else:
         exp, trial, file_start = parts[0], "", 1
     ```
     即：优先认 `rounds`，其次认 `trials`，都没有则按现行为（无轮次段）。
   - line 118-121 的 payload **新增字段** `"round": trial`（与 `trial` 双写同值），其余字段（`root/exp/exp_label/trial/cell/file`）不变。理由：旧 entries（SQLite store 已入库）与新扫描结果字段兼容；前端与测试可逐步从 `trial` 迁移到 `round`，旧字段不删保证存量不破。

2. **`experiment_owner_directory`**（line 125-139）：
   - line 135 `if "trials" in after:` 改为 `if "trials" in after or "rounds" in after:`；
   - line 136 取 index 改为：`seg = "rounds" if "rounds" in after else "trials"`；`seg_index = after.index(seg)`；
   - line 137-138 的返回路径 `parts[:worklog_index + trial_index + 3]` 中的 `trial_index` 相应改名 `seg_index`（逻辑不变：轮次目录是 `.worklog/<主题>/<segment>/<轮次>`，落在 `worklog_index+3` 处）。

3. **`guess_category`**（line 78）：
   - `"experiment" if "/trials/" in text else "worklog"` 改为
     `"experiment" if ("/trials/" in text or "/rounds/" in text) else "worklog"`。

4. **不动的部分**：`registry_dashboard.py` 的 group key 构造（line 96 用 `p.trial`）在 C9 实施时一并随递归分层改造；在 C9 落地前 dashboard 无需单独改。

### 兼容性说明

- 旧路径 `.worklog/x/trials/y/results.csv` → 行为与现状完全一致（`trial=y`，新增 `round=y`）；
- 新路径 `.worklog/x/rounds/y/results.csv` → 同样解析为 `trial=y` / `round=y`；
- 同一主题下 `rounds/` 与 `trials/` 并存时各自独立分组，不做合并。

---

## C11 FAIL/provenance 高亮：classify 加规则 + dashboard 加徽章

### 现状

- `registry_classify.py` `_CATEGORY_RULES`（line 34-44）无 `FAIL_SUMMARY` / `provenance` 规则；
  注意 line 40 已有 `("summary", "experiment")`——`FAIL_SUMMARY.md` 文件名含 `summary`，
  **新规则必须插在该项之前**，否则永远命中 `experiment` 而失效；
- `registry_dashboard.py` 轮次节点（line 96）只显示 `🧪 <title>` 与文件计数，无徽章。

### 改动目标

- `FAIL_SUMMARY.md` → 红 ⚠ 徽章（category 加 `fail_receipt`）；
- `provenance.json` → 📜 徽章（category 加 `provenance`）；
- dashboard 在**轮次节点**显示徽章（文件层/平铺视图靠现有 `badge-<category>` 机制自动带徽章）。

### 精确改动位置

**文件 A**：`registry_classify.py`。

1. `CATEGORIES`（line 20-24）：在 `"experiment"` 之后插入 `"fail_receipt"`, `"provenance"`；
2. `CAT_LABELS`（line 26-32）：加 `"fail_receipt": "Fail Receipt"`, `"provenance": "Provenance"`（无 emoji，徽章 emoji 由 dashboard 渲染）；
3. `_CATEGORY_RULES`（line 34-44）：在 `("summary", "experiment")` **之前**插入两行：
   - `("FAIL_SUMMARY", "fail_receipt")`（匹配文件名大小写敏感：`FAIL_SUMMARY.md`；`name` 已 `.lower()`，此处用小写 `"fail_summary"` 亦可，但用大写更精确且不误伤小写 summary 文件——**建议用小写 `"fail_summary"` 以保证 `.lower()` 归一化后命中，并插在 `("summary", ...)` 前**）；
   - `("provenance", "provenance")`。
4. 归属逻辑（`guess_category`，line 74-78 的 `/.worklog/` 分支）不变：规则命中优先，未命中回落 `experiment`/`worklog`。

**文件 B**：`registry_dashboard.py`（DASHBOARD_TEMPLATE）。

1. CSS（line 41 的 `.badge-*` 序列后追加）：
   - `.badge-fail_receipt{background:#3a1212;color:#ff7b72;border:1px solid #ff7b72aa}`
   - `.badge-provenance{background:#1a2a3a;color:#f2cc60;border:1px solid #f2cc60aa}`
2. `rowHTML`（line 93）无需改：`badge badge-<category>` 通用渲染自动生效；
3. `experimentHTML`（line 96，C9 递归改造后对应轮次节点的 `renderTreeNodes` 分支）：
   - 轮次节点（含 cell 节点）渲染前，统计该子树 `files` 中 `category === 'fail_receipt'` 与
     `category === 'provenance'` 的存在性；
   - 存在时在 `<span class="tree-label">` 之后插入：
     ```
     if hasFail:  html += '<span class="badge badge-fail_receipt" title="存在 FAIL_SUMMARY.md">⚠ FAIL</span>'
     if hasProv:  html += '<span class="badge badge-provenance" title="存在 provenance.json">📜</span>'
     ```
   - 徽章只挂**轮次节点**（FAIL 信物与 provenance 都是轮次级文件），主题节点不挂。

### 验收断言

- `.worklog/<主题>/rounds/<轮次>/FAIL_SUMMARY.md` 的 category == `fail_receipt`，轮次节点出现 `⚠ FAIL`；
- `.worklog/<主题>/rounds/<轮次>/provenance.json` 的 category == `provenance`，轮次节点出现 `📜`；
- 平铺/分组视图下行内 badge 正常渲染（回归：`visual.spec.js` line 18-24 的计数断言不破，因为新增 category 会增加 `Experiment (n)` 之外的分组计数，需按新期望更新）。

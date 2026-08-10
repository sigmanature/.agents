# D5 测试规格：log_view 树视图改动（C9/C10/C11）验证方案

- 域：D5（只产规格文档；用例在架构师审后实施时落地）
- 对照现有写法：
  - 单测：`~/.agents/skills/log_view/tests/test_classifier.py`（unittest + `tests.test_support.WorkspaceMixin`，临时 workspace + `classify`/`extract_experiment_path`/`guess_category`）
  - UI 测：`~/.agents/skills/log_view/tests/ui/visual.spec.js`（playwright；`helpers.js` 的 `createWorkspace/writeFile/startRegistry/fetchJson/waitFor/stopRegistry`；真实起 server + 浏览器断言 DOM）
- 实施时新增文件位置（沿用现有约定）：
  - `tests/test_classifier.py` 内追加用例（单测，C10/C11 后端规则）
  - `tests/ui/tree.spec.js`（新增 UI 用例文件，C9 递归 + C11 徽章）

---

## 1. C10 单测用例（追加到 tests/test_classifier.py）

沿用现有 `WorkspaceMixin`（`self.write_file(relative, content)` + `self.workspace`）与既有断言风格（`self.assertIn` 于 `experiment_path` payload）。

| # | 用例名 | 输入 | 期望 |
|---|---|---|---|
| C10-1 | `test_extract_rounds_directory` | `extract_experiment_path(".worklog/mthp-cow/rounds/run-1/results.csv")` | payload 含 `"exp":"mthp-cow"`、`"trial":"run-1"`、`"round":"run-1"` |
| C10-2 | `test_legacy_trials_still_recognized` | `extract_experiment_path(".worklog/mthp-cow/trials/run-1/results.csv")` | 与现状一致：`"trial":"run-1"`、`"round":"run-1"`；现有 test_classifier.py line 44-53 用例**不改动仍须通过** |
| C10-3 | `test_rounds_with_cells` | `.worklog/mthp-cow/rounds/run-1/cells/A/results.tsv` | `"trial":"run-1"`、`"cell":"A"` |
| C10-4 | `test_owner_directory_rounds` | 对 `.worklog/mthp-cow/rounds/run-1/results.csv` 调 `classify`，检查 `created_at` 源 | `experiment_owner_directory` 返回 `.../rounds/run-1`（即 created_at 取轮次目录 birth 而非文件） |
| C10-5 | `test_guess_category_rounds` | `guess_category(".worklog/exp/rounds/run-a/unlabeled.csv")` | `"experiment"`（与 trials 同行为） |
| C10-6 | `test_rounds_and_trials_both_present` | 同一主题下 rounds/ 与 trials/ 各建一文件，分别 classify | 各自正确解析轮次名，互不干扰 |

注意：C10-2 是**回归门禁**——现有测试文件 line 44-53 的 trials 断言必须零改动通过，证明兼容性。

## 2. C11 单测用例（追加到 tests/test_classifier.py）

| # | 用例名 | 输入 | 期望 |
|---|---|---|---|
| C11-1 | `test_fail_summary_category` | `classify(self.write_file(".worklog/t/rounds/r1/FAIL_SUMMARY.md", "# FAIL\n…"), workspace)` | `category == "fail_receipt"`（且 **非** `experiment`——验证规则顺序在 `("summary", …)` 之前生效） |
| C11-2 | `test_provenance_category` | `classify(self.write_file(".worklog/t/rounds/r1/provenance.json", '{"generator":"x"}'), workspace)` | `category == "provenance"`（file_type 仍为 `config`） |
| C11-3 | `test_normal_summary_unaffected` | `classify(self.write_file(".worklog/t/rounds/r1/summary.md", "# ok"), workspace)` | 仍为 `experiment`（FAIL_SUMMARY 规则不得误伤普通 summary） |

## 3. C9 + C11 UI 用例（新增 tests/ui/tree.spec.js）

完全仿照 `visual.spec.js` 的结构（`createWorkspace('tree')` → `writeFile` 造 fixture → `startRegistry` → `page.goto` → DOM 断言 → `finally stopRegistry`）。

### 3.1 fixture（写入 workspace）

```
.worklog/mthp-cow/rounds/baseline/results.csv          # 无 cells 的轮次
.worklog/mthp-cow/rounds/baseline/console.log
.worklog/mthp-cow/rounds/aggressive/FAIL_SUMMARY.md    # C11 红徽章
.worklog/mthp-cow/rounds/aggressive/provenance.json    # C11 📜徽章
.worklog/mthp-cow/rounds/aggressive/results.tsv
.worklog/mthp-cow/rounds/aggressive/cells/A/results.csv  # 四层嵌套
.worklog/mthp-cow/rounds/aggressive/cells/A/driver.log
.worklog/legacy/trials/old-run/summary.md                # C10 兼容旧数据
```

### 3.2 用例列表（断言精确到现有 selector 命名）

| # | 用例名 | 操作 | 断言 |
|---|---|---|---|
| C9-1 | `nested_tree_rounds_without_cells` | 切 `#view-mode` → `experiment`；展开 `mthp-cow` 节点（`.tree-toggle` click） | `.tree-root` 含 `mthp-cow`；`baseline` 节点下的 `.tree-file` 恰含 `results.csv`、`console.log` 两文件行；轮次节点标签为 `baseline` |
| C9-2 | `nested_tree_with_cells_four_levels` | 展开 `aggressive` → 展开 `A` | 出现 `A` 子节点；`A` 节点 `.tree-file` 含 `results.csv`、`driver.log`；`aggressive` 节点本身**不含** cells 内文件（无扁平泄漏） |
| C9-3 | `tree_expand_state_survives_increment` | 展开某节点 → 追加新文件（仿 visual.spec.js line 33-39 用 `writeFile` + `/api/sync` 轮询） | 新文件出现在展开节点下；`.tree-node` 仍保持 `open` class |
| C9-4 | `legacy_trials_render_in_tree` | 切 experiment 视图 | `legacy` 主题下 `old-run` 轮次节点可见，含 `summary.md`（C10 兼容的 UI 端验证） |
| C11-1 | `round_badges_for_fail_and_provenance` | 切 experiment 视图，不展开 | `aggressive` 轮次节点 `.tree-label` 后存在 `span.badge.badge-fail_receipt`（文本含 `FAIL`）与 `span.badge.badge-provenance`（文本含 📜）；`baseline` 节点**无**这两个徽章 |
| C11-2 | `flat_view_badge_regression` | 切 `#view-mode` → `flat` | `FAIL_SUMMARY.md` 行显示 `badge-fail_receipt`，`provenance.json` 行显示 `badge-provenance`；原有 `a[data-action="download"]` 计数 = 行数（回归视觉断言） |

### 3.3 现有 UI 用例回归影响

- `visual.spec.js` line 19 `Experiment (4)` 计数：C11 新增的 `fail_receipt`/`provenance` category 会使 `#filters` 分组按钮增加，**该断言需按实施后实际计数更新**（属预期变更，非回归失败）；
- `incremental.spec.js`、`recent.spec.js` 不触碰 experiment 视图与 classify 规则，预期零改动通过。

## 4. 运行方式（实施时）

```
cd ~/.agents/skills/log_view/tests/ui && npx playwright test tree.spec.js visual.spec.js
python3 -m unittest tests.test_classifier -v   # 在 log_view 根目录
```
结果记录沿用 `tests/results/D5/SMOKE.txt`（pass/fail 计数 + 失败摘要）。

# DIAGNOSIS.md — 工具自维护入口路标（入口路标 = 系统出问题时第一步该读的指路文件）

**维护本系统前必读本文件和 MAINTENANCE_LOG.md**

本文件是"长测实验标准化系统"的入口路标：它告诉你本系统每个模块的"眼"（tool log，工具日志）在哪、
遇到哪类现象先看哪个日志、以及如何把新问题固化进维护体系。配套的 `docs/MAINTENANCE_LOG.md`
是诊断日志模板，每次定位到根因后必须回去追加一行；`tests/` 是全部单元测试的集中地，
用于把解决过的问题固化为回归用例。

---

## 1. 全部模块 + 各自"眼"位置表

规则（§1 全局约定第 3 条）：每个模块把自己的诊断信息写到
`event_layer/toollog/<模块名>.log`（`event_layer/` 位于 workspace 根；
模块无法确定 workspace 时接受 `--toollog <path>` 参数显式指定）。
失败日志必带"哪个文件哪一段"（文件路径 + 行号/段落），这是排查的起点证据。

| 组件 | 模块（落点文件） | 所属域 | 眼（toollog 位置） |
|---|---|---|---|
| C1 | params_lib.py 参数解析器（lib/params_lib.py） | D1 | `event_layer/toollog/params_lib.log` |
| C2 | experiment_lib.sh 长测公共库（lib/experiment_lib.sh） | D2 | `event_layer/toollog/exp_lib.log` |
| C3 | run_topic_longtest.sh 薄壳示例（scripts/run_topic_longtest.sh） | D2 | `event_layer/toollog/run_topic_longtest.log` |
| C4 | check_layout.py 目录合规检查（lib/check_layout.py） | D1 | `event_layer/toollog/check_layout.log` |
| C5 | newexp.sh 主题/轮次生成器（scripts/newexp.sh） | D3 | `event_layer/toollog/newexp.log` |
| C6 | provenance.py 溯源写入（lib/provenance.py） | D3 | `event_layer/toollog/provenance.log` |
| C7 | describe_round.py 描述后流程（scripts/describe_round.py） | D4 | `event_layer/toollog/describe_round.log` |
| C8 | params_maintain_hook.py 参数表维护 hook（scripts/params_maintain_hook.py） | D4 | `event_layer/toollog/params_maintain_hook.log` |
| C9/C10/C11 | log_view 树视图（registry_dashboard.py / registry_classify.py） | D5 | 当前只产补丁规格 `docs/patches/log_view_tree.md`；`event_layer/toollog/log_view.log` 待补丁实施后接入 |
| C12–C15 | log_view 看板（registry_dashboard.py / registry_server.py） | D6 | 当前只产补丁规格 `docs/patches/log_view_dashboard.md`；`log_view.log` 待实施 |
| C16 | 描述生成架构切换 | D4 | 切换规格 `docs/specs/D4_describe_switch.md`；切换生效后眼为 `describe_round.log` |
| T1 | 每模块的眼（toollog 约定） | 各域自带 | 本表每一行 |
| T2 | MAINTENANCE_LOG.md 诊断日志（docs/MAINTENANCE_LOG.md） | D7 | 自身即诊断日志，不写 toollog |
| T3 | DIAGNOSIS.md 入口路标（docs/DIAGNOSIS.md） | D7 | 自身即入口路标，不写 toollog |

> 诚实边界（§1 第 8 条）：C9–C16 当前处于规格阶段（D5/D6 只产文档、D4 切换规格），
> 表格中标"待实施"的眼位置是**规划值**，不是已验证事实；D5/D6 补丁实施后才产生 `log_view.log`。

---

## 2. 快速索引：遇到 X 类现象 → 先看哪个日志

| 现象 | 第一步先看 | 第二步再看 | 涉及组件 |
|---|---|---|---|
| gate 拒启动（"跑长测"被拦下） | `event_layer/toollog/exp_lib.log`（exp_gate 打印的拒绝原因与阶段） | 目录违规→`check_layout.log`；参数表↔现实不一致→`params_lib.log`（verify_runtime 的 probe 结果）；日志清单不完整→`exp_lib.log` 中 log_paths 完整性检查段 | C2（exp_gate）、C4、C1 |
| 看板不刷新 | 该轮 `rounds/<轮次>/progress.json` 的时间戳是否新鲜（不新鲜说明工作负载侧没写进度） | `log_view.log`（待实施后）；当前规格阶段看 `docs/patches/log_view_dashboard.md` 的测试规格 | C12–C15、C2（exp_progress） |
| 描述没生成 | `event_layer/toollog/describe_round.log`（模型调用/上下文拼装失败处） | 模型网关问题对照 `handoff-doc-style/scripts/report_hook.py` 的 internal 网关读取逻辑；架构切换问题看 `docs/specs/D4_describe_switch.md` | C7、C16 |
| hook 未触发 | `event_layer/toollog/params_maintain_hook.log` | D4 交付物中的"待接线"清单（codex/opencode 两个入口的事件名是否已接线） | C8 |
| 失败链缺失（FAIL.json 串不出 FAIL_SUMMARY.md） | 该轮 `rounds/<轮次>/FAIL.json` 的 `child_fail_ref` 字段是否为空/断链 | `event_layer/toollog/exp_lib.log`（exp_render_fail_chain 取证输出） | C2（exp_fail / exp_render_fail_chain） |

通用提示：任何 toollog 里的失败记录都必须带"哪个文件哪一段"（§1 第 3 条）；
找不到这个信息先怀疑日志写入实现，而不是先猜业务逻辑。

---

## 3. 定位到根因之后

1. 到 `docs/MAINTENANCE_LOG.md` 追加一行（日期 | 现象 | 涉及模块 | 定位过程 | 根因 | 解决 | 可转测试）。
2. 能固化的，把回归用例写进 `tests/`（命名 `test_<组件>.py` / `test_<组件>.sh`，
   §1 第 4 条），并在维护日志"可转测试"列填该测试文件路径——填了就代表已固化。
3. 测试产物统一写 `tests/results/<域>/SMOKE.txt`（§1 第 5 条）。

## 4. 相关文件

- 施工手册（本系统如何分域搭建）：`docs/MASTER_SOP.md`
- 架构说明（用户需求 → 文件映射）：`ARCHITECT.md`
- 诊断日志模板（问题记录）：`docs/MAINTENANCE_LOG.md`
- 单元测试集中地：`tests/`（测试文件）与 `tests/results/<域>/SMOKE.txt`（各域冒烟结果）

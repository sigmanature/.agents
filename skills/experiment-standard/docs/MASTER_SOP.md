# MASTER SOP — 长测实验标准化系统 · 总行动纲领

本文件是**可照做、无需思考**的施工手册。每个子 agent 认领一个独立域（domain），
只读本文件对应的域小节 + 全局约定，即可独立完成，互不依赖。

---

## §0 组件总表

| # | 组件 | 落点 | 所属域 |
|---|---|---|---|
| C1 | params_lib.py 参数解析器 | lib/params_lib.py | D1 |
| C2 | experiment_lib.sh 长测公共库 | lib/experiment_lib.sh | D2 |
| C3 | 薄壳重构示例 | scripts/run_topic_longtest.sh | D2 |
| C4 | check_layout.py 目录合规 | lib/check_layout.py | D1 |
| C5 | newexp.sh 主题/轮次生成器 | scripts/newexp.sh | D3 |
| C6 | provenance 溯源写入 | lib/provenance.py | D3 |
| C7 | describe_round.py 描述后流程 | scripts/describe_round.py | D4 |
| C8 | 参数表维护 hook（codex+opencode） | scripts/params_maintain_hook.py | D4 |
| C9 | log_view 树视图递归修复 | (只写补丁规格到 D5 交付物) | D5 |
| C10 | log_view 认 rounds | 同上 | D5 |
| C11 | log_view FAIL/provenance 高亮 | 同上 | D5 |
| C12 | log_view 实时进度独立视图 | 同上 | D6 |
| C13 | log_view 多来源日志面板 | 同上 | D6 |
| C14 | log_view 路径操作+server-exec 打开 | 同上 | D6 |
| C15 | 编辑器配置（server 侧存储） | 同上 | D6 |
| C16 | 描述生成架构切换 | (D4 一并处理) | D4 |
| C17 | defer.sh 推迟任务 + 双窗格 tmux 启动 | scripts/defer.sh | D2 |
| C18 | exp_attach.sh 一键连实验 tmux 会话 | scripts/exp_attach.sh | D2 |
| C19 | registry.sh 实验游标（flock 原子 claim/release） | lib/registry.sh | D2 |
| C20 | poll.sh 设备空闲轮询 + 心跳告警 | lib/poll.sh | D2 |
| T1 | 每模块的眼（toollog 约定） | 各模块内嵌 | 各域自带 |
| T2 | MAINTENANCE_LOG.md 诊断日志模板 | docs/MAINTENANCE_LOG.md | D7 |
| T3 | DIAGNOSIS.md 入口路标 | docs/DIAGNOSIS.md | D7 |

---

## §1 全局约定（所有域必须遵守）

1. **命名**：公共库 `experiment_lib.sh`，接口一律 `exp_*`（不用 hl_*）。
2. **语言/编码**：Python3 无第三方依赖（除 log_view 已用的）；bash 用 `set -u -o pipefail`，主长测脚本禁 `set -e`。
3. **工具日志（眼 T1）**：每个模块把自己的诊断信息写到 `event_layer/toollog/<模块名>.log`；
   失败必带"哪个文件哪一段"。模块无法确定 workspace 时接受 `--toollog <path>` 参数。
4. **单元测试统一收集**：所有域的单元测试**必须**放在
   `~/.agents/skills/experiment-standard/tests/`，命名 `test_<组件>.py`（Python）或
   `test_<组件>.sh`（bash）。测试产物/输出写到 `tests/results/<域>/`。**禁止**把测试散落到别处。
5. **每个域自带冒烟**：域完成后运行自己的测试，把结果写 `tests/results/<域>/SMOKE.txt`
   （含 pass/fail 计数 + 失败摘要）。
6. **不碰旧数据**：`.worklog` 现有 44 个目录只读参考，禁止修改/移动。
7. **不改全局 AGENTS.md / 现有已跑通脚本**：新组件独立落在本 skill 目录；对 log_view 的改动
   （D5/D6）**先产出补丁规格文档**（说明改哪个文件哪个函数、改成什么），由架构师审后再动 log_view。
8. **诚实边界**：只声称实际验证过的结构/算术/文件；不把内容真实性伪装成已证明。

---

## §2 域划分（7 个互斥独立域，可全并行）

依赖关系：D1 是数据契约基础，其余域**只依赖 D1 产出的接口契约文档**（见 §3），
不依赖 D1 的具体实现即可并行编码（用契约里的函数签名做 stub/mock 测试）。
D5/D6 只产补丁规格，不改 log_view 源码，因此与其他域零冲突。

| 域 | 负责组件 | 交付物 | 互斥性保证 |
|---|---|---|---|
| D1 | C1 params_lib.py, C4 check_layout.py | 两个 .py + 契约文档 + 测试 | 独占 lib/params_lib.py lib/check_layout.py |
| D2 | C2 experiment_lib.sh, C3 薄壳 | .sh + 薄壳示例 + 测试 | 独占 lib/experiment_lib.sh scripts/run_topic_longtest.sh |
| D3 | C5 newexp.sh, C6 provenance.py | .sh + .py + 测试 | 独占 scripts/newexp.sh lib/provenance.py |
| D4 | C7 describe_round.py, C8 hook, C16 | 2 个 .py + 切换规格 + 测试 | 独占 scripts/describe_round.py scripts/params_maintain_hook.py |
| D5 | C9/C10/C11 log_view 补丁规格 | docs/patches/log_view_tree.md + 测试规格 | 只产文档，不改源码 |
| D6 | C12/C13/C14/C15 log_view 补丁规格 | docs/patches/log_view_dashboard.md + 测试规格 | 只产文档，不改源码 |
| D7 | T2/T3 工具自维护文档 | docs/MAINTENANCE_LOG.md + docs/DIAGNOSIS.md | 独占这两个 md |

---

## §3 D1 域 SOP（数据契约基础，最先审）

**目标**：产出 params_lib.py、check_layout.py，以及供其他域用的**接口契约文档**。

步骤（照做）：
1. 建 `lib/params_lib.py`，实现函数（签名固定，其他域按此 mock）：
   - `parse(params_md_path: str) -> dict`：返回
     `{"defaults": {k:v}, "rounds": [{"name":str,"overrides":{k:v}}], "probes": [{"param","domain","check","owner"}]}`
     解析 PARAMS.md 的"参数表"（六列：参数|值|域|自检|责任脚本|状态）和"轮次表"（三列：轮次|说明|override）。
     解析失败写 toollog 并抛带行号的异常。
   - `expand_rounds(parsed: dict) -> list[dict]`：每轮 = defaults 合并 overrides，返回 `[{"round_name","full_config"}]`。
   - `config_fingerprint(full_config: dict) -> str`：稳定 sha256 前 12 位（key 排序后序列化）。
   - `to_manifest(round_name: str, full_config: dict, out_dir: str) -> str`：写 `<out_dir>/manifest.json`，返回路径。
   - `from_manifest(manifest_path: str) -> dict`：读回 full_config。
   - `verify_runtime(full_config: dict, probes: list, runner) -> list[tuple]`：对每个 probe 用 runner（可注入的
     可调用，真实环境是 adb 读取）取 actual，返回 `[(param, expected, actual, ok)]`。runner 可 mock 做单测。
2. 建 `lib/check_layout.py`：
   - `check_topic(topic_dir: str) -> list[str]`：返回违规列表。规则：主题顶层须有 PARAMS.md；
     轮次须在 rounds/ 下；报告 .docx 须在主题顶层；`.worklog` 根不得有散落 `latest-*`/`*.env`/`*.printed`；
     每轮须有 manifest.json。空列表=合规。
   - CLI：`python check_layout.py <topic_dir>`，写 toollog，退出码非0表示不合规。
3. 写契约文档 `docs/contracts/D1_params_contract.md`：把上面所有函数签名、输入输出 JSON 示例、
   PARAMS.md 的两张表格式样例、manifest.json 字段全部写清（供 D2/D3/D4 直接引用）。
4. 单测 `tests/test_params_lib.py` `tests/test_check_layout.py`：覆盖 parse 正常/畸形、expand 合并、
   指纹稳定性、to/from_manifest 往返、verify_runtime 用 mock runner、check_layout 各规则。
5. 运行测试 → 写 `tests/results/D1/SMOKE.txt`。

---

## §4 D2 域 SOP（长测公共库 + 薄壳）

**目标**：experiment_lib.sh（exp_* 函数）+ <80 行薄壳示例。依赖 D1 契约文档（用其函数名调用 params_lib）。

步骤：
1. 建 `lib/experiment_lib.sh`，实现（从用户现有 run_order0_distribution_longtest.sh 抽取通用逻辑，
   参考只读路径 `/home/nzzhao/learn_os/android17/.worklog/scripts/run_order0_distribution_longtest.sh`）：
   - `exp_start / exp_stop / exp_status`：setsid + PID/PGID + trap(INT TERM HUP EXIT) + 幂等清理。
   - `exp_stop_child`：TERM 超时→KILL。
   - `exp_run_logged <label> <logfile> -- <cmd...>`：跑命令，失败自动 tail 取证。
   - `exp_write_log_paths / exp_print_log_paths`：写/打印 log_paths.json（含 run_dir + 每条日志绝对路径 + tail -F 命令）。
   - `exp_progress / exp_progress_bar`：写/渲染 progress.json（字段见 ARCHITECT）。
   - `exp_is_done <config_fingerprint> / exp_mark_done`：指纹幂等（marker 存指纹，配置变则自动重跑）。
   - `exp_fail <rc> <reason> <log_file> [pattern]`：写 FAIL.json{rc,reason,evidence{log_file,line_range,excerpt},child_fail_ref}。
   - `exp_render_fail_chain <round_dir>`：顺 child_fail_ref 串成 FAIL_SUMMARY.md（轮次+主题顶层）。
   - `exp_gate`：依次调 check_layout + params_lib.verify_runtime + log_paths 完整性检查；任一失败打印详细原因并 return 1。
   - `exp_run_round <round_name>`：一轮的编排（launch→ready→workload→collect），供薄壳 for 循环调用。
   - 全部函数写 toollog 到 `event_layer/toollog/exp_lib.log`。
2. 建 `scripts/run_topic_longtest.sh` 薄壳示例（目标 <80 行）：source experiment_lib.sh；
   实现 `preflight_domain()` 和 `runtime_probes()` 两个回调；main = exp_gate || exit; for round in $(params_lib expand) do exp_run_round; done。
3. 单测 `tests/test_experiment_lib.sh`：用 bash 测幂等指纹 SKIP/重跑、exp_fail 写 FAIL.json 且含行号原文、
   exp_render_fail_chain 串链正确、exp_gate 各失败分支拒启动。用 fake 命令/临时目录，不碰真实设备。
4. 写 `tests/results/D2/SMOKE.txt`。

---

## §5 D3 域 SOP（生成器 + 溯源）

**目标**：newexp.sh（建主题/轮次骨架）+ provenance.py（溯源采集）。依赖 D1 契约。

步骤：
1. 建 `scripts/newexp.sh`：
   - `newexp.sh <主题> [--round <名>] [--from manifest <path>]`
   - 建 `.worklog/<主题>/{PARAMS.md 模板, ARCHITECT.md 模板, paths.env 模板}` + `rounds/<轮次>/{logs/,samples/}`。
   - 报告位占位在主题顶层。`--from manifest` 用 params_lib.from_manifest 一步重建配置。
   - 写 toollog。
2. 建 `lib/provenance.py`：
   - `write_provenance(round_dir, generator_script, params_md, kernel_tree=None) -> str`：写 provenance.json。
   - kernel diff 采集：若 kernel_tree 有未提交改动 → `git diff` 存 `round_dir/kernel.diff`，记 type=working_tree+base_commit；
     若已提交 → 记 kernel_commit=hash+message；两者都记。无 kernel_tree 则跳过 diff 字段。
   - 记 generator_script 路径+sha、experiment_lib sha、params_source 路径+sha、created_at。
   - 写 toollog。
3. 单测 `tests/test_newexp.sh` `tests/test_provenance.py`：newexp 建出的结构过 check_layout；
   provenance 在临时 git 仓库测 working_tree/commit 两分支；--from manifest 往返。
4. 写 `tests/results/D3/SMOKE.txt`。

---

## §6 D4 域 SOP（描述后流程 + 维护 hook + 描述架构切换）

**目标**：describe_round.py、params_maintain_hook.py，及 C16 描述架构切换规格。依赖 D1 契约 + 参考现有
`~/.agents/skills/log_view/registry_cli.py` 的 cmd_purposes 和 `~/.agents/skills/handoff-doc-style/scripts/report_hook.py`。

步骤：
1. 建 `scripts/describe_round.py`：
   - `describe_round.py <轮次目录>`：读该轮 manifest.json + 主题 ARCHITECT.md +（若有）FAIL_SUMMARY.md 作上下文；
     列出该轮所有文件；带上下文一次性交 DSV4 Flash 生成每文件用途；写回 log_view store（复用 store.update_entry）。
   - 模型调用方式抄 report_hook.py 的 internal 网关读取逻辑（deepseek-v4-flash）。写 toollog。
2. 建 `scripts/params_maintain_hook.py`（仿 report_hook.py 架构）：
   - 检测"要改 PARAMS.md"的意图 → 把表 + 改动意图交 DSV4 Flash 维护 → 用 params_lib.parse 回验，
     解析不过则 block/报错。提供 codex（stdin JSON 事件）和 opencode（同一核心函数）两个入口。
   - opencode 具体 hook 事件名不确定处，写进交付物的"待接线"清单，不臆造。
3. 写 C16 切换规格 `docs/specs/D4_describe_switch.md`：说明如何从 log_view 后台逐个扫（cmd_purposes）
   切换到实验后流程；保留旧后台扫作旧文件兜底。
4. 单测 `tests/test_describe_round.py` `tests/test_params_maintain_hook.py`：模型调用用 mock（不真调网络）；
   测上下文拼装、写回 store（用临时 sqlite）、hook 回验拦截畸形表。
5. 写 `tests/results/D4/SMOKE.txt`。

---

## §7 D5 域 SOP（log_view 树视图补丁规格，只产文档）

**目标**：产出精确到"改哪个文件哪个函数、改成什么"的补丁规格，**不改 log_view 源码**。
参考只读：`~/.agents/skills/log_view/registry_dashboard.py`（experimentHTML @ line 96）、
`~/.agents/skills/log_view/registry_classify.py`（extract_experiment_path @ line 90, experiment_owner_directory @ 125）。

步骤：
1. 写 `docs/patches/log_view_tree.md`，含三节：
   - C9 树递归：experimentHTML 现在把 root/exp/trial 拼一层平铺 cell/子目录；给出改为
     递归渲染 主题→轮次→cells→文件 的具体 JS 结构（伪代码级，标明按 experiment_path 的 exp/trial/cell 字段分层）。
   - C10 认 rounds：extract_experiment_path 现认 "trials"，给出改为认 "rounds"（建议两者都认以兼容旧数据）
     的精确改动位置和逻辑；experiment_owner_directory 同步。
   - C11 FAIL/provenance 高亮：classify 加规则（FAIL_SUMMARY.md→红⚠徽章，provenance.json→📜徽章）；
     dashboard 在轮次节点显示徽章。给出改哪几行。
2. 写 `docs/patches/D5_test_spec.md`：这些改动如何验证（对照 log_view 现有 tests/ui 的写法给出新增用例规格）。
3. 不写代码、不跑测试；SMOKE.txt 记"已产出规格文档 N 份，待架构师审后由后续实施"。写 `tests/results/D5/SMOKE.txt`。

---

## §8 D6 域 SOP（log_view 看板增强补丁规格，只产文档）

**目标**：产出补丁规格，不改源码。参考只读同 D5 + `registry_server.py`。

步骤：
1. 写 `docs/patches/log_view_dashboard.md`，含四节：
   - C12 实时进度独立视图：新增看板视图 `running`；server 新增 `/api/running` 读所有新鲜 progress.json；
     渲染进度卡片（进度条/当前轮/ETA/active_logs 入口）。给出路由与前端结构规格。
   - C13 多来源日志面板（VSCode OUTPUT 式）：下拉选该轮 log_paths.json 的日志来源；实时 tail；多窗口；
     server 新增 `/api/tail?file=&from=` 增量返回；大文件超阈值（默认 50MB）弹 X 不加载（复用 rowHTML size-big 阈值）。
   - C14 路径操作抽象 + server-exec 打开：抽象文件路径为多操作对象（保留：csv/tsv 展开、md/json file 预览、下载）；
     新增 Ctrl+悬停变色→点击→ server `/api/open?file=` 用配置编辑器命令在 server 本机打开；未装则返回错误看板弹消息。
   - C15 编辑器配置：存 workspace 侧 `event_layer/editor_config.json`；看板暴露设置面板；server `/api/editor-config` GET/POST。
   - **明确标注**：跨机 deeplink/Remote-SSH 为待定，本域不设计不实现，只在文档留"待定"一行。
2. 写 `docs/patches/D6_test_spec.md`：验证规格。
3. 不写代码；写 `tests/results/D6/SMOKE.txt`。

---

## §9 D7 域 SOP（工具自维护三部件）

**目标**：MAINTENANCE_LOG.md（诊断日志模板）+ DIAGNOSIS.md（入口路标）。

步骤：
1. 写 `docs/DIAGNOSIS.md`（入口路标）：
   - 列全部模块 + 各自"眼"位置表（event_layer/toollog/<模块>.log）。
   - "遇到 X 类现象 → 先看哪个日志"快速索引（至少覆盖：gate 拒启动、看板不刷新、描述没生成、hook 未触发、失败链缺失）。
   - 指向 MAINTENANCE_LOG.md 和 tests/。
   - 首行强指令："维护本系统前必读本文件和 MAINTENANCE_LOG.md"。
2. 写 `docs/MAINTENANCE_LOG.md`（模板 + 1 条示例）：
   表结构：日期 | 现象 | 涉及模块 | 定位过程 | 根因 | 解决 | 可转测试(测试文件路径)。
   顶部写清用法：每遇一个问题追加一行；"可转测试"填了测试文件路径即代表已固化。
3. 在本 skill 顶层 SKILL.md 的 description 里加一句引导（D7 产出 SKILL.md 草案，架构师审后定稿）：
   "维护本工具遇到问题时，先读 DIAGNOSIS.md 和 event_layer/toollog/"。
4. D7 无单测；写 `tests/results/D7/SMOKE.txt` 记"已产出 3 份文档"。

---

## §10 子 agent 统一汇报格式（每个域完成后必填）

每个子 agent 在最终消息里必须给出：
- 域编号 + 负责组件
- 已交付文件清单（绝对路径）
- 单元测试：测试文件路径 + `tests/results/<域>/SMOKE.txt` 的 pass/fail 计数
- 未完成/受阻项（如需真实设备/网络的部分用 mock 说明）
- 下一步建议
- 是否越界改动了不属于本域的文件（必须为"否"）

## §11 架构师验收清单（架构师执行，子 agent 不做）

- 各域交付文件是否只落在本域独占路径（无越界）
- tests/results/<域>/SMOKE.txt 是否存在且 pass
- D1 契约文档是否被 D2/D3/D4 正确引用（签名一致）
- D5/D6 是否只产文档未改 log_view 源码
- 汇总所有域的下一步 → 生成阶段 2 实施计划

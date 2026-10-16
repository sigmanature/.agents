---
name: experiment-standard
description: 跑长测实验、建实验目录、管理实验参数与结果、复现历史实验、或维护本长测工具链时使用。提供两层实验目录约定（.worklog/<主题>/rounds/<轮次>/）、参数游标 PARAMS.md 唯一手改点、启动前 gate 自检（表↔现实不一致拒启动）、manifest.json 配置快照一步复现、provenance 溯源（脚本+内核diff）、experiment_lib.sh 公共库+薄壳、失败信物链、log_view 树视图下钻+实时进度+多来源日志面板、DeepSeek V4 Flash 参数表维护 hook。触发词：长测、long test、实验轮次、跑 A/B、experiment harness、建实验、复现实验、gate 自检、PARAMS.md。维护本工具遇到问题时，先读 docs/DIAGNOSIS.md 和 event_layer/toollog/。
---

# experiment-standard

> **DEPRECATED（2026-09-19）**：本技能基于的 `~/.worklog/run_cursor.json`
> 单条目+queue 兼容已废弃。exp_framework 迁移到 **v2 队列语义**（runs[] +
> 调度器 + expf CLI，见 `skills-repos/exp_framework/docs/queue_protocol.md`）。
> 队列/调度相关操作请改用 `python3 -m exp_framework.cli` / scheduler；
> 本技能保留供历史长测目录与 tmux 流程使用，不再作为队列权威。

长测实验全流程标准化 + 工具自维护系统。**这是整套 harness 的总入口**：要跑长测、建实验、管参数、复现历史实验、或维护本工具链，都从这里开始。

## 适用范围（重要）

本工具链只定义编排骨架：目录约定（`.worklog/<主题>/rounds/<轮次>/`）、PARAMS.md 参数游标、gate 自检、manifest 快照、provenance 溯源、log_view 看板。它与具体设备（CVD、Pixel、QEMU……）和具体负载（memstress、kfragd、mTHP 参数……）无关，可以容纳任意形式的实验。

### 组件边界模型（通用规则）

任意实验都可拆为：若干**组件** + 一个**编排层**。本工具链只提供编排层——顶层 PARAMS.md 是唯一手改点，解析后把配置分发到各组件；组件是自包含的独立对象（例如 memstress、长测脚本、设备准备脚本……），每个组件自带自己的默认配置 manifest。

1. **组件归属**：每个组件的默认配置 manifest 位于**组件自己的项目目录**内。"默认""原包""标准配置"等词只归属组件自身，不指向任何其他文件或目录。

2. **引用规则**：组件间的配置引用必须写绝对路径，并在 PARAMS.md 钉死；禁止用模糊词代指其他组件的配置。

3. **快照不是配置**：运行产生的 `run_manifest.json` 是运行快照（记录实际发生的事）；`.worklog/` 下的历史运行是历史快照。二者都不是任何组件的默认配置，不参与"默认/原包/标准"语义。

4. **复现是显式指令**：历史快照只在用户明确要求"复现某轮"时作为输入；用户没有说"复现"时，历史快照对配置选择不可见。

5. **组件间解耦**：不同组件的配置相互独立、各自有 manifest 描述，不得混用或相互代指。

工作区 `.worklog/` 下的历史运行是历史产物，不是本技能的规范示例；判断规范与否以本技能 `scripts/`、`lib/` 为准。

## 我要做 X → 读哪个文件 / 用哪个组件

| 你要做的事 | 入口 |
|---|---|
| 新建一个实验（主题+轮次骨架） | `scripts/newexp.sh <主题> [--round <名>]` |
| 一步复现某次历史实验 | `scripts/newexp.sh <主题> --from manifest <该轮 manifest.json>` |
| 写/改一个长测脚本 | 抄 `scripts/run_topic_longtest.sh` 薄壳（source `lib/experiment_lib.sh`，只填 preflight_domain + runtime_probes） |
| 定义参数与多轮配置 | 改主题顶层 `PARAMS.md`（参数表 + 轮次表，唯一手改点） |
| 推迟/定时启动另一个实验（串行等待） | `scripts/defer.sh 22:00 --domain pixel --device <serial> --session <规划会话ID>` |
| 一键连到正在跑的实验 | `scripts/exp_attach.sh <domain> <device>`（或 log_view 游标视图复制 attach 命令） |
| 看实验进度/日志/结果 | log_view 看板：树视图下钻、实时进度视图、游标视图、多来源日志面板 |
| 排查本工具出的问题 | 先读 `docs/DIAGNOSIS.md`，再看 `event_layer/toollog/<模块>.log` |

## 目录约定（硬规则）

```
.worklog/<主题>/                  报告.docx / PARAMS.md(游标) / ARCHITECT.md / paths.env
└── rounds/<轮次>/                manifest.json(快照) / provenance.json / log_paths.json
    ├── progress.json  FAIL_SUMMARY.md  logs/driver.log
    ├── samples/                  单单元时平铺
    └── cells/<单元>/              仅多并列配置点时
```

## 组件地图

| 组件 | 文件 | 作用 |
|---|---|---|
| params_lib | `lib/params_lib.py` | 解析 PARAMS.md、展开轮次、配置指纹、派生/读回 manifest、verify_runtime 表驱动自检 |
| check_layout | `lib/check_layout.py` | 目录合规校验 |
| experiment_lib | `lib/experiment_lib.sh` | exp_* 公共库：生命周期/日志/进度/幂等/失败链/gate/轮次编排 |
| 薄壳示例 | `scripts/run_topic_longtest.sh` | <80 行长测入口模板 |
| newexp | `scripts/newexp.sh` | 建主题/轮次骨架、--from manifest 复现 |
| provenance | `lib/provenance.py` | 溯源：生成脚本 + 内核 diff/commit |
| describe_round | `scripts/describe_round.py` | 实验后流程：带上下文让 DSV4 Flash 写文件用途回 log_view |
| params_maintain_hook | `scripts/params_maintain_hook.py` | 改 PARAMS.md 时甩给 DSV4 Flash 维护并回验（codex+opencode） |
| defer | `scripts/defer.sh` | 推迟任务：到点轮询设备空闲 → 双窗格 tmux（左实验/右 agent）启动 → 通知 → 实验结束释放游标 |
| exp_attach | `scripts/exp_attach.sh` | 读游标一键 attach 正在运行的实验 tmux 会话 |
| registry | `lib/registry.sh` | 实验游标 `~/.worklog/run_cursor.json`：flock 原子 claim/release/heartbeat |
| poll | `lib/poll.sh` | 设备空闲轮询：exit_code 判定 / 心跳超时告警 / max-wait 超时 |
| log_view 看板 | `~/.agents/skills/log_view/` | 树递归下钻 / 实时进度 / 游标视图 / 多来源日志 / 路径 server-exec 打开 / 编辑器配置 |

## 核心体验

用户只改一个地方（某主题顶层的 `PARAMS.md`），说"跑长测"时系统启动前自动 gate 自检，表↔现实不一致就拒启动并打印违反的规范；每轮配置冻结为 `manifest.json` 可一步复现；log_view 树视图按 主题→轮次→cells→文件 下钻；改参数表由维护 hook 甩给 DeepSeek V4 Flash。

## 工具自维护

系统出问题时，人和 agent 顺着"每模块的眼（`event_layer/toollog/`）→ 诊断路标（`docs/DIAGNOSIS.md`）→ 诊断日志（`docs/MAINTENANCE_LOG.md`）→ 测试 case（`tests/`）"定位并固化。排查前必读 DIAGNOSIS.md。

## 参考文档

- `ARCHITECT.md`：用户需求 → 文件组织与实现边界
- `docs/MASTER_SOP.md`：施工手册（各域 D1–D7 分工与交付标准）
- `docs/patches/`：log_view C9–C15 改动规格
- `docs/specs/`：描述架构切换等设计规格

## 状态

- 已完成：全部核心组件（params_lib / check_layout / experiment_lib / newexp / provenance /
  describe_round / params_maintain_hook）+ log_view 看板 C9–C15（树递归、认 rounds、FAIL/provenance
  高亮、实时进度视图、多来源日志面板、路径 server-exec 打开、编辑器配置）+ 工具自维护三部件。
  单元测试集中在 `tests/`，log_view 侧新增测试在其自身 `tests/`。
- 未完成（需真实环境/决策）：D1–D4 接真实 CVD 设备的端到端联调；opencode hook 事件名接线；
  跨机编辑器 deeplink/Remote-SSH（待定）。

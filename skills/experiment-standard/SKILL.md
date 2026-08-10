---
name: experiment-standard
description: 跑长测实验、建实验目录、管理实验参数与结果、复现历史实验、或维护本长测工具链时使用。提供两层实验目录约定（.worklog/<主题>/rounds/<轮次>/）、参数游标 PARAMS.md 唯一手改点、启动前 gate 自检（表↔现实不一致拒启动）、manifest.json 配置快照一步复现、provenance 溯源（脚本+内核diff）、experiment_lib.sh 公共库+薄壳、失败信物链、log_view 树视图下钻+实时进度+多来源日志面板、DeepSeek V4 Flash 参数表维护 hook。触发词：长测、long test、实验轮次、跑 A/B、experiment harness、建实验、复现实验、gate 自检、PARAMS.md。维护本工具遇到问题时，先读 docs/DIAGNOSIS.md 和 event_layer/toollog/。
---

# experiment-standard

长测实验全流程标准化 + 工具自维护系统。**这是整套 harness 的总入口**：要跑长测、建实验、管参数、复现历史实验、或维护本工具链，都从这里开始。

## 我要做 X → 读哪个文件 / 用哪个组件

| 你要做的事 | 入口 |
|---|---|
| 新建一个实验（主题+轮次骨架） | `scripts/newexp.sh <主题> [--round <名>]` |
| 一步复现某次历史实验 | `scripts/newexp.sh <主题> --from manifest <该轮 manifest.json>` |
| 写/改一个长测脚本 | 抄 `scripts/run_topic_longtest.sh` 薄壳（source `lib/experiment_lib.sh`，只填 preflight_domain + runtime_probes） |
| 定义参数与多轮配置 | 改主题顶层 `PARAMS.md`（参数表 + 轮次表，唯一手改点） |
| 看实验进度/日志/结果 | log_view 看板：树视图下钻、实时进度视图、多来源日志面板 |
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
| log_view 看板 | `~/.agents/skills/log_view/` | 树递归下钻 / 实时进度 / 多来源日志 / 路径 server-exec 打开 / 编辑器配置 |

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

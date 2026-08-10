---
name: experiment-standard
description: 长测实验全流程标准化与工具自维护系统：参数游标 PARAMS.md 唯一手改点、启动前 gate 自检拒启动、manifest.json 快照复现、log_view 树视图下钻、DeepSeek V4 Flash 维护 hook、每模块 toollog 眼 + DIAGNOSIS 入口路标 + MAINTENANCE_LOG 诊断日志。维护本工具遇到问题时，先读 DIAGNOSIS.md 和 event_layer/toollog/。
---

# experiment-standard

长测实验全流程标准化 + 工具自维护系统（工具自维护 = 系统出问题时，人和 agent 能顺着"每模块的眼 → 诊断路标 → 诊断日志 → 测试 case"定位并固化）。

## 入口文件

| 文件 | 用途 |
|---|---|
| `ARCHITECT.md` | 架构说明：用户需求 → 文件组织与实现边界 |
| `docs/MASTER_SOP.md` | 施工手册：各域（D1–D7）独立执行的分工与交付标准 |
| `docs/DIAGNOSIS.md` | 入口路标：模块 × 眼位置表、现象→日志快速索引（**维护前必读**） |
| `docs/MAINTENANCE_LOG.md` | 诊断日志模板：每遇一个问题追加一行，可转测试列填路径即固化 |
| `tests/` | 单元测试集中地（`test_<组件>.py` / `test_<组件>.sh`）与 `tests/results/<域>/SMOKE.txt` |

## 核心体验

用户只改一个地方（某主题顶层的 `PARAMS.md` 参数游标表），说"跑长测"时系统启动前自动做 gate 自检，
表↔现实不一致就拒启动并打印违反的规范；每轮配置冻结为 `manifest.json` 可一步复现；
log_view 树视图按 主题→轮次→cells→文件 下钻；改参数表由维护 hook 甩给 DeepSeek V4 Flash。

## 维护指引

- 排查任何问题：先读 `docs/DIAGNOSIS.md` 找到对应模块的眼（`event_layer/toollog/<模块>.log`）。
- 定位到根因后：回 `docs/MAINTENANCE_LOG.md` 追加一行；能固化的写 `tests/` 回归用例。
- 本文件为 D7 交付的草案，架构师审后定稿。

## 状态

- 已完成：本规范文档 + MASTER_SOP.md + 入口路标（DIAGNOSIS.md）+ 诊断日志模板（MAINTENANCE_LOG.md）。
- 未完成：16 个组件实现，按 MASTER_SOP.md §2 分域（D1–D6）执行。

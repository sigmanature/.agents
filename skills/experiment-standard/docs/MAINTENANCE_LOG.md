# MAINTENANCE_LOG.md — 诊断日志模板（工具自维护记录）

## 用法（每次遇到问题必读）

1. **每遇一个问题追加一行**，不覆盖、不删除历史行；按日期排序（同日多条按时间先后）。
2. "定位过程"必须写清**先看了哪个 toollog（眼）**，以及最终证据是"哪个文件哪一段"（§1 第 3 条），
   方便后来者复走排查路径。
3. **"可转测试"列填了测试文件路径即代表已固化**：该问题已写成 `tests/` 下的回归用例
   （命名 `test_<组件>.py` / `test_<组件>.sh`，见 §1 第 4 条）。列留空 = 尚未固化，
   下次同类问题还要重新排查，应尽快补用例。
4. 排查起点不知道看哪个眼时，先读 `docs/DIAGNOSIS.md` 的快速索引。

---

## 记录表

| 日期 | 现象 | 涉及模块 | 定位过程 | 根因 | 解决 | 可转测试(测试文件路径) |
|---|---|---|---|---|---|---|
| 2026-08-09 | 说"跑长测"被 exp_gate 拒启动，报 check_layout 违规 | C2（exp_gate）/ C4（check_layout.py） | 先看 `event_layer/toollog/exp_lib.log`，确认 gate 第一阶段卡在 check_layout；再看 `event_layer/toollog/check_layout.log`，给出违规项"主题顶层缺 PARAMS.md"；`ls` 复核 `.worklog/<主题>/` 顶层确实无 PARAMS.md（人工建主题时漏了模板） | 手工建主题时漏建 PARAMS.md 模板，目录不合规导致 gate 拒绝启动（gate 工作符合预期） | 用 `newexp.sh <主题>` 重建骨架补 PARAMS.md 后 gate 通过 | tests/test_experiment_lib.sh（已固化"exp_gate 各失败分支拒启动"用例） |

> 说明：上表仅 1 行为**演示示例**（演示"定位过程"应如何记录），非真实事件；后续真实问题从此行之下按日期追加。

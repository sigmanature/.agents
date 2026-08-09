# 报告 Hook 自检参数表

本表是本次报告 Hook 的动态参数与验证结果记录。运行或修改 `scripts/report_hook.py` 前，先以本表为准，而不是依赖旧的模型名称或 Codex 默认通道。

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| 报告模型路由 | `deepseek/deepseek-v4-flash` | Internal `/chat/completions` | 2026-08-03 最小真实请求返回 `model: deepseek-v4-flash` 和正文 | `scripts/report_hook.py` | ok |
| 已拒绝的目录短名称 | `deepseek-v4-flash` | Internal `/chat/completions` 与 `/responses` | 2026-08-03 返回 `Unsupported model` | `scripts/report_hook.py` | failed（保留为已知不可用名称） |
| 已拒绝的目录正式名称 | `deepseek-ai/DeepSeek-V4-Flash` | Internal `/chat/completions` 与 `/responses` | 2026-08-03 返回 `Unsupported model` | `scripts/report_hook.py` | failed（保留为已知不可用名称） |
| Codex `responses` 通道 | `responses` | Internal | 2026-08-03 返回 `responses_feature_not_supported`，拒绝 `reasoning.effort: max` | `scripts/report_hook.py` | failed（报告流程不得使用） |
| 报告调用通道 | `/chat/completions` | Internal | 真实短请求和真实报告均成功 | `scripts/report_hook.py` | ok |
| 推理强度请求 | `reasoning_effort: "max"` | Internal 请求体 | 无效值被网关拒绝并列出 `max` 为允许值；真实响应含推理内容 | `scripts/report_hook.py` | ok（已请求；后台预算不可观察） |
| 采样温度 | `0.2` | Internal 请求体 | `test_model_request_has_fixed_model_and_maximum_reasoning` | `scripts/report_hook.py` | ok |
| 空正文重试次数 | 1 | 报告模型调用 | `test_empty_model_response_retries_once_before_accepting_report` | `scripts/report_hook.py` | ok |
| 报告意图触发 | 总结 / 报告 / 交接文档；排除讲解式问题 | `UserPromptSubmit` | 单元测试 + 真实 Hook 事件：普通请求 stdout 为 0 字节，报告请求注入事实交接说明 | `scripts/report_hook.py` | ok |
| Word 默认输出 | 是；用户明确“不要文件”时否 | `UserPromptSubmit` 状态 | 单元测试 + 真实 `Stop` Hook 生成 `.docx` | `scripts/report_hook.py` | ok |
| Word 重点样式 | `KeyMetric` 红色加粗且正文实际引用 | Pandoc / `.docx` | ZIP 检查 `word/styles.xml` 与 `word/document.xml` | `scripts/report_hook.py` | ok |
| 对比表检查 | 表内差值、增长率与算术 | Markdown 机械检查 | 22 项测试覆盖单指标、多指标和基线为零逻辑 | `scripts/report_hook.py` | ok |
| 比例表检查 | 前三项/三类合计，忽略总计、接受表内合计行 | Markdown 机械检查 | 单元测试 + 真实报告草稿回归 | `scripts/report_hook.py` | ok |
| 自动修订上限 | 首稿后最多 1 次完整修订 | 报告流水线 | `test_stop_repairs_once_then_delivers` / `test_stop_refuses_delivery_after_single_failed_repair` | `scripts/report_hook.py` | ok |
| Hook 注册 | `UserPromptSubmit` 与 `Stop` | `~/.codex/hooks.json` | JSON 测试；`codex features list` 显示 `hooks stable true`；真实 `codex exec --dangerously-bypass-hook-trust` 触发两段 Hook | `~/.codex/hooks.json` | ok |

## 已验证产物

- 本地测试：`python3 scripts/test_report_hook.py`，2026-08-03 共 22 项通过。
- 真实报告 smoke：`.worklog/test-artifacts/deepseek-smoke/run-24GCqt/实验对比报告：候选方案与基线方案请求成功率对比.docx`。
- 真实 `Stop` Hook 回归：`.worklog/test-artifacts/hook-events/stop-regression-i2RNAS/方案性能对比报告.docx`。
- 真实 Codex 生命周期记录：`.worklog/test-artifacts/codex-live-hook/`；测试使用 `--dangerously-bypass-hook-trust`，只为非交互自动化验证 Hook 信任门槛，不改变用户日常会话的信任选择。

#!/usr/bin/env python3
"""D4 域单测：params_maintain_hook.py（C8）。

模型调用与 params_lib.parse 一律 mock，绝不真调网络。产物写入 tests/results/D4/。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import params_maintain_hook as hook  # noqa: E402

GOOD_TABLE = """# PARAMS.md 参数表

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| RESUME | true | CVD 启动 | launch.log 无 overlay wipe | cvd_launch.sh | ok |
| burst_size | 4 | 清单 | manifest 的 burst_size | 运行器 | ok |

## 轮次表

| 轮次 | 说明 | override |
|---|---|---|
| baseline | 基线 | |
"""

MALFORMED_TABLE = "这不是参数表，没有表头分隔行"


class ParamsMaintainHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.state_dir = root / "state"
        hook.STATE_DIR = self.state_dir
        self.topic_dir = root / ".worklog" / "order0-distribution"
        self.params_md = self.topic_dir / "PARAMS.md"
        self.params_md.parent.mkdir(parents=True)
        self.params_md.write_text(GOOD_TABLE, encoding="utf-8")
        self.toollog = root / "toollog" / "params_maintain_hook.log"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def event(self, prompt: str = "", **extra: object) -> dict[str, object]:
        value: dict[str, object] = {
            "session_id": "test-session",
            "turn_id": "test-turn",
            "cwd": str(self.temporary_directory.name),
            "prompt": prompt,
        }
        value.update(extra)
        return value

    def test_request_classifier(self) -> None:
        self.assertTrue(hook.is_params_request("请更新 PARAMS.md，把 burst_size 改成 8"))
        self.assertTrue(hook.is_params_request("帮我修改参数表，RESUME 设为 false"))
        self.assertTrue(hook.is_params_request("维护一下 PARAMS.md"))
        self.assertFalse(hook.is_params_request("参数表是干什么的？"))
        self.assertFalse(hook.is_params_request("总结一下实验结果"))
        self.assertFalse(hook.is_params_request(""))

    def test_user_prompt_detects_intent_and_saves_state(self) -> None:
        event = self.event(prompt="请更新 PARAMS.md，把 burst_size 改成 8")
        output = hook.handle_user_prompt(event)
        self.assertIsNotNone(output)
        self.assertIn("hookSpecificOutput", output)
        state = hook.load_state(event)
        self.assertIsNotNone(state)
        self.assertTrue(state["active"])

    def test_user_prompt_miss_has_no_output_or_state(self) -> None:
        event = self.event(prompt="总结一下实验结果")
        self.assertIsNone(hook.handle_user_prompt(event))
        self.assertIsNone(hook.load_state(event))

    def test_stop_maintains_and_writes_back(self) -> None:
        event = self.event(prompt="请更新 PARAMS.md，把 burst_size 改成 8")
        hook.handle_user_prompt(event)
        model_runner = mock.Mock(return_value=f"```markdown\n{GOOD_TABLE.strip()}\n```")
        parse_fn = mock.Mock(return_value={"defaults": {"burst_size": 8}, "rounds": [], "probes": []})

        output = hook.handle_stop(event, model_runner=model_runner, parse_fn=parse_fn, toollog_path=self.toollog)
        self.assertEqual(output["decision"], "block")
        self.assertIn("已写回", output["reason"])
        parse_fn.assert_called_once()
        self.assertEqual(self.params_md.read_text(encoding="utf-8"), GOOD_TABLE.strip())
        self.assertIsNone(hook.load_state(event))
        self.assertTrue(self.toollog.is_file())

    def test_stop_blocks_on_malformed_table_and_keeps_original(self) -> None:
        event = self.event(prompt="请更新 PARAMS.md")
        hook.handle_user_prompt(event)
        original_bytes = self.params_md.read_bytes()
        model_runner = mock.Mock(return_value=MALFORMED_TABLE)
        parse_fn = mock.Mock(side_effect=ValueError("解析失败：缺少表头"))

        output = hook.handle_stop(event, model_runner=model_runner, parse_fn=parse_fn, toollog_path=self.toollog)
        self.assertEqual(output["decision"], "block")
        self.assertIn("未写回", output["reason"])
        self.assertEqual(self.params_md.read_bytes(), original_bytes)
        self.assertIsNone(hook.load_state(event))

    def test_stop_blocks_when_no_active_state(self) -> None:
        output = hook.handle_stop(self.event(prompt="随便说点什么"))
        self.assertEqual(output, {})

    def test_stop_blocks_when_params_md_missing(self) -> None:
        event = self.event(prompt="请更新 PARAMS.md")
        hook.handle_user_prompt(event)
        self.params_md.unlink()
        model_runner = mock.Mock(return_value=GOOD_TABLE)
        output = hook.handle_stop(event, model_runner=model_runner)
        self.assertEqual(output["decision"], "block")
        self.assertIn("找不到 PARAMS.md", output["reason"])

    def test_extract_table_text_strips_fence(self) -> None:
        self.assertEqual(hook.extract_table_text(f"```markdown\n{GOOD_TABLE}\n```"), GOOD_TABLE.strip())
        self.assertEqual(hook.extract_table_text(GOOD_TABLE.strip()), GOOD_TABLE.strip())

    def test_default_parse_fn_reports_missing_params_lib(self) -> None:
        with mock.patch.dict("sys.modules", {"params_lib": None}):
            with self.assertRaises(hook.ParamsHookError) as ctx:
                hook.default_parse_fn(GOOD_TABLE)
        self.assertIn("params_lib", str(ctx.exception))

    def test_find_params_md_from_event_path(self) -> None:
        event = self.event(prompt="改参数", params_path=str(self.params_md))
        self.assertEqual(hook.find_params_md(event), self.params_md.resolve())

    def test_find_params_md_from_cwd(self) -> None:
        event = self.event(prompt="改参数")
        self.assertEqual(hook.find_params_md(event), self.params_md.resolve())

    def test_opencode_entry_uses_same_core(self) -> None:
        event = self.event(prompt="请更新 PARAMS.md，把 RESUME 设为 false", event_name="chat.message")
        output = hook.handle_opencode(
            event,
            model_runner=mock.Mock(return_value=GOOD_TABLE),
            parse_fn=mock.Mock(return_value={"defaults": {}, "rounds": [], "probes": []}),
            toollog_path=self.toollog,
        )
        self.assertEqual(output["decision"], "block")
        self.assertIn("已写回", output["reason"])

    def test_opencode_no_intent_allows(self) -> None:
        event = self.event(prompt="总结实验结果", event_name="chat.message")
        output = hook.handle_opencode(event)
        self.assertEqual(output["decision"], "allow")


if __name__ == "__main__":
    unittest.main()

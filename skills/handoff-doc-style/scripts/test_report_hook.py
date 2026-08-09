#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


SCRIPT_PATH = Path(__file__).resolve().with_name("report_hook.py")
SPECIFICATION = importlib.util.spec_from_file_location("report_hook", SCRIPT_PATH)
assert SPECIFICATION is not None and SPECIFICATION.loader is not None
report_hook = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(report_hook)


GOOD_REPORT = """# 性能对比报告

## 结论

候选方案的成功率高于基线，主要构成集中在前三类。

## 指标与口径

请求成功率表示成功请求占全部请求的比例，单位为百分比。数据来自同一批 10,000 次请求，数值越高越好。基线是当前线上方案。

| 方案 | 指标值 | 与基线差值 | 增长率 |
|---|---:|---:|---:|
| 基线 | 20.0% | — | — |
| 候选方案 | [35.0%]{custom-style="KeyMetric"} | +15.0 个百分点 | +75.0% |

## 构成分析

以下比例表示各类别在全部样本中的占比，单位为百分比。

| 类别 | 占比 |
|---|---:|
| A 类 | 40.0% |
| B 类 | 30.0% |
| C 类 | 20.0% |
| D 类 | 10.0% |

前 3 项合计占比为 90.0%，说明主要构成集中在 A、B、C 三类。
"""


BAD_REPORT = """# 性能对比报告

## 结论

候选方案更好。

## 数据

| 方案 | 指标值 |
|---|---:|
| 基线 | 20.0% |
| 候选方案 | 35.0% |
"""


class ReportHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temporary_directory.name)
        self.original_state_directory = report_hook.STATE_DIR
        self.original_assets_directory = report_hook.ASSETS_DIR
        self.original_reference_path = report_hook.REFERENCE_DOCX_PATH
        report_hook.STATE_DIR = self.workspace / "state"
        report_hook.ASSETS_DIR = self.workspace / "assets"
        report_hook.REFERENCE_DOCX_PATH = report_hook.ASSETS_DIR / "reference.docx"

    def tearDown(self) -> None:
        report_hook.STATE_DIR = self.original_state_directory
        report_hook.ASSETS_DIR = self.original_assets_directory
        report_hook.REFERENCE_DOCX_PATH = self.original_reference_path
        self.temporary_directory.cleanup()

    def event(self, prompt: str = "请总结本次实验", **extra: object) -> dict[str, object]:
        value: dict[str, object] = {
            "session_id": "test-session",
            "turn_id": "test-turn",
            "cwd": str(self.workspace),
            "prompt": prompt,
        }
        value.update(extra)
        return value

    def test_request_classifier(self) -> None:
        self.assertTrue(report_hook.is_report_request("请总结这轮实验"))
        self.assertTrue(report_hook.is_report_request("请输出一份数据报告"))
        self.assertTrue(report_hook.is_report_request("请总结本次实验，并说明如何写报告"))
        self.assertFalse(report_hook.is_report_request("这个报告中的术语是什么意思"))
        self.assertFalse(report_hook.is_report_request("如何写一份实验总结？"))
        self.assertTrue(report_hook.wants_chat_only("请总结，但不要文件"))

    def test_model_request_has_fixed_model_and_maximum_reasoning(self) -> None:
        request = report_hook.build_model_request("测试提示")
        self.assertEqual(request["model"], "deepseek/deepseek-v4-flash")
        self.assertEqual(request["reasoning_effort"], "max")
        self.assertEqual(request["temperature"], 0.2)
        self.assertFalse(request["stream"])
        self.assertEqual(request["messages"], [{"role": "user", "content": "测试提示"}])

    def test_internal_settings_read_url_and_credential_name_from_codex_config(self) -> None:
        config_path = self.workspace / "config.toml"
        config_path.write_text(
            "[model_providers.internal]\n"
            'base_url = "https://example.invalid/v1"\n'
            'env_key = "REPORT_TEST_INTERNAL_KEY"\n',
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"REPORT_TEST_INTERNAL_KEY": "test-key"}):
            endpoint, key = report_hook.internal_chat_settings(config_path)
        self.assertEqual(endpoint, "https://example.invalid/v1/chat/completions")
        self.assertEqual(key, "test-key")

    def test_empty_model_response_retries_once_before_accepting_report(self) -> None:
        class FakeResponse:
            def __init__(self, payload: dict[str, object]) -> None:
                self.payload = payload

            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
                return None

            def read(self) -> bytes:
                return json.dumps(self.payload).encode("utf-8")

        empty = FakeResponse({"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]})
        complete = FakeResponse(
            {"choices": [{"message": {"content": "# 报告"}, "finish_reason": "stop"}]}
        )
        with (
            patch.object(report_hook, "internal_chat_settings", return_value=("https://example.invalid", "key")),
            patch.object(report_hook.urllib.request, "urlopen", side_effect=[empty, complete]) as urlopen,
        ):
            self.assertEqual(report_hook.run_report_model("测试"), "# 报告")
        self.assertEqual(urlopen.call_count, 2)

    def test_validation_accepts_complete_report(self) -> None:
        self.assertEqual(report_hook.validate_report(GOOD_REPORT, "性能对比报告"), [])

    def test_validation_accepts_actual_metric_name_column(self) -> None:
        report = GOOD_REPORT.replace("指标值", "请求成功率")
        self.assertEqual(report_hook.validate_report(report, "性能对比报告"), [])

    def test_validation_accepts_top_three_statement_after_category_values(self) -> None:
        report = GOOD_REPORT.replace(
            "前 3 项合计占比为 90.0%，说明主要构成集中在 A、B、C 三类。",
            "占比最高的三项为 A 类（40.0%）、B 类（30.0%）、C 类（20.0%），"
            "合计 [90.0%]{custom-style=\"KeyMetric\"}。",
        )
        self.assertEqual(report_hook.validate_report(report, "性能对比报告"), [])

    def test_validation_accepts_top_three_categories_statement(self) -> None:
        report = GOOD_REPORT.replace(
            "前 3 项合计占比为 90.0%，说明主要构成集中在 A、B、C 三类。",
            "占比最高的三类为 A 类、B 类、C 类，合计 [90.0%]{custom-style=\"KeyMetric\"}。",
        )
        self.assertEqual(report_hook.validate_report(report, "性能对比报告"), [])

    def test_validation_selects_metric_column_matching_delta_and_growth(self) -> None:
        report = GOOD_REPORT.replace(
            "| 方案 | 指标值 | 与基线差值 | 增长率 |\n"
            "|---|---:|---:|---:|\n"
            "| 基线 | 20.0% | — | — |\n"
            "| 候选方案 | [35.0%]{custom-style=\"KeyMetric\"} | +15.0 个百分点 | +75.0% |",
            "| 方案 | 请求总数（次） | 成功请求数（次） | 请求成功率（%） | 与基线差值（个百分点） | 增长率 |\n"
            "|---|---:|---:|---:|---:|---:|\n"
            "| 基线 | 10,000 | 2,000 | 20.0 | — | — |\n"
            "| 候选方案 | 10,000 | 3,500 | [35.0]{custom-style=\"KeyMetric\"} | +15.0 | +75.0% |",
        )
        self.assertEqual(report_hook.validate_report(report, "性能对比报告"), [])

    def test_validation_ignores_ratio_total_row(self) -> None:
        report = GOOD_REPORT.replace("| D 类 | 10.0% |", "| D 类 | 10.0% |\n| 合计 | 100.0% |")
        self.assertEqual(report_hook.validate_report(report, "性能对比报告"), [])

    def test_validation_accepts_top_three_total_row(self) -> None:
        report = GOOD_REPORT.replace(
            "前 3 项合计占比为 90.0%，说明主要构成集中在 A、B、C 三类。",
            "",
        ).replace(
            "| D 类 | 10.0% |",
            "| D 类 | 10.0% |\n| 前三类合计（A、B、C） | 90.0% |\n| 合计 | 100.0% |",
        )
        self.assertEqual(report_hook.validate_report(report, "性能对比报告"), [])

    def test_validation_rejects_missing_comparison_columns(self) -> None:
        issues = report_hook.validate_report(BAD_REPORT, "性能对比报告")
        self.assertTrue(any("差值" in issue for issue in issues))
        self.assertTrue(any("增长率" in issue for issue in issues))
        self.assertTrue(any("KeyMetric" in issue for issue in issues))

    def test_validation_does_not_treat_literal_style_name_as_applied_style(self) -> None:
        report = GOOD_REPORT.replace(
            '[35.0%]{custom-style="KeyMetric"}',
            "**35.0%**",
        ).replace(
            "+75.0%",
            '+75.0%（需要使用 custom-style="KeyMetric" 标记）',
        )
        issues = report_hook.validate_report(report, "性能对比报告")
        self.assertTrue(any("KeyMetric" in issue for issue in issues))

    def test_model_error_hides_internal_prompt_text(self) -> None:
        error = '内部规范内容\nERROR: {"error":{"message":"Unsupported model"}}'
        self.assertEqual(report_hook.concise_gateway_error(error), "Unsupported model")

    def test_reference_document_has_red_bold_key_metric_style(self) -> None:
        path = report_hook.ensure_reference_docx()
        report_hook.verify_reference_docx(path)
        self.assertTrue(path.is_file())

    def test_pandoc_conversion_creates_openable_word_document(self) -> None:
        markdown_path = self.workspace / "report.md"
        markdown_path.write_text(GOOD_REPORT, encoding="utf-8")
        output_path = report_hook.convert_to_docx(markdown_path, self.workspace, GOOD_REPORT)
        self.assertTrue(zipfile.is_zipfile(output_path))
        with zipfile.ZipFile(output_path) as document:
            self.assertIn("word/document.xml", document.namelist())
            styles = document.read("word/styles.xml").decode("utf-8")
            content = document.read("word/document.xml").decode("utf-8")
            self.assertIn('w:styleId="KeyMetric"', styles)
            self.assertIn('w:color w:val="FF0000"', styles)
            self.assertIn('w:rStyle w:val="KeyMetric"', content)

    def test_user_prompt_miss_has_no_output_or_state(self) -> None:
        output = report_hook.handle_user_prompt(self.event("这个报告的术语是什么意思"))
        self.assertIsNone(output)
        self.assertIsNone(report_hook.load_state(self.event("这个报告的术语是什么意思")))

    def test_stop_generates_word_document_from_secondary_model(self) -> None:
        first = report_hook.handle_user_prompt(self.event())
        self.assertIsNotNone(first)
        calls: list[str] = []

        def writer(prompt: str) -> str:
            calls.append(prompt)
            return GOOD_REPORT

        stop_event = self.event(last_assistant_message="已确认的实验事实资料。", stop_hook_active=False)
        output = report_hook.handle_stop(stop_event, writer)
        self.assertEqual(output["decision"], "block")
        self.assertIn("Word 文档路径：", output["reason"])
        self.assertEqual(len(calls), 1)
        path_match = __import__("re").search(r"Word 文档路径：([^。]+)", output["reason"])
        self.assertIsNotNone(path_match)
        assert path_match is not None
        self.assertTrue(Path(path_match.group(1)).is_file())
        self.assertIsNone(report_hook.load_state(stop_event))

    def test_stop_repairs_once_then_delivers(self) -> None:
        report_hook.handle_user_prompt(self.event())
        calls: list[str] = []

        def writer(prompt: str) -> str:
            calls.append(prompt)
            content = BAD_REPORT if len(calls) == 1 else GOOD_REPORT
            return content

        output = report_hook.handle_stop(
            self.event(last_assistant_message="已确认的实验事实资料。", stop_hook_active=False),
            writer,
        )
        self.assertEqual(output["decision"], "block")
        self.assertEqual(len(calls), 2)

    def test_stop_refuses_delivery_after_single_failed_repair(self) -> None:
        report_hook.handle_user_prompt(self.event())
        calls: list[str] = []

        def writer(prompt: str) -> str:
            calls.append(prompt)
            return BAD_REPORT

        output = report_hook.handle_stop(
            self.event(last_assistant_message="已确认的实验事实资料。", stop_hook_active=False),
            writer,
        )
        self.assertEqual(output["decision"], "block")
        self.assertIn("仍未通过", output["reason"])
        self.assertEqual(len(calls), 2)

    def test_chat_only_does_not_create_word_document(self) -> None:
        event = self.event("请总结，但不要文件")
        report_hook.handle_user_prompt(event)

        def writer(prompt: str) -> str:
            return GOOD_REPORT

        first_output = report_hook.handle_stop(
            self.event("请总结，但不要文件", last_assistant_message="已确认的事实资料。", stop_hook_active=False),
            writer,
        )
        self.assertEqual(first_output["decision"], "block")
        self.assertIn("逐字返回", first_output["reason"])
        self.assertEqual(list(self.workspace.glob("*.docx")), [])
        second_output = report_hook.handle_stop(
            self.event("请总结，但不要文件", last_assistant_message="最终聊天报告", stop_hook_active=True),
            writer,
        )
        self.assertEqual(second_output, {})

    def test_hooks_configuration_is_valid(self) -> None:
        config_path = Path.home() / ".codex" / "hooks.json"
        configuration = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertIn("UserPromptSubmit", configuration["hooks"])
        self.assertIn("Stop", configuration["hooks"])
        prompt_command = configuration["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        stop_command = configuration["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.assertIn("user-prompt", prompt_command)
        self.assertIn("stop", stop_command)


if __name__ == "__main__":
    unittest.main(verbosity=2)

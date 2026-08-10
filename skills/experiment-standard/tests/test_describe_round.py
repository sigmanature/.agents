#!/usr/bin/env python3
"""D4 域单测：describe_round.py（C7）。

用真实 RegistryStore 指向临时 workspace（临时 sqlite），模型调用一律 mock，
绝不真调网络。产物写入 tests/results/D4/。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import describe_round  # noqa: E402


class DescribeRoundTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.workspace = root / "workspace"
        self.workspace.mkdir()
        self.topic_dir = self.workspace / ".worklog" / "order0-distribution"
        self.round_dir = self.topic_dir / "rounds" / "baseline"
        (self.round_dir / "logs").mkdir(parents=True)
        (self.round_dir / "samples").mkdir(parents=True)

        (self.topic_dir / "ARCHITECT.md").write_text(
            "# order0-distribution 主题说明\n游标表驱动 order0/mTHP 实验。",
            encoding="utf-8",
        )
        (self.round_dir / "manifest.json").write_text(
            json.dumps({"round_name": "baseline", "full_config": {"burst_size": 4, "RESUME": True}}),
            encoding="utf-8",
        )
        (self.round_dir / "FAIL_SUMMARY.md").write_text(
            "# 失败汇总\n基线轮无失败。",
            encoding="utf-8",
        )
        (self.round_dir / "logs" / "driver.log").write_text("driver ok\n", encoding="utf-8")
        (self.round_dir / "samples" / "results.tsv").write_text("a\tb\n1\t2\n", encoding="utf-8")
        (self.round_dir / "provenance.json").write_text("{}", encoding="utf-8")

        self.store_class = describe_round.load_registry_store(self.workspace)
        self.store = self.store_class(self.workspace)
        self.rel_driver = ".worklog/order0-distribution/rounds/baseline/logs/driver.log"
        self.rel_results = ".worklog/order0-distribution/rounds/baseline/samples/results.tsv"
        for rel_path in (self.rel_driver, self.rel_results):
            self.store.upsert({"path": rel_path})
        self.toollog = root / "toollog" / "describe_round.log"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_context_collects_manifest_architect_fail(self) -> None:
        context = describe_round.collect_context(self.round_dir)
        self.assertEqual(context["manifest"]["round_name"], "baseline")
        self.assertIn("order0-distribution", context["architect"])
        self.assertIn("基线轮无失败", context["fail_summary"])
        self.assertEqual(context["manifest"]["full_config"]["burst_size"], 4)

    def test_list_files_relative_to_workspace(self) -> None:
        files = describe_round.list_round_files(self.round_dir, self.workspace)
        self.assertIn(self.rel_driver, files)
        self.assertIn(self.rel_results, files)
        self.assertIn(".worklog/order0-distribution/rounds/baseline/manifest.json", files)

    def test_prompt_contains_context_and_file_list(self) -> None:
        context = describe_round.collect_context(self.round_dir)
        files = describe_round.list_round_files(self.round_dir, self.workspace)
        prompt = describe_round.build_prompt(context, files)
        self.assertIn("burst_size", prompt)
        self.assertIn("order0-distribution", prompt)
        self.assertIn(self.rel_driver, prompt)
        self.assertIn("FAIL_SUMMARY.md", prompt)

    def test_parse_purposes_tolerates_fence_and_prefix(self) -> None:
        text = '```json\n{"a.log": "启动日志"}\n```'
        purposes = describe_round.parse_purposes(text)
        self.assertEqual(purposes, {"a.log": "启动日志"})
        text2 = '说明如下：\n{"a.log": "启动日志"}\n'
        self.assertEqual(describe_round.parse_purposes(text2), {"a.log": "启动日志"})

    def test_parse_purposes_rejects_non_json(self) -> None:
        with self.assertRaises(describe_round.DescribeRoundError):
            describe_round.parse_purposes("不是 JSON")

    def test_write_back_to_sqlite_store(self) -> None:
        purposes = {self.rel_driver: "驱动日志", self.rel_results: "采样结果"}
        model_runner = lambda prompt: json.dumps(purposes, ensure_ascii=False)

        result = describe_round.describe_round(
            self.round_dir,
            self.workspace,
            model_runner=model_runner,
            toollog_path=self.toollog,
        )
        self.assertEqual(result["written"], [self.rel_driver, self.rel_results])
        entry = self.store.get_by_path(self.rel_driver)
        self.assertEqual(entry["purpose"], "驱动日志")
        self.assertIn("purposed", entry.get("tags", []))
        entry = self.store.get_by_path(self.rel_results)
        self.assertEqual(entry["purpose"], "采样结果")
        self.assertTrue(self.toollog.is_file())

    def test_unregistered_files_skipped(self) -> None:
        purposes = {self.rel_driver: "驱动日志"}
        model_runner = lambda prompt: json.dumps(purposes, ensure_ascii=False)
        result = describe_round.describe_round(
            self.round_dir,
            self.workspace,
            model_runner=model_runner,
            toollog_path=self.toollog,
        )
        self.assertEqual(result["written"], [self.rel_driver])
        self.assertIn(self.rel_results, result["skipped"])

    def test_dry_run_does_not_write(self) -> None:
        purposes = {self.rel_driver: "驱动日志"}
        model_runner = lambda prompt: json.dumps(purposes, ensure_ascii=False)
        result = describe_round.describe_round(
            self.round_dir,
            self.workspace,
            model_runner=model_runner,
            toollog_path=self.toollog,
            dry_run=True,
        )
        self.assertEqual(result["written"], [self.rel_driver])
        entry = self.store.get_by_path(self.rel_driver)
        self.assertEqual(entry.get("purpose", ""), "")

    def test_missing_manifest_raises_with_path(self) -> None:
        (self.round_dir / "manifest.json").unlink()
        with self.assertRaises(describe_round.DescribeRoundError) as ctx:
            describe_round.collect_context(self.round_dir)
        self.assertIn("manifest.json", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

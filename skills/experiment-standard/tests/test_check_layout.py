#!/usr/bin/env python3
"""D1组件 C4 单元测试：check_layout。

测试产物（临时 .worklog 根、主题目录、toollog）统一写入 tests/results/D1/，
不触碰任何旧数据与工作区真实目录。
运行：cd tests && python3 -m unittest test_check_layout -v
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "lib"
sys.path.insert(0, str(LIB))

import check_layout  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "results" / "D1"
CHECK_LAYOUT_PY = LIB / "check_layout.py"


class CheckLayoutTestBase(unittest.TestCase):

    def setUp(self):
        self.results = RESULTS
        self.results.mkdir(parents=True, exist_ok=True)
        self.root = self.results / ("root_" + self._testMethodName)
        if self.root.exists():
            shutil.rmtree(self.root)
        self.root.mkdir(parents=True)
        self.topic = self.root / "topic"
        self.toollog = self.results / "toollog" / "check_layout.log"
        check_layout.set_toollog_path(str(self.toollog))
        if self.toollog.exists():
            self.toollog.unlink()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def make_topic(self):
        self.topic.mkdir(parents=True)
        (self.topic / "PARAMS.md").write_text("# 参数表\n", encoding="utf-8")
        (self.topic / "ARCHITECT.md").write_text("# arch\n", encoding="utf-8")
        (self.topic / "paths.env").write_text("RUN_DIR=.\n", encoding="utf-8")
        (self.topic / "实验报告.docx").write_bytes(b"docx")
        rd = self.topic / "rounds" / "baseline"
        rd.mkdir(parents=True)
        (rd / "manifest.json").write_text("{}", encoding="utf-8")
        return str(self.topic)


class TestCheckTopic(CheckLayoutTestBase):

    def test_valid_topic(self):
        self.assertEqual(check_layout.check_topic(self.make_topic()), [])

    def test_missing_params_md(self):
        topic = self.make_topic()
        (self.topic / "PARAMS.md").unlink()
        violations = check_layout.check_topic(topic)
        self.assertTrue(any("PARAMS.md" in v for v in violations))

    def test_stray_dir_at_topic_top(self):
        topic = self.make_topic()
        (self.topic / "scratch").mkdir()
        violations = check_layout.check_topic(topic)
        self.assertTrue(any("scratch" in v and "rounds/" in v for v in violations))

    def test_nested_docx(self):
        topic = self.make_topic()
        (self.topic / "rounds" / "baseline" / "阶段报告.docx").write_bytes(b"x")
        violations = check_layout.check_topic(topic)
        self.assertTrue(any("docx" in v and "主题顶层" in v for v in violations))

    def test_worklog_root_loose_files(self):
        topic = self.make_topic()
        (self.root / "latest-test.env").write_text("x", encoding="utf-8")
        (self.root / "old.params.env").write_text("x", encoding="utf-8")
        (self.root / "run1.printed").write_text("x", encoding="utf-8")
        violations = check_layout.check_topic(topic)
        names = " ".join(violations)
        self.assertIn("latest-test.env", names)
        self.assertIn("old.params.env", names)
        self.assertIn("run1.printed", names)

    def test_round_missing_manifest(self):
        topic = self.make_topic()
        (self.topic / "rounds" / "nodata").mkdir()
        violations = check_layout.check_topic(topic)
        self.assertTrue(any("nodata" in v and "manifest.json" in v for v in violations))

    def test_missing_topic_dir(self):
        violations = check_layout.check_topic(str(self.topic))
        self.assertTrue(any("不存在" in v for v in violations))


class TestCli(CheckLayoutTestBase):

    def run_cli(self, *args):
        proc = subprocess.run(
            [sys.executable, str(CHECK_LAYOUT_PY)] + list(args),
            capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def test_cli_valid_topic_exit0(self):
        topic = self.make_topic()
        rc, out, err = self.run_cli(topic, "--toollog", str(self.toollog))
        self.assertEqual(rc, 0)
        self.assertIn("合规", self.toollog.read_text(encoding="utf-8"))

    def test_cli_invalid_topic_exit1(self):
        topic = self.make_topic()
        (self.topic / "PARAMS.md").unlink()
        rc, out, err = self.run_cli(topic, "--toollog", str(self.toollog))
        self.assertEqual(rc, 1)
        self.assertIn("PARAMS.md", out)
        self.assertIn("不合规", self.toollog.read_text(encoding="utf-8"))

    def test_cli_missing_topic_arg_exit2(self):
        rc, out, err = self.run_cli("--toollog", str(self.toollog))
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""D1组件 C1 单元测试：params_lib。

测试产物（toollog、临时 PARAMS.md/主题目录）统一写入 tests/results/D1/，
不触碰任何旧数据与工作区真实目录。
运行：cd tests && python3 -m unittest test_params_lib -v
"""

import json
import os
import shutil
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent / "lib"
sys.path.insert(0, str(LIB))

import params_lib  # noqa: E402

RESULTS = Path(__file__).resolve().parent.parent / "results" / "D1"

PARAMS_TWO_ROUNDS = """\
# order0-distribution 参数表
| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| RESUME | true | CVD 启动 | launch.log 中无 overlay wipe 行 | cvd_launch_with_adb_proxy.sh | ok |
| uffd_mfill_order2 | 1 | 内核命令行 | /proc/cmdline 的 grep | CVD 启动包装脚本 | ok |
| MEMORY_MB | 8192 | CVD 启动 | 客体系统 MemTotal 约为 8.1 GB | cvd_launch_with_adb_proxy.sh | missing_log |
| zram 大小 | 8G | 客体系统 sysfs | cat /sys/block/zram0/disksize | prepare_cell_device.sh | missing_log |

# 轮次表
| 轮次 | 说明 | override |
|---|---|---|
| baseline | 默认配置 | {} |
| aggressive | 激进参数 | {"RESUME": false, "MEMORY_MB": "4096"} |
"""


class ParamsLibTestBase(unittest.TestCase):

    def setUp(self):
        self.results = RESULTS
        self.results.mkdir(parents=True, exist_ok=True)
        self.tmp = self.results / ("tmp_" + self._testMethodName)
        if self.tmp.exists():
            shutil.rmtree(self.tmp)
        self.tmp.mkdir(parents=True)
        self.toollog = self.results / "toollog" / "params_lib.log"
        params_lib.set_toollog_path(str(self.toollog))
        if self.toollog.exists():
            self.toollog.unlink()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_params(self, content, name="PARAMS.md"):
        p = self.tmp / name
        p.write_text(content, encoding="utf-8")
        return str(p)


class TestParse(ParamsLibTestBase):

    def test_parse_normal(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        self.assertEqual(sorted(parsed), ["defaults", "probes", "rounds"])
        self.assertEqual(parsed["defaults"]["RESUME"], "true")
        self.assertEqual(parsed["defaults"]["MEMORY_MB"], "8192")
        self.assertEqual(parsed["defaults"]["zram 大小"], "8G")
        self.assertEqual(len(parsed["rounds"]), 2)
        self.assertEqual(parsed["rounds"][0], {"name": "baseline", "overrides": {}})
        self.assertEqual(parsed["rounds"][1]["name"], "aggressive")
        self.assertEqual(parsed["rounds"][1]["overrides"], {"RESUME": "false", "MEMORY_MB": "4096"})
        self.assertEqual(len(parsed["probes"]), 4)
        self.assertEqual(parsed["probes"][0], {
            "param": "RESUME", "domain": "CVD 启动",
            "check": "launch.log 中无 overlay wipe 行",
            "owner": "cvd_launch_with_adb_proxy.sh"})
        for probe in parsed["probes"]:
            self.assertEqual(sorted(probe), ["check", "domain", "owner", "param"])

    def test_parse_missing_param_table(self):
        with self.assertRaises(params_lib.ParamsParseError) as ctx:
            params_lib.parse(self.write_params("只有文字，没有表格\n"))
        self.assertIn("参数表", str(ctx.exception))
        self.assertTrue(self.toollog.exists())
        self.assertIn("未找到参数表", self.toollog.read_text(encoding="utf-8"))

    def test_parse_bad_column_count(self):
        content = (
            "| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |\n"
            "|---|---|---|---|---|---|\n"
            "| RESUME | true | CVD 启动 | 少了责任脚本 |\n"
        )
        with self.assertRaises(params_lib.ParamsParseError) as ctx:
            params_lib.parse(self.write_params(content))
        self.assertEqual(ctx.exception.lineno, 3)
        self.assertIn("参数表第3行", str(ctx.exception))
        log = self.toollog.read_text(encoding="utf-8")
        self.assertIn("第3行", log)
        self.assertIn("PARAMS.md", log)

    def test_parse_bad_override_json(self):
        content = (
            "| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |\n"
            "|---|---|---|---|---|---|\n"
            "| RESUME | true | CVD 启动 | 自检 | 脚本 | ok |\n"
            "\n"
            "| 轮次 | 说明 | override |\n"
            "|---|---|---|\n"
            "| broken | 坏 override | {RESUME true} |\n"
        )
        with self.assertRaises(params_lib.ParamsParseError) as ctx:
            params_lib.parse(self.write_params(content))
        self.assertIn("override", str(ctx.exception))
        self.assertEqual(ctx.exception.lineno, 7)

    def test_parse_kv_override_fallback(self):
        content = (
            "| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |\n"
            "|---|---|---|---|---|---|\n"
            "| A | 1 | 域 | 自检 | 脚本 | ok |\n"
            "\n"
            "| 轮次 | 说明 | override |\n"
            "|---|---|---|\n"
            "| kv | k=v 形式 | A=2, B=two |\n"
        )
        parsed = params_lib.parse(self.write_params(content))
        self.assertEqual(parsed["rounds"][0]["overrides"], {"A": "2", "B": "two"})

    def test_parse_no_rounds(self):
        content = (
            "| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |\n"
            "|---|---|---|---|---|---|\n"
            "| RESUME | true | CVD 启动 | 自检 | 脚本 | ok |\n"
        )
        parsed = params_lib.parse(self.write_params(content))
        self.assertEqual(parsed["rounds"], [])

    def test_parse_missing_file(self):
        with self.assertRaises(params_lib.ParamsParseError):
            params_lib.parse(str(self.tmp / "nope.md"))

    def test_parse_empty_param_name(self):
        content = (
            "| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |\n"
            "|---|---|---|---|---|---|\n"
            "|  | true | CVD 启动 | 自检 | 脚本 | ok |\n"
        )
        with self.assertRaises(params_lib.ParamsParseError) as ctx:
            params_lib.parse(self.write_params(content))
        self.assertIn("参数名为空", str(ctx.exception))


class TestExpand(ParamsLibTestBase):

    def test_expand_merge(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        rounds = params_lib.expand_rounds(parsed)
        self.assertEqual(len(rounds), 2)
        baseline, aggressive = rounds[0], rounds[1]
        self.assertEqual(baseline["round_name"], "baseline")
        self.assertEqual(baseline["full_config"]["RESUME"], "true")
        self.assertEqual(baseline["full_config"]["MEMORY_MB"], "8192")
        self.assertEqual(aggressive["round_name"], "aggressive")
        self.assertEqual(aggressive["full_config"]["RESUME"], "false")
        self.assertEqual(aggressive["full_config"]["MEMORY_MB"], "4096")
        self.assertEqual(aggressive["full_config"]["uffd_mfill_order2"], "1")
        self.assertEqual(aggressive["full_config"]["zram 大小"], "8G")

    def test_expand_override_adds_new_key(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        parsed["rounds"].append({"name": "extra", "overrides": {"NEW_KEY": "x"}})
        rounds = params_lib.expand_rounds(parsed)
        self.assertEqual(rounds[-1]["full_config"]["NEW_KEY"], "x")

    def test_expand_empty_rounds(self):
        parsed = {"defaults": {"A": "1"}, "rounds": [], "probes": []}
        self.assertEqual(params_lib.expand_rounds(parsed), [])


class TestFingerprint(ParamsLibTestBase):

    def test_stable_across_insertion_order(self):
        a = params_lib.config_fingerprint({"A": "1", "B": "2", "C": "3"})
        b = params_lib.config_fingerprint({"C": "3", "A": "1", "B": "2"})
        self.assertEqual(a, b)
        self.assertEqual(len(a), 12)

    def test_differs_on_change(self):
        self.assertNotEqual(
            params_lib.config_fingerprint({"A": "1", "B": "2"}),
            params_lib.config_fingerprint({"A": "1", "B": "3"}))


class TestManifest(ParamsLibTestBase):

    def test_roundtrip(self):
        config = {"RESUME": "false", "MEMORY_MB": "4096", "zram 大小": "8G"}
        path = params_lib.to_manifest("aggressive", config, str(self.tmp))
        self.assertEqual(os.path.basename(path), "manifest.json")
        self.assertTrue(os.path.isfile(path))
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(manifest["round_name"], "aggressive")
        self.assertEqual(manifest["config"], config)
        self.assertEqual(manifest["fingerprint"], params_lib.config_fingerprint(config))
        self.assertEqual(manifest["schema_version"], 1)
        back = params_lib.from_manifest(path)
        self.assertEqual(back, config)

    def test_roundtrip_via_expand(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        for rd in params_lib.expand_rounds(parsed):
            path = params_lib.to_manifest(rd["round_name"], rd["full_config"], str(self.tmp))
            self.assertEqual(params_lib.from_manifest(path), rd["full_config"])
            stored = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(stored["fingerprint"], params_lib.config_fingerprint(rd["full_config"]))


class TestVerifyRuntime(ParamsLibTestBase):

    def test_mock_runner(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        full = params_lib.expand_rounds(parsed)[1]["full_config"]

        def fake_adb(probe):
            return {"RESUME": "true", "uffd_mfill_order2": "1", "MEMORY_MB": "4096"}.get(probe["param"])

        results = params_lib.verify_runtime(full, parsed["probes"], fake_adb)
        self.assertEqual(len(results), 4)
        for item in results:
            self.assertEqual(len(item), 4)
        by_param = {p: (e, a, ok) for p, e, a, ok in results}
        self.assertEqual(by_param["RESUME"], ("false", "true", False))
        self.assertEqual(by_param["uffd_mfill_order2"], ("1", "1", True))
        self.assertEqual(by_param["MEMORY_MB"], ("4096", "4096", True))
        self.assertEqual(by_param["zram 大小"], ("8G", None, False))

    def test_runner_exception(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        full = params_lib.expand_rounds(parsed)[0]["full_config"]

        def boom(probe):
            raise RuntimeError("adb 掉线")

        results = params_lib.verify_runtime(full, parsed["probes"], boom)
        for _param, _expected, actual, ok in results:
            self.assertFalse(ok)
            self.assertTrue(actual.startswith("RUNNER_ERROR:"))
        self.assertIn("adb 掉线", self.toollog.read_text(encoding="utf-8"))

    def test_missing_param_in_config(self):
        parsed = params_lib.parse(self.write_params(PARAMS_TWO_ROUNDS))
        full = params_lib.expand_rounds(parsed)[0]["full_config"]
        probes = [{"param": "不存在的参数", "domain": "d", "check": "c", "owner": "o"}]
        results = params_lib.verify_runtime(full, probes, lambda probe: "x")
        self.assertIsNone(results[0][1])
        self.assertFalse(results[0][3])


class TestToollog(ParamsLibTestBase):

    def test_set_toollog_path_used(self):
        self.assertEqual(params_lib.toollog_path(), str(self.toollog))
        custom = self.results / "custom.log"
        params_lib.set_toollog_path(str(custom))
        self.assertEqual(params_lib.toollog_path(), str(custom))
        params_lib._log("INFO", "hello-toollog")
        self.assertIn("hello-toollog", custom.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

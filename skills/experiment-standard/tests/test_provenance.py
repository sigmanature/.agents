#!/usr/bin/env python3
"""test_provenance.py — D3 单测：provenance.py 溯源写入。

在临时 git 仓库测 working_tree / commit 两分支；无 kernel_tree 跳过 diff 字段。
全部用 stdlib（unittest），不碰真实数据、不依赖 D1/D2 交付物。
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")
sys.path.insert(0, LIB_DIR)
import provenance  # noqa: E402


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class TestProvenance(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="prov_d3_")
        self.round_dir = os.path.join(self.tmp, "rounds", "r1")
        os.makedirs(self.round_dir)
        self.gen = os.path.join(self.tmp, "gen.sh")
        with open(self.gen, "w") as f:
            f.write("#!/bin/sh\necho gen\n")
        self.params = os.path.join(self.tmp, "PARAMS.md")
        with open(self.params, "w") as f:
            f.write("# PARAMS.md\n| 参数 | 值 |\n")
        self.toollog = os.path.join(self.tmp, "toollog.log")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _init_repo(self):
        repo = os.path.join(self.tmp, "kernel")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "config", "user.email", "t@t"], check=True)
        subprocess.run(["git", "-C", repo, "config", "user.name", "t"], check=True)
        with open(os.path.join(repo, "file.c"), "w") as f:
            f.write("int x;\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "init commit"], check=True)
        return repo

    def _head(self, repo):
        r = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                           capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def test_no_kernel_tree_skips_diff_fields(self):
        out = provenance.write_provenance(self.round_dir, self.gen, self.params,
                                          kernel_tree=None, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertNotIn("diff", d)
        self.assertNotIn("kernel_commit", d)
        self.assertFalse(os.path.exists(os.path.join(self.round_dir, "kernel.diff")))
        self.assertEqual(out, os.path.join(self.round_dir, "provenance.json"))

    def test_working_tree_branch(self):
        repo = self._init_repo()
        head = self._head(repo)
        with open(os.path.join(repo, "file.c"), "w") as f:
            f.write("int x = 1;\n")
        out = provenance.write_provenance(self.round_dir, self.gen, self.params,
                                          kernel_tree=repo, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertEqual(d["diff"]["type"], "working_tree")
        self.assertEqual(d["diff"]["base_commit"], head)
        self.assertEqual(d["diff"]["file"], "kernel.diff")
        dp = os.path.join(self.round_dir, "kernel.diff")
        self.assertTrue(os.path.exists(dp))
        gd = subprocess.run(["git", "-C", repo, "diff"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(open(dp).read(), gd)
        self.assertEqual(d["kernel_commit"]["hash"], head)
        self.assertIn("kernel_commit", d)

    def test_committed_branch(self):
        repo = self._init_repo()
        with open(os.path.join(repo, "file.c"), "w") as f:
            f.write("int x = 99;\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "second commit"], check=True)
        head = self._head(repo)
        out = provenance.write_provenance(self.round_dir, self.gen, self.params,
                                          kernel_tree=repo, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertNotIn("diff", d)
        self.assertFalse(os.path.exists(os.path.join(self.round_dir, "kernel.diff")))
        self.assertEqual(d["kernel_commit"]["hash"], head)
        self.assertEqual(d["kernel_commit"]["message"], "second commit")

    def test_both_recorded_together(self):
        repo = self._init_repo()
        with open(os.path.join(repo, "file.c"), "w") as f:
            f.write("int x = 7;\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "committed once"], check=True)
        with open(os.path.join(repo, "file2.c"), "w") as f:
            f.write("int y;\n")
        out = provenance.write_provenance(self.round_dir, self.gen, self.params,
                                          kernel_tree=repo, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertEqual(d["diff"]["type"], "working_tree")
        self.assertEqual(d["diff"]["base_commit"], self._head(repo))
        self.assertEqual(d["kernel_commit"]["message"], "committed once")
        self.assertTrue(os.path.exists(os.path.join(self.round_dir, "kernel.diff")))

    def test_non_git_tree_skips_diff(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        out = provenance.write_provenance(self.round_dir, self.gen, self.params,
                                          kernel_tree=plain, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertNotIn("diff", d)
        self.assertNotIn("kernel_commit", d)

    def test_script_and_params_sha(self):
        out = provenance.write_provenance(self.round_dir, self.gen, self.params,
                                          kernel_tree=None, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertEqual(d["generator_script"]["path"], self.gen)
        self.assertEqual(d["generator_script"]["sha256"], _sha(self.gen))
        self.assertEqual(d["params_source"]["path"], self.params)
        self.assertEqual(d["params_source"]["sha256"], _sha(self.params))
        self.assertTrue(d["created_at"])
        if d["experiment_lib"] is not None:
            self.assertTrue(d["experiment_lib"]["sha256"])

    def test_missing_params_md_sha_none(self):
        out = provenance.write_provenance(self.round_dir, self.gen, os.path.join(self.tmp, "nope.md"),
                                          kernel_tree=None, toollog_path=self.toollog)
        d = json.load(open(out))
        self.assertEqual(d["params_source"]["path"], os.path.join(self.tmp, "nope.md"))
        self.assertIsNone(d["params_source"]["sha256"])

    def test_toollog_written(self):
        provenance.write_provenance(self.round_dir, self.gen, self.params,
                                    kernel_tree=None, toollog_path=self.toollog)
        self.assertTrue(os.path.exists(self.toollog))
        content = open(self.toollog).read()
        self.assertIn("write_provenance", content)
        self.assertIn("provenance.json", content)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    passed = result.testsRun - len(result.failures) - len(result.errors)
    failed = len(result.failures) + len(result.errors)
    print("PROV_RESULT pass=%d fail=%d" % (passed, failed))
    sys.exit(0 if failed == 0 else 1)

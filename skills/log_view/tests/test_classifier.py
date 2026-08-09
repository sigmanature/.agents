from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from registry_classify import classify, extract_experiment_path, guess_category, is_supported_file, should_skip  # noqa: E402
from registry_time import iso_from_ns, stat_birth_time_ns  # noqa: E402
from tests.test_support import WorkspaceMixin  # noqa: E402


class ClassifierTests(WorkspaceMixin, unittest.TestCase):
    def test_only_four_user_visible_types_and_markdown_is_document(self):
        paths = {
            "notes/summary.md": ("# summary\n", "document"),
            "runs/results.csv": ("name,value\na,1\n", "result"),
            "runs/values.tsv": ("name\tvalue\na\t1\n", "result"),
            "runs/run_manifest.json": ('{"run":"one"}\n', "config"),
            "logs/console.log": ("boot complete\n", "log"),
        }
        for relative, (content, expected_type) in paths.items():
            item = classify(self.write_file(relative, content), self.workspace)
            self.assertIsNotNone(item)
            self.assertEqual(item["file_type"], expected_type, relative)
        self.assertFalse(is_supported_file("vendor_boot.img"))
        self.assertFalse(is_supported_file("application.apk"))
        self.assertTrue(should_skip(Path("event_layer/log_registry.json"), 100))
        self.assertTrue(should_skip(Path("event_layer/log_registry.state.json"), 100))
        self.assertTrue(should_skip(Path("event_layer/log_registry.service.log"), 100))

    def test_skip_binary_artifacts_and_oversized_files(self):
        self.assertTrue(should_skip(Path(".worklog/tmp-soong-32g.swap"), 100))
        self.assertTrue(should_skip(Path(".worklog/exp/vendor_a.img"), 100))
        self.assertTrue(should_skip(Path(".worklog/exp/full_dump.bin"), 100))
        self.assertTrue(should_skip(Path(".worklog/exp/xzcat.tar.gz"), 100))
        self.assertTrue(should_skip(Path("runs/results.csv"), 600 * 1024 * 1024))
        self.assertFalse(should_skip(Path("runs/results.csv"), 4096))

    def test_worklog_experiment_path_and_categories_remain_intuitive(self):
        relative = ".worklog/mthp-cow/trials/run-1/cells/A/results.tsv"
        item = classify(self.write_file(relative, "metric\tvalue\nlatency\t3\n"), self.workspace)
        self.assertEqual(item["category"], "experiment")
        payload = item["experiment_path"]
        self.assertIn('"exp":"mthp-cow"', payload)
        self.assertIn('"trial":"run-1"', payload)
        self.assertIn('"cell":"A"', payload)
        self.assertEqual(guess_category(".worklog/general-note.md"), "worklog")
        self.assertEqual(guess_category(".worklog/exp/trials/run-a/unlabeled.csv"), "experiment")
        self.assertIn('"trial":"y"', extract_experiment_path(".worklog/x/trials/y/results.csv"))

    def test_time_contract_uses_trial_birth_and_source_mtime(self):
        output = self.write_file(".worklog/experiment-a/trials/run-1/results.csv", "metric,value\nlatency,7\n")
        original = output.stat()
        source_mtime_ns = original.st_mtime_ns - 5_000_000_000
        os.utime(output, ns=(original.st_atime_ns, source_mtime_ns))
        item = classify(output, self.workspace)
        self.assertIsNotNone(item)
        trial = output.parent
        trial_stat = trial.stat()
        self.assertEqual(item["created_at"], iso_from_ns(stat_birth_time_ns(trial, trial_stat)))
        self.assertEqual(item["updated_at"], iso_from_ns(source_mtime_ns))
        self.assertEqual(item["source_mtime_ns"], source_mtime_ns)
        self.assertNotEqual(item["created_at"], item["updated_at"])


if __name__ == "__main__":
    unittest.main()

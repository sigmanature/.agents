from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from registry_classify import classify, experiment_owner_directory, extract_experiment_path, guess_category, is_supported_file, should_skip  # noqa: E402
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

    # --- C10: rounds/ 与 trials/ 双段识别 ---

    def test_extract_rounds_directory(self):
        payload = extract_experiment_path(".worklog/mthp-cow/rounds/run-1/results.csv")
        self.assertIn('"exp":"mthp-cow"', payload)
        self.assertIn('"trial":"run-1"', payload)
        self.assertIn('"round":"run-1"', payload)

    def test_legacy_trials_still_recognized(self):
        payload = extract_experiment_path(".worklog/mthp-cow/trials/run-1/results.csv")
        self.assertIn('"trial":"run-1"', payload)
        self.assertIn('"round":"run-1"', payload)
        self.assertIn('"exp":"mthp-cow"', payload)

    def test_rounds_with_cells(self):
        payload = extract_experiment_path(".worklog/mthp-cow/rounds/run-1/cells/A/results.tsv")
        self.assertIn('"trial":"run-1"', payload)
        self.assertIn('"round":"run-1"', payload)
        self.assertIn('"cell":"A"', payload)
        self.assertIn('"file":"results.tsv"', payload)

    def test_owner_directory_rounds(self):
        output = self.write_file(".worklog/mthp-cow/rounds/run-1/results.csv", "metric,value\nlatency,7\n")
        owner = experiment_owner_directory(output)
        self.assertIsNotNone(owner)
        self.assertEqual(owner, self.workspace / ".worklog/mthp-cow/rounds/run-1")
        original = output.stat()
        source_mtime_ns = original.st_mtime_ns - 3_000_000_000
        os.utime(output, ns=(original.st_atime_ns, source_mtime_ns))
        item = classify(output, self.workspace)
        self.assertIsNotNone(item)
        owner_stat = owner.stat()
        self.assertEqual(item["created_at"], iso_from_ns(stat_birth_time_ns(owner, owner_stat)))
        self.assertEqual(item["updated_at"], iso_from_ns(source_mtime_ns))

    def test_guess_category_rounds(self):
        self.assertEqual(guess_category(".worklog/exp/rounds/run-a/unlabeled.csv"), "experiment")
        self.assertEqual(guess_category(".worklog/exp/trials/run-a/unlabeled.csv"), "experiment")
        self.assertEqual(guess_category(".worklog/general-note.md"), "worklog")

    def test_rounds_and_trials_both_present(self):
        round_file = self.write_file(".worklog/mthp-cow/rounds/run-1/results.csv", "metric,value\na,1\n")
        trial_file = self.write_file(".worklog/mthp-cow/trials/run-2/results.csv", "metric,value\nb,2\n")
        round_item = classify(round_file, self.workspace)
        trial_item = classify(trial_file, self.workspace)
        self.assertIn('"round":"run-1"', round_item["experiment_path"])
        self.assertIn('"round":"run-2"', trial_item["experiment_path"])
        self.assertIn('"trial":"run-1"', round_item["experiment_path"])
        self.assertIn('"trial":"run-2"', trial_item["experiment_path"])

    def test_owner_directory_legacy_trials_unchanged(self):
        output = self.write_file(".worklog/exp/trials/t1/results.csv", "metric,value\na,1\n")
        self.assertEqual(
            experiment_owner_directory(output),
            self.workspace / ".worklog/exp/trials/t1",
        )

    # --- C11: FAIL_SUMMARY / provenance 分类规则 ---

    def test_fail_summary_category(self):
        item = classify(self.write_file(".worklog/t/rounds/r1/FAIL_SUMMARY.md", "# FAIL\nstage crashed\n"), self.workspace)
        self.assertIsNotNone(item)
        self.assertEqual(item["category"], "fail_receipt")
        self.assertNotEqual(item["category"], "experiment")
        self.assertEqual(item["file_type"], "document")

    def test_provenance_category(self):
        item = classify(self.write_file(".worklog/t/rounds/r1/provenance.json", '{"generator":"x"}\n'), self.workspace)
        self.assertIsNotNone(item)
        self.assertEqual(item["category"], "provenance")
        self.assertEqual(item["file_type"], "config")

    def test_normal_summary_unaffected(self):
        item = classify(self.write_file(".worklog/t/rounds/r1/summary.md", "# ok\n"), self.workspace)
        self.assertIsNotNone(item)
        self.assertEqual(item["category"], "experiment")


if __name__ == "__main__":
    unittest.main()

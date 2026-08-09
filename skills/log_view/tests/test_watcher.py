from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import registry_scanner  # noqa: E402
from registry_scanner import RegistryWatcher  # noqa: E402
from registry_store import RegistryStore  # noqa: E402
from tests.test_support import WorkspaceMixin  # noqa: E402


class WatcherTests(WorkspaceMixin, unittest.TestCase):
    def test_stable_files_are_discovered_without_session_finalizer(self):
        output = self.write_file(".worklog/auto/trials/run-1/results.tsv", "metric\tvalue\nthroughput\t42\n")
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=2)
        first = watcher.scan_once()
        self.assertEqual(first.changed, 0, "first observation waits for file stability")
        second = watcher.scan_once()
        self.assertEqual(second.changed, 1)
        entry = store.get_by_path(".worklog/auto/trials/run-1/results.tsv")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["file_type"], "result")
        revision = store.revision()
        output.write_text("metric\tvalue\nthroughput\t43\n", encoding="utf-8")
        watcher.scan_once()
        changed = watcher.scan_once()
        self.assertEqual(changed.changed, 1)
        self.assertGreater(store.revision(), revision)

    def test_published_version_is_not_classified_or_upserted_again(self):
        self.write_file(".worklog/auto/trials/run-1/results.tsv", "metric\tvalue\nthroughput\t42\n")
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=2)
        with patch("registry_scanner.classify", wraps=registry_scanner.classify) as classify:
            watcher.scan_once()
            published = watcher.scan_once()
            revision = store.revision()
            repeated = watcher.scan_once()
        self.assertEqual(published.changed, 1)
        self.assertEqual(classify.call_count, 1)
        self.assertEqual(repeated.candidates, 0)
        self.assertEqual(repeated.changed, 0)
        self.assertEqual(store.revision(), revision)

    def test_deleted_candidate_is_not_upserted_after_long_scan(self):
        output = self.write_file(".worklog/auto/trials/run-1/watcher_probe.json", '{"probe": true}\n')
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=1)
        collect_candidates = watcher._stable_candidates

        def collect_then_delete(roots):
            files_seen, candidates = collect_candidates(roots)
            output.unlink()
            return files_seen, candidates

        watcher._stable_candidates = collect_then_delete  # type: ignore[method-assign]
        result = watcher.scan_once()
        self.assertEqual(result.changed, 0)
        self.assertIsNone(store.get_by_path(".worklog/auto/trials/run-1/watcher_probe.json"))

    def test_confirm_from_seen_completes_second_stability_pass_without_walk(self):
        self.write_file(".worklog/auto/trials/run-1/results.tsv", "metric\tvalue\nthroughput\t42\n")
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=2)
        first = watcher.scan_once()
        self.assertEqual(first.changed, 0)
        with patch("registry_scanner.iter_supported_files", side_effect=AssertionError("must not re-walk")) as walk:
            second = watcher.scan_once(confirm_from_seen=True)
        walk.assert_not_called()
        self.assertEqual(second.changed, 1)
        self.assertIsNotNone(store.get_by_path(".worklog/auto/trials/run-1/results.tsv"))

    def test_depth_pruning_skips_embedded_source_trees(self):
        deep = ".worklog/exp/trials/run/a/1/2/3/4/5/6/7/8/deep.txt"
        shallow = ".worklog/exp/trials/run/a/shallow.txt"
        self.write_file(deep, "deep\n")
        self.write_file(shallow, "shallow\n")
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=1)
        with patch("registry_scanner.SCAN_MAX_DEPTH", 8):
            result = watcher.scan_once()
        self.assertEqual(result.changed, 1)
        self.assertIsNotNone(store.get_by_path(".worklog/exp/trials/run/a/shallow.txt"))
        self.assertIsNone(store.get_by_path(deep))

    def test_deleted_source_file_removes_entry_after_reconcile(self):
        output = self.write_file(".worklog/auto/trials/run-1/results.tsv", "metric\tvalue\nthroughput\t42\n")
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=1)
        first = watcher.scan_once()
        self.assertEqual(first.changed, 1)
        self.assertIsNotNone(store.get_by_path(".worklog/auto/trials/run-1/results.tsv"))
        output.unlink()
        watcher.scan_once()
        self.assertIsNone(store.get_by_path(".worklog/auto/trials/run-1/results.tsv"))

    def test_entry_removed_when_file_moves_beyond_depth_prune(self):
        shallow = self.write_file(".worklog/exp/trials/run/a/shallow.txt", "keep\n")
        store = RegistryStore(self.workspace)
        watcher = RegistryWatcher(store, interval=0.2, stable_cycles=1)
        with patch("registry_scanner.SCAN_MAX_DEPTH", 8):
            watcher.scan_once()
        self.assertIsNotNone(store.get_by_path(".worklog/exp/trials/run/a/shallow.txt"))
        moved = self.workspace / ".worklog/exp/trials/run/a/1/2/3/4/5/6/7/8/deep.txt"
        moved.parent.mkdir(parents=True, exist_ok=True)
        shallow.rename(moved)
        with patch("registry_scanner.SCAN_MAX_DEPTH", 8):
            watcher.scan_once()
        # The entry points at the old path, which no longer exists; a registry
        # entry never follows a moved file.
        self.assertIsNone(store.get_by_path(".worklog/exp/trials/run/a/shallow.txt"))


if __name__ == "__main__":
    unittest.main()

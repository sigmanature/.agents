from __future__ import annotations

import json
import sqlite3
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from registry_classify import classify  # noqa: E402
from registry_store import RegistryStore  # noqa: E402
from tests.test_support import WorkspaceMixin  # noqa: E402


class RegistryStoreTests(WorkspaceMixin, unittest.TestCase):
    def test_wal_idempotent_upsert_and_revision_delta(self):
        store = RegistryStore(self.workspace)
        entry = {
            "path": ".worklog/demo/trials/t1/results.csv",
            "category": "experiment",
            "file_type": "result",
            "purpose": "结果表",
            "tags": ["auto"],
            "created_at": "2026-07-20T10:00:00",
            "updated_at": "2026-07-20T10:01:00",
            "size_bytes": 12,
        }
        first, changed = store.upsert(entry)
        self.assertTrue(changed)
        revision = store.revision()
        second, changed_again = store.upsert(entry)
        self.assertFalse(changed_again)
        self.assertEqual(first["id"], second["id"])
        self.assertNotIn("added_at", first)
        self.assertEqual(store.revision(), revision)
        delta = store.sync(0)
        self.assertEqual(delta["upserts"][0]["path"], entry["path"])
        self.assertNotIn("added_at", delta["upserts"][0])
        self.assertEqual(delta["deleted_ids"], [])
        self.assertTrue(store.remove(first["id"]))
        deleted = store.sync(revision)
        self.assertEqual(deleted["deleted_ids"], [first["id"]])
        self.assertEqual(store.journal_mode(), "wal")

    def test_v2_schema_migration_removes_added_at_without_losing_rows(self):
        database = self.workspace / "event_layer" / "log_registry.sqlite3"
        conn = sqlite3.connect(database)
        conn.executescript(
            """
            CREATE TABLE entries (
                id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, category TEXT NOT NULL,
                file_type TEXT NOT NULL, experiment_path TEXT NOT NULL, purpose TEXT NOT NULL,
                tags_json TEXT NOT NULL, added_at TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, size_bytes INTEGER NOT NULL, is_dir INTEGER NOT NULL,
                revision INTEGER NOT NULL
            );
            INSERT INTO entries VALUES (
                'old-row', '.worklog/old/trials/t1/results.csv', 'experiment', 'result',
                '{"exp":"old"}', '', '[]', '2026-07-01T00:00:00',
                '2026-07-01T00:00:00', '2026-07-01T00:01:00', 7, 0, 4
            );
            """
        )
        conn.commit()
        conn.close()
        store = RegistryStore(self.workspace)
        migrated = store.get("old-row")
        self.assertIsNotNone(migrated)
        self.assertEqual(migrated["revision"], 4)
        self.assertNotIn("added_at", migrated)
        connection = store._connect()
        try:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(entries)").fetchall()}
        finally:
            connection.close()
        self.assertNotIn("added_at", columns)
        self.assertIn("created_at", columns)
        self.assertIn("updated_at", columns)

    def test_time_backfill_corrects_existing_present_source_rows(self):
        source = self.write_file(".worklog/legacy/trials/t1/results.csv", "metric,value\nlatency,7\n")
        store = RegistryStore(self.workspace)
        stale, _ = store.upsert({
            "path": ".worklog/legacy/trials/t1/results.csv",
            "category": "experiment",
            "file_type": "result",
            "purpose": "保留人工用途",
            "tags": ["manual"],
            "created_at": "2000-01-01T00:00:00",
            "updated_at": "2000-01-01T00:00:00",
            "size_bytes": source.stat().st_size,
        })
        with store.transaction() as conn:
            store._meta_set(conn, "time_semantics_version", "0")
        repaired_store = RegistryStore(self.workspace)
        repaired = repaired_store.get(stale["id"])
        expected = classify(source, self.workspace)
        self.assertIsNotNone(repaired)
        self.assertIsNotNone(expected)
        self.assertEqual(repaired["created_at"], expected["created_at"])
        self.assertEqual(repaired["updated_at"], expected["updated_at"])
        self.assertEqual(repaired["purpose"], "保留人工用途")
        self.assertEqual(repaired["tags"], ["manual"])
        self.assertEqual(repaired_store.get_meta_value("time_semantics_version"), "1")

    def test_concurrent_writers_do_not_drop_entries(self):
        store = RegistryStore(self.workspace)
        failures = []

        def add(index: int):
            try:
                store.upsert({
                    "path": f".worklog/concurrent/trials/t1/value-{index:02d}.json",
                    "category": "experiment",
                    "file_type": "config",
                    "created_at": "2026-07-20T10:00:00",
                    "updated_at": "2026-07-20T10:00:00",
                    "size_bytes": index + 1,
                })
            except Exception as exc:  # pragma: no cover - assertion below reports it
                failures.append(exc)

        threads = [threading.Thread(target=add, args=(index,)) for index in range(24)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])
        self.assertEqual(len(store.all_entries()), 24)
        self.assertEqual(store.revision(), 24)

    def test_legacy_json_import_maps_markdown_and_json_without_artifacts(self):
        legacy = [
            {"id": "old-md", "path": ".worklog/exp/summary.md", "category": "experiment", "file_type": "log", "purpose": "旧摘要", "tags": [], "added_at": "2026-07-01T00:00:00", "created_at": "2026-07-01T00:00:00", "size_bytes": 2},
            {"id": "old-json", "path": ".worklog/exp/run_manifest.json", "category": "experiment", "file_type": "result", "purpose": "旧配置", "tags": [], "added_at": "2026-07-01T00:00:00", "created_at": "2026-07-01T00:00:00", "size_bytes": 2},
            {"id": "old-artifact", "path": "out/kernel.img", "category": "system", "file_type": "artifact", "purpose": "不应进入 v2", "tags": [], "added_at": "2026-07-01T00:00:00", "created_at": "2026-07-01T00:00:00", "size_bytes": 2},
        ]
        (self.workspace / "event_layer" / "log_registry.json").write_text(json.dumps(legacy), encoding="utf-8")
        store = RegistryStore(self.workspace)
        by_id = {entry["id"]: entry for entry in store.all_entries()}
        self.assertEqual(by_id["old-md"]["file_type"], "document")
        self.assertEqual(by_id["old-json"]["file_type"], "config")
        self.assertNotIn("added_at", by_id["old-md"])
        self.assertNotIn("old-artifact", by_id)

    def test_api_meta_uses_sql_aggregates_without_materialising_all_entries(self):
        store = RegistryStore(self.workspace)
        store.upsert({"path": ".worklog/meta/trials/a/result.csv", "category": "experiment", "file_type": "result", "created_at": "2026-07-20T10:00:00", "updated_at": "2026-07-20T10:00:00", "size_bytes": 10})
        store.upsert({"path": ".worklog/meta/trials/a/summary.md", "category": "experiment", "file_type": "document", "created_at": "2026-07-20T10:01:00", "updated_at": "2026-07-20T10:01:00", "size_bytes": 20})

        def forbidden_all_entries():
            raise AssertionError("api_meta must use SQL aggregates, not all_entries")

        store.all_entries = forbidden_all_entries  # type: ignore[method-assign]
        meta = store.api_meta()
        self.assertEqual(meta["total"], 2)
        self.assertEqual(meta["total_size"], 30)
        self.assertEqual(meta["categories"], {"experiment": 2})
        self.assertEqual(meta["file_types"]["result"], 1)
        self.assertEqual(meta["file_types"]["document"], 1)


if __name__ == "__main__":
    unittest.main()

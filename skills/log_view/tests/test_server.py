from __future__ import annotations

import json
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from registry_server import _hosts_for, close_server, create_server  # noqa: E402
from tests.test_support import WorkspaceMixin  # noqa: E402


class HostSelectionTests(unittest.TestCase):
    def test_specific_lan_ip_adds_loopback_listener(self):
        self.assertEqual(_hosts_for("192.168.1.10"), ["192.168.1.10", "127.0.0.1"])

    def test_all_interface_and_loopback_hosts_bind_single_listener(self):
        self.assertEqual(_hosts_for("0.0.0.0"), ["0.0.0.0"])
        self.assertEqual(_hosts_for("::"), ["::"])
        self.assertEqual(_hosts_for("127.0.0.1"), ["127.0.0.1"])
        self.assertEqual(_hosts_for("localhost"), ["localhost"])


class ServerTests(WorkspaceMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = create_server(self.workspace, "127.0.0.1", 0, watch=True, watch_interval=0.05)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        close_server(self.server)
        self.thread.join(timeout=3)
        super().tearDown()

    def fetch_json(self, path: str):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=3) as response:
            return json.loads(response.read().decode("utf-8"))

    def wait_for(self, predicate, timeout: float = 3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.05)
        self.fail("condition did not become true")

    def test_watcher_api_delta_and_download(self):
        path = self.write_file(".worklog/live/trials/run-a/initial.csv", "metric,value\nfirst,1\n")
        meta = self.wait_for(lambda: self.fetch_json("/api/meta") if self.fetch_json("/api/meta")["total"] == 1 else None)
        self.assertEqual(meta["file_types"]["result"], 1)
        baseline = meta["revision"]
        entry = self.fetch_json("/api/sync?since=0")["upserts"][0]
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/entries/{entry['id']}/download", timeout=3) as response:
            self.assertIn("attachment", response.headers["Content-Disposition"])
            self.assertEqual(response.read(), path.read_bytes())
        self.write_file(".worklog/live/trials/run-a/run_manifest.json", '{"status":"done"}\n')
        self.wait_for(lambda: self.fetch_json("/api/meta")["revision"] > baseline)
        delta = self.fetch_json(f"/api/sync?since={baseline}")
        self.assertEqual(delta["upserts"][0]["file_type"], "config")
        dashboard = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=3).read().decode("utf-8")
        self.assertIn("最近打开", dashboard)
        self.assertIn("⚙️ 配置", dashboard)
        self.assertNotIn('value="artifact"', dashboard)

    def test_watcher_publish_survives_continuous_api_meta_polling(self):
        self.write_file(".worklog/live/trials/run-a/initial.csv", "metric,value\nfirst,1\n")
        baseline = self.wait_for(lambda: self.fetch_json("/api/meta")["revision"] if self.fetch_json("/api/meta")["total"] == 1 else None)
        self.write_file(".worklog/live/trials/run-a/after_api_polling.json", '{"status":"late"}\n')
        deadline = time.monotonic() + 3.0
        observed = None
        # This is intentionally faster than the dashboard's 1 Hz poll. Before
        # the runtime-event filter, each SQLite WAL event reset stability and
        # this loop prevented the new source file from ever publishing.
        while time.monotonic() < deadline:
            meta = self.fetch_json("/api/meta")
            if meta["revision"] > baseline:
                observed = meta
                break
            time.sleep(0.05)
        self.assertIsNotNone(observed, "API metadata polling must not starve watcher publication")
        delta = self.fetch_json(f"/api/sync?since={baseline}")
        self.assertTrue(any(entry["path"].endswith("after_api_polling.json") for entry in delta["upserts"]))


if __name__ == "__main__":
    unittest.main()

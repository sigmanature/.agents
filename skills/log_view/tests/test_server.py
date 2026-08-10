from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from registry_server import TAIL_MAX_BYTES, _hosts_for, close_server, create_server  # noqa: E402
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


class DashboardEnhancementTests(WorkspaceMixin, unittest.TestCase):
    """C12–C15 API tests (D6 实施). Server runs without watcher to keep
    these independent from inotify-dependent environment behavior."""

    def setUp(self):
        super().setUp()
        self.server = create_server(self.workspace, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        close_server(self.server)
        self.thread.join(timeout=3)
        super().tearDown()

    def request(self, method: str, path: str, body: bytes | None = None):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"raw": raw}
            return exc.code, payload

    def wait_for(self, predicate, timeout: float = 3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.05)
        self.fail("condition did not become true")

    # ---- C12 /api/running ----

    def test_running_fresh_and_whitelist(self):
        self.write_file(
            ".worklog/t/rounds/baseline/progress.json",
            '{"round":"baseline","phase":"workload","percent":63,"eta":"12:30:00","updated_at":"2026-08-09T10:00:00","active_logs":[".worklog/t/rounds/baseline/logs/driver.log"],"secret_field":"drop-me"}',
        )
        status, data = self.request("GET", "/api/running")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["fresh"]), 1)
        self.assertEqual(data["fresh"][0]["topic"], "t")
        self.assertEqual(data["fresh"][0]["round"], "baseline")
        self.assertEqual(data["fresh"][0]["progress"]["percent"], 63)
        self.assertNotIn("secret_field", data["fresh"][0]["progress"])

    def test_running_stale_via_utime(self):
        path = self.write_file(".worklog/t/rounds/baseline/progress.json", '{"round":"baseline","phase":"workload","percent":10}')
        old = time.time() - 3600
        os.utime(path, (old, old))
        _, data = self.request("GET", "/api/running")
        self.assertEqual(data["fresh"], [])
        self.assertEqual(len(data["stale"]), 1)
        self.assertEqual(data["stale"][0]["round"], "baseline")

    def test_running_fresh_param_injection(self):
        path = self.write_file(".worklog/t/rounds/baseline/progress.json", '{"round":"baseline","phase":"workload","percent":10}')
        now = time.time()
        os.utime(path, (now - 120, now - 120))
        _, wide = self.request("GET", "/api/running?fresh=300")
        self.assertEqual(len(wide["fresh"]), 1)
        _, narrow = self.request("GET", "/api/running?fresh=60")
        self.assertEqual(narrow["fresh"], [])
        self.assertEqual(len(narrow["stale"]), 1)

    def test_running_broken_json_does_not_break_others(self):
        self.write_file(".worklog/t/rounds/good/progress.json", '{"round":"good","phase":"workload","percent":42}')
        self.write_file(".worklog/t/rounds/bad/progress.json", "{not valid json")
        _, data = self.request("GET", "/api/running")
        self.assertEqual(len(data["fresh"]), 1)
        self.assertEqual(len(data["broken"]), 1)
        self.assertIn("json decode failed", data["broken"][0]["error"])
        self.assertIn("bad/progress.json", data["broken"][0]["path"])

    def test_running_ignores_non_rounds_progress_files(self):
        self.write_file(".worklog/t/rounds/ok/progress.json", '{"round":"ok"}')
        self.write_file("progress.json", '{"round":"root"}')
        self.write_file(".worklog/top/progress.json", '{"round":"topic-top"}')
        self.write_file(".worklog/top/rounds/x/sub/progress.json", '{"round":"too-deep"}')
        _, data = self.request("GET", "/api/running")
        self.assertEqual(len(data["fresh"]), 1)
        self.assertEqual(data["fresh"][0]["round"], "ok")

    def test_running_empty_workspace(self):
        _, data = self.request("GET", "/api/running")
        self.assertEqual(data, {"fresh": [], "stale": [], "broken": []})

    # ---- C13 /api/tail/sources + /api/tail ----

    def test_tail_sources_listing(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "line1\nline2\n")
        self.write_file(".worklog/t/rounds/baseline/logs/launch.log", "boot\n")
        self.write_file(
            ".worklog/t/rounds/baseline/log_paths.json",
            '{"run_dir":".worklog/t/rounds/baseline","logs":{"driver":".worklog/t/rounds/baseline/logs/driver.log","launch":".worklog/t/rounds/baseline/logs/launch.log"}}',
        )
        _, data = self.request("GET", "/api/tail/sources")
        self.assertEqual(len(data["sources"]), 1)
        source = data["sources"][0]
        self.assertEqual(source["topic"], "t")
        self.assertEqual(source["round"], "baseline")
        logs = {item["label"]: item for item in source["logs"]}
        self.assertEqual(logs["driver"]["path"], ".worklog/t/rounds/baseline/logs/driver.log")
        self.assertEqual(logs["driver"]["size_bytes"], 12)
        self.assertEqual(logs["launch"]["size_bytes"], 5)

    def test_tail_sources_broken_does_not_break_others(self):
        self.write_file(".worklog/t/rounds/ok/logs/driver.log", "ok\n")
        self.write_file(".worklog/t/rounds/ok/log_paths.json", '{"logs":{"driver":".worklog/t/rounds/ok/logs/driver.log"}}')
        self.write_file(".worklog/t/rounds/bad/log_paths.json", "{broken")
        _, data = self.request("GET", "/api/tail/sources")
        self.assertEqual(len(data["sources"]), 1)
        self.assertEqual(len(data["broken"]), 1)
        self.assertIn("json decode failed", data["broken"][0]["error"])

    def test_tail_sources_ignores_out_of_workspace_logs(self):
        self.write_file(".worklog/t/rounds/ok/logs/driver.log", "ok\n")
        self.write_file(
            ".worklog/t/rounds/ok/log_paths.json",
            '{"logs":{"driver":".worklog/t/rounds/ok/logs/driver.log","outside":"/etc/passwd"}}',
        )
        _, data = self.request("GET", "/api/tail/sources")
        labels = [item["label"] for item in data["sources"][0]["logs"]]
        self.assertEqual(labels, ["driver"])

    def test_tail_incremental_read_and_append(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "abcdefghij")
        path = ".worklog/t/rounds/baseline/logs/driver.log"
        status, data = self.request("GET", f"/api/tail?file={path}&from=0&limit=8")
        self.assertEqual(status, 200)
        self.assertEqual(data["chunk"], "abcdefgh")
        self.assertEqual(data["offset"], 8)
        self.assertFalse(data["eof"])
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "abcdefghijklmn")
        _, data = self.request("GET", f"/api/tail?file={path}&from=8&limit=65536")
        self.assertEqual(data["chunk"], "ijklmn")
        self.assertEqual(data["offset"], 14)
        self.assertTrue(data["eof"])

    def test_tail_eof_at_end(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "hello")
        path = ".worklog/t/rounds/baseline/logs/driver.log"
        _, data = self.request("GET", f"/api/tail?file={path}&from=5")
        self.assertTrue(data["eof"])
        self.assertEqual(data["chunk"], "")

    def test_tail_forbidden_escapes(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "hello")
        for escape in ("../test_server.py", "..%2F..%2Fetc%2Fpasswd", "/etc/passwd"):
            status, data = self.request("GET", f"/api/tail?file={escape}")
            self.assertEqual(status, 403, escape)
            self.assertEqual(data["error"], "forbidden")

    def test_tail_too_large_sparse_file(self):
        path = self.write_file(".worklog/t/rounds/big/logs/huge.log", "x")
        with path.open("r+b") as handle:
            handle.seek(51 * 1024 * 1024)
            handle.write(b"\0")
        status, data = self.request("GET", "/api/tail?file=.worklog/t/rounds/big/logs/huge.log")
        self.assertEqual(status, 413)
        self.assertEqual(data["error"], "too_large")
        self.assertGreater(data["size_bytes"], TAIL_MAX_BYTES)
        self.assertEqual(data["max_bytes"], TAIL_MAX_BYTES)

    def test_tail_not_found(self):
        status, data = self.request("GET", "/api/tail?file=.worklog/t/rounds/none/logs/x.log")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "not found")

    def test_tail_limit_clamped_to_256kb(self):
        path = self.write_file(".worklog/t/rounds/big/logs/med.log", "a" * (300 * 1024))
        _, data = self.request("GET", f"/api/tail?file=.worklog/t/rounds/big/logs/med.log&from=0&limit=1048576")
        self.assertLessEqual(len(data["chunk"]), 256 * 1024)

    # ---- C14 /api/open ----

    def test_open_no_editor_config(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "hello")
        status, data = self.request("GET", "/api/open?file=.worklog/t/rounds/baseline/logs/driver.log")
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("未配置编辑器", data["error"])

    def test_open_success_with_pid(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "hello")
        self.write_file("event_layer/editor_config.json", json.dumps({"editor_command": ["/bin/true", "{file}"]}))
        status, data = self.request("GET", "/api/open?file=.worklog/t/rounds/baseline/logs/driver.log")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("pid", data)
        os.kill(data["pid"], 0)

    def test_open_missing_editor(self):
        self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "hello")
        self.write_file("event_layer/editor_config.json", json.dumps({"editor_command": ["/nonexistent-editor-xyz", "{file}"]}))
        _, data = self.request("GET", "/api/open?file=.worklog/t/rounds/baseline/logs/driver.log")
        self.assertFalse(data["ok"])
        self.assertIn("编辑器不可用", data["error"])

    def test_open_forbidden_path(self):
        self.write_file("event_layer/editor_config.json", json.dumps({"editor_command": ["/bin/true", "{file}"]}))
        status, data = self.request("GET", "/api/open?file=../test_server.py")
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("forbidden", data["error"])

    def test_open_no_shell_interpretation(self):
        script = self.write_file("capture_argv.py", 'import sys\nwith open(sys.argv[0] + ".argv.txt", "w") as h:\n    h.write("\\n".join(sys.argv[1:]))\n')
        target = self.write_file(".worklog/t/rounds/baseline/logs/driver.log", "hello")
        self.write_file(
            "event_layer/editor_config.json",
            json.dumps({"editor_command": [sys.executable, str(script), "{file}", "a; echo pwned"]}),
        )
        _, data = self.request("GET", "/api/open?file=.worklog/t/rounds/baseline/logs/driver.log")
        self.assertTrue(data["ok"], data)
        argv_path = Path(str(script) + ".argv.txt")
        self.wait_for(lambda: argv_path.exists())
        args = argv_path.read_text(encoding="utf-8").split("\n")
        self.assertEqual(args, [str(target), "a; echo pwned"])

    def test_open_missing_file(self):
        self.write_file("event_layer/editor_config.json", json.dumps({"editor_command": ["/bin/true", "{file}"]}))
        _, data = self.request("GET", "/api/open?file=.worklog/t/rounds/none/logs/x.log")
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "not found")

    # ---- C15 /api/editor-config ----

    def test_editor_config_get_default_empty(self):
        status, data = self.request("GET", "/api/editor-config")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"editor_command": []})

    def test_editor_config_post_then_get(self):
        status, data = self.request("POST", "/api/editor-config", body=json.dumps({"editor_command": ["code", "-r", "{file}"]}).encode())
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        config_path = self.workspace / "event_layer" / "editor_config.json"
        self.assertTrue(config_path.is_file())
        stored = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["editor_command"], ["code", "-r", "{file}"])
        self.assertIn("updated_at", stored)
        status, data = self.request("GET", "/api/editor-config")
        self.assertEqual(status, 200)
        self.assertEqual(data["editor_command"], ["code", "-r", "{file}"])

    def test_editor_config_invalid_json(self):
        status, data = self.request("POST", "/api/editor-config", body=b"not json")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "invalid json")

    def test_editor_config_validation_rules(self):
        cases = [
            (json.dumps({"editor_command": "code"}).encode(), "非空数组"),
            (json.dumps({"editor_command": []}).encode(), "非空数组"),
            (json.dumps({"editor_command": ["code", "-r"]}).encode(), "{file} 占位符"),
            (json.dumps({"editor_command": ["code", "{file}", "-r", "{file}"]}).encode(), "{file} 占位符"),
            (json.dumps({"editor_command": ["{file}"]}).encode(), "程序名"),
            (json.dumps({"editor_command": [1, "{file}"]}).encode(), "字符串"),
            (json.dumps({"editor_command": None}).encode(), "非空数组"),
        ]
        for body, reason in cases:
            status, data = self.request("POST", "/api/editor-config", body=body)
            self.assertEqual(status, 400, body)
            self.assertFalse(data["ok"])
            self.assertIn(reason, data["error"])

    def test_editor_config_get_idempotent(self):
        self.request("POST", "/api/editor-config", body=json.dumps({"editor_command": ["code", "{file}"]}).encode())
        _, first = self.request("GET", "/api/editor-config")
        _, second = self.request("GET", "/api/editor-config")
        self.assertEqual(first, second)
        self.assertEqual(first["editor_command"], ["code", "{file}"])

    def test_editor_config_atomic_write_no_tmp(self):
        self.request("POST", "/api/editor-config", body=json.dumps({"editor_command": ["code", "{file}"]}).encode())
        self.assertFalse((self.workspace / "event_layer" / "editor_config.json.tmp").exists())

    def test_editor_config_corrupt_file_get_500(self):
        self.write_file("event_layer/editor_config.json", "{corrupt!!!")
        status, data = self.request("GET", "/api/editor-config")
        self.assertEqual(status, 500)
        self.assertIn("配置损坏", data["error"])

    def test_editor_config_toollog_written(self):
        self.request("POST", "/api/editor-config", body=json.dumps({"editor_command": ["code", "{file}"]}).encode())
        log_path = self.workspace / "event_layer" / "toollog" / "registry_server.log"
        self.assertTrue(log_path.is_file())
        content = log_path.read_text(encoding="utf-8")
        self.assertIn("POST editor-config ok", content)
        self.request("GET", "/api/editor-config")
        self.assertIn("GET editor-config ok", log_path.read_text(encoding="utf-8"))

    # ---- 回归 ----

    def test_dashboard_injects_taill_max_same_source(self):
        html = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=3).read().decode("utf-8")
        self.assertNotIn("__TAIL_MAX__", html)
        self.assertIn(f"TAIL_MAX={TAIL_MAX_BYTES}", html)

    def test_files_download_works_after_tail_413(self):
        path = self.write_file(".worklog/t/rounds/big/logs/huge.log", "x")
        with path.open("r+b") as handle:
            handle.seek(51 * 1024 * 1024)
            handle.write(b"\0")
        status, data = self.request("GET", "/api/tail?file=.worklog/t/rounds/big/logs/huge.log")
        self.assertEqual(status, 413)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/files/.worklog/t/rounds/big/logs/huge.log", timeout=3) as response:
            self.assertEqual(response.status, 200)
        self.write_file(".worklog/t/rounds/big/logs/small.log", "tiny")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/files/.worklog/t/rounds/big/logs/small.log", timeout=3) as response:
            self.assertEqual(response.read(), b"tiny")


if __name__ == "__main__":
    unittest.main()
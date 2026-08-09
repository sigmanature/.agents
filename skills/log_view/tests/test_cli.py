from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import registry_cli  # noqa: E402
from tests.test_support import WorkspaceMixin  # noqa: E402


class CliLifecycleTests(WorkspaceMixin, unittest.TestCase):
    def _run(self, *arguments: str) -> str:
        output = io.StringIO()
        with patch.object(sys, "argv", ["log_registry.py", "--workspace", str(self.workspace), *arguments]), contextlib.redirect_stdout(output):
            registry_cli.main()
        return output.getvalue()

    def test_status_does_not_open_or_migrate_store(self):
        with patch("registry_cli.RegistryStore") as store, patch("registry_cli.service_status", return_value={"running": True, "healthy": True}):
            output = self._run("--status")
        store.assert_not_called()
        self.assertIn('"running": true', output)

    def test_stop_does_not_open_or_migrate_store(self):
        with patch("registry_cli.RegistryStore") as store, patch("registry_cli.stop_daemon", return_value={"stopped": True, "pid": 123}):
            output = self._run("--stop")
        store.assert_not_called()
        self.assertIn('"stopped": true', output)

    def test_dashboard_url_uses_bound_host_from_state(self):
        state_dir = self.workspace / "event_layer"
        state_dir.mkdir(parents=True, exist_ok=True)
        state_file = state_dir / "log_registry.state.json"
        state_file.write_text('{"host": "192.168.1.50"}', encoding="utf-8")
        self.assertEqual(registry_cli.dashboard_url(self.workspace, 8765), "http://192.168.1.50:8765/")
        state_file.write_text('{"host": "0.0.0.0"}', encoding="utf-8")
        self.assertEqual(registry_cli.dashboard_url(self.workspace, 8765), "http://127.0.0.1:8765/")
        state_file.unlink()
        self.assertEqual(registry_cli.dashboard_url(self.workspace, 8765), "http://127.0.0.1:8765/")


if __name__ == "__main__":
    unittest.main()

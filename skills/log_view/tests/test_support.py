from __future__ import annotations

import tempfile
from pathlib import Path


class WorkspaceMixin:
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="log-registry-test-")
        self.workspace = Path(self._temporary.name)
        (self.workspace / "event_layer").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._temporary.cleanup()

    def write_file(self, relative: str, content: str) -> Path:
        path = self.workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

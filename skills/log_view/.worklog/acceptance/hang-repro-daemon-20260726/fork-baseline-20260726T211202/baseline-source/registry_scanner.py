"""Directory discovery, idempotent scan, and independent polling watcher."""

from __future__ import annotations

import os
import stat as stat_module
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

from registry_classify import SCAN_SUFFIXES, classify
from registry_store import RegistryStore

_SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".cache", ".codex", ".claude", ".agents",
    "out", "build", "dist", "target", ".gradle",
}


def source_dirs_path(workspace: Path) -> Path:
    return workspace / "event_layer" / "log_source_dirs.txt"


def load_source_dirs(workspace: Path) -> list[str]:
    path = source_dirs_path(workspace)
    if not path.exists():
        return []
    try:
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    except OSError:
        return []


def save_source_dirs(workspace: Path, dirs: Iterable[str]) -> None:
    path = source_dirs_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = list(dict.fromkeys(str(item).strip() for item in dirs if str(item).strip()))
    path.write_text("\n".join(normalized) + ("\n" if normalized else ""), encoding="utf-8")


def resolve_source(workspace: Path, raw: str) -> Path:
    candidate = Path(raw).expanduser()
    return candidate.resolve() if candidate.is_absolute() else (workspace / candidate).resolve()


def relative_source(workspace: Path, path: str | Path) -> str:
    resolved = Path(path).expanduser().resolve()
    try:
        return str(resolved.relative_to(workspace.resolve())).replace("\\", "/")
    except ValueError:
        return str(resolved)


def discover_worklog_dirs(workspace: Path) -> list[Path]:
    """Find local worklogs without recursively traversing huge source checkouts."""
    roots: list[Path] = []
    direct = workspace / ".worklog"
    if direct.is_dir():
        roots.append(direct.resolve())
    try:
        children = list(workspace.iterdir())
    except OSError:
        children = []
    for child in children:
        if not child.is_dir() or child.name.startswith(".") or child.name in _SKIP_DIRS:
            continue
        candidate = child / ".worklog"
        if candidate.is_dir():
            roots.append(candidate.resolve())
    return list(dict.fromkeys(roots))


def scan_roots(workspace: Path, *, include_event_layer: bool = True) -> list[Path]:
    roots = discover_worklog_dirs(workspace)
    if include_event_layer and (workspace / "event_layer").is_dir():
        roots.append((workspace / "event_layer").resolve())
    for raw in load_source_dirs(workspace):
        resolved = resolve_source(workspace, raw)
        if resolved.is_dir():
            roots.append(resolved)
    return list(dict.fromkeys(roots))


def iter_supported_files(root: Path) -> Iterator[Path]:
    """Walk only directories registered for registry discovery."""
    if not root.is_dir():
        return
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [name for name in dirs if name not in _SKIP_DIRS and not name.startswith(".")]
        for name in files:
            if Path(name).suffix.lower() in SCAN_SUFFIXES:
                yield Path(current) / name


@dataclass(frozen=True)
class ScanResult:
    roots: int
    files_seen: int
    candidates: int
    changed: int


def scan_workspace(store: RegistryStore, *, roots: Optional[Iterable[Path]] = None) -> ScanResult:
    workspace = store.workspace
    active_roots = list(roots) if roots is not None else scan_roots(workspace)
    candidates = []
    files_seen = 0
    for root in active_roots:
        for path in iter_supported_files(root):
            files_seen += 1
            item = classify(path, workspace)
            if item:
                candidates.append(item)
    _, changed = store.upsert_many(candidates) if candidates else ([], 0)
    return ScanResult(len(active_roots), files_seen, len(candidates), changed)


class RegistryWatcher:
    """Portable polling watcher.

    The watcher deliberately observes only configured output/worklog roots.  A
    file must remain unchanged across two polls before it is indexed, avoiding
    half-written CSV/JSON records while keeping live experiment output visible
    without any AI-session finalisation hook.
    """

    def __init__(self, store: RegistryStore, *, interval: float = 1.0, stable_cycles: int = 2) -> None:
        self.store = store
        self.interval = max(0.05, float(interval))
        self.stable_cycles = max(1, int(stable_cycles))
        self._seen: dict[str, tuple[int, int, int]] = {}
        self._lock = threading.Lock()

    def _stable_candidates(self, roots: Iterable[Path]) -> tuple[int, list[dict]]:
        workspace = self.store.workspace
        candidates: list[dict] = []
        files_seen = 0
        active: set[str] = set()
        for root in roots:
            for path in iter_supported_files(root):
                files_seen += 1
                try:
                    stat = path.stat()
                except OSError:
                    continue
                key = str(path.resolve())
                active.add(key)
                signature = (int(stat.st_mtime_ns), int(stat.st_size))
                previous = self._seen.get(key)
                cycles = previous[2] + 1 if previous and previous[:2] == signature else 1
                self._seen[key] = (signature[0], signature[1], cycles)
                if cycles < self.stable_cycles:
                    continue
                item = classify(path, workspace)
                if item:
                    candidates.append(item)
        self._seen = {key: value for key, value in self._seen.items() if key in active}
        return files_seen, candidates

    def _candidate_is_current(self, item: dict) -> bool:
        """Require a still-present, unchanged regular file at upsert time.

        A large workspace can take longer to walk than the polling interval.
        A path may therefore be deleted or rewritten after it was classified
        but before the one batched SQLite upsert begins.  Do not resurrect the
        stale snapshot; a later stable poll will handle a current file.
        """
        raw_path = Path(str(item.get("path") or ""))
        source_path = raw_path if raw_path.is_absolute() else self.store.workspace / raw_path
        try:
            current = source_path.stat()
            source_updated_at = int(item.get("source_updated_at", -1))
            size_bytes = int(item.get("size_bytes", -1))
        except (OSError, TypeError, ValueError):
            return False
        return (
            stat_module.S_ISREG(current.st_mode)
            and int(current.st_mtime_ns) == source_updated_at
            and int(current.st_size) == size_bytes
        )

    def scan_once(self) -> ScanResult:
        with self._lock:
            roots = scan_roots(self.store.workspace)
            files_seen, candidates = self._stable_candidates(roots)
            candidates = [item for item in candidates if self._candidate_is_current(item)]
            _, changed = self.store.upsert_many(candidates) if candidates else ([], 0)
            return ScanResult(len(roots), files_seen, len(candidates), changed)

    def run(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            try:
                self.scan_once()
            except Exception:
                # A watcher must keep serving other workspaces even when one
                # transient file disappears mid-scan.  HTTP health remains up.
                pass
            stop_event.wait(self.interval)

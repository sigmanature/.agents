"""Directory discovery, stable version indexing, and portable watcher support.

The watcher keeps ``mtime_ns + size`` strictly as an internal source-version
signature.  Once a stable version is indexed it is not classified or written
to SQLite again; user-facing source times live in entry metadata instead.
"""

from __future__ import annotations

import ctypes
import errno
import os
import select
import stat as stat_module
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

from registry_classify import SCAN_SKIP_PATTERNS, SCAN_SUFFIXES, classify
from registry_store import RegistryStore

_SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".cache", ".codex", ".claude", ".agents",
    "out", "build", "dist", "target", ".gradle",
}

# Worklog trees are at most .worklog/<exp>/trials/<trial>/cells/<cell>/logs
# (~7 levels). Source/build trees embedded in experiments are 15-30 levels
# deep and are never registry content; pruning at this depth keeps both the
# scan walk and the inotify watch tree bounded to real experiment output.
SCAN_MAX_DEPTH = 10
# When the per-user inotify watch quota is exhausted (ENOSPC), change
# detection cannot rely on events; fall back to full scans this often.
_LIMIT_FALLBACK_INTERVAL = 30.0


def _depth_from_root(path: Path, root: Path) -> int:
    try:
        return len(path.relative_to(root).parts)
    except ValueError:
        return 0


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


def _is_dir_accessible(path: Path) -> bool:
    """stat without crashing on permission-denied entries (e.g. lost+found)."""
    try:
        return path.is_dir()
    except OSError:
        return False


def discover_worklog_dirs(workspace: Path) -> list[Path]:
    """Find local worklogs without recursively traversing huge source checkouts."""
    roots: list[Path] = []
    direct = workspace / ".worklog"
    if _is_dir_accessible(direct):
        roots.append(direct.resolve())
    try:
        children = list(workspace.iterdir())
    except OSError:
        children = []
    for child in children:
        if not _is_dir_accessible(child) or child.name.startswith(".") or child.name in _SKIP_DIRS:
            continue
        candidate = child / ".worklog"
        if _is_dir_accessible(candidate):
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
        if _depth_from_root(Path(current), root) >= SCAN_MAX_DEPTH:
            dirs[:] = []
        for name in files:
            if Path(name).suffix.lower() in SCAN_SUFFIXES:
                yield Path(current) / name


@dataclass(frozen=True)
class ScanResult:
    roots: int
    files_seen: int
    candidates: int
    changed: int


@dataclass
class _SeenVersion:
    signature: tuple[int, int]
    stable_cycles: int
    indexed_signature: Optional[tuple[int, int]] = None


def scan_workspace(store: RegistryStore, *, roots: Optional[Iterable[Path]] = None) -> ScanResult:
    """Manual full scan used only by the ``refresh`` command and ``/_refresh``.

    Normal daemon discovery uses RegistryWatcher events plus reconciliation;
    this preserved helper intentionally retains the existing manual API.
    """
    active_roots = list(roots) if roots is not None else scan_roots(store.workspace)
    candidates: list[dict] = []
    files_seen = 0
    for root in active_roots:
        root_start = time.monotonic()
        root_seen = 0
        print(f"[scan-root] start {root}", flush=True)
        for path in iter_supported_files(root):
            files_seen += 1
            root_seen += 1
            if files_seen % 5000 == 0:
                print(f"[scan-progress] files_seen={files_seen} root={root}", flush=True)
            item = classify(path, store.workspace)
            if item:
                candidates.append(item)
        print(f"[scan-root] done {root} files={root_seen} elapsed={time.monotonic() - root_start:.1f}s", flush=True)
    print(f"[scan] candidates={len(candidates)} files_seen={files_seen}", flush=True)
    upsert_start = time.monotonic()
    _stored, changed = store.upsert_many(candidates) if candidates else ([], 0)
    print(f"[scan] upserted={len(_stored)} changed={changed} elapsed={time.monotonic() - upsert_start:.1f}s", flush=True)
    return ScanResult(len(active_roots), files_seen, len(candidates), changed)


class _LinuxInotify:
    """Minimal recursive inotify adapter; unavailable platforms use polling."""

    _EVENT = struct.Struct("iIII")
    _IN_ACCESS = 0x00000001
    _IN_MODIFY = 0x00000002
    _IN_ATTRIB = 0x00000004
    _IN_CLOSE_WRITE = 0x00000008
    _IN_MOVED_FROM = 0x00000040
    _IN_MOVED_TO = 0x00000080
    _IN_CREATE = 0x00000100
    _IN_DELETE = 0x00000200
    _IN_DELETE_SELF = 0x00000400
    _IN_MOVE_SELF = 0x00000800
    _IN_IGNORED = 0x00008000
    _IN_Q_OVERFLOW = 0x00004000
    _IN_ISDIR = 0x40000000
    _IN_ONLYDIR = 0x01000000
    _MASK = _IN_MODIFY | _IN_ATTRIB | _IN_CLOSE_WRITE | _IN_MOVED_FROM | _IN_MOVED_TO | _IN_CREATE | _IN_DELETE | _IN_DELETE_SELF | _IN_MOVE_SELF | _IN_ONLYDIR

    def __init__(self) -> None:
        self._fd: Optional[int] = None
        self._libc = None
        self._by_watch: dict[int, Path] = {}
        self._by_path: dict[Path, int] = {}
        # True when inotify_add_watch failed with ENOSPC: the workspace tree
        # has more directories than max_user_watches, so deep dirs are not
        # watched and change detection must fall back to periodic full scans.
        self.limit_exceeded = False
        self._last_errno = 0
        if os.name != "posix":
            return
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            init = libc.inotify_init1
            init.argtypes = [ctypes.c_int]
            init.restype = ctypes.c_int
            fd = int(init(os.O_NONBLOCK | os.O_CLOEXEC))
            if fd < 0:
                return
            add = libc.inotify_add_watch
            add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
            add.restype = ctypes.c_int
            self._fd = fd
            self._libc = libc
        except (AttributeError, OSError):
            self.close()

    @property
    def available(self) -> bool:
        return self._fd is not None and self._libc is not None

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
        self._fd = None
        self._by_watch.clear()
        self._by_path.clear()

    def add_tree(self, root: Path) -> int:
        """Register watches for a tree; returns the number of failed dirs."""
        if not self.available or not root.is_dir():
            return 0
        watched = 0
        failed = 0
        for current, dirs, _files in os.walk(root, followlinks=False):
            dirs[:] = [name for name in dirs if name not in _SKIP_DIRS and not name.startswith(".")]
            if _depth_from_root(Path(current), root) >= SCAN_MAX_DEPTH:
                dirs[:] = []
            watched += 1
            if not self.add_dir(Path(current)):
                failed += 1
            if watched % 2000 == 0:
                print(f"[watcher-watch] dirs={watched} failed={failed} root={root}", flush=True)
        if failed:
            print(f"[watcher-watch] done dirs={watched} failed={failed} root={root} errno={self._last_errno} ({os.strerror(self._last_errno)})", flush=True)
        else:
            print(f"[watcher-watch] done dirs={watched} root={root}", flush=True)
        return failed

    def add_dir(self, directory: Path) -> bool:
        """Register one directory watch; returns False on failure.

        ctypes functions do not raise OSError: inotify_add_watch returns -1 and
        sets errno. Failures must be checked explicitly so a quota-exhausted
        watcher is visible instead of silently blind.
        """
        if not self.available:
            return False
        try:
            resolved = directory.resolve()
        except OSError:
            return False
        if resolved in self._by_path:
            return True
        try:
            watch = int(self._libc.inotify_add_watch(self._fd, os.fsencode(resolved), self._MASK))  # type: ignore[union-attr]
        except AttributeError:
            return False
        if watch < 0:
            self._last_errno = ctypes.get_errno()
            if self._last_errno == errno.ENOSPC:
                self.limit_exceeded = True
            return False
        self._by_watch[watch] = resolved
        self._by_path[resolved] = watch
        return True

    def wait(self, timeout: float) -> tuple[set[Path], bool]:
        """Return changed files and whether a bounded reconciliation is needed."""
        if not self.available:
            return set(), False
        try:
            ready, _, _ = select.select([self._fd], [], [], max(0.0, timeout))
        except (OSError, ValueError):
            return set(), True
        if not ready:
            return set(), False
        changed: set[Path] = set()
        needs_reconcile = False
        while True:
            try:
                raw = os.read(self._fd, 65_536)  # type: ignore[arg-type]
            except BlockingIOError:
                break
            except OSError:
                return changed, True
            offset = 0
            while offset + self._EVENT.size <= len(raw):
                watch, mask, _cookie, name_len = self._EVENT.unpack_from(raw, offset)
                offset += self._EVENT.size
                name_raw = raw[offset:offset + name_len]
                offset += name_len
                if mask & self._IN_Q_OVERFLOW:
                    needs_reconcile = True
                    print("[watcher-watch] inotify queue overflow; full reconcile scheduled", flush=True)
                    continue
                directory = self._by_watch.get(watch)
                if directory is None:
                    continue
                if mask & self._IN_IGNORED:
                    self._by_watch.pop(watch, None)
                    self._by_path.pop(directory, None)
                    continue
                name = name_raw.rstrip(b"\0")
                target = directory / os.fsdecode(name) if name else directory
                if mask & self._IN_ISDIR:
                    if mask & (self._IN_CREATE | self._IN_MOVED_TO):
                        self.add_tree(target)
                    # Directories change discovery topology; reconcile once,
                    # not once per poll, to cover their existing descendants.
                    needs_reconcile = True
                elif mask & (self._IN_DELETE | self._IN_MOVED_FROM):
                    # File deletion/rename: reconcile so the registry entry is
                    # removed once the source file is confirmed gone.
                    needs_reconcile = True
                elif target.suffix.lower() in SCAN_SUFFIXES and not any(pattern in target.name.lower() for pattern in SCAN_SKIP_PATTERNS):
                    # Registry SQLite/WAL/state activity is not source work. If
                    # queued here, high-frequency API reads would continuously
                    # reset the real file's stability debounce deadline.
                    changed.add(target)
        return changed, needs_reconcile


class RegistryWatcher:
    """Watch configured output roots without reprocessing published versions.

    Linux uses inotify after a bounded two-pass startup reconciliation. Other
    platforms retain the earlier safe polling behaviour.  The public
    ``_stable_candidates(roots)`` return shape remains unchanged for callers
    and focused tests.
    """

    def __init__(self, store: RegistryStore, *, interval: float = 1.0, stable_cycles: int = 2, reconcile_interval: float = 600.0) -> None:
        self.store = store
        self.interval = max(0.05, float(interval))
        self.stable_cycles = max(1, int(stable_cycles))
        # Safety-net cadence for full-tree reconciliation. Full scans are
        # evidence-driven (topology events / queue overflow); this timer only
        # re-registers discovery watches when nothing happened for a long time.
        self.reconcile_interval = max(self.interval, float(reconcile_interval))
        self._seen: dict[str, _SeenVersion] = {}
        self._lock = threading.Lock()

    def _source_path(self, item: dict) -> Path:
        raw = Path(str(item.get("path") or ""))
        return raw if raw.is_absolute() else self.store.workspace / raw

    @staticmethod
    def _signature_from_item(item: dict) -> tuple[int, int]:
        return int(item["source_mtime_ns"]), int(item["size_bytes"])

    def _observe_path(self, path: Path, candidates: list[dict], active: Optional[set[str]] = None, pre_stat: Optional[os.stat_result] = None) -> None:
        if pre_stat is not None:
            current = pre_stat
        else:
            try:
                current = path.stat()
            except OSError:
                self._seen.pop(str(path), None)
                return
        if not stat_module.S_ISREG(current.st_mode) or path.suffix.lower() not in SCAN_SUFFIXES:
            return
        # Roots are already canonical (resolve_source/add_tree resolve them)
        # and os.walk never follows symlinks, so str(path) is the stable key.
        key = str(path)
        if active is not None:
            active.add(key)
        signature = (int(current.st_mtime_ns), int(current.st_size))
        previous = self._seen.get(key)
        stable_cycles = previous.stable_cycles + 1 if previous and previous.signature == signature else 1
        indexed_signature = previous.indexed_signature if previous and previous.signature == signature else None
        self._seen[key] = _SeenVersion(signature, stable_cycles, indexed_signature)
        if stable_cycles < self.stable_cycles or indexed_signature == signature:
            return
        try:
            relative = str(path.relative_to(self.store.workspace))
        except ValueError:
            relative = str(path)
        item = classify(path, self.store.workspace, pre_stat=current, pre_relative=relative)
        if item:
            candidates.append(item)

    def _stable_candidates(self, roots: Iterable[Path]) -> tuple[int, list[dict]]:
        files_seen = 0
        candidates: list[dict] = []
        active: set[str] = set()
        pass_start = time.monotonic()
        for root in roots:
            root_start = time.monotonic()
            for path in iter_supported_files(root):
                files_seen += 1
                if files_seen % 5000 == 0:
                    print(f"[watcher-progress] files_seen={files_seen} root={root}", flush=True)
                try:
                    current = path.stat()
                except OSError:
                    continue
                self._observe_path(path, candidates, active, pre_stat=current)
            print(f"[watcher-root] {root} files={files_seen} elapsed={time.monotonic() - root_start:.1f}s", flush=True)
        print(f"[watcher-pass] files_seen={files_seen} candidates={len(candidates)} elapsed={time.monotonic() - pass_start:.1f}s", flush=True)
        self._seen = {key: value for key, value in self._seen.items() if key in active}
        return files_seen, candidates

    def _confirm_seen_candidates(self) -> tuple[int, list[dict]]:
        """Second startup pass: stat-only confirmation over seen paths.

        Avoids re-walking the whole tree (readdir over hundreds of thousands
        of entries) when the previous pass already enumerated every path.
        Files created between the two passes are caught by inotify pending
        scans and get their own stability cycles there.
        """
        files_seen = 0
        candidates: list[dict] = []
        active: set[str] = set()
        pass_start = time.monotonic()
        for raw_key in list(self._seen.keys()):
            files_seen += 1
            self._observe_path(Path(raw_key), candidates, active)
        self._seen = {key: value for key, value in self._seen.items() if key in active}
        print(f"[watcher-confirm] files_seen={files_seen} candidates={len(candidates)} elapsed={time.monotonic() - pass_start:.1f}s", flush=True)
        return files_seen, candidates

    def _stable_path_candidates(self, paths: Iterable[Path]) -> tuple[int, list[dict]]:
        files_seen = 0
        candidates: list[dict] = []
        for path in paths:
            if path.suffix.lower() in SCAN_SUFFIXES:
                files_seen += 1
                self._observe_path(path, candidates)
        return files_seen, candidates

    def _candidate_is_current(self, item: dict) -> bool:
        """Require a still-present unchanged regular file immediately before upsert."""
        source_path = self._source_path(item)
        try:
            current = source_path.stat()
            source_mtime_ns = int(item.get("source_mtime_ns", -1))
            size_bytes = int(item.get("size_bytes", -1))
        except (OSError, TypeError, ValueError):
            return False
        return (
            stat_module.S_ISREG(current.st_mode)
            and int(current.st_mtime_ns) == source_mtime_ns
            and int(current.st_size) == size_bytes
        )

    def _mark_indexed(self, items: Iterable[dict]) -> None:
        for item in items:
            try:
                source = self._source_path(item)
                key = str(source)
                signature = self._signature_from_item(item)
            except (OSError, TypeError, ValueError, KeyError):
                continue
            seen = self._seen.get(key)
            if seen and seen.signature == signature:
                seen.indexed_signature = signature

    def _upsert_current_candidates(self, candidates: list[dict]) -> tuple[int, int]:
        current = [item for item in candidates if self._candidate_is_current(item)]
        if not current:
            return 0, 0
        _stored, changed = self.store.upsert_many(current)
        # Mark only after the batch completes. A failed upsert remains eligible
        # for a later retry; mtime_ns + size stays watcher-private metadata.
        self._mark_indexed(current)
        return len(current), changed

    def scan_once(self, *, confirm_from_seen: bool = False) -> ScanResult:
        with self._lock:
            if confirm_from_seen:
                roots_count = 0
                files_seen, candidates = self._confirm_seen_candidates()
            else:
                roots = scan_roots(self.store.workspace)
                roots_count = len(roots)
                files_seen, candidates = self._stable_candidates(roots)
            current_count, changed = self._upsert_current_candidates(candidates)
            removed = self._remove_gone_entries()
            return ScanResult(roots_count, files_seen, current_count, changed)

    def _remove_gone_entries(self) -> int:
        """Drop registry entries whose source file no longer exists.

        After a full pass, ``self._seen`` holds every path currently observed
        under the scan roots. Entries whose source file is both absent from
        that set AND missing on disk are stale: their files were deleted or
        moved away. Files that still exist (e.g. moved beyond the depth
        prune) are kept.
        """
        seen = set(self._seen.keys())
        removed = 0
        for entry in self.store.all_entries():
            source = self._source_path(entry)
            try:
                source.stat()
            except OSError:
                if str(source) not in seen and self.store.remove(entry["id"]):
                    removed += 1
        if removed:
            print(f"[watcher] removed {removed} entries whose source files are gone", flush=True)
        return removed

    def _scan_changed_paths(self, paths: set[Path]) -> None:
        if not paths:
            return
        with self._lock:
            _files_seen, candidates = self._stable_path_candidates(paths)
            self._upsert_current_candidates(candidates)

    def _path_is_indexed_or_irrelevant(self, path: Path) -> bool:
        if path.suffix.lower() not in SCAN_SUFFIXES:
            return True
        try:
            current = path.stat()
            if not stat_module.S_ISREG(current.st_mode):
                return True
            key = str(path)
        except OSError:
            return True
        seen = self._seen.get(key)
        signature = (int(current.st_mtime_ns), int(current.st_size))
        return bool(seen and seen.indexed_signature == signature)

    def _register_discovery_watches(self, observer: _LinuxInotify) -> int:
        """Watch only workspace topology needed to discover a new .worklog root.

        Returns the number of directories that failed to register.
        """
        failed = 0
        if not observer.add_dir(self.store.workspace):
            failed += 1
        try:
            children = list(self.store.workspace.iterdir())
        except OSError:
            children = []
        for child in children:
            if _is_dir_accessible(child) and not child.name.startswith(".") and child.name not in _SKIP_DIRS:
                if not observer.add_dir(child):
                    failed += 1
        if failed:
            print(f"[watcher-watch] discovery watches failed={failed} errno={observer._last_errno} ({os.strerror(observer._last_errno)})", flush=True)
        return failed

    def _run_polling_fallback(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            try:
                self.scan_once()
            except Exception:
                pass
            stop_event.wait(self.interval)

    def run(self, stop_event: threading.Event) -> None:
        observer = _LinuxInotify()
        if not observer.available:
            self._run_polling_fallback(stop_event)
            return
        try:
            self._register_discovery_watches(observer)
            roots = scan_roots(self.store.workspace)
            for root in roots:
                observer.add_tree(root)
            # Bounded startup reconciliation provides existing files and the
            # second stability observation without returning to 1-second walks.
            self.scan_once()
            if stop_event.wait(self.interval):
                return
            self.scan_once(confirm_from_seen=True)
            pending: set[Path] = set()
            pending_full = False
            next_pending_scan: Optional[float] = None
            next_reconcile = time.monotonic() + self.reconcile_interval
            while not stop_event.is_set():
                now = time.monotonic()
                if observer.limit_exceeded and next_reconcile > now + _LIMIT_FALLBACK_INTERVAL:
                    next_reconcile = now + _LIMIT_FALLBACK_INTERVAL
                deadlines = [next_reconcile]
                if next_pending_scan is not None:
                    deadlines.append(next_pending_scan)
                timeout = max(0.0, min(1.0, min(deadlines) - now))
                changed_paths, needs_reconcile = observer.wait(timeout)
                now = time.monotonic()
                if changed_paths:
                    pending.update(changed_paths)
                    next_pending_scan = now + self.interval
                if needs_reconcile:
                    # Full-tree reconcile only when there is evidence: topology
                    # changes (new/moved/deleted dirs) or inotify queue overflow.
                    pending_full = True
                    next_reconcile = min(next_reconcile, now + self.interval)
                if next_pending_scan is not None and now >= next_pending_scan:
                    self._scan_changed_paths(pending)
                    pending = {path for path in pending if not self._path_is_indexed_or_irrelevant(path)}
                    next_pending_scan = now + self.interval if pending else None
                if pending_full:
                    try:
                        failed = self._register_discovery_watches(observer)
                        roots = scan_roots(self.store.workspace)
                        for root in roots:
                            failed += observer.add_tree(root)
                        # Two consecutive observations satisfy the stability
                        # requirement in one bounded pass, matching startup.
                        self.scan_once()
                        self.scan_once(confirm_from_seen=True)
                        if observer.limit_exceeded and failed == 0:
                            observer.limit_exceeded = False
                    except Exception:
                        pass
                    pending_full = False
                    next_reconcile = time.monotonic() + self.reconcile_interval
                elif now >= next_reconcile:
                    # Safety net: re-register discovery watches only. Without
                    # evidence of topology change, a full tree walk would keep
                    # re-walking huge workspaces and amplify swap/IO pressure.
                    try:
                        failed = self._register_discovery_watches(observer)
                        if observer.limit_exceeded:
                            # Watch limit exceeded: deep dirs are not watched,
                            # so periodic full scans are the only change signal.
                            roots = scan_roots(self.store.workspace)
                            for root in roots:
                                failed += observer.add_tree(root)
                            # Two consecutive observations satisfy stability
                            # within one bounded pass; a single walk leaves new
                            # files at stable_cycles=1 and delays publication
                            # to the next 30s fallback pass.
                            self.scan_once()
                            self.scan_once(confirm_from_seen=True)
                            if failed == 0:
                                observer.limit_exceeded = False
                    except Exception:
                        pass
                    next_reconcile = time.monotonic() + self.reconcile_interval
        finally:
            observer.close()

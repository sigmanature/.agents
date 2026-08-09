"""SQLite-backed, revisioned storage for Log Registry.

The registry is deliberately small and dependency-free: every CLI process, the
watcher, and the HTTP server open the same SQLite database.  A monotonically
increasing revision journal lets browser clients receive only changes since
their last sync instead of reloading the complete registry.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

FILE_TYPES = ("log", "result", "document", "config")
SCHEMA_VERSION = "2"


def now_iso() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def normalize_tags(tags: Any) -> list[str]:
    if isinstance(tags, str):
        tags = [part.strip() for part in tags.split(",") if part.strip()]
    if not isinstance(tags, (list, tuple, set)):
        return []
    return [str(tag).strip() for tag in tags if str(tag).strip()]


def guess_type(path: str) -> Optional[str]:
    suffix = Path(path).suffix.lower()
    if suffix in (".log", ".txt"):
        return "log"
    if suffix in (".csv", ".tsv"):
        return "result"
    if suffix in (".md", ".markdown"):
        return "document"
    if suffix == ".json":
        return "config"
    return None


def normalize_type(value: Any, path: str) -> Optional[str]:
    # Markdown and JSON were incorrectly represented by v1 as log/result.
    # The focused v2 contract deliberately gives these extensions precedence.
    detected = guess_type(path)
    if detected in ("document", "config"):
        return detected
    value = str(value or "").strip().lower()
    if value in FILE_TYPES:
        return value
    return detected


def _json_tags(value: Any) -> str:
    return json.dumps(normalize_tags(value), ensure_ascii=False, separators=(",", ":"))


class RegistryStore:
    """Workspace-local SQLite registry with a durable change feed."""

    def __init__(self, workspace: Path | str) -> None:
        self.workspace = Path(workspace).resolve()
        self.event_layer = self.workspace / "event_layer"
        self.event_layer.mkdir(parents=True, exist_ok=True)
        self.db_path = self.event_layer / "log_registry.sqlite3"
        self.legacy_json_path = self.event_layer / "log_registry.json"
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    def _initialize(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS entries (
                    id TEXT PRIMARY KEY,
                    path TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL DEFAULT 'other',
                    file_type TEXT NOT NULL,
                    experiment_path TEXT NOT NULL DEFAULT '',
                    purpose TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    added_at TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    is_dir INTEGER NOT NULL DEFAULT 0,
                    revision INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS changes (
                    revision INTEGER PRIMARY KEY,
                    entry_id TEXT NOT NULL,
                    operation TEXT NOT NULL CHECK(operation IN ('upsert', 'delete')),
                    changed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS entries_category_idx ON entries(category);
                CREATE INDEX IF NOT EXISTS entries_type_idx ON entries(file_type);
                CREATE INDEX IF NOT EXISTS entries_created_idx ON entries(created_at DESC);
                CREATE INDEX IF NOT EXISTS entries_experiment_idx ON entries(experiment_path);
                CREATE INDEX IF NOT EXISTS changes_entry_idx ON changes(entry_id);
                """
            )
            self._meta_setdefault(conn, "schema_version", SCHEMA_VERSION)
            self._meta_setdefault(conn, "current_revision", "0")
            self._meta_setdefault(conn, "workspace_id", uuid.uuid4().hex)
            self._meta_setdefault(conn, "legacy_json_imported", "0")
        finally:
            conn.close()

        if self.get_meta_value("legacy_json_imported") != "1" and self.legacy_json_path.exists():
            self._import_legacy_json()

    @staticmethod
    def _meta_setdefault(conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)", (key, value))

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def get_meta_value(self, key: str, default: str = "") -> str:
        conn = self._connect()
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default
        finally:
            conn.close()

    @staticmethod
    def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    @staticmethod
    def _as_dict(row: sqlite3.Row | None) -> Optional[dict[str, Any]]:
        if row is None:
            return None
        item = dict(row)
        try:
            tags = json.loads(item.pop("tags_json", "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            tags = []
        item["tags"] = normalize_tags(tags)
        item["is_dir"] = bool(item.get("is_dir", 0))
        item["size_bytes"] = int(item.get("size_bytes", 0) or 0)
        item["revision"] = int(item.get("revision", 0) or 0)
        return item

    def _next_revision(self, conn: sqlite3.Connection, entry_id: str, operation: str) -> int:
        row = conn.execute("SELECT value FROM meta WHERE key = 'current_revision'").fetchone()
        revision = int(row["value"] if row else 0) + 1
        self._meta_set(conn, "current_revision", str(revision))
        conn.execute(
            "INSERT INTO changes(revision, entry_id, operation, changed_at) VALUES (?, ?, ?, ?)",
            (revision, entry_id, operation, now_iso()),
        )
        return revision

    @staticmethod
    def _clean_path(path: str) -> str:
        return str(path).replace("\\", "/")

    def _upsert_in_transaction(self, conn: sqlite3.Connection, raw: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        path = self._clean_path(str(raw["path"]))
        file_type = normalize_type(raw.get("file_type"), path)
        if not file_type:
            raise ValueError(f"unsupported registry file type for {path!r}; supported: {', '.join(FILE_TYPES)}")

        existing_row = conn.execute("SELECT * FROM entries WHERE path = ?", (path,)).fetchone()
        existing_raw = dict(existing_row) if existing_row is not None else None
        existing = self._as_dict(existing_row)
        timestamp = now_iso()
        candidate = {
            "id": (existing or {}).get("id") or str(raw.get("id") or uuid.uuid4().hex[:12]),
            "path": path,
            "category": str(raw.get("category") or (existing or {}).get("category") or "other"),
            "file_type": file_type,
            "experiment_path": str(raw.get("experiment_path") or (existing or {}).get("experiment_path") or ""),
            "purpose": str(raw["purpose"] if "purpose" in raw else (existing or {}).get("purpose") or ""),
            "tags_json": _json_tags(raw["tags"] if "tags" in raw else (existing or {}).get("tags", (["auto"] if not existing else []))),
            "added_at": str(raw.get("added_at") or (existing or {}).get("added_at") or timestamp),
            "created_at": str(raw.get("created_at") if raw.get("created_at") is not None else (existing or {}).get("created_at") or ""),
            # For watcher-originated writes this is a source mtime_ns string,
            # so same-size changes inside one display-second still advance the
            # revision. Manual upserts preserve their existing value.
            "updated_at": str(raw.get("source_updated_at") or (existing or {}).get("updated_at") or timestamp),
            "size_bytes": max(0, int(raw.get("size_bytes") if raw.get("size_bytes") is not None else (existing or {}).get("size_bytes", 0))),
            "is_dir": 1 if bool(raw.get("is_dir") if raw.get("is_dir") is not None else (existing or {}).get("is_dir", False)) else 0,
        }

        comparable = (
            "path", "category", "file_type", "experiment_path", "purpose", "tags_json",
            "added_at", "created_at", "updated_at", "size_bytes", "is_dir",
        )
        if existing_raw and all(existing_raw.get(key) == candidate.get(key) for key in comparable):
            return existing or candidate, False

        revision = self._next_revision(conn, candidate["id"], "upsert")
        candidate["revision"] = revision
        conn.execute(
            """
            INSERT INTO entries(
                id, path, category, file_type, experiment_path, purpose, tags_json,
                added_at, created_at, updated_at, size_bytes, is_dir, revision
            ) VALUES (
                :id, :path, :category, :file_type, :experiment_path, :purpose, :tags_json,
                :added_at, :created_at, :updated_at, :size_bytes, :is_dir, :revision
            )
            ON CONFLICT(path) DO UPDATE SET
                category = excluded.category,
                file_type = excluded.file_type,
                experiment_path = excluded.experiment_path,
                purpose = excluded.purpose,
                tags_json = excluded.tags_json,
                created_at = excluded.created_at,
                updated_at = excluded.updated_at,
                size_bytes = excluded.size_bytes,
                is_dir = excluded.is_dir,
                revision = excluded.revision
            """,
            candidate,
        )
        row = conn.execute("SELECT * FROM entries WHERE path = ?", (path,)).fetchone()
        return self._as_dict(row) or candidate, True

    def upsert(self, entry: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        with self.transaction() as conn:
            return self._upsert_in_transaction(conn, entry)

    def upsert_many(self, entries: Iterable[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
        changed = 0
        output: list[dict[str, Any]] = []
        with self.transaction() as conn:
            for entry in entries:
                stored, was_changed = self._upsert_in_transaction(conn, entry)
                output.append(stored)
                changed += int(was_changed)
        return output, changed

    def remove(self, entry_id: str) -> bool:
        with self.transaction() as conn:
            row = conn.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
            self._next_revision(conn, entry_id, "delete")
            return True

    def get(self, entry_id: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            return self._as_dict(conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())
        finally:
            conn.close()

    def get_by_path(self, path: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            return self._as_dict(conn.execute("SELECT * FROM entries WHERE path = ?", (self._clean_path(path),)).fetchone())
        finally:
            conn.close()

    def all_entries(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM entries ORDER BY created_at DESC, path ASC").fetchall()
            return [item for row in rows if (item := self._as_dict(row)) is not None]
        finally:
            conn.close()

    def update_entry(self, entry_id: str, **updates: Any) -> Optional[dict[str, Any]]:
        current = self.get(entry_id)
        if not current:
            return None
        current.update(updates)
        current["id"] = entry_id
        return self.upsert(current)[0]

    def revision(self) -> int:
        return int(self.get_meta_value("current_revision", "0"))

    def journal_mode(self) -> str:
        conn = self._connect()
        try:
            row = conn.execute("PRAGMA journal_mode").fetchone()
            return str(row[0]).lower() if row else ""
        finally:
            conn.close()

    def api_meta(self) -> dict[str, Any]:
        """Return lightweight dashboard metadata without materialising entries.

        This endpoint is polled by open dashboards and used for daemon
        readiness, so it must remain fast even for a workspace with thousands
        of files.  Keep all aggregation inside SQLite rather than calling
        ``all_entries()`` and JSON-decoding every tag list.
        """
        conn = self._connect()
        try:
            meta_rows = conn.execute(
                "SELECT key, value FROM meta WHERE key IN ('workspace_id', 'current_revision')"
            ).fetchall()
            meta = {str(row["key"]): str(row["value"]) for row in meta_rows}
            aggregate = conn.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(size_bytes), 0) AS total_size FROM entries"
            ).fetchone()
            categories = {
                str(row["category"] or "other"): int(row["count"])
                for row in conn.execute(
                    "SELECT category, COUNT(*) AS count FROM entries GROUP BY category"
                ).fetchall()
            }
            file_types = {file_type: 0 for file_type in FILE_TYPES}
            for row in conn.execute(
                "SELECT file_type, COUNT(*) AS count FROM entries GROUP BY file_type"
            ).fetchall():
                file_type = str(row["file_type"])
                if file_type in file_types:
                    file_types[file_type] = int(row["count"])
            date_expression = "CASE WHEN created_at <> '' THEN substr(created_at, 1, 10) ELSE substr(added_at, 1, 10) END"
            dates = conn.execute(
                f"SELECT MIN({date_expression}) AS min_date, MAX({date_expression}) AS max_date "
                f"FROM entries WHERE {date_expression} <> ''"
            ).fetchone()
            return {
                "schema_version": SCHEMA_VERSION,
                "workspace_id": meta.get("workspace_id", ""),
                "revision": int(meta.get("current_revision", "0")),
                "total": int(aggregate["total"] if aggregate else 0),
                "total_size": int(aggregate["total_size"] if aggregate else 0),
                "categories": categories,
                "file_types": file_types,
                "date_range": {
                    "min": str(dates["min_date"] or "") if dates else "",
                    "max": str(dates["max_date"] or "") if dates else "",
                },
            }
        finally:
            conn.close()

    def sync(self, since: int, cursor: Optional[int] = None, limit: int = 1000) -> dict[str, Any]:
        """Return a stable page of delta events through the revision at request time."""
        since = max(0, int(since or 0))
        cursor_value = int(cursor) if cursor is not None else since
        limit = max(1, min(int(limit or 1000), 5000))
        conn = self._connect()
        try:
            current_row = conn.execute("SELECT value FROM meta WHERE key = 'current_revision'").fetchone()
            current = int(current_row["value"] if current_row else 0)
            if since > current:
                return {"revision": current, "reset": True, "upserts": [], "deleted_ids": [], "next_cursor": None}

            rows = conn.execute(
                "SELECT revision, entry_id, operation FROM changes "
                "WHERE revision > ? AND revision <= ? ORDER BY revision ASC LIMIT ?",
                (cursor_value, current, limit + 1),
            ).fetchall()
            page = rows[:limit]
            has_more = len(rows) > limit
            latest_by_id: dict[str, sqlite3.Row] = {}
            for row in page:
                latest_by_id[str(row["entry_id"])] = row

            upserts: list[dict[str, Any]] = []
            deleted_ids: list[str] = []
            for change in latest_by_id.values():
                entry_id = str(change["entry_id"])
                if change["operation"] == "delete":
                    deleted_ids.append(entry_id)
                    continue
                entry = self._as_dict(conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())
                if entry:
                    upserts.append(entry)
                else:
                    deleted_ids.append(entry_id)
            next_cursor = int(page[-1]["revision"]) if has_more and page else None
            return {
                "revision": current,
                "reset": False,
                "upserts": upserts,
                "deleted_ids": deleted_ids,
                "next_cursor": next_cursor,
            }
        finally:
            conn.close()

    def query(
        self,
        *,
        search: str = "",
        category: str = "all",
        file_type: str = "all",
        since: str = "",
        until: str = "",
        sort: str = "date",
        asc: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        rows = self.all_entries()
        needle = search.strip().lower()
        if needle:
            rows = [
                entry for entry in rows
                if needle in (entry.get("path") or "").lower()
                or needle in (entry.get("purpose") or "").lower()
                or needle in (entry.get("category") or "").lower()
                or any(needle in tag.lower() for tag in entry.get("tags", []))
            ]
        if category and category != "all":
            rows = [entry for entry in rows if entry.get("category") == category]
        if file_type and file_type != "all":
            rows = [entry for entry in rows if entry.get("file_type") == file_type]
        if since:
            rows = [entry for entry in rows if self._entry_date(entry) >= since]
        if until:
            rows = [entry for entry in rows if self._entry_date(entry) <= until]

        def key(entry: dict[str, Any]) -> Any:
            if sort == "size":
                return int(entry.get("size_bytes") or 0)
            if sort == "tags":
                return ",".join(entry.get("tags", []))
            if sort == "date":
                return entry.get("created_at") or entry.get("added_at") or ""
            return str(entry.get(sort) or "")

        rows.sort(key=key, reverse=not asc)
        total = len(rows)
        page_size = max(1, min(int(page_size or 50), 500))
        page = max(1, int(page or 1))
        start = (page - 1) * page_size
        return {"total": total, "page": page, "page_size": page_size, "rows": rows[start:start + page_size]}

    @staticmethod
    def _entry_date(entry: dict[str, Any]) -> str:
        return (entry.get("created_at") or entry.get("added_at") or "")[:10]

    def resolve_path(self, entry: dict[str, Any]) -> Path:
        raw = Path(str(entry["path"]))
        return raw.resolve() if raw.is_absolute() else (self.workspace / raw).resolve()

    def _import_legacy_json(self) -> None:
        try:
            raw = json.loads(self.legacy_json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            raw = []
        if not isinstance(raw, list):
            raw = []

        candidates: list[dict[str, Any]] = []
        for legacy in raw:
            if not isinstance(legacy, dict) or not legacy.get("path"):
                continue
            path = str(legacy["path"])
            file_type = normalize_type(legacy.get("file_type"), path)
            # Artifact was deliberately removed from the v2 user model.  A
            # legacy unsupported binary entry is retained in the old JSON but
            # not imported into the focused experiment-file registry.
            if not file_type:
                continue
            candidates.append({
                "id": legacy.get("id") or uuid.uuid4().hex[:12],
                "path": path,
                "category": legacy.get("category") or "other",
                "file_type": file_type,
                "experiment_path": legacy.get("experiment_path") or "",
                "purpose": legacy.get("purpose") or "",
                "tags": legacy.get("tags") or [],
                "added_at": legacy.get("added_at") or now_iso(),
                "created_at": legacy.get("created_at") or "",
                "size_bytes": legacy.get("size_bytes") or 0,
                "is_dir": bool(legacy.get("is_dir", False)),
            })
        if candidates:
            self.upsert_many(candidates)
        with self.transaction() as conn:
            self._meta_set(conn, "legacy_json_imported", "1")

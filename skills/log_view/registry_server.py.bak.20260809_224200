"""HTTP dashboard, revision APIs, safe file download, and watcher lifecycle.

Route roles are intentionally distinct: ``/health`` is readiness only;
``/api/meta`` is low-cost global revision/count metadata; ``/api/sync`` is
revision-delta transport; ``/api/query`` is filtered/paginated access;
``/api/entries`` returns the full registry; and ``/_refresh`` remains only a
backward-compatible manual scan path. No browser sync path calls ``/_refresh``.
"""

from __future__ import annotations

import fcntl
import json
import mimetypes
import os
import signal
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from typing import Any, Optional

from registry_dashboard import render_dashboard
from registry_scanner import RegistryWatcher, scan_workspace
from registry_store import RegistryStore

def lan_ip() -> str:
    """Return this machine's primary LAN IP, or loopback when probing fails."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        value = sock.getsockname()[0]
        sock.close()
        return value
    except OSError:
        return "127.0.0.1"


DEFAULT_HOST = lan_ip()
DEFAULT_PORT = 8765


class ThreadingRegistryServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class RegistryRequestHandler(BaseHTTPRequestHandler):
    server: ThreadingRegistryServer

    def log_message(self, _format: str, *_args: object) -> None:
        return

    @property
    def store(self) -> RegistryStore:
        return self.server.registry_store  # type: ignore[attr-defined]

    @property
    def workspace(self) -> Path:
        return self.server.workspace  # type: ignore[attr-defined]

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def _text(self, body: str, content_type: str = "text/html; charset=utf-8", status: int = 200) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    @staticmethod
    def _int(query: dict[str, list[str]], key: str, default: int) -> int:
        try:
            return int(query.get(key, [str(default)])[0])
        except (TypeError, ValueError):
            return default

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        route = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if route in ("/", "/index.html"):
            self._text(render_dashboard(self.workspace, serve_mode=True))
            return
        if route == "/health":
            watcher = bool(getattr(self.server, "watcher", None))
            self._json({"status": "ok", "watcher": watcher, **self.store.api_meta()})
            return
        if route == "/api/meta":
            self._json(self.store.api_meta())
            return
        if route == "/api/sync":
            self._json(
                self.store.sync(
                    self._int(query, "since", 0),
                    cursor=self._int(query, "cursor", -1) if "cursor" in query else None,
                    limit=self._int(query, "limit", 1000),
                )
            )
            return
        if route == "/api/query":
            self._json(
                self.store.query(
                    search=query.get("search", [""])[0],
                    category=query.get("cat", ["all"])[0],
                    file_type=query.get("type", ["all"])[0],
                    since=query.get("since", [""])[0],
                    until=query.get("until", [""])[0],
                    sort=query.get("sort", ["date"])[0],
                    asc=query.get("asc", ["0"])[0] == "1",
                    page=self._int(query, "page", 1),
                    page_size=self._int(query, "page_size", 50),
                )
            )
            return
        if route == "/api/entries":
            self._json(self.store.all_entries())
            return
        if route.startswith("/api/entries/") and route.endswith("/download"):
            entry_id = route[len("/api/entries/"):-len("/download")].strip("/")
            self._download(entry_id)
            return
        if route.startswith("/files/"):
            self._serve_workspace_file(route[len("/files/"):])
            return
        if route == "/_refresh":
            # Backward-compatible read-side refresh for older generated pages.
            result = scan_workspace(self.store)
            self._json({"status": "refreshed", "changed": result.changed, "revision": self.store.revision()})
            return
        self._text("404 Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        route = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        if route == "/_refresh":
            result = scan_workspace(self.store)
            self._json({"status": "refreshed", "changed": result.changed, "revision": self.store.revision()})
            return
        self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def _safe_workspace_path(self, raw: str) -> Optional[Path]:
        candidate = (self.workspace / raw).resolve()
        try:
            candidate.relative_to(self.workspace.resolve())
        except ValueError:
            return None
        return candidate

    def _download(self, entry_id: str) -> None:
        entry = self.store.get(entry_id)
        if not entry:
            self._text("404 Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)
            return
        file_path = self.store.resolve_path(entry)
        try:
            file_path.relative_to(self.workspace.resolve())
        except ValueError:
            self._text("403 Forbidden", "text/plain; charset=utf-8", HTTPStatus.FORBIDDEN)
            return
        if not file_path.is_file():
            self._text("404 Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)
            return
        self._stream_file(file_path, attachment=True)

    def _serve_workspace_file(self, raw: str) -> None:
        file_path = self._safe_workspace_path(raw)
        if not file_path:
            self._text("403 Forbidden", "text/plain; charset=utf-8", HTTPStatus.FORBIDDEN)
            return
        if not file_path.exists():
            self._text("404 Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)
            return
        if file_path.is_dir():
            items = []
            try:
                for child in sorted(file_path.iterdir()):
                    items.append({"name": child.name, "type": "dir" if child.is_dir() else "file", "size": child.stat().st_size if child.is_file() else 0})
            except OSError:
                pass
            self._json(items)
            return
        self._stream_file(file_path, attachment=False)

    def _stream_file(self, file_path: Path, *, attachment: bool) -> None:
        content_type = mimetypes.guess_type(str(file_path))[0] or "text/plain"
        if file_path.suffix.lower() in (".log", ".txt", ".md"):
            content_type = "text/plain; charset=utf-8"
        elif file_path.suffix.lower() == ".tsv":
            content_type = "text/tab-separated-values; charset=utf-8"
        elif file_path.suffix.lower() == ".csv":
            content_type = "text/csv; charset=utf-8"
        elif file_path.suffix.lower() == ".json":
            content_type = "application/json; charset=utf-8"
        try:
            size = file_path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            if attachment:
                name = urllib.parse.quote(file_path.name, safe="")
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + name)
            self.end_headers()
            with file_path.open("rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    self.wfile.write(chunk)
        except (OSError, BrokenPipeError):
            return


def create_server(workspace: Path | str, host: str = "127.0.0.1", port: int = 0, *, watch: bool = False, watch_interval: float = 1.0, store: Optional[RegistryStore] = None) -> ThreadingRegistryServer:
    store = store or RegistryStore(Path(workspace))
    server = ThreadingRegistryServer((host, int(port)), RegistryRequestHandler)
    server.registry_store = store  # type: ignore[attr-defined]
    server.workspace = store.workspace  # type: ignore[attr-defined]
    server.watcher = None  # type: ignore[attr-defined]
    server.watcher_stop = None  # type: ignore[attr-defined]
    server.watcher_thread = None  # type: ignore[attr-defined]
    if watch:
        stop_event = threading.Event()
        watcher = RegistryWatcher(store, interval=watch_interval)
        thread = threading.Thread(target=watcher.run, args=(stop_event,), name="log-view-watcher", daemon=True)
        server.watcher = watcher  # type: ignore[attr-defined]
        server.watcher_stop = stop_event  # type: ignore[attr-defined]
        server.watcher_thread = thread  # type: ignore[attr-defined]
        thread.start()
    return server


def _hosts_for(host: str) -> list[str]:
    """Bind a specific LAN/VPN IP plus loopback so localhost always works.

    ``0.0.0.0``/``::`` already cover loopback; ``127.0.0.1`` is loopback
    itself. A specific interface IP is loopback-blind, so the second listener
    is added.
    """
    if host in ("0.0.0.0", "::", "127.0.0.1", "localhost"):
        return [host]
    return [host, "127.0.0.1"]


def close_server(server: ThreadingRegistryServer) -> None:
    stop_event = getattr(server, "watcher_stop", None)
    if stop_event:
        stop_event.set()
    thread = getattr(server, "watcher_thread", None)
    if thread:
        thread.join(timeout=3)
    server.server_close()


def serve_foreground(workspace: Path | str, host: str, port: int, *, watch: bool = True, watch_interval: float = 1.0, state_callback=None) -> None:
    store = RegistryStore(workspace)
    servers = [
        create_server(
            store.workspace,
            bind_host,
            port,
            watch=watch and index == 0,
            watch_interval=watch_interval,
            store=store,
        )
        for index, bind_host in enumerate(_hosts_for(host))
    ]
    stop_event = threading.Event()

    def request_stop(*_args: object) -> None:
        stop_event.set()

    previous_term = signal.signal(signal.SIGTERM, request_stop)
    previous_int = signal.signal(signal.SIGINT, request_stop)
    threads = [
        threading.Thread(target=server.serve_forever, daemon=True, name=f"log-view-http-{index}")
        for index, server in enumerate(servers)
    ]
    try:
        for thread in threads:
            thread.start()
        while not stop_event.is_set():
            stop_event.wait(0.25)
            if state_callback:
                state_callback(servers[0])
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        signal.signal(signal.SIGINT, previous_int)
        for server in servers:
            server.shutdown()
        for thread in threads:
            thread.join(timeout=2)
        for server in servers:
            close_server(server)


def _event_path(workspace: Path, name: str) -> Path:
    return workspace / "event_layer" / name


def pid_path(workspace: Path) -> Path:
    return _event_path(workspace, "log_registry.pid")


def port_path(workspace: Path) -> Path:
    return _event_path(workspace, "log_registry.port")


def lock_path(workspace: Path) -> Path:
    return _event_path(workspace, "log_registry.lock")


def state_path(workspace: Path) -> Path:
    return _event_path(workspace, "log_registry.state.json")


def service_log_path(workspace: Path) -> Path:
    return _event_path(workspace, "log_registry.service.log")


def daemon_alive(workspace: Path) -> bool:
    try:
        pid = int(pid_path(workspace).read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def read_port(workspace: Path) -> int:
    try:
        return int(port_path(workspace).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def _write_state(workspace: Path, **data: Any) -> None:
    path = state_path(workspace)
    payload = {"updated_at": time.time(), **data}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _cleanup_runtime(workspace: Path, *, reason: str, exit_code: int = 0) -> None:
    _write_state(workspace, status="stopped", stop_reason=reason, exit_code=exit_code)
    for path in (pid_path(workspace), port_path(workspace)):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _health(host: str, port: int) -> bool:
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    try:
        with urllib.request.urlopen(f"http://{probe_host}:{port}/health", timeout=2.0) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def start_daemon(workspace: Path | str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, *, watch: bool = True, watch_interval: float = 1.0) -> dict[str, Any]:
    workspace = Path(workspace).resolve()
    if daemon_alive(workspace):
        return {"started": False, "reason": "already_running", "pid": int(pid_path(workspace).read_text()), "port": read_port(workspace)}
    lock_file = lock_path(workspace)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_handle = lock_file.open("a+")
    try:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_handle.close()
        return {"started": False, "reason": "lock_held"}

    pid = os.fork()
    if pid:
        lock_handle.close()
        deadline = time.time() + 10
        while time.time() < deadline:
            if daemon_alive(workspace) and _health(host, port):
                return {"started": True, "pid": pid, "port": port}
            time.sleep(0.1)
        return {"started": False, "reason": "readiness_timeout", "pid": pid, "port": port}

    os.setsid()
    log_handle = service_log_path(workspace).open("a", encoding="utf-8")
    os.dup2(log_handle.fileno(), 1)
    os.dup2(log_handle.fileno(), 2)
    pid_path(workspace).write_text(str(os.getpid()), encoding="utf-8")
    port_path(workspace).write_text(str(port), encoding="utf-8")
    _write_state(workspace, status="running", pid=os.getpid(), pgid=os.getpgrp(), host=host, port=port, watch=watch, started_at=time.time())

    def heartbeat(server: ThreadingRegistryServer) -> None:
        # Writing every iteration would be wasteful; state is used as a
        # durable heartbeat rather than a text-process probe.
        now = time.time()
        previous = getattr(heartbeat, "last", 0.0)
        if now - previous >= 2.0:
            heartbeat.last = now  # type: ignore[attr-defined]
            _write_state(workspace, status="running", pid=os.getpid(), pgid=os.getpgrp(), host=host, port=port, watch=watch, heartbeat=now, revision=server.registry_store.revision())  # type: ignore[attr-defined]

    exit_code = 0
    try:
        serve_foreground(workspace, host, port, watch=watch, watch_interval=watch_interval, state_callback=heartbeat)
    except BaseException:
        exit_code = 1
    finally:
        _cleanup_runtime(workspace, reason="signal_or_exit", exit_code=exit_code)
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
            lock_handle.close()
        except OSError:
            pass
    os._exit(exit_code)


def stop_daemon(workspace: Path | str, timeout: float = 3.0) -> dict[str, Any]:
    workspace = Path(workspace).resolve()
    if not daemon_alive(workspace):
        _cleanup_runtime(workspace, reason="not_running")
        return {"stopped": False, "reason": "not_running"}
    pid = int(pid_path(workspace).read_text(encoding="utf-8").strip())
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + timeout
    while time.time() < deadline and daemon_alive(workspace):
        time.sleep(0.1)
    killed = False
    if daemon_alive(workspace):
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
            killed = True
        except OSError:
            pass
    _cleanup_runtime(workspace, reason="stop_command" if not killed else "stop_command_kill")
    return {"stopped": True, "pid": pid, "killed": killed}


def service_status(workspace: Path | str) -> dict[str, Any]:
    workspace = Path(workspace).resolve()
    alive = daemon_alive(workspace)
    port = read_port(workspace)
    state: dict[str, Any] = {}
    try:
        state = json.loads(state_path(workspace).read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    host = str(state.get("host") or "127.0.0.1")
    return {"running": alive, "pid": int(pid_path(workspace).read_text()) if alive else None, "host": host, "port": port, "healthy": _health(host, port) if alive and port else False, "state": state}

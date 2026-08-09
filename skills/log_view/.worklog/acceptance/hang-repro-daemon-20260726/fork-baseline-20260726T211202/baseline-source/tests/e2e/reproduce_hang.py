#!/usr/bin/env python3
"""Isolated high-cardinality Log Registry hang reproduction harness.

This intentionally runs the current, unmodified server/watcher implementation
in foreground. It never accesses the real learn_os workspace or LAN port. Run
it as a direct child of py-spy so its stacks remain capturable under
ptrace_scope=1.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import signal
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from registry_server import serve_foreground  # noqa: E402


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def emit(handle, event: str, **data: object) -> None:
    handle.write(json.dumps({"at": time.time(), "event": event, **data}, ensure_ascii=False) + "\n")
    handle.flush()


def create_fixture(workspace: Path, count: int, events) -> None:
    root = workspace / ".worklog" / "load" / "trials" / "run-1" / "files"
    root.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    for index in range(count):
        suffix = (".csv", ".tsv", ".md", ".json", ".log")[index % 5]
        path = root / f"load-{index:05d}{suffix}"
        if suffix == ".csv":
            content = "metric,value\nload,1\n"
        elif suffix == ".tsv":
            content = "metric\tvalue\nload\t1\n"
        elif suffix == ".md":
            content = "# load\nfixture\n"
        elif suffix == ".json":
            content = '{"fixture":"load"}\n'
        else:
            content = "fixture log\n"
        path.write_text(content, encoding="utf-8")
    emit(events, "fixture_ready", files=count, elapsed_s=round(time.monotonic() - started, 3))


def run_health_pressure(base_url: str, duration: float, interval: float, events) -> None:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        started = time.monotonic()
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=1.0) as response:
                response.read()
                emit(events, "health", status=response.status, elapsed_s=round(time.monotonic() - started, 4))
        except Exception as exc:  # health failures are the signal under test
            emit(events, "health_error", error=type(exc).__name__, elapsed_s=round(time.monotonic() - started, 4))
        time.sleep(interval)
    emit(events, "pressure_complete")
    os.kill(os.getpid(), signal.SIGTERM)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--files", type=int, default=10_000)
    parser.add_argument("--duration", type=float, default=90.0)
    parser.add_argument("--watch-interval", type=float, default=0.05)
    parser.add_argument("--health-interval", type=float, default=0.10)
    args = parser.parse_args()

    artifact_dir = args.artifact_dir.resolve()
    workspace = artifact_dir / "workspace"
    workspace.mkdir(parents=True, exist_ok=False)
    (workspace / "event_layer").mkdir(parents=True, exist_ok=True)
    events_path = artifact_dir / "events.jsonl"
    stacks_path = artifact_dir / "faulthandler-stacks.log"
    summary_path = artifact_dir / "summary.json"
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"

    with events_path.open("w", encoding="utf-8") as events, stacks_path.open("w", encoding="utf-8") as stacks:
        faulthandler.enable(file=stacks, all_threads=True)
        # Periodic dumps guarantee usable all-thread stacks even if the main
        # loop freezes and a Python-level watchdog cannot run.
        faulthandler.dump_traceback_later(10.0, repeat=True, file=stacks)
        create_fixture(workspace, args.files, events)
        emit(events, "server_start", base_url=base_url, watch_interval=args.watch_interval)

        progress_lock = threading.Lock()
        last_progress = {"at": time.monotonic(), "count": 0}

        def progress(server) -> None:
            with progress_lock:
                last_progress["at"] = time.monotonic()
                last_progress["count"] += 1
                if last_progress["count"] % 20 == 0:
                    emit(events, "main_progress", revision=server.registry_store.revision())

        pressure = threading.Thread(
            target=run_health_pressure,
            args=(base_url, args.duration, args.health_interval, events),
            name="hang-repro-health-pressure",
            daemon=True,
        )
        pressure.start()
        exit_code = 0
        try:
            serve_foreground(
                workspace,
                "127.0.0.1",
                port,
                watch=True,
                watch_interval=args.watch_interval,
                state_callback=progress,
            )
        except BaseException as exc:
            exit_code = 1
            emit(events, "server_exception", error=repr(exc))
        finally:
            faulthandler.cancel_dump_traceback_later()
            with progress_lock:
                last_progress_age = round(time.monotonic() - float(last_progress["at"]), 3)
            summary_path.write_text(
                json.dumps(
                    {
                        "workspace": str(workspace),
                        "base_url": base_url,
                        "files": args.files,
                        "duration": args.duration,
                        "watch_interval": args.watch_interval,
                        "exit_code": exit_code,
                        "main_progress_count": last_progress["count"],
                        "main_progress_age_s_at_exit": last_progress_age,
                    },
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
    print(summary_path)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Fork/daemon-path high-cardinality Log Registry reproduction harness.

Run under ``py-spy record --subprocesses``. The parent controls only a
throwaway workspace; the child exercises start_daemon() exactly as the LAN
service does. A pre-fork faulthandler SIGUSR2 registration lets the parent
request all-thread child stacks without ptrace attach.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import signal
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from registry_server import start_daemon, stop_daemon  # noqa: E402
from reproduce_hang import create_fixture, emit, free_port  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--files", type=int, default=10_000)
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--watch-interval", type=float, default=0.05)
    parser.add_argument("--health-interval", type=float, default=0.10)
    parser.add_argument("--dump-interval", type=float, default=10.0)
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
        faulthandler.register(signal.SIGUSR2, file=stacks, all_threads=True)
        create_fixture(workspace, args.files, events)
        result = start_daemon(workspace, "127.0.0.1", port, watch=True, watch_interval=args.watch_interval)
        emit(events, "daemon_start", result=result, base_url=base_url)
        if not result.get("started"):
            raise SystemExit(f"daemon did not start: {result}")
        daemon_pid = int(result["pid"])
        deadline = time.monotonic() + args.duration
        next_dump = time.monotonic() + args.dump_interval
        health_ok = 0
        health_errors = 0
        max_latency = 0.0
        stop_result: dict | None = None
        try:
            while time.monotonic() < deadline:
                started = time.monotonic()
                try:
                    with urllib.request.urlopen(f"{base_url}/health", timeout=1.0) as response:
                        response.read()
                        elapsed = time.monotonic() - started
                        health_ok += 1
                        max_latency = max(max_latency, elapsed)
                        emit(events, "health", status=response.status, elapsed_s=round(elapsed, 4))
                except Exception as exc:
                    health_errors += 1
                    emit(events, "health_error", error=type(exc).__name__, elapsed_s=round(time.monotonic() - started, 4))
                if time.monotonic() >= next_dump:
                    try:
                        os.kill(daemon_pid, signal.SIGUSR2)
                        emit(events, "stack_dump_signal", pid=daemon_pid)
                    except OSError as exc:
                        emit(events, "stack_dump_signal_error", error=repr(exc))
                    next_dump += args.dump_interval
                time.sleep(args.health_interval)
        finally:
            stop_result = stop_daemon(workspace)
            emit(events, "daemon_stop", result=stop_result)
            summary_path.write_text(
                json.dumps(
                    {
                        "workspace": str(workspace),
                        "base_url": base_url,
                        "files": args.files,
                        "duration": args.duration,
                        "watch_interval": args.watch_interval,
                        "daemon_pid": daemon_pid,
                        "health_ok": health_ok,
                        "health_errors": health_errors,
                        "max_health_latency_s": round(max_latency, 4),
                        "stop_result": stop_result,
                    },
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
    print(summary_path)


if __name__ == "__main__":
    main()

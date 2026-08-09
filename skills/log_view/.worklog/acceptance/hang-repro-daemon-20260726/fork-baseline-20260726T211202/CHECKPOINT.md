# Fork-daemon old-baseline reproduction checkpoint

| Parameter | Value | Domain | Self-Check | Owner Script | Status |
|---|---|---|---|---|---|
| Source baseline | `baseline-source/` copied before refactor | isolated copied Python source | `baseline-source.sha256` contains hashes of `registry_*.py` | launch command | ok |
| Fixture file count | `10000` | temporary workspace | `run/summary.json` field `files` equals 10000 | `reproduce_daemon_hang.py` | ok |
| Daemon lifecycle | `start_daemon() → fork() → serve_foreground()` | temporary loopback service | `run/events.jsonl` includes `daemon_start` and `daemon_stop`; `summary.stop_result.killed=false` | `reproduce_daemon_hang.py` | ok |
| Watch interval | `0.05 s` | watcher | `run/summary.json` field `watch_interval` equals 0.05 | `reproduce_daemon_hang.py` | ok |
| Health pressure | `0.10 s` | parent HTTP client | `run/summary.json`: `health_ok=980`, `health_errors=0`, max latency `0.1124s` | `reproduce_daemon_hang.py` | ok |
| Stack diagnostics | `SIGUSR2` every `10 s` | inherited faulthandler | `run/faulthandler-stacks.log` is non-empty and contains both daemon threads | `reproduce_daemon_hang.py` | ok |
| Python profiler | `py-spy 0.4.2 --subprocesses` | parent plus forked daemon | `run/profile.speedscope.json`: 13,888 samples, 0 errors | py-spy launch command | ok |

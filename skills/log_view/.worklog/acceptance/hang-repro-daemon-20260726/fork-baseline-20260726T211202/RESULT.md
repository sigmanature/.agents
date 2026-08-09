# Old daemon-fork baseline result — 2026-07-26

## Configuration
- Source: `baseline-source/`, copied before the refactor.
- Lifecycle: `start_daemon() → fork() → setsid() → serve_foreground()`.
- Fixture: 10,000 supported files; watcher interval 0.05s; health interval 0.10s; duration 120s.
- Capture: py-spy 0.4.2 `--subprocesses`; inherited faulthandler `SIGUSR2` all-thread dumps.

## Result
- No permanent freeze reproduced.
- Health: 980 successful requests, zero errors, maximum latency 0.1124s.
- Controlled shutdown: daemon PID 2705698 stopped cleanly (`killed: false`).
- py-spy: 13,888 samples, zero errors. The daemon watcher thread accounts for 11,905 samples; selected watcher frames included `scan_once` 11,890, `_stable_candidates` 9,824, `classify` 6,405, and `upsert_many` 1,495.
- Failing-time stacks were not captured because the daemon remained live. Periodic faulthandler dumps show the main thread normally in `socketserver.handle_request/select`, while the watcher repeatedly scans/classifies/realpaths/upserts.

## Root-cause boundary
This proves that the old repeated stable-file full-scan path remains a large CPU/workload cost in the daemon-fork lifecycle. It does **not** reproduce or prove the production permanent main-loop freeze. The next root-cause experiment must add long-running continuous source changes and slow/multiple client conditions while retaining the preconfigured stack capture.

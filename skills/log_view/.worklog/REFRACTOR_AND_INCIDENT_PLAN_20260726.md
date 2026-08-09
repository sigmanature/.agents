# Log Registry refactor direction and incident boundary — 2026-07-26

## Status

- **Implementation is paused.** No code, daemon configuration, system ptrace policy, or runtime process was changed while recording this plan.
- The current `learn_os` daemon is **not healthy**: its PID still listens on the approved LAN address, but local `/health` times out and its durable heartbeat stopped advancing on 2026-07-25 04:08:48.
- The precise root cause of this freeze is **not yet established**.

## Agreed user-facing behavior

1. AI/scripts write logs, results, Markdown, or JSON into watched experiment paths. They do not have to remember `add`, `scan`, or a session-finalizer command.
2. A newly written file appears only after it has stopped changing for the configured stability window.
3. Once a specific file version has been published, later watcher passes do nothing unless that file version changes.
4. A changed file updates its existing registry row identified by path; it must not create a duplicate row.
5. The main experiment view sorts by the stable creation time of the whole experiment/trial directory. Inside an expanded experiment, files sort by their own file-update time.
6. First registry-ingestion time is internal audit information and is not a normal user-visible column.

## Time field contract — retain existing public names

The existing public field names are correct and should remain. The defect is their current value assignment, not their names.

- **`created_at`**: the creation/birth time used for user-facing primary ordering. For files belonging to an experiment/trial, use the owning experiment/trial directory birth time so all rows in that group share the same stable ordering time. For standalone files, use the source file birth time.
- **`updated_at`**: the source file's last content-modification time (`mtime`), used for ordering files inside an experiment.
- **`added_at`**: **remove this field**. It is redundant: it is not used for user sorting, rendering, watcher de-duplication, or source versioning. If a first-ingestion audit is ever needed, derive it from the earliest `changes` journal `upsert.changed_at` for that entry.

The machine-only file-version signature is separate from these public fields:

- **internal indexed signature**: `mtime_ns + size` (or a stronger future signature when needed); used only to decide whether a stable source version needs another registry update.

Registry revision/change time and service heartbeat/start times remain operational metadata, never user sorting fields.

The current code is incorrect because it assigns source-file `mtime` to `entries.created_at` and assigns source-file `mtime_ns` to `entries.updated_at`. This duplicates one source event under two public names and prevents `created_at` from carrying the intended creation-time sorting value.

## Agreed watcher direction

1. Do one bounded baseline reconciliation at daemon startup.
2. Use platform filesystem events as the normal change source (Linux: inotify; native backends on other platforms where available).
3. Queue only changed paths; wait for each changed path to become stable.
4. Compare the stable file version signature with the last successfully indexed signature:
   - same signature: no classify, no SQLite upsert, no revision;
   - changed signature: update the existing path row and emit one revision;
   - new path: add one row and emit one revision.
5. Retain low-frequency reconciliation as a safety net for missed/overflowed events, not as a one-second full-tree polling path.

A per-file processed-version signature eliminates repeated classify/upsert work. It does **not** eliminate `os.walk`; event-driven monitoring is separately required to eliminate steady-state full-tree traversal.

## Confirmed current implementation defect

`registry_scanner.RegistryWatcher._stable_candidates()` records only `(mtime_ns, size, stable_cycles)`. Once `stable_cycles >= 2`, unchanged files are again classified and placed into candidates on every poll. `scan_once()` then passes all candidates to `RegistryStore.upsert_many()`.

This is a confirmed performance/design defect for a workspace with thousands of files.

## Freeze root-cause boundary

The following are confirmed for the current daemon incident:

- approved LAN IP exists and the exact Python PID listens on `10.189.138.248:8765`;
- local `/health` times out; the service status correctly reports `healthy: false`;
- accept queue has accumulated connections;
- durable heartbeat is frozen;
- an independent SQLite `api_meta()` call completes quickly;
- current daemon is CPython 3.13.12 standard GIL build (`Py_GIL_DISABLED=0`, `sys._is_gil_enabled()=True`);
- a short CPU sample found both daemon threads idle in futex waits at that moment;
- direct gdb attach was denied by kernel ptrace policy, which must not be weakened for this incident.

Therefore it is **not proven** that repeated watcher processing is the unique direct cause of the freeze. It is a real defect and a possible contributor, but the stalled main-loop/lock path still needs controlled reproduction and stack evidence.

## Root-cause research sequence (no production restart before evidence plan is agreed)

1. Preserve current incident evidence without changing the daemon.
2. Build an isolated reproduction using the same CPython 3.13.12 runtime, a large representative tree, and the current watcher/server lifecycle.
3. Enable safe preconfigured stack dumps and structured timing in the isolated process; do not depend on production ptrace attachment.
4. Measure separately: tree walk duration, candidate count, classify duration, SQLite batch duration, HTTP health latency, heartbeat forward progress, request queue depth, and thread states.
5. Reproduce the frozen-main-loop symptom before asserting a single root cause.
6. Only then implement and validate the watcher/event/lifecycle refactor against the reproduction.

## Required code comments and API contract documentation

Before implementation is accepted, maintain concise comments and documentation that make the time/API roles unambiguous:

- In the SQLite schema and entry-construction code, document that `created_at` is the experiment/trial creation/birth ordering time, `updated_at` is source-file `mtime`, and `added_at` is removed.
- Document that the internal indexed signature (`mtime_ns + size`) is a watcher-only change detector and must not be exposed as a user time field.
- Document every HTTP route's role: `/health` for readiness, `/api/meta` for lightweight global sync metadata, `/api/sync` for revision deltas, `/api/query` for filtered/paginated data, `/api/entries` for full entries, and `/_refresh` as compatibility/manual scan only.
- Document which API fields are user sorting fields (`created_at`, `updated_at`), operational metadata (`revision`), and internal/non-user details. Removing `added_at` must also remove all dashboard fallback/use sites and API output of that field.
- Add focused tests for these contracts; comments alone are not acceptance evidence.

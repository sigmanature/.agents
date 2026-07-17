# AGENTS.md

## Parallelism Rule

Do not treat every task as a subagent task.
Use the cheapest safe parallelism lever:
1. `multi_tool_use.parallel`
2. batched web/MCP calls
3. `opencode_secure` MCP-backed worker tasks when isolation is actually useful

Use `dispatching-parallel-agents` as the canonical playbook:
- `~/.agents/skills/dispatching-parallel-agents/SKILL.md`

Governance judgment stays in the main thread.
Do not delegate workflow reintegration to an external worker by default.

## Externalization Default

For multi-step debugging, tooling, and artifact-heavy work, assume externalization is a default option, not an exceptional fallback.

At the start of substantive execution, explicitly distinguish:

1. high-cognition tasks that must stay in the main thread
2. bounded SOP tasks that should be externalized when practical

Main-thread work should retain:

- architecture and boundary decisions
- hypothesis and matrix status changes
- path-card updates
- log strategy changes
- root-cause reasoning
- next-step prioritization

Bounded SOP work should prefer MCP-backed workers when inputs, outputs, and acceptance checks are clear.

Bounded externalized work should also include its own task-local verification step when practical.
Do not treat basic smoke validation as main-thread work if the external worker can perform it deterministically and report the result as an artifact or task-record field.

Good default externalization targets:

- index building
- query execution
- packet generation
- artifact collection and preservation
- smoke runs
- other deterministic artifact-producing steps

Do not externalize open-ended bug analysis, hypothesis generation, or matrix judgment as if they were SOP tasks.

## Per-Task Self-Check Table

When working on multi-step experiments with dynamic parameters (kernel knobs, launch flags, sysctl values, profile settings, manifest configs), do not rely on skill defaults or context memory alone. Skill defaults are static; per-task parameter combinations are dynamic and drift across sessions.

The AI MUST maintain a per-task self-check parameter table as a structured file on disk. This table is the authoritative record of "what switches are active in this run, which script owns verification, and whether verification passed."

### Table Location

`<experiment-root>/.worklog/TASK_CHECKPOINT.md` or `<experiment-root>/CHECKPOINT.md`.

### Table Schema

| Column | Meaning |
|---|---|
| Parameter | Name of the knob (RESUME, `uffd_mfill_order2`, zram size, ...) |
| Value | Current active value for this run |
| Domain | Where this parameter lives (kernel cmdline, guest sysfs, CVD launch, manifest, ...) |
| Self-Check | How to verify the value is actually active at runtime (exact command or log pattern) |
| Owner Script | The script responsible for setting AND logging this parameter |
| Status | `ok` / `missing_log` / `failed` / `unknown` |

### Rules

1. **Create on first session.** If the experiment has 3+ dynamic parameters that differ from skill defaults, create the table before any script execution.

2. **Read table before operating.** AI MUST read the table before launching, installing, building, or running tests. The table overrides skill defaults and memory. Do not rely on "the skill says RESUME=true" — read the table.

3. **Table guides script implementation.** Status `missing_log` means the owner script does not yet log or self-check that parameter. This is the actionable signal: add self-check logging to that script, then mark status `ok`. Every row with `missing_log` is a coding task.

4. **Dynamic growth.** When a new parameter is discovered mid-experiment, add a row immediately with status `unknown` or `missing_log`. Do not wait for a natural break.

5. **Survives context compression.** Because the table is a structured file on disk, a new AI session or compressed context can recover the full parameter state by reading the table. No parameter should exist only in the AI's context memory.

6. **Owner script builds the mapping.** Every parameter must have exactly one owner script. If no script exists yet, the status is `unknown` and the next action is to write or designate the owner script.

7. **Audit at task end.** When the experiment concludes, the table serves as the audit record — which parameters were active, verified by which scripts, and any unresolved `missing_log` or `failed` items.

### Example

```markdown
| Parameter | Value | Domain | Self-Check | Owner Script | Status |
|---|---|---|---|---|---|
| RESUME | true | CVD launch | launch.log 无 overlay wipe 行 | cvd_launch_with_adb_proxy.sh | ok |
| uffd_mfill_order2 | 1 (B) / 0 (A) | kernel cmdline | /proc/cmdline grep | cvd_launch wrapper | ok |
| MEMORY_MB | 8192 | CVD launch | guest MemTotal ≈ 8.1 GB | cvd_launch_with_adb_proxy.sh | ok |
| zram size | 8G | guest sysfs | cat /sys/block/zram0/disksize | prepare_cell_device.sh | missing_log |
| zram comp | lzo-rle | guest sysfs | cat /sys/block/zram0/comp_algorithm | prepare_cell_device.sh | missing_log |
| kswapd_order2_threshold | 2048 | guest sysfs | cat /sys/module/kernel/parameters/kswapd_order2_threshold | kswapd_grid_search_b16k.sh | missing_log |
| burst_size | 4 | manifest | run_manifest.json burst_size field | memstress runner | ok |
```

## Lightweight Acceptance Default

For bounded externalized tasks, default acceptance must be lightweight.

Default acceptance path:

1. inspect the worker's self-verification artifact or verification section first
2. inspect the declared artifacts
3. inspect the task record or compact summary
4. check the stated acceptance conditions

Do **not** re-run or re-read the full task by default if:

- the worker already ran bounded self-verification
- the artifacts exist
- the record is structurally valid
- the acceptance contract is satisfied

Escalate to deep acceptance only when:

- expected artifacts are missing
- acceptance checks fail
- the output contradicts current reasoning
- the worker exceeded its bounded scope

Do not let acceptance become a second copy of the original task unless there is concrete reason.

## Parallel Work Contract

Prefer `multi_tool_use.parallel` for independent read-only discovery or verification.
Parallelize `search`; serialize `decide`, `edit`, and governance judgment.

Before each parallel batch, state:
- purpose
- domains
- why it is safe to parallelize
- expected next serial step

After each parallel batch, state:
- findings by domain
- chosen serial action
- governance impact
- workflow changed: yes / no

Do not parallelize:
- `apply_patch`
- commands that write the same files or directories
- commands that share logs, ports, devices, or temp paths
- commands whose outputs depend on each other

## Long time run scripts writing rules
| Rule | Requirement |
|---|---|
| Fail-safe control | Do **not** use `set -e` in the main long-run script. Use `set -u -o pipefail`, and check critical return codes explicitly. |
| Single instance | Use `flock` or an equivalent lock. On start, detect an existing live run and **fail or stop it first**. Never stack runs. |
| Exact process control | Record and manage **PID/PGID**. Use them for `start/stop/status/restart`. Do **not** rely on `pkill -f` / `pgrep -f` as the primary control method. |
| Signal-safe cleanup | Install `trap` for `INT TERM HUP EXIT`. Cleanup must be **idempotent**: send `TERM`, wait with timeout, then `KILL` if needed, and remove lock/pid/state files. |
| Real startup check | "Process started" is **not** "service ready". Require a **readiness check with timeout** before declaring success. |
| Durable state | Persist logs, exit code, start time, and stop reason to disk. `status` must use **PID/PGID + state/heartbeat**, not fragile text matching. |

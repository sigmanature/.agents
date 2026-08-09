# Log View debugging and hang-stack capture

## Installed tools

User-scoped tools for the Conda CPython runtime:

```text
Interpreter: /home/nzzhao/miniconda3/bin/python3.13
py-spy:      0.4.2  (/home/nzzhao/.local/bin/py-spy)
debugpy:     1.8.21
faulthandler: CPython built-in
```

`py-spy 0.4.2` has been verified with a valid one-second child-process capture: 99 samples, 0 errors.

## Critical Linux limitation

This host has:

```text
/proc/sys/kernel/yama/ptrace_scope = 1
```

Therefore `py-spy dump --pid <PID>`, `py-spy record --pid <PID>`, gdb, and strace cannot attach to an independently daemonized process unless the kernel policy permits that tracer relationship. Do **not** weaken the system-wide ptrace policy merely to inspect Log View.

For a controlled reproduction, run the foreground server as a direct child of py-spy:

```bash
PY=/home/nzzhao/miniconda3/bin/python3.13
SPY=$HOME/.local/bin/py-spy
REGISTRY=$HOME/.agents/skills/log_view/log_registry.py
WORKSPACE=/absolute/path/to/isolated-workspace

$SPY record --format speedscope --output /tmp/log-view-profile.json -- \
  "$PY" "$REGISTRY" --workspace "$WORKSPACE" \
  --foreground --host 127.0.0.1 --port 8765 --no-open
```

This is for an isolated foreground reproduction, not the LAN production daemon.

## Required future production capture path

Tool installation alone cannot recover Python frames from a daemon that was started without diagnostics and later freezes. The daemon implementation must preconfigure CPython `faulthandler` at startup:

1. Open a dedicated diagnostic log file before watcher/server threads start.
2. Enable `faulthandler` to that file.
3. Register a reserved diagnostic signal or a bounded watchdog-triggered dump of **all threads**.
4. Log progress boundaries around `handle_request`, watcher scan phases, and SQLite batches.
5. Keep this diagnostic signal local to the host; do not create an unauthenticated network debug endpoint.

With that instrumentation, a future frozen daemon can emit Python stacks without ptrace attach, root, or a kernel-policy change.

## On-demand commands

If ptrace permissions are available for a target process:

```bash
$HOME/.local/bin/py-spy dump --pid <PID>
$HOME/.local/bin/py-spy record --pid <PID> --format speedscope --output /tmp/profile.json
```

`debugpy` is installed for controlled local development only. It must not be enabled by default or bound to a LAN address; any future use must bind loopback and be explicitly requested.

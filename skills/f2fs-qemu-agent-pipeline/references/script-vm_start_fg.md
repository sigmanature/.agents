# vm_start_fg.sh reference

## Path
`.agents/tools/vm_start_fg.sh`

## Purpose
Keep the stdio-based QEMU launcher in one foreground PTY and report QGA-ready
only after the real QEMU process, QMP socket, QGA socket, and handshake all
succeed.

## Usage
```bash
source .vars.sh && exec bash .agents/tools/vm_start_fg.sh --log-dir .worklog/vm
```

## Inputs
- `.vars.sh` with `SCRIPT` pointing at `qemu_start_ori.sh`
- optional `--log-dir DIR`
- optional `--ready-timeout SEC` (default: `90`)
- optional `--qga-sock PATH` and `--qmp-sock PATH`

## Verification sequence
1. Refuse to start if a live `qemu-system-aarch64` already exists.
2. Start `qemu_start_ori.sh` inside the current PTY.
3. Record launcher PID, QEMU PID, process group, console path, and socket paths.
4. Wait for QEMU, QMP, QGA, and `echo qga_ok && uname -a`.
5. Print `status=ready` and retain the PTY until QEMU exits.

## Records
- `guest_console.log`: guest serial console.
- `vm_start_fg.log`: launch, readiness, and exit events.
- `qemu.pid`: live launcher/QEMU PID record.
- `vm_start_fg.state`: live startup state; removed when QEMU exits.

## Failure output
The script prints `status=failed` with `reason=live_qemu`,
`reason=launcher_exit`, or `reason=readiness_timeout`, and names the event and
console logs to inspect.

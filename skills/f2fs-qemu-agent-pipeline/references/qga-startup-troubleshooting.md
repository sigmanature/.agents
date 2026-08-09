# QGA startup troubleshooting

Start the VM with the foreground supervisor:

```bash
source .vars.sh && exec bash .agents/tools/vm_start_fg.sh --log-dir .worklog/vm
```

The VM is usable only after it prints `status=ready`. Its event and console
logs are the evidence for the startup result.

## `reason=live_qemu`

A real QEMU process is already running. Do not create another instance on the
same sockets and forwarded ports. Inspect or intentionally stop that exact
process first.

## `reason=launcher_exit`

`qemu_start_ori.sh` ended before QGA readiness. Read `guest_console.log` and
`vm_start_fg.log`; the former contains guest boot/panic output and the latter
contains the PID and readiness sequence.

## `reason=readiness_timeout`

QEMU, a socket, or the QGA handshake did not become ready within the selected
deadline. Read both logs, then correct the observed issue before starting a
new VM.

## QGA command fails after `status=ready`

Check the stored QEMU PID first. If it is still alive, inspect the guest console
and rerun the QGA handshake. If it is gone, preserve the console and event logs
as the startup/exit evidence before launching a new VM.

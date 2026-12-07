---
name: magisk-su-logging-off
description: "diagnose and stop MagiskSU logging/notification from pinning CPU when Android framework is stopped. use when loadavg is high, many `app_process ... com.android.commands.am.Am start -p com.topjohnwu.magisk ... --es command ...` processes spin at ~100% CPU, or microbench/madvise pageout runs become noisy after `stop` or per-command `adb shell su -c`." 
---

# MagiskSU logging off

## Symptom

After Android framework is stopped (`adb shell su -c stop`, no `system_server`), the device becomes busy:

```text
loadavg: 10-15
top: app_process ... com.android.commands.am.Am start -p com.topjohnwu.magisk ...  90-105% CPU
```

The `--es command` argument shows commands from earlier `su -c` calls:

```text
command stop
command pidof system_server
command cat /sys/block/zram0/comp_algorithm
command swapoff /dev/block/zram0
```

`magiskd` itself is usually only a few percent. The CPU hogs are **MagiskSU
logging helpers**, one per `su` request. They call `am start` to notify the
Magisk app, but ActivityManager (`system_server`) is gone, so they spin and never
exit. They accumulate and can saturate all CPUs.

## Root cause

- `expf` and most host scripts run every node read/write as a separate
  `adb shell su -c ...`.
- Each `su` asks Magisk to log the request to the app.
- With framework stopped, the log delivery (`am start` / content provider)
  cannot complete.
- Magisk stores logging policy per UID in `/data/adb/magisk.db`:

```sql
CREATE TABLE policies (
  uid INT, policy INT, until INT, logging INT, notification INT,
  PRIMARY KEY(uid)
);
```

`uid=2000` is the adb shell; `logging=1` is the usual culprit.

## Fix (verified on Pixel 6, Android 16)

### 1. Check (no root, no new su helper)

```bash
adb -s <SERIAL> shell sh /data/local/tmp/check_magisk_su_helpers.sh
```

Or manually:

```bash
adb -s <SERIAL> shell 'ps -A -o ARGS | grep "com.android.commands.am.Am start -p com.topjohnwu.magisk" | grep -v grep'
adb -s <SERIAL> shell cat /proc/loadavg
```

### 2. Disable logging and notification for all UIDs

Run once as root:

```bash
adb -s <SERIAL> shell 'su -c "magisk --sqlite \"UPDATE policies SET logging=0, notification=0;\""'
```

The `su` itself may create one last helper; that is expected.

### 3. Reboot (required)

Magisk daemon caches policies; DB change alone is not enough in practice.

```bash
adb -s <SERIAL> reboot
adb -s <SERIAL> wait-for-device
```

After boot, verify no helper is created by a new `su`:

```bash
adb -s <SERIAL> shell 'su -c id'
sleep 2
adb -s <SERIAL> shell sh /data/local/tmp/check_magisk_su_helpers.sh
```

Expected:

```text
magisk_su_helpers=0
```

Also verify the DB:

```bash
adb -s <SERIAL> shell 'su -c "magisk --sqlite \"SELECT uid,logging,notification FROM policies;\""'
```

All rows should show `logging=0 notification=0`.

### 4. Clean any survivor

After logging is off, a single root script can kill leftovers without creating
new ones:

```bash
adb -s <SERIAL> push scripts/kill_magisk_su_helpers.sh /data/local/tmp/
adb -s <SERIAL> shell 'su -c "sh /data/local/tmp/kill_magisk_su_helpers.sh"'
```

The script excludes itself from the grep.

## Do not do this

- Do **not** keep issuing per-command `adb shell su -c ...` while framework is
  stopped, even after logging is off; each su still has cost.
- Do **not** run a broad process-name kill (`p[k]ill -f topjohnwu.magisk`) from a shell that is itself being
  logged; it can kill its own parent and exit 137.
- Do **not** assume `notification=0` alone fixes it. The `am start ... --es
  action log` path is controlled by `logging`.

## Preferred experiment pattern

Put all device-side setup and the benchmark in **one device script**, then run:

```bash
adb -s <SERIAL> push one_cell.sh /data/local/tmp/
adb -s <SERIAL> shell 'su -c "sh /data/local/tmp/one_cell.sh"'
```

One su per cell (or per matrix), not one su per node read.

## Framework integration

Before an experiment stops framework or starts a matrix:

1. Run `check_magisk_su_helpers.sh` as shell; if `helpers != 0`, fail with a
   message to run `magisk_su_logging.sh off` + reboot.
2. Optionally call `off` in preflight and reboot once **before** the matrix.
3. After framework stop, do not issue dozens of `su` commands; use a single
   device-side script.
4. Record `logging=0 notification=0` in the run manifest.

Minimal Python check for an expf-style backend:

```python
out = transport.shell(serial, "sh /data/local/tmp/check_magisk_su_helpers.sh")
if "magisk_su_helpers=0" not in out:
    raise RuntimeError("MagiskSU logging helpers active; disable + reboot first")
```

## Restore

To re-enable MagiskSU logging/notification (optional):

```bash
adb -s <SERIAL> shell 'su -c "magisk --sqlite \"UPDATE policies SET logging=1, notification=1;\""'
adb -s <SERIAL> reboot
```

This sets all policies to 1; it does not restore per-UID original values.

## Files

- `scripts/magisk_su_logging.sh` — device-side `status|off|on`
- `scripts/check_magisk_su_helpers.sh` — device-side count/load check, safe as shell
- `scripts/kill_magisk_su_helpers.sh` — device-side one-shot cleanup (root)
- `scripts/adb_magisk_su_off.sh` — host wrapper: disable + reboot + verify

# Host-side udev rules for adb / fastboot (Ubuntu)

Use this when the host sees the device in `lsusb` but `adb devices` shows
`no permissions`, `fastboot devices` is empty, or the device node is `root:root 0644`.

## Fast facts

- Android devices need a rule for the **USB vendor ID**; a vendor-level rule
  (`ATTR{idVendor}=="18d1"`) covers every product ID, including all Pixel
  adb (`18d1:4ee7`) and fastboot (`18d1:4ee0` / `18d1:4ee7`) modes.
- Ubuntu ships maintained rules at `/usr/lib/udev/rules.d/51-android.rules`
  (M0Rf30/android-udev-rules, vendor-level for Google, Xiaomi, MediaTek,
  Qualcomm, etc.). They end with:
  `ENV{adb_user}=="yes", MODE="0660", GROUP="plugdev", TAG+="uaccess"`.
  The user must be in `plugdev` (or have a logind ACL) for this to work.
- Never put `# comment` at the end of a rule line. udev does **not** support
  inline comments; the rule becomes invalid and is silently ignored:
  `systemd-udevd: ... Invalid key/value pair, ignoring.`
  Put the comment on its own line.
- A file in `/etc/udev/rules.d/` **with the same basename** as one in
  `/usr/lib/udev/rules.d/` completely shadows it. A broken hand-written
  `/etc/udev/rules.d/51-android.rules` therefore also disables the distro's
  good file, even for vendors it never mentions.
- `ATTR{...}` matches the device itself; `ATTRS{...}` walks up the parent
  chain. Both work for `SUBSYSTEM=="usb"` device nodes. Mixing a vendor from
  one chip with a product ID from another (e.g. `8087` vendor + `05c6`
  "product") creates a dead rule, not a crash.
- Do not set `MODE="0666"` on non-Android devices (Logitech `046d`, Dell
  `413c`, Intel `8087`, Linux Foundation root hubs `1d6b`). Prefer
  `MODE="0660", GROUP="plugdev", TAG+="uaccess"`.

## Diagnosis

Run the bundled read-only checker:

```bash
/home/nzzhao/.agents/skills/android-adb-workflows/scripts/check_host_android_udev.sh
```

Or manually:

```bash
udevadm verify --no-summary /etc/udev/rules.d/51-android.rules
journalctl -u systemd-udevd --since '-1 day' | grep -i 'Invalid key/value'
ls -l /dev/bus/usb/001/*                     # look for crw-rw-rw- / crw-rw----
id -nG | tr ' ' '\n' | grep -x plugdev
```

## Repair

```bash
# 1) back up / remove the broken shadowing file (restores /usr/lib rules)
sudo mv /etc/udev/rules.d/51-android.rules /etc/udev/rules.d/51-android.rules.bak

# 2) reload rules and re-apply to existing devices
sudo udevadm control --reload
sudo udevadm trigger --subsystem-match=usb --action=change

# 3) unplug and replug the device (fastboot re-enumerates anyway)
```

If extra vendor IDs are really needed, add only those lines in a file with a
**different** name, e.g. `/etc/udev/rules.d/60-android-local.rules`, so it does
not shadow `/usr/lib/udev/rules.d/51-android.rules`.

## Fastboot device not listed: check order

1. `lsusb` must show the device first. If it does not, udev is irrelevant:
   the problem is enumeration (cable, port, hub, power, or the phone is not
   actually in fastboot).
2. Check the node: `ls -l /dev/bus/usb/BBB/DDD`. `root:root 0644` means no
   rule matched; a vendor-level rule is enough for every product ID.
3. Run `sudo fastboot devices` as a decisive test: root sees the device but
   the user does not -> permissions/rules. Neither sees it -> protocol or
   enumeration, not udev.
4. Verify the interface is really fastboot:
   `lsusb -v -d VVVV:PPPP | grep -E 'bInterfaceClass|bInterfaceSubClass|bInterfaceProtocol'`
   Fastboot uses class `ff`, subclass `42`, protocol `03`.
5. adb reporting state `recovery` or `sideload` is not fastboot;
   `fastboot devices` is legitimately empty in those states.
6. Repeated `new full-speed USB device number N` lines **without**
   `New USB device found`, plus `device descriptor read/64, error -71`,
   point to unstable enumeration, not to udev rules.

## Case study (this host, 2026-11-02, Ubuntu 24.04 / udev 255)

- `/home/nzzhao/下载/androids.rules` was syntactically valid (only comma-space
  style warnings) but had never been installed.
- `/etc/udev/rules.d/51-android.rules` was a hand-written copy with a trailing
  `# vendor` comment on 24 of 28 rules. `udevadm verify` flagged all 24 as
  `Invalid key/value pair`; only the four comment-free lines (vendor `2717`
  and `18d1`) worked. That was enough for Pixel adb/fastboot, which is why
  the device nodes were `crw-rw-rw- root plugdev` and `adb devices` worked.
- It also shadowed the distro file. Check with:
  `basename` match between `/etc/udev/rules.d/` and `/usr/lib/udev/rules.d/`.

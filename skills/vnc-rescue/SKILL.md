---
name: vnc-rescue
version: 1.0.0
description: Diagnose and repair x11vnc VNC server on nzzhao-ThinkCentre-M760t (Ubuntu24.04, X11/Intel GPU). Use when VNC is down, unstable, displaying :0/:1 mismatch, Xauth cookie stale, Wayland interfering, or inotify watches exhausted. Covers the full recovery flow from diagnosis to service start.
license: MIT
compatibility: Ubuntu 24.04 with GDM + x11vnc0.9.16. Requires sudo for one-time Wayland→X11 switch and inotify limit bump.
platforms: [linux]
metadata: {"hermes":{"tags":["vnc","x11vnc","gdm","x11","wayland","remote-desktop"],"category":"system","requires_tools":["x11vnc","systemctl","vnc_rescue.sh"],"related_skills":[]},"author":"nzzhao","version":"1.0.0"}
---

# VNC Rescue Skill

Diagnose and repair x11vnc on `nzzhao-ThinkCentre-M760t` (Ubuntu 24.04, X11/Intel GPU).

Use this skill whenever VNC is down, unstable, or after a reboot/login when the user asks to check or fix VNC.

## TL;DR for AI Agents

```bash
# Quick check
~/.local/bin/vnc_rescue.sh diagnose

# Fix everything and start
~/.local/bin/vnc_rescue.sh start
```

## Tool & Commands

| Command | What it does |
|---|---|
| `vnc_rescue.sh diagnose` | Check all prerequisites, report issues (default) |
| `vnc_rescue.sh start` | Auto-fix all issues and start VNC on 5900 |
| `vnc_rescue.sh stop` | Stop VNC service cleanly |
| `vnc_rescue.sh status` | Quick status (service, port, display, inotify) |
| `vnc_rescue.sh restart` | Stop + start |

## Architecture

```
vnc_rescue.sh (orchestrator)
  └─ x11vnc_auto_display.sh (systemd ExecStart wrapper)
       └─ /usr/bin/x11vnc -display :N -rfbauth ~/.vnc/passwd ...
```

- **Service**: `x11vnc.service` (user unit) at `~/.config/systemd/user/x11vnc.service`
- **Service port**: TCP `5900`
- **Password**: `~/.vnc/passwd` (16 bytes, created with `x11vnc -storepasswd`)
- **Xauth source**: `/run/user/<UID>/gdm/Xauthority` (copied to `~/.Xauthority` by service `ExecStartPre`)

## Known Failure Modes & Fixes

### 1. Wayland instead of X11
**Symptom**: `Xorg` not found, `Xwayland` running on `:1024`. x11vnc gets `BadAccess (MIT-SHM)` or auth failure.
**Root cause**: GDM defaults to Wayland on Ubuntu24.04. x11vnc cannot access Xwayland under gdm user.
**Fix**: Set `WaylandEnable=false` in `/etc/gdm3/custom.conf` [daemon], restart gdm. Handled by `vnc_rescue.sh start`.

### 2. Display number drift
**Symptom**: x11vnc `XOpenDisplay(":0") failed`.
**Root cause**: GDM login screen uses `:0`, user session gets `:1` (or higher). Hardcoding the display breaks on relogin.
**Fix**: `x11vnc_auto_display.sh` scans `/tmp/.X11-unix/X*` for sockets owned by the user (not gdm/root). Handled automatically.

### 3. Xauth cookie stale
**Symptom**: `XOpenDisplay` or `X_ShmAttach` failed with auth error.
**Root cause**: MIT-MAGIC-COOKIE changes every session. ~/.Xauthority is out of date.
**Fix**: `ExecStartPre` in service merges from `/run/user/%U/gdm/Xauthority`. As fallback, also tries `/run/user/120/gdm/Xauthority` (gdm UID).

### 4. MIT-SHM denied
**Symptom**: `BadAccess (attempt to access private resource denied)` on `MIT-SHM`.
**Root cause**: Xorg's MIT-SHM extension denies non-session connections.
**Fix**: Always pass `-noshm` to x11vnc. Permanent in service file.

### 5. inotify watch exhaustion
**Symptom**: systemd logs `No space left on device` for inotify cgroup watches. Service won't start.
**Root cause**: Default `max_user_watches` (8192) too low for many containers/devices.
**Fix**: Set to 524288 via `/proc/sys/fs/inotify/max_user_watches`, persisted in `/etc/sysctl.d/99-inotify.conf`. Handled by `vnc_rescue.sh start`.

## Sudo Requirements

The VNC service runs under the user's systemd. Sudo is needed ONLY for:
- Switching Wayland→X11 (one-time: edit `/etc/gdm3/custom.conf` + restart gdm3)
- Bumping inotify limit (one-time: write `/etc/sysctl.d/99-inotify.conf`)

Once configured, the service auto-starts on login without sudo.

## Recovery Flow (for AI)

```
1. Run diagnose → identify issues
2. If Wayland → fix WaylandEnable, restart gdm, wait for Xorg
3. If inotify low → bump limit, persist
4. If display not found → wait for user to login on console
5. If Xauth stale → merge current cookie
6. Install/refresh service file
7. Start service, verify port 5900 listening
```

## Verifying VNC Works

```bash
# Health check (returns 0 if OK)
ss -tlnp | grep 5900 && systemctl --user is-active x11vnc.service

# From remote machine
vncviewer <IP>::5900
```

Get the IP with: `hostname -I | awk '{print $1}'`

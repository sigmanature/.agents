---
name: opencode-v2-coexist
version: 2.0.0
description: Run and upgrade OpenCode v2 alongside a frozen OpenCode v1 on this host. Use whenever the user asks how to update opencode/opencode2, after `opencode upgrade` broke commands or mixed v1/v2 config or databases, or when restoring the `opencode` / `opencode2` / `opencode1` commands.
license: MIT
compatibility: Linux x64 with npm; opencode v2 installed as a standalone binary, v1 frozen at 1.18.x.
platforms: [linux]
metadata: {"author":"nzzhao","version":"2.0.0"}
---

# OpenCode v2 / v1 coexistence and upgrade

## Layout (authoritative)

```
/home/nzzhao/.opencode/cli/                    # on PATH, first entry
    opencode         -> wrapper: v2 (exports OPENCODE_CONFIG_DIR + OPENCODE_DB)
    opencode2        -> symlink to opencode (compat alias)
    opencode1        -> wrapper: v1 (no env overrides, uses default v1 paths)
    opencode-update  -> symlink to this skill's scripts/opencode-update
/home/nzzhao/.opencode/bin/                    # binaries, also on PATH
    opencode2.bin    -> opencode2-v2.1.2.bin   # version-agnostic symlink
    opencode2-v2.1.2.bin                       # real v2 binaries, old ones kept
    opencode2-v2.1.2.bin.unpatched             # pre-export-patch copy, do not delete
    opencode-v1.bin  -> opencode-v1-1.18.35.bin
    opencode.v1-1.18.35.bak                    # original v1 backup, do not delete
    opencode, opencode1, opencode2             # symlinks into ../cli/ (compat for stale PATH)
```

Data separation (must hold for both):

| | config | database |
|---|---|---|
| v2 | `/home/nzzhao/.config/opencode-v2` | `/home/nzzhao/.local/share/opencode/opencode.v2.db` |
| v1 | `/home/nzzhao/.config/opencode` | `/home/nzzhao/.local/share/opencode/opencode.db` |

## Upgrading v2

```sh
opencode-update                 # newest release
opencode-update 2.1.0           # specific version
opencode-update --restart       # also restart the background server
```

The script pulls `@opencode/cli-linux-x64@<ver>` from npm (the real binary; `@opencode/cli` is only a wrapper package), extracts `package/bin/opencode`, stores it as `opencode2-v<ver>.bin`, verifies `--version`, applies the export-name patch below, then atomically repoints `opencode2.bin`. No launcher edits, rollback = point the symlink at an older `opencode2-v*.bin`.

## Session export filename (local patch)

v2.1.x hardcodes the export path inside the compiled TUI:

```
path.join(os.tmpdir(), `session-${crypto.randomUUID()}.${fmt==="markdown"?"md":"json"}`)
```

so every export is `/tmp/session-<random uuid>.md` and cannot be traced back to a session. v1 used `session-<session id>.md`.

`scripts/opencode-patch-export` rewrites that one statement in the binary to
`path.join("/home/nzzhao/exports", ...session-<session id>...)`. It is a
same-length byte replacement (Bun stores module source lengths), smoke-tests the
result with `--version`, and keeps `<bin>.unpatched`.

```sh
opencode-patch-export --check      # show old/new statement, write nothing
opencode-patch-export --dir PATH   # different export directory
opencode-patch-export --bin PATH   # patch a specific binary
```

`opencode-update` re-applies it automatically (skip with `--no-export-patch`); a
failed patch is only a warning. If upstream rewrites the export code the patcher
exits with `upstream changed the export code` and exports fall back to UUID names.
Rollback a single binary: `mv <bin>.unpatched <bin>`.

## Never do this

- **`opencode upgrade` / `opencode2 upgrade`** — the official installer hardcodes `INSTALL_DIR=$HOME/.opencode/bin` and `APP=opencode`, and its generated launcher has no `OPENCODE_CONFIG_DIR` / `OPENCODE_DB`. Result: v1's slot is overwritten and v2 silently falls back to v1's config dir plus v1's 5.9 GB `opencode.db`. Detection also only reports `method: curl` when `process.execPath` *is* `~/.opencode/bin/opencode`, so it is inconsistent with the wrapper layout anyway.
- Deleting `opencode.v1-1.18.35.bak` before a new v1 binary is proven.
- Restarting the background server while a session is live on it (the session's server dies).

## Recovery if the installer already ran

```sh
cd /home/nzzhao/.opencode/bin
mv opencode opencode2-v<installed>.bin          # preserve the v2 binary it dropped
cp opencode.v1-1.18.35.bak opencode && chmod 755 opencode
# then recreate the launchers (see Layout) and re-check both versions
```

## Verification checklist

```sh
opencode --version    # opencode v2.x
opencode debug paths  # config -> ~/.config/opencode-v2, db -> opencode.v2.db
opencode1 --version   # 1.18.35
opencode1 debug paths # config -> ~/.config/opencode
```

See `references/installer-pitfalls.md` for the observed failure output.

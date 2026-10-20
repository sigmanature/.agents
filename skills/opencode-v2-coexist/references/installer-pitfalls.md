# Installer pitfalls observed on this host (2026-10-20)

## What `opencode upgrade` actually does

`opencode upgrade` is not a dry run. With `--method curl` it downloads
`https://opencode.ai/v2/install` and runs it as `bash install --version <v> --no-modify-path`.
The installer hardcodes:

```sh
APP=opencode
INSTALL_DIR=$HOME/.opencode/bin
```

so the artifact always lands on `/home/nzzhao/.opencode/bin/opencode` regardless of which
command (`opencode`, `opencode2`) started the upgrade.

Install-method auto-detection only returns `curl` when
`realpath(process.execPath) == realpath(~/.opencode/bin/opencode)`. A launcher that execs a
differently named binary (`opencode2-v2.0.32.bin`) therefore fails detection and prints
`Could not detect the installation method` unless `--method` is forced.

## Observed damage of one forced curl upgrade (v2)

```
$ cat ~/.opencode/bin/opencode2      # before
#!/bin/sh
export OPENCODE_CONFIG_DIR="${OPENCODE_CONFIG_DIR:-/home/nzzhao/.config/opencode-v2}"
export OPENCODE_DB="${OPENCODE_DB:-/home/nzzhao/.local/share/opencode/opencode.v2.db}"
exec "$(dirname "$0")/opencode2-v2.0.32.bin" "$@"
```

After the upgrade:

- `/home/nzzhao/.opencode/bin/opencode` was replaced by the v2.1.0 binary → **v1 gone from PATH**
- the launcher was rewritten to `exec "$(dirname "$0")/opencode"` → the two env vars were lost,
  so v2 would have read `~/.config/opencode` and the 5.9 GB `~/.local/share/opencode/opencode.db`
- v1 survived only because a manual backup existed (`opencode.v1-1.18.35.bak`)

Recovery that worked: move the new binary aside as `opencode2-v<ver>.bin`, copy the `.bak`
back to `opencode`, rewrite the launcher with both env vars, point it at a version-agnostic
symlink instead of a versioned filename.

## Distribution facts

- `@opencode/cli` (npm, 2.x) is a thin wrapper package: `bin` maps both `opencode` and
  `opencode2` to `bin/opencode.exe`, and the real payload is the optional dependency
  `@opencode/cli-linux-x64` (~204 MB unpacked, tarball ~99 MB) containing `package/bin/opencode`.
- v1 is `@opencode-ai/cli` / `opencode-ai` (1.18.x); v2 is `@opencode/cli` (2.1.0 at time of writing).
- The release zip keeps an artificial mtime (`1985-10-26`), so do not use file timestamps to
  tell versions apart — run `--version`.

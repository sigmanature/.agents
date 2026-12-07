#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod +x "$DIR/scripts/rt.py"
mkdir -p "$HOME/.local/bin"
ln -sf "$DIR/scripts/rt.py" "$HOME/.local/bin/rt"

if [ -x "$HOME/.agents/install_skills.py" ]; then
  python3 "$HOME/.agents/install_skills.py" "$DIR" --scope user || true
fi

echo "installed: $HOME/.local/bin/rt"
"$HOME/.local/bin/rt" --help >/dev/null
echo "ok"

#!/usr/bin/env bash
# Feishu/Lark MCP stdio entrypoint.
#
# Credentials live outside the repo, one value per file, mode 600:
#   ~/.config/lark/app_id      e.g. cli_aa91284d92389beb
#   ~/.config/lark/app_secret  app secret copied from open.feishu.cn
#
# The wrapper only ever passes the secret to lark-mcp via env; it never
# prints it and never puts it on the command line.
set -euo pipefail

CONF_DIR="${LARK_CONF_DIR:-$HOME/.config/lark}"
LARK_MCP_BIN="${LARK_MCP_BIN:-$(command -v lark-mcp || true)}"

if [[ -z "$LARK_MCP_BIN" ]]; then
  for candidate in "$HOME/.nvm/versions/node"/*/bin/lark-mcp; do
    [[ -x "$candidate" ]] && LARK_MCP_BIN="$candidate"
  done
fi

if [[ -z "$LARK_MCP_BIN" ]]; then
  echo "[lark-mcp] lark-mcp binary not found; run: npm i -g @larksuiteoapi/lark-mcp" >&2
  exit 78
fi

if [[ ! -r "$CONF_DIR/app_id" || ! -r "$CONF_DIR/app_secret" ]]; then
  echo "[lark-mcp] missing $CONF_DIR/app_id or $CONF_DIR/app_secret" >&2
  echo "[lark-mcp] fill them, chmod 600, then restart the MCP client" >&2
  exit 78
fi

APP_ID="$(tr -d '[:space:]' < "$CONF_DIR/app_id")"
APP_SECRET="$(tr -d '[:space:]' < "$CONF_DIR/app_secret")"

if [[ -z "$APP_ID" || -z "$APP_SECRET" ]]; then
  echo "[lark-mcp] $CONF_DIR/app_secret is empty; paste the app secret there" >&2
  exit 78
fi

export APP_ID APP_SECRET

exec "$LARK_MCP_BIN" mcp \
  --token-mode "${LARK_TOKEN_MODE:-auto}" \
  --language zh \
  "$@"

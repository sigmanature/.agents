#!/usr/bin/env bash
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER="${ROOT_DIR}/vscode_tools_mcp_server.py"
STATE_DIR="${VSCODE_TOOLS_MCP_STATE_DIR:-$HOME/.local/state/vscode-tools-mcp}"
export VSCODE_TOOLS_MCP_LOG="${VSCODE_TOOLS_MCP_LOG:-${STATE_DIR}/server.log}"

mkdir -p "${STATE_DIR}"
PYTHONUNBUFFERED=1 exec python3 -u "${SERVER}" "$@"

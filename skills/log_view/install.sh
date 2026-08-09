#!/usr/bin/env bash
# Log View 用户级安装脚本：把 `log_view` 命令安装到 ~/.local/bin（不碰系统目录）。
# 安装后敲 `log_view`（或 `log_view .`）即可启动当前工作区看板并自动打开浏览器。
set -u -o pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="${SKILL_DIR}/log_registry.py"
BIN_DIR="${HOME}/.local/bin"
BIN_NAME="log_view"
SHELL_RC_CANDIDATES=("${HOME}/.bashrc" "${HOME}/.zshrc" "${HOME}/.profile")

if [[ ! -f "${BACKEND}" ]]; then
    echo "[!] backend not found: ${BACKEND}" >&2
    exit 1
fi

mkdir -p "${BIN_DIR}"

cat > "${BIN_DIR}/${BIN_NAME}" <<EOF
#!/usr/bin/env bash
# Log View — user-level command installed by ${SKILL_DIR}/install.sh
exec python3 "${BACKEND}" "\$@"
EOF
chmod +x "${BIN_DIR}/${BIN_NAME}"

echo "[+] installed: ${BIN_DIR}/${BIN_NAME}"
echo "[+] backend:   ${BACKEND}"

if printf '%s\n' "$PATH" | tr ':' '\n' | grep -Fqx "${BIN_DIR}"; then
    echo "[=] ${BIN_DIR} already in PATH"
else
    for rc in "${SHELL_RC_CANDIDATES[@]}"; do
        if [[ -f "${rc}" ]] && ! grep -q 'local/bin' "${rc}" 2>/dev/null; then
            printf '\nexport PATH="${HOME}/.local/bin:${PATH}"\n' >> "${rc}"
            echo "[+] added PATH export to ${rc} (重新打开终端后生效)"
            break
        fi
    done
fi

echo
echo "用法:"
echo "  log_view                启动当前工作区看板并自动打开浏览器"
echo "  log_view .              显式指定当前目录为工作区（同上）"
echo "  log_view <dir>          用指定目录作为工作区启动"
echo "  log_view --stop         停止看板服务"
echo "  log_view --status       查看运行状态"
echo "卸载: rm ${BIN_DIR}/${BIN_NAME}"

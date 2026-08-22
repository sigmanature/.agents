#!/usr/bin/env bash
# collect-vscode-crash-evidence.sh
# 一键收集 VSCode 崩溃证据包：崩溃转储(dmp)、各进程日志、highlight 扩展日志与代码版本，
# 并生成崩溃时间线摘要。用法：collect-vscode-crash-evidence.sh [天数，默认 2]
set -u -o pipefail

DAYS="${1:-2}"
TS=$(date +%Y%m%d_%H%M%S)
OUT_DIR="$HOME/vscode-crash-evidence-$TS"
CODE_LOGS="$HOME/.config/Code/logs"
CRASHPAD="$HOME/.config/Code/Crashpad"
HIGHLIGHT_LOG="$HOME/.config/opencode/vscode-highlight.log"
EXT_DIR="$HOME/.vscode/extensions/opencode-local.opencode-code-highlight-0.0.1"

mkdir -p "$OUT_DIR/logs" "$OUT_DIR/crashpad" "$OUT_DIR/ext"
rm -f "$OUT_DIR/summary.txt"

# 1) 收集最近 N 天的 VSCode 会话日志（main / renderer / exthost）
FOUND_LOGS=0
while IFS= read -r sess; do
  sess_name=$(basename "$sess")
  mkdir -p "$OUT_DIR/logs/$sess_name"
  (cd "$CODE_LOGS" && find "$sess_name" -maxdepth 3 -name "*.log" -size -50M -exec cp --parents {} "$OUT_DIR/logs/" \;) 2>/dev/null
  [ -n "$(find "$OUT_DIR/logs/$sess_name" -type f 2>/dev/null)" ] && FOUND_LOGS=1
done < <(find "$CODE_LOGS" -maxdepth 1 -mindepth 1 -type d -mtime -"$DAYS" 2>/dev/null)

# 2) 收集崩溃转储
DMP_COUNT=0
while IFS= read -r f; do
  cp "$f" "$OUT_DIR/crashpad/"
  DMP_COUNT=$((DMP_COUNT + 1))
done < <(find "$CRASHPAD/completed" -name "*.dmp" -mtime -"$DAYS" 2>/dev/null)
find "$CRASHPAD/completed" -name "*.meta" -mtime -"$DAYS" -exec cp {} "$OUT_DIR/crashpad/" \; 2>/dev/null

# 3) highlight 扩展日志与代码版本
[ -f "$HIGHLIGHT_LOG" ] && cp "$HIGHLIGHT_LOG" "$OUT_DIR/vscode-highlight.log"
if [ -f "$EXT_DIR/extension.js" ]; then
  cp "$EXT_DIR/extension.js" "$OUT_DIR/ext/extension.js"
  md5sum "$EXT_DIR/extension.js" >> "$OUT_DIR/summary.txt"
fi

# 4) 摘要：崩溃时间线 + 渲染器崩溃记录 + 扩展宿主崩溃记录
{
  echo "=== VSCode crash evidence collected at $TS (last $DAYS day(s)) ==="
  echo "dmp files: $DMP_COUNT, log sessions: $FOUND_LOGS"
  echo
  echo "--- Crash timeline (dmp time, process type, file) ---"
  for f in "$OUT_DIR"/crashpad/*.dmp; do
    [ -e "$f" ] || continue
    src="$CRASHPAD/completed/$(basename "$f")"
    t=$(stat -c %y "$src" | cut -d. -f1)
    p=$(strings "$f" | rg -o "extensionHost|renderer|gpu" || true)
    p=$(printf '%s\n' "$p" | head -1)
    [ -n "$p" ] || p=other
    printf "%s  %-14s %s\n" "$t" "$p" "$(basename "$f")"
  done | sort
  echo
  echo "--- renderer/gpu process crashes from main.log ---"
  rg --no-filename "renderer process gone|gpu process gone" "$OUT_DIR"/logs/*/main.log 2>/dev/null | sort -u
  echo
  echo "--- extension host unresponsive / terminated records ---"
  rg --no-filename -i "unresponsive|terminated unexpectedly" "$OUT_DIR"/logs/*/*/*.log 2>/dev/null | head -20
  echo
  echo "--- highlight extension log tail (if any) ---"
  [ -f "$OUT_DIR/vscode-highlight.log" ] && tail -30 "$OUT_DIR/vscode-highlight.log"
} | tee "$OUT_DIR/summary.txt"

PKG="$OUT_DIR.tar.gz"
tar -czf "$PKG" -C "$HOME" "$(basename "$OUT_DIR")"
echo
echo "Evidence bundle: $PKG"
echo "Summary:         $OUT_DIR/summary.txt"

#!/bin/bash
# pixel_android17 → 2026-07-31 初始组合（63 项目 sha 级钉住）一键恢复
# 用法: bash restore_pinned_0731.sh [workspace_root]
set -e
WS=${1:-${WS:-/home/nzzhao/learn_os/pixel_android17}}
HERE=$(cd "$(dirname "$0")" && pwd)
TSV="$HERE/pinned-raviole-20260731.tsv"
XML="$HERE/pinned-raviole-20260731.xml"

cd "$WS"
[ -f "$TSV" ] || { echo "missing $TSV"; exit 1; }
[ -f "$XML" ] || { echo "missing $XML"; exit 1; }

echo "== checkout 63 projects to 2026-07-31 shas =="
n=0
while IFS=$'\t' read -r p sha; do
  [ -n "$p" ] || continue
  git -C "$p" checkout -f "$sha" >/dev/null
  n=$((n+1))
done < "$TSV"
echo "checked out: $n"

echo "== enable pinned manifest =="
cp "$XML" "$WS/.repo/manifests/pinned-raviole-20260731.xml"
ln -sf manifests/pinned-raviole-20260731.xml "$WS/.repo/manifest.xml"
readlink "$WS/.repo/manifest.xml"

echo "== verify =="
grep -P '^common\t' "$TSV" | sed 's/^/  /'
repo manifest -r | head -6
echo "done. (如需回到分支跟踪: repo init -m default.xml)"

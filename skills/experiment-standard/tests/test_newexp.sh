#!/usr/bin/env bash
# test_newexp.sh — D3 单测：newexp.sh 生成器 + provenance.py 聚合 + SMOKE.txt 汇总
# 不碰真实 .worklog 数据：全部在 mktemp 临时目录中；check_layout 按 SOP §3 规则 mock。
set -u -o pipefail

TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_ROOT="$(cd "$TEST_DIR/.." && pwd)"
NEWEXP="$SKILL_ROOT/scripts/newexp.sh"
PYTEST="$TEST_DIR/test_provenance.py"
RESULTS="$SKILL_ROOT/tests/results/D3"
mkdir -p "$RESULTS"

PASS=0
FAIL=0
FAILURES=()

ok() { PASS=$((PASS + 1)); printf 'PASS %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); FAILURES+=("$1"); printf 'FAIL %s\n' "$1"; }

# mock_check_layout — 按 SOP §3 的 check_topic 规则自检：
#   1) 主题顶层须有 PARAMS.md
#   2) 轮次须在 rounds/ 下
#   3) 报告 .docx 须在主题顶层
#   4) .worklog 根不得有散落 latest-* / *.env / *.printed
#   5) 每轮须有 manifest.json
# 返回 0 = 合规（无违规），非 0 = 违规
mock_check_layout() {
    local topic_dir="$1"
    local violations=0
    local r
    [ -f "$topic_dir/PARAMS.md" ] || { echo "缺 PARAMS.md"; violations=1; }
    [ -d "$topic_dir/rounds" ] || { echo "缺 rounds/"; violations=1; }
    ls "$topic_dir"/*.docx >/dev/null 2>&1 || { echo "主题顶层缺 .docx 报告位"; violations=1; }
    local wl_root
    wl_root="$(dirname "$topic_dir")"
    ls "$wl_root"/latest-* "$wl_root"/*.env "$wl_root"/*.printed >/dev/null 2>&1 && {
        echo ".worklog 根有散落 latest-*/*.env/*.printed"; violations=1; }
    for r in "$topic_dir"/rounds/*/; do
        [ -d "$r" ] || continue
        [ -f "$r/manifest.json" ] || { echo "轮次缺 manifest.json: $r"; violations=1; }
    done
    return "$violations"
}

TMP="$(mktemp -d -t newexp_d3_XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

# ---------- 用例 1：默认建主题（round1）结构完整且过 check_layout ----------
BASE="$TMP/work1"
mkdir -p "$BASE"
if "$NEWEXP" demo_topic --base "$BASE" --toollog "$TMP/toollog/newexp.log" >"$TMP/out1.txt" 2>&1; then
    ok "用例1: newexp.sh 默认建主题退出码 0"
else
    bad "用例1: newexp.sh 默认建主题退出码非 0"; cat "$TMP/out1.txt" >>"$TMP/fail1.txt"
fi

TP="$BASE/.worklog/demo_topic"
for f in PARAMS.md ARCHITECT.md paths.env; do
    [ -f "$TP/$f" ] && ok "用例1: $f 存在" || bad "用例1: 缺 $f"
done
ls "$TP"/*.docx >/dev/null 2>&1 && ok "用例1: 报告占位 .docx 在主题顶层" || bad "用例1: 报告占位 .docx 缺失"
for d in logs samples; do
    [ -d "$TP/rounds/round1/$d" ] && ok "用例1: rounds/round1/$d 存在" || bad "用例1: 缺 rounds/round1/$d"
done
[ -f "$TP/rounds/round1/manifest.json" ] && ok "用例1: 每轮 manifest.json 存在" || bad "用例1: 轮次缺 manifest.json"

if mock_check_layout "$TP"; then
    ok "用例1: check_layout 全规则通过（0 违规）"
else
    bad "用例1: check_layout 有违规"
fi

# ---------- 用例 2：--round 指定轮次名 ----------
BASE2="$TMP/work2"
mkdir -p "$BASE2"
if "$NEWEXP" custom --round burst4 --base "$BASE2" --toollog "$TMP/toollog/newexp2.log" >"$TMP/out2.txt" 2>&1; then
    ok "用例2: --round 退出码 0"
else
    bad "用例2: --round 退出码非 0"
fi
[ -d "$BASE2/.worklog/custom/rounds/burst4/logs" ] && ok "用例2: rounds/burst4 已建" || bad "用例2: rounds/burst4 未建"
[ -d "$BASE2/.worklog/custom/rounds/round1" ] && bad "用例2: 不应存在默认 round1" || ok "用例2: 无多余默认 round1"

# ---------- 用例 3：--from manifest 往返重建 ----------
BASE3="$TMP/work3"
mkdir -p "$BASE3" "$TMP/src"
SRC_MANIFEST="$TMP/src/manifest.json"
python3 - "$SRC_MANIFEST" <<'PY'
import json, sys
m = {
    "schema_version": 1,
    "round_name": "restored",
    "config": {"mode": "aggressive", "order": 0},
    "fingerprint": "abc123",
    "created_at": "2026-08-09T00:00:00+08:00",
}
json.dump(m, open(sys.argv[1], "w"), indent=2)
PY
if "$NEWEXP" restored --from manifest "$SRC_MANIFEST" --base "$BASE3" --toollog "$TMP/toollog/newexp3.log" >"$TMP/out3.txt" 2>&1; then
    ok "用例3: --from manifest 退出码 0"
else
    bad "用例3: --from manifest 退出码非 0"; cat "$TMP/out3.txt" >>"$TMP/fail3.txt"
fi
RESTORED_MAN="$BASE3/.worklog/restored/rounds/restored/manifest.json"
[ -f "$RESTORED_MAN" ] && ok "用例3: 用 manifest.round_name 重建轮次" || bad "用例3: 未用 manifest.round_name 重建轮次"
if [ -f "$RESTORED_MAN" ]; then
    RR="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['round_name'])" "$RESTORED_MAN")"
    [ "$RR" = "restored" ] && ok "用例3: 重建 manifest round_name 一致" || bad "用例3: 重建 round_name=$RR 不一致"
    grep -q 'aggressive' "$RESTORED_MAN" && ok "用例3: full_config 保留（往返成功）" || bad "用例3: full_config 丢失"
    [ -d "$BASE3/.worklog/restored/rounds/restored/logs" ] && ok "用例3: 重建轮次目录完整" || bad "用例3: 重建轮次目录不完整"
fi

# ---------- 用例 4：check_layout mock 能识别违规（自检有效性） ----------
TMP4="$TMP/work4"
mkdir -p "$TMP4"
"$NEWEXP" bad_topic --base "$TMP4" --toollog "$TMP/toollog/newexp4.log" >/dev/null 2>&1
rm -f "$TMP4/.worklog/bad_topic/PARAMS.md"
if mock_check_layout "$TMP4/.worklog/bad_topic"; then
    bad "用例4: 删掉 PARAMS.md 后 mock 应报违规"
else
    ok "用例4: mock 识别缺 PARAMS.md 违规"
fi

# ---------- 用例 5：非法主题名 / 缺参数 ----------
if "$NEWEXP" "bad/topic" --base "$TMP" --toollog "$TMP/toollog/newexp5.log" >/dev/null 2>&1; then
    bad "用例5: 非法主题名应拒绝"
else
    ok "用例5: 非法主题名被拒绝"
fi
if "$NEWEXP" --base "$TMP" --toollog "$TMP/toollog/newexp6.log" >/dev/null 2>&1; then
    bad "用例5: 缺主题名应拒绝"
else
    ok "用例5: 缺主题名被拒绝"
fi

# ---------- 用例 6：toollog 被写 ----------
[ -f "$TMP/toollog/newexp.log" ] && ok "用例6: newexp toollog 已写" || bad "用例6: newexp toollog 未写"

# ---------- 用例 7：重复运行不覆盖用户文件（幂等） ----------
BASE7="$TMP/work7"
mkdir -p "$BASE7"
"$NEWEXP" idem --base "$BASE7" --toollog "$TMP/toollog/newexp7.log" >/dev/null 2>&1
printf 'user-edit\n' >> "$BASE7/.worklog/idem/PARAMS.md"
"$NEWEXP" idem --base "$BASE7" --toollog "$TMP/toollog/newexp7b.log" >/dev/null 2>&1
tail -1 "$BASE7/.worklog/idem/PARAMS.md" | grep -q 'user-edit' && ok "用例7: 重复运行未覆盖 PARAMS.md" || bad "用例7: 重复运行覆盖了 PARAMS.md"

# ---------- provenance.py 单测聚合 ----------
PY_OUT="$(python3 "$PYTEST" 2>&1)"
PY_STATUS=$?
printf '%s\n' "$PY_OUT" > "$TMP/pytest_out.txt"
PY_LINE="$(printf '%s\n' "$PY_OUT" | grep '^PROV_RESULT ' | tail -1)"
if [ -z "$PY_LINE" ]; then
    PY_PASS=0
    PY_FAIL=1
    FAILURES+=("test_provenance.py 无 PROV_RESULT 行（rc=$PY_STATUS）")
else
    PY_PASS="$(printf '%s\n' "$PY_LINE" | sed -n 's/^PROV_RESULT pass=\([0-9]*\).*/\1/p')"
    PY_FAIL="$(printf '%s\n' "$PY_LINE" | sed -n 's/^PROV_RESULT pass=\([0-9]*\) fail=\([0-9]*\)$/\2/p')"
    printf 'PASS test_provenance.py: pass=%s fail=%s\n' "$PY_PASS" "$PY_FAIL"
fi

# ---------- 汇总 SMOKE.txt ----------
{
    printf 'D3 SMOKE — %s %s\n' "$(date '+%F %T %z')"
    printf 'test_newexp.sh:    pass=%d fail=%d\n' "$PASS" "$FAIL"
    printf 'test_provenance.py: pass=%s fail=%s\n' "$PY_PASS" "$PY_FAIL"
    printf 'TOTAL: pass=%d fail=%d\n' "$((PASS + PY_PASS))" "$((FAIL + PY_FAIL))"
    if [ "${#FAILURES[@]}" -gt 0 ] || [ "$PY_FAIL" -gt 0 ]; then
        printf '失败摘要:\n'
        for f in "${FAILURES[@]:-}"; do [ -n "$f" ] && printf '  - %s\n' "$f"; done
        [ -n "$PY_LINE" ] && [ "$PY_FAIL" -gt 0 ] && printf '  - test_provenance.py 失败明细见 %s\n' "$TMP/pytest_out.txt"
    else
        printf '失败摘要: 无\n'
    fi
} > "$RESULTS/SMOKE.txt"

printf 'SMOKE 已写: %s\n' "$RESULTS/SMOKE.txt"
exit 0

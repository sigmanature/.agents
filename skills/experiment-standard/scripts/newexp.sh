#!/usr/bin/env bash
# newexp.sh — 主题/轮次生成器（D3, C5）
# 用法: newexp.sh <主题> [--round <轮次名>] [--from manifest <manifest.json 路径>]
#                  [--base <工作根目录>] [--toollog <日志路径>]
# 建出 .worklog/<主题>/{PARAMS.md, ARCHITECT.md, paths.env, 报告占位.docx}
#        + rounds/<轮次>/{logs/, samples/, manifest.json}
set -u -o pipefail

SKILL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIB_DIR="$SKILL_ROOT/lib"

BASE="$(pwd)"
TOPIC=""
ROUND_NAME=""
FROM_MANIFEST=""
TOOLLOG="$SKILL_ROOT/event_layer/toollog/newexp.log"

usage() {
    printf '%s\n' "用法: newexp.sh <主题> [--round <轮次名>] [--from manifest <路径>] [--base <工作根目录>] [--toollog <日志路径>]" >&2
}

log() {
    printf '%s %s\n' "$(date '+%F %T %z')" "$*" >> "$TOOLLOG" 2>/dev/null || true
}

mkdir -p "$(dirname "$TOOLLOG")" 2>/dev/null || true

while [ $# -gt 0 ]; do    case "$1" in
        --round)
            ROUND_NAME="${2:-}"
            [ -n "$ROUND_NAME" ] || { usage; exit 2; }
            shift 2
            ;;
        --from)
            shift
            if [ "${1:-}" = "manifest" ]; then
                FROM_MANIFEST="${2:-}"
                [ -n "$FROM_MANIFEST" ] || { usage; exit 2; }
                shift 2
            else
                FROM_MANIFEST="${1:-}"
                [ -n "$FROM_MANIFEST" ] || { usage; exit 2; }
                shift
            fi
            ;;
        --base)
            BASE="${2:-}"
            [ -n "$BASE" ] || { usage; exit 2; }
            shift 2
            ;;
        --toollog)
            TOOLLOG="${2:-}"
            [ -n "$TOOLLOG" ] || { usage; exit 2; }
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            [ -z "$TOPIC" ] && TOPIC="$1" || { usage; exit 2; }
            shift
            ;;
    esac
done

[ -n "$TOPIC" ] || { usage; exit 2; }
case "$TOPIC" in
    *[!A-Za-z0-9_.-]*|.*)
        log "newexp.sh: 主题名非法: $TOPIC（只允许字母数字 _ . -，不能以 . 开头）"
        printf '%s\n' "主题名非法: $TOPIC" >&2
        exit 2
        ;;
esac
[ -d "$BASE" ] || { printf '%s\n' "工作根目录不存在: $BASE" >&2; exit 2; }

mkdir -p "$(dirname "$TOOLLOG")" 2>/dev/null || true

TOPIC_DIR="$BASE/.worklog/$TOPIC"
mkdir -p "$TOPIC_DIR/rounds"
[ -d "$TOPIC_DIR" ] || { log "newexp.sh: 无法创建主题目录 $TOPIC_DIR"; printf '%s\n' "无法创建 $TOPIC_DIR" >&2; exit 1; }

# --- 模板文件（已存在则不覆盖，避免破坏用户手改内容）---
if [ ! -f "$TOPIC_DIR/PARAMS.md" ]; then
cat > "$TOPIC_DIR/PARAMS.md" <<'MD'
# PARAMS.md — 参数游标表（唯一手改点）

## 参数表（六列：参数 | 值 | 域 | 自检 | 责任脚本 | 状态）

| 参数 | 值 | 域 | 自检 | 责任脚本 | 状态 |
|---|---|---|---|---|---|
| 示例参数 | 示例值 | 示例域 | 示例自检命令 | 示例脚本 | unknown |

## 轮次表（三列：轮次 | 说明 | override）

| 轮次 | 说明 | override |
|---|---|---|
| round1 | 示例说明 | {} |
MD
fi

if [ ! -f "$TOPIC_DIR/ARCHITECT.md" ]; then
cat > "$TOPIC_DIR/ARCHITECT.md" <<'MD'
# <主题> 架构说明

## 最小用户需求集合
- （待填写：用户要得到什么结果、哪些自动完成、哪些人工判断）

## 最终交互体验
- （待填写：从用户输入到用户看到结果的顺序）

## 需求到架构的映射
- （待填写：每个需求对应哪个文件、负责什么）

## 最小数据与状态
- （待填写：每个字段/文件保存什么、何时删除）

## 可行性边界与取舍
- （待填写：哪些可机械验证、哪些需人工判断）
MD
fi

if [ ! -f "$TOPIC_DIR/paths.env" ]; then
cat > "$TOPIC_DIR/paths.env" <<'ENV'
# paths.env — 集约路径（消灭散落 latest-*.env / *.printed）
TOPIC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROUNDS_DIR="$TOPIC_DIR/rounds"
ENV
fi

# 报告位占位（check_layout 规则：报告 .docx 须在主题顶层）
REPORT_PLACEHOLDER="$TOPIC_DIR/${TOPIC}_report_placeholder.docx"
[ -e "$REPORT_PLACEHOLDER" ] || touch "$REPORT_PLACEHOLDER"

# --- 建轮次：rounds/<轮次>/{logs/, samples/, manifest.json} ---
make_round() {
    local name="$1"
    local rdir="$TOPIC_DIR/rounds/$name"
    mkdir -p "$rdir/logs" "$rdir/samples"
    if [ ! -f "$rdir/manifest.json" ]; then
        if ! python3 - "$rdir" "$name" <<'PY'
import datetime
import json
import os
import sys

rdir, name = sys.argv[1], sys.argv[2]
manifest = {
    "schema_version": 1,
    "round_name": name,
    "config": {},
    "fingerprint": "",
    "created_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
}
with open(os.path.join(rdir, "manifest.json"), "w") as f:
    json.dump(manifest, f, indent=2, ensure_ascii=False)
PY
        then
            log "newexp.sh: 生成 $rdir/manifest.json 失败"
            printf '%s\n' "生成 $rdir/manifest.json 失败" >&2
            return 1
        fi
    fi
    log "newexp.sh: 轮次已建 $rdir"
    printf '%s\n' "轮次已建: $rdir"
}

# --- --from manifest：读回快照，一步重建配置（优先 params_lib，缺则 stdlib fallback）---
RESTORED_ROUND=""
if [ -n "$FROM_MANIFEST" ]; then
    [ -f "$FROM_MANIFEST" ] || { printf '%s\n' "manifest 不存在: $FROM_MANIFEST" >&2; log "newexp.sh: manifest 不存在 $FROM_MANIFEST"; exit 2; }
    PY_OUT="$(python3 - "$FROM_MANIFEST" "$LIB_DIR" 2>"$TOOLLOG.pyerr" <<'PY'
import json
import os
import sys

manifest_path, lib_dir = sys.argv[1], sys.argv[2]
try:
    sys.path.insert(0, lib_dir)
    import params_lib
    full_config = params_lib.from_manifest(manifest_path)
except Exception:
    with open(manifest_path) as f:
        m = json.load(f)
    full_config = m.get("config", m.get("full_config", {}))
with open(manifest_path) as f:
    round_name = json.load(f).get("round_name", "")
print(round_name)
print(json.dumps(full_config, sort_keys=True))
PY
echo "PY_RC=$?")"
    PY_RC="$(printf '%s\n' "$PY_OUT" | grep '^PY_RC=' | tail -1 | sed 's/PY_RC=//')"
    if [ "$PY_RC" != "0" ]; then
        log "newexp.sh: from_manifest 读取失败 $FROM_MANIFEST（rc=$PY_RC，详见 $TOOLLOG.pyerr）"
        printf '%s\n' "from_manifest 读取失败: $FROM_MANIFEST" >&2
        exit 1
    fi
    RESTORED_ROUND="$(printf '%s\n' "$PY_OUT" | grep -v '^PY_RC=' | sed -n '1p')"
    log "newexp.sh: --from manifest 读回 round_name=$RESTORED_ROUND src=$FROM_MANIFEST"
fi

if [ -n "$RESTORED_ROUND" ] && [ -z "$ROUND_NAME" ]; then
    ROUND_NAME="$RESTORED_ROUND"
fi
ROUND_NAME="${ROUND_NAME:-round1}"

if ! make_round "$ROUND_NAME"; then
    exit 1
fi

if [ -n "$FROM_MANIFEST" ]; then
    NEW_MANIFEST="$TOPIC_DIR/rounds/$ROUND_NAME/manifest.json"
    cp "$FROM_MANIFEST" "$NEW_MANIFEST"
    # 重建轮次名以 --round 为准时，修正快照里的 round_name
    if [ "$ROUND_NAME" != "$RESTORED_ROUND" ]; then
        python3 - "$NEW_MANIFEST" "$ROUND_NAME" <<'PY'
import json
import sys

path, name = sys.argv[1], sys.argv[2]
with open(path) as f:
    d = json.load(f)
d["round_name"] = name
with open(path, "w") as f:
    json.dump(d, f, indent=2, ensure_ascii=False)
PY
    fi
    log "newexp.sh: --from manifest 已重建配置 -> $NEW_MANIFEST"
    printf '%s\n' "已从 manifest 重建配置 -> $NEW_MANIFEST"
fi

log "newexp.sh: 完成 topic=$TOPIC round=$ROUND_NAME base=$BASE"
printf '%s\n' "完成: $TOPIC_DIR"

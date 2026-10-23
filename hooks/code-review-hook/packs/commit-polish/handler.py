#!/usr/bin/env python3
"""commit-polish pack handler: before 阶段改写 git commit -m 的提交信息。

引擎按 stage/tool/selector 选中本包后调用 mutate(args, pack, ctx);
返回需要覆盖的 command, 没有改写时返回 None (fail-open)。

本包还负责记录 pre-commit HEAD, 供 review-commit 包在 after 阶段核对
commit 是否真的发生。只有 review-commit 启用时才写状态, 并顺手清理过期
状态文件, 避免审核关闭时状态目录只增不减。
"""

import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HOOK_DIR = Path(__file__).resolve().parent
BASE_DIR = HOOK_DIR.parents[1]
sys.path.insert(0, str(BASE_DIR))
import gemini_client  # noqa: E402

RULES_FILE = HOOK_DIR / "rules.md"
LOG_FILE = HOOK_DIR / "hook.log"
STATE_DIR = BASE_DIR / "commit_state"

GIT_COMMIT_RE = re.compile(r"\bgit\b[^|;&]*\bcommit\b")
TRAILER_RE = re.compile(
    r"(?m)^(Signed-off-by|Reviewed-by|Acked-by|Tested-by|Reported-by|"
    r"Suggested-by|Co-developed-by|Fixes|Cc|Link):")
GIT_C_DIR_RE = re.compile(r"\bgit\s+-C\s+(\S+)")
STATE_TTL_SEC = 3600


def log(msg: str) -> None:
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except OSError:
        pass


def run_git(directory: str, *args: str) -> str:
    try:
        res = subprocess.run(["git", "-C", directory or ".", *args],
                             capture_output=True, text=True, timeout=10)
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def review_commit_on(cfg: dict) -> bool:
    unit = (cfg.get("units") or {}).get("review-commit")
    if isinstance(unit, dict):
        return unit.get("enabled") is not False
    return bool(cfg.get("commit_review_enabled", True))


def prune_state() -> None:
    now = time.time()
    try:
        for path in STATE_DIR.glob("*.json"):
            if now - path.stat().st_mtime > STATE_TTL_SEC:
                path.unlink()
    except OSError:
        pass


def record_head(cmd: str, call_id: str) -> None:
    if not call_id:
        return
    m = GIT_C_DIR_RE.search(cmd)
    if m:
        directory = m.group(1).strip("'\"")
    else:
        cds = re.findall(r"(?:^|&&|;|\|\|)\s*cd\s+(\S+)", cmd)
        directory = cds[-1].strip("'\"") if cds else ""
    head = run_git(directory, "rev-parse", "HEAD")
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        prune_state()
        (STATE_DIR / f"{call_id}.json").write_text(json.dumps(
            {"head": head, "dir": directory,
             "ts": datetime.now().isoformat(timespec="seconds")}),
            encoding="utf-8")
    except OSError as exc:
        log(f"state write failed: {exc!r}")


def polish_message(message: str, pack: dict) -> str | None:
    if os.environ.get("COMMIT_POLISH_FAKE"):
        return "polished subject\n\npolished body"
    system = (pack.get("rule_text") or RULES_FILE.read_text(encoding="utf-8")) + (
        "\nOutput strict JSON only, newlines escaped as \\n:\n"
        '[{"id":0,"comment":"<rewritten commit message>"}]'
    )
    reply_text = gemini_client.call_gemini(
        system, json.dumps({"message": message}, ensure_ascii=False),
        timeout=pack.get("timeout") or None)
    parsed = gemini_client.parse_reply(reply_text)
    return parsed.get(0)


MSG_ARG_RE = re.compile(
    r"(?P<flag>-m|--message)(?P<sp>\s+)"
    r'(?:"(?P<dq>(?:[^"\\]|\\.)*)"'
    r"|'(?P<sq>(?:[^'\\]|\\.)*)'"
    r"|(?P<bare>\S+))"
)
SEG_SPLIT_RE = re.compile(r"(\s*(?:&&|\|\||;)\s*)")


def unquote_value(match: re.Match) -> str | None:
    if match.group("dq") is not None:
        return match.group("dq").replace('\\"', '"').replace("\\\\", "\\")
    if match.group("sq") is not None:
        return match.group("sq")
    return match.group("bare")


def rewrite_segment(segment: str, pack: dict) -> str | None:
    """Rewrite the -m/--message values of one git-commit segment."""
    matches = list(MSG_ARG_RE.finditer(segment))
    if not matches:
        return None
    parts = [unquote_value(m) for m in matches]
    if any(p is None for p in parts):
        return None
    if any("$" in p or "`" in p for p in parts):
        return None

    message = "\n\n".join(parts)
    if TRAILER_RE.search(message):
        log("skip: message has trailers")
        return None

    polished = polish_message(message, pack)
    if not polished or polished == message:
        return None
    if TRAILER_RE.search(polished):
        log("reject: reply added trailers")
        return None

    out, last = [], 0
    for idx, m in enumerate(matches):
        out.append(segment[last:m.start()])
        if idx == 0:
            out.append(m.group("flag") + " " + shlex.quote(polished))
        else:
            out.append("")
        last = m.end()
    out.append(segment[last:])
    return "".join(out)


def rewrite_command(cmd: str, pack: dict) -> str | None:
    if "<<" in cmd:
        return None
    pieces = SEG_SPLIT_RE.split(cmd)
    changed = False
    for i in range(0, len(pieces), 2):
        segment = pieces[i]
        if not GIT_COMMIT_RE.search(segment):
            continue
        try:
            new_segment = rewrite_segment(segment, pack)
        except Exception as exc:
            log(f"segment error: {exc!r}")
            new_segment = None
        if new_segment and new_segment != segment:
            pieces[i] = new_segment
            changed = True
    return "".join(pieces) if changed else None


def mutate(args: dict, pack: dict, ctx: dict) -> dict | None:
    cmd = str(args.get("command") or "")
    if not GIT_COMMIT_RE.search(cmd):
        return None
    if review_commit_on(ctx.get("cfg") or {}):
        record_head(cmd, str(ctx.get("call_id") or ""))
    try:
        new_cmd = rewrite_command(cmd, pack)
    except Exception as exc:
        log(f"rewrite error: {exc!r}")
        return None
    if new_cmd and new_cmd != cmd:
        log(f"polished commit message: {cmd[:60]!r}")
        return {"command": new_cmd}
    return None

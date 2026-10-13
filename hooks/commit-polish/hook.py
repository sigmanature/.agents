#!/usr/bin/env python3
"""commit-polish hook: keep `git commit -m` messages in the commit style.

Registered in ~/.opencode/hot-hooks.json under tool.execute.before for bash.
It also records the pre-commit HEAD keyed by callID, so the code-review hook
can verify that a commit really happened before reviewing its message.

Protocol:
  stdin : {"hook":"tool.execute.before","tool":"bash",
           "input":{"command":"git commit -m ..."},
           "context":{"callID":"..."}}
  stdout: {"args":{"command":"<rewritten>"}} or {"args":{}}
"""

import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, "/home/nzzhao/.agents/hooks/comment-polish")
import polish as cp  # noqa: E402

HOOK_DIR = Path(__file__).resolve().parent
RULES_FILE = HOOK_DIR / "rules.md"
LOG_FILE = HOOK_DIR / "hook.log"
STATE_DIR = Path("/home/nzzhao/.agents/hooks/code-review-hook/commit_state")

GIT_COMMIT_RE = re.compile(r"\bgit\b[^|;&]*\bcommit\b")
TRAILER_RE = re.compile(
    r"(?m)^(Signed-off-by|Reviewed-by|Acked-by|Tested-by|Reported-by|"
    r"Suggested-by|Co-developed-by|Fixes|Cc|Link):")
GIT_C_DIR_RE = re.compile(r"\bgit\s+-C\s+(\S+)")


def log(msg: str) -> None:
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except OSError:
        pass


def reply(args: dict) -> None:
    print(json.dumps({"args": args}, ensure_ascii=False))


def run_git(directory: str, *args: str) -> str:
    try:
        res = subprocess.run(["git", "-C", directory or ".", *args],
                             capture_output=True, text=True, timeout=10)
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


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
        (STATE_DIR / f"{call_id}.json").write_text(json.dumps(
            {"head": head, "dir": directory,
             "ts": datetime.now().isoformat(timespec="seconds")}),
            encoding="utf-8")
    except OSError as exc:
        log(f"state write failed: {exc!r}")


def polish_message(message: str) -> str | None:
    if os.environ.get("COMMIT_POLISH_FAKE"):
        return "polished subject\n\npolished body"
    system = RULES_FILE.read_text(encoding="utf-8") + (
        "\nOutput strict JSON only, newlines escaped as \\n:\n"
        '[{"id":0,"comment":"<rewritten commit message>"}]'
    )
    reply_text = cp.call_gemini(system, json.dumps({"message": message},
                                                   ensure_ascii=False))
    parsed = cp.parse_reply(reply_text)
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


def rewrite_segment(segment: str) -> str | None:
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

    polished = polish_message(message)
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


def rewrite_command(cmd: str) -> str | None:
    if "<<" in cmd:
        return None
    pieces = SEG_SPLIT_RE.split(cmd)
    changed = False
    for i in range(0, len(pieces), 2):
        segment = pieces[i]
        if not GIT_COMMIT_RE.search(segment):
            continue
        try:
            new_segment = rewrite_segment(segment)
        except Exception as exc:
            log(f"segment error: {exc!r}")
            new_segment = None
        if new_segment and new_segment != segment:
            pieces[i] = new_segment
            changed = True
    return "".join(pieces) if changed else None


def main() -> int:
    try:
        request = json.load(sys.stdin)
    except Exception:
        reply({})
        return 0

    if request.get("tool") != "bash":
        reply({})
        return 0
    cmd = (request.get("input") or {}).get("command") or ""
    if not GIT_COMMIT_RE.search(cmd):
        reply({})
        return 0

    record_head(cmd, (request.get("context") or {}).get("callID") or "")

    if "<<" in cmd:
        reply({})
        return 0
    try:
        new_cmd = rewrite_command(cmd)
    except Exception as exc:
        log(f"rewrite error: {exc!r}")
        new_cmd = None
    if new_cmd and new_cmd != cmd:
        log(f"polished commit message: {cmd[:60]!r}")
        reply({"command": new_cmd})
    else:
        reply({})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

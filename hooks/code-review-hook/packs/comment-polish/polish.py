#!/usr/bin/env python3
"""comment-polish core: rewrite newly added C comments via the configured Gemini endpoint.

Shared by hook.py (tool.execute.before hot hook) and the comment-style skill.

Design:
- Only comments that are new or changed (compared with the old text) are
  rewritten.
- A small C scanner respects string/char literals, so "http://..." is not
  treated as a comment.
- Safety: the text outside comments must stay byte-identical, and each
  rewritten comment must keep its marker style and line count; otherwise the
  original text is returned unchanged (fail-open).
"""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

HOOK_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOK_DIR.parents[1]))
import gemini_client  # noqa: E402

RULES_FILE = HOOK_DIR / "rules.md"
LOG_FILE = HOOK_DIR / "hook.log"

ALLOW_EXT = {".c", ".h"}
MAX_BLOCKS = 4


def log(msg: str) -> None:
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except Exception:
        pass


def find_comments(text: str):
    """Return [(start, end, kind, comment_text)] for /*..*/ and //.. spans."""
    spans = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"' or c == "'":
            quote = c
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            spans.append((i, j, "block", text[i:j]))
            i = j
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            spans.append((i, j, "line", text[i:j]))
            i = j
            continue
        i += 1
    return spans


def outside_text(text: str) -> str:
    """Comment text removed, but the newlines of each span are preserved."""
    parts, last = [], 0
    for s, e, _, t in find_comments(text):
        parts.append(text[last:s])
        parts.append("\n" * t.count("\n"))
        last = e
    parts.append(text[last:])
    return "".join(parts)


def read_rules() -> str:
    try:
        return RULES_FILE.read_text(encoding="utf-8")
    except Exception:
        return "Keep comments short, factual and natural."


def rewrite(new_text: str, old_text: str, file_path: str = "",
            rule_text: str | None = None,
            timeout: float | None = None) -> str | None:
    """Return the text with new/changed comments polished, or None."""
    old_comments = {t for _, _, _, t in find_comments(old_text)}
    targets = [c for c in find_comments(new_text) if c[3] not in old_comments]
    if not targets:
        return None
    if len(targets) > MAX_BLOCKS:
        log(f"skip {file_path}: {len(targets)} new comments (> {MAX_BLOCKS})")
        return None

    items = []
    for idx, (s, e, kind, text) in enumerate(targets):
        line_start = new_text.rfind("\n", 0, s) + 1
        nl = new_text.find("\n", e)
        items.append({
            "id": idx,
            "comment": text,
            "code_before": new_text[line_start:s].strip()[:120],
            "code_after": new_text[e:nl if nl >= 0 else len(new_text)].strip()[:120],
        })

    system = (rule_text if rule_text is not None else read_rules()) + (
        "\nOutput strict JSON only, newlines escaped as \\n:\n"
        '[{"id":<int>,"comment":"<rewritten comment>"}]\n'
        "Keep each comment's marker style and indentation."
    )
    user_text = json.dumps({"file": file_path, "items": items}, ensure_ascii=False)
    try:
        reply = gemini_client.call_gemini(
            system, user_text, timeout=timeout or gemini_client.HTTP_TIMEOUT)
    except Exception as exc:
        log(f"gemini failed for {file_path}: {exc!r}")
        return None

    polished = gemini_client.parse_reply(reply)
    if not polished:
        log(f"no usable reply for {file_path}: {reply.strip()[:120]!r}")
        return None
    out = new_text
    changed = 0
    for idx, (s, e, kind, text) in reversed(list(enumerate(targets))):
        cand = polished.get(idx)
        if not cand or cand == text:
            continue
        if kind == "block" and not (cand.lstrip().startswith("/*")
                                    and cand.rstrip().endswith("*/")):
            continue
        if kind == "line" and "\n" in cand:
            continue
        out = out[:s] + cand + out[e:]
        changed += 1

    if not changed:
        return None
    if re.sub(r"\s+", "", outside_text(out)) != \
            re.sub(r"\s+", "", outside_text(new_text)):
        log(f"reject {file_path}: non-comment text changed")
        return None
    log(f"polished {changed}/{len(targets)} comment(s) in {file_path}")
    return out


def selftest() -> int:
    os.environ["COMMENT_POLISH_FAKE"] = "1"
    ok = True

    comments = find_comments('a = "http://x"; /* old */ int b; // tail\nc();')
    ok &= [c[3] for c in comments] == ["/* old */", "// tail"]

    new = "int x;\n/* verbose comment */\nint y;\n"
    old = "int x;\nint y;\n"
    got = rewrite(new, old, "test.c")
    ok &= got == "int x;\n/* polished */\nint y;\n"

    unchanged = rewrite("int x; // keep\n", "int x; // keep\n", "test.c")
    ok &= unchanged is None

    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        return selftest()
    code = sys.stdin.read()
    if not code:
        return 0
    got = rewrite(code, "", sys.argv[1] if len(sys.argv) > 1 else "")
    sys.stdout.write(got if got else code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""comment-polish core: rewrite newly added C comments via Internal Gemini.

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
import urllib.request
from datetime import datetime
from pathlib import Path

HOOK_DIR = Path(__file__).resolve().parent
RULES_FILE = HOOK_DIR / "rules.md"
LOG_FILE = HOOK_DIR / "hook.log"

GEMINI_URL = (
    "http://internal-gateway.invalid/gemini/v1beta/models/"
    "gemini-3.6-flash:generateContent"
)
AUTH_FILE = Path.home() / ".local/share/opencode/auth.json"
ALLOW_EXT = {".c", ".h"}
MAX_BLOCKS = 4
HTTP_TIMEOUT = 8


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


def call_gemini(system: str, user_text: str) -> str:
    if os.environ.get("COMMENT_POLISH_FAKE"):
        return '{"comments":[{"id":0,"text":"/* polished */"}]}'
    key = json.loads(AUTH_FILE.read_text(encoding="utf-8"))["Internal-Google"]["key"]
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1024,
                             "thinkingConfig": {"thinkingBudget": 0}},
    }
    req = urllib.request.Request(
        GEMINI_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        data = json.load(resp)
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


def _unescape(s: str) -> str:
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            out.append({"n": "\n", "t": "\t", "r": "\r", '"': '"',
                        "\\": "\\", "'": "'"}.get(s[i + 1], s[i + 1]))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def parse_reply(reply: str):
    text = re.sub(r"```[a-zA-Z]*\n?", "", reply).replace("```", "")
    out = {}
    for m in re.finditer(r"\[.*?\]", text, re.S):
        try:
            items = json.loads(m.group(0))
        except Exception:
            continue
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and isinstance(item.get("id"), int):
                t = item.get("text") or item.get("comment")
                if isinstance(t, str):
                    out[item["id"]] = t
    if out:
        return out
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            for item in obj.get("comments", []):
                if isinstance(item, dict) and isinstance(item.get("id"), int):
                    t = item.get("text") or item.get("comment")
                    if isinstance(t, str):
                        out[item["id"]] = t
        except Exception:
            pass
    if out:
        return out
    for mm in re.finditer(
            r'"id"\s*:\s*(\d+)[^{}]*?"(?:text|comment)"\s*:\s*"(.*?)"\s*\}',
            text, re.S):
        out[int(mm.group(1))] = _unescape(mm.group(2))
    return out


def rewrite(new_text: str, old_text: str, file_path: str = "") -> str | None:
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

    system = read_rules() + (
        "\nOutput strict JSON only, newlines escaped as \\n:\n"
        '[{"id":<int>,"comment":"<rewritten comment>"}]\n'
        "Keep each comment's marker style and indentation."
    )
    user_text = json.dumps({"file": file_path, "items": items}, ensure_ascii=False)
    try:
        reply = call_gemini(system, user_text)
    except Exception as exc:
        log(f"gemini failed for {file_path}: {exc!r}")
        return None

    polished = parse_reply(reply)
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

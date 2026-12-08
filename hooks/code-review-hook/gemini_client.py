#!/usr/bin/env python3
"""Shared Gemini client for code-review-hook stages.

packs/comment-polish rewrites new C comments and packs/commit-polish rewrites
git commit messages; both call the same Gemini-compatible gateway. The URL and
provider come from ~/.config/agents/model-api.json, so no internal hostname is
stored in this repository.
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))
import agent_api  # noqa: E402

GEMINI_URL = agent_api.gemini_url("CODE_REVIEW_URL")
MODEL = os.environ.get("CODE_REVIEW_MODEL", "gemini-3.8-flash")
HTTP_TIMEOUT = 8


def call_gemini(system: str, user_text: str, timeout: int = HTTP_TIMEOUT) -> str:
    if os.environ.get("COMMENT_POLISH_FAKE"):
        return '{"comments":[{"id":0,"text":"/* polished */"}]}'
    key = agent_api.auth_key(("CODE_REVIEW_API_KEY",), "gemini")
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1024,
                             "thinkingConfig": {"thinkingBudget": 0}},
    }
    req = urllib.request.Request(
        GEMINI_URL.format(model=MODEL),
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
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


def parse_reply(reply: str) -> dict[int, str]:
    """Parse the model reply into {id: rewritten text}, tolerating fences.

    Accepts a bare JSON array, a {"comments": [...]} object, or a
    near-JSON fallback for truncated replies.
    """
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

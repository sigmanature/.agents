#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiro 版 session-titler：用第一条用户消息给 kiro 会话命名。

原生重写原因：opencode 版通过 client.session.get/update 读写标题，kiro hook
子进程没有这个 API。改为直接改 ~/.kiro/sessions/cli/<session_id>.json 的
title 字段；仅在 title 为空（未命名）时写入，绝不覆盖已有标题。
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

SESSION_DIR = Path.home() / ".kiro" / "sessions" / "cli"
MAX_TITLE_LEN = 60


def load_event() -> dict:
    try:
        event = json.load(sys.stdin)
        return event if isinstance(event, dict) else {}
    except Exception:
        return {}


def sanitize(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip()[:MAX_TITLE_LEN].strip()


def set_title(session_id: str, title: str) -> bool:
    if not session_id:
        return False
    path = SESSION_DIR / f"{session_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    current = data.get("title")
    if isinstance(current, str) and current.strip():
        return False
    if not title:
        return False
    data["title"] = title
    try:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        return False
    return True


def main() -> int:
    event = load_event()
    session_id = event.get("session_id") or event.get("sessionID") or ""
    prompt = event.get("prompt")
    if isinstance(prompt, str):
        set_title(str(session_id), sanitize(prompt))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)

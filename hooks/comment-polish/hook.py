#!/usr/bin/env python3
"""comment-polish hook: polish newly added C comments before edit/write runs.

Registered in ~/.opencode/hot-hooks.json under tool.execute.before for the
edit and write tools. The hot-hook-shim passes the tool args on stdin and
applies the returned args in place.

Protocol:
  stdin : {"hook":"tool.execute.before","tool":"edit",
           "input":{"filePath":"...","oldString":"...","newString":"..."}}
  stdout: {"args":{"newString":"<polished>"}}  or  {"args":{}}
          (empty args = no change, always fail-open)
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import polish  # noqa: E402


def reply(args: dict) -> None:
    print(json.dumps({"args": args}, ensure_ascii=False))


def main() -> int:
    try:
        request = json.load(sys.stdin)
    except Exception:
        reply({})
        return 0

    tool = request.get("tool")
    args = request.get("input") or {}
    file_path = args.get("filePath") or ""

    if Path(file_path).suffix.lower() not in polish.ALLOW_EXT:
        reply({})
        return 0

    if tool == "edit":
        new_text = args.get("newString") or ""
        old_text = args.get("oldString") or ""
        key = "newString"
    elif tool == "write":
        new_text = args.get("content") or ""
        old_text = ""
        key = "content"
    else:
        reply({})
        return 0

    try:
        polished = polish.rewrite(new_text, old_text, file_path)
    except Exception as exc:
        polish.log(f"hook error for {file_path}: {exc!r}")
        polished = None

    if polished and polished != new_text:
        reply({key: polished})
    else:
        reply({})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

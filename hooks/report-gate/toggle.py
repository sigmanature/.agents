#!/usr/bin/env python3
"""report-gate 独立审阅开关。默认 off。

用法：
  report-gate-review status     # 查看当前状态
  report-gate-review on         # 打开审阅
  report-gate-review off        # 关闭审阅（默认）
  report-gate-review toggle     # 翻转

开关只影响“写完 .md 后是否调独立模型审阅”；报告/交接文档的写作契约
（结论先行、指标解释、先写 Markdown）仍然生效。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

CONFIG = Path.home() / ".config" / "report-gate" / "config.json"


def load() -> dict:
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def enabled() -> bool:
    return bool(load().get("review_enabled", False))


def set_enabled(value: bool) -> None:
    data = load()
    data["review_enabled"] = bool(value)
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(CONFIG)


def show() -> None:
    state = "on" if enabled() else "off（默认）"
    print(f"report-gate review: {state}")
    print(f"config: {CONFIG}")


def main(argv: list[str]) -> int:
    cmd = (argv[1] if len(argv) > 1 else "status").lower()
    if cmd in ("", "status", "show"):
        show()
    elif cmd in ("on", "enable", "true", "1"):
        set_enabled(True)
        show()
    elif cmd in ("off", "disable", "false", "0"):
        set_enabled(False)
        show()
    elif cmd == "toggle":
        set_enabled(not enabled())
        show()
    elif cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
    else:
        print(f"unknown command: {cmd}", file=sys.stderr)
        print(__doc__.strip(), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiro 版 agreement-reminder：会话开始时把 AGENTS.md 合规提醒注入上下文。

原生重写原因：opencode 版依赖 client.session.prompt + session.created 事件，
kiro 没有对应 API。kiro 的 agentSpawn(SessionStart) hook 在 exit0 时会把
stdout 作为上下文注入，正好等价，且天然每会话仅一次。
"""

import sys

REMINDER = """## CRITICAL: AGENTS.md Compliance

The following AGENTS.md files are loaded in your system prompt. You MUST read them immediately with the Read tool and follow every rule in them throughout this session:

- Global: ~/.config/opencode/AGENTS.md
- Project (when in learn_os): AGENTS.md (in the current project root)
READ these files NOW. Do NOT skip. Every rule in them applies to every task in this session."""


def main() -> int:
    sys.stdout.write(REMINDER + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)

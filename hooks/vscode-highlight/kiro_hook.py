#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiro 版 vscode-highlight 规则注入：把强制 vscode_highlight 规则写进提示词。

原生重写原因：opencode 版依赖 experimental.chat.system.transform 与
experimental.session.compacting，kiro 均无对应事件。这里在 userPromptSubmit
上把规则打到 stdout，由 kiro 追加进提示词。

注意：vscode_highlight 工具本身（打开/高亮 VS Code）不是 hook，kiro 下需要
通过 MCP 暴露，本脚本只负责规则注入。
"""

import sys

MANDATORY_RULE = "\n".join(
    [
        "## MANDATORY RULE: vscode_highlight usage",
        "You MUST call the `vscode_highlight` tool whenever your reply explains, summarizes, walks through, or references specific code (a function, a file, a line range, a call chain, or a data flow). Not calling it when code is explained is a violation.",
        "When you explain a code path or call chain spanning multiple files, you MUST highlight EVERY key code fragment of the ENTIRE chain in a SINGLE call: the entry point / caller, every intermediate handler / helper / filter, and the final exit / completion site. Highlighting only one or two fragments of a chain is a violation.",
        "Call requirements: batch ALL files into one `files` array; each item is exactly one continuous highlighted block; paths MUST be absolute; startLine/endLine are 1-based inclusive; when explaining code, comment MUST contain one concise annotation for that same block; comment may be omitted only for a highlight-only request; do not map multiple independent comments to one block; a new call replaces all previously highlighted ranges and comments.",
        "If the `vscode_highlight` tool is not present in your current toolset (e.g. subagent sessions), ignore this rule.",
    ]
)


def main() -> int:
    sys.stdout.write(MANDATORY_RULE + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)

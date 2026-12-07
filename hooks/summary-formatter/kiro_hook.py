#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kiro 版 summary-formatter：检测到代码/搜索意图时注入详细总结要求。

原生重写原因：opencode 版依赖 chat.params 事件填充 intentCache，再在
experimental.chat.system.transform 里读取；kiro 没有这两个事件。这里直接在
userPromptSubmit 上对 prompt 做同样的意图判断，命中则把指令打到 stdout，
由 kiro 追加进提示词。
"""

import json
import re
import sys

SEARCH_INTENT_PATTERNS = [
    r"搜索代码", r"查代码", r"找代码", r"搜(一)?下.*(代码|实现|源码|函数|接口)",
    r"代码(的)?实现", r"源码(在|是|分析|解读|找)", r"实现细节", r"调用链",
    r"调用关系", r"调用路径", r"穷尽搜索", r"递归搜索", r"网上(搜索|查|找)",
    r"上网查", r"搜索网上", r"上网搜", r"理清.*(代码|实现)", r"搞明白.*(代码|实现)",
]
_SEARCH_RE = [re.compile(p) for p in SEARCH_INTENT_PATTERNS]

INSTRUCTION = """检测到搜索意图，强制要求：

1. 穷尽搜索：沿调用链与引用链递归搜索（grep 全部出现点 + read 相关文件），
   直到彻底理清代码细节为止，不得在首次匹配后就停止。
2. 最终总结使用详细模式：找回的代码必须附带上下文代码片段
   （文件路径:行号 + 关键代码块），并且必须解释要直观易懂、逻辑清晰。
3. 总结中每个重要代码片段，必须调用 vscode_highlight 工具在 VSCode 中打开
   对应文件并高亮这些代码行（path 用绝对路径，startLine/endLine 为 1 起始闭区间），
   让用户能直接看到你正在讲解的代码。"""


def load_prompt() -> str:
    try:
        event = json.load(sys.stdin)
    except Exception:
        return ""
    if not isinstance(event, dict):
        return ""
    prompt = event.get("prompt")
    return prompt if isinstance(prompt, str) else ""


def has_search_intent(text: str) -> bool:
    return any(p.search(text) for p in _SEARCH_RE)


def main() -> int:
    prompt = load_prompt()
    if prompt and has_search_intent(prompt):
        sys.stdout.write(INSTRUCTION + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)

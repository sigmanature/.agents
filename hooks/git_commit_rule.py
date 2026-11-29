#!/usr/bin/env python3
"""git-commit-rule hook: 每次模型请求前，向系统提示注入"git 仓库改动后必须提交"的提示。

注册位置: ~/.opencode/hot-hooks.json → experimental.chat.system.transform
本 hook 只做提示注入，不执行任何 git 命令、不自动提交。

协议:
  stdin : {"hook":"experimental.chat.system.transform","context":{...}}
  stdout: {"version":1,"system":["<提示文本>"]}  → shim 追加到 output.system
"""
import json
import sys

RULE = (
    "[工作规范·git 提交]在具备 git 的仓库中，每一次改动完成后，你必须："
    "1) 立即把这批改动 git add + git commit，确认已提交；"
    "2) 写清楚 commit message（一句话说明改了什么、为什么改）；"
    "3) 不要把多轮无关改动堆在一次提交里，也不要留下未提交的改动继续做下一步。"
)


def main() -> int:
    try:
        sys.stdin.read()
    except Exception:
        pass
    print(json.dumps({"version": 1, "system": [RULE]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

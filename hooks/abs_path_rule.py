#!/usr/bin/env python3
"""abs-path-rule hook: 每次模型请求前，向系统提示注入"路径必须用绝对路径"的规则。

注册位置: ~/.opencode/hot-hooks.json → experimental.chat.system.transform
（hot-hook-shim 会把本脚本输出的 system 字符串追加进本轮系统提示，
模型在生成回复前就能看到该规则，因此它属于"输出前注入"。）

协议:
  stdin : {"hook":"experimental.chat.system.transform","context":{...}}
  stdout: {"version":1,"system":["<规则文本>"]}  → shim 追加到 output.system
  无输出则不注入。
"""
import json
import sys

RULE = (
    "[输出规范·绝对路径]你输给用户看的任何文件/目录路径必须是绝对路径（从 / 开始），"
    "例如 /home/nzzhao/learn_os/foo.c；禁止相对路径或 ~ 简写（foo.c、./foo、../foo、"
    "src/foo、~/foo 都会让用户困惑）。范围包括正文、列表、总结以及建议命令里的路径；"
    "仅在引用报错原文/代码原文不得不保留时例外。"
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

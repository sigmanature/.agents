#!/usr/bin/env python3
"""tmp-path-rule hook: 每次模型请求前，向系统提示注入 /tmp 路径黑白名单规则。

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
    "[输出规范·/tmp黑白名单]当你要把文件、数据或产物放到 /tmp路径时，必须先自查黑白名单："
    "黑名单——实验/数据类内容（实验结果、采集数据、数据集、日志等需要保留或复用的数据）禁止放 /tmp；"
    "白名单——临时克隆的代码可以放 /tmp；"
    "归档类数据不要留在 /tmp，应迁移到 /mnt/hdd/.worklog/archive_runs下。"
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

#!/usr/bin/env python3
"""进程匹配审计 hook（tool.execute.before bash deny + tool.execute.after 文件扫描）。

原因：`pkill -f` / `pgrep -f` 会自匹配到执行自身的 su/sh 包装进程，
pkill 甚至会杀掉自己的包装 shell 导致后续命令（如 rm）不执行；
pgrep 则产生假阳性残留。禁止在命令与代码中出现裸模式。

模式：
- tool.execute.before + tool=bash：拦截含裸模式的 bash 命令（deny 协议）。
- tool.execute.after + tool=edit/write：扫描被修改文件内容，命中裸模式
  时在工具结果里追加告警（opencode 无力 block after，但必须让模型看见并改正）。
- 绕过方式：括号模式 `'p[k]ill -f'` / `'p[g]rep -f'`，或 edit 时避免该字面量。
"""
import json
import re
import sys
from pathlib import Path

DENY_RE = re.compile(
    r"\bp(kill|grep)\b"
    r"(?=[^;\n|&]*\s-[\w]*f\b)"
)
# 括号写法（pkill -f '[f]x'）：目标被方括号转义，执行时不匹配自身污染，
# 属于合法用法；文件扫描模式下放行（命令模式仍一律拦截）。
BRACKET_RE = re.compile(
    r"\bp(kill|grep)\b"
    r"(?=[^;\n|&]*\s-[\w]*f\b\s*'?\[)"
)

MARKER = "hot_hook_deny"
WARN = (
    "⚠[ps-kill-audit] 检测到文件/命令含裸 pkill -f / pgrep -f："
    "会自匹配到执行自身的包装进程（pkill 还会杀掉包装 shell 导致后续命令不执行，"
    "pgrep 报假阳性残留）。请改为：1) 自有脚本用 pidfile(kill $(cat pidfile))；"
    "2) 按名查找用 ps -A -o PID,NAME -o ARGS 主机侧过滤或括号模式 "
    "'p[k]ill -f'/'p[g]rep -f'；3) 不要用 edit/write 把裸模式写进代码。"
)


def scan_text(text: str, allow_bracket: bool = False) -> bool:
    if not DENY_RE.search(text):
        return False
    if allow_bracket and BRACKET_RE.search(text):
        return False
    return True


def main() -> int:
    raw = sys.stdin.read()
    try:
        req = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        req = {}
    hook = req.get("hook") or ""
    tool = req.get("tool") or ""
    inner = req.get("input") or {}
    # before: input 平铺为工具参数；after: input = {"args": {...}}
    args = inner.get("args") if isinstance(inner.get("args"), dict) else inner

    if tool == "bash" and hook == "tool.execute.before":
        cmd = str(args.get("command") or args.get("cmd") or "")
        if scan_text(cmd):
            print(json.dumps(
                {"decision": "deny", "version": 1,
                 "reason": f"{MARKER}|DENIED: {WARN}"},
                ensure_ascii=False))
            return 1
        return 0

    if tool in ("edit", "write") and hook == "tool.execute.after":
        file_path = str(args.get("filePath") or args.get("path") or "")
        if not file_path:
            return 0
        if Path(file_path).resolve() == Path(__file__).resolve():
            return 0  # 审计工具自身必然含字面量，跳过自扫描
        try:
            text = Path(file_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return 0
        if scan_text(text, allow_bracket=True):
            print(json.dumps(
                {"version": 1, "title": "ps-kill-audit: 发现裸 pkill -f/pgrep -f",
                 "output": WARN}, ensure_ascii=False))
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
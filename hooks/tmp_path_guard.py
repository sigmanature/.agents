#!/usr/bin/env python3
"""tmp-path-guard hook: tool.execute.before 阶段检测本次工具调用是否会把内容写入 /tmp。

注册位置: ~/.opencode/hot-hooks.json → tool.execute.before（match bash/write/edit 各一条）。
检测到后不拦截，而是返回 {"version":1,"hint":"<提醒>"}：
hot-hook-shim 把 hint 按 callID 暂存，待该工具执行结束后追加到工具输出末尾，
模型下一轮输出前即可看到提醒。
注意: 输出 JSON 不得带 "decision" 字段，否则 hit 会被 shim 协议当普通 output 丢弃。

协议:
  stdin : {"hook":"tool.execute.before","tool":"bash|write|edit","input":{...工具参数...}}
  stdout: {"version":1,"hint":"<提醒文本>"} 或空输出（不触发提示）

启发式边界（只提醒不拦截，允许少量误报/漏报）:
  bash  : 命令含 /tmp 路径，且不属于白名单（git clone/worktree/submodule、/tmp/opencode），
          且首个命令词不是只读/清理操作（ls/cat/rm/...）时触发；
  write/edit: filePath 位于 /tmp 且不在 /tmp/opencode 下时触发。
"""
import json
import os
import re
import sys

TMP_TOKEN = re.compile(r"(?<![\w.-])/tmp(?![\w.-])(?:/[\w.@%+-]+)*")
READ_OPS = {
    "ls", "cat", "head", "tail", "less", "more", "wc", "stat", "file", "du",
    "df", "find", "grep", "rg", "rm", "rmdir", "unlink", "test", "[", "cd",
    "readlink", "realpath", "md5sum", "sha1sum", "sha256sum", "sha512sum",
}
HINT = (
    "[输出规范·/tmp黑白名单]检测到本次工具调用涉及向 /tmp路径写入，请立即自查："
    "黑名单——实验/数据类内容（实验结果、采集数据、数据集、日志等需要保留或复用的数据）禁止放 /tmp；"
    "白名单——临时克隆的代码可以放 /tmp；"
    "归档类数据不要留在 /tmp，应迁移到 /mnt/hdd/.worklog/archive_runs下。"
    "若本次写入属黑名单，请改存持久路径并更正已写入 /tmp的内容。"
)


def norm(path: str) -> str:
    return path.rstrip(".,;:!?)]}'\"`")


def is_allowed(path: str) -> bool:
    return path == "/tmp/opencode" or path.startswith("/tmp/opencode/")


def check_bash(command: str) -> bool:
    if not command:
        return False
    if re.search(r"\bgit\s+(clone|worktree|submodule)\b", command):
        return False
    tokens = [norm(t) for t in TMP_TOKEN.findall(command)]
    if not tokens:
        return False
    if all(is_allowed(t) for t in tokens):
        return False
    m = re.match(r"^(?:\w+=\S+\s+)*([\w./-]+)", command.strip())
    if m and os.path.basename(m.group(1)) in READ_OPS:
        return False
    return True


def check_path(path) -> bool:
    if not isinstance(path, str) or not path.startswith("/tmp"):
        return False
    return not is_allowed(norm(path))


def main() -> int:
    try:
        req = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    tool = req.get("tool")
    args = req.get("input") or {}
    if tool == "bash":
        hit = check_bash(args.get("command", ""))
    elif tool in ("write", "edit"):
        hit = check_path(args.get("filePath"))
    else:
        hit = False
    if hit:
        print(json.dumps({"version": 1, "hint": HINT}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

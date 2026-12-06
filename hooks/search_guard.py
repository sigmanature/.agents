#!/usr/bin/env python3
"""search-guard hook: tool.execute.before 阶段拦截宽范围 find，并回传算好的替代命令。

注册位置: ~/.opencode/hot-hooks.json → tool.execute.before（match tool=bash）。
deny 时 hot-hook-shim 会拒绝本次工具调用，reason 原样回传给模型，
模型在同一轮改用替代命令，不需要人工介入。

协议:
  stdin : {"hook":"tool.execute.before","tool":"shell",
           "input":{"command":"..."},"context":{"sessionID":"..."}}
  stdout: {"decision":"deny","reason":"..."} 或空输出（放行）

  工具 id 在 OpenCode v1 是 bash、v2 是 shell，两者都接受。

只拦高置信度的坏命令（保守匹配，拿不准就放行）:
  1. 命令头是 find（允许 sudo/timeout/nice/env 前缀，以及 bash -c 'find ...' 一层）
  2. 搜索根是宽根: /、/home、/mnt、/data、/media、/srv、$HOME 本身，
     或位于 $HOME 下且深度 <= 2 的目录（如 ~/shuntian、~/learn_os/pixel）
  3. 没有显式的浅层限界: -maxdepth <= 3，或 "-xdev 且 -maxdepth <= 6"
  4. 不是纯粹的“对已知集合做操作”: -delete/-execdir/-ok/-okdir 一律放行；
     -exec 只在 exec 的是 grep/rg 时拦（这是 find|xargs grep 的等价写法，rg 可一步替代）

为什么 deny 而不是 hint:
  hint 在工具执行结束后才追加到输出，宽 find 已经跑完了，提示没有意义。
  这条规则要省的是 walk 本身，必须在执行前拦。

状态:
  ~/.cache/opencode-search-guard/<sessionID>.seen
  每会话第一次给完整理由（含数字与替代命令），之后只给一行替代命令，
  避免反复长文本刷屏后被模型无视。状态写失败不影响拦截。

fail-open:
  任何解析异常一律放行。它挡在每次 bash 调用前面，不能成为故障点。
"""
import json
import os
import re
import shlex
import sys
import time

HOME = os.path.expanduser("~")
CACHE_DIR = os.path.join(HOME, ".cache", "opencode-search-guard")

# find 的取值参数（后面一个 token 是值，不是搜索根）
VALUE_OPTS = {
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename",
    "-lname", "-ilname", "-regex", "-iregex",
    "-maxdepth", "-mindepth", "-type", "-xtype",
    "-newer", "-anewer", "-cnewer", "-mtime", "-mmin", "-atime", "-amin",
    "-ctime", "-cmin", "-size", "-perm", "-user", "-group", "-uid", "-gid",
    "-fstype", "-links", "-inum", "-samefile", "-used", "-printf",
    "-fprintf", "-fprint", "-fprint0", "-fls",
}
# 删除/执行/格式化类参数：fd 无法等价替代，直接放行
PASSTHROUGH_OPS = {
    "-delete", "-execdir", "-ok", "-okdir",
    "-printf", "-fprintf", "-fprint", "-fprint0", "-fls", "-ls",
}
# 时间/大小/权限/属主类谓词：不是纯名字搜索，fd 也不完全等价，放行
NON_NAME_OPS = {
    "-newer", "-anewer", "-cnewer", "-mtime", "-mmin", "-atime", "-amin",
    "-ctime", "-cmin", "-size", "-perm", "-user", "-group", "-uid", "-gid",
    "-inum", "-links", "-samefile", "-used", "-empty",
}
SEARCH_PROGS = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "ack-grep"}
BROAD_ROOTS = {"/", "/home", "/mnt", "/data", "/media", "/srv"}


def load_request():
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


def split_segments(cmd):
    """按 && || ; 换行切段，尊重引号与反斜杠转义（find 的 \\; 不能被切开）。"""
    out, buf, quote, i = [], [], None, 0
    while i < len(cmd):
        ch = cmd[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and i + 1 < len(cmd):
                buf.append(cmd[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        else:
            if ch == "\\" and i + 1 < len(cmd):
                buf.append(ch)
                buf.append(cmd[i + 1])
                i += 2
                continue
            if ch in "'\"":
                quote = ch
                buf.append(ch)
            elif cmd.startswith("&&", i) or cmd.startswith("||", i):
                out.append("".join(buf))
                buf = []
                i += 2
                continue
            elif ch in ";\n":
                out.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        i += 1
    out.append("".join(buf))
    return [s.strip() for s in out if s.strip()]


def tokenize(cmd):
    try:
        return shlex.split(cmd, posix=True)
    except ValueError:
        return cmd.split()


def unwrap(tokens):
    """剥掉 sudo / timeout / nice / env / VAR=val / time 前缀。"""
    while tokens:
        t = tokens[0]
        if t in ("sudo", "command", "builtin", "nohup", "time"):
            tokens = tokens[1:]
            if t == "sudo" and tokens and tokens[0] == "-u":
                tokens = tokens[2:]
            continue
        if t == "timeout":
            tokens = tokens[1:]
            while tokens and tokens[0].startswith("-"):
                tokens = tokens[1:]
            if tokens:
                tokens = tokens[1:]
            continue
        if t == "nice":
            tokens = tokens[1:]
            if tokens and tokens[0] == "-n":
                tokens = tokens[2:]
            continue
        if t == "env":
            tokens = tokens[1:]
            while tokens and "=" in tokens[0] and not tokens[0].startswith("-"):
                tokens = tokens[1:]
            continue
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            tokens = tokens[1:]
            continue
        break
    return tokens


def parse_find(tokens):
    """返回 (positionals, flags, execs)。tokens[0] 是 find。"""
    pos, flags, execs = [], {}, []
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t in ("-exec", "-execdir", "-ok", "-okdir"):
            j = i + 1
            prog = tokens[j] if j < len(tokens) else ""
            while j < len(tokens) and tokens[j] not in (";", "+"):
                j += 1
            execs.append((t, prog))
            flags[t] = True
            i = j + 1
            continue
        if t.startswith("-") and t != "-":
            if t in VALUE_OPTS and i + 1 < len(tokens):
                flags[t] = tokens[i + 1]
                i += 2
                continue
            flags[t] = True
            i += 1
            continue
        pos.append(t)
        i += 1
    return pos, flags, execs


def expand_path(p):
    return os.path.normpath(os.path.expandvars(os.path.expanduser(p)))


def depth_under_home(p):
    """p 位于 $HOME 之下时返回相对深度（~/x=1, ~/x/y=2），否则 None。"""
    try:
        rel = os.path.relpath(p, HOME)
    except ValueError:
        return None
    if rel == ".":
        return 0
    if rel.startswith(".."):
        return None
    return rel.count(os.sep) + 1


def is_broad_root(root):
    if not root or not os.path.isabs(root):
        return False
    if root in BROAD_ROOTS:
        return True
    d = depth_under_home(root)
    return d is not None and d <= 2


def is_bounded(flags):
    md = flags.get("-maxdepth")
    if not isinstance(md, str):
        return False
    try:
        n = int(md)
    except ValueError:
        return False
    if n <= 3:
        return True
    return ("-xdev" in flags or "-mount" in flags) and n <= 6


def pattern_of(flags):
    for k in ("-iname", "-name", "-ipath", "-path"):
        v = flags.get(k)
        if isinstance(v, str):
            s = v.replace("*", "").strip()
            if s:
                return s
    return ""


def exec_is_search(execs):
    return any(
        name == "-exec" and os.path.basename(prog) in SEARCH_PROGS
        for name, prog in execs
    )


def is_git_repo(path):
    return os.path.isdir(os.path.join(path, ".git"))


def detect_find(tokens, cwd=None):
    """命中返回 {root, pat, content}，否则 None。"""
    if not tokens or os.path.basename(tokens[0]) != "find":
        return None
    pos, flags, execs = parse_find(tokens)

    if any(op in flags for op in PASSTHROUGH_OPS):
        return None
    if any(op in flags for op in NON_NAME_OPS):
        return None
    if "-exec" in flags and not exec_is_search(execs):
        return None
    if is_bounded(flags):
        return None

    raw_root = pos[0] if pos else "."
    root = expand_path(raw_root)
    # 相对根用同一命令行里 cd 到的目录解析；都没有就放行，避免误伤
    if not os.path.isabs(root):
        if not cwd:
            return None
        root = os.path.normpath(os.path.join(cwd, root))
    if not is_broad_root(root):
        return None

    return {
        "root": root,
        "pat": pattern_of(flags),
        "content": exec_is_search(execs),
    }


def detect(cmd, cwd=None):
    for seg in split_segments(cmd):
        tokens = unwrap(tokenize(seg))
        if not tokens:
            continue
        head = os.path.basename(tokens[0])
        # 跟踪同一命令行里的 cd，用于解析后续的相对根
        if head == "cd":
            target = tokens[1] if len(tokens) > 1 else HOME
            if target == "-":
                continue
            cand = expand_path(target)
            if os.path.isabs(cand):
                cwd = cand
            continue
        if len(tokens) >= 3 and head in ("bash", "sh", "zsh", "dash"):
            if re.match(r"^-[a-z]*c$", tokens[1]):
                hit = detect(tokens[2], cwd)
                if hit:
                    return hit
                continue
        hit = detect_find(tokens, cwd)
        if hit:
            return hit
    return None


def build_reason(hit, full):
    root, pat, content = hit["root"], hit["pat"], hit["content"]
    if content:
        alt = f"rg -l -i {pat or '<模式>'} {root}"
    elif pat:
        alt = f"fdfind -i {pat} {root} --max-depth 6 --exclude out"
    else:
        alt = f"ls {root}"

    if not full:
        return f"[搜索阶梯] 宽范围 find 再次被拦。改用: {alt}"

    lines = [
        f"[搜索阶梯] 已拦截宽范围 find：根 {root}。",
        "这类遍历在本机可能是百万级条目；同规模的全 home 名字搜索实测 5 分钟未完成。",
        "换成（通常 1 秒内出结果）：",
        f"  ls {root}",
    ]
    if alt != f"ls {root}":
        lines.append(f"  {alt}")
    if is_git_repo(root):
        glob = f"*{pat}*" if pat else "*"
        lines.append(f"  git -C {root} ls-files '{glob}'   # 读索引，不扫盘")
    lines.append("确实要全盘：改成 find <根> -xdev -maxdepth 4 ... 并说明理由。")
    return "\n".join(lines)


def mark_seen(session_id):
    """返回 True 表示本会话第一次触发。写失败按第一次处理。"""
    if not session_id:
        return True
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)[:120]
    path = os.path.join(CACHE_DIR, safe + ".seen")
    try:
        os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
        if os.path.exists(path):
            return False
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(int(time.time())))
        return True
    except Exception:
        return True


def main():
    req = load_request()
    if req.get("tool") not in ("shell", "bash"):
        return
    inp = req.get("input") or {}
    cmd = inp.get("command") or inp.get("cmd") or ""
    if not isinstance(cmd, str) or not cmd.strip():
        return
    hit = detect(cmd, inp.get("workdir") or inp.get("cwd") or None)
    if not hit:
        return
    sid = (req.get("context") or {}).get("sessionID")
    reason = build_reason(hit, mark_seen(sid))
    print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # fail-open: 任何异常都不拦
        sys.exit(0)

#!/usr/bin/env python3
"""diff-preview-hint hook: 模型准备直接输出文件改动(edit/write)时，非阻断地提醒它先触发 diff_preview。

注册位置: ~/.opencode/hot-hooks.json → tool.execute.before（match edit/write/apply_patch 各一条）。
hot-hook-shim 会把 stdout 里的 hint 按 callID 暂存，待该工具执行结束后追加到工具结果末尾，
模型下一轮输出前即可看到，因此这是"检测到模型要输出 diff → 提示模型触发预览"的自动触发点。

协议:
  stdin : {"version":1,"hook":"tool.execute.before","tool":"edit|write|apply_patch",
           "input":{...工具参数...},"context":{"sessionID":...}}
  stdout: {"version":1,"hint":"<提醒文本>"} 或空输出（不触发提示）
注意: 输出 JSON 不得带 "decision" 字段，否则会被 shim 协议当普通 output 丢弃（同 tmp_path_guard）。

频率限制（防止长会话里刷屏）:
  同一 session 内同一文件只提示一次；每 session 最多 5 条；状态 6 小时后过期。
  状态文件默认 ~/.cache/diff-preview-hint/state.json，可用 DIFF_PREVIEW_HINT_STATE 覆盖（测试用）。
"""
import json
import os
import sys
import time
from pathlib import Path

TOOLS = {"edit", "write", "apply_patch"}
MAX_PER_SESSION = 5
STATE_TTL_SEC = 6 * 3600
DEFAULT_STATE = Path.home() / ".cache" / "diff-preview-hint" / "state.json"
PLUGIN = "/home/nzzhao/.config/opencode/plugins/diff-preview/index.ts"

HINT = (
    "[diff-preview提示]检测到你正在直接输出文件改动(diff)。"
    "下次改动文件前，先调用 diff_preview工具（path/old_text/new_text与将要修改的内容一致），"
    "让用户在 VS Code中预览确认后再应用；"
    "要查看某个历史 commit的前后对比，可用脚本模式: "
    f"node --experimental-strip-types {PLUGIN} --commit <ref或commit message>"
)


def log(message: str) -> None:
    try:
        with open(Path(__file__).resolve().parent / "hook.log", "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {message}\n")
    except Exception:
        pass


def state_path() -> Path:
    override = os.environ.get("DIFF_PREVIEW_HINT_STATE")
    return Path(override) if override else DEFAULT_STATE


def load_state() -> dict:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
            return data
    except Exception:
        pass
    return {"sessions": {}}


def save_state(state: dict) -> None:
    try:
        p = state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def should_hint(session_id: str, file_key: str) -> bool:
    now = time.time()
    state = load_state()
    sessions = {k: v for k, v in state["sessions"].items() if now - v.get("updated", 0) <= STATE_TTL_SEC}
    sess = sessions.get(session_id) or {"updated": now, "count": 0, "files": {}}
    if sess.get("count", 0) >= MAX_PER_SESSION:
        log(f"skip session={session_id} file={file_key} reason=session-cap")
        state["sessions"] = sessions
        save_state(state)
        return False
    if file_key in sess.get("files", {}):
        log(f"skip session={session_id} file={file_key} reason=file-already-hinted")
        state["sessions"] = sessions
        save_state(state)
        return False
    sess.setdefault("files", {})[file_key] = now
    sess["count"] = sess.get("count", 0) + 1
    sess["updated"] = now
    sessions[session_id] = sess
    state["sessions"] = sessions
    save_state(state)
    log(f"hint session={session_id} file={file_key} count={sess['count']}")
    return True


def main() -> int:
    try:
        request = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(request, dict) or request.get("hook") != "tool.execute.before":
        return 0
    tool = request.get("tool")
    if tool not in TOOLS:
        return 0
    args = request.get("input") or {}
    file_path = args.get("filePath") or args.get("file") or args.get("path") or ""
    if not isinstance(file_path, str) or not file_path:
        file_path = "_patch_"
    if tool == "write" and file_path != "_patch_" and not os.path.exists(file_path):
        return 0  # 新建文件没有可预览的"旧内容"，不提示
    context = request.get("context") or {}
    session_id = str(context.get("sessionID") or "-")
    if should_hint(session_id, file_path):
        print(json.dumps({"version": 1, "hint": HINT}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        raise SystemExit(0)  # fail-open: hook 出错绝不阻断工具

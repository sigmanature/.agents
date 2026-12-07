#!/usr/bin/env python3
"""report-gate review: 写完 .md 交付物后，调独立模型按 handoff-doc-style 审阅。

注册点（~/.config/opencode-v2/plugins-v2/report-gate-review）:
  tool.execute.after -> hook.py review   （match tool = write / edit）

入口识别和上下文注入由 V2 插件负责：
  ~/.config/opencode-v2/plugins-v2/report-gate/index.ts
  ctx.session.hook("prompt")  识别报告/交接类请求并记录会话状态
  ctx.session.hook("context") 报告流程进行中时把写作契约注入 system
两边共用 ~/.cache/report-gate/state.json。

设计取舍:
  - 用独立模型审稿，不用写稿模型自己重读。
  - 同一文件内容没变不重复审；每文件最多 3 轮。
  - 只审交付物 .md，排除 .worklog、skill/配置/文档源码等路径。
  - 任何异常都静默退出 0，不能因为审阅失败打断会话。
  - 审阅开关：~/.config/report-gate/config.json 的 review_enabled，默认 false；
    `report-gate-review on|off|status` 切换。关闭时 hook 直接返回，写作契约仍由插件注入。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
AUTH_FILE = HOME / ".local/share/opencode/auth.json"
CONFIG_FILE = HOME / ".config/report-gate/config.json"
STATE_FILE = HOME / ".cache/report-gate/state.json"
LOG_FILE = Path(__file__).resolve().parent / "hook.log"
SPEC_FILE = HOME / ".agents/writing/scenes/handoff-doc.md"

GEMINI_URL = "http://internal-gateway.invalid/gemini/v1beta/models/{model}:generateContent"
MODEL = os.environ.get("REPORT_GATE_MODEL", "gemini-3.8-flash")
HTTP_TIMEOUT = 120
MAX_ROUNDS = int(os.environ.get("REPORT_GATE_MAX_ROUNDS", "3"))
ACTIVE_TTL = 6 * 3600
STATE_TTL = 24 * 3600
MAX_DRAFT_CHARS = 30_000

EXCLUDE_PATH = re.compile(
    r"/\.worklog/|/\.agents/|/\.config/|/\.local/|/node_modules/|/\.git/|"
    r"/(?:AGENTS|CLAUDE|SKILL|README)[^/]*\.md$|/docs?/[^/]+\.md$"
)

REVIEW_SYSTEM = """你是审稿人，不是作者。只输出问题，不重写正文，也不要补充没给的事实。

按下面的规范审阅稿件，输出 Markdown 表格，最多 10 条：
| 等级 | 位置 | 违反的规则 | 建议改法 |

等级定义：
- blocker：事实/数据错误，或违反硬规则（出现设备号、轮数、内部路径、sysctl/内核参数名、指标没有单位或口径）。
- major：结论不在前、缺少对比基线、结论与数据不符、指标未解释、图表与正文口径不一致、接收者需要的复现信息缺失。
- minor：措辞、连接词、"我们"过多、术语不统一。

要求：
- 位置写章节标题或引用原句片段；不要给行号。
- 没有问题就只输出 PASS。
- 不要输出规范原文，不要输出审阅过程。

规范如下：
"""


def log(message: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {message}\n")
    except Exception:
        pass


def read_request() -> dict:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def review_enabled() -> bool:
    """审阅开关：默认关。配置文件不存在或读不到时也按关处理。"""
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return False
    return bool(data.get("review_enabled", False))


def load_state() -> dict:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
            return data
    except Exception:
        pass
    return {"sessions": {}}


def save_state(state: dict) -> None:
    now = int(time.time())
    sessions = state.get("sessions", {})
    for sid in list(sessions):
        if now - int(sessions[sid].get("active_at", 0)) > STATE_TTL:
            del sessions[sid]
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def read_auth_key() -> str:
    data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    return data["Internal-Google"]["key"]


def call_reviewer(spec: str, draft: str) -> str:
    body = {
        "systemInstruction": {"parts": [{"text": REVIEW_SYSTEM + spec}]},
        "contents": [{"role": "user", "parts": [{"text": draft}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 2048,
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    request = urllib.request.Request(
        GEMINI_URL.format(model=MODEL),
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": read_auth_key(),
        },
    )
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
        data = json.load(response)
    parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()


def cmd_review(req: dict) -> None:
    tool = req.get("tool") or ""
    if tool not in ("write", "edit"):
        return
    args = (req.get("input") or {}).get("args") or {}
    path = args.get("filePath") or args.get("file_path") or args.get("path") or ""
    if not path or not path.endswith(".md"):
        return
    if EXCLUDE_PATH.search(path):
        return
    if not review_enabled():
        return
    session_id = (req.get("context") or {}).get("sessionID") or "unknown"
    state = load_state()
    info = state.get("sessions", {}).get(session_id)
    log(
        "review-check session=%s path=%s tool=%s active=%s keys=%s"
        % (session_id, path, tool, bool(info), sorted(args.keys()))
    )
    if not info or int(time.time()) - int(info.get("active_at", 0)) > ACTIVE_TTL:
        return
    try:
        draft = Path(path).read_text(encoding="utf-8")
    except Exception:
        return
    if len(draft.strip()) < 120:
        return
    digest = hashlib.sha256(draft.encode("utf-8")).hexdigest()
    files = info.setdefault("files", {})
    entry = files.setdefault(path, {"round": 0, "hash": ""})
    if entry.get("hash") == digest:
        return
    if int(entry.get("round", 0)) >= MAX_ROUNDS:
        return
    try:
        spec = SPEC_FILE.read_text(encoding="utf-8")
        issues = call_reviewer(spec, draft[:MAX_DRAFT_CHARS])
    except Exception as error:
        log(f"review error session={session_id} path={path} error={error}")
        return
    if not issues:
        return
    entry["round"] = int(entry.get("round", 0)) + 1
    entry["hash"] = digest
    entry["at"] = int(time.time())
    save_state(state)
    passed = issues.strip().upper().startswith("PASS")
    header = f"[report-gate] 独立审阅 第{entry['round']}/{MAX_ROUNDS}轮（{MODEL}）"
    if passed:
        body = f"{header}\nPASS：未发现 blocker/major。"
    else:
        body = (
            f"{header}\n{issues}\n\n"
            "存在 blocker/major 时，必须先修改再结束；修改后会自动再审。"
        )
    log(f"review session={session_id} path={path} round={entry['round']} pass={passed}")
    print(json.dumps({"version": 1, "output": body}, ensure_ascii=False))


def main() -> int:
    req = read_request()
    try:
        if (sys.argv[1] if len(sys.argv) > 1 else "") == "review":
            cmd_review(req)
    except Exception as error:
        log(f"review failed: {error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""params_maintain_hook.py — 参数表维护 hook（D4 / C8）

仿 report_hook.py 架构：检测"要改 PARAMS.md"的意图 → 把参数表 + 改动意图交
DeepSeek V4 Flash（内部网关）维护 → 用 params_lib.parse 回验，解析不过则
block/报错，绝不写回畸形表。

双入口：
- codex：stdin JSON 事件（user-prompt 检测意图并挂状态；stop 执行维护）
- opencode：同一核心函数 handle_opencode(event)，事件名由接线方传入，
  不在此臆造；接线清单见 docs/specs/D4_describe_switch.md 的"待接线"一节。

本模块只允许纯标准库；params_lib 通过可注入的 parse_fn 接入（测试 mock，
不依赖 D1 落地时间）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))
import agent_api  # noqa: E402

MODEL_NAME = "deepseek/deepseek-v4-flash"
CODEX_CONFIG_PATH = Path.home() / ".codex" / "config.toml"
MODEL_PROVIDER = os.environ.get("EXPERIMENT_MODEL_PROVIDER") or agent_api.value("codex_provider") or "default"
MODEL_TIMEOUT_SECONDS = 300
STATE_DIR = Path.home() / ".codex" / "params-maintain-hook" / "state"
PARAMS_FILENAME = "PARAMS.md"


class ParamsHookError(RuntimeError):
    pass


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def read_json_input() -> dict[str, Any]:
    value = json.load(sys.stdin)
    if not isinstance(value, dict):
        raise ParamsHookError("Hook 输入必须是 JSON 对象。")
    return value


def write_json_output(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False))


def write_toollog(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"[{now_iso()}] {message}\n")


def normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).lower()


def is_params_request(prompt: str) -> bool:
    """检测用户意图是否为"要改 PARAMS.md"。"""
    text = normalized_text(prompt)
    if not text:
        return False
    meta_question = re.match(
        r"(?:请问|想问|我想知道)?(?:什么是|如何|怎么|能否).{0,16}"
        r"(?:参数表|params|PARAMS\.md)",
        text,
    )
    if meta_question:
        return False
    modify_request = re.search(
        r"(?:请|帮我|给我|麻烦|需要)?"
        r"(?:更新|修改|改|维护|调整|加入|新增|加|删|删除|设置|设置好)"
        r"(?:一下|下)?(?:.{0,12}?)?"
        r"(?:参数表|PARAMS\.md|params\.md|游标表)",
        text,
    )
    return bool(modify_request)


def session_key(event: dict[str, Any]) -> str:
    raw = str(event.get("session_id") or event.get("turn_id") or "")
    if not raw:
        raise ParamsHookError("Hook 输入缺少会话标识。")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def state_path(event: dict[str, Any]) -> Path:
    return STATE_DIR / f"{session_key(event)}.json"


def load_state(event: dict[str, Any]) -> dict[str, Any] | None:
    path = state_path(event)
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def save_state(event: dict[str, Any], value: dict[str, Any]) -> None:
    path = state_path(event)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary_path, path)


def remove_state(event: dict[str, Any]) -> None:
    try:
        state_path(event).unlink()
    except FileNotFoundError:
        pass


def find_params_md(event: dict[str, Any]) -> Path:
    """定位 PARAMS.md：优先事件携带的路径，其次 cwd 向上找 .worklog/<主题>/PARAMS.md。"""
    raw = event.get("params_path") or event.get("params_md")
    if raw:
        candidate = Path(str(raw)).expanduser()
        if candidate.is_file():
            return candidate.resolve()
        raise ParamsHookError(f"PARAMS.md 路径不存在：{candidate}")
    cwd = Path(str(event.get("cwd") or ".")).expanduser().resolve()
    for current in (cwd, *cwd.parents):
        worklog = current / ".worklog"
        if not worklog.is_dir():
            continue
        for topic in sorted(worklog.iterdir()):
            if not topic.is_dir():
                continue
            candidate = topic / PARAMS_FILENAME
            if candidate.is_file():
                return candidate.resolve()
        break
    raise ParamsHookError("找不到 PARAMS.md（未指定路径，且 cwd 下无 .worklog/<主题>/PARAMS.md）。")


def chat_settings(config_path: Path = CODEX_CONFIG_PATH) -> tuple[str, str]:
    """读取 内部网关配置（抄 report_hook.py 的读取逻辑）。"""
    try:
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ParamsHookError("找不到 内部网关配置，无法调用维护模型。") from error
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ParamsHookError("内部网关配置无法读取，无法调用维护模型。") from error

    providers = config.get("model_providers")
    provider = providers.get(MODEL_PROVIDER) if isinstance(providers, dict) else None
    if not isinstance(provider, dict):
        raise ParamsHookError("内部网关配置缺少维护模型所需的提供方设置。")
    base_url = str(provider.get("base_url") or "").rstrip("/")
    env_key = str(provider.get("env_key") or "")
    if not base_url.startswith(("https://", "http://")) or not env_key:
        raise ParamsHookError("内部网关配置缺少可用地址或凭据环境变量名称。")
    api_key = os.environ.get(env_key)
    if not api_key:
        raise ParamsHookError("内部网关凭据未注入当前 Hook 进程，未维护参数表。")
    return f"{base_url}/chat/completions", api_key


def run_model(prompt: str) -> str:
    """调用 DeepSeek V4 Flash 维护参数表，返回新 PARAMS.md 全文。"""
    endpoint, api_key = chat_settings()
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(
            {
                "model": MODEL_NAME,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
                "max_tokens": 4096,
                "stream": False,
            },
            ensure_ascii=False,
        ).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=MODEL_TIMEOUT_SECONDS) as response:
            raw_response = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        raise ParamsHookError(f"维护模型调用失败：{detail.strip()[:300]}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise ParamsHookError("维护模型在 5 分钟内没有完成。") from error
    try:
        payload = json.loads(raw_response)
    except json.JSONDecodeError as error:
        raise ParamsHookError("维护模型返回了无法解析的内容。") from error
    choices = payload.get("choices") if isinstance(payload, dict) else None
    first_choice = choices[0] if isinstance(choices, list) and choices else None
    message = first_choice.get("message") if isinstance(first_choice, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str) and content.strip():
        return content.strip()
    raise ParamsHookError("维护模型返回了空内容。")


def extract_table_text(reply: str) -> str:
    """容忍模型输出带 ```markdown 围栏：剥离第一层围栏。"""
    text = reply.strip()
    fence = re.match(r"^```(?:markdown|md)?\s*\n", text)
    if fence and text.rstrip().endswith("```"):
        return text[fence.end() : text.rstrip().rfind("```")].strip()
    return text


def default_parse_fn(table_text: str) -> dict[str, Any]:
    """默认回验实现：把新表写入临时文件，交给 D1 的 params_lib.parse 解析。

    测试可注入 fake parse_fn（单测绝不真调 D1/网络）。
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
    try:
        import params_lib  # type: ignore
    except ImportError as error:
        raise ParamsHookError("params_lib 尚未可用（D1 未落地），无法回验参数表。") from error
    import tempfile
    descriptor, raw_path = tempfile.mkstemp(prefix="params-verify-", suffix=".md")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(table_text)
        return params_lib.parse(raw_path)
    finally:
        try:
            os.unlink(raw_path)
        except OSError:
            pass


def build_maintain_prompt(table_text: str, intent: str) -> str:
    return f"""你是实验参数表维护者。下面是一份 PARAMS.md 的参数表与轮次表。

用户意图（只按此意图改动，不得自行增加实验参数）：
<意图>
{intent}
</意图>

规则：
1. 只输出新的 PARAMS.md 全文，不要任何解释、前言或 Markdown 围栏。
2. 保留"参数表"（六列：参数|值|域|自检|责任脚本|状态）与"轮次表"
   （三列：轮次|说明|override）两张表。
3. 不改变表的列结构，只按意图增删改行；表头必须保留。
4. 不能确认语义的改动宁可不动，不许编造参数值。

当前 PARAMS.md 全文：
<PARAMS.md>
{table_text}
</PARAMS.md>
""".strip()


def maintain_params(
    params_md: Path,
    intent: str,
    model_runner: Callable[[str], str] = run_model,
    parse_fn: Callable[[str], dict[str, Any]] | None = None,
    toollog_path: Path | None = None,
) -> dict[str, Any]:
    """核心维护流程：模型改表 → parse 回验 → 通过才写回。

    畸形表（parse 抛异常或返回非 dict）→ block/报错，原文件不动。
    返回 {"ok", "written", "parse_result"} 或抛 ParamsHookError（畸形表）。
    """
    table_text = params_md.read_text(encoding="utf-8")
    prompt = build_maintain_prompt(table_text, intent)
    reply = model_runner(prompt)
    new_text = extract_table_text(reply)
    checker = parse_fn or default_parse_fn
    try:
        parsed = checker(new_text)
    except ParamsHookError:
        raise
    except Exception as error:
        raise ParamsHookError(f"维护后的参数表未能通过机械回验，未写回：{type(error).__name__}: {error}") from error
    if not isinstance(parsed, dict):
        raise ParamsHookError("维护后的参数表回验结果不是合法解析对象，未写回。")
    temporary_path = params_md.with_suffix(".md.tmp")
    temporary_path.write_text(new_text, encoding="utf-8")
    os.replace(temporary_path, params_md)
    if toollog_path is not None:
        write_toollog(toollog_path, f"params_maintain 写回成功：{params_md}")
    return {"ok": True, "written": str(params_md), "parse_result": parsed}


def handle_user_prompt(event: dict[str, Any]) -> dict[str, Any] | None:
    """codex user-prompt 事件：检测改 PARAMS.md 意图，命中则挂状态并指引主模型。"""
    prompt = str(event.get("prompt") or "")
    if not is_params_request(prompt):
        return None
    save_state(
        event,
        {"active": True, "intent": prompt, "created_at": int(time.time())},
    )
    context = """
检测到你要维护 PARAMS.md 参数表。请勿自行改动参数表文件：把"你希望参数变成什么"
的意图（要改哪些参数、改成什么值或状态）用一句话写清楚即可，参数表正文的维护与
机械回验由独立 hook 完成。
""".strip()
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": context,
        }
    }


def handle_stop(
    event: dict[str, Any],
    model_runner: Callable[[str], str] = run_model,
    parse_fn: Callable[[str], dict[str, Any]] | None = None,
    toollog_path: Path | None = None,
) -> dict[str, Any]:
    """codex stop 事件：执行参数表维护；畸形表 block，绝不写回。"""
    state = load_state(event)
    if state is None or not state.get("active"):
        return {}
    intent = str(state.get("intent") or "")
    try:
        params_md = find_params_md(event)
        result = maintain_params(params_md, intent, model_runner, parse_fn, toollog_path)
    except ParamsHookError as error:
        remove_state(event)
        return {
            "decision": "block",
            "reason": (
                "DeepSeek V4 Flash 未能完成参数表维护，PARAMS.md 未改动。"
                f"请只向用户说明原因：{str(error)[:400]}。不要由主模型改写参数表。"
            ),
        }
    remove_state(event)
    return {
        "decision": "block",
        "reason": (
            "DeepSeek V4 Flash 已维护 PARAMS.md 并通过 params_lib 机械回验，"
            f"已写回 {result['written']}。请只向用户确认参数表已更新，"
            "不要自行改写参数表正文。"
        ),
    }


def handle_opencode(
    event: dict[str, Any],
    model_runner: Callable[[str], str] = run_model,
    parse_fn: Callable[[str], dict[str, Any]] | None = None,
    toollog_path: Path | None = None,
) -> dict[str, Any]:
    """opencode 入口：同一核心函数，单事件完成"检测意图→维护→写回"。

    opencode 的具体 hook 事件名与事件结构待接线方确认（不在此臆造）；
    接线方把事件 dict 传入并传递 event_name（仅记录用）。
    与 codex 的差异：opencode 事件通常自带 prompt，没有独立的
    user-prompt 预注册阶段，因此检测到意图即直接执行维护。
    """
    event_name = str(event.get("event_name") or "")
    if toollog_path is not None:
        write_toollog(toollog_path, f"opencode 事件进入（{event_name}）")
    prompt = str(event.get("prompt") or "")
    state = load_state(event)
    if state is None or not state.get("active"):
        if not is_params_request(prompt):
            return {"decision": "allow", "reason": ""}
        state = {"active": True, "intent": prompt, "created_at": int(time.time())}
        save_state(event, state)
    return handle_stop(event, model_runner, parse_fn, toollog_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PARAMS.md 参数表维护 hook（codex / opencode）")
    parser.add_argument("entry", choices=("user-prompt", "stop", "opencode"))
    parser.add_argument("--cwd", type=Path, default=None)
    parser.add_argument("--toollog", type=Path, default=None)
    parser.add_argument("--state-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    global STATE_DIR
    if args.state_dir is not None:
        STATE_DIR = args.state_dir.resolve()

    try:
        event = read_json_input()
    except ParamsHookError as error:
        print(f"params_maintain_hook: {error}", file=sys.stderr)
        return 0
    if args.cwd is not None and "cwd" not in event:
        event["cwd"] = str(args.cwd)
    toollog_path = args.toollog.resolve() if args.toollog is not None else None
    try:
        if args.entry == "user-prompt":
            output = handle_user_prompt(event)
            if output is not None:
                write_json_output(output)
            return 0
        if args.entry == "opencode":
            write_json_output(handle_opencode(event, toollog_path=toollog_path))
            return 0
        write_json_output(handle_stop(event, toollog_path=toollog_path))
        return 0
    except ParamsHookError as error:
        print(f"params_maintain_hook: {error}", file=sys.stderr)
        return 0
    except Exception as error:
        print(f"params_maintain_hook: unexpected error: {error}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""describe_round.py — 描述后流程（D4 / C7）

对某个轮次目录，读 manifest.json + 主题 ARCHITECT.md +（若有）FAIL_SUMMARY.md
作上下文，一次性交 DeepSeek V4 Flash（内部网关）生成该轮每个文件的用途说明，
再写回 log_view 的 store（复用 store.update_entry）。

用法：
    describe_round.py <轮次目录> [--workspace <ws>] [--toollog <path>]
                      [--registry-dir <dir>] [--dry-run]

本模块只允许纯标准库（Python3 无第三方依赖）；log_view 的 RegistryStore 本身
只用 sqlite3（标准库），通过 --registry-dir 指向其目录后动态导入。
"""

from __future__ import annotations

import argparse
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
PURPOSE_MAX_CHARS = 100
CONTEXT_MAX_CHARS = 20_000
DEFAULT_REGISTRY_DIR = Path.home() / ".agents" / "skills" / "log_view"


class DescribeRoundError(RuntimeError):
    pass


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def write_toollog(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"[{now_iso()}] {message}\n")


def chat_settings(config_path: Path = CODEX_CONFIG_PATH) -> tuple[str, str]:
    """读取 内部网关配置（抄 report_hook.py 的读取逻辑）。

    返回 (endpoint, api_key)。endpoint 形如 http://.../chat/completions，
    api_key 来自 codex config.toml 里 internal provider 的 env_key 环境变量。
    """
    try:
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise DescribeRoundError("找不到 内部网关配置，无法调用描述模型。") from error
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise DescribeRoundError("内部网关配置无法读取，无法调用描述模型。") from error

    providers = config.get("model_providers")
    provider = providers.get(MODEL_PROVIDER) if isinstance(providers, dict) else None
    if not isinstance(provider, dict):
        raise DescribeRoundError("内部网关配置缺少描述模型所需的提供方设置。")
    base_url = str(provider.get("base_url") or "").rstrip("/")
    env_key = str(provider.get("env_key") or "")
    if not base_url.startswith(("https://", "http://")) or not env_key:
        raise DescribeRoundError("内部网关配置缺少可用地址或凭据环境变量名称。")
    api_key = os.environ.get(env_key)
    if not api_key:
        raise DescribeRoundError("内部网关凭据未注入当前进程，未生成用途说明。")
    return f"{base_url}/chat/completions", api_key


def run_model(prompt: str) -> str:
    """调用 DeepSeek V4 Flash 生成用途说明（一次性，仿 cmd_purposes 风格）。"""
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
        raise DescribeRoundError(f"描述模型调用失败：{detail.strip()[:300]}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise DescribeRoundError("描述模型在 5 分钟内没有完成。") from error
    try:
        payload = json.loads(raw_response)
    except json.JSONDecodeError as error:
        raise DescribeRoundError("描述模型返回了无法解析的内容。") from error
    choices = payload.get("choices") if isinstance(payload, dict) else None
    first_choice = choices[0] if isinstance(choices, list) and choices else None
    message = first_choice.get("message") if isinstance(first_choice, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str) and content.strip():
        return content.strip()
    raise DescribeRoundError("描述模型返回了空内容。")


def load_registry_store(workspace: Path, registry_dir: Path | None = None) -> Any:
    """动态导入 log_view 的 RegistryStore（只依赖标准库）。

    registry_dir 默认指向 ~/.agents/skills/log_view。log_view 模块间有
    兄弟依赖（registry_classify 等），故将目录加入 sys.path 后常规 import。
    目录保持留在 sys.path（幂等插入），否则后续实例化会再失败。
    导入失败时报错并给出定位信息（哪个文件哪一段），而不是静默降级。
    """
    directory = Path(registry_dir) if registry_dir is not None else DEFAULT_REGISTRY_DIR
    store_module_path = directory / "registry_store.py"
    if not store_module_path.is_file():
        raise DescribeRoundError(f"registry_store.py 不存在：{store_module_path}")
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))
    try:
        from registry_store import RegistryStore
    except ImportError as error:
        raise DescribeRoundError(
            f"无法导入 log_view RegistryStore（registry-dir={directory}）：{error}"
        ) from error
    if not callable(getattr(RegistryStore, "__init__", None)):
        raise DescribeRoundError(f"RegistryStore 类不存在：{store_module_path}")
    return RegistryStore


def round_topic_dir(round_dir: Path) -> Path:
    """从轮次目录定位主题目录（.worklog/<主题>/rounds/<轮次>/ → 上两级）。"""
    parent = round_dir.parent
    if parent.name == "cells":
        parent = parent.parent
    topic = parent.parent
    return topic


def collect_context(round_dir: Path) -> dict[str, Any]:
    """读 manifest.json + 主题 ARCHITECT.md +（若有）FAIL_SUMMARY.md 作上下文。"""
    topic_dir = round_topic_dir(round_dir)
    manifest_path = round_dir / "manifest.json"
    context: dict[str, Any] = {
        "round_dir": str(round_dir),
        "topic_dir": str(topic_dir),
    }
    if not manifest_path.is_file():
        raise DescribeRoundError(f"读取轮次快照失败：{manifest_path} 不存在（每轮必须有 manifest.json）。")
    try:
        context["manifest"] = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DescribeRoundError(f"读取轮次快照 manifest.json 失败（{manifest_path}）：{error}") from error
    architect_path = topic_dir / "ARCHITECT.md"
    if architect_path.is_file():
        context["architect"] = architect_path.read_text(encoding="utf-8", errors="replace")[:CONTEXT_MAX_CHARS]
    else:
        context["architect"] = ""
    fail_summary_path = round_dir / "FAIL_SUMMARY.md"
    if fail_summary_path.is_file():
        context["fail_summary"] = fail_summary_path.read_text(encoding="utf-8", errors="replace")[:CONTEXT_MAX_CHARS]
    else:
        context["fail_summary"] = ""
    return context


def list_round_files(round_dir: Path, workspace: Path) -> list[str]:
    """列出该轮所有文件（相对 workspace 的路径，与 store 中 path 一致）。"""
    files: list[str] = []
    for current, _directories, names in os.walk(round_dir):
        for name in names:
            full_path = Path(current) / name
            try:
                files.append(str(full_path.resolve().relative_to(workspace.resolve())))
            except ValueError:
                files.append(str(full_path))
    return sorted(files)


def build_prompt(context: dict[str, Any], files: list[str]) -> str:
    """拼装一次性上下文 + 文件清单的提示词。"""
    manifest_text = json.dumps(context.get("manifest"), ensure_ascii=False) if context.get("manifest") else "（无 manifest.json）"
    lines = [
        "为下列实验轮次文件生成不超过20个中文字符的用途说明。",
        "只输出 JSON 对象，键为文件路径（与下列清单完全一致），值为说明。",
        "",
        "## 轮次上下文",
        f"- 轮次目录: {context['round_dir']}",
        f"- 主题目录: {context['topic_dir']}",
        "",
        "### manifest.json（参数快照）",
        json.dumps(context["manifest"], ensure_ascii=False)[:CONTEXT_MAX_CHARS],
        "",
        "### ARCHITECT.md（主题架构说明）",
        context.get("architect") or "（无）",
        "",
        "### FAIL_SUMMARY.md（失败汇总，如有）",
        context.get("fail_summary") or "（无）",
        "",
        "## 本轮文件清单",
    ]
    lines.extend(f"- {path}" for path in files)
    return "\n".join(lines)


def parse_purposes(text: str) -> dict[str, str]:
    """解析模型返回的 {path: 用途} JSON（容忍围栏与前后缀文本）。"""
    cleaned = text.strip().strip("`")
    cleaned = re.sub(r"^json\s+", "", cleaned, flags=re.IGNORECASE)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise DescribeRoundError("描述模型未返回 JSON 对象，无法写回。")
    try:
        payload = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as error:
        raise DescribeRoundError(f"描述模型返回的 JSON 无法解析：{error}")
    if not isinstance(payload, dict):
        raise DescribeRoundError("描述模型返回的内容不是 JSON 对象。")
    purposes: dict[str, str] = {}
    for path, purpose in payload.items():
        if isinstance(purpose, str) and purpose.strip():
            purposes[str(path)] = purpose.strip()[:PURPOSE_MAX_CHARS]
    return purposes


def describe_round(
    round_dir: Path,
    workspace: Path,
    model_runner: Callable[[str], str] = run_model,
    registry_dir: Path | None = None,
    toollog_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """核心编排：收集上下文 → 列文件 → 模型生成用途 → 写回 store。

    model_runner 可注入以便测试（单测绝不真调网络）。
    返回 {"round_dir", "files", "purposes", "written", "skipped"}。
    """
    log_path = toollog_path or (workspace / "event_layer" / "toollog" / "describe_round.log")
    write_toollog(log_path, f"describe_round 开始：round_dir={round_dir} workspace={workspace} dry_run={dry_run}")

    round_dir = Path(round_dir).resolve()
    workspace = Path(workspace).resolve()
    context = collect_context(round_dir)
    files = list_round_files(round_dir, workspace)
    if not files:
        write_toollog(log_path, f"describe_round 无文件可描述：round_dir={round_dir}")
        return {"round_dir": str(round_dir), "files": [], "purposes": {}, "written": [], "skipped": []}

    prompt = build_prompt(context, files)
    try:
        reply = model_runner(prompt)
    except DescribeRoundError as error:
        write_toollog(log_path, f"describe_round 模型调用失败（{round_dir}）：{error}")
        raise
    purposes = parse_purposes(reply)
    write_toollog(log_path, f"describe_round 模型返回用途 {len(purposes)}/{len(files)} 条：round_dir={round_dir}")

    if dry_run:
        return {
            "round_dir": str(round_dir),
            "files": files,
            "purposes": purposes,
            "written": list(purposes.keys()),
            "skipped": [path for path in files if path not in purposes],
        }

    store = load_registry_store(workspace, registry_dir)(workspace)
    written: list[str] = []
    skipped: list[str] = []
    for rel_path in files:
        entry = store.get_by_path(rel_path)
        if entry is None:
            skipped.append(rel_path)
            continue
        purpose = purposes.get(rel_path, "")
        if not purpose:
            skipped.append(rel_path)
            continue
        tags = [*entry.get("tags", []), "purposed"]
        store.update_entry(entry["id"], purpose=purpose, tags=tags)
        written.append(rel_path)

    write_toollog(log_path, f"describe_round 写回完成：written={len(written)} skipped={len(skipped)} round_dir={round_dir}")
    return {
        "round_dir": str(round_dir),
        "files": files,
        "purposes": purposes,
        "written": written,
        "skipped": skipped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="描述后流程：生成某轮次全部文件用途并写回 log_view store")
    parser.add_argument("round_dir", help="轮次目录，如 .worklog/<主题>/rounds/<轮次>")
    parser.add_argument("--workspace", default=None, help="log_view workspace（含 event_layer/log_registry.sqlite3）")
    parser.add_argument("--toollog", default=None, help="toollog 输出路径（默认 <workspace>/event_layer/toollog/describe_round.log）")
    parser.add_argument("--registry-dir", default=None, help="log_view registry_store.py 所在目录")
    parser.add_argument("--dry-run", action="store_true", help="只生成用途，不写回 store")
    args = parser.parse_args(argv)

    round_dir = Path(args.round_dir).expanduser().resolve()
    if not round_dir.is_dir():
        print(f"[describe_round] 轮次目录不存在：{round_dir}", file=sys.stderr)
        return 2
    workspace = Path(args.workspace).expanduser().resolve() if args.workspace else round_topic_dir(round_dir).parent
    toollog_path = Path(args.toollog).expanduser() if args.toollog else None
    try:
        result = describe_round(
            round_dir,
            workspace,
            registry_dir=Path(args.registry_dir).expanduser() if args.registry_dir else None,
            toollog_path=toollog_path,
            dry_run=args.dry_run,
        )
    except DescribeRoundError as error:
        print(f"[describe_round] 失败：{error}", file=sys.stderr)
        if toollog_path is not None:
            write_toollog(toollog_path, f"describe_round 失败（{round_dir}）：{error}")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""code-review-hook: 审核与润色钩子的统一入口。

所有能力都是 packs/<name>/ 场景包, 本文件按 stage × tool × selector 路由:
  before 阶段: action=mutate 的包调用包内 handler.py, 返回 {"args": ...} 改参数。
  after  阶段: action=review 的包参与规则聚合, 返回 {"output": ...} 注入审核意见。

pack.yaml 字段: name/order/enabled, stage(before|after), tools(逗号分隔),
action(review|mutate), rules(规则文件名), timeout(秒), detect 声明式识别器
(content_regex/path_glob/command_regex, require any|all); detect.py 优先于声明式。
default 包是 after 阶段的恒真兜底, 不参与 before 路由。
gemini_client.py 是 comment/commit 两个 mutate 包共用的 Gemini 客户端。

输入 stdin 一行 JSON: {"hook":"tool.execute.after","tool":"write|edit",
  "input":{"args":{"filePath":...}},"context":{"sessionID":...}} (由 plugins-v2/code-review 传入);
输出 stdout 一行 JSON {"output":"..."}, 无输出则不注入。

场景识别 = packs 目录 (识别器与规则正文一体化):
  packs/<pack>/pack.yaml + rules.md (+ 可选 detect.py)
  pack.yaml 字段: name 场景名; order 排序权重 (缺省 10, default 恒最后);
    detect 声明式识别器: {require: any|all 缺省 any,
      content_regex: 内容正则列表 (只扫前 4096 字符),
      path_glob: glob 列表 (匹配 rel_path 或绝对路径)}
  detect.py 钩子: 包内存在时优先于声明式, 定义 match(path, rel, content)->bool, 出错回退声明式并记日志。
  default 包无 detect = 恒真兜底, 恒排最后。
跳过: 后缀命中 config.json skip_suffixes(缺省内建集合) 或文件名以"."开头, 内容<8字符,
sha1 去重 (seen.json); enabled=false 或环境变量 CODE_REVIEW_DISABLE=1 时直接返回0。
"""

from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import yaml as _yaml
except ImportError:  # 环境有 PyYAML, 此处仅兜底
    _yaml = None

BASE_DIR = Path(__file__).resolve().parent
PACKS_DIR = BASE_DIR / "packs"
REVIEWS_DIR = BASE_DIR / "reviews"
LOG_PATH = BASE_DIR / "review_hook.log"
SEEN_PATH = BASE_DIR / "seen.json"
CONFIG_PATH = BASE_DIR / "config.json"
STATE_DIR = BASE_DIR / "commit_state"  # commit-polish 在 before 钩子里写入 pre-commit HEAD
CONTENT_SCAN_CHARS = 4096  # content_regex 只扫文件前 N 字符

DEFAULT_CONFIG = {
    "enabled": True,
    "model": "deepseek/deepseek-v4-flash",
    "max_code_chars": 20000,
    "max_context_chars": 6000,
    "summary_chars": 1400,
    "dedupe_minutes": 300,
    "max_tokens": 1600,
    "units": {
        "comment-polish": {"enabled": True, "disabled_tools": ["edit"]},
        "commit-polish": {"enabled": True},
        "review-code": {"enabled": False},
        "review-commit": {"enabled": False},
    },
    "disabled_packs": [],
    "skip_suffixes": [
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp",
        ".so", ".ko", ".o", ".a", ".bin", ".gz", ".zip", ".xz", ".zst",
        ".apk", ".img", ".boot", ".dtbo", ".vmlinux", ".md", ".txt",
    ],
}


def log(msg: str) -> None:
    try:
        with LOG_PATH.open("a") as fh:
            fh.write(f"[{datetime.now(timezone.utc).isoformat()}] {msg}\n")
    except OSError:
        pass


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with CONFIG_PATH.open("r") as fh:
            cfg.update(json.load(fh))
    except (OSError, json.JSONDecodeError):
        pass
    return cfg


def get_skip_suffixes(cfg: dict) -> set[str]:
    vals = cfg.get("skip_suffixes")
    if isinstance(vals, list):
        return {str(v).lower() for v in vals}
    return {v.lower() for v in DEFAULT_CONFIG["skip_suffixes"]}


def is_skippable(path: Path, cfg: dict) -> bool:
    """跳过: 后缀在 skip_suffixes 中, 或文件名以 "." 开头。"""
    return path.suffix.lower() in get_skip_suffixes(cfg) or path.name.startswith(".")


def arg_path(args: dict) -> str:
    """opencode v1 用 filePath, 新工具用 path/file; 统一取第一个非空值。"""
    return str(args.get("filePath") or args.get("path") or args.get("file") or "")


def get_api_key() -> str:
    env_key = os.getenv("INTERNAL_VISION_API_KEY") or os.getenv("MY_GATEWAY_API_KEY")
    if env_key:
        return env_key
    auth = Path.home() / ".local/share/opencode/auth.json"
    key = json.loads(auth.read_text()).get("Internal-DS", {}).get("key")
    if not key:
        raise RuntimeError("no Internal-DS api key found")
    return key


# ------------------------------------------------ packs 引擎: 识别 = detect.py 钩子(优先)
# 或 pack.yaml 声明式 detect, default 恒排最后兜底。

def _mini_yaml(text: str) -> dict:
    """极简 YAML 子集解析 (pack.yaml 所需), PyYAML 不可用时兜底。"""
    out: dict = {}
    section: str | None = None
    cur_key: str | None = None
    for line in text.splitlines():
        line = line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.lstrip()
        if stripped.startswith("- "):
            item = stripped[2:].strip().strip('"').strip("'")
            if section is not None and cur_key is not None:
                out[section][cur_key].append(item)
            continue
        key, _, val = stripped.partition(":")
        key = key.strip()
        v = val.strip().strip('"').strip("'")
        if not len(line) - len(stripped):  # 顶格 → 新的顶层 section
            section, cur_key = key, None
            out[section] = {} if not v else v
        elif section is not None:
            if not isinstance(out[section], dict):
                out[section] = {}
            cur_key = key
            out[section][key] = [] if not v else v
    return out


def load_pack_yaml(yaml_path: Path) -> dict:
    try:
        text = yaml_path.read_text(encoding="utf-8")
    except OSError as exc:
        log(f"pack yaml read failed {yaml_path}: {exc}")
        return {}
    try:
        if _yaml is None:
            return _mini_yaml(text)
        meta = _yaml.safe_load(text)
        return meta if isinstance(meta, dict) else {}
    except Exception as exc:
        log(f"pack yaml parse failed {yaml_path}: {exc}")
        return {}


def iter_packs(stage: str | None = None) -> list[dict]:
    """扫描 packs/*/, 返回包列表; stage 非空时只返回该阶段的包。

    包 dict: {name, stage, order, tools, action, timeout, dir, rule_text,
    detect, has_detect_py}。
    """
    packs: list[dict] = []
    for pack_dir in sorted(PACKS_DIR.glob("*/")):
        meta = load_pack_yaml(pack_dir / "pack.yaml")
        if not meta:
            log(f"pack skip: {pack_dir.name} (pack.yaml 缺失)")
            continue
        pack_stage = str(meta.get("stage") or "after")
        if stage is not None and pack_stage != stage:
            continue
        rule_path = pack_dir / str(meta.get("rules") or "rules.md")
        if not rule_path.is_file():
            log(f"pack skip: {pack_dir.name} (规则文件缺失: {rule_path.name})")
            continue
        if meta.get("enabled") is False:
            log(f"pack disabled: {pack_dir.name}")
            continue
        try:
            rule_text = rule_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log(f"pack skip: {pack_dir.name} (规则读取失败: {exc})")
            continue
        try:
            order = int(meta.get("order") or 10)
            timeout = int(meta.get("timeout") or 0)
        except (TypeError, ValueError):
            order, timeout = 10, 0
        packs.append({
            "name": str(meta.get("name") or pack_dir.name),
            "stage": pack_stage,
            "order": order,
            "tools": _as_list(meta.get("tools")),
            "action": str(meta.get("action") or "review"),
            "timeout": timeout,
            "dir": pack_dir,
            "rule_text": rule_text,
            "detect": meta.get("detect") or {},
            "has_detect_py": (pack_dir / "detect.py").is_file(),
        })
    return packs


def load_detect_py(pack_dir: Path, pack_name: str):
    """importlib 从 pack 目录加载 detect.py, 返回模块对象。"""
    module_name = "crp_" + re.sub(r"[^A-Za-z0-9_]", "_", pack_name) + "_" + pack_dir.name
    spec = importlib.util.spec_from_file_location(module_name, str(pack_dir / "detect.py"))
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot create module spec for detect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _as_list(val) -> list[str]:
    """detect/tools 字段统一成列表 (容忍单字符串和逗号分隔写法)。"""
    if isinstance(val, str):
        return [s.strip() for s in val.split(",") if s.strip()]
    return list(val) if isinstance(val, list) else []


def _path_glob_any(path_abs: str, rel: str, patterns: list[str]) -> bool:
    """glob: 绝对路径 / rel_path / "/"+rel_path 任一命中即真。"""
    return any(fnmatch.fnmatch(c, p) for p in patterns for c in (path_abs, rel, "/" + rel))


def eval_declarative(detect: dict, path_abs: str, rel: str, content: str,
                     command: str = "") -> bool:
    """声明式识别: content_regex/path_glob/command_regex 按 require 组合。"""
    if not detect:
        return False
    groups: list[bool] = []
    content_pats = _as_list(detect.get("content_regex"))
    if content_pats:
        groups.append(any(re.search(p, content[:CONTENT_SCAN_CHARS]) for p in content_pats))
    path_pats = _as_list(detect.get("path_glob"))
    if path_pats:
        groups.append(_path_glob_any(path_abs, rel, path_pats))
    command_pats = _as_list(detect.get("command_regex"))
    if command_pats:
        groups.append(any(re.search(p, command) for p in command_pats))
    if not groups:
        return False
    return all(groups) if str(detect.get("require") or "any") == "all" else any(groups)


def evaluate_detect(pack: dict, path_abs: str, rel: str, content: str,
                    command: str = "") -> bool:
    """包识别入口: detect.py 钩子优先, 出错回退声明式并记日志。"""
    if pack.get("has_detect_py"):
        try:
            fn = getattr(load_detect_py(pack["dir"], pack["name"]), "match", None)
            if fn is None:
                raise RuntimeError("detect.py 未定义 match(path, rel, content)")
            return bool(fn(path_abs, rel, content))
        except Exception as exc:
            log(f"pack {pack['name']}: detect.py 加载/执行失败, 回退声明式: {exc}")
    return eval_declarative(pack["detect"], path_abs, rel, content, command)


def compute_rel_path(file_path: Path, directory: str | None) -> str:
    try:
        base = Path(directory) if directory else Path.home()
        return file_path.relative_to(base).as_posix()
    except (ValueError, OSError):
        return file_path.as_posix()


def select_packs(file_path: Path, rel: str, content: str,
                 packs: list[dict] | None = None) -> tuple[list[dict], dict | None]:
    """返回 (按 order 排序的命中包列表, default 包或 None); default 不参与命中。"""
    all_packs = packs if packs is not None else iter_packs("after")
    default_pack = next((p for p in all_packs if p["name"] == "default"), None)
    hits = [p for p in all_packs if p["name"] != "default"
            and evaluate_detect(p, file_path.as_posix(), rel, content)]
    hits.sort(key=lambda p: (p["order"], p["name"]))
    return hits, default_pack


def unit_on(cfg: dict, name: str, tool: str = "") -> bool:
    """config.json 的 units 开关: enabled=false 或 tool 在 disabled_tools 中即关闭。"""
    unit = (cfg.get("units") or {}).get(name)
    if not isinstance(unit, dict):
        return True
    if unit.get("enabled") is False:
        return False
    return not (tool and tool in _as_list(unit.get("disabled_tools") or []))


def pack_enabled(cfg: dict, name: str, tool: str = "") -> bool:
    """单元开关 + 旧的 disabled_packs 黑名单。"""
    return unit_on(cfg, name, tool) and name not in set(cfg.get("disabled_packs") or [])


def select_before_packs(tool: str, args: dict, cfg: dict) -> list[dict]:
    """before 阶段选包: tool 命中 + 单元启用 + action=mutate + detect 命中。"""
    file_arg = arg_path(args)
    if tool in ("write", "edit") and not file_arg:
        log(f"{tool}: no path in args keys={sorted(args)}")
    path = Path(file_arg).expanduser() if file_arg else None
    rel = compute_rel_path(path, None) if path else ""
    content = str(args.get("content") or args.get("newString") or "")
    command = str(args.get("command") or "")
    hits = []
    for pack in iter_packs("before"):
        if pack["action"] != "mutate":
            continue
        if pack["tools"] and tool not in pack["tools"]:
            continue
        if not pack_enabled(cfg, pack["name"], tool):
            continue
        if evaluate_detect(pack, path.as_posix() if path else "", rel, content, command):
            hits.append(pack)
    hits.sort(key=lambda p: (p["order"], p["name"]))
    return hits


def load_handler(pack: dict):
    """importlib 从包目录加载 handler.py, 返回模块对象。"""
    handler_path = pack["dir"] / "handler.py"
    if not handler_path.is_file():
        return None
    module_name = "crh_" + re.sub(r"[^A-Za-z0-9_]", "_", pack["name"])
    spec = importlib.util.spec_from_file_location(module_name, str(handler_path))
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot create module spec for handler.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------- db 会话上下文

def fetch_session_context(session_id: str, max_chars: int = 6000) -> tuple[str, str, str]:
    """返回 (最近用户需求文本, 最近 AI 推理文本, 项目目录)。"""
    db = Path.home() / ".local/share/opencode/opencode.db"
    if not session_id or not db.exists():
        return "", "", ""
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=3)
    except sqlite3.Error as exc:
        log(f"opendb failed: {exc}")
        return "", "", ""
    try:
        row = con.execute(
            "select directory from session where id=?", (session_id,)
        ).fetchone()
        directory = row[0] or "" if row else ""
        rows = con.execute(
            "select id, json_extract(data,'$.role') from message where session_id=? "
            "order by time_created desc limit 30", (session_id,),
        ).fetchall()
        user_text = reason_text = ""
        for mid, role in rows:
            user_buf = reason_buf = ""
            for (pdata,) in con.execute(
                "select data from part where message_id=? order by time_created", (mid,)
            ).fetchall():
                try:
                    p = json.loads(pdata)
                except json.JSONDecodeError:
                    continue
                if p.get("type") == "text" and p.get("text"):
                    user_buf += p["text"] + "\n"
                elif p.get("type") == "reasoning" and p.get("text"):
                    reason_buf += p["text"] + "\n"
            if role == "user" and not user_text:
                user_text = user_buf
            elif role == "assistant" and not reason_text and reason_buf:
                reason_text = reason_buf
            if user_text and reason_text:
                break
        budget = max(1, max_chars)
        return user_text[:budget], reason_text[:budget], directory
    except sqlite3.Error as exc:
        log(f"db query failed: {exc}")
        return "", "", ""
    finally:
        con.close()


# ------------------------------------------------------------------ 审核调用

def build_prompt(code: str, file_path: str, rule_text: str,
                 dict_text: tuple[str, str, str], scene_hits: list[str]) -> str:
    return (
        "你是一位经验丰富的代码审核员。用户正在使用 AI 开发助手工作，"
        "助手刚刚写入/修改了一份代码文件。请结合给出的上下文审核这份代码。\n\n"
        "【用户本次需求】\n" + (dict_text[0] or "(无法获取, 请基于代码自述推断)")
        + "\n\n【AI 最近的执行思路与决策依据】\n" + (dict_text[1] or "(无法获取)")
        + "\n\n【项目目录】\n" + (dict_text[2] or "(未知)")
        + "\n\n【被审核文件】\n" + file_path
        + ("\n【命中的场景规范】\n" + ", ".join(scene_hits) if scene_hits else "")
        + "\n\n【审核规则】\n" + rule_text
        + "\n\n【代码内容】\n" + code
        + "\n\n请输出：\n"
        "1. 对照【审核规则】逐条核对，明确指出不符合项（引用代码片段/行号）。\n"
        "2. 找出用户/实现者可能忽略的隐藏坑：边界条件、异常路径、资源泄漏、"
        "安全、幂等性、与项目上下文冲突、调试残留等。\n"
        "3. 结合代码应用场景给出领域知识提醒（该代码使用场景下的特定约束）。\n"
        "4. 最后给结论：`结论A` 可直接使用 / `结论B` 建议修改（列必须改的点）/ `结论C` 不建议（说明重写要点）。\n"
        "使用中文 Markdown，精炼，控制在 900 字内。"
    )


def call_model(cfg: dict, prompt: str) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=get_api_key(), base_url="http://internal-gateway.invalid/v1",
                    timeout=150, max_retries=1)
    resp = client.chat.completions.create(
        model=cfg["model"],
        messages=[{"role": "user", "content": prompt}],
        max_tokens=cfg["max_tokens"],
    )
    return resp.choices[0].message.content or ""


def build_rule_text(hits: list[dict], default_pack: dict | None) -> tuple[str, list[str], list[str]]:
    """拼接规则正文; 返回 (正文, 全部名称[含default, 用于日志/记录], 场景名[不含default])。"""
    rule_parts, names = [], []
    for p in hits + ([default_pack] if default_pack else []):
        rule_parts.append(f"### 规则: {p['name']}\n" + p["rule_text"])
        names.append(p["name"])
    return "\n\n".join(rule_parts), names, [n for n in names if n != "default"]


# ------------------------------------------------------- 提交信息审核 (bash 通道)

def run_git(directory: str, *args: str) -> str:
    try:
        res = subprocess.run(["git", "-C", directory or ".", *args],
                             capture_output=True, text=True, timeout=10)
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def dedupe_ok(cfg: dict, key: str) -> bool:
    """True = key 是新的(并记录); False = 近期已审核过。"""
    try:
        seen = json.loads(SEEN_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        seen = {}
    ago = time.time() - int(cfg["dedupe_minutes"]) * 60
    if seen.get(key, 0) > ago:
        return False
    seen = {k: v for k, v in seen.items() if v > ago}
    seen[key] = time.time()
    try:
        SEEN_PATH.write_text(json.dumps(seen, indent=1))
    except OSError:
        pass
    return True


def build_commit_prompt(message: str, stat_text: str,
                        dict_text: tuple[str, str, str], rule_text: str) -> str:
    return (
        "你是一位资深内核/系统开发者, 正在审核一条 git 提交信息。\n\n"
        "【用户本次需求】\n" + (dict_text[0] or "(无法获取)")
        + "\n\n【AI 最近的执行思路】\n" + (dict_text[1] or "(无法获取)")
        + "\n\n【提交信息】\n" + message
        + "\n\n【改动统计】\n" + (stat_text or "(无)")
        + "\n\n【审核规则】\n" + rule_text
        + "\n\n请输出：\n"
        "1. 对照【审核规则】逐条核对，指出必须改的点（引用原文）。\n"
        "2. 指出信息与改动不符、遗漏 WHY、trailer 被破坏等隐藏坑。\n"
        "3. 结论：结论A 可直接使用 / 结论B 建议修改（列必须改点）/ 结论C 不建议。\n"
        "使用中文 Markdown，精炼，控制在 500 字内。"
    )


def handle_before(req: dict, cfg: dict) -> int:
    """before 阶段: 顺序运行 action=mutate 的包, 合并它们对 args 的改写。"""
    tool = str(req.get("tool") or "")
    args = req.get("input") or {}
    if not isinstance(args, dict):
        args = {}
    ctx = req.get("context") or {}
    merged: dict = {}
    for pack in select_before_packs(tool, args, cfg):
        try:
            handler = load_handler(pack)
            fn = getattr(handler, "mutate", None) if handler else None
            if fn is None:
                log(f"pack {pack['name']}: handler.py 未定义 mutate(args, pack, ctx)")
                continue
            changed = fn(args, pack, {
                "tool": tool,
                "call_id": str(ctx.get("callID") or ""),
                "session_id": str(ctx.get("sessionID") or ""),
                "cfg": cfg,
            })
        except Exception as exc:
            log(f"pack {pack['name']}: mutate 失败, 跳过: {exc!r}")
            continue
        if isinstance(changed, dict) and changed:
            args.update(changed)
            merged.update(changed)
    print(json.dumps({"args": merged}, ensure_ascii=False))
    return 0


def handle_bash_commit(req: dict, cfg: dict) -> int:
    if not pack_enabled(cfg, "review-commit", "bash"):
        return 0
    args = (req.get("input") or {}).get("args") or {}
    cmd = str(args.get("command") or "")
    if not re.search(r"\bgit\b[^|;&]*\bcommit\b", cmd):
        return 0

    ctx = req.get("context") or {}
    call_id = str(ctx.get("callID") or "")
    state_path = STATE_DIR / f"{call_id}.json"
    try:
        state = json.loads(state_path.read_text())
    except (OSError, json.JSONDecodeError):
        log(f"commit review: no state for callID={call_id!r}")
        return 0
    try:
        state_path.unlink()
    except OSError:
        pass

    directory = str(state.get("dir") or "")
    before = str(state.get("head") or "")
    after = run_git(directory, "rev-parse", "HEAD")
    if not after or after == before:
        log("commit review: HEAD unchanged, skip")
        return 0
    if not dedupe_ok(cfg, f"commit:{after}"):
        log(f"skip duplicate commit {after[:12]}")
        return 0

    packs = iter_packs("after")
    disabled = set(cfg.get("disabled_packs") or [])
    commit_pack = next((p for p in packs if p["name"] == "commitmsg"), None)
    if commit_pack is None or commit_pack["name"] in disabled:
        log("commit review: commitmsg pack missing/disabled")
        return 0
    default_pack = next((p for p in packs if p["name"] == "default"), None)
    if default_pack and default_pack["name"] in disabled:
        default_pack = None
    rule_text, all_names, _ = build_rule_text([commit_pack], default_pack)

    message = run_git(directory, "log", "-1", "--format=%B")
    if not message.strip():
        return 0
    stat_text = run_git(directory, "show", "--stat", "--format=", "-1")[:2000]

    session_id = str(ctx.get("sessionID") or "")
    dict_text = fetch_session_context(session_id, int(cfg["max_context_chars"]))
    prompt = build_commit_prompt(message, stat_text, dict_text, rule_text)
    log(f"review commit {after[:12]} rules={all_names} session={session_id}")

    try:
        review = call_model(cfg, prompt)
    except Exception as exc:
        log(f"commit review model failed: {exc}")
        return 0
    if not review.strip():
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    record = [f"# 提交信息审核 {stamp}", "",
              f"- 提交: `{after}`", f"- 会话: `{session_id}`",
              f"- 规则: {', '.join(all_names) if all_names else 'default'}",
              f"- 模型: {cfg['model']}", "", review, ""]
    try:
        REVIEWS_DIR.mkdir(parents=True, exist_ok=True)
        (REVIEWS_DIR / f"{stamp}-commit-{after[:12]}.md").write_text(
            "\n".join(record), encoding="utf-8")
    except OSError as exc:
        log(f"save commit review failed: {exc}")

    summary = review[: int(cfg["summary_chars"])].rstrip()
    print(json.dumps({"output": "【提交信息审核(deepseek-v4-flash)】\n" + summary},
                     ensure_ascii=False))
    return 0


def main() -> int:
    try:
        raw = sys.stdin.read()
        req = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        log("stdin not JSON")
        return 0
    cfg = load_config()
    if not cfg["enabled"] or os.getenv("CODE_REVIEW_DISABLE") == "1":
        return 0

    hook = str(req.get("hook") or "")
    if hook == "tool.execute.before":
        return handle_before(req, cfg)

    tool = req.get("tool") or ""
    if tool == "bash":
        return handle_bash_commit(req, cfg)
    if tool not in ("write", "edit"):
        return 0
    if not pack_enabled(cfg, "review-code", tool):
        return 0
    args = (req.get("input") or {}).get("args") or {}
    file_path = arg_path(args)
    if not file_path:
        log(f"skip: no filePath in {tool} args")
        return 0

    path = Path(file_path).expanduser()
    if is_skippable(path, cfg):
        return 0

    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        content = str(args.get("content") or "")
        log(f"read fallback {file_path}: {exc}")
    if len(content.strip()) < 8:
        return 0

    max_code = int(cfg["max_code_chars"])
    full_code = content
    code = full_code[:max_code]
    if len(full_code) > max_code:
        code += f"\n...(文件总长 {len(full_code)} 字符, 超出部分省略)"

    digest = hashlib.sha1(f"{file_path}\0{full_code}".encode()).hexdigest()[:16]
    if not dedupe_ok(cfg, digest):
        log(f"skip duplicate {file_path} {digest}")
        return 0

    session_id = (req.get("context") or {}).get("sessionID") or ""
    dict_text = fetch_session_context(session_id, int(cfg["max_context_chars"]))

    rel = compute_rel_path(path, dict_text[2] or None)
    hits, default_pack = select_packs(path, rel, full_code)
    disabled = set(cfg.get("disabled_packs") or [])
    hits = [p for p in hits if p["name"] not in disabled]
    if default_pack and default_pack["name"] in disabled:
        default_pack = None
    rule_text, all_names, scene_names = build_rule_text(hits, default_pack)
    if not rule_text:
        log(f"no packs available, skip review {file_path}")
        return 0

    prompt = build_prompt(code, file_path, rule_text, dict_text, scene_names)
    log(f"review: {tool} {file_path} rules={all_names} session={session_id}")

    try:
        review = call_model(cfg, prompt)
    except Exception as exc:
        log(f"model call failed: {exc}")
        return 0
    if not review.strip():
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    record = [f"# 代码审核 {stamp}", "",
              f"- 文件: `{file_path}`", f"- 会话: `{session_id}`",
              f"- 场景规则: {', '.join(all_names) if all_names else 'default'}",
              f"- 模型: {cfg['model']}", "", review, ""]
    try:
        REVIEWS_DIR.mkdir(parents=True, exist_ok=True)
        (REVIEWS_DIR / f"{stamp}-{path.stem[:40]}-{digest}.md").write_text(
            "\n".join(record), encoding="utf-8")
    except OSError as exc:
        log(f"save review failed: {exc}")

    summary = review[: int(cfg["summary_chars"])].rstrip()
    if len(review) > int(cfg["summary_chars"]):
        summary += f"\n...(完整审核意见见 `{REVIEWS_DIR}`)"
    print(json.dumps({"output": "【代码审核(deepseek-v4-flash)】\n" + summary}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

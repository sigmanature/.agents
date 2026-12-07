#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vscode-tools MCP server.

把两个原本只存在于 OpenCode 插件里的"工具"桥接成 Kiro 可调用的 MCP 工具:

  * vscode_highlight —— 在 VS Code 里高亮指定文件的行区间（带批注）。
                        逻辑复刻自 ~/.agents/hooks/vscode-highlight/index.ts：
                        读端口文件 -> POST /highlight -> 失败降级 code --goto。
  * diff_preview    —— 在 VS Code 里打开"文件 vs 改动变体"的并排 diff，不改真实文件。
                        直接复用已有 TS 的 CLI 入口（node --experimental-strip-types index.ts ...），
                        避免逻辑二次实现、保持单一事实源。

协议：手写 JSON-RPC over stdio（NDJSON 分帧，兼容 legacy content-length），
      与 ~/.agents/skills/opencode-secure-mcp 的 server 完全同风格，确保 Kiro 能加载。
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
from typing import Any

SERVER_NAME = "vscode-tools-mcp"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2025-03-26"

HOME = pathlib.Path.home()
# vscode-highlight 相关路径（与 index.ts 保持一致）
PORT_FILE = HOME / ".config" / "opencode" / "vscode-highlight.port"
PORT_FILE_PREFIX = PORT_FILE.name + "."
# diff-preview TS 插件（含 CLI 入口）
DIFF_PREVIEW_TS = HOME / ".config" / "opencode" / "plugins" / "diff-preview" / "index.ts"

HIGHLIGHT_PROBE_TIMEOUT = 1.0
HIGHLIGHT_POST_TIMEOUT = 8.0
DIFF_PREVIEW_TIMEOUT = 30.0

DEBUG_LOG_PATH = pathlib.Path(
    os.environ.get("VSCODE_TOOLS_MCP_LOG", str(HOME / ".local" / "state" / "vscode-tools-mcp" / "server.log"))
).expanduser()


def debug_log(message: str) -> None:
    try:
        DEBUG_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with DEBUG_LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {message}\n")
    except Exception:
        pass


# ── MCP result helpers ──────────────────────────────────────────────────
def success_result(summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": summary}],
        "structuredContent": {"ok": True, **payload},
        "isError": False,
    }


def error_result(message: str, code: str = "bad_request") -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": f"ERROR: {message}"}],
        "structuredContent": {"ok": False, "error": {"code": code, "message": message}},
        "isError": True,
    }


# ── vscode_highlight 实现 ───────────────────────────────────────────────
def _read_port_file(path: pathlib.Path) -> int | None:
    try:
        port = int(path.read_text(encoding="utf-8").strip())
        return port if 0 < port < 65536 else None
    except Exception:
        return None


def _candidate_ports() -> list[int]:
    ports: list[int] = []
    seen: set[int] = set()

    def add(p: int | None) -> None:
        if p and p not in seen:
            seen.add(p)
            ports.append(p)

    add(_read_port_file(PORT_FILE))
    try:
        parent = PORT_FILE.parent
        entries = sorted(
            (e for e in os.listdir(parent)
             if e.startswith(PORT_FILE_PREFIX) and ".tmp-" not in e),
            reverse=True,
        )
        for name in entries:
            add(_read_port_file(parent / name))
    except Exception:
        pass
    return ports


def _probe_extension(port: int) -> bool:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/health")
        with urllib.request.urlopen(req, timeout=HIGHLIGHT_PROBE_TIMEOUT) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("ok") is True and data.get("service") == "opencode-code-highlight"
    except Exception:
        return False


def _post_highlight(port: int, files: list[dict[str, Any]]) -> dict[str, Any]:
    body = json.dumps({"files": files}).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/highlight",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=HIGHLIGHT_POST_TIMEOUT) as resp:
        if resp.status != 200:
            raise RuntimeError(f"extension returned HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


def _fallback_goto(files: list[dict[str, Any]]) -> dict[str, Any]:
    errors: list[str] = []
    for f in files:
        target = f"{f['path']}:{f.get('startLine', 1)}"
        try:
            r = subprocess.run(
                ["code", "--goto", target, "--reuse-window"],
                capture_output=True, text=True, timeout=HIGHLIGHT_POST_TIMEOUT,
            )
            if r.returncode != 0:
                errors.append(f"{f['path']}: code --goto rc={r.returncode} {r.stderr.strip()}")
        except Exception as exc:
            errors.append(f"{f['path']}: {exc}")
    if errors:
        return error_result(
            "VS Code highlight extension unavailable and `code --goto` fallback failed:\n"
            + "\n".join(errors),
            code="highlight_unavailable",
        )
    return success_result(
        "VS Code highlight extension unavailable; fell back to `code --goto` for cursor positioning only.",
        {"fallback": "goto", "count": len(files)},
    )


def handle_vscode_highlight(arguments: dict[str, Any]) -> dict[str, Any]:
    files = arguments.get("files")
    if not isinstance(files, list) or not files:
        return error_result("files must be a non-empty array")
    norm: list[dict[str, Any]] = []
    for i, f in enumerate(files):
        if not isinstance(f, dict):
            return error_result(f"files[{i}] must be an object")
        p = f.get("path")
        if not isinstance(p, str) or not os.path.isabs(p):
            return error_result(f"files[{i}].path must be an absolute path (got {p!r})")
        start = f.get("startLine")
        if not isinstance(start, int) or start < 1:
            return error_result(f"files[{i}].startLine must be a 1-based integer")
        item: dict[str, Any] = {"path": p, "startLine": start}
        end = f.get("endLine")
        if end is not None:
            if not isinstance(end, int) or end < start:
                return error_result(f"files[{i}].endLine must be >= startLine")
            item["endLine"] = end
        comment = f.get("comment")
        if isinstance(comment, str) and comment.strip():
            item["comment"] = comment
        norm.append(item)

    debug_log(f"vscode_highlight files={len(norm)}")
    ports = _candidate_ports()
    live = [p for p in ports if _probe_extension(p)]
    if not live:
        debug_log("no live extension port -> fallback goto")
        return _fallback_goto(norm)

    last_err: Exception | None = None
    for port in live:
        try:
            result = _post_highlight(port, norm)
            results = result.get("results", []) or []
            done = [r for r in results if r.get("ok")]
            annotated = [r for r in done if r.get("annotated")]
            failed = [r for r in results if not r.get("ok")]
            summary = (
                f"Highlighted {len(done)} block(s) in VS Code"
                + (f" and added {len(annotated)} annotation(s)" if annotated else "")
                + "." if done else "No blocks were highlighted in VS Code."
            )
            if failed:
                summary += "\nFailed:\n" + "\n".join(f"  - {r.get('path')}: {r.get('error')}" for r in failed)
            debug_log(f"vscode_highlight done={len(done)} annotated={len(annotated)} failed={len(failed)}")
            return success_result(summary, {"highlighted": len(done), "annotated": len(annotated), "failed": len(failed)})
        except Exception as exc:
            last_err = exc
            debug_log(f"post port={port} failed: {exc}")
    debug_log(f"all ports failed -> fallback goto (last_err={last_err})")
    r = _fallback_goto(norm)
    if r.get("isError"):
        return r
    r["content"][0]["text"] = f"Extension POST failed ({last_err}); " + r["content"][0]["text"]
    return r


# ── diff_preview 实现（复用 TS CLI） ────────────────────────────────────
def handle_diff_preview(arguments: dict[str, Any]) -> dict[str, Any]:
    path = arguments.get("path")
    old_text = arguments.get("old_text")
    new_text = arguments.get("new_text")
    tag = arguments.get("tag")
    no_open = arguments.get("no_open")

    if not isinstance(path, str) or not path or not os.path.isabs(path):
        return error_result(f"path must be a non-empty absolute path (got {path!r})")
    if not isinstance(old_text, str) or old_text == "":
        return error_result("old_text must be a non-empty string")
    if not isinstance(new_text, str):
        return error_result("new_text must be a string")
    if not DIFF_PREVIEW_TS.exists():
        return error_result(f"diff-preview plugin not found at {DIFF_PREVIEW_TS}", code="missing_plugin")

    # old/new 可能含换行与特殊字符，走临时文件 + --old-file/--new-file，避免 shell/argv 问题
    tmp_old = tmp_new = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".old", delete=False, encoding="utf-8") as fo:
            fo.write(old_text)
            tmp_old = fo.name
        with tempfile.NamedTemporaryFile("w", suffix=".new", delete=False, encoding="utf-8") as fn:
            fn.write(new_text)
            tmp_new = fn.name

        argv = [
            "node", "--experimental-strip-types", str(DIFF_PREVIEW_TS),
            "--path", path,
            "--old-file", tmp_old,
            "--new-file", tmp_new,
        ]
        if isinstance(tag, str) and tag.strip():
            argv += ["--tag", tag]
        if no_open:
            argv += ["--no-open"]

        debug_log(f"diff_preview path={path} tag={tag!r} no_open={bool(no_open)}")
        r = subprocess.run(argv, capture_output=True, text=True, timeout=DIFF_PREVIEW_TIMEOUT)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        debug_log(f"diff_preview rc={r.returncode} out_len={len(out)} err_len={len(err)}")
        if r.returncode == 0:
            return success_result(out or "diff preview opened in VS Code.", {"returncode": 0})
        return error_result((out + ("\n" + err if err else "")) or f"diff_preview failed rc={r.returncode}",
                            code="diff_preview_failed")
    except subprocess.TimeoutExpired:
        return error_result(f"diff_preview timed out after {DIFF_PREVIEW_TIMEOUT}s", code="timeout")
    except Exception as exc:
        return error_result(f"diff_preview error: {exc}", code="exception")
    finally:
        for p in (tmp_old, tmp_new):
            if p:
                try:
                    os.unlink(p)
                except Exception:
                    pass


# ── tool 定义 ───────────────────────────────────────────────────────────
def tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": "vscode_highlight",
            "description": (
                "Open the given source files in VS Code and highlight the specified 1-based inclusive line ranges, "
                "optionally attaching a short annotation per block. Call this when summarizing/explaining/referencing "
                "code: highlight every key fragment of the explained chain (entry -> intermediate -> exit) in a single "
                "call. Falls back to `code --goto` cursor positioning if the VS Code highlight extension is not running."
            ),
            "inputSchema": {
                "type": "object",
                "required": ["files"],
                "properties": {
                    "files": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "required": ["path", "startLine"],
                            "properties": {
                                "path": {"type": "string", "description": "absolute path of the source file"},
                                "startLine": {"type": "integer", "minimum": 1, "description": "1-based first line to highlight"},
                                "endLine": {"type": "integer", "minimum": 1, "description": "1-based last line (defaults to startLine)"},
                                "comment": {"type": "string", "description": "one annotation for this continuous block"},
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "diff_preview",
            "description": (
                "Open a VS Code side-by-side diff between a file and an edited variant, WITHOUT modifying the real file. "
                "Use to preview a refactor/rewrite before applying. 'old_text' must match the file byte-for-byte "
                "(whitespace-sensitive; LF/CRLF auto-normalized); if it occurs multiple times the tool fails rather than guessing."
            ),
            "inputSchema": {
                "type": "object",
                "required": ["path", "old_text", "new_text"],
                "properties": {
                    "path": {"type": "string", "description": "Absolute path of the file to preview changes in"},
                    "old_text": {"type": "string", "description": "Exact existing text block to be replaced (byte-for-byte)"},
                    "new_text": {"type": "string", "description": "Replacement text block"},
                    "tag": {"type": "string", "description": "Optional short label included in the temp file name"},
                    "no_open": {"type": "boolean", "description": "If true, only create the temp variant and return its path"},
                },
                "additionalProperties": False,
            },
        },
    ]


TOOL_HANDLERS = {
    "vscode_highlight": handle_vscode_highlight,
    "diff_preview": handle_diff_preview,
}


# ── JSON-RPC over stdio ─────────────────────────────────────────────────
def read_message() -> dict[str, Any] | None:
    first_line = sys.stdin.buffer.readline()
    if not first_line:
        return None
    stripped = first_line.strip()
    # legacy content-length framing
    if stripped.lower().startswith(b"content-length:"):
        headers = {}
        line = first_line
        while line and line.strip():
            if b":" in line:
                k, _, v = line.decode("utf-8").partition(":")
                headers[k.strip().lower()] = v.strip()
            line = sys.stdin.buffer.readline()
        length = int(headers.get("content-length", "0"))
        if length <= 0:
            return None
        body = sys.stdin.buffer.read(length)
        if not body:
            return None
        return json.loads(body.decode("utf-8"))
    if not stripped:
        return read_message()
    return json.loads(stripped.decode("utf-8"))


def write_message(message: dict[str, Any]) -> None:
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    sys.stdout.buffer.write(body + b"\n")
    sys.stdout.buffer.flush()


def send_response(msg_id: Any, result: dict[str, Any] | None = None, error: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result if result is not None else {}
    write_message(payload)


def send_error(msg_id: Any, code: int, message: str) -> None:
    send_response(msg_id, error={"code": code, "message": message})


def main() -> int:
    debug_log("server start")
    while True:
        try:
            message = read_message()
            if message is None:
                debug_log("server exit clean")
                return 0
            method = message.get("method")
            msg_id = message.get("id")
            if method == "initialize":
                send_response(msg_id, {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                })
                continue
            if method == "notifications/initialized":
                continue
            if method == "ping":
                send_response(msg_id, {})
                continue
            if method == "tools/list":
                send_response(msg_id, {"tools": tool_definitions()})
                continue
            if method == "tools/call":
                params = message.get("params", {})
                name = params.get("name")
                arguments = params.get("arguments", {}) or {}
                handler = TOOL_HANDLERS.get(name)
                if handler is None:
                    send_error(msg_id, -32602, f"unknown tool: {name}")
                    continue
                send_response(msg_id, handler(arguments))
                continue
            if msg_id is None:
                continue
            send_error(msg_id, -32601, f"method not found: {method}")
        except Exception as exc:
            debug_log(f"fatal_exception type={type(exc).__name__} message={exc}")
            raise


if __name__ == "__main__":
    raise SystemExit(main())

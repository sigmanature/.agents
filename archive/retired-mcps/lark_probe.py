#!/usr/bin/env python3
"""Probe the Feishu/Lark MCP server end to end (stdio).

Usage:
  python3 /home/nzzhao/.agents/mcps/lark_probe.py            # list tools + one read call
  python3 /home/nzzhao/.agents/mcps/lark_probe.py --tools    # list tools only
  python3 /home/nzzhao/.agents/mcps/lark_probe.py --token-mode user_access_token

Exits non-zero when the server cannot start or the API call is rejected.
Never prints the app secret or access tokens.
"""
import argparse
import json
import select
import subprocess
import sys

ENTRY = "/home/nzzhao/.agents/mcps/lark_mcp_entry.sh"
READ_TOOL = "im_v1_chat_list"
READ_ARGS = {"page_size": 5}


def rpc(proc, payload, timeout=30):
    proc.stdin.write(json.dumps(payload) + "\n")
    proc.stdin.flush()
    ready, _, _ = select.select([proc.stdout], [], [], timeout)
    if not ready:
        return None
    line = proc.stdout.readline()
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {"raw": line}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", action="store_true", help="only list tools")
    ap.add_argument("--token-mode", default=None, help="auto | tenant_access_token | user_access_token")
    args = ap.parse_args()

    cmd = ["bash", ENTRY]
    if args.token_mode:
        cmd += ["--token-mode", args.token_mode]

    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        init = rpc(proc, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "lark-probe", "version": "1"}},
        }, timeout=45)
        if not init or "result" not in init:
            err = proc.stderr.read(2000)
            print("INIT FAILED:", json.dumps(init, ensure_ascii=False)[:400])
            print("STDERR:", err.strip()[:800])
            return 2
        print("server:", init["result"].get("serverInfo", {}).get("name"),
              init["result"].get("serverInfo", {}).get("version"))

        rpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            timeout=5)
        listing = rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                      timeout=45)
        tools = sorted(t["name"] for t in listing.get("result", {}).get("tools", []))
        print(f"tools: {len(tools)}")
        for name in tools:
            print("  -", name)

        if args.tools:
            return 0

        if READ_TOOL not in tools:
            print(f"skip call: {READ_TOOL} not enabled")
            return 0

        result = rpc(proc, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": READ_TOOL, "arguments": READ_ARGS},
        }, timeout=60)
        if not result:
            print("CALL FAILED: no response")
            return 3
        if "error" in result:
            print("CALL ERROR:", json.dumps(result["error"], ensure_ascii=False)[:1000])
            return 3

        content = result.get("result", {}).get("content", [])
        text = next((c.get("text") for c in content if c.get("type") == "text"), "")
        try:
            body = json.loads(text)
        except Exception:
            print("CALL RAW:", text[:500])
            return 0
        if not isinstance(body, dict):
            print("CALL REJECTED:", str(body)[:800])
            return 3
        if body.get("code", 0) != 0:
            print("CALL REJECTED:", json.dumps(
                {k: body.get(k) for k in ("code", "msg", "error")}, ensure_ascii=False)[:800])
            return 3
        items = (body.get("data") or {}).get("items") or []
        print(f"call {READ_TOOL}: ok, chats={len(items)}")
        for it in items[:5]:
            print("  chat:", it.get("name"), it.get("chat_id"))
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())

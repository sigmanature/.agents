"""CLI compatibility layer for the v2 Log Registry implementation."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from registry_classify import CATEGORIES, CAT_LABELS, classify, extract_experiment_path, guess_category
from registry_dashboard import render_dashboard
from registry_scanner import (
    load_source_dirs,
    relative_source,
    resolve_source,
    save_source_dirs,
    scan_workspace,
)
from registry_server import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    daemon_alive,
    read_port,
    service_status,
    start_daemon,
    stop_daemon,
    serve_foreground,
)
from registry_store import FILE_TYPES, RegistryStore, guess_type, now_iso, normalize_tags


def detect_workspace() -> Path:
    here = Path.cwd().resolve()
    markers = ("event_layer", ".worklog", ".vars.sh", "scripts", "AGENTS.md")
    for root in (here, here.parent):
        if any((root / marker).exists() for marker in markers):
            return root
    return here


def dashboard_path(workspace: Path) -> Path:
    return workspace / "event_layer" / "log_registry.html"


def dashboard_url(workspace: Path, port: int) -> str:
    """Browser URL for a live daemon: the bound host from state, not localhost."""
    host = ""
    try:
        state = json.loads((workspace / "event_layer" / "log_registry.state.json").read_text(encoding="utf-8"))
        host = str(state.get("host") or "")
    except (OSError, ValueError):
        pass
    if host in ("", "0.0.0.0", "::"):
        host = "127.0.0.1"
    return f"http://{host}:{port}/"


def purpose_progress_path(workspace: Path) -> Path:
    return workspace / "event_layer" / "purposes.progress"


def human_size(value: int) -> str:
    size = max(0, int(value or 0))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def cmd_add(store: RegistryStore, args: argparse.Namespace) -> None:
    supplied = Path(args.path).expanduser()
    resolved = supplied.resolve()
    if not resolved.exists() or not resolved.is_file():
        raise SystemExit(f"[!] file not found or unsupported directory: {resolved}")
    item = classify(resolved, store.workspace, category=args.category or None, file_type=args.file_type or None)
    if not item:
        supported = ", ".join(FILE_TYPES)
        raise SystemExit(f"[!] unsupported file extension; allowed types: {supported}")
    item.update({
        "purpose": args.purpose,
        "tags": normalize_tags(args.tags),
    })
    entry, changed = store.upsert(item)
    label = "[+]" if changed else "[=]"
    print(f"{label} {entry['id']}  ({entry['file_type']})  {entry['path']}")


def cmd_html(store: RegistryStore, args: argparse.Namespace) -> None:
    static = bool(getattr(args, "static", False))
    serve_mode = bool(getattr(args, "serve", False)) and not static
    output = dashboard_path(store.workspace)
    output.write_text(render_dashboard(store.workspace, serve_mode=serve_mode, entries=store.all_entries()), encoding="utf-8")
    print(f"[html] wrote {output}  ({len(store.all_entries())} entries, {'serve' if serve_mode else 'static'} mode)")


def cmd_open(store: RegistryStore, _args: argparse.Namespace) -> None:
    port = read_port(store.workspace)
    if port and daemon_alive(store.workspace):
        target = dashboard_url(store.workspace, port)
    else:
        if not dashboard_path(store.workspace).exists():
            cmd_html(store, argparse.Namespace(static=True, serve=False))
        target = str(dashboard_path(store.workspace))
    subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"[open] {target}")


def cmd_list(store: RegistryStore, args: argparse.Namespace) -> None:
    response = store.query(
        category=args.category or "all",
        file_type=args.file_type or "all",
        since=args.since or "",
        until=args.until or "",
        page_size=500,
    )
    rows = response["rows"]
    if args.tag:
        rows = [entry for entry in rows if args.tag in entry.get("tags", [])]
    for entry in rows:
        created = (entry.get("created_at") or "?")[:10]
        print(f"  [{entry['category']:12s}] [{entry['file_type']:8s}] {entry['id']}  {created}  {entry['path']}")
        if entry.get("purpose"):
            print(f"                         {entry['purpose']}")
    print(f"\n  total: {len(rows)} entries")


def cmd_rm(store: RegistryStore, args: argparse.Namespace) -> None:
    if store.remove(args.id):
        print(f"[-] removed {args.id}")
    else:
        print(f"[!] id not found: {args.id}")


def cmd_refresh(store: RegistryStore, _args: argparse.Namespace) -> None:
    result = scan_workspace(store)
    print(f"[refresh] changed {result.changed} entries; revision={store.revision()}")


def cmd_source_dirs(store: RegistryStore, args: argparse.Namespace) -> None:
    workspace = store.workspace
    dirs = load_source_dirs(workspace)
    if args.list:
        if not dirs:
            print("  (no source directories configured)")
            return
        for raw in dirs:
            exists = resolve_source(workspace, raw).is_dir()
            print(f"  {'✓' if exists else '✗'}  {raw}")
        return
    if args.add:
        raw = relative_source(workspace, args.add)
        if raw not in dirs:
            dirs.append(raw)
            save_source_dirs(workspace, dirs)
            print(f"[+] source dir: {raw}")
        else:
            print(f"[=] already exists: {raw}")
        return
    if args.rm:
        raw = relative_source(workspace, args.rm)
        if raw in dirs:
            dirs.remove(raw)
            save_source_dirs(workspace, dirs)
            print(f"[-] source dir: {raw}")
        else:
            print(f"[!] not found: {raw}")


def _read_lines(path: Path, count: int, tail: bool) -> list[str]:
    if not tail:
        with path.open(errors="replace") as handle:
            return [handle.readline() for _ in range(count)]
    from collections import deque
    with path.open(errors="replace") as handle:
        return list(deque(handle, maxlen=count))


def cmd_head_tail(store: RegistryStore, args: argparse.Namespace, *, tail: bool) -> None:
    entry = store.get(args.id)
    if not entry:
        print(f"[!] id not found: {args.id}")
        return
    path = store.resolve_path(entry)
    if not path.is_file():
        print(f"[!] file not found: {path}")
        return
    count = int(args.n or 20)
    print(f"=== {'tail' if tail else 'head'} -n {count}  {entry['path']} === ({human_size(entry.get('size_bytes', 0))})\n")
    sys.stdout.write("".join(_read_lines(path, count, tail)))


def cmd_search(store: RegistryStore, args: argparse.Namespace) -> None:
    files = []
    for entry in store.all_entries():
        path = store.resolve_path(entry)
        if path.is_file():
            files.append(str(path))
    if not files:
        print("[!] no registered files found on disk")
        return
    rg = shutil.which("rg") or shutil.which("ripgrep")
    if rg:
        command = [rg, "--color=always", "--line-number"]
        if args.max_count:
            command += ["-m", str(args.max_count)]
        command += ["--", args.pattern, *files]
    else:
        command = ["grep", "-rnH", "--color=always", args.pattern, *files]
    subprocess.run(command, check=False)


def cmd_serve(store: RegistryStore, args: argparse.Namespace) -> None:
    if args.stop:
        result = stop_daemon(store.workspace)
        print("[log_view] " + json.dumps(result, ensure_ascii=False))
        return
    if args.status:
        print("[log_view] " + json.dumps(service_status(store.workspace), ensure_ascii=False))
        return
    watch = not args.no_watch
    if args.foreground:
        print(f"[log_view] foreground http://{args.host}:{args.port}/ watch={watch}")
        serve_foreground(store.workspace, args.host, args.port, watch=watch, watch_interval=args.watch_interval)
        return
    result = start_daemon(store.workspace, args.host, args.port, watch=watch, watch_interval=args.watch_interval)
    print("[log_view] " + json.dumps(result, ensure_ascii=False))
    if not (result.get("started") or result.get("reason") == "already_running"):
        return
    port = int(result.get("port") or read_port(store.workspace))
    url = dashboard_url(store.workspace, port)
    print(f"[log_view] dashboard: {url}")
    if not args.no_open:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("[log_view] browser opened")


def _load_purpose_key() -> str:
    for candidate in (Path.home() / ".opencode" / "key.txt", Path.home() / ".opencode" / "pass.txt"):
        try:
            value = candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if len(value) > 30:
            return value
    return ""


def cmd_purposes(store: RegistryStore, args: argparse.Namespace) -> None:
    progress = purpose_progress_path(store.workspace)
    if args.status:
        if progress.exists():
            print(progress.read_text(encoding="utf-8"))
        else:
            print("[purposes] no job")
        return
    pending = [entry for entry in store.all_entries() if "auto" in entry.get("tags", []) and not entry.get("purpose")]
    if args.max_entries:
        pending = pending[:args.max_entries]
    if not pending:
        print("[purposes] nothing to do")
        return
    key = _load_purpose_key()
    if not key:
        print("[purposes] no OpenCode API key found")
        return
    try:
        import openai  # type: ignore
    except ImportError:
        print("[purposes] Python package openai is unavailable")
        return
    client = openai.OpenAI(base_url="http://internal-gateway.invalid/v1", api_key=key)
    progress.write_text(json.dumps({"status": "running", "total": len(pending), "done": 0, "started_at": now_iso()}), encoding="utf-8")
    done = 0
    try:
        for start in range(0, len(pending), args.batch_size):
            batch = pending[start:start + args.batch_size]
            prompt = "为下列实验文件生成不超过20个中文字符的用途说明。只输出 JSON 对象，键为 path，值为说明。\n" + "\n".join(f"- {entry['path']}" for entry in batch)
            reply = client.chat.completions.create(model="deepseek/deepseek-v4-flash", messages=[{"role": "user", "content": prompt}], temperature=0.2, max_tokens=max(256, len(batch) * 60))
            text = (reply.choices[0].message.content or "").strip().strip("`").replace("json\n", "", 1)
            labels = json.loads(text)
            for entry in batch:
                purpose = str(labels.get(entry["path"], ""))[:100]
                tags = normalize_tags([*entry.get("tags", []), "purposed"])
                store.update_entry(entry["id"], purpose=purpose, tags=tags)
            done += len(batch)
            progress.write_text(json.dumps({"status": "running", "total": len(pending), "done": done, "started_at": now_iso()}), encoding="utf-8")
        progress.write_text(json.dumps({"status": "done", "total": len(pending), "done": done, "finished_at": now_iso()}), encoding="utf-8")
        print(f"[purposes] done {done}/{len(pending)}")
    except Exception as exc:
        progress.write_text(json.dumps({"status": "error", "error": str(exc), "done": done, "finished_at": now_iso()}), encoding="utf-8")
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Log View — independent experiment-file dashboard")
    parser.add_argument("--workspace", "-w", default=None, help="workspace root path")
    parser.add_argument("--stop", action="store_true", help="stop the dashboard daemon")
    parser.add_argument("--status", action="store_true", help="show daemon status")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser after start")
    parser.add_argument("--no-watch", action="store_true", help="serve without independent automatic discovery")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"bind interface (default: this machine's LAN IP {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--foreground", action="store_true", help="do not fork; useful for tests")
    parser.add_argument("--watch-interval", type=float, default=1.0)
    sub = parser.add_subparsers(dest="cmd")

    add = sub.add_parser("add", help="register one supported file")
    add.add_argument("path")
    add.add_argument("--category", default="", choices=CATEGORIES)
    add.add_argument("--file-type", default="", choices=FILE_TYPES)
    add.add_argument("--purpose", required=True)
    add.add_argument("--tags", default="")

    html = sub.add_parser("html", help="write an offline static dashboard snapshot")
    html.add_argument("--static", action="store_true", help="force file:// links")
    html.add_argument("--serve", action="store_true", help="write a server-mode shell")
    sub.add_parser("open", help="open dashboard in browser")

    listing = sub.add_parser("list", help="list registered entries")
    listing.add_argument("--category")
    listing.add_argument("--tag")
    listing.add_argument("--file-type", choices=FILE_TYPES)
    listing.add_argument("--since")
    listing.add_argument("--until")

    rm = sub.add_parser("rm", help="remove a registry entry")
    rm.add_argument("id")
    search = sub.add_parser("search", help="search registered file contents")
    search.add_argument("pattern")
    search.add_argument("--max-count", type=int, default=0)
    for name in ("head", "tail"):
        parser_part = sub.add_parser(name, help=f"show {name} lines")
        parser_part.add_argument("id")
        parser_part.add_argument("-n", type=int, default=20)
    sub.add_parser("refresh", help="refresh files from configured sources")

    source = sub.add_parser("source-dirs", help="manage explicit scan roots")
    source.add_argument("--list", action="store_true")
    source.add_argument("--add")
    source.add_argument("--rm")

    purposes = sub.add_parser("purposes", help="generate short purposes for auto-discovered files")
    purposes.add_argument("--status", action="store_true")
    purposes.add_argument("--batch-size", type=int, default=30)
    purposes.add_argument("--max-entries", type=int, default=0)
    return parser


def main(argv: Optional[list[str]] = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    # `log_view <dir>` sugar: a leading positional that names an existing
    # directory is treated as --workspace. Subcommand tokens are untouched.
    if argv and not argv[0].startswith("-") and Path(argv[0]).expanduser().is_dir():
        argv = ["--workspace", argv[0]] + argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv)
    workspace = Path(args.workspace).expanduser().resolve() if args.workspace else detect_workspace()
    # Lifecycle probes must not open/migrate SQLite before stopping an older
    # daemon. They operate solely on exact PID/state runtime files.
    if args.stop:
        print("[log_view] " + json.dumps(stop_daemon(workspace), ensure_ascii=False))
        return
    if args.status:
        print("[log_view] " + json.dumps(service_status(workspace), ensure_ascii=False))
        return
    store = RegistryStore(workspace)
    if not args.cmd:
        # Shortest form: `log_view` / `log_view .` — start (or reuse) the live
        # dashboard daemon and open the browser.
        cmd_serve(store, args)
        return
    dispatch = {
        "add": cmd_add, "html": cmd_html, "open": cmd_open,
        "list": cmd_list, "rm": cmd_rm, "refresh": cmd_refresh,
        "source-dirs": cmd_source_dirs, "search": cmd_search,
        "purposes": cmd_purposes,
    }
    if args.cmd == "head":
        cmd_head_tail(store, args, tail=False)
    elif args.cmd == "tail":
        cmd_head_tail(store, args, tail=True)
    else:
        dispatch[args.cmd](store, args)


if __name__ == "__main__":
    main()

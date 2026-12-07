#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
install_hooks.py —— 安装 hook/plugin 目录到 ~/.agents/hooks/，并在各厂商目录创建 symlink。

对标 install_skills.py / install_mcps.py 的统一管理策略：
  本体统一存放在 ~/.agents/hooks/<hook_name>/
  通过 symlink 分发到各厂商的 plugins/ 目录下

用法：
  python3 install_hooks.py /path/to/hook_dir                          # 安装单个 hook
  python3 install_hooks.py /path/to/hook_dir --scope user --all-vendors
  python3 install_hooks.py /path/to/hook_dir --vendor opencode --vendor claude
  python3 install_hooks.py /path/to/hook_dir --vendor kiro            # 注册到 kiro
  python3 install_hooks.py /path/to/hook_dir --scope project
  python3 install_hooks.py /path/to/hook_dir --uninstall
  python3 install_hooks.py --relink --all-vendors                     # 重建所有已有 hook 的 symlink
  python3 install_hooks.py --relink --vendor kiro                     # 重建 kiro 注册表
  python3 install_hooks.py --relink --vendor kiro --kiro-agent ~/.kiro/agents/foo.json

kiro 说明：
  opencode/claude/codex/roo 是 symlink 到 plugins/ 的 JS 插件模型；kiro 没有
  plugins/ 目录，而是在 agent JSON 的 "hooks" 字段登记「事件 -> 命令」。因此
  kiro 厂商会把 hook 的 kiro.adapter.json 合并进 ~/.agents/kiro_bridge/registry.json，
  并在 agent JSON 里登记统一的 bridge 命令。bridge.mjs 负责把 opencode 的
  index.ts（桥接条目）或原生命令（原生条目）适配到 kiro 的 stdin/stdout 协议。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import sys
from pathlib import Path


# ── 厂商 hooks/plugins 目录映射 ────────────────────────────────────────────
#
# 用户级：各厂商的 plugins 目录（hook 以 symlink 方式挂载在此）
# opencode 的路径特殊：~/.config/opencode/plugins/，不是 ~/.opencode/plugins/

def user_plugin_dir(vendor: str) -> Path:
    """返回某厂商的用户级 plugins 目录。"""
    home = Path.home()
    if vendor == "opencode":
        return home / ".config" / "opencode" / "plugins"
    return home / f".{vendor}" / "plugins"


# 需要对路径做特殊处理的厂商（key=vendor, value=相对于 .<vendor> 的子路径）
VENDOR_PLUGIN_SUBDIR: dict[str, str] = {
    "opencode": ".config/opencode/plugins",
}

ALL_VENDORS = ("opencode", "claude", "codex", "roo", "kiro")

# ── kiro 桥接 ──────────────────────────────────────────────────────────────
#
# kiro 的 hook 与 opencode 完全不同：它没有 plugins/ 目录，而是在 agent JSON
# 的 "hooks" 字段里登记「事件 -> 命令数组」。命令是独立子进程，stdin 收事件
# JSON，stdout/stderr 按事件返回结果。因此 kiro 不走 symlink，而是：
#   1. 把 hook 的 kiro.adapter.json 合并进 ~/.agents/kiro_bridge/registry.json
#   2. 在 agent JSON 的对应事件下登记一条统一的 bridge 命令
# bridge.mjs 负责加载 index.ts（桥接条目）或直接跑命令（原生条目）。

KIRO_BRIDGE_DIR = Path.home() / ".agents" / "kiro_bridge"
KIRO_BRIDGE = KIRO_BRIDGE_DIR / "bridge.mjs"
KIRO_REGISTRY = KIRO_BRIDGE_DIR / "registry.json"
KIRO_BRIDGE_NODE_MODULES = KIRO_BRIDGE_DIR / "node_modules"
KIRO_HOOKS_NODE_MODULES = Path.home() / ".agents" / "hooks" / "node_modules"
KIRO_DEFAULT_AGENT = Path.home() / ".kiro" / "agents" / "full-access.json"
KIRO_TIMEOUT_MS = 30000
KIRO_BRIDGE_MARKER = "kiro_bridge/bridge.mjs"

# kiro CLI agent JSON 实际只接受这些 hook 事件键（其余如 fileEdited 会在
# validate 时报 "untagged enum Repr"）。unsupported 事件在注册时会被跳过。
KIRO_SUPPORTED_EVENTS = {"stop", "userPromptSubmit", "agentSpawn", "postToolUse", "preToolUse"}

# 不在 ~/.agents/hooks/ 下、但需要登记到 kiro 的 opencode 插件目录
KIRO_EXTERNAL_HOOK_DIRS = [
    Path.home() / ".config" / "opencode" / "plugins" / "pycache-clean",
    Path.home() / ".config" / "opencode" / "plugins" / "feishu-notify",
]

# project 递归扫描时跳过的目录
PRUNE_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__",
    "dist", "build", ".idea", ".vscode", ".DS_Store",
}

# project scope 下需要扫描的 vendor 目录名
PROJECT_VENDOR_DIR_NAMES: dict[str, str] = {
    "opencode": ".opencode",
    "claude": ".claude",
    "codex": ".codex",
    "roo": ".roo",
}


# ── 工具函数 ───────────────────────────────────────────────────────────────

def ask_choice(prompt: str, choices: dict[str, str]) -> str:
    keys = "/".join(choices)
    while True:
        ans = input(f"{prompt} ({keys}): ").strip().lower()
        if ans in choices:
            return ans
        valid = ", ".join(f"{k}={v}" for k, v in choices.items())
        print(f"请输入有效选项：{valid}")


def safe_rmtree(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def has_hook_marker(hook_dir: Path) -> bool:
    """校验 hook 目录：必须有 index.ts。"""
    return (hook_dir / "index.ts").is_file()


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


# ── kiro 桥接：注册表 / agent JSON ─────────────────────────────────────────

def kiro_bridge_command(event: str) -> str:
    """返回某 kiro 事件对应的统一 bridge 命令。"""
    return f"node --no-warnings --experimental-transform-types {KIRO_BRIDGE} {event}"


def ensure_kiro_bridge(dry_run: bool) -> None:
    """确保 bridge.mjs、registry.json、node_modules 就绪。"""
    if dry_run:
        return
    KIRO_BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    if not KIRO_BRIDGE.exists():
        print(f"[WARN] 未找到 bridge 脚本：{KIRO_BRIDGE}，kiro hook 将无法运行")
    if not KIRO_REGISTRY.exists():
        KIRO_REGISTRY.write_text(
            json.dumps({"version": 1, "events": {}}, indent=2) + "\n", encoding="utf-8"
        )
    if not KIRO_BRIDGE_NODE_MODULES.exists() and KIRO_HOOKS_NODE_MODULES.is_dir():
        try:
            os.symlink(KIRO_HOOKS_NODE_MODULES, KIRO_BRIDGE_NODE_MODULES)
        except OSError as exc:
            print(f"[WARN] 无法创建 node_modules 软链：{exc}", file=sys.stderr)


def load_kiro_registry() -> dict:
    try:
        data = json.loads(KIRO_REGISTRY.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("events"), dict):
            return data
    except Exception:
        pass
    return {"version": 1, "events": {}}


def save_kiro_registry(registry: dict) -> None:
    KIRO_BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    registry["events"] = {
        event: entries for event, entries in registry.get("events", {}).items() if entries
    }
    KIRO_REGISTRY.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_kiro_adapter(hook_dir: Path) -> dict | None:
    adapter_path = hook_dir / "kiro.adapter.json"
    if not adapter_path.is_file():
        return None
    try:
        data = json.loads(adapter_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception as exc:
        print(f"[WARN] 读取 {adapter_path} 失败：{exc}", file=sys.stderr)
        return None


def kiro_entries_from_adapter(name: str, hook_dir: Path, adapter: dict) -> dict:
    """把 kiro.adapter.json 转成 {event: [registry_entry, ...]}。"""
    result: dict[str, list[dict]] = {}

    events = adapter.get("events")
    if isinstance(events, dict):
        export = adapter.get("export")
        for event, spec in events.items():
            if not isinstance(spec, dict):
                continue
            if event not in KIRO_SUPPORTED_EVENTS:
                print(f"  [kiro] 事件 {event} 不被 kiro CLI 支持，跳过", file=sys.stderr)
                continue
            result.setdefault(event, []).append(
                {
                    "name": name,
                    "kind": "bridge",
                    "dir": str(hook_dir.resolve()),
                    "export": export,
                    "handler": spec.get("handler"),
                    "mode": spec.get("mode", "side_effect"),
                }
            )

    native = adapter.get("native")
    if isinstance(native, dict):
        for event, spec in native.items():
            if not isinstance(spec, dict) or not spec.get("command"):
                continue
            if event not in KIRO_SUPPORTED_EVENTS:
                print(f"  [kiro] 事件 {event} 不被 kiro CLI 支持，跳过", file=sys.stderr)
                continue
            entry = {"name": name, "kind": "native", "command": spec["command"]}
            if spec.get("timeout_ms"):
                entry["timeout_ms"] = spec["timeout_ms"]
            result.setdefault(event, []).append(entry)

    return result


def sync_kiro_agent(agent_file: Path, registry: dict, dry_run: bool) -> int:
    """把注册表里的事件同步到 kiro agent JSON 的 hooks 字段。

    保留 agent JSON 里已有的非 bridge 条目（如 save_conversation.py）。
    """
    active_events = set(registry.get("events", {}).keys())

    data: dict = {}
    if agent_file.is_file():
        try:
            data = json.loads(agent_file.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception as exc:
            print(f"[WARN] 读取 agent JSON 失败，跳过 kiro 同步：{exc}", file=sys.stderr)
            return 0
    else:
        data = {"name": agent_file.stem, "hooks": {}}

    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks

    changed = 0
    for event in sorted(active_events):
        entries = hooks.setdefault(event, [])
        if not isinstance(entries, list):
            entries = []
            hooks[event] = entries
        command = kiro_bridge_command(event)
        if not any(isinstance(e, dict) and e.get("command") == command for e in entries):
            entries.append({"command": command, "timeout_ms": KIRO_TIMEOUT_MS})
            changed += 1

    for event in list(hooks.keys()):
        if event in active_events:
            continue
        kept = [
            e for e in hooks[event]
            if not (isinstance(e, dict) and KIRO_BRIDGE_MARKER in str(e.get("command", "")))
        ]
        if kept != hooks[event]:
            changed += 1
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]

    if changed == 0:
        return 0

    if dry_run:
        print(f"[DRY-RUN] 更新 {agent_file}（{changed} 处）")
        return changed

    agent_file.parent.mkdir(parents=True, exist_ok=True)
    agent_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[KIRO] 已同步 {agent_file}（{changed} 处）")
    return changed


def install_kiro_hook(name: str, hook_dir: Path, agent_file: Path, dry_run: bool) -> tuple[int, int]:
    """登记单个 hook 的 kiro 事件。返回 (registered_events, skipped)。"""
    adapter = read_kiro_adapter(hook_dir)
    if adapter is None:
        print(f"  [kiro] {name} 无 kiro.adapter.json，跳过")
        return 0, 1

    entries_by_event = kiro_entries_from_adapter(name, hook_dir, adapter)
    if not entries_by_event:
        print(f"  [kiro] {name} 的 kiro.adapter.json 未声明事件，跳过")
        return 0, 1

    if dry_run:
        for event, entries in entries_by_event.items():
            for entry in entries:
                print(f"  [DRY-RUN][kiro] {event} <- {entry['kind']}:{name}")
        return len(entries_by_event), 0

    ensure_kiro_bridge(dry_run=False)
    registry = load_kiro_registry()

    for event, entries in registry.get("events", {}).items():
        registry["events"][event] = [e for e in entries if e.get("name") != name]

    for event, entries in entries_by_event.items():
        registry["events"].setdefault(event, []).extend(entries)

    save_kiro_registry(registry)
    for event in entries_by_event:
        print(f"  [kiro] 注册事件 {event} <- {name}")
    sync_kiro_agent(agent_file, registry, dry_run=False)
    return len(entries_by_event), 0


def uninstall_kiro_hook(name: str, agent_file: Path, dry_run: bool) -> int:
    """从注册表摘除某 hook，并同步 agent JSON。"""
    if not KIRO_REGISTRY.is_file():
        return 0
    registry = load_kiro_registry()
    removed = 0
    for event, entries in registry.get("events", {}).items():
        kept = [e for e in entries if e.get("name") != name]
        removed += len(entries) - len(kept)
        registry["events"][event] = kept

    if removed == 0:
        return 0

    if dry_run:
        print(f"[DRY-RUN][kiro] 摘除 {name}（{removed} 条）")
        return removed

    save_kiro_registry(registry)
    print(f"[kiro] 已摘除 {name}（{removed} 条）")
    sync_kiro_agent(agent_file, registry, dry_run=False)
    return removed


def rebuild_kiro_registry(agent_file: Path, dry_run: bool) -> int:
    """扫描所有带 kiro.adapter.json 的 hook，重建注册表并同步 agent JSON。"""
    hook_dirs: list[Path] = []
    agent_root = Path.home() / ".agents" / "hooks"
    if agent_root.is_dir():
        hook_dirs.extend(sorted(d for d in agent_root.iterdir() if d.is_dir()))
    hook_dirs.extend(d for d in KIRO_EXTERNAL_HOOK_DIRS if d.is_dir())

    registry: dict = {"version": 1, "events": {}}
    count = 0
    for hook_dir in hook_dirs:
        adapter = read_kiro_adapter(hook_dir)
        if adapter is None:
            continue
        entries_by_event = kiro_entries_from_adapter(hook_dir.name, hook_dir, adapter)
        for event, entries in entries_by_event.items():
            registry["events"].setdefault(event, []).extend(entries)
            count += len(entries)

    if dry_run:
        print(f"[DRY-RUN][kiro] 将重建注册表：{count} 条")
        for event, entries in sorted(registry["events"].items()):
            print(f"  {event}: " + ", ".join(e.get("name", "?") for e in entries))
        return count

    ensure_kiro_bridge(dry_run=False)
    save_kiro_registry(registry)
    print(f"[kiro] 已重建注册表：{count} 条")
    sync_kiro_agent(agent_file, registry, dry_run=False)
    return count


# ── 安装逻辑 ───────────────────────────────────────────────────────────────

def install_one(
    hook_dir: Path,
    *,
    vendors: list[str],
    scope: str,
    force: bool,
    dry_run: bool,
    max_depth: int,
    kiro_agent: Path | None = None,
) -> tuple[int, int]:
    """
    安装单个 hook：
      1. 校验
      2. 移动到 ~/.agents/hooks/<name>（如果不在那里）
      3. 在指定厂商的 plugins/ 目录下创建 symlink
    返回 (linked, skipped)
    """
    hook_dir = hook_dir.expanduser().resolve()

    if not hook_dir.exists():
        raise FileNotFoundError(f"源目录不存在：{hook_dir}")
    if not hook_dir.is_dir():
        raise ValueError(f"源路径不是目录：{hook_dir}")
    if not has_hook_marker(hook_dir):
        raise FileNotFoundError(f"校验失败：{hook_dir} 顶层未找到 index.ts")

    agent_root = Path.home() / ".agents" / "hooks"
    agent_root.mkdir(parents=True, exist_ok=True)

    name = hook_dir.name
    target = agent_root / name

    # 如果 hook 已经在 ~/.agents/hooks/ 下，直接使用
    try:
        if hook_dir.resolve() == target.resolve():
            pass  # 已经在目标位置
        else:
            if target.exists():
                if not force:
                    raise FileExistsError(f"目标已存在：{target}（可用 --force 覆盖）")
                safe_rmtree(target)
            if not dry_run:
                shutil.move(str(hook_dir), str(target))
            print(f"[MOVE] {hook_dir} → {target}")
    except Exception as e:
        raise RuntimeError(f"移动 hook 失败：{e}") from e

    target = target.resolve()
    print(f"[OK] Hook 本体：{target}")

    linked, skipped = 0, 0

    for vendor in vendors:
        # kiro 不走 plugins/ symlink，而是在函数末尾写 registry + agent JSON
        if vendor == "kiro":
            continue
        if scope == "user":
            plugin_dirs = [user_plugin_dir(vendor)]
        else:
            plugin_dirs = find_project_vendor_plugin_dirs(Path.cwd(), vendor, max_depth)

        if not plugin_dirs:
            print(f"  [{vendor}] {scope} scope 未找到 plugins 目录，跳过")
            skipped += 1
            continue

        for plugin_dir in plugin_dirs:
            ensure_dir(plugin_dir)
            link_path = plugin_dir / name

            if dry_run:
                print(f"  [DRY-RUN] ln -s {target} {link_path}")
                linked += 1
                continue

            status = ensure_symlink(link_path, target, force=force)
            print(f"  [{vendor}] {link_path}: {status}")
            if status == "linked":
                linked += 1
            else:
                skipped += 1

    if "kiro" in vendors:
        k = install_kiro_hook(name, target, kiro_agent or KIRO_DEFAULT_AGENT, dry_run)
        linked += k[0]
        skipped += k[1]

    return linked, skipped


def ensure_symlink(link_path: Path, target: Path, force: bool) -> str:
    """创建 symlink，返回状态字符串。"""
    # 已存在且指向正确目标
    if link_path.is_symlink():
        try:
            if link_path.resolve() == target.resolve():
                return "skip (already linked)"
        except Exception:
            pass

    # 存在但不是正确链接
    if link_path.exists() or link_path.is_symlink():
        if not force:
            return "skip (exists; use --force to replace)"
        safe_rmtree(link_path)

    try:
        rel = os.path.relpath(target, start=link_path.parent)
        os.symlink(rel, link_path)
    except Exception:
        os.symlink(str(target), link_path)

    return "linked"


# ── project scope 扫描 ─────────────────────────────────────────────────────

def find_project_vendor_plugin_dirs(
    root: Path,
    vendor: str,
    max_depth: int,
) -> list[Path]:
    """扫描项目树，找到某厂商的 plugins 目录。"""
    root = root.resolve()
    dir_name = PROJECT_VENDOR_DIR_NAMES.get(vendor, f".{vendor}")
    found: set[Path] = set()

    for dirpath, dirnames, _files in os.walk(root):
        current = Path(dirpath)
        try:
            depth = len(current.relative_to(root).parts)
        except ValueError:
            depth = 0
        if depth > max_depth:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in PRUNE_DIRS]
        if dir_name in dirnames:
            vendor_dir = (current / dir_name).resolve()
            plugin_dir = vendor_dir / "plugins"
            found.add(plugin_dir)

    return sorted(found)


# ── 卸载逻辑 ───────────────────────────────────────────────────────────────

def uninstall_one(
    name: str,
    *,
    vendors: list[str],
    scope: str,
    dry_run: bool,
    max_depth: int,
    kiro_agent: Path | None = None,
) -> tuple[int, int]:
    """卸载：删除 ~/.agents/hooks/<name> 及所有 symlink（含 kiro 注册）。"""
    agent_root = Path.home() / ".agents" / "hooks"
    hook_dir = agent_root / name

    removed, skipped = 0, 0

    if hook_dir.exists():
        if dry_run:
            print(f"[DRY-RUN] rm -rf {hook_dir}")
        else:
            safe_rmtree(hook_dir)
            print(f"[RM] {hook_dir}")
        removed += 1
    else:
        print(f"[WARN] 本体不存在：{hook_dir}")
        skipped += 1

    for vendor in vendors:
        if vendor == "kiro":
            continue
        if scope == "user":
            plugin_dirs = [user_plugin_dir(vendor)]
        else:
            plugin_dirs = find_project_vendor_plugin_dirs(Path.cwd(), vendor, max_depth)

        if not plugin_dirs:
            continue

        for plugin_dir in plugin_dirs:
            link_path = plugin_dir / name
            if link_path.is_symlink():
                if dry_run:
                    print(f"[DRY-RUN] unlink {link_path}")
                else:
                    link_path.unlink()
                    print(f"[UNLINK] {link_path}")
                removed += 1
            elif link_path.exists():
                print(f"[WARN] {link_path} 存在但不是 symlink，跳过")
                skipped += 1

    if "kiro" in vendors:
        removed += uninstall_kiro_hook(name, kiro_agent or KIRO_DEFAULT_AGENT, dry_run)

    return removed, skipped


# ── relink：重建已有 hook 的 symlink ────────────────────────────────────────

def relink_all(
    *,
    vendors: list[str],
    scope: str,
    force: bool,
    dry_run: bool,
    max_depth: int,
    kiro_agent: Path | None = None,
) -> tuple[int, int]:
    """扫描 ~/.agents/hooks/ 下所有已有 hook，重建各厂商 symlink。"""
    agent_root = Path.home() / ".agents" / "hooks"
    total_linked, total_skipped = 0, 0

    hook_dirs = []
    if agent_root.is_dir():
        hook_dirs = sorted(
            [d for d in agent_root.iterdir() if d.is_dir() and has_hook_marker(d)],
            key=lambda d: d.name,
        )

    if not hook_dirs:
        print("[INFO] 没有找到已安装的 hook")

    for d in hook_dirs:
        name = d.name
        print(f"\n[{name}]")
        for vendor in vendors:
            if vendor == "kiro":
                continue
            if scope == "user":
                plugin_dirs = [user_plugin_dir(vendor)]
            else:
                plugin_dirs = find_project_vendor_plugin_dirs(Path.cwd(), vendor, max_depth)

            if not plugin_dirs:
                print(f"  [{vendor}] 未找到 plugins 目录")
                total_skipped += 1
                continue

            for plugin_dir in plugin_dirs:
                ensure_dir(plugin_dir)
                link_path = plugin_dir / name
                if dry_run:
                    print(f"  [DRY-RUN] ln -sf {d.resolve()} {link_path}")
                    total_linked += 1
                else:
                    status = ensure_symlink(link_path, d.resolve(), force=True)
                    print(f"  [{vendor}] {link_path}: {status}")
                    if status == "linked":
                        total_linked += 1
                    else:
                        total_skipped += 1

    if "kiro" in vendors:
        total_linked += rebuild_kiro_registry(kiro_agent or KIRO_DEFAULT_AGENT, dry_run)

    return total_linked, total_skipped


# ── 入口 ────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="安装 hook/plugin 到 ~/.agents/hooks/，并 symlink 到各厂商 plugins/"
    )
    parser.add_argument(
        "path", nargs="?",
        help="Hook 目录路径（必须有 index.ts）。与 --relink / --uninstall 互斥。"
    )
    parser.add_argument(
        "--scope", choices=["user", "project"], default=None,
        help="安装范围：user（~/下各厂商目录）或 project（扫描当前项目树）"
    )
    parser.add_argument(
        "--vendor", action="append", choices=ALL_VENDORS, default=[],
        help="目标厂商，可重复指定。默认 opencode"
    )
    parser.add_argument(
        "--all-vendors", action="store_true",
        help="安装到所有支持的厂商"
    )
    parser.add_argument(
        "--force", action="store_true",
        help="覆盖已存在的目标/链接"
    )
    parser.add_argument(
        "--max-depth", type=int, default=6,
        help="project 级递归扫描最大深度（默认 6）"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="仅打印操作，不实际执行"
    )
    parser.add_argument(
        "--uninstall", action="store_true",
        help="卸载 hook"
    )
    parser.add_argument(
        "--relink", action="store_true",
        help="重建 ~/.agents/hooks/ 下所有已有 hook 的厂商 symlink（无需指定 path）"
    )
    parser.add_argument(
        "--kiro-agent", default=None,
        help="kiro agent JSON 路径（默认 ~/.kiro/agents/full-access.json）"
    )

    args = parser.parse_args(argv)

    kiro_agent = Path(args.kiro_agent).expanduser() if args.kiro_agent else None

    # 确定厂商列表
    vendors = list(args.vendor) if args.vendor else []
    if args.all_vendors:
        vendors = list(ALL_VENDORS)
    if not vendors:
        vendors = ["opencode"]

    # 确定 scope
    scope = args.scope
    if scope is None:
        ans = ask_choice(
            "选择安装范围",
            {"p": "project（扫描当前项目树）", "u": "user（~/下各厂商目录）"}
        )
        scope = "project" if ans == "p" else "user"

    # ── relink 模式 ──
    if args.relink:
        linked, skipped = relink_all(
            vendors=vendors, scope=scope, force=args.force,
            dry_run=args.dry_run, max_depth=args.max_depth,
            kiro_agent=kiro_agent,
        )
        print(f"\n[SUMMARY] linked={linked}, skipped={skipped}")
        return 0

    # ── uninstall 模式 ──
    if args.uninstall:
        if not args.path:
            parser.error("--uninstall 需要指定 hook 目录路径或名称")
        name = Path(args.path).expanduser().name
        removed, skipped = uninstall_one(
            name, vendors=vendors, scope=scope,
            dry_run=args.dry_run, max_depth=args.max_depth,
            kiro_agent=kiro_agent,
        )
        print(f"\n[SUMMARY] removed={removed}, skipped={skipped}")
        return 0 if removed > 0 else 1

    # ── install 模式 ──
    if not args.path:
        parser.error("需要指定 hook 目录路径")

    raw = os.path.expanduser(args.path.strip())
    if any(ch in raw for ch in ["*", "?", "["]):
        sources = [Path(p) for p in glob.glob(raw) if Path(p).is_dir()]
    else:
        sources = [Path(raw)]

    if not sources:
        print(f"[ERROR] 未找到匹配的目录：{args.path}", file=sys.stderr)
        return 1

    total_linked, total_skipped, failed = 0, 0, 0
    for src in sources:
        try:
            print(f"\n{'=' * 60}")
            linked, skipped = install_one(
                src, vendors=vendors, scope=scope,
                force=args.force, dry_run=args.dry_run,
                max_depth=args.max_depth,
                kiro_agent=kiro_agent,
            )
            total_linked += linked
            total_skipped += skipped
        except Exception as e:
            failed += 1
            print(f"[ERROR] {src}: {e}", file=sys.stderr)

    print(f"\n{'=' * 60}")
    print(f"[SUMMARY] linked={total_linked}, skipped={total_skipped}, failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""独立验收 Kiro CLI 是否能发现已安装的 skill。"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path


ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def skill_roots(scope: str) -> list[Path]:
    roots = []
    if scope in {"project", "all"}:
        roots.append(Path.cwd() / ".kiro" / "skills")
    if scope in {"user", "all"}:
        roots.append(Path.home() / ".kiro" / "skills")
    return roots


def expected_skill_paths(names: list[str], roots: list[Path]) -> list[Path]:
    if names:
        paths = []
        for name in names:
            matches = [root / name / "SKILL.md" for root in roots if (root / name / "SKILL.md").is_file()]
            if not matches:
                raise FileNotFoundError(f"未找到 Kiro skill：{name}")
            paths.extend(matches)
        return paths

    paths = []
    for root in roots:
        if root.is_dir():
            paths.extend(sorted(root.glob("*/SKILL.md")))
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(
        description="用 Kiro /context show 验收 skill 是否被直接识别"
    )
    parser.add_argument("skills", nargs="*", help="skill 名称；不填则验收目标目录下全部 skill")
    parser.add_argument("--scope", choices=["user", "project", "all"], default="user")
    parser.add_argument("--timeout", type=int, default=120, help="Kiro 超时时间（秒，默认 120）")
    args = parser.parse_args()

    if args.timeout <= 0:
        parser.error("--timeout 必须大于 0")

    kiro = shutil.which("kiro-cli")
    if kiro is None:
        print("[ERROR] PATH 中不存在 kiro-cli", file=sys.stderr)
        return 1

    try:
        expected = expected_skill_paths(args.skills, skill_roots(args.scope))
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if not expected:
        print("[ERROR] 没有可供验收的 .kiro/skills/*/SKILL.md", file=sys.stderr)
        return 1

    command = [kiro, "chat", "--no-interactive", "--wrap", "never", "/context show"]
    try:
        result = subprocess.run(
            command,
            cwd=str(Path.cwd()),
            text=True,
            capture_output=True,
            timeout=args.timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        print(f"[ERROR] Kiro 验收超时（{args.timeout}s）", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[ERROR] 启动 Kiro 验收失败：{exc}", file=sys.stderr)
        return 1

    output = ANSI_ESCAPE_RE.sub("", f"{result.stdout}\n{result.stderr}")
    if result.returncode != 0:
        print(f"[ERROR] Kiro /context show 失败（rc={result.returncode}）", file=sys.stderr)
        print(output, file=sys.stderr)
        return 1

    missing = [str(path) for path in expected if str(path) not in output]
    if missing:
        print("[ERROR] Kiro 未识别到：", file=sys.stderr)
        for path in missing:
            print(f"- {path}", file=sys.stderr)
        print(output, file=sys.stderr)
        return 1

    print(f"[OK] Kiro 已识别 {len(expected)} 个 skill")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

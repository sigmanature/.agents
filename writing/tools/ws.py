#!/usr/bin/env python3
"""ws.py -- Writing Standards toolkit for agent technical prose.

Subcommands:
  ws brief <scene>              Assemble writing brief: core invariants + scene rules + relevant examples
  ws check <file.md>            Mechanical audit: patch phrasing, bare numbers, unanchored figures
  ws add ...                    Append a newly discovered anti-pattern -> human wording pair to EXAMPLES.tsv
  ws examples [rule] [-n N]     Query example database
  ws stats                      Inspect rules and example coverage
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WRITING_DIR = HERE.parent
STANDARD_FILE = WRITING_DIR / "STANDARD.md"
EXAMPLES_FILE = WRITING_DIR / "EXAMPLES.tsv"
SCENES_DIR = WRITING_DIR / "scenes"


def load_examples() -> list[dict[str, str]]:
    if not EXAMPLES_FILE.exists():
        return []
    with EXAMPLES_FILE.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        return list(reader)


def save_examples(rows: list[dict[str, str]]) -> None:
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    with EXAMPLES_FILE.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def cmd_brief(scene: str) -> int:
    if not STANDARD_FILE.exists():
        sys.stderr.write(f"Error: {STANDARD_FILE} not found.\n")
        return 1

    std_text = STANDARD_FILE.read_text(encoding="utf-8")
    scene_file = SCENES_DIR / f"{scene}.md"
    scene_text = ""
    if scene_file.exists():
        scene_text = scene_file.read_text(encoding="utf-8")

    # Load examples and pick up to 2 per rule
    examples = load_examples()
    rule_examples: dict[str, list[dict[str, str]]] = {}
    for ex in examples:
        r = ex.get("rule", "")
        sc = ex.get("scene", "")
        if sc == scene or sc == "common" or not sc:
            rule_examples.setdefault(r, []).append(ex)

    print("=" * 70)
    print(f"【技术写作上下文简纲 | 场景: {scene}】")
    print("=" * 70)
    print("\n### 1. 核心叙事引擎（来自 STANDARD.md）\n")

    # Extract 0, 1.1, 1.2, 1.3 from STANDARD.md
    m = re.search(r"(## 0\. 核心思想.*?)## 1\.4 全局黄金母本", std_text, re.S)
    if m:
        print(m.group(1).strip())
    else:
        print(std_text[:2000])

    if scene_text:
        print("\n" + "=" * 70)
        print(f"### 2. 场景特化增量（来自 scenes/{scene}.md）\n")
        print(scene_text.strip())

    print("\n" + "=" * 70)
    print("### 3. 本次必须遵循的典型真实正反例（来自 EXAMPLES.tsv）\n")
    shown = 0
    for r, ex_list in rule_examples.items():
        for ex in ex_list[:2]:
            shown += 1
            print(f"[{ex.get('id')} | 规则 {r}]")
            print(f"  ❌ 典型坏反例: {ex.get('before')}")
            print(f"     问题剖析:   {ex.get('why_bad')}")
            print(f"  ✅ 自然人话:   {ex.get('after')}")
            print(f"     句式模板:   {ex.get('pattern')}\n")

    if shown == 0:
        # Fallback show first 3 general examples
        for ex in examples[:3]:
            print(f"[{ex.get('id')} | 规则 {ex.get('rule')}]")
            print(f"  ❌ 典型坏反例: {ex.get('before')}")
            print(f"  ✅ 自然人话:   {ex.get('after')}\n")

    print("=" * 70)
    return 0


def cmd_check(path_str: str) -> int:
    target = Path(path_str)
    if not target.exists():
        sys.stderr.write(f"Error: {target} does not exist.\n")
        return 1

    content = target.read_text(encoding="utf-8")
    lines = content.splitlines()

    issues: list[dict[str, str]] = []

    # 1. 检查倒装打补丁模式（避开代码块与引用）
    in_code_block = False
    patch_patterns = [
        (re.compile(r"为什么.*?呢[？?]?\s*因为"), "自问自答补丁腔（为什么...呢？因为...）"),
        (re.compile(r"[。！!]\s*这是因为"), "句尾倒装补丁（...。这是因为...）"),
        (re.compile(r"[。！!]\s*之所以.*?是因为"), "倒装解释补丁（...。之所以...是因为...）"),
    ]

    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block or target.name == "STANDARD.md" or stripped.startswith(">") or stripped.startswith("- ❌") or stripped.startswith("*“") or "反例" in stripped or "补丁腔" in stripped or "负面清单" in stripped or "打补丁" in stripped or "需规避" in stripped:
            continue

        for pat, desc in patch_patterns:
            if pat.search(line):
                issues.append({"level": "BLOCKER", "line": str(idx), "desc": desc, "text": stripped[:80]})

    # 2. 检查图文脱节（配了图但正文从未提 图 X）
    img_matches = re.findall(r"!\[(.*?)\]\((.*?)\)", content)
    for fig_label, _ in img_matches:
        fig_num = re.search(r"图\s*(\d+[-_]\d+|\d+)", fig_label)
        if fig_num:
            tag = fig_num.group(0)
            # count references in text outside of image tags
            clean_text = re.sub(r"!\[.*?\]\(.*?\)", "", content)
            if tag not in clean_text:
                issues.append({
                    "level": "MAJOR",
                    "line": "全篇",
                    "desc": f"配图未锚定：配图 [{fig_label}] 在正文中从未被指认提及（如 '{tag}'）",
                    "text": tag,
                })

    # 3. 检查超长无停顿段落（> 350 字且没有换行或列表）
    for idx, line in enumerate(lines, 1):
        if len(line) > 350 and not line.strip().startswith("```") and not line.strip().startswith("|"):
            issues.append({
                "level": "MINOR",
                "line": str(idx),
                "desc": f"单行段落过长（{len(line)} 字符），建议按正向逻辑拆分小台阶",
                "text": line[:60] + "...",
            })

    print(f"=== ws check: {target.name} ===")
    if not issues:
        print("PASS: 未发现机械违规项（无倒装补丁、无未锚定图示）。")
        return 0

    blockers = [i for i in issues if i["level"] == "BLOCKER"]
    majors = [i for i in issues if i["level"] == "MAJOR"]
    minors = [i for i in issues if i["level"] == "MINOR"]

    print(f"发现问题: {len(blockers)} blocker(s), {len(majors)} major(s), {len(minors)} minor(s)\n")
    for item in issues:
        print(f"[{item['level']:7s}] 行 {item['line']:>4s}: {item['desc']}")
        print(f"         片段: \"{item['text']}\"\n")

    return 2 if blockers else (1 if majors else 0)


def cmd_add(args: argparse.Namespace) -> int:
    examples = load_examples()
    new_num = len(examples) + 1
    new_id = f"E{new_num:03d}"

    row = {
        "id": new_id,
        "rule": args.rule,
        "scene": args.scene,
        "before": args.before,
        "why_bad": args.why,
        "after": args.after,
        "pattern": args.pattern,
        "source": args.source or "manual",
        "date": time.strftime("%Y-%m-%d"),
    }
    examples.append(row)
    save_examples(examples)
    print(f"已追加新案例 [{new_id}] 至 {EXAMPLES_FILE.name}:")
    print(f"  规则: {args.rule} | 场景: {args.scene}")
    print(f"  坏例: {args.before[:60]}...")
    print(f"  好例: {args.after[:60]}...")
    return 0


def cmd_examples(rule: str | None, count: int) -> int:
    examples = load_examples()
    if rule:
        examples = [e for e in examples if e.get("rule") == rule]
    for ex in examples[:count]:
        print(f"[{ex.get('id')} | 规则 {ex.get('rule')} | 场景 {ex.get('scene')}]")
        print(f"  ❌ 坏例: {ex.get('before')}")
        print(f"  原因:   {ex.get('why_bad')}")
        print(f"  ✅ 正例: {ex.get('after')}")
        print(f"  模板:   {ex.get('pattern')}\n")
    return 0


def cmd_stats() -> int:
    examples = load_examples()
    rule_counts: dict[str, int] = {}
    scene_counts: dict[str, int] = {}
    for ex in examples:
        rule_counts[ex.get("rule", "unknown")] = rule_counts.get(ex.get("rule", "unknown"), 0) + 1
        scene_counts[ex.get("scene", "unknown")] = scene_counts.get(ex.get("scene", "unknown"), 0) + 1

    print("=== 技术写作规范体系统计 ===")
    print(f"总计积累反例/人话对照: {len(examples)} 条")
    print("\n按规则分布:")
    for r, c in sorted(rule_counts.items()):
        print(f"  规则 {r:12s}: {c:3d} 条")
    print("\n按场景分布:")
    for s, c in sorted(scene_counts.items()):
        print(f"  场景 {s:12s}: {c:3d} 条")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Writing Standards CLI")
    subparsers = parser.add_subparsers(dest="subcmd", required=True)

    # brief
    p_brief = subparsers.add_parser("brief", help="获取特定场景的写作前简纲")
    p_brief.add_argument("scene", choices=["tech-study", "handoff-doc", "report-ppt", "technical-review", "code-comment", "kernel-email"], help="场景名称")

    # check
    p_check = subparsers.add_parser("check", help="自检 Markdown 草稿")
    p_check.add_argument("file", help="待检查的 .md 文件路径")

    # add
    p_add = subparsers.add_parser("add", help="录入新的反例/人话对照")
    p_add.add_argument("--rule", required=True, help="规则编号 (如 U2, R1, R2, R3)")
    p_add.add_argument("--scene", required=True, help="场景名称")
    p_add.add_argument("--before", required=True, help="AI 糟糕写法")
    p_add.add_argument("--why", required=True, help="坏在哪里")
    p_add.add_argument("--after", required=True, help="人类工程师自然人话改写")
    p_add.add_argument("--pattern", required=True, help="提炼句式模板")
    p_add.add_argument("--source", default="manual", help="案例出处")

    # examples
    p_ex = subparsers.add_parser("examples", help="查询例子库")
    p_ex.add_argument("rule", nargs="?", default=None, help="可选规则筛选")
    p_ex.add_argument("-n", type=int, default=10, help="最多输出条数")

    # stats
    subparsers.add_parser("stats", help="查看统计数据")

    args = parser.parse_args()

    if args.subcmd == "brief":
        return cmd_brief(args.scene)
    if args.subcmd == "check":
        return cmd_check(args.file)
    if args.subcmd == "add":
        return cmd_add(args)
    if args.subcmd == "examples":
        return cmd_examples(args.rule, args.n)
    if args.subcmd == "stats":
        return cmd_stats()

    return 0


if __name__ == "__main__":
    sys.exit(main())

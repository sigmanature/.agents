#!/usr/bin/env python3
"""ws.py -- Writing Standards toolkit for agent technical prose.

Subcommands:
  ws brief <scene>              Assemble writing brief: core invariants + scene rules + relevant examples
  ws check <file.md>            Mechanical audit: patch phrasing, bare numbers, unanchored figures
  ws add ...                    Append a newly discovered anti-pattern -> human wording pair to EXAMPLES.tsv
  ws examples [rule] [-n N]     Query example database
  ws review <scene> <file.md>   Independent-model review (+ verification pass): general standard + scene rules + examples
  ws natural <scene> <file.md>  Naturalness pass: no rules, only "where do I stumble / does it sound human" + rewrite
  ws eval <scene>               Measure the reviewer on the labeled set: recall / false-positive rate
  ws log [-n N]                 Show the audit log of ws calls
  ws stats                      Inspect rules and example coverage
"""
from __future__ import annotations

import argparse
import csv
import json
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
LOG_FILE = Path.home() / ".cache/writing/ws.log"
SCENE_NAMES = ["tech-study", "handoff-doc", "report-ppt", "technical-review", "code-comment", "kernel-email"]
LAST_SUMMARY: dict[str, object] = {}   # 各子命令把结果摘要放这里，main() 写日志时取用


def log_event(cmd: str, scene: str | None, file: str | None, rc: int, elapsed: float) -> None:
    """每次调用追加一行 JSON，用来事后核对“规则有没有真的被执行”。失败时静默。"""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "cmd": cmd, "scene": scene,
               "file": str(Path(file).resolve()) if file else None, "rc": rc,
               "secs": round(elapsed, 1), **LAST_SUMMARY}
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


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
    print("\n### 1. 通用规范（STANDARD.md 全文）\n")
    print(std_text.strip())

    if scene_text:
        print("\n" + "=" * 70)
        print(f"### 2. 场景特化增量（来自 scenes/{scene}.md）\n")
        print(scene_text.strip())

    print("\n" + "=" * 70)
    print("### 3. 已确认的正反例（来自 EXAMPLES.tsv）\n")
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

    # U11：否定式对照（先立靶子再推翻）。只报 MINOR，由作者确认是否属于对照修辞。
    contrast_patterns = [
        (re.compile(r"不是[^。！？!?\n]{0,40}而是"), "否定式对照（不是 X，而是 Y）"),
        (re.compile(r"而不是"), "否定式对照（X 而不是 Y）"),
        (re.compile(r"而非"), "否定式对照（X 而非 Y）"),
        (re.compile(r"并非"), "否定式对照（并非 X）"),
        (re.compile(r"不在[^。！？!?\n]{0,30}而在"), "否定式对照（不在 X，而在 Y）"),
    ]

    # 后置理由的变体（模式一）。误报会有，只报 MINOR，由作者确认理由是否出现在被解释的事实之后。
    posthoc_patterns = [
        (re.compile(r"[，,；;]\s*是为了"), "疑似后置理由（……，是为了……）"),
        (re.compile(r"原因是"), "疑似后置理由（原因是……）"),
        (re.compile(r"这样(写|做|设计)(避免|保证|是为了|可以)"), "疑似后置理由（这样写避免/保证……）"),
        (re.compile(r"有[两二三四五六七八九十\d]+个(直接)?(收益|好处|原因|目的)"), "疑似先报结论再补理由（有 N 个收益）"),
        (re.compile(r"[。；]\s*之所以"), "疑似后置理由（……。之所以……）"),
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
        for pat, desc in posthoc_patterns:
            if pat.search(line):
                issues.append({"level": "MINOR", "line": str(idx), "desc": desc + "：理由应在被解释的事实之前", "text": stripped[:80]})
        for pat, desc in contrast_patterns:
            if pat.search(line):
                issues.append({"level": "MINOR", "line": str(idx), "desc": desc + "：确认是否对照修辞，是则直接陈述 Y（U11）", "text": stripped[:80]})

        # U14：冒号后话题断裂（动作 + 冒号 + 判断）。冒号后若不是列举/定义/引用，而是另起判断，要求句号+承接语。
        colon = re.search(r"(测试|实验|分析|排查|评估|验证|改造|优化|调研|观察|工作)[：:]\s*(.+)", line)
        if colon:
            tail = colon.group(2).strip()
            if re.match(r"(小样本|数据|结果|结论|收益|成本|问题|现象|指标|性能|内存|耗时|延迟|次数|波动|差异)", tail):
                issues.append({
                    "level": "MINOR",
                    "line": str(idx),
                    "desc": "冒号后话题断裂（U14）：冒号后应解释/列举前面的成分；另起判断时用句号加承接语（测试中观察到/据此/然而）",
                    "text": stripped[:80],
                })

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
        print("PASS: 未发现机械违规项（无倒装补丁、无后置理由、无否定式对照、无未锚定图示）。")
        LAST_SUMMARY.update(blocker=0, major=0, minor=0)
        return 0

    blockers = [i for i in issues if i["level"] == "BLOCKER"]
    majors = [i for i in issues if i["level"] == "MAJOR"]
    minors = [i for i in issues if i["level"] == "MINOR"]

    LAST_SUMMARY.update(blocker=len(blockers), major=len(majors), minor=len(minors))
    print(f"发现问题: {len(blockers)} blocker(s), {len(majors)} major(s), {len(minors)} minor(s)\n")
    for item in issues:
        print(f"[{item['level']:7s}] 行 {item['line']:>4s}: {item['desc']}")
        print(f"         片段: \"{item['text']}\"\n")

    return 2 if blockers else (1 if majors else 0)


def cmd_natural(scene: str, path_str: str, level: str = "all") -> int:
    """语感审阅：不引用规则，按句、段、全文三级读。"""
    import natural as nat

    target = Path(path_str)
    if not target.exists():
        sys.stderr.write(f"Error: {target} does not exist.\n")
        return 1
    try:
        text = nat.review(scene, target, level=level)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Error: {exc}\n")
        return 3
    LAST_SUMMARY.update(model=rv_model(), natural=1, level=level)
    print(f"=== ws natural: {target.name} | 场景 {scene} | 层级 {level} | 不引用规则 ===")
    print(text)
    return 0


def rv_model() -> str:
    try:
        import review as rv
        return rv.MODEL
    except Exception:  # noqa: BLE001
        return "?"


def cmd_review(scene: str, path_str: str, do_verify: bool = True) -> int:
    import review as rv

    target = Path(path_str)
    if not target.exists():
        sys.stderr.write(f"Error: {target} does not exist.\n")
        return 1
    try:
        text, counts, elapsed, res = rv.review(scene, target, do_verify)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Error: {exc}\n")
        LAST_SUMMARY.update(error=str(exc)[:200], model=rv.MODEL)
        return 3
    raw = rv.count_levels(res["raw_rows"])
    LAST_SUMMARY.update(model=rv.MODEL, verify=do_verify, raw_total=sum(raw.values()),
                        dropped=len(res["dropped"]), **counts)
    print(f"=== ws review: {target.name} | 场景 {scene} | 模型 {rv.MODEL} | {elapsed:.0f}s | 复核 {'开' if do_verify else '关'} ===")
    print(f"初审 {sum(raw.values())} 条，复核后保留 {sum(counts.values())} 条："
          f"blocker {counts['blocker']} / major {counts['major']} / minor {counts['minor']}\n")
    print(text)
    return 2 if counts["blocker"] else (1 if counts["major"] else 0)


def _item_flags(rows: list[list[str]]) -> dict[str, list[str]]:
    """把审稿行按“段落 Pxx”归到各条评测项上，返回 {id: [等级...]}。"""
    flags: dict[str, list[str]] = {}
    for r in rows:
        m = re.search(r"P(\d+)", r[2])
        if m:
            flags.setdefault("P" + m.group(1), []).append(r[0])
    return flags


def cmd_eval(scene: str, do_verify: bool = True) -> int:
    """在带标签的评测集上测审稿工具：召回率（有问题的句子被标出的比例）和误报率（没问题的句子被误标的比例）。"""
    import review as rv

    eval_file = WRITING_DIR / "eval" / f"{scene}.tsv"
    if not eval_file.exists():
        sys.stderr.write(f"Error: 没有 {eval_file}\n")
        return 1
    with eval_file.open("r", encoding="utf-8") as f:
        items = list(csv.DictReader(f, delimiter="\t"))
    # 评测稿里每条一个小节“段落 Pxx”，位置列因此能对回评测项；编号按文件顺序，不暴露标签
    pid = {it["id"]: f"P{n:02d}" for n, it in enumerate(items, 1)}
    doc = "# 评测稿\n\n" + "\n\n".join(f"### 段落 {pid[it['id']]}\n\n{it['text']}" for it in items) + "\n"
    try:
        res = rv.review_text(scene, doc, do_verify)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Error: {exc}\n")
        return 3

    def measure(rows):
        fl = _item_flags(rows)
        out = {"bad_any": 0, "bad_bm": 0, "ok_any": 0, "ok_bm": 0}
        miss, fp = [], []
        for it in items:
            lv = fl.get(pid[it["id"]], [])
            bm = any(x in ("blocker", "major") for x in lv)
            if it["label"] == "bad":
                out["bad_any"] += bool(lv); out["bad_bm"] += bm
                if not lv: miss.append(it)
            else:
                out["ok_any"] += bool(lv); out["ok_bm"] += bm
                if lv: fp.append((it, lv))
        known = {pid[it["id"]] for it in items}
        out["unlabeled"] = sum(1 for r in rows if not (re.search(r"P\d+", r[2]) and "P" + re.search(r"P(\d+)", r[2]).group(1) in known))
        return out, miss, fp

    n_bad = sum(it["label"] == "bad" for it in items)
    n_ok = len(items) - n_bad
    print(f"=== ws eval: {scene} | 模型 {rv.MODEL} | 评测项 {len(items)}（有问题 {n_bad}，没问题 {n_ok}）| 复核 {'开' if do_verify else '关'} | {res['elapsed']:.0f}s ===")
    print(f"{'':16s}{'召回率':>12s}{'召回率(仅b/m)':>16s}{'误报率':>10s}{'误报率(仅b/m)':>16s}{'精确率':>9s}")
    summary = {}
    stages = [("初审", res["raw_rows"])] + ([("复核后", res["kept_rows"])] if do_verify else [])
    for name, rows in stages:
        m, miss, fp = measure(rows)
        prec = m["bad_any"] / (m["bad_any"] + m["ok_any"]) if (m["bad_any"] + m["ok_any"]) else float("nan")
        print(f"{name:14s}{m['bad_any']:>4d}/{n_bad:<3d}={m['bad_any']/n_bad:>4.0%}{m['bad_bm']:>8d}/{n_bad:<3d}={m['bad_bm']/n_bad:>4.0%}"
              f"{m['ok_any']:>5d}/{n_ok:<3d}={m['ok_any']/n_ok:>4.0%}{m['ok_bm']:>8d}/{n_ok:<3d}={m['ok_bm']/n_ok:>4.0%}{prec:>9.0%}")
        summary[name] = {**m, "precision": round(prec, 3)}
        last = (miss, fp, m)
    miss, fp, m = last
    print(f"\n漏标（有问题却没标出）{len(miss)} 条：" + "、".join(f"{it['id']}" for it in miss))
    print(f"误标（没问题却标出）{len(fp)} 条：" + "、".join(f"{it['id']}[{'/'.join(lv)}]" for it, lv in fp))
    print(f"不在评测项里的标记：{m['unlabeled']} 条")
    LAST_SUMMARY.update(model=rv.MODEL, verify=do_verify, eval=summary, n_bad=n_bad, n_ok=n_ok)
    return 0


def cmd_log(count: int) -> int:
    if not LOG_FILE.exists():
        print("（还没有调用记录）")
        return 0
    rows = LOG_FILE.read_text(encoding="utf-8").splitlines()[-count:]
    for line in rows:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        extra = " ".join(f"{k}={r[k]}" for k in ("raw_total", "dropped", "blocker", "major", "minor", "verify", "model", "error") if k in r)
        print(f"{r['ts']}  {r['cmd']:7s} rc={r['rc']} {r['secs']:>5}s  {r.get('scene') or '-':<12} {r.get('file') or '-'}  {extra}")
    return 0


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
    p_brief.add_argument("scene", choices=SCENE_NAMES, help="场景名称")

    # check
    p_check = subparsers.add_parser("check", help="自检 Markdown 草稿")
    p_check.add_argument("file", help="待检查的 .md 文件路径")

    # review
    p_rv = subparsers.add_parser("review", help="独立模型审稿（通用规范 + 场景规范 + 例子库）")
    p_rv.add_argument("scene", choices=SCENE_NAMES, help="场景名称")
    p_rv.add_argument("file", help="待审阅的 .md 文件路径")
    p_rv.add_argument("--no-verify", action="store_true", help="跳过复核步骤，只出初审意见")

    # natural
    p_nat = subparsers.add_parser("natural", help="语感审阅：不引用规则，按句、段、全文三级读")
    p_nat.add_argument("scene", choices=SCENE_NAMES, help="场景名称")
    p_nat.add_argument("file", help="待审阅的 .md 文件路径")
    p_nat.add_argument("--level", choices=["sentence", "paragraph", "doc", "all"], default="all",
                       help="审阅层级，默认 all")

    # eval
    p_ev = subparsers.add_parser("eval", help="在带标签的评测集上测审稿工具的召回率和误报率")
    p_ev.add_argument("scene", choices=SCENE_NAMES, help="场景名称")
    p_ev.add_argument("--no-verify", action="store_true", help="跳过复核步骤")

    # log
    p_log = subparsers.add_parser("log", help="查看 ws 的调用记录")
    p_log.add_argument("-n", type=int, default=20, help="最多显示条数")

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

    t0 = time.time()
    rc = 0
    if args.subcmd == "brief":
        rc = cmd_brief(args.scene)
    elif args.subcmd == "check":
        rc = cmd_check(args.file)
    elif args.subcmd == "review":
        rc = cmd_review(args.scene, args.file, not args.no_verify)
    elif args.subcmd == "natural":
        rc = cmd_natural(args.scene, args.file, args.level)
    elif args.subcmd == "eval":
        rc = cmd_eval(args.scene, not args.no_verify)
    elif args.subcmd == "log":
        return cmd_log(args.n)
    elif args.subcmd == "add":
        rc = cmd_add(args)
    elif args.subcmd == "examples":
        return cmd_examples(args.rule, args.n)
    elif args.subcmd == "stats":
        return cmd_stats()
    if args.subcmd in ("brief", "check", "review", "eval", "add"):
        log_event(args.subcmd, getattr(args, "scene", None), getattr(args, "file", None), rc, time.time() - t0)
    return rc

    return 0


if __name__ == "__main__":
    sys.exit(main())

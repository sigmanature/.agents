#!/usr/bin/env python3
"""解析 cost/keep trace（处理 trace_pipe 跨行拼接：一行含多个事件）。"""
import re, sys, json
from collections import defaultdict
from pathlib import Path

RUN = Path(sys.argv[1] if len(sys.argv) > 1 else "/home/nzzhao/learn_os/.worklog/baseline_4k_cost_trace_20260817_2135")
TMAIN = RUN / "trace_main.txt"
OUT = RUN / "cost_keep_analysis.md"

RE_COST = re.compile(r"cost (file|anon) io=(\d+) rot=(\d+) cost=(\d+) fcost=(\d+) acost=(\d+) lrusize=(\d+) ratio=(\d+)")
RE_ONEL = re.compile(r"cost_one lru=(\w+) scanned=(\d+) reclaimed=(\d+) refkeep=(\d+) pageout=(\d+) rot=(\d+)")
RE_ACT = re.compile(r"shrink_active (file|anon) taken=(\d+) rotated=(\d+) deactivated=(\d+) activated=(\d+)")
RE_WHY = re.compile(r"keep_why (file|anon) reclaimed=(\d+) RL=(\d+) ACT=(\d+) ANOSWAP=(\d+) DIRTYWB=(\d+) TRYLOCK=(\d+) UNMAP=(\d+) REMOVEMAP=(\d+) OTHERACT=(\d+)")

cost_ev, cost_one_ev, act_ev, why_ev = [], [], [], []
with TMAIN.open(errors="ignore") as f:
    for line in f:
        for m in RE_COST.finditer(line):
            cost_ev.append((m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)),
                            int(m.group(5)), int(m.group(6)), int(m.group(7)), int(m.group(8))))
        for m in RE_ONEL.finditer(line):
            cost_one_ev.append((m.group(1), int(m.group(2)), int(m.group(3)),
                                int(m.group(4)), int(m.group(5)), int(m.group(6))))
        for m in RE_ACT.finditer(line):
            act_ev.append((m.group(1), int(m.group(2)), int(m.group(3)),
                           int(m.group(4)), int(m.group(5))))
        for m in RE_WHY.finditer(line):
            why_ev.append({"lru": m.group(1), "reclaimed": int(m.group(2)),
                           "RL": int(m.group(3)), "ACT": int(m.group(4)),
                           "ANOSWAP": int(m.group(5)), "DIRTYWB": int(m.group(6)),
                           "TRYLOCK": int(m.group(7)), "UNMAP": int(m.group(8)),
                           "REMOVEMAP": int(m.group(9)), "OTHERACT": int(m.group(10))})

def agg_cost(evs):
    by = defaultdict(lambda: {"n": 0, "io": 0, "rot": 0, "cost": 0})
    for e in evs:
        t = by[e[0]]
        t["n"] += 1; t["io"] += e[1]; t["rot"] += e[2]; t["cost"] += e[3]
    return by

by_type = agg_cost(cost_ev)
cb = defaultdict(lambda: {"n": 0, "scanned": 0, "reclaimed": 0, "refkeep": 0, "pageout": 0, "rot": 0})
for e in cost_one_ev:
    t = cb[e[0]]
    t["n"] += 1; t["scanned"] += e[1]; t["reclaimed"] += e[2]
    t["refkeep"] += e[3]; t["pageout"] += e[4]; t["rot"] += e[5]
ab = defaultdict(lambda: {"n": 0, "taken": 0, "rotated": 0, "deactivated": 0, "activated": 0})
for e in act_ev:
    t = ab[e[0]]
    t["n"] += 1; t["taken"] += e[1]; t["rotated"] += e[2]
    t["deactivated"] += e[3]; t["activated"] += e[4]

L = ["# cost/keep 分析（修正解析：findall 全事件）", "",
     f"## 概览：cost={len(cost_ev)} cost_one={len(cost_one_ev)} shrink_active={len(act_ev)}", "",
     "## 1. cost 事件构成", "| 类型 | 事件数 | Σio(页) | Σrot(页) | Σcost | io贡献 | rot贡献 |", "|---|---|---|---|---|---|---|"]
total = sum(v["cost"] for v in by_type.values())
for k in ("file", "anon"):
    v = by_type[k]
    io_c = v["io"] * 32
    lines2 = f"| {k} | {v['n']} | {v['io']} | {v['rot']} | {v['cost']} | "
    lines2 += f"{io_c/v['cost']*100:.1f}% | {v['rot']/v['cost']*100:.1f}% |" if v["cost"] else "- | - |"
    L.append(lines2)
L += ["", "## 2. shrink 批次（cost_one）：keep 构成", "",
      "| lru | 批次 | Σscanned | Σreclaimed | Σrefkeep | Σpageout | Σrot | keep率 | 回收率 |", "|---|---|---|---|---|---|---|---|---|"]
for k in ("file", "anon"):
    t = cb[k]
    if not t["n"]:
        L.append(f"| {k} | 0 | - | - | - | - | - | - | - |"); continue
    L.append(f"| {k} | {t['n']} | {t['scanned']} | {t['reclaimed']} | {t['refkeep']} | {t['pageout']} | "
             f"{t['rot']} | {t['refkeep']/t['scanned']*100:.3f}% | {t['reclaimed']/t['scanned']*100:.1f}% |")
L += ["", "## 3. shrink_active", "| lru | 批次 | Σtaken | Σrotated | Σdeactivated | 旋转率 |", "|---|---|---|---|---|---|"]
for k in ("file", "anon"):
    t = ab[k]
    if not t["n"]:
        L.append(f"| {k} | 0 | - | - | - | - |"); continue
    L.append(f"| {k} | {t['n']} | {t['taken']} | {t['rotated']} | {t['deactivated']} | {t['rotated']/t['taken']*100:.3f}% |")
L += ["", "## 4. anon 相关事件（全 trace）", ""]
anon_hits = [l for l in TMAIN.read_text(errors="ignore").splitlines() if "lru=anon" in l or "cost anon" in l]
L.append(f"含 anon 的行数: {len(anon_hits)}")
for l in anon_hits[:5]:
    L.append(f"- `{l[:180]}`")

if why_ev:
    L += ["", "## 5. keep 原因分类（keep_why，按批次累计）", "",
          "| lru | 批次 | 回收 | RL(引用/锁) | ACT(激活) | ANOSWAP(无swap) | DIRTYWB(脏/写回) | TRYLOCK | UNMAP失败 | REMOVEMAP | OTHER_ACT |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    wsum = {"file": {"n": 0, "reclaimed": 0}, "anon": {"n": 0, "reclaimed": 0}}
    for k in ("file", "anon"):
        acc = {"RL": 0, "ACT": 0, "ANOSWAP": 0, "DIRTYWB": 0, "TRYLOCK": 0, "UNMAP": 0, "REMOVEMAP": 0, "OTHERACT": 0}
        for e in why_ev:
            if e["lru"] != k:
                continue
            for fld in acc:
                acc[fld] += e[fld]
            wsum[k]["n"] += 1
            wsum[k]["reclaimed"] += e["reclaimed"]
        tot = sum(acc.values())
        pct = {fld: f"{v/tot*100:.1f}%" if tot else "-" for fld, v in acc.items()}
        L.append(f"| {k} | {wsum[k]['n']} | {wsum[k]['reclaimed']} | {acc['RL']}({pct['RL']}) | "
                 f"{acc['ACT']}({pct['ACT']}) | {acc['ANOSWAP']}({pct['ANOSWAP']}) | "
                 f"{acc['DIRTYWB']}({pct['DIRTYWB']}) | {acc['TRYLOCK']}({pct['TRYLOCK']}) | "
                 f"{acc['UNMAP']}({pct['UNMAP']}) | {acc['REMOVEMAP']}({pct['REMOVEMAP']}) | "
                 f"{acc['OTHERACT']}({pct['OTHERACT']}) |")
    L += ["", "> keep 总数 = 8 类合计（keep_why 只统计被 keep/activate 的页，不含直接回收页）", ""]
OUT.write_text("\n".join(L) + "\n")
print(f"done: cost={len(cost_ev)} cost_one={len(cost_one_ev)} act={len(act_ev)} why={len(why_ev)} anon_lines={len(anon_hits)}")

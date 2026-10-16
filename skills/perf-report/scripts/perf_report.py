#!/usr/bin/env python3
"""perf_report.py — 统一 simpleperf perf.data 报表工具（自包含，无外部依赖）。

对每个 app（自动发现 perf_<pkg>.data）× 每个配置组（run 目录去时间戳前缀）：
  - on/off-CPU x main/all 线程 x 启动窗口(launch)
    * table_<mode>_<threads>.tsv   符号 self/total 时间与占比
    * flame_<mode>_<threads>.svg   火焰图
  - 组间差分（默认所有组两两）：delta_<A>-<B>_<mode>_<threads>.tsv/.svg
    宽度=|A-B|，红=A 更重，蓝=B 更重

用法：
  perf_report.py [--dir DIR] [--package PKG]... [--delta GROUP_A GROUP_B]

性能：符号名按 frame ip 缓存；符号统计从折叠栈一次算出；folding 结果按
文件 size/mtime + 窗口 缓存到 <perf.data>.cache.pkl，重复运行秒级。
"""
import argparse
import pickle
import re
import sys
from collections import defaultdict
from pathlib import Path

SIMPLEPERF_SCRIPTS = "/home/nzzhao/learn_os/android17/system/extras/simpleperf/scripts"
sys.path.insert(0, SIMPLEPERF_SCRIPTS)
from simpleperf_report_lib import GetReportLib  # noqa: E402

RUN_TS = re.compile(r"_\d{8}_\d{6}$")
NOISE = re.compile(
    r"^(el0|el1|invoke_syscall|do_el0|work_pending|ret_to_user|"
    r"do_notify_resume|__arm64_sys_rt_sigreturn|__schedule$|schedule$|"
    r"finish_task_switch$|__switch_to$|schedule_preempt_disabled$)"
)
MODES = ("off", "on")
THREADS = ("main", "all")
WINDOWS = ("launch",)  # 只出启动窗口；如需整段(含 idle)，改为 ("launch","full")
MARGIN_S = 0.3
SVG_WIDTH = 1600
FRAME_H = 16
MAX_FRAMES = 96
TOP_ROWS = 500
MIN_RECT_W = 0.15

PALETTE = ["#e6550d", "#fdae6b", "#3182bd", "#6baed6", "#31a354", "#74c476",
           "#756bb1", "#9e9ac8", "#636363", "#969696", "#d6616b", "#e7ba52",
           "#843c39", "#7b4173", "#5254a3", "#637939"]


def discover_runs(root):
    runs = {}
    for d in sorted(Path(root).iterdir()):
        if not d.is_dir() or not list(d.glob("perf_*.data")):
            continue
        runs.setdefault(RUN_TS.sub("", d.name), []).append(d)
    return dict(sorted(runs.items()))


def pkg_of(path):
    return path.name[len("perf_"):-len(".data")]


def launch_secs(run_dir):
    wins = {}
    path = run_dir / "memstress" / "device_events.tsv"
    if not path.exists():
        return wins
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) >= 5:
            pkg = parts[2].split("/")[0]
            try:
                secs = float(parts[4])
            except ValueError:
                continue
            wins[pkg] = max(wins.get(pkg, 0.0), secs)
    return wins


def read_samples(path):
    """单次解析；符号名按 frame ip 缓存（避免每帧 ctypes->str 解码）。

    返回 [(time_ns, period_ns, mode, is_main, stack_str)]，按文件顺序。
    """
    lib = GetReportLib(str(path))
    lib.SetTraceOffCpuMode("on-off-cpu")
    name_of = {}
    out = []
    while True:
        s = lib.GetNextSample()
        if s is None:
            break
        ev = lib.GetEventOfCurrentSample().name
        if ev == "cpu-clock":
            mode = "on"
        elif ev == "sched:sched_switch":
            mode = "off"
        else:
            continue
        cc = lib.GetCallChainOfCurrentSample()
        nr = cc.nr
        frames = []
        if nr > MAX_FRAMES:
            nr = MAX_FRAMES
        for i in range(nr):
            entry = cc.entries[i]
            ip = entry.ip
            nm = name_of.get(ip)
            if nm is None:
                nm = entry.symbol.symbol_name
                name_of[ip] = nm
            frames.append(nm)
        if not frames:
            continue
        out.append((s.time, s.period, mode, s.pid == s.tid, ";".join(frames)))
    lib.Close()
    return out


def accumulate(samples, launch_ns):
    """折叠：folded[(mode,threads,window)][stack] += period（窗口外样本跳过）。"""
    folded = {(m, t, w): defaultdict(float)
              for m in MODES for t in THREADS for w in WINDOWS}
    if not samples:
        return folded
    t0 = min(x[0] for x in samples)
    for (ts, period, mode, is_main, stack) in samples:
        in_launch = launch_ns is None or (ts - t0) <= launch_ns
        targets = ("main", "all") if is_main else ("all",)
        for w in WINDOWS:
            if w == "launch" and not in_launch:
                continue
            for t in targets:
                folded[(mode, t, w)][stack] += period
    return folded


def merge_into(dst, src):
    for key, d in src.items():
        for stack, w in d.items():
            dst[key][stack] += w


def stats_from_folded(folded):
    """从唯一栈一次算出 per-symbol self/total（不在热循环里做）。"""
    self_sym = defaultdict(float)
    total_sym = defaultdict(float)
    for stack, w in folded.items():
        parts = stack.split(";")
        self_sym[parts[-1]] += w
        for sym in set(parts):
            total_sym[sym] += w
    return {"self": self_sym, "total": total_sym}


def cached_folded(path, launch_ns):
    """folded 缓存：key = (size, mtime_ns, launch_ns, windows)。"""
    st = path.stat()
    key = (st.st_size, st.st_mtime_ns, launch_ns,
           WINDOWS, MAX_FRAMES)
    cache_path = path.with_suffix(path.suffix + ".cache.pkl")
    if cache_path.exists():
        try:
            with open(cache_path, "rb") as f:
                blob = pickle.load(f)
            if blob.get("key") == key:
                return blob["folded"]
        except Exception:
            pass
    folded = accumulate(read_samples(path), launch_ns)
    try:
        with open(cache_path, "wb") as f:
            pickle.dump({"key": key, "folded": folded}, f,
                        protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        pass
    return folded


def build_tree(folded):
    root = {"n": "all", "w": 0.0, "d": 0.0, "c": {}}
    for stack, w in folded.items():
        node = root
        node["w"] += w
        node["d"] += w
        for p in stack.split(";"):
            child = node["c"].get(p)
            if child is None:
                child = {"n": p, "w": 0.0, "d": 0.0, "c": {}}
                node["c"][p] = child
            child["w"] += w
            child["d"] += w
            node = child
    return root


def build_diff_tree(fa, fb):
    root = {"n": "all", "w": 0.0, "d": 0.0, "c": {}}
    for stack in set(fa) | set(fb):
        da = fa.get(stack, 0.0) - fb.get(stack, 0.0)
        node = root
        node["w"] += abs(da)
        node["d"] += da
        for p in stack.split(";"):
            child = node["c"].get(p)
            if child is None:
                child = {"n": p, "w": 0.0, "d": 0.0, "c": {}}
                node["c"][p] = child
            child["w"] += abs(da)
            child["d"] += da
            node = child
    return root


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def render_svg(folded, out_path, title, meta, diff=False):
    root = build_diff_tree(*folded) if diff else build_tree(folded)
    total = root["w"]
    if total <= 0:
        return
    scale = SVG_WIDTH / total
    rects, texts = [], []
    max_depth = [0]
    esc_cache = {}
    color_cache = {}

    def esc_c(s):
        r = esc_cache.get(s)
        if r is None:
            r = esc(s)
            esc_cache[s] = r
        return r

    def color_of(name, delta):
        if diff:
            return "#d62728" if delta > 0 else ("#1f77b4" if delta < 0 else "#bbbbbb")
        c = color_cache.get(name)
        if c is None:
            h = 0
            for ch in name:
                h = (h * 131 + ord(ch)) & 0xFFFFFFFF
            c = PALETTE[h % len(PALETTE)]
            color_cache[name] = c
        return c

    def walk(node, x0, depth):
        x = x0
        if depth > max_depth[0]:
            max_depth[0] = depth
        for name, ch in sorted(node["c"].items(), key=lambda kv: -kv[1]["w"]):
            w = ch["w"] * scale
            if w < MIN_RECT_W:
                x += w
                continue
            color = color_of(name, ch["d"])
            wtxt = "%.2fms" % (ch["w"] / 1e6)
            dxtra = (" delta=%+.2fms" % (ch["d"] / 1e6)) if diff else ""
            rects.append(
                '<g><title>%s\n%s%s\ndepth %d</title>'
                '<rect x="%.2f" y="%d" width="%.2f" height="%d" fill="%s" '
                'stroke="#ffffff" stroke-width="0.3"/></g>'
                % (esc_c(name), esc_c(wtxt), esc_c(dxtra), depth,
                   x, depth * (FRAME_H + 1), max(w - 0.6, 0.35), FRAME_H, color))
            if w > 34:
                n = max(6, int(w / 7.2))
                label = name if len(name) <= n else name[:n] + "…"
                texts.append('<text x="%.2f" y="%d" font-size="11" fill="#111111" '
                             'font-family="monospace">%s</text>'
                             % (x + 2, depth * (FRAME_H + 1) + 12, esc_c(label)))
            walk(ch, x, depth + 1)
            x += w

    walk(root, 0.0, 0)
    h = (max_depth[0] + 1) * (FRAME_H + 1) + 46
    out_path.write_text("\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">' % (SVG_WIDTH, h),
        '<rect width="100%" height="100%" fill="#f7f7f7"/>',
        '<text x="8" y="18" font-size="14" font-family="monospace" fill="#000">%s</text>' % esc_c(title),
        '<text x="8" y="34" font-size="11" font-family="monospace" fill="#444">%s</text>' % esc_c(meta),
        "".join(rects), "".join(texts), "</svg>",
    ]), encoding="utf-8")


def write_table(stats, out_path, total_ns, title):
    rows = sorted(((t, sym, stats["self"].get(sym, 0.0))
                   for sym, t in stats["total"].items()
                   if not NOISE.match(sym)), key=lambda r: -r[0])
    lines = ["# %s" % title,
             "# syscall-entry / scheduler glue frames filtered out",
             "symbol\tself_ms\tself_pct\ttotal_ms\ttotal_pct"]
    for t, sym, sf in rows[:TOP_ROWS]:
        lines.append("%s\t%.3f\t%.2f%%\t%.3f\t%.2f%%"
                     % (sym, sf / 1e6, sf / total_ns * 100 if total_ns else 0,
                        t / 1e6, t / total_ns * 100 if total_ns else 0))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_delta(out_path, fa, fb, title):
    total_a = sum(fa.values()) or 1.0
    total_b = sum(fb.values()) or 1.0
    rows = []
    for s in set(fa) | set(fb):
        a = fa.get(s, 0.0)
        b = fb.get(s, 0.0)
        sa = a / total_a * 100
        sb = b / total_b * 100
        rows.append((abs(sa - sb), s, a, b, sa, sb))
    rows.sort(key=lambda r: -r[0])
    lines = ["# %s" % title,
             "# sorted by |delta_share|; share_* = % of each side's total",
             "stack\tA_ms\tB_ms\tdelta_ms\tshare_A_pct\tshare_B_pct\tdelta_share_pp"]
    for d, stack, a, b, sa, sb in rows[:TOP_ROWS]:
        lines.append("%s\t%.3f\t%.3f\t%+.3f\t%.2f\t%.2f\t%+.2f"
                     % (stack, a / 1e6, b / 1e6, (a - b) / 1e6, sa, sb, sa - sb))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_stacks(folded, out_path, total_ns, title):
    """整栈表：一条调用栈一行（完整栈字符串），按权重排序。"""
    rows = sorted(folded.items(), key=lambda kv: -kv[1])[:TOP_ROWS]
    lines = ["# %s" % title, "stack\tms\tpct"]
    for stack, w in rows:
        lines.append("%s\t%.3f\t%.2f%%"
                     % (stack, w / 1e6, w / total_ns * 100 if total_ns else 0))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_compare(out_path, fa, fb, title):
    """两侧原始并排（符号级占比），用于先看 16K/4K 各自构成。"""
    stats_a = stats_from_folded(fa)
    stats_b = stats_from_folded(fb)
    ta = stats_a["total"]
    tb = stats_b["total"]
    total_a = sum(fa.values()) or 1.0
    total_b = sum(fb.values()) or 1.0
    rows = []
    for sym in set(ta) | set(tb):
        a = ta.get(sym, 0.0)
        b = tb.get(sym, 0.0)
        sa = a / total_a * 100
        sb = b / total_b * 100
        rows.append((max(sa, sb), sym, a, sa, b, sb))
    rows.sort(key=lambda r: -r[0])
    lines = ["# %s" % title,
             "# compare raw composition; sorted by max(share_A, share_B)",
             "symbol\tA_total_ms\tA_pct\tB_total_ms\tB_pct\tdelta_share_pp"]
    for m, sym, a, sa, b, sb in rows[:TOP_ROWS]:
        lines.append("%s\t%.3f\t%.2f%%\t%.3f\t%.2f%%\t%+.2f"
                     % (sym, a / 1e6, sa, b / 1e6, sb, sa - sb))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="simpleperf perf.data unified report")
    ap.add_argument("--dir", default="/home/nzzhao/learn_os/.worklog/compact_mthp_debug")
    ap.add_argument("--package", action="append", default=None)
    ap.add_argument("--delta", nargs=2, default=None, metavar=("GROUP_A", "GROUP_B"))
    args = ap.parse_args()

    root = Path(args.dir)
    runs = discover_runs(root)
    if not runs:
        sys.exit("no run dirs with perf_*.data under %s" % root)

    all_pkgs = set()
    for dirs in runs.values():
        for d in dirs:
            for f in d.glob("perf_*.data"):
                all_pkgs.add(pkg_of(f))
    pkgs = sorted(all_pkgs)
    if args.package:
        missing = [p for p in args.package if p not in all_pkgs]
        if missing:
            sys.exit("package(s) not found: %s\navailable: %s"
                     % (", ".join(missing), ", ".join(pkgs)))
        pkgs = [p for p in pkgs if p in set(args.package)]

    if args.delta:
        for g in args.delta:
            if g not in runs:
                sys.exit("group %r not found; groups: %s" % (g, ", ".join(runs)))
        pairs = [tuple(args.delta)]
    else:
        names = list(runs)
        pairs = [(names[i], names[j]) for i in range(len(names))
                 for j in range(i + 1, len(names))]

    out_root = root / "report_perf"
    print("groups : %s" % ", ".join("%s(%d)" % (g, len(d)) for g, d in runs.items()))
    print("pkgs   : %s" % ", ".join(pkgs))
    print("deltas : %s" % ", ".join("%s-%s" % p for p in pairs))
    print("out    : %s" % out_root)

    for pkg in pkgs:
        group_data = {}
        for group, dirs in runs.items():
            merged = {(m, t, w): defaultdict(float)
                      for m in MODES for t in THREADS for w in WINDOWS}
            got = False
            for d in dirs:
                f = d / ("perf_%s.data" % pkg)
                if not f.exists():
                    continue
                secs = launch_secs(d).get(pkg)
                launch_ns = (secs + MARGIN_S) * 1e9 if secs else None
                merge_into(merged, cached_folded(f, launch_ns))
                got = True
            if got:
                group_data[group] = merged
        if not group_data:
            continue
        for group, merged in group_data.items():
            outdir = out_root / pkg / group
            outdir.mkdir(parents=True, exist_ok=True)
            for mode in MODES:
                for t in THREADS:
                    for w in WINDOWS:
                        folded = merged[(mode, t, w)]
                        total_ns = sum(folded.values())
                        if total_ns <= 0:
                            continue
                        unit = ("thread-seconds" if t == "all"
                                else "wall-clock(approx)") if mode == "off" \
                            else "CPU-seconds"
                        title = "%s | %s | %s-cpu | %s | %s" % (pkg, group, mode, t, w)
                        meta = "total=%.1fms  unit=%s" % (total_ns / 1e6, unit)
                        write_table(stats_from_folded(folded),
                                    outdir / ("table_%s_%s_%s.tsv" % (mode, t, w)),
                                    total_ns, title)
                        write_stacks(folded,
                                     outdir / ("stacks_%s_%s_%s.tsv" % (mode, t, w)),
                                     total_ns, title)
                        render_svg(folded,
                                   outdir / ("flame_%s_%s_%s.svg" % (mode, t, w)),
                                   title, meta)
        for ga, gb in pairs:
            if ga not in group_data or gb not in group_data:
                continue
            a_fold, b_fold = group_data[ga], group_data[gb]
            outdir = out_root / pkg / "delta"
            outdir.mkdir(parents=True, exist_ok=True)
            for mode in MODES:
                for t in THREADS:
                    for w in WINDOWS:
                        fa, fb = a_fold[(mode, t, w)], b_fold[(mode, t, w)]
                        if not fa and not fb:
                            continue
                        title = ("%s | delta %s-%s | %s-cpu | %s | %s"
                                 % (pkg, ga, gb, mode, t, w))
                        name = "delta_%s-%s_%s_%s_%s" % (ga, gb, mode, t, w)
                        write_delta(outdir / (name + ".tsv"), fa, fb, title)
                        write_compare(outdir / ("compare_%s-%s_%s_%s_%s.tsv"
                                                % (ga, gb, mode, t, w)),
                                      fa, fb,
                                      ("%s | compare %s vs %s | %s-cpu | %s | %s"
                                       % (pkg, ga, gb, mode, t, w)))
                        render_svg((fa, fb), outdir / (name + ".svg"), title,
                                   "red=%s heavier, blue=%s heavier" % (ga, gb),
                                   diff=True)
        print("done %s" % pkg)


if __name__ == "__main__":
    main()

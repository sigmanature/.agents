#!/usr/bin/env python3
"""Analyze mmap_lock_douyin round artifacts.

Per run (run-id = timestamp, produced by douyin_coldstart.sh):
  ftrace/<RID>.rawlog   -> mmap lock read/write waits (pair start_locking
                           with acquire_returned per pid+mm) + top stacks
  results/<RID>/dstate.tsv -> douyin thread D-state samples
  results/coldstart_*.csv -> am start -W TotalTime/WaitTime + logcat
                           Displayed (per round row, joined to RID by ts)

Output: results/mmap_lock_waits.csv, results/dstate_stats.csv, results/coldstart.csv
"""
import bisect
import csv
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(ROOT, "results")

EV_RE = re.compile(
    r"^\s*(?P<comm>.+?)-(?P<pid>\d+)\s+\[\d+\]\s+\S+\s+(?P<ts>\d+\.\d+):\s+"
    r"(?P<ev>[\w.]+):\s+(?P<pl>.*)$"
)
MARKERS = ("S_SEQ_START", "S_AM_AWEME", "S_AM_AWEME_DONE")
RG = shutil.which("rg") or "rg"


def scan_rawlog(path, max_stack=4):
    """O(n) pairing with rg prefilter: rg extracts event lines (+ up to
    max_stack frames after each start_locking); python only parses the
    filtered streams and merges by timestamp."""
    tmpd = tempfile.mkdtemp(prefix="mmap_scan_")
    try:
        fa = os.path.join(tmpd, "a.txt")   # start_locking + first frames
        fb = os.path.join(tmpd, "b.txt")   # acquire / markers / task
        with open(fa, "wb") as oa, open(fb, "wb") as ob:
            p1 = subprocess.Popen(
                [RG, "-N", "-A", str(max_stack), "mmap_lock_start_locking:", path],
                stdout=oa)
            p2 = subprocess.Popen(
                [RG, "-N",
                 "mmap_lock_acquire_returned:|tracing_mark_write:|"
                 "task_newtask:|task_rename:", path],
                stdout=ob)
            p1.wait(); p2.wait()
        return _pair_streams(fa, fb, max_stack)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def _pair_streams(fa, fb, max_stack):
    """parse the two rg-filtered files, merge by ts, pair per-tid."""
    rows = []
    markers = {}
    events = []   # (ts, pid, kind, data) merged, memory-bounded (filtered)
    pending = {}
    last_start = None

    def emit_evt(ev, pl, ts, pid, comm):
        if ev == "mmap_lock_start_locking":
            return {"ts": ts, "pid": pid, "comm": comm,
                    "write": "write=1" in pl or "write=true" in pl,
                    "mm": parse_mm(pl), "stack": []}
        return None

    def add_event(ev, pl, ts, pid, comm):
        if ev == "mmap_lock_start_locking":
            events.append(("S", emit_evt(ev, pl, ts, pid, comm)))
        elif ev == "mmap_lock_acquire_returned":
            events.append(("A", {"ts": ts, "pid": pid, "mm": parse_mm(pl)}))
        elif ev == "tracing_mark_write":
            for mk in MARKERS:
                if mk in pl:
                    markers[mk] = ts
                    break

    with open(fa, errors="replace") as fa_:
        for line in fa_:
            m = EV_RE.match(line)
            if m:
                add_event(m.group("ev"), m.group("pl"), float(m.group("ts")),
                          int(m.group("pid")), m.group("comm"))
                last_start = events[-1] if m.group("ev") == "mmap_lock_start_locking" else None
            elif last_start is not None and len(last_start[1]["stack"]) < max_stack \
                    and line[:1] in " \t" and "=>" in line:
                last_start[1]["stack"].append(line.strip())
            else:
                last_start = None

    with open(fb, errors="replace") as fb_:
        for line in fb_:
            m = EV_RE.match(line)
            if not m:
                continue
            add_event(m.group("ev"), m.group("pl"), float(m.group("ts")),
                      int(m.group("pid")), m.group("comm"))

    events.sort(key=lambda e: e[1]["ts"])
    for kind, ev in events:
        if kind == "S":
            pending[ev["pid"]] = ev
        else:
            st = pending.pop(ev["pid"], None)
            if st and st["mm"] == ev["mm"]:
                rows.append({
                    "comm": st["comm"], "pid": ev["pid"], "mm": st["mm"],
                    "write": int(st["write"]),
                    "wait_ms": round((ev["ts"] - st["ts"]) * 1000.0, 4),
                    "stack_top": "|".join(st["stack"]) if st["stack"] else "",
                })
    return rows, markers


def parse_mm(pl):
    m = re.search(r"mm=(\w+)", pl)
    return m.group(1) if m else ""


def load_dstate(path):
    rows = []
    try:
        f = open(path, errors="replace")
    except OSError:
        return rows
    with f:
        for line in f:
            p = line.split()
            if len(p) >= 4:
                rows.append({"sample": p[0], "ts": p[1], "tid": p[2],
                             "state": p[3][:1], "wchan": p[4] if len(p) > 4 else ""})
    return rows


def load_coldstart_rows():
    """douyin_coldstart.sh layout: results/coldstart_*.csv, one row per round.
    Row fields: round,ts,launch_state,total_ms,wait_ms,displayed_ms,...
    ts = epoch seconds of round completion; RID(YYYYmmdd_HHMMSS) is created
    at round start -> join by mapping each RID to the first CSV row whose
    ts >= RID epoch (row is appended when the round finishes).
    Returns: dict RID -> row (or None for unknown RID)."""
    by_ts = []
    for path in sorted(glob.glob(os.path.join(RES, "coldstart_*.csv"))):
        try:
            f = open(path, errors="replace")
        except OSError:
            continue
        with f:
            for r in csv.DictReader(f):
                try:
                    by_ts.append((int(float(r["ts"])), r))
                except (KeyError, ValueError, TypeError):
                    continue
    by_ts.sort(key=lambda t: t[0])
    ts_list = [t for t, _ in by_ts]

    def rid_epoch(rn):
        try:
            return int(time.mktime(time.strptime(rn, "%Y%m%d_%H%M%S")))
        except ValueError:
            return None

    def get(rn):
        e = rid_epoch(rn)
        if e is None:
            return None
        i = bisect.bisect_left(ts_list, e)
        if i < len(by_ts):
            return by_ts[i][1]
        return None

    return get


def main():
    rounds = sorted(glob.glob(os.path.join(ROOT, "ftrace", "*.rawlog")))
    if not rounds:
        print("no ftrace rawlogs found", file=sys.stderr)
        return 1
    all_wait = []
    ds_rows = []
    cold = []
    for rp in rounds:
        rn = os.path.splitext(os.path.basename(rp))[0]
        print(f"== run {rn}: {os.path.basename(rp)} ==")
        wait_rows, mk = scan_rawlog(rp)
        print(f"  wait pairs: {len(wait_rows)}")

        if "S_AM_AWEME" in mk and "S_AM_AWEME_DONE" in mk:
            trace_ms = round((mk["S_AM_AWEME_DONE"] - mk["S_AM_AWEME"]) * 1000.0, 1)
            print(f"  trace cold start (S_AM_AWEME->S_AM_AWEME_DONE) = {trace_ms:.1f} ms")
        else:
            trace_ms = None
        if "S_SEQ_START" in mk:
            print(f"  S_SEQ_START at {mk['S_SEQ_START']:.3f} (storm->douyin lead present)")

        for row in wait_rows:
            row["round"] = rn
        all_wait += wait_rows

        dsp = os.path.join(ROOT, "results", rn, "dstate.tsv")
        if not os.path.exists(dsp):
            dsp = os.path.join(ROOT, "dstate", f"{rn}.tsv")
        for row in load_dstate(dsp):
            row["round"] = rn
            ds_rows.append(row)

        coldp = os.path.join(ROOT, "results", rn, "coldstart.txt")
        host_ms = None
        host_src = "none"
        if os.path.exists(coldp):
            txt = open(coldp, errors="replace").read()
            m = re.search(r"TotalTime:\s*(\d+)", txt)
            if m:
                host_ms, host_src = int(m.group(1)), "am_w_total"
        if host_ms is None:
            metap = os.path.join(ROOT, "results", rn, "coldstart_meta.txt")
            if os.path.exists(metap):
                mtxt = open(metap, errors="replace").read()
                msrc = re.search(r"src=(\w+)", mtxt)
                mval = re.search(r"value_ms=(\d+)", mtxt)
                if msrc and msrc.group(1) == "displayed" and mval:
                    host_ms, host_src = int(mval.group(1)), "displayed"
                elif msrc and msrc.group(1) in ("invalid", "wait"):
                    host_ms, host_src = None, "invalid"
        trace_fallback = None
        if host_ms is None and trace_ms is not None:
            host_ms, host_src = trace_ms, "trace_marker"
        cold.append({"round": rn, "cold_start_ms": host_ms,
                     "cold_start_src": host_src,
                     "trace_cold_start_ms": trace_ms})

    df = pd.DataFrame(all_wait)
    if not df.empty:
        df.to_csv(os.path.join(RES, "mmap_lock_waits.csv"), index=False)
        print("\n== mmap lock waits by (round, write) ==")
        print(df.groupby(["round", "write"])
              .agg(n=("wait_ms", "size"), mean=("wait_ms", "mean"),
                   std=("wait_ms", "std"), max=("wait_ms", "max"),
                   p99=("wait_ms", lambda s: s.quantile(0.99))).round(3))
        print("\n-- top waiters (comm, pid, write, n, mean_ms, max_ms) --")
        print(df.groupby(["comm", "pid", "write"])
              .agg(n=("wait_ms", "size"), mean=("wait_ms", "mean"),
                   max=("wait_ms", "max"))
              .sort_values("mean", ascending=False).head(12).round(2))
        print("\n-- top stacks (write ops) --")
        st = df[df.write == 1].groupby("stack_top"
              ).agg(n=("wait_ms", "size"), mean=("wait_ms", "mean")
              ).sort_values("n", ascending=False).head(8).round(2)
        print(st if not st.empty else "(no write waits)")
    else:
        print("\nWARNING: no wait pairs parsed (rawlog empty or events off)")

    ddf = pd.DataFrame(ds_rows)
    if not ddf.empty:
        ddf.to_csv(os.path.join(RES, "dstate_samples.csv"), index=False)
        ddf["D"] = ddf["state"].eq("D")
        per_samp = ddf.groupby(["round", "sample"])["D"].sum().reset_index(name="nD")
        print("\n== dstate: per-sample nD mean/std/max ==")
        print(per_samp.groupby("round")["nD"].agg(mean="mean", std="std",
                                                  max="max").round(3))
        print("\n-- top D tids --")
        print(ddf.groupby(["round", "tid"]).agg(n=("D", "size"),
              fracD=("D", "mean")).sort_values("fracD", ascending=False)
              .head(10).round(3))
        print("\n-- top wchan under D --")
        print(ddf[ddf.D].groupby("wchan")["wchan"].size()
              .sort_values(ascending=False).head(8))
    else:
        print("\nWARNING: no dstate samples")

    c = pd.DataFrame(cold)
    if not c.empty:
        c.to_csv(os.path.join(RES, "coldstart.csv"), index=False)
        print("\n== cold start (value + source + trace crosscheck) ==")
        print(c.sort_values("round"))
        if c.cold_start_ms.notna().any():
            print(f"host mean={c.cold_start_ms.mean():.1f} std={c.cold_start_ms.std():.1f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Parse rawlog.txt: classify ALL mmap_lock_start_locking stacks by comm.
Fast single-pass: no regex, bytes line iteration, tuple-of-bytes stack keys.
Output: results/rawlog_stack_breakdown.md (full enumeration).
"""
import collections
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "results/20260831_102810/rawlog.txt"
out = sys.argv[2] if len(sys.argv) > 2 else "results/rawlog_stack_breakdown.md"

# per_comm[comm_bytes] = {stack_tuple_bytes: count}
per_comm = collections.defaultdict(collections.Counter)
comm_count = collections.Counter()   # events per comm

cur_comm = None
cur_stack = []

START = b"mmap_lock_start_locking:"
ACQ = b"mmap_lock_acquire_returned:"

with open(path, "rb") as f:
    for line in f:
        if line[:4] == b" => ":
            if cur_comm is not None:
                cur_stack.append(line[4:].rstrip())
            continue
        if START in line:
            if cur_comm is not None:
                per_comm[cur_comm][tuple(cur_stack)] += 1
            head = line.split(b" [", 1)[0]       # b"comm-pid"
            comm = head.rsplit(b"-", 1)[0]
            cur_comm = comm
            cur_stack = []
            comm_count[comm] += 1
        elif ACQ in line:
            if cur_comm is not None:
                per_comm[cur_comm][tuple(cur_stack)] += 1
            cur_comm = None
            cur_stack = []
# flush tail
if cur_comm is not None:
    per_comm[cur_comm][tuple(cur_stack)] += 1

total = sum(comm_count.values())
nstacks = sum(len(v) for v in per_comm.values())

lines = []
lines.append("# mmap_lock_start_locking 栈全量分类\n")
lines.append(f"- 来源: `{path}`")
lines.append(f"- 事件总数: {total:,}（mmap_lock_start_locking 全部带栈）")
lines.append(f"- 进程/线程种类: {len(per_comm)}")
lines.append(f"- 栈指纹种类: {nstacks}\n")

for comm, cnt in comm_count.most_common():
    stacks = per_comm[comm]
    lines.append(f"## {comm.decode(errors='replace')} — 事件 {cnt:,}（{cnt/total*100:.2f}%）")
    for st, n in stacks.most_common():
        funcs = " → ".join(f.decode(errors="replace") for f in st)
        lines.append(f"- **{n:,} 次**（{n/cnt*100:.1f}%）：`{funcs}`")
    lines.append("")

open(out, "w").write("\n".join(lines))
print(f"events={total:,} comms={len(per_comm)} stacks={nstacks} -> {out}")

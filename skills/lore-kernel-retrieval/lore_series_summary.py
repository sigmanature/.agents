#!/usr/bin/env python3
"""汇总 lore 上某个补丁系列（按 cover letter 的 msgid）：补丁数、cover letter 的 diffstat、
每个补丁收到的 Reviewed-by（来自回复邮件）。

用法：lore_series_summary.py <cover letter msgid> [list，默认 linux-f2fs-devel]
例：  lore_series_summary.py 20261028154407.1601430-1-nzzhao.sigma@gmail.com

说明：
- 走 /t.mbox.gz（默认 curl UA 可用）。实测 /raw 对 linux-f2fs-devel 返回 403，不要用。
- cover letter 的 msgid 可用 patchwork_series_dates.sh 同目录的 patchwork API 查到（cover_letter.msgid）。
- Reviewed-by 只统计 "Re:" 回复里行首的 trailer，避免把补丁正文里继承的 trailer 算进去。
"""
import email.header
import gzip
import mailbox
import re
import subprocess
import sys
import tempfile

msgid = sys.argv[1]
lst = sys.argv[2] if len(sys.argv) > 2 else "linux-f2fs-devel"
url = f"https://lore.kernel.org/{lst}/{msgid}/t.mbox.gz"
raw = subprocess.run(["curl", "-sL", "-m", "90", url], capture_output=True, check=True).stdout
with tempfile.NamedTemporaryFile(suffix=".mbox") as f:
    f.write(gzip.decompress(raw))
    f.flush()
    mb = list(mailbox.mbox(f.name))


def subj(m):
    return str(email.header.make_header(email.header.decode_header(m["Subject"] or ""))).replace("\n", " ")


def body(m):
    for p in (m.walk() if m.is_multipart() else [m]):
        if p.get_content_type() == "text/plain":
            return p.get_payload(decode=True).decode("utf-8", "replace")
    return ""


patches, rb = {}, {}
for m in mb:
    s, b = subj(m), body(m)
    mm = re.search(r"(\d+)/(\d+)\]", s)
    if not mm:
        continue
    n = int(mm.group(1))
    if s.lower().startswith("re:"):
        for line in b.splitlines():
            if re.match(r"^Reviewed-by: ", line):
                rb.setdefault(n, set()).add(line[len("Reviewed-by: "):])
    else:
        patches[n] = (s, b)
        total = int(mm.group(2))

print(f"补丁数：{total}（取到 {len([n for n in patches if n])} 个，另有 cover letter）" if patches else "未取到补丁")
if 0 in patches:
    print("cover letter diffstat：", "; ".join(re.findall(r".*files? changed.*", patches[0][1])).strip())
covered = sorted(n for n in rb if n)
print(f"收到 Reviewed-by 的补丁：{len(covered)}/{total}")
print("评审人：", sorted(set().union(*rb.values())) if rb else "无")
missing = [n for n in range(1, total + 1) if n not in rb]
if missing:
    print("尚无 Reviewed-by：", missing)

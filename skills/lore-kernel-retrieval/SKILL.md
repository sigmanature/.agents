---
name: lore-kernel-retrieval
description: Use when needing to fetch Linux kernel patches or mailing list threads from lore.kernel.org, especially when encountering Anubis anti-bot protection, or when converting email patches to git-am ready format. Trigger for any task involving kernel patch retrieval, lore.kernel.org access, public-inbox mbox downloads, or b4 tool usage.
---

# lore.kernel.org Patch Retrieval

## Overview

lore.kernel.org archives Linux kernel mailing lists via public-inbox. It is protected by Anubis, a proof-of-work anti-bot system. **Anubis whitelists curl/wget by default**, making direct CLI retrieval the most reliable path. Browser-like User-Agents trigger JavaScript challenges.

## When to Use

- Retrieving a single patch or patch series from lore.kernel.org
- Converting email-based patches to `git am` ready format
- Bypassing Anubis blocks on lore.kernel.org or other Anubis-protected public-inbox instances
- Batch-syncing kernel mailing list archives for offline review

## Quick Reference

| Goal | Command | Notes |
|------|---------|-------|
| Download thread mbox (gzip) | `curl -L "<url>/t.mbox.gz" \| gunzip` | Default curl UA bypasses Anubis |
| Get git-am ready mbox | `b4 am <msgid>` | Sorts patches, adds trailers |
| Apply directly to branch | `b4 shazam <msgid>` | Runs `git am` automatically |
| Raw single message | `wget -qO- "<url>/raw"` | Full headers included |
| Clone full list archive | `git clone https://lore.kernel.org/<list>/.git` | For offline bulk access |
| Incremental sync | `lei q -I https://lore.kernel.org/all ...` | Requires `public-inbox` package |

## URL Patterns

```
Thread mbox (gzip):  https://lore.kernel.org/<list>/<msgid>/t.mbox.gz
Raw message:         https://lore.kernel.org/<list>/<msgid>/raw
Web view:            https://lore.kernel.org/<list>/<msgid>/
Redirect (any list): https://lore.kernel.org/r/<msgid>
```

## Method 1: Direct Download (Simplest, Anubis-Bypassed)

```bash
# Do NOT override User-Agent with a browser string.
curl -L "https://lore.kernel.org/linux-mm/20260422005608.342028-1-fmayle@google.com/t.mbox.gz" \
  | gunzip > thread.mbox

# Alternative: raw single message
wget -qO- "https://lore.kernel.org/linux-mm/20260422005608.342028-1-fmayle@google.com/raw"
```

## Method 1b: Helper Script (`fetch-lore-patch.sh`)

A reusable script at `@fetch-lore-patch.sh` wraps both `b4` (preferred) and `curl` fallback:

```bash
# Automatic: uses b4 if available, else curl fallback
./fetch-lore-patch.sh 20260422005608.342028-1-fmayle@google.com ./output/

# Output when b4 present: ./output/<slug>.mbx (git-am ready)
# Output when b4 absent:  ./output/<msgid>.mbox (raw thread mbox)
```

## Method 2: b4 Tool (Recommended for Patch Series)

```bash
pip install b4

# Generate git-am ready mbox (sorted, trailers merged)
b4 am 20260422005608.342028-1-fmayle@google.com

# Directly apply to current branch
b4 shazam 20260422005608.342028-1-fmayle@google.com

# Download full thread mbox only
b4 mbox 20260422005608.342028-1-fmayle@google.com
```

b4 automatically:
- Fetches `t.mbox.gz` from lore
- Sorts patches by `[PATCH n/m]` counters
- Merges `Reviewed-by` / `Acked-by` trailers from replies
- Outputs `./<slug>.mbx` ready for `git am`

## Method 3: public-inbox git / lei (Bulk/Offline)

```bash
# Clone entire mailing list as git repository
git clone https://lore.kernel.org/linux-mm/.git

# Incremental search + sync (install public-inbox first)
lei q -I https://lore.kernel.org/all -o ~/Mail/linux-mm \
  'f:author@example.com AND rt:1.week.ago..'
```

## Anubis Bypass Details

Anubis rules (default configuration):
- User-Agent containing `Mozilla` → **Challenge issued**
- User-Agent `curl/*`, `wget/*`, `python-requests/*` → **Allowed**
- Missing `Accept-Encoding` or `Accept-Language` → Increases suspicion weight

After passing a challenge, Anubis sets cookie `within.website-x-cmd-anubis-auth` (JWT, ~7 days).

## Common Mistakes

| Mistake | Why It Fails |
|---------|--------------|
| `curl -A "Mozilla/5.0..."` | Triggers Anubis JS PoW challenge; fails in headless environments |
| Using `requests.get()` with default Python UA | Often blocked; use `requests` with no custom UA or use `curl` |
| Forgetting `gunzip` on `t.mbox.gz` | Returns binary gzip data instead of mbox text |
| Passing full URL to `b4 am` | b4 expects Message-ID or `https://lore.kernel.org/r/<msgid>`; full path may confuse parser |
| Using `1-a.patch` endpoint | Returns 403 Forbidden; use `/raw` or `/t.mbox.gz` instead |

## Example: Complete Retrieval Workflow

```bash
MSGID="20260422005608.342028-1-fmayle@google.com"

# Step 1: Fetch thread mbox
curl -L "https://lore.kernel.org/linux-mm/${MSGID}/t.mbox.gz" | gunzip > thread.mbox

# Step 2: Process with b4 into git-am format
b4 am "${MSGID}"
# Output: ./20260421_fmayle_mm_limit_filemap_fault_readahead_to_vma_boundaries.mbx

# Step 3: Apply
# git am ./20260421_fmayle_*.mbx
```

## Fallback: 按主题查系列各版本日期（lore 搜索被拦时）

实测（2026-10）：lore 的搜索端点 `/all/?q=...` 用默认 curl UA 也返回 403，浏览器 UA 则进 Anubis 挑战页；按 msgid 的直链不受影响。
需要"某系列 RFC/v1..vN 各自哪天发出"时，改用 patchwork REST API（免鉴权）：

```bash
~/.agents/skills/lore-kernel-retrieval/patchwork_series_dates.sh "large folios for writable"
```

注意 series 的 `version` 字段会把 "RFC v2" 和 "v2" 都记成 2，以脚本输出的 cover letter 主题为准。

## 汇总某个系列的评审情况（cover letter diffstat + 每个补丁的 Reviewed-by）

已知 cover letter 的 msgid（patchwork API 的 `cover_letter` 详情里有 `msgid` 字段）时：

```bash
~/.agents/skills/lore-kernel-retrieval/lore_series_summary.py 20261028154407.1601430-1-nzzhao.sigma@gmail.com
# 输出：补丁数、cover letter 的 "N files changed, X insertions, Y deletions"、
#       收到 Reviewed-by 的补丁数/总数、评审人
```

走 `/t.mbox.gz`，只统计 `Re:` 回复里行首的 Reviewed-by。更新述职/汇报材料里的"迭代到 vN、补丁数、改动规模、评审状态"时直接用它。

实测（2026-10）：`/raw` 对 linux-f2fs-devel 的 msgid 返回 403，`/t.mbox.gz` 正常。
`git.kernel.org`（cgit）同样挂了 Anubis：curl 拿到的页面里没有提交列表，headless Chrome 截图得到的是"哎呀糟糕了"拒绝页。需要 cgit 页面截图时，让用户自己截图并存成文件。

#!/usr/bin/env bash
# 列出 patchwork.kernel.org 上某个补丁系列各版本的发出日期、真实主题（含 RFC/vN）和链接。
# 背景：lore.kernel.org 对 curl（默认 UA 和浏览器 UA 都一样）返回 403 或 Anubis 反爬页，
#       patchwork 的 REST API 无需鉴权即可访问。
# 注意：series 里的 version 字段会把 "RFC v2" 和 "v2" 都解析成 2，要以 cover letter 的 name 为准。
# 用法：scripts/patchwork_series_dates.sh "large folios for writable"
set -euo pipefail
q="${1:?usage: $0 <series subject keywords>}"
curl -sG -m 40 "https://patchwork.kernel.org/api/1.3/series/" \
  --data-urlencode "q=${q}" --data-urlencode "per_page=100" |
python3 -c '
import sys, json, urllib.request
for s in json.load(sys.stdin):
    cl = s.get("cover_letter")
    name = json.load(urllib.request.urlopen(cl["url"]))["name"] if cl else s["name"]
    print(s["date"][:10], s["total"], name, s["submitter"]["name"], cl["web_url"] if cl else s["web_url"], sep="\t")
'

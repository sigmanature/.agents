#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Find Linux Plumbers Conference talks and fetch their slides/video links.

Indico (lpc.events) exposes a full JSON export per event, which contains every
contribution together with its attachment download URLs and external links
(usually the YouTube recording). This avoids scraping HTML pages.

Examples
--------
    # search the current-year LPC by keyword (case-insensitive, matches title,
    # description and speaker names)
    python3 lpc_talk_lookup.py "16KB page cache"

    # pin the year explicitly
    python3 lpc_talk_lookup.py --year 2025 "mTHP"

    # download every PDF/slide attachment of the matches into a directory
    python3 lpc_talk_lookup.py "16KB page cache" --download /home/nzzhao/下载/lpc2026

    # raw JSON of the matches (for further processing)
    python3 lpc_talk_lookup.py "16KB page cache" --json

Notes
-----
* Times in the export are UTC; LPC in Prague is UTC+2 in October.
* Attachment checksums are md5, so downloads can be verified.
* The export URL is version-agnostic; only the numeric event id changes per year.
"""

import argparse
import json
import os
import re
import sys
import urllib.request

BASE = "https://lpc.events"
CATEG_URL = BASE + "/export/categ/0.json?detail=events&pretty=yes"
CACHE_DIR = os.path.expanduser("~/.cache/lpc-talk-lookup")
UA = "curl/8.5.0"  # plain curl UA; lpc.events has no anti-bot challenge


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as fh:
        return fh.read()


def load_json(url, cache_name):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, cache_name)
    if not os.path.exists(path):
        data = fetch(url)
        with open(path, "wb") as fh:
            fh.write(data)
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def resolve_event_id(year):
    idx = load_json(CATEG_URL, "categ0.json")
    want = "Linux Plumbers Conference %d" % year
    for ev in idx.get("results", []):
        if ev.get("title") == want:
            return int(ev["id"])
    hits = [ev for ev in idx.get("results", []) if str(year) in ev.get("title", "")]
    if len(hits) == 1:
        return int(hits[0]["id"])
    raise SystemExit("event id not found for year %d" % year)


def load_event(event_id):
    url = "%s/export/event/%d.json?detail=contributions&pretty=yes" % (BASE, event_id)
    return load_json(url, "event%d.json" % event_id)


def speakers(contrib):
    out = []
    for s in contrib.get("speakers", []) or []:
        full = " ".join(x for x in (s.get("first_name"), s.get("last_name")) if x).strip()
        if not full:
            full = (s.get("fullName") or "").strip()
        aff = " ".join((s.get("affiliation") or "").split())
        out.append("%s (%s)" % (full, aff) if aff else full)
    return out


def attachments(contrib):
    files, links = [], []
    for folder in contrib.get("folders", []) or []:
        for att in folder.get("attachments", []) or []:
            if att.get("type") == "file":
                files.append(att)
            elif att.get("type") == "link":
                links.append(att)
    return files, links


def match(contrib, needles):
    haystack = " ".join(
        [
            contrib.get("title", ""),
            contrib.get("description", ""),
            " ".join(speakers(contrib)),
        ]
    ).lower()
    return all(n.lower() in haystack for n in needles)


def human_size(num):
    if not num:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024:
            return "%.0f%s" % (num, unit) if unit == "B" else "%.1f%s" % (num, unit)
        num /= 1024.0
    return "%.1fTB" % num


def download(url, dest, checksum=None):
    data = fetch(url)
    with open(dest, "wb") as fh:
        fh.write(data)
    if checksum:
        import hashlib

        got = hashlib.md5(data).hexdigest()
        if got != checksum:
            return False
    return True


def main():
    ap = argparse.ArgumentParser(description="Look up Linux Plumbers Conference talks")
    ap.add_argument("query", nargs="+", help="keywords, all must match")
    ap.add_argument("--year", type=int, default=2026, help="conference year (default 2026)")
    ap.add_argument("--event-id", type=int, help="override the numeric Indico event id")
    ap.add_argument("--download", metavar="DIR", help="download file attachments into DIR")
    ap.add_argument("--json", action="store_true", help="print raw matched contribution JSON")
    args = ap.parse_args()

    event_id = args.event_id or resolve_event_id(args.year)
    event = load_event(event_id)
    contribs = event.get("results", [{}])[0].get("contributions", []) or []
    hits = [c for c in contribs if match(c, args.query)]

    if not hits:
        print("no match for %r in %s (event %d)" % (" ".join(args.query), event.get("results", [{}])[0].get("title"), event_id))
        return 1

    if args.json:
        print(json.dumps(hits, indent=2))
        return 0

    print("%s  (event id %d, %d contributions, %d match)" % (
        event.get("results", [{}])[0].get("title"), event_id, len(contribs), len(hits)))

    if args.download:
        os.makedirs(args.download, exist_ok=True)

    for c in hits:
        start = c.get("startDate") or {}
        print("\n== %s" % c.get("title"))
        print("   id      : %s" % c.get("id"))
        print("   speakers: %s" % ", ".join(speakers(c)))
        print("   when    : %s %s UTC  room=%s" % (
            start.get("date") or "-", (start.get("time") or "-")[:5],
            c.get("roomFullname") or c.get("room") or "-"))
        print("   page    : %s" % c.get("url"))
        files, links = attachments(c)
        for f in files:
            print("   file    : %s  (%s, md5 %s)" % (f.get("title"), human_size(f.get("size")), (f.get("checksum") or "")[:12]))
            print("             %s" % f.get("download_url"))
            if args.download:
                name = f.get("filename") or f.get("title") or "attachment"
                dest = os.path.join(args.download, os.path.basename(name))
                ok = download(f["download_url"], dest, f.get("checksum"))
                print("             -> %s%s" % (dest, "" if ok else "  [MD5 MISMATCH]"))
        for l in links:
            print("   link    : %s -> %s" % (l.get("title"), l.get("link_url")))
    return 0


if __name__ == "__main__":
    sys.exit(main())

---
name: lpc-talk-retrieval
description: Use when asked to find a Linux Plumbers Conference (LPC / Plumbers) talk, its schedule slot, its slides/PDF material, or its recorded video — for any year, including "who presented X at LPC", "find the PPT Barry Song made", "which room/time was talk Y". Also use to bulk-download LPC presentation materials from lpc.events. Trigger on lpc.events, indico LPC contribution pages, LPC 20xx, Plumbers slides/attachments, Android MC / MM MC talk lookup.
---

# LPC Talk & Material Retrieval (lpc.events / Indico)

## Overview

`lpc.events` runs Indico. Every event has a full JSON export that already contains
each contribution together with its attachment `download_url`, md5 `checksum`, and
external `link` records (the YouTube recording). Do **not** scrape the HTML page —
the JSON is complete, stable and link-preserving.

```bash
# event-wide export (~2 MB for 300+ contributions)
curl -s "https://lpc.events/export/event/<EVENT_ID>.json?detail=contributions&pretty=yes" -o lpc.json
```

## Quick Reference

| Goal | How |
|------|-----|
| Find a talk + slides + video | `python3 lpc_talk_lookup.py "16KB page cache"` |
| Search another year | `python3 lpc_talk_lookup.py --year 2025 "large folio"` |
| Download the attachments | `python3 lpc_talk_lookup.py "16KB page cache" --download /abs/dir` |
| Raw JSON of matches | `python3 lpc_talk_lookup.py "16KB page cache" --json` |
| Resolve event id for a year | `https://lpc.events/export/categ/0.json?detail=events&pretty=yes` |
| Talk page (human) | `https://lpc.events/event/<EVENT_ID>/contributions/<DB_ID>/` |

Script lives next to this file: `lpc_talk_lookup.py` (stdlib only, no deps).

## Known event ids

| Year | Location | Event id |
|------|----------|----------|
| 2026 | Prague, Czechia (Oct 5–7) | 20 |
| 2025 | Tokyo, Japan (Dec) | 19 |

Resolve any other year automatically via the `categ/0.json` index (titles are
`Linux Plumbers Conference <YEAR>`); the script does this for `--year`.

## Working notes

- The export's `startDate.time` is **UTC**; Prague in October is UTC+2, so the
  JSON `11:00` is the on-site `13:00`.
- `folders[].attachments[]` mixes two record types: `"type": "file"` (real file,
  has `download_url` + `size` + md5 `checksum`) and `"type": "link"`
  (`link_url`, usually the recording titled `Video`). Filter by type, not by title.
- Materials and video links are added **after** the talk: right after the
  conference the PDF may exist while the video link is still missing, and vice
  versa. Re-run the lookup a few weeks later if one is absent.
- Some MC-level or cancelled contributions have no `startDate` — guard against
  `None` rather than assuming the key exists.
- Speaker affiliations are frequently inconsistent (`"Xiaomi Corporation"` vs
  `"Xiaomi  Corporation"`); normalize whitespace before comparing/deduping.
- Download and verify with the md5 `checksum` field — this also proves you got
  the presenter's published revision rather than a locally edited copy.
- Plain `curl` UA works; lpc.events has no Anubis-style challenge (that is
  lore.kernel.org — see the `lore-kernel-retrieval` skill for patches).

## Related artifact

A talk's abstract usually points at the underlying patchset (e.g. the F2FS large
folio RFC on lore). Follow it with the `lore-kernel-retrieval` skill when you
need the code as well as the slides.

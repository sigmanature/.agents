#!/usr/bin/env python3
"""rt — review comment tracker.

Source of truth:  <set>/items/<ID>.yaml
Generated views:  <set>/TRACKER.md, <set>/BY_DIRECTION.md

The tracker is intentionally file based: every review comment is one YAML
file with the reviewer's original text, our understanding, the verdict and
the plan.  The Markdown views are generated and must not be edited by hand.
"""

from __future__ import annotations

import argparse
import json
import mailbox
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

import yaml

# ---------------------------------------------------------------------------
# vocabulary
# ---------------------------------------------------------------------------

STATUSES = ["pending", "待决", "已审阅未落方案", "已定方案"]
STATUS_INTENT = {
    "pending": "还没审阅过，或只有一句初判，没有形成理解",
    "待决": "已经看懂，但需要人拍板（范围、取舍、是否接受）",
    "已审阅未落方案": "结论已定（真阳/假阳/降级），但还没有可执行的修法",
    "已定方案": "修法、改动点、验证方式都已写清，等实施",
}
KINDS = ["original", "derived", "new", "duplicate"]
SOURCES = [
    "sashiko",
    "human",
    "ai",
    "github",
    "gitlab",
    "gerrit",
    "lore",
    "email",
    "syzbot",
    "meeting",
    "doc",
    "other",
]

DEFAULT_DIRECTIONS = {
    "unassigned": "未归类",
    "compression-unit": "压缩单元 / order 边界",
    "zsmalloc-generic": "zsmalloc 通用 API、统计、文档",
    "zram-routing": "bio/slot 路由与 partial IO",
    "zram-lock-race": "锁序、竞态、UAF",
    "zram-writeback-recompress": "writeback / recompress 不支持多页",
    "zram-quality": "提交拆分、编译、格式",
    "swap-gfp": "swap 分配 GFP",
}

LEGACY_STATUS_MAP = {
    "待核对": "pending",
    "已核对、待拍板": "待决",
    "已核对（方案未定，归 D1）": "待决",
    "已核对（真阳，必修）": "已审阅未落方案",
    "已核对（真阳，Critical，比原描述更严重）": "已审阅未落方案",
    "已核对（部分真阳，需处理）": "已审阅未落方案",
    "已核对（前半不成立，后半成立）": "已审阅未落方案",
    "已核对（结论已定）": "已审阅未落方案",
    "已核对（真阳，writeback-gated，Critical）": "已审阅未落方案",
    "已核对（真阳，Critical）": "已审阅未落方案",
    "已核对（方案已定，待实施）": "已定方案",
    "已定案（待实施）": "已定方案",
    "已定案：必修": "已定方案",
    "方向已定（待实施）": "已审阅未落方案",
}

FILE_LINE_RE = re.compile(
    r"(?:[\w./@+-]+\.(?:c|h|cc|cpp|md|txt|py|sh)|[\w./@+-]+):\d+(?:-\d+)?"
)

# ---------------------------------------------------------------------------
# yaml io
# ---------------------------------------------------------------------------


class Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper, data):
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


Dumper.add_representer(str, _str_representer)


def die(msg: str, code: int = 1):
    print(f"rt: {msg}", file=sys.stderr)
    raise SystemExit(code)


def read_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        die(f"missing file: {path}")
    except yaml.YAMLError as e:
        die(f"bad YAML in {path}: {e}")


def write_text_atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        os.chmod(path, 0o644)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_yaml(path: Path, data):
    text = yaml.dump(
        data,
        Dumper=Dumper,
        allow_unicode=True,
        sort_keys=False,
        width=4096,
        default_flow_style=False,
    )
    write_text_atomic(path, text)


def today() -> str:
    return date.today().isoformat()


# ---------------------------------------------------------------------------
# set discovery / load
# ---------------------------------------------------------------------------


def find_set(args) -> Path:
    if getattr(args, "dir", None):
        p = Path(args.dir).expanduser().resolve()
        if not (p / "meta.yaml").is_file():
            die(f"{p} is not a tracker set (missing meta.yaml)")
        return p

    env = os.environ.get("RT_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        if (p / "meta.yaml").is_file():
            return p

    cur = Path.cwd().resolve()
    for parent in [cur, *cur.parents]:
        review = parent / ".review"
        if not review.is_dir():
            continue
        sets = sorted(p for p in review.iterdir() if (p / "meta.yaml").is_file())
        name = getattr(args, "set_name", None)
        if name:
            for p in sets:
                if p.name == name:
                    return p
            die(f"set {name!r} not found under {review}; have: {[p.name for p in sets]}")
        if len(sets) == 1:
            return sets[0]
        if len(sets) > 1:
            die(
                "multiple tracker sets found, use --set or -d: "
                + ", ".join(p.name for p in sets)
            )
    die("no tracker found; run `rt init <dir>` or pass -d <setdir>")


def item_path(setdir: Path, item_id: str) -> Path:
    return setdir / "items" / f"{item_id}.yaml"


def load_meta(setdir: Path) -> dict:
    meta = read_yaml(setdir / "meta.yaml")
    meta.setdefault("statuses", STATUSES)
    meta.setdefault("kinds", KINDS)
    meta.setdefault("directions", {"unassigned": "未归类"})
    meta.setdefault("patches", {})
    return meta


def load_items(setdir: Path) -> list[dict]:
    items = []
    for p in sorted((setdir / "items").glob("*.yaml")):
        data = read_yaml(p)
        data.setdefault("id", p.stem)
        items.append(data)
    return items


def id_sort_key(item: dict):
    m = re.match(r"^P(\d+)-(\d+)(?:-(\d+))?$", item.get("id", ""))
    if m:
        return (0, int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), "")
    return (1, 99, 0, 0, item.get("id", ""))


def sort_items(items: list[dict], how: str = "id") -> list[dict]:
    if how == "direction":
        return sorted(
            items,
            key=lambda it: (it.get("direction", "unassigned"), id_sort_key(it)),
        )
    if how == "status":
        order = {s: i for i, s in enumerate(STATUSES)}
        return sorted(
            items,
            key=lambda it: (order.get(it.get("status", ""), 99), id_sort_key(it)),
        )
    return sorted(items, key=id_sort_key)


def is_duplicate(item: dict) -> bool:
    return item.get("kind") == "duplicate"


def actionable(items: list[dict]) -> list[dict]:
    return [it for it in items if not is_duplicate(it)]


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------


def normalize_status(value: str) -> str:
    value = (value or "").strip()
    if value in STATUSES:
        return value
    if value in LEGACY_STATUS_MAP:
        return LEGACY_STATUS_MAP[value]
    die(f"unknown status {value!r}; valid: {', '.join(STATUSES)}")


def validate_items(items: list[dict], meta: dict, strict: bool = True):
    errors, warnings = [], []
    ids = {it.get("id") for it in items}
    directions = meta.get("directions", {})
    patches = {str(k) for k in (meta.get("patches") or {})}

    for it in items:
        i = it.get("id", "?")
        if not it.get("id"):
            errors.append("item without id")
            continue
        if not it.get("title"):
            errors.append(f"{i}: missing title")
        if not it.get("status") in STATUSES:
            errors.append(f"{i}: bad status {it.get('status')!r}")
        if it.get("kind") not in KINDS:
            errors.append(f"{i}: bad kind {it.get('kind')!r}")
        if not it.get("direction"):
            errors.append(f"{i}: missing direction")
        elif it.get("direction") not in directions:
            errors.append(
                f"{i}: direction {it.get('direction')!r} not in meta.directions"
            )
        if not it.get("original"):
            errors.append(f"{i}: missing original text")
        if not it.get("source"):
            errors.append(f"{i}: missing source")
        elif it.get("source") not in SOURCES:
            warnings.append(f"{i}: source {it.get('source')!r} not in recommended list")

        if it.get("kind") in ("original", "duplicate"):
            if not it.get("patch"):
                warnings.append(f"{i}: original/duplicate item has no patch")
            elif patches and str(it.get("patch")) not in patches:
                warnings.append(
                    f"{i}: patch {it.get('patch')!r} not in meta.patches"
                )
            if not it.get("reviewer"):
                warnings.append(f"{i}: original item has no reviewer")

        if it.get("kind") == "derived":
            parent = it.get("parent")
            if not parent:
                errors.append(f"{i}: derived item needs parent")
            elif parent not in ids:
                errors.append(f"{i}: parent {parent} does not exist")

        if it.get("kind") == "duplicate":
            refs = it.get("duplicate_of") or []
            if isinstance(refs, str):
                refs = [refs]
            if not refs:
                errors.append(f"{i}: duplicate item needs duplicate_of")
            for ref in refs:
                if ref not in ids:
                    errors.append(f"{i}: duplicate_of {ref} does not exist")

        if it.get("status") != "pending":
            und = it.get("understanding") or ""
            if not und.strip():
                errors.append(f"{i}: status {it['status']} needs understanding")
            elif strict and not FILE_LINE_RE.search(und):
                warnings.append(
                    f"{i}: understanding has no file:line reference"
                )

        if it.get("status") in ("已审阅未落方案", "已定方案"):
            if not (it.get("conclusion") or "").strip():
                errors.append(f"{i}: {it['status']} needs conclusion")

        if it.get("status") == "已定方案":
            if not (it.get("plan") or "").strip():
                errors.append(f"{i}: 已定方案 needs plan")

    return errors, warnings


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------


def fence(text: str) -> str:
    text = (text or "").rstrip()
    longest = max((len(m.group(0)) for m in re.finditer(r"`+", text)), default=0)
    mark = "`" * max(3, longest + 1)
    return f"{mark}text\n{text}\n{mark}"


def md_cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def first_sentence(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    parts = re.split(r"(?<=[。；;!?])", text, maxsplit=1)
    return parts[0].strip()


def status_counts(items: list[dict]) -> dict:
    counts = {s: 0 for s in STATUSES}
    for it in items:
        if is_duplicate(it):
            continue
        counts[it.get("status", "pending")] = counts.get(it.get("status", "pending"), 0) + 1
    return counts


def direction_label(meta: dict, key: str) -> str:
    return (meta.get("directions") or {}).get(key, key)


def render_item_detail(it: dict, meta: dict) -> str:
    i = it.get("id", "?")
    title = it.get("title", "")
    lines = [f"### {i} · {title}", ""]
    lines.append(f"- patch: `{it.get('patch', '-')}`")
    lines.append(f"- status: **{it.get('status', 'pending')}**")
    lines.append(
        f"- direction: `{it.get('direction', 'unassigned')}` "
        f"({direction_label(meta, it.get('direction', 'unassigned'))})"
    )
    lines.append(f"- kind: `{it.get('kind', 'original')}`")
    if it.get("parent"):
        lines.append(f"- parent: `{it['parent']}`")
    if it.get("duplicate_of"):
        refs = it["duplicate_of"]
        if isinstance(refs, str):
            refs = [refs]
        lines.append("- duplicate of: " + ", ".join(f"`{r}`" for r in refs))
    if it.get("source"):
        lines.append(f"- source: `{it['source']}`")
    if it.get("reviewer"):
        lines.append(f"- reviewer: {it['reviewer']}")
    if it.get("uri"):
        lines.append(f"- uri: {it['uri']}")
    lines.append("")

    lines += ["#### 原文", "", fence(it.get("original", "")), ""]
    lines += ["#### AI 理解", "", (it.get("understanding") or "（待补）").strip(), ""]
    if it.get("conclusion"):
        lines += ["#### 结论", "", it["conclusion"].strip(), ""]
    if it.get("plan"):
        lines += ["#### 方案", "", it["plan"].strip(), ""]
    if it.get("notes"):
        lines += ["#### 备注", "", it["notes"].strip(), ""]
    return "\n".join(lines).rstrip() + "\n"


def render_views(setdir: Path, meta: dict, items: list[dict]):
    items = sort_items(items)
    counts = status_counts(items)
    dup_count = sum(1 for it in items if is_duplicate(it))
    series = meta.get("series", setdir.name)
    url = meta.get("url", "")

    out = [
        "<!-- generated by rt; do not edit; source: items/*.yaml -->",
        "",
        f"# Review Tracker — {series}",
        "",
        f"- source: {url}" if url else "- source: (not set)",
        f"- generated: {today()}",
        f"- items: {len(items)} (actionable {len(items) - dup_count}, duplicate {dup_count})",
        "",
        "## 进度",
        "",
        "| 状态 | 数量 | 说明 |",
        "|---|---:|---|",
    ]
    for s in STATUSES:
        out.append(f"| {s} | {counts.get(s, 0)} | {STATUS_INTENT.get(s, '')} |")
    out += ["", "## 索引", "",
            "| ID | Patch | 来源 | 标题 | 状态 | 方向 | 类型 | 父项 |",
            "|---|---|---|---|---|---|---|---|"]
    for it in items:
        parent = it.get("parent") or ""
        if not parent and it.get("duplicate_of"):
            refs = it["duplicate_of"]
            if isinstance(refs, str):
                refs = [refs]
            parent = "dup " + ",".join(refs)
        out.append(
            "| {id} | {patch} | {source} | {title} | {status} | {direction} | {kind} | {parent} |".format(
                id=it.get("id", "?"),
                patch=it.get("patch", "-"),
                source=it.get("source", "-"),
                title=md_cell(it.get("title", "")),
                status=it.get("status", "pending"),
                direction=it.get("direction", "unassigned"),
                kind=it.get("kind", "original"),
                parent=md_cell(parent),
            )
        )

    out += ["", "## 按方向聚类", ""]
    by_dir: dict[str, list[dict]] = {}
    for it in items:
        by_dir.setdefault(it.get("direction", "unassigned"), []).append(it)
    for key in (meta.get("directions") or {}):
        if key not in by_dir:
            continue
        group = by_dir[key]
        out.append(f"### {key} — {direction_label(meta, key)}（{len(group)}）")
        out.append("")
        for it in group:
            out.append(
                f"- `{it['id']}` [{it.get('status')}] {it.get('title', '')}"
            )
        out.append("")

    out += ["## 明细", ""]
    for it in items:
        out.append(render_item_detail(it, meta))
        out.append("")

    write_text_atomic(setdir / "TRACKER.md", "\n".join(out).rstrip() + "\n")

    # compact direction view
    by = [
        "<!-- generated by rt; do not edit -->",
        "",
        f"# Review by direction — {series}",
        "",
    ]
    for key, group in by_dir.items():
        if key not in (meta.get("directions") or {}) and key != "unassigned":
            continue
        by.append(f"## {key} — {direction_label(meta, key)}（{len(group)}）")
        by.append("")
        by += ["| ID | Patch | 来源 | 状态 | 标题 |", "|---|---|---|---|---|"]
        for it in group:
            by.append(
                f"| {it['id']} | {it.get('patch', '-')} | {it.get('source', '-')} | "
                f"{it.get('status')} | {md_cell(it.get('title', ''))} |"
            )
        by.append("")
    write_text_atomic(setdir / "BY_DIRECTION.md", "\n".join(by).rstrip() + "\n")


# ---------------------------------------------------------------------------
# sashiko import
# ---------------------------------------------------------------------------


def msg_text(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                return part.get_payload(decode=True).decode("utf-8", "replace")
        return ""
    return msg.get_payload(decode=True).decode("utf-8", "replace")


def parse_toc(body: str) -> list[dict]:
    toc = []
    started = False
    for line in body.splitlines():
        if "Sashiko AI review found" in line:
            started = True
            continue
        if not started:
            continue
        m = re.match(r"^- \[(Critical|High|Medium|Low)\] (.+)$", line)
        if m:
            toc.append({"severity": m.group(1), "title": re.sub(r"\s+", " ", m.group(2)).strip()})
            continue
        if toc and line.startswith("  ") and line.strip():
            toc[-1]["title"] = re.sub(
                r"\s+", " ", toc[-1]["title"] + " " + line.strip()
            ).strip()
            continue
        if toc and not line.strip():
            break
    return toc


def parse_blocks(body: str) -> list[dict]:
    lines = body.splitlines()
    blocks = []
    i = 0
    while i < len(lines):
        m = re.match(r"^\[Severity: (Critical|High|Medium|Low)\]$", lines[i])
        if not m:
            i += 1
            continue
        sev = m.group(1)
        start = i
        i += 1
        while i < len(lines):
            line = lines[i]
            if re.match(r"^\[Severity: ", line):
                break
            if (
                line.startswith("> ")
                or line == "[ ... ]"
                or line.startswith("--")
                or line.startswith("commit ")
                or line.startswith("diff --git")
                or line.startswith("index ")
            ):
                break
            i += 1
        text = "\n".join(lines[start:i]).strip()
        blocks.append({"severity": sev, "text": text})
    return blocks


def first_paragraph(text: str) -> str:
    body = re.sub(r"^\[Severity: [^\]]+\]\n", "", text)
    para = []
    for line in body.splitlines():
        if line.strip():
            para.append(line.strip())
        elif para:
            break
    joined = re.sub(r"\s+", " ", " ".join(para)).strip()
    if "?" in joined:
        joined = joined.split("?", 1)[0] + "?"
    return joined


def patch_from_subject(subject: str):
    subject = re.sub(r"\s+", " ", subject or "")
    m = re.search(r"\[(?:RFC )?PATCH[^\]]*?(\d+)/(\d+)\]", subject)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def cmd_init(args):
    setdir = Path(args.dir).expanduser().resolve()
    (setdir / "items").mkdir(parents=True, exist_ok=True)
    (setdir / "raw").mkdir(parents=True, exist_ok=True)
    meta_path = setdir / "meta.yaml"
    if meta_path.exists() and not args.force:
        die(f"{meta_path} exists; use --force to overwrite")
    meta = {
        "series": args.series or setdir.name,
        "url": args.url or "",
        "reviewer": args.reviewer or "",
        "statuses": STATUSES,
        "kinds": KINDS,
        "sources": SOURCES,
        "directions": dict(DEFAULT_DIRECTIONS),
        "patches": {},
    }
    write_yaml(meta_path, meta)
    render_views(setdir, load_meta(setdir), [])
    print(f"initialized {setdir}")
    print(f"  meta:  {meta_path}")
    print(f"  items: {setdir / 'items'}")


def cmd_import_sashiko(args):
    setdir = find_set(args)
    meta = load_meta(setdir)
    mbox_path = Path(args.mbox).expanduser().resolve()
    if not mbox_path.is_file():
        die(f"mbox not found: {mbox_path}")
    map_data = {}
    if args.map:
        map_data = read_yaml(Path(args.map).expanduser().resolve())
    patch_map = map_data.get("patches", map_data)
    dir_map = map_data.get("directions", {}) or {}

    box = mailbox.mbox(str(mbox_path))
    # series title from the cover letter, if possible
    for msg in box:
        subj = re.sub(r"\s+", " ", msg.get("Subject", ""))
        if re.search(r"\[(?:RFC )?PATCH[^\]]*?0/\d+\]", subj):
            m = re.match(r"\[[^\]]+\]\s*(.*)", subj)
            if m and not meta.get("series"):
                meta["series"] = m.group(1).strip()
            break

    made = 0
    skipped = 0
    for msg in box:
        if "sashiko" not in (msg.get("From", "") or "").lower():
            continue
        patch, total = patch_from_subject(msg.get("Subject", ""))
        if patch is None:
            continue
        key = f"{patch}/{total}"
        body = msg_text(msg)
        (setdir / "raw").mkdir(exist_ok=True)
        (setdir / "raw" / f"sashiko_p{patch}.eml").write_bytes(msg.as_bytes())
        (setdir / "raw" / f"sashiko_p{patch}.txt").write_text(body, encoding="utf-8")

        toc = parse_toc(body)
        blocks = parse_blocks(body)
        meta.setdefault("sashiko", {})[key] = {"toc": toc}

        spec = patch_map.get(key, {})
        ids = spec.get("blocks") or []
        if not ids and len(blocks) == len(toc):
            ids = [f"P{patch}-{n}" for n in range(1, len(blocks) + 1)]
        if len(ids) != len(blocks):
            die(
                f"patch {key}: {len(blocks)} comment blocks but map has {len(ids)} ids; "
                f"pass --map with blocks: [{len(blocks)} ids]"
            )

        for n, (bid, block) in enumerate(zip(ids, blocks), 1):
            if item_path(setdir, bid).exists() and not args.force:
                print(f"skip existing {bid}")
                skipped += 1
                continue
            item = {
                "id": bid,
                "kind": "original",
                "source": "sashiko",
                "reviewer": "Sashiko AI",
                "patch": key,
                "title": first_paragraph(block["text"]),
                "status": "pending",
                "direction": dir_map.get(bid, spec.get("direction", "unassigned")),
                "uri": f"https://lore.kernel.org/all/{(msg.get('Message-ID') or '').strip('<>')}/",
                "original": block["text"],
                "understanding": "",
                "conclusion": "",
                "plan": "",
            }
            write_yaml(item_path(setdir, bid), item)
            made += 1

        for toc_idx, extra in (spec.get("toc_only") or {}).items():
            toc_idx = int(toc_idx)
            if toc_idx < 1 or toc_idx > len(toc):
                die(f"patch {key}: toc_only index {toc_idx} out of range")
            entry = toc[toc_idx - 1]
            eid = extra["id"] if isinstance(extra, dict) else extra
            if item_path(setdir, eid).exists() and not args.force:
                print(f"skip existing {eid}")
                skipped += 1
                continue
            understanding = (extra or {}).get("understanding", "") if isinstance(extra, dict) else ""
            conclusion = (extra or {}).get("conclusion", "") if isinstance(extra, dict) else ""
            if not conclusion and understanding:
                conclusion = first_sentence(understanding)
            item = {
                "id": eid,
                "kind": (extra or {}).get("kind", "duplicate") if isinstance(extra, dict) else "duplicate",
                "source": "sashiko",
                "reviewer": "Sashiko AI",
                "patch": key,
                "title": entry["title"],
                "status": "已审阅未落方案",
                "direction": (extra or {}).get("direction", "unassigned") if isinstance(extra, dict) else "unassigned",
                "uri": f"https://lore.kernel.org/all/{(msg.get('Message-ID') or '').strip('<>')}/",
                "original": (
                    f"[Severity: {entry['severity']}]\n{entry['title']}\n\n"
                    "(Sashiko 在 2/4 的 TOC 中重复列出该问题，未单独给出 comment block。)"
                ),
                "understanding": understanding,
                "conclusion": conclusion,
                "plan": "",
            }
            if isinstance(extra, dict):
                if extra.get("duplicate_of"):
                    item["duplicate_of"] = extra["duplicate_of"]
                if extra.get("notes"):
                    item["notes"] = extra["notes"]
            write_yaml(item_path(setdir, eid), item)
            made += 1

    write_yaml(setdir / "meta.yaml", meta)
    render_views(setdir, meta, load_items(setdir))
    print(f"imported {made}, skipped {skipped}; raw emails in {setdir / 'raw'}")


def cmd_import_generic(args):
    """Bulk import review comments from a YAML/JSON list (any source)."""
    setdir = find_set(args)
    meta = load_meta(setdir)
    raw = read_arg_text(args.file)
    if raw is None:
        die("--file is required (use - for stdin)")
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        die(f"bad YAML/JSON: {e}")
    entries = data.get("items", data) if isinstance(data, dict) else data
    if not isinstance(entries, list):
        die("input must be a list of items, or {items: [...]}")

    made = skipped = 0
    for ent in entries:
        if not isinstance(ent, dict):
            die("each entry must be a mapping")
        iid = ent.get("id")
        if not iid:
            die("each entry needs an id")
        path = item_path(setdir, iid)
        if path.exists() and not args.force:
            print(f"skip existing {iid}")
            skipped += 1
            continue
        item = {
            "id": iid,
            "kind": "original",
            "source": "other",
            "reviewer": "",
            "patch": "",
            "title": ent.get("title", ""),
            "status": "pending",
            "direction": "unassigned",
            "uri": "",
            "original": "",
            "understanding": "",
            "conclusion": "",
            "plan": "",
        }
        item.update(ent)
        item["status"] = normalize_status(item.get("status", "pending"))
        if not item.get("title"):
            item["title"] = first_paragraph(item.get("original", "")) or iid
        if not item.get("original"):
            die(f"{iid}: missing original")
        write_yaml(path, item)
        made += 1

    errors, warnings = validate_items(load_items(setdir), meta)
    for w in warnings:
        print(f"warn: {w}", file=sys.stderr)
    if errors and not args.force:
        die("imported, but the set is invalid:\n  " + "\n  ".join(errors))
    render_views(setdir, meta, load_items(setdir))
    print(f"imported {made}, skipped {skipped}")


def cmd_import_legacy(args):
    setdir = find_set(args)
    meta = load_meta(setdir)
    table = Path(args.table).expanduser().resolve()
    text = table.read_text(encoding="utf-8")
    extra_map = {}
    if args.status_map:
        extra_map = read_yaml(Path(args.status_map).expanduser().resolve()) or {}

    updated = 0
    unknown = []
    for line in text.splitlines():
        if not line.startswith("| P"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 6:
            continue
        item_id, patch, question, status_raw, conclusion, next_step = cols[:6]
        path = item_path(setdir, item_id)
        if not path.is_file():
            unknown.append(item_id)
            continue
        status_raw = status_raw.strip().strip("*").strip()
        status = extra_map.get(status_raw) or LEGACY_STATUS_MAP.get(status_raw)
        if not status:
            status = "pending"
            unknown.append(f"{item_id}:status:{status_raw}")
        item = read_yaml(path)
        item["understanding"] = conclusion
        item["status"] = status
        if status in ("已审阅未落方案", "已定方案"):
            item["conclusion"] = first_sentence(conclusion)
        if next_step:
            if status == "已定方案" and not item.get("plan"):
                item["plan"] = next_step
            else:
                item["notes"] = (
                    (item.get("notes") or "").rstrip() + "\n旧表下一步：" + next_step
                ).strip()
        note = f"迁移自旧表（原状态：{status_raw}）"
        item["notes"] = ((item.get("notes") or "").rstrip() + "\n" + note).strip()
        write_yaml(path, item)
        updated += 1

    render_views(setdir, meta, load_items(setdir))
    print(f"legacy table merged: {updated} items")
    if unknown:
        print("unmatched (manual check):", ", ".join(unknown), file=sys.stderr)


# ---------------------------------------------------------------------------
# item commands
# ---------------------------------------------------------------------------


def read_arg_text(path_or_dash: str | None) -> str | None:
    if path_or_dash is None:
        return None
    if path_or_dash == "-":
        return sys.stdin.read()
    try:
        return Path(path_or_dash).expanduser().read_text(encoding="utf-8")
    except OSError as e:
        die(f"cannot read {path_or_dash}: {e}")


def cmd_add(args):
    setdir = find_set(args)
    meta = load_meta(setdir)
    kind = args.kind
    if kind not in KINDS:
        die(f"bad kind {kind!r}; valid: {', '.join(KINDS)}")

    item_id = args.id
    if not item_id:
        if kind == "derived" and args.parent:
            n = 1
            while item_path(setdir, f"{args.parent}-{n}").exists():
                n += 1
            item_id = f"{args.parent}-{n}"
        else:
            die("--id is required for new/duplicate items")

    path = item_path(setdir, item_id)
    if path.exists() and not args.force:
        die(f"{item_id} already exists; use --force")

    original = read_arg_text(args.original_file)
    understanding = read_arg_text(args.understanding_file) or ""
    conclusion = read_arg_text(args.conclusion_file) or ""
    plan = read_arg_text(args.plan_file) or ""
    if args.conclusion is not None:
        conclusion = args.conclusion
    if args.plan is not None:
        plan = args.plan

    item = {
        "id": item_id,
        "kind": kind,
        "source": args.source,
        "reviewer": args.reviewer or "",
        "patch": args.patch or "",
        "title": args.title or first_paragraph(original or "") or item_id,
        "status": normalize_status(args.status),
        "direction": args.direction,
        "uri": args.uri or "",
        "original": original or "",
        "understanding": understanding,
        "conclusion": conclusion,
        "plan": plan,
    }
    if args.parent:
        item["parent"] = args.parent
    if args.duplicate_of:
        item["duplicate_of"] = args.duplicate_of
    if args.kind == "derived" and not args.patch:
        parent = find_item(setdir, args.parent)
        item["patch"] = parent.get("patch", "")
    if args.notes:
        item["notes"] = args.notes

    write_yaml(path, item)
    errors, warnings = validate_items(load_items(setdir), meta)
    if errors and not args.force:
        path.unlink()
        die("refusing invalid item:\n  " + "\n  ".join(errors))
    for w in warnings:
        print(f"warn: {w}", file=sys.stderr)
    render_views(setdir, meta, load_items(setdir))
    print(f"added {item_id} ({kind}, {item['status']})")


def find_item(setdir: Path, item_id: str) -> dict:
    path = item_path(setdir, item_id)
    if not path.is_file():
        die(f"no such item: {item_id}")
    return read_yaml(path)


def cmd_set(args):
    setdir = find_set(args)
    meta = load_meta(setdir)
    item = find_item(setdir, args.id)
    before = dict(item)

    if args.status:
        item["status"] = normalize_status(args.status)
    for field in (
        "direction",
        "title",
        "patch",
        "kind",
        "source",
        "parent",
        "reviewer",
        "uri",
    ):
        value = getattr(args, field)
        if value is not None:
            item[field] = value
    if args.duplicate_of is not None:
        item["duplicate_of"] = args.duplicate_of or []
    if args.conclusion is not None:
        item["conclusion"] = args.conclusion
    if args.plan is not None:
        item["plan"] = args.plan
    for field, arg in (
        ("understanding", args.understanding_file),
        ("conclusion", args.conclusion_file),
        ("plan", args.plan_file),
        ("original", args.original_file),
    ):
        value = read_arg_text(arg)
        if value is not None:
            item[field] = value
    if args.append_note:
        item["notes"] = ((item.get("notes") or "").rstrip() + "\n" + args.append_note).strip()

    changed = {k: (before.get(k), item.get(k)) for k in item if before.get(k) != item.get(k)}
    if not changed:
        print("no changes")
        return

    errors, warnings = validate_items(
        [item if it.get("id") == args.id else it for it in load_items(setdir)], meta
    )
    for w in warnings:
        print(f"warn: {w}", file=sys.stderr)
    if errors:
        print("validation errors:", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        if not args.force:
            die("not written; fix or pass --force")
    if args.dry_run:
        print(yaml.dump(item, Dumper=Dumper, allow_unicode=True, sort_keys=False, width=4096))
        return

    write_yaml(item_path(setdir, args.id), item)
    render_views(setdir, meta, load_items(setdir))
    print(f"updated {args.id}: " + ", ".join(sorted(changed)))


def cmd_show(args):
    setdir = find_set(args)
    item = find_item(setdir, args.id)
    if args.json:
        print(json.dumps(item, ensure_ascii=False, indent=2))
        return
    if args.raw:
        print(item.get("original", ""))
        return
    print(render_item_detail(item, load_meta(setdir)))


def filter_items(items: list[dict], args) -> list[dict]:
    out = items
    if args.status:
        wanted = set()
        for s in args.status:
            wanted.add(normalize_status(s))
        out = [it for it in out if it.get("status") in wanted]
    if args.patch:
        out = [it for it in out if str(it.get("patch")) in set(args.patch)]
    if args.direction:
        out = [it for it in out if it.get("direction") in set(args.direction)]
    if args.kind:
        out = [it for it in out if it.get("kind") in set(args.kind)]
    if getattr(args, "source", None):
        out = [it for it in out if it.get("source") in set(args.source)]
    if getattr(args, "reviewer", None):
        needle = args.reviewer.lower()
        out = [it for it in out if needle in (it.get("reviewer") or "").lower()]
    if args.parent:
        out = [it for it in out if it.get("parent") == args.parent]
    if args.match:
        needle = args.match.lower()
        out = [
            it
            for it in out
            if needle in json.dumps(it, ensure_ascii=False).lower()
        ]
    return out


def print_item_table(items: list[dict]):
    if not items:
        print("(none)")
        return
    rows = [("ID", "Patch", "Source", "Status", "Direction", "Title")]
    for it in items:
        rows.append(
            (
                it.get("id", "?"),
                it.get("patch", "-"),
                it.get("source", "-"),
                it.get("status", "pending"),
                it.get("direction", "unassigned"),
                it.get("title", ""),
            )
        )
    widths = [max(len(str(r[i])) for r in rows) for i in range(6)]
    for r in rows:
        print("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)).rstrip())


def cmd_ls(args):
    setdir = find_set(args)
    items = filter_items(load_items(setdir), args)
    items = sort_items(items, args.sort)
    if args.limit:
        items = items[: args.limit]
    if args.count:
        print(len(items))
        return
    if args.ids:
        for it in items:
            print(it["id"])
        return
    if args.json:
        keys = ("id", "patch", "source", "reviewer", "status", "direction", "kind", "parent", "title")
        print(json.dumps([{k: it.get(k, "") for k in keys} for it in items], ensure_ascii=False, indent=2))
        return
    print_item_table(items)


def cmd_stats(args):
    setdir = find_set(args)
    items = load_items(setdir)
    items = [it for it in items if args.include_duplicates or not is_duplicate(it)]
    counts = status_counts(items)
    by_patch: dict[str, dict] = {}
    by_dir: dict[str, dict] = {}
    by_source: dict[str, dict] = {}
    for it in items:
        by_patch.setdefault(str(it.get("patch", "-")), {s: 0 for s in STATUSES})
        by_patch[str(it.get("patch", "-"))][it.get("status", "pending")] = (
            by_patch[str(it.get("patch", "-"))].get(it.get("status", "pending"), 0) + 1
        )
        by_dir.setdefault(it.get("direction", "unassigned"), {s: 0 for s in STATUSES})
        by_dir[it.get("direction", "unassigned")][it.get("status", "pending")] = (
            by_dir[it.get("direction", "unassigned")].get(it.get("status", "pending"), 0) + 1
        )
        by_source.setdefault(it.get("source", "other"), {s: 0 for s in STATUSES})
        by_source[it.get("source", "other")][it.get("status", "pending")] = (
            by_source[it.get("source", "other")].get(it.get("status", "pending"), 0) + 1
        )

    if args.json:
        all_items = load_items(setdir)
        print(
            json.dumps(
                {
                    "total": len(items),
                    "items_total": len(all_items),
                    "duplicates": len(all_items) - len(items),
                    "status": counts,
                    "by_patch": by_patch,
                    "by_direction": by_dir,
                    "by_source": by_source,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    all_items = load_items(setdir)
    print(
        f"items: {len(all_items)} (counted {len(items)}"
        + (
            f", duplicate excluded {len(all_items) - len(items)}"
            if len(all_items) != len(items)
            else ""
        )
        + ")"
    )
    for s in STATUSES:
        print(f"  {s}: {counts.get(s, 0)}")
    print("by patch:")
    for patch in sorted(by_patch):
        print(f"  {patch}: " + ", ".join(f"{s}={n}" for s, n in by_patch[patch].items() if n))
    print("by direction:")
    for d in sorted(by_dir):
        print(f"  {d}: " + ", ".join(f"{s}={n}" for s, n in by_dir[d].items() if n))
    print("by source:")
    for src in sorted(by_source):
        print(f"  {src}: " + ", ".join(f"{s}={n}" for s, n in by_source[src].items() if n))


def cmd_pending(args):
    args.status = ["pending"]
    args.sort = "id"
    args.count = getattr(args, "count", False)
    args.ids = getattr(args, "ids", False)
    args.json = getattr(args, "json", False)
    args.limit = getattr(args, "limit", None)
    args.patch = getattr(args, "patch", None)
    args.direction = getattr(args, "direction", None)
    args.kind = getattr(args, "kind", None)
    args.source = getattr(args, "source", None)
    args.reviewer = getattr(args, "reviewer", None)
    args.parent = None
    args.match = None
    cmd_ls(args)


def cmd_todo(args):
    args.status = ["pending", "待决"]
    args.sort = "id"
    args.count = getattr(args, "count", False)
    args.ids = getattr(args, "ids", False)
    args.json = getattr(args, "json", False)
    args.limit = getattr(args, "limit", None)
    args.patch = getattr(args, "patch", None)
    args.direction = getattr(args, "direction", None)
    args.kind = getattr(args, "kind", None)
    args.source = getattr(args, "source", None)
    args.reviewer = getattr(args, "reviewer", None)
    args.parent = None
    args.match = None
    cmd_ls(args)


def cmd_validate(args):
    setdir = find_set(args)
    meta = load_meta(setdir)
    items = load_items(setdir)
    errors, warnings = validate_items(items, meta)
    for w in warnings:
        print(f"warn: {w}")
    for e in errors:
        print(f"error: {e}")
    print(f"{len(items)} items, {len(errors)} errors, {len(warnings)} warnings")
    if errors and not args.warn_only:
        raise SystemExit(1)


def cmd_render(args):
    setdir = find_set(args)
    meta = load_meta(setdir)
    items = load_items(setdir)
    render_views(setdir, meta, items)
    print(f"rendered {setdir / 'TRACKER.md'}")
    print(f"rendered {setdir / 'BY_DIRECTION.md'}")


# ---------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------


class StrictParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)


def build_parser():
    p = StrictParser(prog="rt", description="review comment tracker")
    p.add_argument("-d", "--dir", help="tracker set directory (default: auto-discover .review/*)")
    p.add_argument("--set", dest="set_name", help="set name when several .review/* exist")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=StrictParser)

    sp = sub.add_parser("init", help="create a new tracker set")
    sp.add_argument("dir")
    sp.add_argument("--series", default="")
    sp.add_argument("--url", default="")
    sp.add_argument("--reviewer", default="Sashiko AI")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("import-sashiko", help="import Sashiko review emails from an mbox")
    sp.add_argument("mbox")
    sp.add_argument("--map", help="YAML mapping patch -> block-order item ids")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_import_sashiko)

    sp = sub.add_parser(
        "import",
        aliases=["import-generic"],
        help="bulk import review comments from a YAML/JSON list (any source)",
    )
    sp.add_argument("file", help="YAML/JSON file, or - for stdin")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_import_generic)

    sp = sub.add_parser("import-legacy-table", help="merge an old Markdown status table by ID")
    sp.add_argument("table")
    sp.add_argument("--status-map", help="YAML: legacy status -> new status")
    sp.set_defaults(func=cmd_import_legacy)

    sp = sub.add_parser("add", help="add a derived/new/duplicate item")
    sp.add_argument("--id")
    sp.add_argument("--kind", required=True, choices=KINDS)
    sp.add_argument("--source", default="other", help="channel: sashiko/human/github/... (free string)")
    sp.add_argument("--reviewer", default="")
    sp.add_argument("--patch", default="")
    sp.add_argument("--title", default="")
    sp.add_argument("--status", default="pending")
    sp.add_argument("--direction", default="unassigned")
    sp.add_argument("--uri", default="")
    sp.add_argument("--parent")
    sp.add_argument("--duplicate-of", nargs="*")
    sp.add_argument("--original-file")
    sp.add_argument("--understanding-file")
    sp.add_argument("--conclusion")
    sp.add_argument("--conclusion-file")
    sp.add_argument("--plan")
    sp.add_argument("--plan-file")
    sp.add_argument("--notes")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("set", help="update one item")
    sp.add_argument("id")
    sp.add_argument("--status")
    sp.add_argument("--direction")
    sp.add_argument("--title")
    sp.add_argument("--patch")
    sp.add_argument("--kind", choices=KINDS)
    sp.add_argument("--source", help="channel: sashiko/human/github/... (free string)")
    sp.add_argument("--reviewer")
    sp.add_argument("--uri")
    sp.add_argument("--parent")
    sp.add_argument("--duplicate-of", nargs="*")
    sp.add_argument("--original-file")
    sp.add_argument("--understanding-file")
    sp.add_argument("--conclusion")
    sp.add_argument("--conclusion-file")
    sp.add_argument("--plan")
    sp.add_argument("--plan-file")
    sp.add_argument("--append-note")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(func=cmd_set)

    sp = sub.add_parser("show", help="show one item")
    sp.add_argument("id")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--raw", action="store_true")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("ls", help="list items with filters")
    sp.add_argument("--status", nargs="*")
    sp.add_argument("--patch", nargs="*")
    sp.add_argument("--direction", nargs="*")
    sp.add_argument("--kind", nargs="*")
    sp.add_argument("--source", nargs="*")
    sp.add_argument("--reviewer")
    sp.add_argument("--parent")
    sp.add_argument("--match")
    sp.add_argument("--sort", default="id", choices=["id", "status", "direction"])
    sp.add_argument("--limit", type=int)
    sp.add_argument("--count", action="store_true")
    sp.add_argument("--ids", action="store_true")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_ls)

    for name, func, hlp in (
        ("pending", cmd_pending, "list pending items, by patch/id"),
        ("todo", cmd_todo, "list pending + 待决 items, by patch/id"),
    ):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("--count", action="store_true")
        sp.add_argument("--ids", action="store_true")
        sp.add_argument("--json", action="store_true")
        sp.add_argument("--limit", type=int)
        sp.add_argument("--patch", nargs="*")
        sp.add_argument("--direction", nargs="*")
        sp.add_argument("--kind", nargs="*")
        sp.set_defaults(func=func)

    sp = sub.add_parser("stats", help="counts by status / patch / direction")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--include-duplicates", action="store_true")
    sp.set_defaults(func=cmd_stats)

    sp = sub.add_parser("validate", help="validate the whole set")
    sp.add_argument("--warn-only", action="store_true")
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("render", help="regenerate TRACKER.md and BY_DIRECTION.md")
    sp.set_defaults(func=cmd_render)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()

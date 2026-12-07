#!/usr/bin/env python3
"""一次性回填 opencode 历史会话标题。

背景：opencode 升级后，新建会话的标题会停留在默认值
"New session - <ISO 时间戳>"（fork 会带 "(fork #N)" 后缀）。
本脚本把这些默认标题替换为会话中第一条“真实用户文本”的截断版本，
规则与 session-titler 插件完全一致：

  1. 只处理标题匹配默认模式的会话，绝不覆盖已有/手动标题；
  2. 跳过 synthetic part 和其他插件注入的合成文本
     （例如 agreement-reminder 的 "## CRITICAL: AGENTS.md Compliance"）；
  3. 标题 = 首条真实用户文本，空白折叠为单空格，截断 60 字符；
  4. fork 会话保留 "(fork #N)" 后缀。

运行前自动备份数据库（SQLite 在线备份，WAL 安全），可与正在运行的
opencode 共存（带 busy_timeout，影响仅为短暂写锁）。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

DB_PATH = Path.home() / ".local" / "share" / "opencode" / "opencode.db"
MAX_TITLE_LEN = 60
FORK_SUFFIX_RE = re.compile(r" \(fork #\d+\)$")
DEFAULT_TITLE_RE = re.compile(
    r"^(?:New session|Child session) - \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z(?: \(fork #\d+\))?$"
)
# 与插件 index.ts 中的 SYNTHETIC_TEXT_PREFIXES 保持同步
SYNTHETIC_TEXT_PREFIXES = (
    "## CRITICAL: AGENTS.md Compliance",
    "Note: The user opened the file",
)


def sanitize_title(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip()[:MAX_TITLE_LEN].strip()


def extract_title_text(parts: list[dict]) -> str | None:
    for part in parts:
        if part.get("type") != "text" or part.get("synthetic"):
            continue
        text = part.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        if any(text.startswith(prefix) for prefix in SYNTHETIC_TEXT_PREFIXES):
            continue
        return text
    return None


def first_user_title(conn: sqlite3.Connection, session_id: str) -> str | None:
    """返回会话中第一条“真实用户消息”的文本。

    按消息时间顺序检查：跳过没有可用文本的消息（如纯附件消息、
    合成提醒消息），直到找到第一条可作标题的文本。
    """
    rows = conn.execute(
        """
        SELECT m.id, p.data
        FROM message m
        JOIN part p ON p.message_id = m.id
        WHERE m.session_id = ?
          AND json_extract(m.data, '$.role') = 'user'
        ORDER BY m.time_created, m.id, p.time_created, p.id
        LIMIT 1000
        """,
        (session_id,),
    )

    current_msg: str | None = None
    current_parts: list[dict] = []

    def finish(parts: list[dict]) -> str | None:
        text = extract_title_text(parts)
        return sanitize_title(text) if text else None

    for msg_id, data in rows:
        if msg_id != current_msg and current_parts:
            found = finish(current_parts)
            if found:
                return found
            current_parts = []
        current_msg = msg_id
        try:
            current_parts.append(json.loads(data))
        except json.JSONDecodeError:
            continue

    if current_parts:
        return finish(current_parts)
    return None


def backup_db(db_path: Path) -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(db_path.name + f".bak-session-titler-{stamp}")
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(backup_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return backup_path


def main() -> int:
    parser = argparse.ArgumentParser(description="回填 opencode 历史会话标题")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不写数据库")
    parser.add_argument("--db", type=Path, default=DB_PATH, help=f"数据库路径（默认 {DB_PATH}）")
    args = parser.parse_args()

    if not args.db.is_file():
        print(f"数据库不存在：{args.db}", file=sys.stderr)
        return 1

    if not args.dry_run:
        backup_path = backup_db(args.db)
        print(f"已备份数据库 -> {backup_path}")

    conn = sqlite3.connect(args.db, timeout=15)
    conn.execute("PRAGMA busy_timeout = 15000")
    try:
        targets = conn.execute(
            "SELECT id, title, time_created FROM session WHERE title LIKE 'New session - %' ORDER BY time_created"
        ).fetchall()
        print(f"默认标题会话总数：{len(targets)}")

        renamed: list[tuple[str, str, str]] = []
        skipped: list[tuple[str, str]] = []
        for session_id, title, _ in targets:
            text_title = first_user_title(conn, session_id)
            if not text_title:
                skipped.append((session_id, title))
                continue
            fork_suffix = FORK_SUFFIX_RE.search(title)
            next_title = text_title + (fork_suffix.group(0) if fork_suffix else "")
            if next_title == title:
                skipped.append((session_id, title))
                continue
            renamed.append((session_id, title, next_title))

        print(f"可回填：{len(renamed)}，跳过（无可用用户文本）：{len(skipped)}")

        if args.dry_run:
            for session_id, old, new in renamed[:30]:
                print(f"  [dry-run] {session_id}\n     旧：{old}\n     新：{new}")
            if len(renamed) > 30:
                print(f"  ... 其余 {len(renamed) - 30} 条省略")
            for session_id, old in skipped[:10]:
                print(f"  [跳过] {session_id} {old}")
            return 0

        conn.execute("BEGIN IMMEDIATE")
        applied = 0
        for session_id, old, new in renamed:
            cur = conn.execute(
                "UPDATE session SET title = ? WHERE id = ? AND title = ?",
                (new, session_id, old),
            )
            applied += cur.rowcount
        conn.commit()
        print(f"已更新：{applied}/{len(renamed)}")
        for session_id, old, new in renamed[:20]:
            print(f"  {session_id}\n     旧：{old}\n     新：{new}")
        if len(renamed) > 20:
            print(f"  ... 其余 {len(renamed) - 20} 条省略")
        for session_id, old in skipped[:10]:
            print(f"  [跳过] {session_id} {old}")
        if len(skipped) > 10:
            print(f"  ... 其余跳过 {len(skipped) - 10} 条省略")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())

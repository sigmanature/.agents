#!/usr/bin/env python3
"""comment-polish pack handler: before 阶段改写新增/变化的 C 注释。

引擎按 stage/tool/selector 选中本包后调用 mutate(args, pack, ctx);
返回需要覆盖的工具参数, 没有改写时返回 None (fail-open)。
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import polish  # noqa: E402


def mutate(args: dict, pack: dict, ctx: dict) -> dict | None:
    tool = str(ctx.get("tool") or "")
    if tool == "edit":
        key = "newString"
        new_text = str(args.get("newString") or "")
        old_text = str(args.get("oldString") or "")
    elif tool == "write":
        key = "content"
        new_text = str(args.get("content") or "")
        old_text = ""
    else:
        return None

    file_path = str(args.get("filePath") or args.get("path") or "")
    if Path(file_path).suffix.lower() not in polish.ALLOW_EXT:
        return None

    polished = polish.rewrite(
        new_text, old_text, file_path,
        rule_text=pack.get("rule_text"),
        timeout=pack.get("timeout") or None,
    )
    if polished and polished != new_text:
        return {key: polished}
    return None

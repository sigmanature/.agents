#!/usr/bin/env python3
"""chat.message hook helper for opencode hot-hook-shim.

Reads HOT_HOOK_PARTS (JSON array of message parts). When the user message
contains image FilePart(s), asks the vision model vision model to produce OCR
text + description + an ASCII-art sketch, then replaces those image parts
with text parts. Prints a JSON mutation {"parts": [...]} to stdout, or
nothing when there is no image / recognition failed (original behavior kept).
"""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import internal_vision_server as vision  # noqa: E402  (reuse _understand etc.)

LOG_PATH = Path(__file__).resolve().parent / "vision_hook.log"
HOOK_LAYER_LOG = Path(__file__).resolve().parent.parent / "hooks" / "hook-layer.log"

PROMPT = (
    "请用中文分析这张图片，并严格按照以下三部分输出（使用 Markdown）：\n"
    "1.【文字识别 OCR】逐字转录图中所有文字，保持原有排版顺序；没有文字则写“无”。\n"
    "2.【内容描述】用 3-5 句话概括图片的主体、布局与用途。\n"
    "3.【字符画】用字符画（ASCII art）粗略画出图片的整体结构：用字符表示边框、"
    "文字块、图形、箭头、数据条等主要元素的位置和形状。字符画必须放在 ```text "
    "代码块内，宽度不超过 60 个字符，只需表达大致结构与布局，不追求细节。\n"
)

_MIME_SUFFIX = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
}


def _log(message: str) -> None:
    line = f"[{datetime.now(timezone.utc).isoformat()}][script:internal_vision_hook] {message}\n"
    for log_path in (LOG_PATH, HOOK_LAYER_LOG):
        try:
            with log_path.open("a") as handle:
                handle.write(line)
        except OSError:
            pass


def _resolve_image_path(part: dict[str, Any]) -> Path | None:
    """Resolve the image bytes behind a FilePart to a local path."""
    url = part.get("url") or ""
    if url.startswith("data:"):
        try:
            mime, marker, encoded = url[5:].partition(";base64,")
            if not marker:
                raise ValueError("unsupported data URL")
            suffix = _MIME_SUFFIX.get(mime, ".png")
            fd, tmp = tempfile.mkstemp(prefix="opencode_vision_", suffix=suffix)
            with os.fdopen(fd, "wb") as handle:
                encoded = encoded.strip()
                encoded += "=" * (-len(encoded) % 4)
                handle.write(base64.b64decode(encoded, validate=True))
            return Path(tmp)
        except Exception as error:  # noqa: BLE001
            _log(f"failed to decode data url: {error}")
            return None
    if url.startswith("file://"):
        url = url[len("file://"):]
    candidate = Path(url or "").expanduser()
    if candidate.is_file():
        return candidate
    source = part.get("source") or {}
    source_path = Path(str(source.get("path") or "")).expanduser()
    if source_path.is_file():
        return source_path
    return None


def _replacement_text(part: dict[str, Any], path: Path, result: dict[str, Any]) -> str:
    name = part.get("filename") or path.name
    return (
        "【用户消息中的图片已由识图模型自动识别】\n"
        f"图片来源: {name} | 识别模型: {result.get('model', '?')}\n\n"
        f"{result['answer']}"
    )


def _failure_part(part: dict[str, Any], reason: str) -> dict[str, Any]:
    name = part.get("filename") or "clipboard image"
    return {
        "id": part.get("id"),
        "sessionID": part.get("sessionID"),
        "messageID": part.get("messageID"),
        "type": "text",
        "text": (
            "【图片识别失败】\n"
            f"图片来源: {name}\n"
            "识图 hook 已将无法解码的图片替换为这段提示，避免 OpenCode 再次解析坏图片。\n"
            f"原因: {reason}"
        ),
    }


def main() -> None:
    raw = os.environ.get("HOT_HOOK_PARTS_FILE") or os.environ.get("HOT_HOOK_PARTS", "")
    if not raw:
        return
    parts_file = os.environ.get("HOT_HOOK_PARTS_FILE")
    if parts_file:
        try:
            raw = Path(parts_file).read_text()
        except OSError as error:
            _log(f"cannot read parts file {parts_file}: {error}")
            return
    try:
        parts = json.loads(raw)
    except json.JSONDecodeError as error:
        _log(f"bad HOT_HOOK_PARTS: {error}")
        return
    if not isinstance(parts, list):
        return

    image_indexes = [
        i for i, part in enumerate(parts)
        if isinstance(part, dict)
        and part.get("type") == "file"
        and str(part.get("mime", "")).startswith("image/")
    ]
    if not image_indexes:
        return

    changed = False
    for index in image_indexes:
        part = parts[index]
        path = _resolve_image_path(part)
        if path is None:
            parts[index] = _failure_part(part, "无法解析图片路径或 data URL")
            changed = True
            _log(f"cannot resolve image for part {part.get('id', '?')}, replaced with failure text")
            continue
        try:
            result = vision._understand(str(path), PROMPT)
        except Exception as error:  # noqa: BLE001
            _log(f"vision failed for {path}: {error}")
            parts[index] = _failure_part(part, str(error))
            changed = True
            continue
        finally:
            if path.is_file() and str(path.name).startswith("opencode_vision_"):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

        parts[index] = {
            "id": part.get("id"),
            "sessionID": part.get("sessionID"),
            "messageID": part.get("messageID"),
            "type": "text",
            "text": _replacement_text(part, path, result),
        }
        changed = True
        _log(f"recognized {path.name} ({result.get('model', '?')})")

    if changed:
        print(json.dumps({"parts": parts}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

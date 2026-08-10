#!/usr/bin/env python3
"""Stdio MCP server giving opencode (which has no vision) image understanding
through Internal's pa/gpt-5.6-luna multimodal endpoint."""

from __future__ import annotations

import base64
import json
import os
import threading
from io import BytesIO
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from openai import OpenAI
from PIL import Image

DEFAULT_BASE_URL = "http://internal-gateway.invalid/v1"
DEFAULT_MODEL = "ppio/pa/gpt-5.6-luna"
AUTH_FILE = Path.home() / ".local" / "share" / "opencode" / "auth.json"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 4096
TIMEOUT_SECONDS = 180.0

mcp = FastMCP("internal-vision")
_vision_lock = threading.Lock()


def _api_key() -> str:
    env_key = os.getenv("INTERNAL_VISION_API_KEY") or os.getenv("MY_GATEWAY_API_KEY")
    if env_key:
        return env_key
    try:
        auth = json.loads(AUTH_FILE.read_text())
        key = auth.get("Internal-DS", {}).get("key")
        if key:
            return key
    except (OSError, json.JSONDecodeError):
        pass
    raise RuntimeError(
        "No API key found. Set INTERNAL_VISION_API_KEY or create Internal-DS entry in "
        f"{AUTH_FILE}."
    )


def _base_url() -> str:
    return os.getenv("INTERNAL_VISION_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def _model() -> str:
    return os.getenv("INTERNAL_VISION_MODEL", DEFAULT_MODEL).strip()


def _load_image_bytes(image_path: str) -> bytes:
    raw = image_path.strip()
    if not raw:
        raise ValueError("image_path must not be empty.")
    if raw.startswith(("http://", "https://")):
        raise ValueError("image_path must be a local file path; URL inputs are not supported.")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ValueError(f"Image file not found: {path}")
    data = path.read_bytes()
    if not data:
        raise ValueError(f"Image file is empty: {path}")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"Image too large: {len(data)} bytes (limit {MAX_IMAGE_BYTES}).")
    return data


def _resize_if_needed(data: bytes) -> bytes:
    try:
        with Image.open(BytesIO(data)) as image:
            image = image.convert("RGB")
            if max(image.size) <= MAX_IMAGE_PIXELS:
                return data
            ratio = MAX_IMAGE_PIXELS / max(image.size)
            image = image.resize(
                (max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
                Image.LANCZOS,
            )
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=85)
            return buffer.getvalue()
    except Exception as error:
        raise ValueError(f"Unreadable image file: {error}") from error


def _data_url(data: bytes, mime_type: str) -> str:
    return f"data:{mime_type};base64,{base64.b64encode(data).decode()}"


def _mime_of(path: Path, data: bytes) -> str:
    suffix = path.suffix.lower()
    if suffix == ".jpg" or suffix == ".jpeg":
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    if suffix == ".gif":
        return "image/gif"
    return "image/png"


DEFAULT_PROMPT = "请用中文详细描述这张图片的内容，包括主体、文字、布局等所有可见信息。"


def _understand(image_path: str, prompt: str) -> dict[str, Any]:
    raw_prompt = (prompt or DEFAULT_PROMPT).strip()
    if len(raw_prompt) > 4000:
        raise ValueError("prompt must not exceed 4000 characters.")

    path = Path(image_path.strip()).expanduser()
    data = _load_image_bytes(image_path)
    data = _resize_if_needed(data)
    mime_type = _mime_of(path, data)

    if not _vision_lock.acquire(timeout=5):
        raise RuntimeError("Another Internal vision request is active. Retry shortly.")
    try:
        client = OpenAI(
            api_key=_api_key(),
            base_url=_base_url(),
            timeout=TIMEOUT_SECONDS,
            max_retries=0,
        )
        completion = client.chat.completions.create(
            model=_model(),
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": raw_prompt},
                        {"type": "image_url", "image_url": {"url": _data_url(data, mime_type)}},
                    ],
                }
            ],
            max_tokens=2000,
        )
    finally:
        _vision_lock.release()

    answer = completion.choices[0].message.content or ""
    with Image.open(BytesIO(data)) as image:
        width, height = image.size
    return {
        "answer": answer,
        "model": _model(),
        "image_path": str(path),
        "image_width": width,
        "image_height": height,
        "image_bytes": len(data),
    }


@mcp.tool(
    name="internal_vision_status",
    description="Report Internal vision MCP readiness without sending a billable request.",
)
def internal_vision_status() -> dict[str, Any]:
    key_ready = True
    try:
        _api_key()
    except RuntimeError:
        key_ready = False
    return {
        "ready": key_ready,
        "api_key_configured": key_ready,
        "base_url": _base_url(),
        "model": _model(),
        "max_image_bytes": MAX_IMAGE_BYTES,
        "max_image_pixels": MAX_IMAGE_PIXELS,
        "timeout_seconds": TIMEOUT_SECONDS,
    }


@mcp.tool(
    name="internal_understand_image",
    description=(
        "Understand the content of a local image file via Internal's gpt-5.6-luna "
        "multimodal model and return a textual answer. Use this whenever you "
        "need to 'see' an image: describe content, read text/OCR, analyze a "
        "screenshot, diagram, or photo."
    ),
)
def internal_understand_image(image_path: str, prompt: str = "") -> dict[str, Any]:
    return _understand(image_path=image_path, prompt=prompt)


if __name__ == "__main__":
    mcp.run(transport="stdio")

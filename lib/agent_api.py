#!/usr/bin/env python3
"""Model endpoint and credential resolution for the review/polish hooks.

Priority for every value:
  1. caller-specific environment variable
  2. ~/.config/agents/model-api.json  (local machine config, never committed)
  3. public vendor default

The repository therefore contains no hardcoded model endpoint hostnames or provider IDs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

HOME = Path.home()
CONFIG_FILE = HOME / ".config" / "agents" / "model-api.json"
AUTH_FILE = HOME / ".local" / "share" / "opencode" / "auth.json"

PUBLIC_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
PUBLIC_OPENAI_BASE_URL = "https://api.openai.com/v1"


def _config() -> dict:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def gemini_url(env_var: str) -> str:
    """Gemini generateContent URL, with a {model} placeholder."""
    return os.environ.get(env_var) or str(_config().get("gemini_url") or PUBLIC_GEMINI_URL)


def openai_base_url(env_var: str) -> str:
    """OpenAI-compatible base URL."""
    return os.environ.get(env_var) or str(_config().get("openai_base_url") or PUBLIC_OPENAI_BASE_URL)


def model_id(env_var: str, default: str) -> str:
    return os.environ.get(env_var) or str(_config().get(f"{env_var.lower()}_default") or default)


def value(key: str, default: str = "") -> str:
    """Generic string value from the local config."""
    return str(_config().get(key) or default)


def values(key: str) -> list[str]:
    """Generic string-list value from the local config."""
    data = _config().get(key)
    return [str(item) for item in data] if isinstance(data, list) else []


def auth_key(env_vars: tuple[str, ...], kind: str) -> str:
    """API key from the first non-empty env var, else the configured auth provider.

    `kind` selects `<kind>_auth_provider` in model-api.json, whose value is a
    provider name in the OpenCode auth file.
    """
    for name in env_vars:
        value = os.environ.get(name)
        if value:
            return value

    configured_env = str(_config().get("api_key_env") or "")
    if configured_env:
        value = os.environ.get(configured_env)
        if value:
            return value

    provider = str(_config().get(f"{kind}_auth_provider") or "")
    if provider:
        try:
            data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
            key = data.get(provider, {}).get("key")
            if key:
                return str(key)
        except (OSError, json.JSONDecodeError):
            pass

    raise RuntimeError(
        "model API key is not configured: set "
        + "/".join(env_vars)
        + f" or add {kind}_auth_provider to {CONFIG_FILE}"
    )

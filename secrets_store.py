#!/usr/bin/env python3
"""Persist runtime secrets (LLM API keys) outside git.

Keys are stored in config/secrets.json (gitignored). Environment variables
still win when set — useful for Docker / CI. The Settings UI writes here so
HR never has to edit .env by hand.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

BASE = Path(__file__).parent
SECRETS_PATH = BASE / "config" / "secrets.json"

# Keys the Settings UI is allowed to read/write (never expose raw values in GET
# responses — only masked previews + "configured" flags).
SECRET_FIELDS = (
    "GROQ_API_KEY",
    "GROQ_API_KEYS",
    "CEREBRAS_API_KEY",
    "CEREBRAS_API_KEYS",
    "NVIDIA_API_KEY",
    "NVIDIA_API_KEYS",
)

_lock = threading.Lock()


def _read_file() -> dict:
    if not SECRETS_PATH.exists():
        return {}
    try:
        data = json.loads(SECRETS_PATH.read_text())
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def load_secrets_into_environ() -> None:
    """Apply saved secrets to os.environ if the env var is not already set."""
    data = _read_file()
    for key in SECRET_FIELDS:
        val = data.get(key)
        if val and not os.environ.get(key):
            os.environ[key] = str(val).strip()


def get_secret(key: str) -> str:
    if key in os.environ and os.environ[key]:
        return os.environ[key]
    return str(_read_file().get(key) or "")


def save_secrets(updates: dict) -> dict:
    """Merge updates into secrets.json and os.environ. Empty string clears."""
    with _lock:
        data = _read_file()
        for key in SECRET_FIELDS:
            if key not in updates:
                continue
            val = updates[key]
            if val is None:
                continue
            val = str(val).strip()
            if val:
                data[key] = val
                os.environ[key] = val
            else:
                data.pop(key, None)
                os.environ.pop(key, None)
        SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SECRETS_PATH.write_text(json.dumps(data, indent=2) + "\n")
    return status_payload()


def _mask(val: str) -> str:
    if not val:
        return ""
    if len(val) <= 8:
        return "••••" + val[-2:]
    return val[:4] + "••••" + val[-4:]


def status_payload() -> dict:
    """Safe-for-UI summary of which providers are ready."""
    providers = {}
    for name, single, pool in (
        ("groq", "GROQ_API_KEY", "GROQ_API_KEYS"),
        ("cerebras", "CEREBRAS_API_KEY", "CEREBRAS_API_KEYS"),
        ("nvidia", "NVIDIA_API_KEY", "NVIDIA_API_KEYS"),
    ):
        raw = get_secret(pool) or get_secret(single)
        keys = [k.strip() for k in raw.split(",") if k.strip()] if raw else []
        providers[name] = {
            "configured": bool(keys),
            "key_count": len(keys),
            "preview": _mask(keys[0]) if keys else "",
        }
    ready = any(p["configured"] for p in providers.values())
    return {"ready": ready, "providers": providers}

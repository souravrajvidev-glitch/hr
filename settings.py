#!/usr/bin/env python3
"""Company-agnostic org / product settings.

Any HR team can brand the portal by editing config/org.json or setting env vars.
Nothing here is tied to a specific employer.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

BASE = Path(__file__).parent
ORG_CONFIG_PATH = BASE / "config" / "org.json"

# Defaults are generic — override via config/org.json or environment.
_DEFAULTS = {
    "product_name": "OpenHire",
    "org_name": "Your Company",
    "org_short_name": "Company",
    "logo_letter": "O",
    "tagline": "Applicant Tracking & AI Resume Screening",
    "careers_blurb": "Explore open roles and apply with your résumé.",
    "support_email": "",
    "default_location_city": "",
}


def _from_env(key: str) -> str | None:
    env_key = f"OPENHIRE_{key.upper()}"
    val = os.environ.get(env_key)
    return val if val not in (None, "") else None


@lru_cache(maxsize=1)
def load_org() -> dict:
    data = dict(_DEFAULTS)
    if ORG_CONFIG_PATH.exists():
        try:
            file_data = json.loads(ORG_CONFIG_PATH.read_text())
            if isinstance(file_data, dict):
                data.update({k: v for k, v in file_data.items() if v not in (None, "")})
        except (json.JSONDecodeError, OSError):
            pass
    for key in _DEFAULTS:
        env_val = _from_env(key)
        if env_val is not None:
            data[key] = env_val
    # Derive logo letter if still blank
    if not data.get("logo_letter"):
        name = data.get("org_short_name") or data.get("product_name") or "O"
        data["logo_letter"] = name.strip()[:1].upper() or "O"
    return data


def reload_org() -> dict:
    load_org.cache_clear()
    return load_org()

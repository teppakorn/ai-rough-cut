"""
Clearbit Logo provider — fetches company logos by domain.

Free, no API key. URL pattern: https://logo.clearbit.com/<domain>
We guess the domain from the entity name.
"""
from __future__ import annotations

import re
from pathlib import Path

import requests


def _guess_domain(name: str) -> str:
    """Heuristic: lowercase, no spaces, append .com"""
    base = re.sub(r"[^a-zA-Z0-9]", "", name).lower()
    return f"{base}.com" if base else ""


def fetch(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    domain = _guess_domain(entity_text)
    if not domain:
        return None

    url = f"https://logo.clearbit.com/{domain}?size=512"
    try:
        r = requests.get(url, timeout=10)
        if r.status_code != 200 or len(r.content) < 500:
            return None
        if not r.headers.get("content-type", "").startswith("image/"):
            return None
        out_path.write_bytes(r.content)
        return {
            "path": str(out_path),
            "license": "Clearbit Logo API (free for use)",
            "attribution": f"Logo via Clearbit ({domain})",
        }
    except Exception:
        return None

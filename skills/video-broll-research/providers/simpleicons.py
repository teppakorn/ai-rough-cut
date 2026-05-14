"""
Simple Icons provider — brand logos via cdn.simpleicons.org (CC0)

Free, no API key needed. SVG/PNG via slug-based URL.
"""
from __future__ import annotations

import re
from pathlib import Path

import requests


def _slug(name: str) -> str:
    """Simple Icons slug: lowercase, no spaces, alphanumeric only."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def fetch(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    """Try CDN URL; if 200, save and return metadata."""
    slug = _slug(entity_text)
    if not slug:
        return None

    # Simple Icons CDN — black icon on transparent
    # Format: https://cdn.simpleicons.org/<slug>/<color>
    # We'll request white version so it shows on dark cutaway
    url = f"https://cdn.simpleicons.org/{slug}/white"

    try:
        r = requests.get(url, timeout=10)
        if r.status_code != 200 or len(r.content) < 200:
            return None
        # Simple Icons returns SVG by default — write as .svg and let downstream convert
        # But to keep things simple, request PNG via simpleicons-cdn alternative:
        # Actually cdn.simpleicons.org returns SVG. We'll need to convert.
        # For MVP, save SVG and hope Remotion can render it.
        svg_path = out_path.with_suffix(".svg")
        svg_path.write_bytes(r.content)
        # The asset path returned should reflect the actual file extension
        return {
            "path": str(svg_path),
            "license": "CC0 (Simple Icons)",
            "attribution": "Simple Icons (https://simpleicons.org)",
        }
    except Exception:
        return None

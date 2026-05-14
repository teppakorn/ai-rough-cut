"""
Pexels provider — requires PEXELS_API_KEY env var.

Free tier: 200 requests/hour. Photos are Pexels licensed (free for any use).
"""
from __future__ import annotations

import os
from pathlib import Path

import requests


def fetch(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    query = visual_hint or entity_text
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "per_page": 1, "orientation": "square"},
            headers={"Authorization": key},
            timeout=10,
        )
        if r.status_code != 200:
            return None
        photos = r.json().get("photos", [])
        if not photos:
            return None
        photo = photos[0]
        img_url = photo["src"]["large"]
        ir = requests.get(img_url, timeout=20)
        if ir.status_code != 200:
            return None
        out_path.write_bytes(ir.content)
        return {
            "path": str(out_path),
            "license": "Pexels License (free for use)",
            "attribution": f"Photo by {photo['photographer']} on Pexels",
        }
    except Exception:
        return None

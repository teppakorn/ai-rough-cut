"""
Unsplash provider — requires UNSPLASH_ACCESS_KEY env var.

Free tier: 50 requests/hour. Photos are CC-like (free for any use including commercial).
"""
from __future__ import annotations

import os
from pathlib import Path

import requests


def _search_and_download(query: str, out_path: Path) -> dict | None:
    key = os.environ.get("UNSPLASH_ACCESS_KEY")
    if not key:
        return None
    try:
        r = requests.get(
            "https://api.unsplash.com/search/photos",
            params={"query": query, "per_page": 1, "orientation": "squarish"},
            headers={"Authorization": f"Client-ID {key}"},
            timeout=10,
        )
        if r.status_code != 200:
            return None
        results = r.json().get("results", [])
        if not results:
            return None
        photo = results[0]
        img_url = photo["urls"]["regular"]
        ir = requests.get(img_url, timeout=20)
        if ir.status_code != 200:
            return None
        out_path.write_bytes(ir.content)
        return {
            "path": str(out_path),
            "license": "Unsplash License (free for use)",
            "attribution": f"Photo by {photo['user']['name']} on Unsplash",
        }
    except Exception:
        return None


def fetch(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    query = visual_hint or entity_text
    return _search_and_download(query, out_path)


def fetch_landmark(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    # boost the query toward landmark / place imagery
    query = f"{entity_text} landmark" if "landmark" not in (visual_hint or "") else (visual_hint or entity_text)
    return _search_and_download(query, out_path)

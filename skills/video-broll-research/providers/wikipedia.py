"""
Wikipedia provider — fetch the lead image (infobox image) for a Wikipedia article.

Uses the REST summary API: https://en.wikipedia.org/api/rest_v1/page/summary/<title>
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import requests


WIKIPEDIA_USER_AGENT = "ai-rough-cut-video/0.1 (https://github.com/your-org/claude-plugin-ai-rough-cut-video)"


def _summary_url(lang: str, title: str) -> str:
    return f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title)}"


def fetch_lead_image(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    headers = {"User-Agent": WIKIPEDIA_USER_AGENT}

    # try English first, then Thai
    for lang in ("en", "th"):
        try:
            url = _summary_url(lang, entity_text)
            r = requests.get(url, headers=headers, timeout=10)
            if r.status_code != 200:
                continue
            data = r.json()
            if data.get("type") == "disambiguation":
                continue
            thumb = data.get("originalimage") or data.get("thumbnail")
            if not thumb or "source" not in thumb:
                continue
            img_url = thumb["source"]
            img_r = requests.get(img_url, headers=headers, timeout=10)
            if img_r.status_code != 200 or len(img_r.content) < 1000:
                continue
            out_path.write_bytes(img_r.content)
            return {
                "path": str(out_path),
                "license": "Wikipedia (check attribution)",
                "attribution": f"Wikipedia: {data.get('title', entity_text)} ({lang})",
            }
        except Exception:
            continue
    return None


def fetch(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    """Alias for compatibility."""
    return fetch_lead_image(entity_text, visual_hint, out_path)

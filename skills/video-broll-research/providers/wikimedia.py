"""
Wikimedia Commons provider — search Commons for images.

Uses MediaWiki API for image search.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import requests


USER_AGENT = "ai-rough-cut-video/0.1 (https://github.com/your-org/claude-plugin-ai-rough-cut-video)"


def fetch(entity_text: str, visual_hint: str, out_path: Path) -> dict | None:
    """Search Wikimedia Commons for image and download first result."""
    headers = {"User-Agent": USER_AGENT}

    # Search Commons via MediaWiki API
    search_url = (
        "https://commons.wikimedia.org/w/api.php"
        "?action=query"
        "&format=json"
        "&list=search"
        "&srnamespace=6"  # File namespace
        f"&srsearch={quote(entity_text)}"
        "&srlimit=5"
    )
    try:
        r = requests.get(search_url, headers=headers, timeout=10)
        if r.status_code != 200:
            return None
        results = r.json().get("query", {}).get("search", [])
        if not results:
            return None

        # try each result until one works
        for result in results:
            file_title = result["title"]  # like "File:OpenAI Logo.svg"
            # fetch file info to get direct URL
            info_url = (
                "https://commons.wikimedia.org/w/api.php"
                "?action=query"
                "&format=json"
                "&prop=imageinfo"
                "&iiprop=url|extmetadata"
                f"&titles={quote(file_title)}"
            )
            ir = requests.get(info_url, headers=headers, timeout=10)
            if ir.status_code != 200:
                continue
            pages = ir.json().get("query", {}).get("pages", {})
            for _, page in pages.items():
                infos = page.get("imageinfo", [])
                if not infos:
                    continue
                img_url = infos[0].get("url")
                if not img_url:
                    continue
                # Skip SVGs in MVP (Remotion may have trouble); accept all for now
                img_r = requests.get(img_url, headers=headers, timeout=20)
                if img_r.status_code != 200 or len(img_r.content) < 1000:
                    continue
                # detect file type from content-type
                ct = img_r.headers.get("content-type", "")
                ext = ".png"
                if "svg" in ct: ext = ".svg"
                elif "jpeg" in ct or "jpg" in ct: ext = ".jpg"
                actual = out_path.with_suffix(ext)
                actual.write_bytes(img_r.content)
                metadata = infos[0].get("extmetadata", {})
                license_short = metadata.get("LicenseShortName", {}).get("value", "Wikimedia Commons")
                artist = metadata.get("Artist", {}).get("value", "")
                return {
                    "path": str(actual),
                    "license": license_short,
                    "attribution": f"Wikimedia Commons / {artist}" if artist else "Wikimedia Commons",
                }
    except Exception:
        return None
    return None

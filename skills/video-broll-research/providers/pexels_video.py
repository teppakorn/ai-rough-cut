"""
Pexels Videos provider — fetches stock video clips for concept b-roll.

Requires PEXELS_API_KEY. Picks the largest <= 720p HD portrait/square file.
"""
from __future__ import annotations

import os
from pathlib import Path

import requests

API_URL = "https://api.pexels.com/videos/search"


def _pick_file(video_files):
    """Pick best video file: prefer HD <= 1280x720, MP4."""
    # filter to mp4
    mp4s = [f for f in video_files if (f.get("file_type") or "").lower().startswith("video/mp4")]
    if not mp4s:
        mp4s = video_files
    # sort by quality descending, but cap at 1280x720 to keep files small
    def key(f):
        h = f.get("height") or 0
        w = f.get("width") or 0
        # prefer height <= 720 closest to 720
        penalty = 0 if h <= 720 else (h - 720)
        return (penalty, -min(h, 720))
    mp4s = sorted(mp4s, key=key)
    return mp4s[0] if mp4s else None


def fetch_video(query: str, out_path: Path, orientation: str = "portrait") -> dict | None:
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    try:
        r = requests.get(
            API_URL,
            params={"query": query, "per_page": 3, "orientation": orientation, "size": "medium"},
            headers={"Authorization": key},
            timeout=15,
        )
        if r.status_code != 200:
            return None
        videos = r.json().get("videos", [])
        if not videos:
            return None
        # try each video until one downloads
        for video in videos:
            f = _pick_file(video.get("video_files", []))
            if not f:
                continue
            url = f.get("link")
            if not url:
                continue
            vr = requests.get(url, timeout=60, stream=True)
            if vr.status_code != 200:
                continue
            out_path.write_bytes(vr.content)
            return {
                "path": str(out_path),
                "license": "Pexels License (free for use)",
                "attribution": f"Video by {video.get('user', {}).get('name', 'Pexels')} on Pexels",
                "duration_sec": video.get("duration"),
                "width": f.get("width"),
                "height": f.get("height"),
                "pexels_url": video.get("url"),
            }
        return None
    except Exception as e:
        print(f"pexels_video error: {e}")
        return None

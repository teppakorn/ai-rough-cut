#!/usr/bin/env python3
"""
Fetch b-roll assets for entities. Walks provider fallback chain per entity type.

Usage:
  python fetch_assets.py \\
    --entities entities.json \\
    --cache-dir ~/.cache/video-highlight/assets \\
    --session-assets-dir session/assets \\
    --strategy asset_strategy.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

# Load .env so UNSPLASH_ACCESS_KEY / PEXELS_API_KEY are available
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from _common.env_loader import load_env  # type: ignore
    load_env()
except Exception:
    pass

# providers
sys.path.insert(0, str(Path(__file__).parent.parent / "providers"))
import simpleicons       # noqa: E402
import clearbit_logo     # noqa: E402
import wikipedia         # noqa: E402
import wikimedia         # noqa: E402
import unsplash          # noqa: E402
import pexels            # noqa: E402


PROVIDERS = {
    "simpleicons":          simpleicons.fetch,
    "clearbit_logo":        clearbit_logo.fetch,
    "wikipedia_lead_image": wikipedia.fetch_lead_image,
    "wikimedia":            wikimedia.fetch,
    "unsplash":             unsplash.fetch,
    "unsplash_landmark":    unsplash.fetch_landmark,
    "pexels":               pexels.fetch,
}


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9฀-๿]+", "_", text.strip())
    return s.strip("_").lower() or "entity"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--entities", required=True)
    p.add_argument("--cache-dir", required=True)
    p.add_argument("--session-assets-dir", required=True)
    p.add_argument("--strategy", required=True)
    args = p.parse_args()

    entities_path = Path(args.entities)
    cache_dir = Path(os.path.expanduser(args.cache_dir))
    session_dir = Path(args.session_assets_dir)
    strategy_path = Path(args.strategy)

    cache_dir.mkdir(parents=True, exist_ok=True)
    session_dir.mkdir(parents=True, exist_ok=True)

    entities = json.loads(entities_path.read_text(encoding="utf-8"))
    strategy = json.loads(strategy_path.read_text(encoding="utf-8"))

    for ent in entities:
        text = ent["text"]
        etype = ent["type"]
        slug = slugify(text)
        cache_base = cache_dir / f"{slug}.png"  # provider may write to .svg/.jpg by replacing suffix

        # Check cache for any extension already saved
        cached = next(
            (p for p in cache_dir.glob(f"{slug}.*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif")),
            None,
        )
        if cached and cached.exists():
            print(f"[fetch] cache hit: {text} ({cached.name})", file=sys.stderr)
            session_path = session_dir / cached.name
            if not session_path.exists():
                try:
                    shutil.copy(cached, session_path)
                except Exception as e:
                    print(f"  copy failed: {e}", file=sys.stderr)
                    continue
            ent["asset_path"] = str(session_path.relative_to(session_dir.parent)).replace("\\", "/")
            ent.setdefault("asset_source", "cache")
            continue

        providers = strategy.get(etype, [])
        if not providers:
            print(f"[fetch] {text}: no providers for type {etype}", file=sys.stderr)
            continue

        success = False
        for prov_name in providers:
            fetch_fn = PROVIDERS.get(prov_name)
            if not fetch_fn:
                print(f"[fetch] {text}: unknown provider {prov_name}", file=sys.stderr)
                continue
            try:
                result = fetch_fn(text, ent.get("visual_hint", ""), cache_base)
            except Exception as e:
                print(f"[fetch] {text} via {prov_name}: error {e}", file=sys.stderr)
                continue
            if not result:
                continue
            # provider's `path` is the actual file it wrote (extension may differ from cache_base)
            actual_cache = Path(result["path"])
            if not actual_cache.exists():
                print(f"[fetch] {text} via {prov_name}: provider returned missing path {actual_cache}", file=sys.stderr)
                continue
            session_path = session_dir / actual_cache.name
            try:
                shutil.copy(actual_cache, session_path)
            except Exception as e:
                print(f"[fetch] {text}: copy {actual_cache} -> {session_path} failed: {e}", file=sys.stderr)
                continue
            print(f"[fetch] {text}: OK via {prov_name} ({actual_cache.name})", file=sys.stderr)
            ent["asset_path"] = str(session_path.relative_to(session_dir.parent)).replace("\\", "/")
            ent["asset_source"] = prov_name
            ent["asset_license"] = result.get("license", "unknown")
            ent["asset_attribution"] = result.get("attribution", "")
            success = True
            break
        if not success:
            print(f"[fetch] {text}: no provider succeeded", file=sys.stderr)

    entities_path.write_text(json.dumps(entities, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for e in entities if "asset_path" in e)
    print(f"[fetch] {ok}/{len(entities)} assets ready", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
Build shots.json — every-5-seconds cinematic shot variation track.

Produces a SOURCE-TIME segmentation where:
- The hook range gets shot="default" (tight crop, no variation)
- The body range is divided into 5-second chunks; each chunk picks from
  ["wide_full", "medium_out", "close_in", "split_top_broll"] with no two
  consecutive being the same.

If `--broll-json` is given, the picker can attach a video b-roll asset to
`split_top_broll` slots (top half = footage, bottom half = main talking head).
Slots without an available video asset fall back to a different shot type.

Output is consumed by video-render/scripts/compose.py which maps src-time
segments to render-time frames via the audioMap.

Usage:
  python build_shots.py \\
    --candidates <session>/candidates.json \\
    --highlight-id h4 \\
    --output <highlight>/shots.json \\
    [--broll-json <highlight>/broll.json] \\
    [--segment-sec 5] [--seed 12345]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--segment-sec", type=float, default=5.0)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument(
        "--types",
        nargs="+",
        default=["wide_full", "medium_out", "close_in", "split_top_broll"],
        help="shot types to rotate through (4 cinematic variants including split-with-broll)",
    )
    p.add_argument(
        "--broll-json",
        default=None,
        help="optional path to broll.json — used to attach video assets to split_top_broll slots",
    )
    p.add_argument(
        "--max-split-top-broll",
        type=int,
        default=3,
        help="cap on number of split_top_broll slots per highlight (default 3). split_top_broll renders "
             "two video layers per frame so it's the most expensive shot type — limiting it reduces "
             "render time significantly. Slots beyond the cap fall back to a non-split type.",
    )
    args = p.parse_args()

    cand_path = Path(args.candidates)
    if not cand_path.exists():
        print(f"ERROR: not found: {cand_path}", file=sys.stderr)
        return 1

    cands = json.loads(cand_path.read_text(encoding="utf-8")).get("candidates", [])
    hid = args.highlight_id
    try:
        cid = int(hid.lstrip("h"))
    except ValueError:
        print(f"ERROR: bad highlight id: {hid}", file=sys.stderr)
        return 1
    cand = next((c for c in cands if c["id"] == cid), None)
    if not cand:
        print(f"ERROR: candidate {cid} not found", file=sys.stderr)
        return 1

    hook_start = cand["src_start"]
    hook_end = cand["src_end"]
    body_start = cand["body"]["src_start"]
    body_end = cand["body"]["src_end"]

    types = list(args.types)
    if len(types) < 2:
        print("ERROR: need >= 2 shot types to rotate", file=sys.stderr)
        return 1

    seed = args.seed if args.seed is not None else (abs(hash(hid)) % (2**31))
    rng = random.Random(seed)

    # Pool of available video b-roll assets (used only for split_top_broll).
    # Each entry: dict(asset_path, src_start, src_end). Sorted by src_start.
    video_pool: list[dict] = []
    if args.broll_json:
        bp = Path(args.broll_json)
        if bp.exists():
            for b in json.loads(bp.read_text(encoding="utf-8")):
                asset = b.get("asset_path", "")
                if asset.lower().endswith((".mp4", ".webm", ".mov", ".m4v")):
                    video_pool.append({
                        "asset_path": asset,
                        "src_start": b.get("src_start", 0.0),
                        "src_end":   b.get("src_end", 0.0),
                    })
            video_pool.sort(key=lambda x: x["src_start"])

    def pick_video_for_slot(slot_start: float, slot_end: float) -> str | None:
        """Pick a video b-roll whose mid-time is closest to the slot's mid-time.
        Returns absolute /assets/... path (Remotion-served), or None if no video."""
        if not video_pool:
            return None
        slot_mid = (slot_start + slot_end) / 2
        best = min(video_pool, key=lambda v: abs(((v["src_start"] + v["src_end"]) / 2) - slot_mid))
        a = best["asset_path"]
        if a and not a.startswith("/") and not a.startswith("http"):
            a = "/" + a
        return a

    shots = []

    # 1) hook → default
    shots.append({
        "src_start": round(hook_start, 3),
        "src_end":   round(hook_end, 3),
        "shot":      "default",
    })

    # 2) body → segment-sec chunks, no-repeat rotation
    split_top_broll_used = 0
    last_shot = None
    t = body_start
    while t < body_end - 0.05:
        chunk_end = min(t + args.segment_sec, body_end)
        choices = [s for s in types if s != last_shot]
        # Apply split_top_broll cap: once budget is exhausted, remove it from choices.
        if split_top_broll_used >= args.max_split_top_broll and "split_top_broll" in choices:
            choices = [s for s in choices if s != "split_top_broll"]
        shot = rng.choice(choices) if choices else "default"
        entry: dict = {
            "src_start": round(t, 3),
            "src_end":   round(chunk_end, 3),
            "shot":      shot,
        }
        if shot == "split_top_broll":
            video = pick_video_for_slot(t, chunk_end)
            if video:
                entry["broll_asset"] = video
                split_top_broll_used += 1
            else:
                # No video available → fall back to a non-broll shot type that isn't the previous one
                fallback_choices = [s for s in types if s != last_shot and s != "split_top_broll"]
                if fallback_choices:
                    entry["shot"] = rng.choice(fallback_choices)
                else:
                    entry["shot"] = "default"
        shots.append(entry)
        last_shot = entry["shot"]
        t = chunk_end

    result = {
        "segment_sec": args.segment_sec,
        "seed": seed,
        "shots": shots,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[shots] {len(shots)} segments (1 hook + {len(shots) - 1} body) → {out_path}", file=sys.stderr)
    # rhythm summary
    body_only = [s for s in shots if s["shot"] != "default"]
    from collections import Counter
    c = Counter(s["shot"] for s in body_only)
    print(f"[shots] body distribution: {dict(c)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
Build shots.json — every-5-seconds cinematic shot variation track.

Produces a SOURCE-TIME segmentation where:
- The hook range gets shot="default" (tight crop, no variation)
- The body range is divided into 5-second chunks; each chunk picks from
  ["wide_full", "medium_out", "close_in"] with no two consecutive being the same.

Output is consumed by video-render/scripts/compose.py which maps src-time
segments to render-time frames via the audioMap.

Usage:
  python build_shots.py \\
    --candidates <session>/candidates.json \\
    --highlight-id h4 \\
    --output <highlight>/shots.json \\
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
        default=["wide_full", "medium_out", "close_in"],
        help="shot types to rotate through (default: 3 cinematic variants)",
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

    shots = []

    # 1) hook → default
    shots.append({
        "src_start": round(hook_start, 3),
        "src_end":   round(hook_end, 3),
        "shot":      "default",
    })

    # 2) body → 5-second chunks, no-repeat rotation
    last_shot = None
    t = body_start
    while t < body_end - 0.05:
        chunk_end = min(t + args.segment_sec, body_end)
        choices = [s for s in types if s != last_shot]
        shot = rng.choice(choices)
        shots.append({
            "src_start": round(t, 3),
            "src_end":   round(chunk_end, 3),
            "shot":      shot,
        })
        last_shot = shot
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

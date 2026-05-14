#!/usr/bin/env python3
"""
Heuristic jumpcut detector.

Finds:
  - long pauses between consecutive words (gap >= threshold)
  - adjacent duplicate words ("ผม ผม")

Never cuts inside [hook_start, hook_end].

Usage:
  python heuristic_cuts.py --words words.json \\
    --hook-start 1834.2 --hook-end 1837.6 \\
    --pause-threshold 2.0 --output cuts_heuristic.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def is_inside_hook(start: float, end: float, hs: float, he: float) -> bool:
    """True if [start,end] overlaps [hs,he] at all."""
    return not (end <= hs or start >= he)


def find_pauses(
    words: list[dict],
    pause_threshold: float,
    hook_start: float,
    hook_end: float,
) -> list[dict]:
    cuts = []
    for i in range(len(words) - 1):
        cur_end = words[i].get("src_end", words[i].get("src_start", 0))
        next_start = words[i + 1].get("src_start", 0)
        gap = next_start - cur_end
        if gap < pause_threshold:
            continue
        # Cut the middle portion of the pause but keep small head/tail buffer (200ms)
        buffer = 0.2
        cut_start = cur_end + buffer
        cut_end = next_start - buffer
        if cut_end - cut_start < 0.3:
            continue
        if is_inside_hook(cut_start, cut_end, hook_start, hook_end):
            continue
        cuts.append({
            "src_start": round(cut_start, 3),
            "src_end": round(cut_end, 3),
            "duration": round(cut_end - cut_start, 3),
            "reason": f"long pause {gap:.1f}s",
            "source": "heuristic_pause",
        })
    return cuts


def find_adjacent_dups(
    words: list[dict],
    hook_start: float,
    hook_end: float,
) -> list[dict]:
    cuts = []
    for i in range(len(words) - 1):
        w1 = words[i]
        w2 = words[i + 1]
        t1 = w1.get("text", "").strip()
        t2 = w2.get("text", "").strip()
        if not t1 or not t2:
            continue
        # Skip very short tokens (single char) — likely false positives
        if len(t1) <= 1 or len(t2) <= 1:
            continue
        if t1 != t2:
            continue
        # Drop the first one
        cut_start = w1.get("src_start", 0)
        cut_end = w1.get("src_end", w1.get("src_start", 0))
        if cut_end <= cut_start:
            continue
        if is_inside_hook(cut_start, cut_end, hook_start, hook_end):
            continue
        cuts.append({
            "src_start": round(cut_start, 3),
            "src_end": round(cut_end, 3),
            "duration": round(cut_end - cut_start, 3),
            "reason": f"adjacent duplicate: '{t1}'",
            "source": "heuristic_dup",
        })
    return cuts


def merge_overlaps(cuts: list[dict]) -> list[dict]:
    if not cuts:
        return []
    sorted_cuts = sorted(cuts, key=lambda c: c["src_start"])
    out = [sorted_cuts[0].copy()]
    for c in sorted_cuts[1:]:
        last = out[-1]
        if c["src_start"] <= last["src_end"]:
            # overlap → extend last
            last["src_end"] = max(last["src_end"], c["src_end"])
            last["duration"] = round(last["src_end"] - last["src_start"], 3)
            last["reason"] = last["reason"] + " + " + c["reason"]
            last["source"] = "merged"
        else:
            out.append(c.copy())
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--words", required=True)
    p.add_argument("--hook-start", type=float, required=True)
    p.add_argument("--hook-end", type=float, required=True)
    p.add_argument("--pause-threshold", type=float, default=2.0)
    p.add_argument("--output", required=True)
    args = p.parse_args()

    words_path = Path(args.words)
    if not words_path.exists():
        print(f"ERROR: words.json not found: {words_path}", file=sys.stderr)
        return 1

    data = json.loads(words_path.read_text(encoding="utf-8"))
    words = data.get("words", [])
    if not words:
        print("WARNING: empty words list", file=sys.stderr)

    pauses = find_pauses(words, args.pause_threshold, args.hook_start, args.hook_end)
    dups = find_adjacent_dups(words, args.hook_start, args.hook_end)

    cuts = merge_overlaps(pauses + dups)
    total = sum(c["duration"] for c in cuts)

    print(
        f"[jumpcut/heuristic] {len(pauses)} pauses, {len(dups)} dups, "
        f"{len(cuts)} after merge, total {total:.2f}s removed",
        file=sys.stderr,
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(cuts, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

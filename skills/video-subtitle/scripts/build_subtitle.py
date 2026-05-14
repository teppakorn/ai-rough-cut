#!/usr/bin/env python3
"""
Build karaoke subtitle.json by mapping Claude-segmented words back to
char-level fal-whisper timestamps.

This script does NOT do its own tokenization. The running Claude agent must
first read words.json, concatenate the per-char texts into a continuous
string, then segment it by intuition (handling Thai vowel/tone clusters
properly) and write the result to `segmented.json`. This script then walks
the char index to recover precise src_start/src_end per word.

Input:
  --words      char-level words.json from fal-whisper (`words[]` with src_start/src_end)
  --segmented  Claude-produced segmentation, either form:
                 (1) a JSON array of strings: ["ผม", "ก็", "ลง", ...]
                 (2) a JSON array of objects: [{"text": "ผม"}, {"text": "ก็"}, ...]
               Each token text MUST appear verbatim in the concatenated char
               text, in order. Entity-canonical display tweaks (e.g.,
               "บิตคอย" → "Bitcoin") should be done by setting
               `display` in the object form; see below.

Output:
  subtitle.json with `karaoke_one_word` style + per-word entries.

Optional display override:
  [{"text": "บิตคอย", "display": "Bitcoin"}, ...]
  → matched against `text` for timestamp, rendered as `display`.

Usage:
  python build_subtitle.py --words words.json --segmented segmented.json \\
    --output subtitle.json [--line-max-words 8] [--phrase-gap-ms 350]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--words", required=True)
    p.add_argument("--segmented", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--line-max-words", type=int, default=8)
    p.add_argument("--phrase-gap-ms", type=int, default=350)
    args = p.parse_args()

    words_path = Path(args.words)
    seg_path = Path(args.segmented)
    if not words_path.exists():
        print(f"ERROR: not found: {words_path}", file=sys.stderr)
        return 1
    if not seg_path.exists():
        print(f"ERROR: not found: {seg_path}", file=sys.stderr)
        return 1

    chars = json.loads(words_path.read_text(encoding="utf-8")).get("words", [])
    if not chars:
        print("ERROR: empty chars list", file=sys.stderr)
        return 1

    seg_raw = json.loads(seg_path.read_text(encoding="utf-8"))
    if not isinstance(seg_raw, list):
        print("ERROR: segmented file must be a JSON array", file=sys.stderr)
        return 1

    # normalize segmented input
    tokens: list[dict] = []
    for t in seg_raw:
        if isinstance(t, str):
            if t.strip():
                tokens.append({"text": t, "display": t})
        elif isinstance(t, dict):
            text = (t.get("text") or "").strip()
            if not text:
                continue
            tokens.append({"text": text, "display": t.get("display") or text})

    # build concatenated text + char_lookup (text-char idx → chars[] idx)
    text = "".join(c["text"] for c in chars)
    char_lookup: list[int] = []
    for i, c in enumerate(chars):
        for _ in c["text"]:
            char_lookup.append(i)
    assert len(char_lookup) == len(text), (len(char_lookup), len(text))

    # sequential search
    words_out: list[dict] = []
    pos = 0
    missed = 0
    for tok in tokens:
        raw = tok["text"]
        idx = text.find(raw, pos)
        if idx < 0:
            # try anywhere as fallback
            idx = text.find(raw)
            if idx < 0:
                print(f"WARN: token not found in text: '{raw}'", file=sys.stderr)
                missed += 1
                continue
        s_char = idx
        e_char = idx + len(raw) - 1
        if e_char >= len(char_lookup):
            e_char = len(char_lookup) - 1
        first = chars[char_lookup[s_char]]
        last = chars[char_lookup[e_char]]
        words_out.append({
            "text": tok["display"],
            "src_start": first["src_start"],
            "src_end":   last["src_end"],
        })
        pos = idx + len(raw)

    print(
        f"[subtitle] mapped {len(words_out)} words "
        f"(missed {missed} / {len(tokens)})",
        file=sys.stderr,
    )

    # group into lines for structure (display engine still renders one word at a time)
    line_max = args.line_max_words
    phrase_gap = args.phrase_gap_ms / 1000.0
    lines: list[dict] = []
    cur: list[dict] = []
    for w in words_out:
        if not cur:
            cur.append(w)
            continue
        gap = w["src_start"] - cur[-1]["src_end"]
        if gap > phrase_gap or len(cur) >= line_max:
            lines.append({
                "src_start": cur[0]["src_start"],
                "src_end":   cur[-1]["src_end"],
                "text":      "".join(x["text"] for x in cur),
                "words":     list(cur),
            })
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append({
            "src_start": cur[0]["src_start"],
            "src_end":   cur[-1]["src_end"],
            "text":      "".join(x["text"] for x in cur),
            "words":     list(cur),
        })

    print(f"[subtitle] grouped into {len(lines)} lines", file=sys.stderr)

    subtitle = {
        "style": "karaoke_one_word",
        "font": "Kanit",
        "config": {
            "pop_scale": 1.6,
            "pop_duration_ms": 270,
            "active_color": "#FFFFFF",
            "font_size_px": 110,
        },
        "lines": lines,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(subtitle, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[subtitle] OK → {out_path}", file=sys.stderr)

    print("\nfirst 8 words:", file=sys.stderr)
    for w in words_out[:8]:
        print(
            f"  {w['src_start']:8.2f} - {w['src_end']:8.2f}  \"{w['text']}\"",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

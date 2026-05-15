---
name: video-super
description: Pick "important sentences" from a word-level transcript to display as super (top banner, 2x font size, accent color, Kanit font from Google Fonts). 1 super at hook + 1 every ~10s of body. Use after Stage 2 transcription. Outputs super.json with timing and text.
---

# video-super

Choose 1 super at hook + roughly 1 super per `super.per_body_seconds` (default 10s) of body. Each super = 3-7 word headline (NOT the full sentence).

## Inputs

- `<highlight>/words_corrected.json` (preferred, from subtitle proofread) or `words.json`
- Hook range from `candidates.json` (`hook.src_start`, `hook.src_end`)
- Body range (`body.src_start`, `body.src_end`)
- Config: `super.per_body_seconds`, `super.size_multiplier`, `super.color`, `super.show_duration_sec`, `super.show_lead_sec`

## Output

- `<highlight>/super.json`

## Step 1: compute target count

```
body_dur = body.src_end - body.src_start
target_body_supers = max(1, round(body_dur / config.super.per_body_seconds))
total_target = 1 + target_body_supers   # +1 for hook
```

Examples:
- 30s clip (3s hook + 27s body): 1 + 3 = 4 supers
- 60s clip (3s hook + 57s body): 1 + 6 = 7 supers
- 120s clip (3s hook + 117s body): 1 + 12 = 13 supers

## Step 2: pick hook super (Claude reasoning)

The hook super is the **full hook utterance, multi-line**, displayed for the ENTIRE hook playback.
It must read as the speaker's actual line — not a distillation — because the viewer's first
moments decide whether they keep watching. Long sentences are fine; the renderer wraps with
`whiteSpace: pre-wrap`, so honor manual `\n` for clean line breaks.

- `text`: the full hook utterance. Split into 3-5 visual lines using `\n` so each line is
  short enough to fit the 92%-width container at the chosen `size_multiplier`. Drop filler
  particles ("นะครับ", "อะ") only if they make the line wrap awkwardly. Use canonical brand
  spellings.
- `size_multiplier`: typically **1.4-1.6** for the hook super (smaller than body supers so
  a 4-line wrap fits without overflow). Body supers stay at 2.0.
- `src_start` = `hook.src_start` (must land INSIDE the hook audioMap segment; do NOT
  subtract `show_lead_sec` here, or compose will drop the super when it falls in the
  pre-hook gap between body.src_end and hook.src_start).
- `src_end` = `hook.src_end - 0.5` (keep visible to the very last beat).
- `is_hook_super`: true.

## Step 3: pick body supers (Claude reasoning)

Divide the body into `target_body_supers` roughly-equal time buckets. For each bucket:

1. Read the words in that bucket.
2. Identify the strongest sentence — a single claim, insight, or counterintuitive statement. Avoid:
   - Connectors / transitions ("แล้วก็", "ทีนี้")
   - Pure filler-heavy lines
   - Sentences identical or near-identical to the hook super (don't repeat)
3. Distill to 3-7 word headline.
4. Set timing:
   - `src_start` = (sentence first word src_start) - `show_lead_sec` (default 0.3s — TV super rule, appears slightly before voice)
   - `src_end` = `src_start + show_duration_sec` (default 2.5s)
5. If two supers would overlap or be <4s apart, pick the stronger one and skip the other (the bucket may produce 0 supers in this case — that's fine).

## Step 4: write super.json

```json
[
  {
    "src_start": 1833.9,
    "src_end": 1836.4,
    "text": "AI ไม่ได้แย่งงาน",
    "anchor": "top",
    "size_multiplier": 2.0,
    "color": "#FFD60A",
    "is_hook_super": true
  },
  {
    "src_start": 1745.0,
    "src_end": 1747.5,
    "text": "ใช้ AI ได้เปรียบทันที",
    "anchor": "top",
    "size_multiplier": 2.0,
    "color": "#FFD60A",
    "is_hook_super": false
  }
]
```

Sort by `src_start`.

## Constraints

- Never start a super during a jumpcut range (read `cuts.json` if exists; shift super forward to nearest valid time)
- Don't overlap with other supers in time
- If body is too short to fit even 1 body super (<10s), produce just the hook super

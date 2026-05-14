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

Read the hook's text (words within hook range). Distill to a 3-7 word headline that:
- Captures the punchline
- Is grammatically standalone
- Uses canonical entity spellings

The hook super's `src_start` = `hook.src_start - show_lead_sec`, `src_end` = `hook.src_start + min(2.5, hook_dur)`.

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

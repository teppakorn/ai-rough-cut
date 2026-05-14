---
name: video-jumpcut
description: Identify segments to remove from a word-level transcript — filler words, repeated words, long pauses, stutters. Two-pass approach (heuristic Python + Claude semantic). Use after Stage 2 transcription. Outputs cuts.json with src-time ranges to remove. Aggressiveness 0-3 configurable.
---

# video-jumpcut

Produce `cuts.json` listing source-time ranges to remove from a selected highlight.

## Inputs

- `<highlight>/words.json` (Stage 2 word-level transcript)
- Hook + body ranges from `candidates.json` (DO NOT cut inside hook!)
- Config: `jumpcut.enabled` (bool), `jumpcut.aggressiveness` (0-3), `jumpcut.pause_threshold_sec`

## Output

- `<highlight>/cuts.json`

## Aggressiveness levels

| Level | Cuts |
|---|---|
| 0 | long pauses only (>2s gap between words) |
| 1 | + adjacent duplicate words (e.g. "ผม ผม") |
| 2 (default) | + filler words: อืม, เอ่อ, อะ, แบบ, แบบว่า, นะครับ, นะคะ, ก็คือ, อย่างเงี้ย, จริงๆนะ, คือว่า |
| 3 | + stutter (partial-then-full like "ที่...ที่จริงแล้ว") + obvious off-topic side comments |

## Step 1: heuristic pass (Python)

Run the Python script for deterministic cuts (pause + dup):

```sh
python <plugin_root>/skills/video-jumpcut/scripts/heuristic_cuts.py \
  --words <highlight>/words.json \
  --hook-start <hook.src_start> \
  --hook-end <hook.src_end> \
  --pause-threshold 2.0 \
  --output <highlight>/cuts_heuristic.json
```

This produces base cuts (long pauses, adjacent duplicates).

## Step 2: Claude semantic pass

If config `aggressiveness >= 2`, YOU (the running agent) reason over `words.json` and identify additional cuts.

Read `words.json`. For each word, decide if it's a filler/stutter using these rules:

1. **Filler words** (Thai): the word `text` is in the filler list above AND it's surrounded by content (not the only word of a sentence).
2. **Stutter**: word + next word form a partial→full pattern, e.g. `["ที่", "ที่จริง"]`, `["ทำ", "ทำให้"]`.
3. **Adjacent duplicate** (already caught by heuristic but verify): `word[i].text == word[i+1].text`.
4. **Mid-sentence side comment**: a phrase wedged in like "...คุณรู้ไหมว่า ใช่ผมคิดว่า..." where the inner part can drop without breaking the sentence.

**Constraints — NEVER cut:**
- Any range that overlaps `[hook.src_start, hook.src_end]` (hook is sacred)
- A range that would leave a sentence dangling without subject or main verb
- More than 30% of the body's total duration (preserves listenability)

**Aggressiveness gating:**
- Only `aggressiveness >= 3` should add cuts of type "side comment".
- All others apply at default level 2.

Append semantic cuts to the heuristic cuts list. Write merged `cuts.json`:

```json
[
  {
    "src_start": 1726.4,
    "src_end": 1726.9,
    "duration": 0.5,
    "reason": "filler: อืม",
    "source": "claude_semantic"
  },
  {
    "src_start": 1748.2,
    "src_end": 1750.5,
    "duration": 2.3,
    "reason": "long pause 2.3s",
    "source": "heuristic"
  }
]
```

Sort by `src_start`. Resolve any overlapping ranges by merging into a single larger range.

## Step 3: validate

- Sum of `duration` must be < 30% of `(hook.src_end - body.src_start)`. If exceeds, drop lowest-priority cuts (semantic first, then heuristic pauses).
- No cut may intersect hook.
- If `jumpcut.enabled` is `false`, write empty array `[]` and skip both passes.

## Step 4: write

```sh
# move/rename
mv <highlight>/cuts.json <highlight>/cuts.json
```

State update: mark `state.steps.h<ID>.jumpcut = done` with `cut_count` and `total_removed_sec`.

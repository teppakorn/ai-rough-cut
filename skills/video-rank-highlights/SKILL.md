---
name: video-rank-highlights
description: Rank highlight candidates from a transcript + loudness data using parallel Claude subagents. Each 10-min window of source is analyzed by one general-purpose subagent in parallel; then a main merge pass deduplicates connected themes. Use when orchestrator needs candidates.json. Outputs candidates.json + candidates.html.
---

# video-rank-highlights

Pick highlight candidates by spawning parallel subagents over 10-min windows of the transcript, then merging via main Claude reasoning.

## Inputs

- `<session>/transcript.json` — Stage 1 segment-level (from `video-transcribe --segment`)
- `<session>/loud_segments.json` — from `video-loudness`
- Config: `rank.candidates_per_10min`, `rank.window_min`, `rank.overlap_min`

## Output

- `<session>/candidates.json` — merged + ranked candidates with hook + body pairings
- `<session>/candidates.html` — static HTML for user selection (clipboard pattern)

## Step 1: split transcript into windows

Use `rank.window_min` (default 10) with `rank.overlap_min` (default 1.5) overlap.

For a 60-min source: 6 windows. For 30-min: 3 windows. For 10-min: 1 window.

Each window has:
- `start_min`, `end_min`
- Subset of transcript chunks whose `src_start` falls within `[start_min * 60, end_min * 60]`
- Subset of loud_segments.samples within range
- Subset of loud_segments.peaks within range

## Step 2: spawn parallel subagents

For each window, invoke the Agent tool with `subagent_type: "general-purpose"`. Send ALL invocations in a single message (multi-tool-use block) so they run concurrently.

Subagent prompt template:
```
You are analyzing a {window_min}-minute window of a long video transcript to find HIGHLIGHT CANDIDATES suitable for a 2-minute vertical short.

Window: [{start_min} min, {end_min} min] of source.
Language: {language}

TRANSCRIPT (segment-level, src_start in seconds from source start):
{transcript_chunks_json}

LOUDNESS (samples 500ms apart, in LUFS; baseline = {baseline}):
{loudness_subset_json}

LOUDNESS PEAKS in this window:
{peaks_subset_json}

TASK:
Identify 3-5 of the strongest "hook moments" in this window.
A "hook moment" is a 2-4 second utterance that would grab a viewer's attention IF placed at the start of a short.

Strong hooks tend to be:
- Counterintuitive claims ("จริงๆ X ไม่ได้ Y แต่...")
- Surprising statements / punchlines
- Call-to-action phrases
- Bold opinions
- Loud moments combined with semantic weight (cross-check loudness peaks)

WEAK candidates to AVOID:
- Filler-heavy passages
- Section transitions ("ทีนี้นะครับ ต่อมา...")
- Reading off lists

For each candidate, return STRICT JSON:
{{
  "src_start": float (seconds from source start),
  "src_end":   float,
  "type": "theme" | "loud",
  "theme":     string (3-7 word label),
  "hook_text": string (verbatim from transcript, trimmed),
  "reason":    string (why this is a strong hook, 1-2 sentences),
  "score":     float (0-10, higher = stronger)
}}

Return ONLY a JSON array of 3-5 such objects. No markdown, no explanation outside the JSON.
```

## Step 3: merge candidates (main Claude reasoning)

After all subagents return, combine their results. Then YOU (the main agent) reason over the combined list:

1. **Dedup** — candidates with `src_start` within 5 seconds AND similar theme labels → keep the higher-scored one.
2. **Connect themes** — if two candidates from adjacent windows are <30s apart and discuss the SAME claim/topic, merge into one with the union of context.
3. **Re-rank** — produce final ordering by `score` desc.
4. **Mix types** — ensure at least 30% are `type: "loud"` for variety (Claude pick raw loud peaks if all candidates are theme-based).
5. **Cap** — limit total to `min(count, 30)`. Don't return more than 30 to keep selection UX manageable.

Output combined list to memory.

## Step 4: body pairing (deterministic)

For each candidate, compute body range. Body = the buildup leading up to the hook, ending just before the hook starts.

```python
target_total = 120  # seconds
buffer = 0.5        # seconds before hook
hook_dur = candidate.src_end - candidate.src_start
body_target_dur = target_total - hook_dur
body_end = candidate.src_start - buffer

# snap body_end to nearest segment boundary going backward
body_end = snap_to_segment_boundary(body_end, transcript.chunks, direction="backward")

body_start = body_end - body_target_dur
# clamp to source start
body_start = max(0.0, body_start)
# snap body_start forward to segment boundary (so we don't start mid-sentence)
body_start = snap_to_segment_boundary(body_start, transcript.chunks, direction="forward")

# get summary text — concatenate the segment texts in [body_start, body_end] and truncate
body_summary = summarize(transcript.chunks_in_range(body_start, body_end), max_chars=140)
```

Add to each candidate:
```json
"body": {
  "src_start": <body_start>,
  "src_end":   <body_end>,
  "duration":  <body_end - body_start>,
  "summary":   "<short text>"
},
"total_duration": <hook_dur + body_end - body_start>,
"id":            <1-indexed integer>
```

## Step 5: write candidates.json

```json
{
  "session_id": "...",
  "source_path": "...",
  "candidates": [ ... ]
}
```

## Step 6: render candidates.html

Use the jinja template at `<plugin_root>/skills/video-rank-highlights/templates/candidates.html.jinja`.

Render with Python:
```sh
python -c "
import json
from jinja2 import Template
from pathlib import Path

template = Template(Path('<plugin_root>/skills/video-rank-highlights/templates/candidates.html.jinja').read_text(encoding='utf-8'))
data = json.loads(Path('<session>/candidates.json').read_text(encoding='utf-8'))
data['source_video_relpath'] = '../source.mp4'  # relative from session folder
out = template.render(**data)
Path('<session>/candidates.html').write_text(out, encoding='utf-8')
"
```

## Step 7: open in browser

```sh
# Windows
Start-Process <session>/candidates.html
# macOS
open <session>/candidates.html
# Linux
xdg-open <session>/candidates.html
```

## Final message to user

```
🎯 พบ candidates {N} ตัว — เปิด candidates.html แล้ว

เลือกหมายเลขที่อยากทำ short (เปิด HTML กดติ๊กแล้วกด Copy)
ตอบกลับเช่น: select: 1, 5, 12
```

Then **stop and wait** for user reply.

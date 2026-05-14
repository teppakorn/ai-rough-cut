---
name: video-shot-variation
description: Add cinematic shot variation to a highlight — every 5 seconds the framing switches between three discrete shot types (wide_full / medium_out / close_in) so the clip never feels like a static talking-head. Operates on body only (hook keeps default tight crop). Runs AFTER video-reframe (which provides the base face-tracked crop trajectory). Outputs shots.json with src-time segments + shot type per segment. Consumed by compose.py to embed in props.json; ReframedVideo.tsx applies the shot override on top of the base crop.
---

# video-shot-variation

Produce a `shots.json` track that adds cinematic variation to the per-frame crop trajectory.

## Why this exists

A talking-head highlight rendered with one static crop window feels boring. Real editors cut between wide / medium / close shots to keep viewers' eyes engaged. Since we only have one source camera angle, we simulate the multi-camera feel by re-cropping the same source at three different scales, switching every 5 seconds.

## Inputs

- `<highlight>/crop.json` — face-tracked base crop trajectory (per scene + keyframes)
- Hook range and Body range from `<session>/candidates.json` for this `h<ID>`
- Config:
  - `shot_variation.segment_sec` (default 5)
  - `shot_variation.types` (default `["wide_full", "medium_out", "close_in"]`)
  - `shot_variation.hook_uses_default` (default `true`)
  - `shot_variation.zoom_close_in` (default 1.3)
  - `shot_variation.zoom_medium_out` (default 0.75)

## Output

- `<highlight>/shots.json`

```json
{
  "segment_sec": 5,
  "shots": [
    { "src_start": 1545.36, "src_end": 1549.0, "shot": "default" },
    { "src_start": 1430.0, "src_end": 1435.0, "shot": "medium_out" },
    { "src_start": 1435.0, "src_end": 1440.0, "shot": "close_in" },
    { "src_start": 1440.0, "src_end": 1445.0, "shot": "wide_full" },
    ...
  ]
}
```

Each entry covers a contiguous SOURCE-TIME range. compose.py maps these via the audioMap to render-time frames before embedding in props.json.

## Shot types (consumed by ReframedVideo.tsx)

| Shot | Behavior |
|---|---|
| `default` | Use base crop trajectory verbatim (zoom = 1.0). Tight on face. |
| `close_in` | Apply `zoom_close_in` multiplier (default 1.3) — crop window shrinks → tighter on face |
| `medium_out` | Apply `zoom_medium_out` multiplier (default 0.75) — crop window widens → more shoulders/torso visible |
| `wide_full` | Bypass crop entirely. Show whole source frame fit-to-width with **blurred background of same video frame** above/below |

## Algorithm

```python
segment_sec = 5
types = ["wide_full", "medium_out", "close_in"]   # the 3 variations

# 1) Hook segment uses default (tight, no variation) — see-through to body's energy
shots = [{"src_start": hook.src_start, "src_end": hook.src_end, "shot": "default"}]

# 2) Body is divided into 5-sec chunks; each chunk picks a type != previous
body_start = body.src_start
body_end = body.src_end
last_shot = None
t = body_start
import random
random.seed(hash(highlight_id))  # deterministic per-highlight but varied per-highlight
while t < body_end:
    chunk_end = min(t + segment_sec, body_end)
    # pick a shot from types, must differ from last_shot
    choices = [s for s in types if s != last_shot]
    shot = random.choice(choices)
    shots.append({"src_start": t, "src_end": chunk_end, "shot": shot})
    last_shot = shot
    t = chunk_end

write("shots.json", { "segment_sec": segment_sec, "shots": shots })
```

The deterministic seed ensures the same highlight always produces the same shot rhythm (re-runnable), while different highlights get different rhythms.

## Position in the pipeline

```
... video-reframe (produces crop.json) ──┐
                                         ├──> video-shot-variation (produces shots.json)
... video-jumpcut / subtitle / super ────┤
                                         └──> compose.py → props.json
                                                  ↓
                                            Remotion render
```

`video-shot-variation` runs in parallel with the Stage-2 trio after Stage-2 transcription is done. It depends only on `crop.json` (or on the candidate's hook/body times if crop.json is missing/skipped).

## Run it

```sh
python <plugin_root>/skills/video-shot-variation/scripts/build_shots.py \
  --candidates <session>/candidates.json \
  --highlight-id h<ID> \
  --crop <highlight>/crop.json \
  --output <highlight>/shots.json \
  [--segment-sec 5] [--seed <int>]
```

## ReframedVideo.tsx contract

Component receives `shots: [{render_start_frame, render_end_frame, shot}]` via props. For each rendered frame:
1. Look up the active shot.
2. If `shot === "wide_full"` → render two layers: blurred bg (same video, scaled cover, blur 40px) + foreground (same video, fit-to-width, vertically centered).
3. Else, compute zoom multiplier (1.0 / 1.3 / 0.75) and apply to base crop window from `reframe` data.

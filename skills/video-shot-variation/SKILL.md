---
name: video-shot-variation
description: LEGACY — superseded by video-scene-plan for new highlights. Adds cinematic shot variation by chopping the body into fixed 5-second segments and randomly rotating between four shot types (wide_full / medium_out / close_in / split_top_broll). Preserved so existing highlights (h6/h8/h12/h15) can still be rebuilt bit-for-bit. Runs AFTER video-reframe and AFTER video-broll-research. Outputs shots.json with src-time segments + shot type per segment. Consumed by compose.py to embed in props.json; ReframedVideo.tsx applies the shot override on top of the base crop.
---

# video-shot-variation

> **⚠ LEGACY**: For NEW highlights use [`video-scene-plan`](../video-scene-plan/SKILL.md)
> instead. That skill makes the shot decision content-aware (Claude reasons over the
> transcript, picks ~15-22 semantic scenes, and decides style + zoom + footage per
> scene) and emits a `shots.json` that's byte-compatible with what this skill produces.
> `video-shot-variation` is kept untouched so highlights built before scene-plan
> (h6/h8/h12/h15) can still be regenerated.

Produce a `shots.json` track that adds cinematic variation to the per-frame crop trajectory.

## Why this exists

A talking-head highlight rendered with one static crop window feels boring. Real editors cut between wide / medium / close shots to keep viewers' eyes engaged. Since we only have one source camera angle, we simulate the multi-camera feel by re-cropping the same source at three different scales, switching every 5 seconds.

## Inputs

- `<highlight>/crop.json` — face-tracked base crop trajectory (per scene + keyframes)
- Hook range and Body range from `<session>/candidates.json` for this `h<ID>`
- Config:
  - `shot_variation.segment_sec` (default 5)
  - `shot_variation.types` (default `["wide_full", "medium_out", "close_in", "split_top_broll"]`)
  - `shot_variation.hook_uses_default` (default `true`)
  - `shot_variation.zoom_close_in` (default 1.3)
  - `shot_variation.zoom_medium_out` (default 0.75)
  - `shot_variation.max_split_top_broll` (default 3) — cap on the number of `split_top_broll`
    slots per highlight. This shot type renders two video layers per frame and is by far the
    most expensive in render time; capping it keeps Option A render times reasonable. Slots
    beyond the cap fall back to one of the other shot types. Lifting the cap (e.g. to 10) is
    OK if you need more visual variety and are willing to pay the render-time cost.
- Optional: `<highlight>/broll.json` from `video-broll-research` — used to attach
  a video asset to each `split_top_broll` slot. Slots without an available
  video asset fall back to a different shot type during build.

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
    { "src_start": 1445.0, "src_end": 1450.0, "shot": "split_top_broll",
      "broll_asset": "/assets/hustle_overwork.mp4" },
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
| `split_top_broll` | Top 50% = video b-roll asset (`broll_asset` field, served via `staticFile`), bottom 50% = base crop trajectory of main video. Adds editorial variety. Requires the slot to carry a `broll_asset` field; build_shots.py picks it from `--broll-json` (CONCEPT-type video assets). If no video b-roll is available for a slot, the picker falls back to one of the other shot types so the rotation never emits a `split_top_broll` without an asset. |

## Algorithm

```python
segment_sec = 5
types = ["wide_full", "medium_out", "close_in", "split_top_broll"]   # 4 variations

# Optional pool of video b-roll assets for split_top_broll slots.
# Each entry: { asset_path: "/assets/foo.mp4", src_start, src_end }
video_pool = load_video_brolls_from("broll.json")

def pick_video_for_slot(t0, t1):
    if not video_pool: return None
    mid = (t0 + t1) / 2
    return min(video_pool, key=lambda v: abs((v["src_start"] + v["src_end"])/2 - mid))["asset_path"]

# 1) Hook segment uses default (tight, no variation) — see-through to body's energy
shots = [{"src_start": hook.src_start, "src_end": hook.src_end, "shot": "default"}]

# 2) Body is divided into 5-sec chunks; each chunk picks a type != previous
last_shot = None
t = body.src_start
import random
rng = random.Random(hash(highlight_id))  # deterministic per-highlight
while t < body.src_end:
    chunk_end = min(t + segment_sec, body.src_end)
    choices = [s for s in types if s != last_shot]
    shot = rng.choice(choices)
    entry = {"src_start": t, "src_end": chunk_end, "shot": shot}
    if shot == "split_top_broll":
        video = pick_video_for_slot(t, chunk_end)
        if video:
            entry["broll_asset"] = video
        else:
            # fall back: pick a non-split type that's not last_shot
            fallback = [s for s in types if s != last_shot and s != "split_top_broll"]
            entry["shot"] = rng.choice(fallback) if fallback else "default"
    shots.append(entry)
    last_shot = entry["shot"]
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
  --output <highlight>/shots.json \
  [--broll-json <highlight>/broll.json] \
  [--max-split-top-broll 3] \
  [--segment-sec 5] [--seed <int>]
```

Pass `--broll-json` whenever video b-roll has already been fetched (which is
the normal pipeline order — broll-research runs before shot-variation). Without
it, `split_top_broll` slots will all fall back to other shot types.

## ReframedVideo.tsx contract

Component receives `shots: [{render_start_frame, render_end_frame, shot, broll_asset?}]` via props. For each rendered frame:
1. Look up the active shot entry.
2. If `shot === "split_top_broll"` AND `broll_asset` is present AND `reframe` is loaded → render two halves:
   - Top half: `<OffthreadVideo src={staticFile(broll_asset)} muted style={{cover}}/>`
   - Bottom half: cropped main video, scaled to `Math.max(outW/cw, halfH/ch)`, center-anchored within the bottom half.
3. If `shot === "wide_full"` → render two layers: blurred bg (same video, scaled cover, blur 48px) + foreground (same video, fit-to-width, vertically centered).
4. Else, compute zoom multiplier (1.0 / 1.3 / 0.75) and apply to base crop window from `reframe` data. Scale uses `Math.max(outW/cw, outH/ch)` so the output is fully covered (see `video-reframe/SKILL.md`).

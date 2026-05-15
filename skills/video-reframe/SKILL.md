---
name: video-reframe
description: Compute face-aware crop trajectory to convert landscape (16:9) video into vertical (9:16) short. Uses PySceneDetect for scene boundaries, then MediaPipe BlazeFace samples every 500ms within each scene. Outputs crop.json with keyframe trajectory in source time. Skip entirely if source is already 9:16.
---

# video-reframe

Produce `crop.json` with a per-scene crop window trajectory.

## Inputs

- `<highlight>` source video slice (we operate on the slice extracted for Stage 2)
- Hook + body ranges from `candidates.json`
- Config: `reframe.enabled`, `reframe.face_model`, `reframe.sample_ms`, `reframe.adaptive_sampling`, `reframe.zoom_on_hook`, `reframe.scenedetect_*`

## Output

- `<highlight>/crop.json`

## Step 1: detect source aspect

```sh
FFPROBE=$(python <plugin_root>/skills/_common/ffmpeg_helper.py ffprobe-path)
"$FFPROBE" -v error -select_streams v:0 -show_entries stream=width,height \
  -of csv=p=0 <session>/source.mp4
```

Parse `width,height`. Compute aspect ratio.

- If `width/height` ≈ `9/16` (0.5625) → write `crop.json` with `skipped: true`, exit immediately. No reframe needed.
- If `width/height` ≈ `1.0` → center crop (no MediaPipe), output simple static crop.
- Else (typical landscape) → continue.

## Step 2: extract slice video (if not already cached)

We can reframe on the slice instead of the full source (faster). The slice has been extracted by `video-transcribe --word`. If not video-only, extract now:

```sh
FFMPEG=$(python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path)
"$FFMPEG" -y -ss <body.src_start> -i <source> -to <hook.src_end> \
  -c:v libx264 -preset veryfast -an \
  <highlight>/slice_video.mp4
```

(No audio, faster.)

## Step 3: scene detection

```sh
python <plugin_root>/skills/video-reframe/scripts/scene_detect.py \
  --input <highlight>/slice_video.mp4 \
  --downscale 4 \
  --frame-skip 5 \
  --src-offset <body.src_start> \
  --output <highlight>/scenes.json
```

`--src-offset` adds offset so scene boundaries are in source time.

Output: list of scene ranges:
```json
{
  "scenes": [
    { "src_start": 1724.0, "src_end": 1761.2, "motion_score": 0.3 },
    { "src_start": 1761.2, "src_end": 1837.6, "motion_score": 0.1 }
  ]
}
```

## Step 4: face tracking

```sh
python <plugin_root>/skills/video-reframe/scripts/face_track.py \
  --input <highlight>/slice_video.mp4 \
  --scenes <highlight>/scenes.json \
  --src-offset <body.src_start> \
  --sample-ms 500 \
  --adaptive-sampling true \
  --output <highlight>/crop.json
```

`face_track.py` for each scene:
1. Sample frames at `sample_ms` (or finer if `motion_score` is high)
2. Run MediaPipe BlazeFace per sample → bbox center
3. Smooth with low-pass filter (scipy)
4. Output keyframes per scene

Edge cases handled inside script:
- No face detected → fallback to scene center, mark `confidence: 0`
- Multiple faces → largest bbox
- Result clamped so crop window doesn't exceed source bounds

## Step 5: optional hook zoom

If `reframe.zoom_on_hook: true`, post-process `crop.json`:
- Find the keyframes within `[hook.src_start, hook.src_end]`
- Apply a scale multiplier (1.2× zoom) — implemented by shrinking crop window proportionally, centered on face
- Smooth transition before/after (200ms ramp)

This is done by reading + rewriting `crop.json` in Python. Or just add a `zoom_factor` field per keyframe.

## Step 6: validate

- Every scene has at least 1 keyframe
- Keyframes are sorted by `src_time`
- All keyframes lie within their scene's range
- `crop_width × crop_height` matches target aspect ratio (default 9:16)

## Shot-zoom + clamping contract (ReframedVideo.tsx)

When the shot variation track applies `medium_out` (zoom 0.75), `cw`/`ch` are divided by
the effective zoom and then clamped to source bounds. If the resulting crop window is
wider than `crop_width × (outH/outW)`, scaling by `outW/cw` alone leaves the output's
bottom (and/or top) black. The renderer therefore uses:

```ts
const scale = Math.max(outW / cw, outH / ch);
const offsetX = outW / 2 - (cx + cw / 2) * scale;
const offsetY = outH / 2 - (cy + ch / 2) * scale;
```

This guarantees the crop center stays in the middle of the output viewport and that no
black margin appears regardless of shot zoom. Do not revert to the simpler `outW/cw`
formula.

## Output schema example

```json
{
  "source_aspect": "16:9",
  "target_aspect": "9:16",
  "src_width": 1920,
  "src_height": 1080,
  "target_width": 1080,
  "target_height": 1920,
  "crop_width": 608,
  "crop_height": 1080,
  "skipped": false,
  "scenes": [
    {
      "src_start": 1724.0,
      "src_end": 1761.2,
      "keyframes": [
        { "src_time": 1724.0, "x_center": 850, "y_center": 540, "zoom": 1.0, "confidence": 0.97 },
        { "src_time": 1724.5, "x_center": 845, "y_center": 538, "zoom": 1.0, "confidence": 0.96 }
      ]
    }
  ]
}
```

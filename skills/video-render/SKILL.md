---
name: video-render
description: Scaffold the Remotion project (first-time only), pre-slice source.mp4 down to the highlight content (ffmpeg cut+concat with jumpcut applied), compose props.json from skill outputs (words/cuts/subtitle/super/broll/crop), start Remotion Studio in background, and trigger renders. Use when orchestrator reaches render phase or user asks "render h1" / "render all". Supports two render pipelines — Option A (Remotion full composite, slow but supports all shot variations) and Option B Hybrid (ffmpeg reframe + Remotion overlay-only + ffmpeg composite, faster but skips shot variations).
---

# video-render

Five sub-operations: scaffold, pre-slice, compose, render (full or hybrid).

## Inputs

- All upstream JSONs in `<session>/highlights/h<ID>/`
- `<session>/highlights/h<ID>/` exists with: `words.json`, `cuts.json`, `subtitle.json`, `super.json`, `broll.json`, `crop.json`
- Candidate info (`hook`, `body`) from `<session>/candidates.json`
- Config: `render.*` (codec, crf, fps, width, height, concurrency, background)

## Step 1: scaffold (once per session)

If `<session>/remotion/` does not exist:

```sh
python <plugin_root>/skills/video-render/scripts/scaffold.py \
  --template <plugin_root>/templates/remotion \
  --target <session>/remotion \
  --temp-root "$env:REMOTION_TEMP_ROOT" \
  --width 1080 --height 1920 --fps 30
```

This copies the template, customizes `remotion.config.ts` (output paths to D:\temp), and runs:
```sh
cd <session>/remotion
bun install
```

(`bun install` is the slow part — ~60 seconds first time, near-instant after.)

## Step 2: pre-slice source (per highlight, default)

Cut `source.mp4` down to a contiguous slice containing **hook + body with jumpcuts applied**.
The slice plays linearly so Remotion never has to seek across cut boundaries.

```sh
python <plugin_root>/skills/video-render/scripts/pre_slice.py \
  --session <session> \
  --highlight-id h<ID> \
  --candidates <session>/candidates.json
```

Outputs:
- `<session>/remotion/public/h<ID>_slice.mp4` — the sliced video (hardlink target served via `staticFile`)
- `<session>/highlights/h<ID>/slice_map.json` — `original_src_time → slice_time` mapping per segment

`compose.py` (next step) detects `slice_map.json` and emits `props.json` with `source.path = "/h<ID>_slice.mp4"` and a linear single-segment audioMap.

Why this matters (measured on h15, 119s highlight):
- `source.mp4` 613MB → slice 25MB (~24× smaller Remotion bundle copy)
- `audioMap` collapses to 1 segment → Remotion's `<Video>` never seeks across cuts
- Per-frame Chrome decode reads contiguous bytes → faster than seek-and-decode-from-keyframe per chunk
- Subtitle/super/broll/crop/shots stay in original-source-time in their JSONs; `compose.py` translates them through `slice_map.json`

Skip pre-slice (legacy path) by simply not running this script — `compose.py` falls back to multi-segment audioMap pointing at `../source.mp4`. Option B Hybrid currently still slices internally on `(hook, body)` boundaries and does NOT honor `cuts.json` inside the body; if `cuts.json` is non-empty, prefer the pre-slice path.

## Step 3: compose props.json (per highlight)

For each selected highlight:

```sh
python <plugin_root>/skills/video-render/scripts/compose.py \
  --session <session> \
  --highlight-id h<ID> \
  --candidates <session>/candidates.json \
  --fps 30 --width 1080 --height 1920
```

`compose.py` reads all JSONs, applies cuts.json to reflow timeline, and emits `<session>/highlights/h<ID>/props.json` with render-time coordinates AND source-time mappings. If `slice_map.json` exists from Step 2, `compose.py` switches into slice mode automatically: `source.path` points at the slice, `audioMap` is a single linear segment, and all overlay times are translated through the slice map.

## Step 4: start Studio (once)

```powershell
$env:TMP = "D:/temp"; $env:TEMP = "D:/temp"; $env:TMPDIR = "D:/temp"
cd <session>/remotion
bunx remotion studio --port 3000
```

(Same TMP-redirect rationale as render — Studio also creates webpack bundles in `os.tmpdir()`.)

Run via Bash with `run_in_background: true`. The studio process keeps running until user kills it. Skill should detect if it's already running (port 3000 in use) and skip starting another instance.

Report to user:
```
🎬 Remotion Studio: http://localhost:3000
preview แต่ละ highlight ใน Studio แล้วบอก "render h1" / "render all"
```

## Step 5: render trigger

Three pipelines, in order of preference:

1. **Option C — Scene-precut (default)** — ffmpeg per-scene main + Remotion overlay-only
   + ffmpeg composite. Preserves every scene-plan style and `main_zoom`. ~1.6-1.8× faster
   than Option A in measured benchmarks (h2: 31 min, h3: 28 min vs h14 Option A: 50 min,
   for similar ~120 s clips). **Requires `scene_plan.json` — produced by `video-scene-plan`
   for all new highlights.**
2. **Option A — Full Remotion** — fallback when pixel-perfect parity with React/Chrome
   rendering is needed (e.g. debugging a `wide_full` blur that looks subtly different in
   Option C). Slow, all features.
3. **Option B — Hybrid (legacy)** — superseded by Option C. Same architecture but coarser
   granularity (no shot variations). Kept for highlights built before `video-scene-plan`
   existed (h6/h8/h12/h15) when those need to be re-rendered with the faster ffmpeg path.

### Option C — Scene-precut render (default for highlights with `scene_plan.json`)

```sh
python <plugin_root>/skills/video-render/scripts/scene_precut_render.py \
  --session <session> \
  --highlight-id h<ID> \
  --candidates <session>/candidates.json \
  --fps 30 --width 1080 --height 1920 --crf 18 \
  [--skip-overlay]            # stop after ffmpeg main pass, skip Remotion overlay (smoke-test)
  [--keep-intermediate]       # keep _scene_NNN.mp4 / _precut_main.mp4 / _precut_overlay.mov
```

Pipeline (per highlight):

1. **ffmpeg per-scene** — one invocation per scene from `scene_plan.json`. Filter graph
   chosen by `style + zoom`:
   - `main_only / default | close | medium` → `scale ➜ crop` to 1080×1920 with zoom multiplier
   - `main_only / wide` → split → blurred-bg cover + fit-to-width foreground
   - `footage_full` → footage stream-looped, blurred-bg cover + crisp cover foreground.
     **Main video is NOT decoded** for these scenes (the measured 3× cutaway-slowdown in
     Option A disappears here).
   - `footage_top_half` → `vstack(footage scaled to 1080×960, main cropped + scaled to
     1080×960 with `main_zoom` multiplier)`
   - `footage_bottom_half` → main rendered as full 1080×1920 with its own shot variant,
     then `overlay(footage cover at y=960)` for bottom half
2. **ffmpeg concat** all `_scene_NNN.mp4` files (stream copy, ~1 s)
3. **ffmpeg mux audio** — pull audio from `h<ID>_slice.mp4` (which carries the original
   hook+body audio in render order)
4. **Remotion overlay-only** (`mode: "overlay_only"`) — render subtitle + super + PiP
   brolls on a transparent ProRes 4444 mov. `source.mp4` is parked out of `public/` first
   to skip the 613 MB bundle copy. **This is the bottleneck of the whole pipeline** —
   typically 60-65 % of render time because Chrome's per-frame layout/paint/composite +
   spring-animation calculations can't be avoided for the text overlays.
5. **ffmpeg composite** — `overlay` filter combines the ffmpeg main video with the
   transparent Remotion overlay → `output_scene_precut.mp4`. Decoding the ProRes 4444
   alpha track is heavier than expected (~20-25 % of render time).

Shares `ffmpeg_full_path()`, the source-park trick, and the overlay-only Remotion
pattern with `hybrid_render.py` (Option B).

**Measured render times** (1080×1920, ~118 s clips, concurrency 4):

| Highlight | Scenes | ffmpeg main | Remotion overlay | composite | TOTAL |
|---|---|---|---|---|---|
| h2 | 20 | 3 min 54 s | 20 min 16 s | 7 min | **31 min 21 s** |
| h3 | 18 | 3 min 9 s | 17 min 56 s | 6 min 40 s | **27 min 55 s** |

Compare to Option A on similar clip (h14, 24 shot rotations, 119 s): **49 min 36 s**.

**Known limitations** (file a fallback to Option A if any of these matter for your case):

- Face-track within a scene uses the MEAN of in-scene keyframes (same trade-off as
  `hybrid_render.py` — a deeply-nested piecewise expression hits ffmpeg's parser depth
  limit around 50-100 levels).
- `wide_full`'s blur (`gblur sigma=24`) and `cutaway` blur (`sigma=20`) are approximations
  of the CSS `blur(48px)` / `blur(40px)` values. Visually close, not bit-identical.
- Footage assets shorter than their scene are looped via `-stream_loop -1`. Asset
  length ≥ scene length is recommended for the cleanest result.
- `--skip-overlay` smoke-tests the filter graphs in ~3-4 min without the slow Chrome
  overlay pass. Useful when iterating on scene_plan choices.

### Option A — Full Remotion render (fallback for pixel-perfect parity)

Use when Option C's filter-graph approximations aren't acceptable for a specific highlight
(rare). All features, slowest path. Required for any pre-`video-scene-plan` highlight that
lacks a `scene_plan.json` AND uses shot variations.

```powershell
$env:TMP = "D:/temp"; $env:TEMP = "D:/temp"; $env:TMPDIR = "D:/temp"
cd <session>/remotion
bunx remotion render h<ID> ../highlights/h<ID>/output.mp4 `
  --props=../highlights/h<ID>/props.json `
  --codec h264 `
  --crf 18 `
  --pixel-format yuv420p `
  --concurrency 4
```

(bash equivalent: `TMP=D:/temp TEMP=D:/temp TMPDIR=D:/temp bunx remotion render ...`)

(Pass `--crf` and `--pixel-format` on the CLI — `remotion.config.ts` deliberately does NOT
set them globally because that would crash the hybrid prores/vp8 overlay pass.)

**Why the TMP redirect:** `remotion.config.ts` already sets `REMOTION_BUNDLE_CACHE_DIR` and
`REMOTION_BROWSER_CACHE_DIR` to `D:/temp/`, but Webpack falls back to `os.tmpdir()` for its
in-flight build scratch (the `remotion-webpack-bundle-*` dirs, ~600MB each for this template
because `public/` is copied). On Windows `os.tmpdir()` reads `$env:TEMP` which defaults to
`C:\Users\<user>\AppData\Local\Temp` (system drive). A single render can blow out C: free
space; with several concurrent or orphaned renders this is near-guaranteed. Always export
`TMP/TEMP/TMPDIR` to a path on the data drive before invoking `bunx remotion render`.

Per-frame cost = high (Chrome renders main video + all overlays per frame).
Measured for h14 (119 s, 1080×1920, 24-shot clip with shot variations): **49 min 36 s**.

### Option B — Hybrid render (legacy, no shot variations)

When user says "render h1" or "render all" (default), use the hybrid pipeline:

```sh
python <plugin_root>/skills/video-render/scripts/hybrid_render.py \
  --session <session> \
  --highlight-id h<ID> \
  --candidates <session>/candidates.json \
  --fps 30 --width 1080 --height 1920 --crf 18
```

The script does five passes:

1. **ffmpeg slice** the source into `_hybrid_hook.mp4` and `_hybrid_body.mp4` (stream copy, ~1s).
2. **ffmpeg reframe** each: `crop=W:H:'expr':'expr',scale=outW:outH` where X/Y expressions
   are piecewise-linear interpolations of the face-track keyframes from `crop.json`.
3. **ffmpeg concat** the reframed hook + body into `_hybrid_main.mp4` (matches Remotion's
   audioMap ordering — hook first, body second).
4. **Remotion render with `mode: "overlay_only"`** → `_hybrid_overlay.webm` (VP8, yuva420p,
   transparent background). Highlight.tsx skips `<AudioStitched/>` in this mode, so Remotion
   only rasterizes subtitle/super/broll layers — most frames are largely transparent and
   fast to encode.
5. **ffmpeg composite** `_hybrid_main.mp4` (video+audio) + `_hybrid_overlay.webm` (alpha
   overlay) → `output_hybrid.mp4`.

What it gives up vs Option A:
- ❌ Shot variations (`wide_full`, `split_top_broll`, `close_in`, `medium_out`) — main video
  is a single face-tracked crop pass.
- ✅ Subtitle karaoke pop, super text animations, broll PiP/cutaway/split — all preserved
  because they're rendered by Remotion on transparent bg.

What it gains:
- ✅ Main video reframe handled by raw ffmpeg (10-30× faster than Chrome per frame).
- ✅ Overlay pass renders fewer pixels per frame (mostly transparent).

Run via Bash with `run_in_background: true`.

Monitor periodically (poll background notification). When done, report:
```
✓ highlights/h<ID>/output.mp4 (X.X MB, M:SS)
```

If render fails, retry once with `--concurrency 2`. If still fails, report error and continue to next highlight.

## Render order

Render selected highlights **serially** to avoid CPU/disk contention. (Each render uses internal concurrency 4 already.)

## Edge cases

- `<session>/remotion/` exists but `node_modules/` missing → run `bun install`
- Port 3000 busy → try 3001, 3002, ... up to 3010, report which port to user
- Render output already exists → skip + report "already rendered" unless `--force`
- Disk space < expected output size → fail before render with hint to free space
- Pre-slice already done (`slice_map.json` exists) and inputs haven't changed → safe to re-run; `pre_slice.py` overwrites the slice. If you re-run after editing `cuts.json`, ALSO re-run `compose.py` so the new linear timeline reaches `props.json`.
- Mixing slice and legacy in one session: each highlight is independent — h1 can use slice while h2 stays legacy. `compose.py` decides per-highlight based on `slice_map.json` presence.
- `ENOSPC: no space left on device` mid-render → C: filled with `remotion-webpack-bundle-*` from past renders. Set `$env:TMP = $env:TEMP = $env:TMPDIR = "D:/temp"` BEFORE `bunx` (see Step 5 Option A). Old C: bundles can be deleted: `Remove-Item -Recurse C:\Users\<user>\AppData\Local\Temp\remotion-webpack-bundle-*` and `...\remotion-v*-assets*` after killing any orphan node/bunx processes.

---
name: video-render
description: Scaffold the Remotion project (first-time only), compose props.json from skill outputs (words/cuts/subtitle/super/broll/crop), start Remotion Studio in background, and trigger renders. Use when orchestrator reaches render phase or user asks "render h1" / "render all".
---

# video-render

Three sub-operations: scaffold, compose, render.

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

## Step 2: compose props.json (per highlight)

For each selected highlight:

```sh
python <plugin_root>/skills/video-render/scripts/compose.py \
  --session <session> \
  --highlight-id h<ID> \
  --candidates <session>/candidates.json \
  --fps 30 --width 1080 --height 1920
```

`compose.py` reads all JSONs, applies cuts.json to reflow timeline, and emits `<session>/highlights/h<ID>/props.json` with render-time coordinates AND source-time mappings.

## Step 3: start Studio (once)

```sh
cd <session>/remotion
bunx remotion studio --port 3000
```

Run via Bash with `run_in_background: true`. The studio process keeps running until user kills it. Skill should detect if it's already running (port 3000 in use) and skip starting another instance.

Report to user:
```
🎬 Remotion Studio: http://localhost:3000
preview แต่ละ highlight ใน Studio แล้วบอก "render h1" / "render all"
```

## Step 4: render trigger

When user says "render h1" or "render all":

```sh
cd <session>/remotion
bunx remotion render Highlight ../highlights/h<ID>/output.mp4 \
  --props=../highlights/h<ID>/props.json \
  --codec h264 \
  --crf 18 \
  --concurrency 4
```

Run via Bash with `run_in_background: true` (so user is not blocked).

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

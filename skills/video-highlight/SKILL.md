---
name: video-highlight
description: Main orchestrator for the ai-rough-cut-video plugin. Use when user asks to "ตัด highlight จาก {path}", "ทำ short จากคลิปนี้", "หา hook ในคลิป {path}", "extract highlights from video", "create vertical short". Manages the full pipeline: transcribe → rank → user-select → process selected → scaffold Remotion → render. Maintains per-session state.json for resume.
---

# video-highlight (orchestrator)

Drives the end-to-end pipeline. Calls sub-skills in correct order, maintains state, handles pause points for user interaction.

## When to invoke

- User mentions a video path with intent to make a short:
  - "ตัด highlight จาก D:\videos\meeting.mp4"
  - "ทำ short จากคลิปนี้ D:\videos\podcast-ep5.mp4"
  - "หา hook ในคลิป D:\..."
  - "extract highlights from D:\..."
  - "make me a vertical short from D:\..."

## Inputs

- `<source_video_path>` (absolute or relative, must exist)
- Optional flags from user message: `--rerun <step>`, `--force`, `--candidates N`, `--no-jumpcut`

## High-level flow

```
1. precheck (deps + source readable)
2. hash source, find/create session folder
3. load state.json (or create new)
4. transcribe_stage1                              [skip if cached + hash match]
5. loudness                                       [skip if cached]
6. rank_highlights                                [skip if cached]
7. open candidates.html in browser
8. ⏸ PAUSE — wait for user to reply "select: X, Y, Z"

9. for each selected highlight (serial):
   a. transcribe_stage2 (word-level slice)
   b. broll_research (Claude NER + fetch assets)
   c. parallel: { jumpcut, subtitle, super, reframe }
   d. compose → props.json

10. scaffold remotion (first time only)
11. start `bunx remotion studio` in background
12. ⏸ PAUSE — wait for user to say "render h1" or "render all"

13. for requested highlights, render in background (serial)
14. report output paths
```

## Step-by-step instructions

### Step 1: Precheck

Before anything else, run the precheck list. If `~/.claude/plugins/ai-rough-cut-video/setup.json` doesn't exist, instruct user to run `video-highlight-setup` first.

Verify:
- python ≥ 3.10
- bun ≥ 1.0
- plugin-root `bun install` complete → `python <plugin_root>/skills/_common/ffmpeg_helper.py info` reports `installed: true`
- FAL_KEY available (from process env OR `.env` file at cwd / `$AIRC_SESSION_DIR` / `~/.claude/plugins/ai-rough-cut-video`)
- Source video file exists and readable
- Source has audio stream (use the bundled `ffprobe` resolved via helper)
- D:\temp or `REMOTION_TEMP_ROOT` writable
- Disk has >5GB free at temp location

If any fails, stop and report actionable message.

### Step 2: Session setup

Compute source SHA-256 (first 8 chars for ID):
```sh
$hash = (Get-FileHash <source> -Algorithm SHA256).Hash.Substring(0, 16).ToLower()
```

Session folder: `./highlights/<source-basename>-<hash>/`

If folder exists, load existing `state.json`. Otherwise create folder and write initial state:

```json
{
  "session_id": "<basename>-<hash>",
  "source": "<absolute path>",
  "source_hash": "sha256:<hash>",
  "created_at": "<ISO timestamp>",
  "plugin_version": "0.1.0",
  "config_snapshot": { ... effective config ... },
  "steps": {}
}
```

### Step 3-6: Stage 1 pipeline

For each step (`transcribe_stage1`, `loudness`, `rank_highlights`):

1. Check `state.steps.<step>.status`:
   - If `done` and output file exists → mark as skipped, continue
   - Otherwise set `running` + save state
2. Invoke the corresponding skill via natural language hand-off (e.g., "Now run video-transcribe in segment mode on...")
3. On success: set `done`, write `at` timestamp
4. On failure: set `failed`, store error, decide abort vs continue based on dependency

**Stage 1 dependency:** `rank_highlights` depends on `transcribe_stage1` + `loudness` outputs. Run those first.

### Step 7-8: Selection pause

After `rank_highlights` produces `candidates.json` and `candidates.html`:

1. Open candidates.html:
   ```sh
   # Windows
   Start-Process candidates.html
   # macOS
   open candidates.html
   # Linux
   xdg-open candidates.html
   ```

2. Also write a text summary in chat for accessibility:
   ```
   🎯 พบ candidates 18 ตัว — เปิด candidates.html แล้ว
   
   เลือกหมายเลขที่อยากทำ short (เปิด HTML กดติ๊กแล้วกด Copy)
   ตอบกลับเช่น: select: 1, 5, 12
   ```

3. **Stop execution.** Wait for user reply.

### Step 9: Process each selected highlight

When user replies "select: 1, 5, 12":

1. Parse IDs from user message
2. Save to `selection.json`:
   ```json
   { "selected_ids": [1, 5, 12], "at": "..." }
   ```
3. Update state: for each ID, initialize `state.steps.h<ID>` with all pending sub-steps

For each `h<ID>` (serial across highlights — each does many steps):

1. **transcribe_stage2** — invoke `video-transcribe` with `--word --slice <body.start> <hook.end>`
2. **broll_research** — invoke `video-broll-research` (Claude NER reads words.json + fetches assets)
3. **In parallel** invoke (use parallel Agent calls if context allows, otherwise serial):
   - `video-jumpcut`
   - `video-subtitle`
   - `video-super`
   - `video-reframe`
4. **video-shot-variation** — runs after `video-reframe` is done (needs hook/body times; reads `crop.json` for sanity but doesn't depend on its content). Produces `shots.json` — 5-sec cinematic shot rotation track (wide_full / medium_out / close_in, no consecutive repeats).
5. **compose** — run `video-render/scripts/compose.py` to build props.json (now also embeds `shots`)

Update state after each sub-step.

### Step 10-12: Scaffold + Studio + render pause

After all selected highlights have `props.json` ready:

1. Check if `./highlights/<session>/remotion/` exists. If not, run `video-render` scaffold:
   - Copy `<plugin_root>/templates/remotion/` to session
   - Run `bun install` in that folder
2. Start Remotion Studio in background:
   ```sh
   cd ./highlights/<session>/remotion
   bunx remotion studio --port 3000
   ```
   Use Bash with `run_in_background: true`.
3. Report to user:
   ```
   ✓ Pipeline complete for {N} highlights
   🎬 Remotion Studio: http://localhost:3000
   
   เปิดเว็บ preview แล้วบอกเมื่อพร้อม render:
   - "render h1" — render เฉพาะ h1
   - "render all" — render ทั้งหมด
   ```
4. **Stop. Wait for user.**

### Step 13: Render

When user says "render h1" or "render all":

1. Parse target IDs
2. For each ID (serial across):
   - Update state.steps.h<ID>.render = running
   - Run `video-render` script in background:
     ```sh
     cd ./highlights/<session>/remotion
     bunx remotion render Highlight ../highlights/h<ID>/output.mp4 \
       --props=../highlights/h<ID>/props.json
     ```
   - Use Bash `run_in_background: true`
   - Monitor completion (poll or wait for background notification)
3. On render done, update state, report file size + duration

### Step 14: Final report

```
✅ Rendered:
- highlights/h1/output.mp4 (2.3 MB, 1:53)
- highlights/h5/output.mp4 (2.1 MB, 1:47)
- highlights/h12/output.mp4 (2.4 MB, 1:58)

Total cost: $0.075
Total wall time: 8 min pre-render + 38 min render
```

## Error handling

| Failure | Continue? |
|---|---|
| `precheck` fails | Stop |
| `transcribe_stage1` fails | Stop |
| `loudness` fails | Continue (skip loudness signal) |
| `rank_highlights` returns 0 | Stop + suggest manual selection |
| `h<ID>` sub-step fails | Skip that highlight, continue others |
| `render` fails | Continue other highlights, report fail at end |

Always set `status: "failed"` + `error: "<message>"` in state.json.

## Resume

If user re-invokes orchestrator on same source:
- Source hash matches → load existing state
- Skip steps with `status: done` + output file exists
- Resume from first `pending` or `failed` step
- If at PAUSE point, ask user what to do

User can force rerun: "rerun rank_highlights" → mark step pending, restart from there.

## Configuration override (per invocation)

Parse user message for flags:
- `--candidates 30` → override `rank.candidates_per_10min`
- `--no-jumpcut` → set `jumpcut.enabled: false`
- `--force` → invalidate all cached steps
- `--rerun <step>` → invalidate specific step

Effective config = CLI flags → env → user config → plugin defaults. Snapshot stored in state.json.

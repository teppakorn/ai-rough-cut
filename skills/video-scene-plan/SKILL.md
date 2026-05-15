---
name: video-scene-plan
description: Unified Claude-driven scene plan for a highlight. Replaces the legacy two-track approach (video-shot-variation rotating every 5s + video-broll-research placing assets at entity mentions). Reads the word-level transcript, asks Claude to chunk the body into ~15-22 semantically meaningful scenes, then for EACH scene picks one of {main_only, footage_full, footage_top_half, footage_bottom_half} + a main-video zoom level. Footage queries are fetched from Pexels Videos. Outputs scene_plan.json and translates into the legacy shots.json + broll.json so compose.py and the Remotion template stay unchanged. Use after Stage 2 transcription + reframe; supersedes both video-shot-variation/build_shots.py and the placement-plan phase of video-broll-research for NEW highlights.
---

# video-scene-plan

Unified scene-level decision track. **One scene = one creative decision** covering main-video framing AND any footage overlay. This collapses the historical two tracks where `shot_variation` and `broll-research` could collide on the same time range (e.g. `split_top_broll` shot under a `cutaway` broll).

## Why this exists

Previously the body was chopped every 5 seconds and a shot type was randomly picked, while broll assets were placed at entity first-mentions on a separate track. Two side effects:

- Some scenes had `split_top_broll` ON TOP of a `cutaway` broll — both layers compete for the top half.
- Editorial intent was lost — there was no place in the data model for "this 6-second beat is about land allocation, so footage_full on aerial farmland".

`video-scene-plan` collapses both tracks into one: a chronological list of scenes. Each scene self-describes what shows on screen for its duration.

## Inputs

- `<highlight>/words.json` (Stage 2 word-level transcript)
- `<highlight>/words_corrected.json` (preferred if produced by subtitle proofread)
- Hook + body ranges from `<session>/candidates.json` for this `h<ID>`
- Optional: `<session>/assets/*.mp4` — existing cached footage filenames (slug-based reuse)

## Output

- `<highlight>/scene_plan.json` (the Claude-produced plan)
- `<highlight>/shots.json` (translated; compose.py reads this unchanged)
- `<highlight>/broll.json` (translated; compose.py reads this unchanged)

The latter two are emitted by `scripts/build_scene_plan.py` and are byte-compatible with the legacy `video-shot-variation/build_shots.py` + `video-broll-research` placement outputs, so the Remotion template and `compose.py` need no changes.

## Scene styles

| Style | Renders as | Main video shown? | Zoom respected? |
|---|---|---|---|
| `main_only` | Single shot variant on main video | Yes | Yes (`wide` / `default` / `close` / `medium`) |
| `footage_full` | Footage covers entire 9:16 frame (`Broll.tsx` cutaway) | No (decoded but hidden — see render-cost note in `video-broll-research/SKILL.md`) | No |
| `footage_top_half` | Top half = footage, bottom half = main (`ReframedVideo.tsx` split_top_broll) | Yes (bottom half) | Yes (`default` / `close` / `medium` via `main_zoom`; `wide` falls back to `default`) |
| `footage_bottom_half` | Bottom half = footage, top half = main (`Broll.tsx` split_screen) | Yes (top half, main video drawn at full frame underneath) | Yes (`default` / `close` / `medium` / `wide`) — note that `wide_full`'s blurred-bg bands extend across the full frame; the broll overlay still covers the bottom half, but the visible top half of the speaker may have a blurred-bg margin |

`zoom` is honored for every style EXCEPT `footage_full` (main is hidden — zoom is undefined). For `footage_top_half` the zoom is encoded as a numeric `main_zoom` multiplier on the shot entry (1.0 / 1.3 / 0.75); the Remotion template's `ReframedVideo.tsx` multiplies this with the base face-tracked zoom in the split_top_broll branch.

## Step 1: Claude reasoning (you, the running agent)

Read `words.json`. Identify ~15-22 semantic beats inside the body. A beat ends when:

- A new claim, example, or counter-example begins
- Tone or sentence energy shifts (rhetorical question → answer, setup → punchline)
- A keyword that visualizes well appears (`ที่ดิน`, `ลูกค้า`, `20%`, brand mentions, …)

For each beat, choose:

1. **`style`** — see table above. Mix is the goal. Default proportions for a 2-min talking-head clip:
   - ~50% `main_only` (so the talking head stays grounded)
   - ~30% split styles (variety; alternate top/bottom)
   - ~15% `footage_full` (used sparingly — they hide the speaker AND waste main-video decode)
   - Avoid two consecutive footage-bearing scenes with the *same* style.
2. **`zoom`** — honored by `main_only`, `footage_top_half`, and `footage_bottom_half`. Ignored by `footage_full` (main is hidden):
   - `wide` → `wide_full` (show whole source frame with blurred bg) — for openers, big-picture statements. NOT supported on `footage_top_half` (script warns and falls back to `default`).
   - `default` → base face-tracked crop — neutral
   - `close` → 1.3× — emphasis, punchline. On `footage_top_half` rides as a `main_zoom` multiplier; on `footage_bottom_half` becomes a `close_in` shot.
   - `medium` → 0.75× — show shoulders, gestures. Same dual-encoding as `close`.
3. **`footage_query`** — for any `footage_*` style. A Pexels search string. Prefer 2-3 English nouns + a context word (`"aerial farmland fields"`, `"online shopping ecommerce phone"`). Keep portrait-friendly subjects.
4. **`slug`** — short snake_case ID used as the cached asset filename. If `<session>/assets/<slug>.mp4` already exists, the script reuses it and skips Pexels (so you can deliberately reuse footage across highlights by reusing slugs).
5. **`label_text`** — optional Thai/English caption to overlay on the footage (only honored on `footage_full` and `footage_bottom_half` via `Broll.tsx`).
6. **`intent`** — one-line note for human review; not used by the renderer.

Write `<highlight>/scene_plan.json`:

```json
{
  "version": 1,
  "highlight_id": "h14",
  "scenes": [
    {
      "src_start": 592.18,
      "src_end": 597.30,
      "style": "main_only",
      "zoom": "wide",
      "intent": "Opening — set up the capitalism analogy"
    },
    {
      "src_start": 597.30,
      "src_end": 602.30,
      "style": "footage_full",
      "footage_query": "aerial farmland fields",
      "slug": "farmland",
      "label_text": "ที่ดิน 1 ล้านไร่",
      "intent": "Visualize 1 million rai land allocation"
    }
  ]
}
```

**Hard constraints (script aborts if violated):**

- Body scenes must cover `[body.src_start, body.src_end]` contiguously — no gaps, no overlaps (±0.05 s tolerance).
- The hook range is auto-emitted by the script with `shot=default`. Do NOT include the hook in `scenes`.
- Each scene must be ≥ 2.0 s and ≤ 12.0 s.
- A scene with `style != main_only` must carry either `footage_query` OR a pre-resolved `asset_path` (e.g. `"/assets/foo.mp4"`).
- `style` must be one of `main_only | footage_full | footage_top_half | footage_bottom_half`.
- `zoom` (if present) must be one of `wide | default | close | medium`.

**Soft constraints (script prints a WARN but proceeds):**

- Two consecutive footage-bearing scenes with the same style.

## Step 2: build (Python script)

```sh
python <plugin_root>/skills/video-scene-plan/scripts/build_scene_plan.py \
  --session <session> \
  --highlight-id h<ID>
```

The script:

1. Loads `scene_plan.json`, `candidates.json`, and the session asset cache.
2. Validates structural constraints above. Aborts with a clear error list if any hard constraint fails.
3. For each footage-bearing scene without `asset_path`:
   - If `<session>/assets/<slug>.mp4` exists → reuse.
   - Else → call `pexels_video.fetch_video(footage_query, …, orientation="portrait")` and save to that path. Requires `PEXELS_API_KEY` in env or `.env`.
   - Mirror the asset into `<session>/remotion/public/assets/` if that folder exists (so `staticFile()` in the Remotion template resolves it).
4. Emits `shots.json`:
   - Hook entry first: `{src_start, src_end, shot: "default"}`.
   - Each body scene → one shots entry per the translation table below.
5. Emits `broll.json`:
   - One entry per `footage_full` (style=`cutaway`) and `footage_bottom_half` (style=`split_screen`) scene.
   - `footage_top_half` scenes embed their footage as `shots[*].broll_asset` for `split_top_broll`; they do NOT produce a broll entry.
   - `main_only` scenes produce no broll entry.

### Translation table

| Scene style + zoom | shots[] entry | broll[] entry |
|---|---|---|
| `main_only` + `wide` | `{shot: "wide_full"}` | (none) |
| `main_only` + `default` | `{shot: "default"}` | (none) |
| `main_only` + `close` | `{shot: "close_in"}` | (none) |
| `main_only` + `medium` | `{shot: "medium_out"}` | (none) |
| `footage_full` | `{shot: "default"}` | `{style: "cutaway", asset_path}` |
| `footage_top_half` + `default` | `{shot: "split_top_broll", broll_asset}` | (none) |
| `footage_top_half` + `close` | `{shot: "split_top_broll", broll_asset, main_zoom: 1.3}` | (none) |
| `footage_top_half` + `medium` | `{shot: "split_top_broll", broll_asset, main_zoom: 0.75}` | (none) |
| `footage_top_half` + `wide` | (warn → treated as `default`) | (none) |
| `footage_bottom_half` + `default` | `{shot: "default"}` | `{style: "split_screen", asset_path}` |
| `footage_bottom_half` + `close` | `{shot: "close_in"}` | `{style: "split_screen", asset_path}` |
| `footage_bottom_half` + `medium` | `{shot: "medium_out"}` | `{style: "split_screen", asset_path}` |
| `footage_bottom_half` + `wide` | `{shot: "wide_full"}` | `{style: "split_screen", asset_path}` (see caveat above) |

## Step 3: hand off

`compose.py` reads the freshly written `shots.json` + `broll.json` exactly as it does for legacy highlights. No template changes are needed for h6/h8/h12/h15.

## State update

Set `state.steps.h<ID>.scene_plan = done` with `scene_count`, `style_distribution`, `footage_fetched`, `footage_reused`, and `legacy_steps_replaced: ["shot_variation", "broll_research_placement"]`.

## Coexistence with `video-broll-research`

`video-broll-research`'s **placement phase** is superseded for new highlights. Its **NER + Pexels fetch utilities** (`providers/pexels_video.py`, `providers/*`) remain shared infrastructure and are used by `build_scene_plan.py`.

If a highlight needs entity-based PiP logos (`Facebook`, `YouTube` icon overlays) on top of scene-plan output, that's currently NOT folded in — append PiP entries to `broll.json` manually after running `build_scene_plan.py`, or call `video-broll-research` phases 1-2 separately and merge.

---
name: video-broll-research
description: LEGACY placement phase — superseded by video-scene-plan for new highlights. Extracts named entities (BRAND, PERSON, PLACE, PRODUCT) from a word-level transcript via Claude reasoning, downloads representative images from layered sources (Simple Icons / Clearbit / Wikipedia / Wikimedia / Unsplash / Pexels), and plans placement timing with rotating styles (PiP top-center, cutaway, split-screen). The provider modules (providers/pexels_video.py, scripts/fetch_assets.py) remain shared infrastructure used by video-scene-plan. Use the full three-phase flow only when rebuilding pre-scene-plan highlights or when entity-based PiP logos are needed on top of a scene-plan output.
---

# video-broll-research

> **⚠ LEGACY (placement phase only)**: For NEW highlights the
> [`video-scene-plan`](../video-scene-plan/SKILL.md) skill owns CONCEPT-style footage
> placement (cutaway / split-screen / split-top). The asset-fetching utilities here
> (`providers/pexels_video.py`, `scripts/fetch_assets.py`, `asset_strategy.json`) are
> still alive and are imported by `video-scene-plan/scripts/build_scene_plan.py`.
> The three-phase flow below is preserved so highlights built before scene-plan
> (h6/h8/h12/h15) regenerate identically; it's also still the only path for
> entity-based PiP logos (Facebook/YouTube/etc.) until scene-plan grows a PiP layer.

Three-phase: NER (Claude reasoning) → asset fetch (Python script) → placement plan (Claude reasoning).

## Inputs

- `<highlight>/words.json` (Stage 2 word-level)
- Hook + body ranges from `candidates.json`
- Config: `broll.*` (styles_rotation, min_gap_sec, consecutive_force_style, show_duration_sec, asset_strategy)

## Output

- `<highlight>/entities.json` — entities + first mention + visual hint
- `<highlight>/broll.json` — placement plan with style + timing

## Phase 1: NER (you, the running agent — reason directly, no script)

Read `<highlight>/words.json`. Identify named entities suitable for b-roll:

| Type | Examples | Skip |
|---|---|---|
| BRAND | Apple, OpenAI, Tesla, Cleverse | generic "company" |
| PERSON | Sam Altman, สมชาย, เจ้าสัว | pronouns, "ผม", "เขา" |
| PLACE | Tokyo, ภูเก็ต, Eiffel Tower | "ที่นี่", "ที่นั่น" |
| PRODUCT | ChatGPT, iPhone 16, Tesla Model 3 | "มือถือ", "รถ" |

For each entity, output:
- `text`: canonical (EN if available, e.g. "OpenAI" not "โอเพ่นเอไอ")
- `type`: BRAND / PERSON / PLACE / PRODUCT
- `first_mention_src_time`: src_start of first matching word
- `mentions`: list of all mention ranges `[{src_start, src_end}, ...]`
- `visual_hint`: 1-line description of ideal image (e.g., "OpenAI logo on white background")

Write `<highlight>/entities.json`:
```json
[
  {
    "text": "OpenAI",
    "type": "BRAND",
    "first_mention_src_time": 1772.4,
    "mentions": [{"src_start": 1772.4, "src_end": 1772.9}, {"src_start": 1801.2, "src_end": 1801.7}],
    "visual_hint": "OpenAI logo, dark or transparent background"
  }
]
```

## Phase 2: fetch assets (Python script)

```sh
python <plugin_root>/skills/video-broll-research/scripts/fetch_assets.py \
  --entities <highlight>/entities.json \
  --cache-dir ~/.cache/video-highlight/assets \
  --session-assets-dir <session>/assets \
  --strategy <plugin_root>/skills/video-broll-research/asset_strategy.json
```

The script:
1. For each entity, walks `asset_strategy[type]` providers in order until one succeeds.
2. Downloads asset to cache; symlinks/copies to session assets dir.
3. Records success/failure per entity.
4. Updates `entities.json` in place adding `asset_path`, `asset_source`, `asset_license`, `asset_attribution`.

Failures are logged but don't abort — entities without assets are dropped from broll.

## Phase 3: placement plan (you, the running agent)

Read updated `entities.json`. Build the broll list:

1. **Filter:** drop entities without `asset_path`.

2. **Generate raw broll list:**
   - For each entity, pick ONE strongest mention (typically `first_mention_src_time`).
   - Skip mentions that fall inside `[hook.src_start, hook.src_end]` (NEVER show broll in hook).
   - For each surviving mention, allocate `[mention.src_start - 0.2, mention.src_start + show_duration_sec]`.

3. **Sort by src_start.**

4. **Apply min-gap rule (`min_gap_sec` default 4):**
   - For each pair of consecutive brolls with gap < `min_gap_sec`:
     - If gap < `min_gap_sec` but >= 1.5s: keep both, but force the second's style to be `consecutive_force_style` (default `pip_top_center`)
     - If gap < 1.5s: merge into a single PiP "burst" — both shown consecutively as PiP (avoid layout flip)

5. **Style rotation:**
   - Initialize `style_idx = 0`, `last_style = None`
   - For each broll in order:
     - If forced to consecutive style (per step 4), use that
     - Else pick `styles_rotation[style_idx]` that != `last_style`; advance `style_idx`
     - Default rotation: `[pip_top_center, cutaway, split_screen]`

6. **Layout reconciliation note:**
   - PiP top-center sits BELOW the super banner. Images render at **420×420 px**, videos at
     **540×540 px** (downsized from the legacy 840 px to keep the talking head visible).
   - Cutaway: video assets cover the FULL 9:16 frame (no thumbnail box). Image assets remain
     boxed at 85%×75% with `objectFit: contain` so logos stay readable.
   - Split-screen places asset on bottom half (subtitle moves up correspondingly when active)

7. **Video b-roll assets (Pexels Videos provider):**
   - Use `providers/pexels_video.py::fetch_video(query, out_path, orientation="portrait")`
     for CONCEPT-type entities (non-NER topic illustrations).
   - Add concept entries directly to `broll.json` with `style: "cutaway"` so they fill the
     full frame; image-based BRAND logos stay on `pip_top_center`.
   - Asset filename must end in `.mp4`/`.webm`/`.mov`/`.m4v` — `Broll.tsx` auto-detects via
     extension and switches `<Img>` to `<OffthreadVideo muted>`.

Write `<highlight>/broll.json`:
```json
[
  {
    "entity": "OpenAI",
    "type": "BRAND",
    "asset_path": "../../assets/openai_logo.png",
    "asset_license": "trademark-fair-use",
    "asset_attribution": "Logo via Simple Icons (CC0)",
    "src_start": 1772.2,
    "src_end": 1774.4,
    "style": "pip_top_center",
    "label_text": "OpenAI"
  }
]
```

Sort by `src_start`.

## ⚠️ Known cost: cutaway b-roll renders ON TOP of main video (waste decode)

`Broll.tsx` cutaway style covers the entire frame (`<AbsoluteFill>` with the b-roll's
blurred bg + crisp fg), but `Highlight.tsx` still keeps `<AudioStitched>` (main video)
rendering as a sibling — so Chrome decodes + reframes + paints the main video for those
frames even though it's 100% covered by the cutaway. Per-frame waste:

- Main source decode (1280×720 → reframe → 1080×1920)
- Face-track interpolation math + CSS apply
- All for pixels that won't be seen

Measured impact (h8 profile, May 2026): cutaway frames render ~3× slower than no-broll
frames (~1.94 sec/frame vs ~0.65 sec/frame at concurrency 4).

**Mitigation (not yet implemented — TODO):** when emitting a cutaway-style b-roll, the
renderer should signal `Highlight.tsx` to hide `<AudioStitched>` for that frame range
(set width/height/opacity to 0 like trina-solar's HeyGen-audio-only trick). Audio still
plays because Remotion's audio extraction is independent of the visual element size.

For now, prefer:
- `pip_top_center` over `cutaway` when main video face is the focal point (PiP only covers
  a portion, so the wasted main render is at least visible)
- Use cutaway sparingly (1-2 per highlight) for video assets to keep total render cost down

## Phase 4: state update

Set `state.steps.h<ID>.broll_research = done` with `entity_count`, `broll_count`, and `assets_fetched`.

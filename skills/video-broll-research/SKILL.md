---
name: video-broll-research
description: Extract named entities (BRAND, PERSON, PLACE, PRODUCT) from a word-level transcript via Claude reasoning, download representative images from layered sources (Simple Icons / Clearbit / Wikipedia / Wikimedia / Unsplash / Pexels), and plan placement timing with rotating styles (PiP top-center, cutaway, split-screen). Use after Stage 2 transcription.
---

# video-broll-research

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
   - PiP top-center sits BELOW the super banner (z-order doesn't conflict)
   - Cutaway fullscreen still shows super + subtitle on top
   - Split-screen places asset on bottom half (subtitle moves up correspondingly when active)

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

## Phase 4: state update

Set `state.steps.h<ID>.broll_research = done` with `entity_count`, `broll_count`, and `assets_fetched`.

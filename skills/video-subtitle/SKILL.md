---
name: video-subtitle
description: Generate karaoke-style ONE-WORD-AT-A-TIME subtitle data from a word-level transcript. The running Claude agent performs Thai word segmentation itself (no external library) — vowel/tone clusters stay with their consonant by Claude's linguistic reasoning. Renders with Kanit Google font. Use after Stage 2 transcription + broll-research. Outputs subtitle.json with phrase line groupings + per-word timing.
---

# video-subtitle

Build subtitle data for the karaoke composition.

**Display style: `karaoke_one_word`** — only the CURRENTLY ACTIVE word is rendered on screen at any given moment, with a spring pop animation (scale 1.6× → 1.0× over 270ms). The previous word is replaced, not stacked.

**Font: Kanit** (Google Fonts) — loaded via `@remotion/google-fonts/Kanit` in the Remotion template. Supports Thai + Latin glyphs cleanly.

**Word segmentation:** YOU (the running Claude agent) do it inline. No external NLP library is used. The script `build_subtitle.py` only maps your segmented words back to char-level timestamps.

## Inputs

- `<highlight>/words.json` (Stage 2 word-level)
- `<highlight>/entities.json` (from broll-research, for proofreading)
- Hook + body ranges from `candidates.json`
- Config: `subtitle.*` (style, font, pop_scale, durations, opacities)

## Output

- `<highlight>/subtitle.json`

## Style

- `karaoke_pop` (only option in MVP)
- Each word pops in at `word_pop_scale` (1.6× default), springs to 1.0× over `word_pop_duration_ms` (270ms default)
- Words before current time: opacity `past_opacity` (0.7)
- Active word (current frame): opacity 1.0, color accent
- Future words within current line: opacity `inactive_opacity` (0.4)
- Phrases group words by:
  - Max 7 words per line
  - Break on pause > 300ms between words
  - Break on sentence-ending punctuation

## Step 1: proofread (Claude reasoning)

Read `words.json` and `entities.json`. For each word, decide if STT misspelled it given context:

1. **Known entities**: if a sequence of words approximately matches an entity (e.g., "เครเวอ" + "ร์ส" vs entity "Cleverse"), MERGE the words into one entry with the canonical entity spelling. The merged word's `src_start` = first part's start, `src_end` = last part's end.
2. **Common Thai STT errors**: fix homophone-level errors when context strongly disambiguates (e.g., "ลด" vs "หลด" — pick whichever makes the sentence make sense).
3. **DO NOT** change timestamps. DO NOT add words that aren't in the audio. DO NOT remove words (use jumpcut for that).

Rebuild a corrected words list. Save as `<highlight>/words_corrected.json` for downstream use.

## Step 2: tokenize Thai words (Claude inline) + map to timestamps

**Sub-step 2a — Claude segments the text (NO external library):**

1. Read `<highlight>/words.json` (or `words_corrected.json` if proofread).
2. Concatenate all `words[].text` into one continuous string.
3. Reason about Thai word boundaries using your linguistic knowledge:
   - Keep vowels (เ ื ิ ู า ี ุ etc.) and tone marks (่ ้ ๊ ๋) bound to their consonant.
   - Treat compound words as one token when sensible (`คนเดียว`, `ทุกอย่าง`, `ก็คือ`).
   - Keep entity names atomic (`เจ๊กกี้`, `บิตคอย`).
   - Keep ASCII clusters atomic (`AllTimeLow`, `Bitcoin`, `S&P500`, `2017`, `14,000`, `70%`).
   - Split natural particle boundaries (`ผม` / `ก็` / `ลง` / `จีน`).
4. Write the segmentation to `<highlight>/segmented.json` as either:
   - Simple form: `["ผม", "ก็", "ลง", "จีน", ...]`
   - Or with display canon: `[{"text": "บิตคอย", "display": "Bitcoin"}, ...]`
     (the `text` field MUST match the literal char sequence in the transcript;
     `display` is the cosmetic spelling rendered on screen.)
5. CRITICAL: tokens must be in the same order as they appear in the source text,
   and every token's `text` must be a verbatim substring of the concatenated chars.

**Sub-step 2b — Run the mapper script:**

```sh
python <plugin_root>/skills/video-subtitle/scripts/build_subtitle.py \
  --words <highlight>/words.json \
  --segmented <highlight>/segmented.json \
  --output <highlight>/subtitle.json \
  --line-max-words 8 \
  --phrase-gap-ms 350
```

The script walks the char-level data to recover precise `src_start`/`src_end` per word, then groups into structural lines. The display engine renders one word at a time so line grouping is only for file structure.

Each line object:
```json
{
  "src_start": <first word src_start>,
  "src_end":   <last word src_end>,
  "text":      "<joined text>",
  "words": [
    { "text": "...", "src_start": ..., "src_end": ... },
    ...
  ]
}
```

## Step 3: write subtitle.json

```json
{
  "style": "karaoke_pop",
  "font": "Noto Sans Thai Bold",
  "config": {
    "pop_scale": 1.6,
    "pop_duration_ms": 270,
    "inactive_opacity": 0.4,
    "past_opacity": 0.7,
    "active_color": "#FFFFFF"
  },
  "lines": [ ... ]
}
```

Read config from effective config — fall back to defaults above.

## Step 4: validate

- All `lines[*].words[*]` have `src_start < src_end`
- No overlaps between consecutive lines (line N+1 start >= line N end)
- All timestamps within `[body.src_start, hook.src_end]` range

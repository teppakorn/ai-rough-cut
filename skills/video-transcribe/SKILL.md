---
name: video-transcribe
description: Transcribe audio from a video using fal.ai (Wizper for segment-level, fal-ai/whisper for word-level) or ElevenLabs. Use when orchestrator calls for transcription, or user asks "transcribe this video", "ถอดเสียง". Supports two modes: --segment (Stage 1, full video, cheap) and --word (Stage 2, audio slice, word-level timestamps).
---

# video-transcribe

Transcribe an audio/video file using a configurable provider. Output JSON with timestamps in source time.

## Modes

- `--segment` — Stage 1: full source video, Wizper, segment-level (~$0.0005/min)
- `--word` — Stage 2: audio slice, fal-ai/whisper with `chunk_level: "word"` (~$0.001/min compute)
- `--slice <start_sec> <end_sec>` — used with `--word`: cut audio from source first

## Provider override

Default = `wizper` (segment) / `fal-whisper` (word). Override via:
- `--provider wizper | fal-whisper | elevenlabs`
- env var `TRANSCRIBE_PROVIDER`
- config `transcribe.provider`

## Instructions

### Stage 1 (segment, full video)

1. Identify source path and output folder (from orchestrator state).
2. Extract audio to mp3 using Remotion's bundled ffmpeg. Resolve binary path via helper first:
   ```sh
   FFMPEG=$(python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path)
   "$FFMPEG" -y -i <source> -vn -ac 1 -ar 16000 -b:a 32k <session>/audio.mp3
   ```
   (PowerShell equivalent: `$ffmpeg = python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path; & $ffmpeg -y -i <source> ...`)
3. Call the transcribe script:
   ```sh
   python <plugin_root>/skills/video-transcribe/scripts/transcribe_fal.py \
     --input <session>/audio.mp3 \
     --output <session>/transcript.json \
     --provider wizper \
     --language th \
     --max-segment-len 4 \
     --merge-chunks false
   ```
4. Validate output: file exists, has `chunks` array, has `text` field, language matches.

### Stage 2 (word-level slice)

1. Identify body range `[body.src_start, hook.src_end]` from `candidates.json` + `selection.json`.
2. Cut audio slice (precise re-encode for short clips is fast):
   ```sh
   FFMPEG=$(python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path)
   "$FFMPEG" -y -ss <body.src_start> -i <source> -to <hook.src_end> \
     -vn -ac 1 -ar 16000 -b:a 32k <highlight>/audio_slice.mp3
   ```
3. Call the transcribe script with word-level:
   ```sh
   python <plugin_root>/skills/video-transcribe/scripts/transcribe_fal.py \
     --input <highlight>/audio_slice.mp3 \
     --output <highlight>/words.json \
     --provider fal-whisper \
     --chunk-level word \
     --language th \
     --src-offset <body.src_start>
   ```
   The `--src-offset` flag tells the script to add this offset to every timestamp so they remain in source time.
4. Validate output: file has `words` array, all words have `src_start`/`src_end`/`text`.

## Cost estimation

Report to state.json:
```json
"cost_usd": <estimated cost>
```

- Wizper: `audio_duration_min * 0.0005`
- fal-whisper: roughly `audio_duration_min * 0.0067` (compute-time based, varies)
- ElevenLabs Scribe: `audio_duration_min * 0.0067`

## Error handling

- `FAL_KEY` missing → fail clearly, suggest `video-highlight-setup`
- API 429 → retry 3× with backoff 5s/15s/45s
- API 5xx → retry 2× with backoff
- Network timeout → fail with hint to check connection
- Audio file >25MB and provider is `whisper-1` (OpenAI legacy) → fail with hint to use `wizper`

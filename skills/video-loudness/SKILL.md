---
name: video-loudness
description: Detect loud moments in a video using ffmpeg's EBU R128 loudness filter. Use when orchestrator needs audio peaks for highlight ranking. Outputs loud_segments.json with 500ms-sampled LUFS values and peak detection.
---

# video-loudness

Parse ffmpeg ebur128 output → JSON with loudness samples and peaks.

## Instructions

Compute loudness in Python by decoding the audio via the available ffmpeg
(Remotion's bundled build, resolved by the helper) and computing RMS-based
dBFS per 500ms window.

Why not ffmpeg `ebur128` filter? Remotion's bundled ffmpeg is a stripped
build without `ebur128`. RMS dBFS is a close-enough proxy for highlight
ranking — we only care about relative loudness, not calibrated LUFS.

```sh
python <plugin_root>/skills/video-loudness/scripts/loudness.py \
  --input <session>/audio.mp3 \
  --output <session>/loud_segments.json
```

(You can also pass the original video to `--input`; ffmpeg will decode
audio from it directly. mp3 is preferred to avoid re-decoding.)

Validate: `loud_segments.json` has `samples` array and `peaks` array.

## Performance

- For 1hr video: ~3-10 seconds (numpy + ffmpeg pipe)
- Output file is small (~50KB for 1hr video at 500ms sampling)

## Error handling

- Source has no audio stream → ffmpeg will produce empty log → parser produces empty `samples` → warn user
- Log parse error → fail with hint to manually inspect log file

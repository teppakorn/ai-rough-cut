# ai-rough-cut-video

Claude Code plugin for cutting highlights from long videos into vertical shorts (9:16, ≤120s) with auto subtitle, super, b-roll, and face-aware reframing.

## Features

- **Cherry-picked hook** — strongest 3-second punchline placed at start (non-linear edit pattern)
- **Karaoke subtitle** — word-by-word with spring pop animation, Claude-proofread for "ตัวสะกดไม่เพี้ยน"
- **Super banner** — 2× subtitle size, accent color, ~1 every 10s of body
- **B-roll** — auto NER (brand/person/place/product) → logo / portrait / landmark; rotate 3 styles (PiP / cutaway / split-screen)
- **Face-aware reframe** — landscape → vertical via MediaPipe BlazeFace + PySceneDetect
- **Jump cut** — configurable aggressiveness (0-3) for filler / repeat / long pause removal

## Install (manual, MVP)

```sh
git clone https://github.com/your-org/claude-plugin-ai-rough-cut-video.git ~/.claude/plugins/ai-rough-cut-video
```

System dependencies (must be in PATH):
- `python` ≥ 3.10
- `node` ≥ 18
- `bun` ≥ 1.0  (`irm bun.sh/install.ps1 | iex` on Windows, `curl -fsSL https://bun.sh/install | bash` on macOS/Linux)

ffmpeg / ffprobe are **NOT** required system-wide — they ship bundled with Remotion 4+ and are installed via `bun install` at the plugin root during setup. Invoke via `bunx remotion ffmpeg` / `bunx remotion ffprobe`.

Env vars:
- `FAL_KEY` (required) — get from https://fal.ai/dashboard/keys
- `REMOTION_TEMP_ROOT` (optional, default `D:\temp`)
- `ELEVENLABS_API_KEY` (optional, for diarization)
- `UNSPLASH_ACCESS_KEY` (optional, for stock photo b-roll)
- `PEXELS_API_KEY` (optional)

## First-run setup

```
[user] "setup ai rough cut video plugin"
```

This runs `video-highlight-setup` skill — checks deps, installs Python packages, downloads MediaPipe model, validates `D:\temp`.

## Usage

```
[user] "ตัด highlight จาก D:\videos\meeting.mp4"
```

Workflow:
1. Plugin transcribes + analyzes loudness (~1 min for 1hr source)
2. Spawns parallel subagents to rank highlights → produces `candidates.html`
3. Opens browser → you pick checkboxes → click Copy → paste back in chat
4. Plugin processes each selected highlight (stage 2 word-level + jumpcut + subtitle + super + b-roll + reframe)
5. Scaffolds Remotion project + starts Studio (`localhost:3000`) — you preview
6. Say "render h1" or "render all" → background render → mp4 outputs

## Cost (per 1hr source, 3 selected highlights)

- Wizper Stage 1: $0.03
- fal-ai/whisper Stage 2 (3 slices × ~$0.015): $0.045
- **Total: ~$0.075 (~2.7 บาท)**

## Output

```
./highlights/<session>/highlights/h1/output.mp4   (1080×1920, ≤120s, h264 crf18)
```

## Documentation

- [docs/PLAN.md](docs/PLAN.md) — full design plan + locked decisions log

## License

MIT

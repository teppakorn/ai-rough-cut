---
name: video-highlight-setup
description: First-run setup wizard for ai-rough-cut-video plugin. Use when the user asks to "setup ai rough cut video", "setup highlight plugin", "ตั้งค่า plugin", or runs this plugin for the first time. Checks system dependencies (ffmpeg, python, node, bun), installs Python packages, downloads MediaPipe BlazeFace model, validates FAL_KEY env var, ensures D:\temp exists.
---

# video-highlight-setup

Interactive setup wizard. Run once before first use of `video-highlight`.

## When to invoke

- User asks: "setup video highlight", "ตั้งค่า plugin", "setup ai rough cut", "init plugin"
- Or `video-highlight` orchestrator finds `~/.claude/plugins/ai-rough-cut-video/setup.json` missing or stale (version mismatch)

## Steps (run in order, halt on error with actionable hint)

### 1. Check system dependencies

Run each via Bash and parse output:

```sh
python --version         # expect 3.10+
node --version           # expect 18+
bun --version            # expect 1.0+
```

If missing or version too low, **stop and report**:
- python missing → "Install Python 3.10+ from https://python.org"
- node missing → "Install Node 18+ from https://nodejs.org"
- bun missing → "Install Bun: PowerShell `irm bun.sh/install.ps1 | iex` (Windows) or `curl -fsSL https://bun.sh/install | bash` (macOS/Linux)"

**Note:** `ffmpeg` / `ffprobe` are NOT system requirements — they ship bundled with Remotion 4+ and are installed by step 3 below via `bun install` at the plugin root.

### 2. Install Python packages

```sh
pip install -r <plugin_root>/requirements.txt
```

Where `<plugin_root>` is the plugin's installation directory (e.g., `~/.claude/plugins/ai-rough-cut-video/`).

If install fails, suggest using a virtualenv or `--user` flag.

### 2b. Install plugin-root JS packages (brings Remotion + bundled ffmpeg/ffprobe)

```sh
cd <plugin_root>
bun install
```

This installs `remotion` and `@remotion/renderer` at the plugin root. Remotion 4+ ships platform-specific binaries that include FFmpeg and FFprobe. After this step the binaries live at:
- Windows x64: `<plugin_root>/node_modules/@remotion/compositor-win32-x64-msvc/ffmpeg.exe` (and ffprobe.exe)
- Linux x64: `<plugin_root>/node_modules/@remotion/compositor-linux-x64-gnu/ffmpeg`
- Linux arm64: `<plugin_root>/node_modules/@remotion/compositor-linux-arm64-gnu/ffmpeg`
- macOS arm64: `<plugin_root>/node_modules/@remotion/compositor-darwin-arm64/ffmpeg`
- macOS x64: `<plugin_root>/node_modules/@remotion/compositor-darwin-x64/ffmpeg`

The helper at `skills/_common/ffmpeg_helper.py` resolves the correct path per platform:

```sh
python <plugin_root>/skills/_common/ffmpeg_helper.py info
# → JSON with ffmpeg + ffprobe absolute paths

python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path
# → /abs/path/to/ffmpeg(.exe)
```

Verify:
```sh
$($FFMPEG = python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path)
& $FFMPEG -version
```

Should print `ffmpeg version n7.1` (or similar).

### 3. Download MediaPipe BlazeFace model

```sh
python -c "
import os, urllib.request
cache = os.path.expanduser('~/.cache/video-highlight/models')
os.makedirs(cache, exist_ok=True)
path = os.path.join(cache, 'blaze_face_short_range.tflite')
if not os.path.exists(path):
    urllib.request.urlretrieve(
        'https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite',
        path
    )
    print(f'Downloaded to {path}')
else:
    print(f'Already exists at {path}')
"
```

### 4. Check FAL_KEY

FAL_KEY is read in this order:
1. process env var `$env:FAL_KEY` / `$FAL_KEY`
2. `./.env` at the user's cwd
3. `$AIRC_SESSION_DIR/.env`
4. `~/.claude/plugins/ai-rough-cut-video/.env`

Check via Python so .env is also seen:

```sh
python -c "
import sys; sys.path.insert(0, '<plugin_root>/skills')
from _common.env_loader import load_env
import os
load_env()
print('FAL_KEY:', 'set' if os.environ.get('FAL_KEY') else 'MISSING')
"
```

If missing: ask user where they want to put it (project `.env` is simplest for per-project usage; plugin-install `.env` is global). Then write:
```
FAL_KEY=fal-xxxxxxxxxx
```
to the chosen path with restrictive permissions.

For persistent system env var (works in all shells without dotenv), suggest `setx FAL_KEY fal-xxxxxxxxxx` (Windows) or `export FAL_KEY=...` in `~/.bashrc` / `~/.zshrc` (POSIX). Either method works — pick one.

### 5. Ensure Remotion temp dir exists

```powershell
$temp = $env:REMOTION_TEMP_ROOT
if (-not $temp) { $temp = "D:\temp" }
if (-not (Test-Path $temp)) {
  Write-Host "Creating $temp..."
  New-Item -ItemType Directory -Path $temp | Out-Null
}
```

If creation fails (permission/drive missing), report and ask user to pick a different location.

### 6. Optional sample test

Ask user: "Run a quick test on a 30s demo clip? (y/n)"

If yes:
- Download `https://github.com/your-org/claude-plugin-ai-rough-cut-video/raw/main/samples/demo.mp4` to `~/.cache/video-highlight/samples/demo.mp4`
- Run `video-transcribe` Stage 1 on it as smoke test
- Report success
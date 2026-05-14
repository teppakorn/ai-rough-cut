---
name: video-highlight-uninstall
description: Uninstall the ai-rough-cut-video plugin. Use when user asks to "uninstall video highlight plugin", "remove plugin", or "ลบ plugin". Asks per-item confirmation before deleting cache, config, sessions, or temp directories.
---

# video-highlight-uninstall

Clean removal with per-item confirmation.

## Items to potentially remove

Ask user for each (default = yes for plugin code, no for user data):

| Item | Path | Default | Notes |
|---|---|---|---|
| Plugin source | `~/.claude/plugins/ai-rough-cut-video/` | ✅ yes | the plugin itself |
| Cache + models | `~/.cache/video-highlight/` (~440MB) | ✅ yes | MediaPipe model + asset cache |
| Setup state | `~/.claude/plugins/ai-rough-cut-video/setup.json` | ✅ yes | (deleted with plugin source) |
| User config | `~/.claude/plugins/ai-rough-cut-video/config.yml` | ❓ ask | user customizations |
| Session folders | `./highlights/` in user's working dirs | ❌ no | user's content — don't auto-delete |
| Remotion temp | `D:\temp\remotion-*` | ❌ no | may contain other Remotion work |

## Steps

### 1. List with checkboxes in chat

Show the table above. Ask user: "ระบุข้อที่ต้องการลบ (เช่น '1, 2, 4') — default = 1, 2, 3"

### 2. Confirm

After user picks, echo back:
> Will delete:
> - Plugin source: ~/.claude/plugins/ai-rough-cut-video/
> - Cache: ~/.cache/video-highlight/ (~440MB)
>
> ⚠️ This is irreversible. Continue? (yes/no)

### 3. Execute

For each confirmed item, run delete (PowerShell `Remove-Item -Recurse -Force` on Windows, `rm -rf` on POSIX). Catch and report individual failures, continue on others.

### 4. Report

> ✓ Removed plugin source
> ✓ Removed cache (442 MB freed)
> ⓘ Kept session folders at `./highlights/` (delete manually if desired)
>
> Plugin uninstalled. To reinstall: git clone ... ~/.claude/plugins/ai-rough-cut-video

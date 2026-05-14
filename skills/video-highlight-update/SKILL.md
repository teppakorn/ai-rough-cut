---
name: video-highlight-update
description: Update the ai-rough-cut-video plugin from GitHub. Use when user asks to "update video highlight plugin", "อัปเดต plugin", or "pull latest". Runs git pull, reinstalls Python and Node dependencies if their lock files changed.
---

# video-highlight-update

Manual update from GitHub. Single-user, non-marketplace MVP.

## Steps

### 1. Find plugin root

`~/.claude/plugins/ai-rough-cut-video/` (standard) or use `claude plugin path ai-rough-cut-video` if available.

### 2. Check current version

Read `plugin.json` → `version` field. Cache as `OLD_VERSION`.

### 3. Git pull

```sh
cd <plugin_root>
git pull --ff-only
```

If conflict or non-FF, abort and ask user to manually resolve.

### 4. Read new version

Read `plugin.json` → `NEW_VERSION`.

If `OLD_VERSION == NEW_VERSION`, report "Already up to date" and exit.

### 5. Reinstall Python deps if requirements changed

```sh
# detect if requirements.txt diffs in the pull
git diff <OLD_SHA>..HEAD --name-only | grep -q requirements.txt
```

If yes:
```sh
pip install -r requirements.txt --upgrade
```

### 6. Clear Remotion bundle cache (forces rebuild)

```sh
rm -rf $REMOTION_TEMP_ROOT/remotion-bundle
```

(Or `D:\temp\remotion-bundle` if env not set.)

### 7. Update setup.json

Bump `version` field in `~/.claude/plugins/ai-rough-cut-video/setup.json`.

### 8. Report

> Updated from v0.1.0 → v0.2.0
> Changelog: <link to GitHub release>

#!/usr/bin/env python3
"""
Scaffold a Remotion project from the bundled template.

Steps:
1. Copy templates/remotion/ → <target>/
2. Patch remotion.config.ts with REMOTION_TEMP_ROOT
3. Run `bun install`

Usage:
  python scaffold.py --template <plugin_root>/templates/remotion \\
    --target <session>/remotion \\
    --temp-root D:/temp \\
    --width 1080 --height 1920 --fps 30
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--template", required=True, help="path to templates/remotion")
    p.add_argument("--target", required=True, help="destination folder")
    p.add_argument("--temp-root", default="D:/temp")
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--skip-install", action="store_true")
    args = p.parse_args()

    template = Path(args.template)
    target = Path(args.target)

    if not template.exists():
        print(f"ERROR: template not found: {template}", file=sys.stderr)
        return 1

    if target.exists():
        print(f"[scaffold] target exists, will not overwrite: {target}", file=sys.stderr)
    else:
        print(f"[scaffold] copying {template} → {target}", file=sys.stderr)
        shutil.copytree(template, target)

    # Patch remotion.config.ts — replace placeholders
    config_path = target / "remotion.config.ts"
    if config_path.exists():
        content = config_path.read_text(encoding="utf-8")
        content = content.replace("__TEMP_ROOT__", args.temp_root.replace("\\", "/"))
        content = content.replace("__WIDTH__", str(args.width))
        content = content.replace("__HEIGHT__", str(args.height))
        content = content.replace("__FPS__", str(args.fps))
        config_path.write_text(content, encoding="utf-8")
        print(f"[scaffold] patched {config_path}", file=sys.stderr)

    # patch src/Root.tsx fps/width/height too
    root_path = target / "src" / "Root.tsx"
    if root_path.exists():
        content = root_path.read_text(encoding="utf-8")
        content = content.replace("__WIDTH__", str(args.width))
        content = content.replace("__HEIGHT__", str(args.height))
        content = content.replace("__FPS__", str(args.fps))
        root_path.write_text(content, encoding="utf-8")
        print(f"[scaffold] patched {root_path}", file=sys.stderr)

    if args.skip_install:
        print("[scaffold] --skip-install: leaving bun install to caller", file=sys.stderr)
        return 0

    print("[scaffold] running bun install...", file=sys.stderr)
    try:
        subprocess.run(
            ["bun", "install"],
            cwd=str(target),
            check=True,
        )
    except subprocess.CalledProcessError as e:
        print(f"ERROR: bun install failed: {e}", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print(
            "ERROR: bun not found in PATH. Install: "
            "`irm bun.sh/install.ps1 | iex` (Windows) or "
            "`curl -fsSL https://bun.sh/install | bash` (macOS/Linux)",
            file=sys.stderr,
        )
        return 1

    print("[scaffold] OK", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

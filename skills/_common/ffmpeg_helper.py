"""
Resolve ffmpeg / ffprobe binaries bundled with Remotion 4+.

Remotion installs platform-specific compositor packages that include native ffmpeg/ffprobe
binaries at:
    <plugin_root>/node_modules/@remotion/compositor-<platform>/{ffmpeg,ffprobe}[.exe]

Usage as a library:
    from _common.ffmpeg_helper import ffmpeg_path, ffprobe_path
    import subprocess
    subprocess.run([ffmpeg_path(), "-i", "in.mp4", "-vn", "out.mp3"], check=True)

Usage as a CLI (for SKILL.md instructions to capture path):
    python <plugin_root>/skills/_common/ffmpeg_helper.py ffmpeg-path
    python <plugin_root>/skills/_common/ffmpeg_helper.py ffprobe-path
    python <plugin_root>/skills/_common/ffmpeg_helper.py info
"""
from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path


def plugin_root() -> Path:
    """Return path to the plugin root (where package.json + plugin.json live)."""
    override = os.environ.get("AIRC_PLUGIN_ROOT")
    if override:
        return Path(override).resolve()
    # this file is at <root>/skills/_common/ffmpeg_helper.py
    return Path(__file__).resolve().parents[2]


def _compositor_pkg_name() -> str:
    """Map current OS+arch to the Remotion compositor package directory name."""
    system = platform.system().lower()       # 'windows', 'linux', 'darwin'
    machine = platform.machine().lower()      # 'amd64', 'x86_64', 'aarch64', 'arm64'

    if system == "windows":
        # only x64 builds shipped at time of writing
        return "compositor-win32-x64-msvc"
    if system == "linux":
        if machine in ("aarch64", "arm64"):
            return "compositor-linux-arm64-gnu"
        return "compositor-linux-x64-gnu"
    if system == "darwin":
        if machine in ("arm64", "aarch64"):
            return "compositor-darwin-arm64"
        return "compositor-darwin-x64"
    raise RuntimeError(f"Unsupported platform: system={system} machine={machine}")


def _compositor_dir() -> Path:
    return plugin_root() / "node_modules" / "@remotion" / _compositor_pkg_name()


def _bin_suffix() -> str:
    return ".exe" if platform.system().lower() == "windows" else ""


def ffmpeg_path() -> str:
    p = _compositor_dir() / f"ffmpeg{_bin_suffix()}"
    if p.exists():
        return str(p)
    # fallback to system ffmpeg
    return "ffmpeg"


def ffprobe_path() -> str:
    p = _compositor_dir() / f"ffprobe{_bin_suffix()}"
    if p.exists():
        return str(p)
    return "ffprobe"


def is_installed() -> bool:
    """True if Remotion's bundled binaries are present at plugin root."""
    return (_compositor_dir() / f"ffmpeg{_bin_suffix()}").exists()


def info() -> dict:
    return {
        "plugin_root": str(plugin_root()),
        "compositor_pkg": _compositor_pkg_name(),
        "compositor_dir": str(_compositor_dir()),
        "ffmpeg": ffmpeg_path(),
        "ffprobe": ffprobe_path(),
        "installed": is_installed(),
    }


def _main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else "info"
    if arg == "ffmpeg-path":
        print(ffmpeg_path())
    elif arg == "ffprobe-path":
        print(ffprobe_path())
    elif arg in ("info", "--info", "-i"):
        print(json.dumps(info(), indent=2))
    else:
        print(f"unknown arg: {arg}", file=sys.stderr)
        print("usage: ffmpeg_helper.py [ffmpeg-path|ffprobe-path|info]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main())

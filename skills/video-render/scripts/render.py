#!/usr/bin/env python3
"""
Trigger a Remotion render in a session.

Usage:
  python render.py --session <session> --highlight-id h1 \\
    --codec h264 --crf 18 --concurrency 4
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--codec", default="h264")
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--composition", default="Highlight")
    args = p.parse_args()

    session = Path(args.session)
    hid = args.highlight_id

    remotion_dir = session / "remotion"
    if not remotion_dir.exists():
        print(f"ERROR: remotion folder missing: {remotion_dir}. Run scaffold first.", file=sys.stderr)
        return 1

    props_path = session / "highlights" / hid / "props.json"
    if not props_path.exists():
        print(f"ERROR: props.json missing: {props_path}. Run compose first.", file=sys.stderr)
        return 1

    output_path = session / "highlights" / hid / "output.mp4"

    cmd = [
        "bunx",
        "remotion",
        "render",
        args.composition,
        str(output_path.absolute()),
        f"--props={props_path.absolute()}",
        f"--codec={args.codec}",
        f"--crf={args.crf}",
        f"--concurrency={args.concurrency}",
        "--overwrite",
    ]
    print(f"[render] running: {' '.join(cmd)}", file=sys.stderr)
    print(f"[render] cwd: {remotion_dir}", file=sys.stderr)

    # Slice mode: props.path points at /h<ID>_slice.mp4, so source.mp4 in public/ is unused
    # but Remotion's bundler still copies it (~290MB → ~613MB depending on source). Park it
    # out of public/ during render to skip the bundle copy. Mirrors hybrid_render.py's logic.
    slice_map = session / "highlights" / hid / "slice_map.json"
    public_source = remotion_dir / "public" / "source.mp4"
    parked: Path | None = None
    if slice_map.exists() and public_source.exists():
        parked = remotion_dir.parent / "_source_parked.mp4"
        if parked.exists():
            parked.unlink()
        public_source.rename(parked)
        print(f"[render] parked source.mp4 → {parked} (slice mode, skips bundle copy)", file=sys.stderr)

    try:
        subprocess.run(cmd, cwd=str(remotion_dir), check=True)
    except subprocess.CalledProcessError as e:
        print(f"ERROR: render failed with exit code {e.returncode}", file=sys.stderr)
        return e.returncode
    except FileNotFoundError:
        print("ERROR: bunx not found in PATH (install bun: https://bun.sh)", file=sys.stderr)
        return 1
    finally:
        if parked and parked.exists():
            parked.rename(public_source)
            print(f"[render] restored {public_source}", file=sys.stderr)

    if output_path.exists():
        size_mb = output_path.stat().st_size / (1024 * 1024)
        print(f"[render] OK → {output_path} ({size_mb:.1f} MB)", file=sys.stderr)
    else:
        print(f"ERROR: render completed but output missing: {output_path}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

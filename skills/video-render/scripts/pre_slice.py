#!/usr/bin/env python3
"""
Pre-slice source.mp4 into a contiguous mp4 containing only the hook + body
(with jumpcut ranges from cuts.json removed). Remotion then plays this slice
linearly without seeking across cuts.

Outputs:
  - <session>/remotion/public/h<ID>_slice.mp4   (hardlink target served via staticFile)
  - <session>/highlights/h<ID>/slice_map.json   (maps original src_time → slice_time)

After this, compose.py detects slice_map.json and emits a props.json with:
  - source.path = "/h<ID>_slice.mp4"
  - audioMap = single linear segment (no seek logic needed at Remotion side)

Effect (measured on h15, 119s highlight):
  - source.mp4 613MB → slice 25MB (~24× smaller bundle)
  - Remotion plays slice linearly → no per-frame seek decode overhead

Usage:
  python pre_slice.py --session <session> --highlight-id h1 \
    --candidates <session>/candidates.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def ffmpeg_path() -> str:
    helper = Path(__file__).resolve().parents[2] / "_common" / "ffmpeg_helper.py"
    return subprocess.check_output(
        [sys.executable, str(helper), "ffmpeg-path"], text=True
    ).strip()


def run(cmd: list, env: dict | None = None, cwd: str | None = None) -> None:
    print(f"[pre_slice] $ {' '.join(str(c) for c in cmd)}", file=sys.stderr)
    r = subprocess.run(cmd, env=env, cwd=cwd)
    if r.returncode != 0:
        raise SystemExit(f"command failed: {cmd[0]} exit {r.returncode}")


def build_segments(hook: dict, body: dict, cuts: list[dict]) -> list[dict]:
    """Ordered slice segments: hook first, then body chunks with cuts removed."""
    segments = [{"src_start": hook["src_start"], "src_end": hook["src_end"]}]
    body_start = body["src_start"]
    body_end = body["src_end"]

    body_cuts = []
    for c in sorted(cuts, key=lambda x: x["src_start"]):
        cs = max(c["src_start"], body_start)
        ce = min(c["src_end"], body_end)
        if ce > cs:
            body_cuts.append({"src_start": cs, "src_end": ce})

    cur = body_start
    for c in body_cuts:
        if c["src_start"] > cur:
            segments.append({"src_start": cur, "src_end": c["src_start"]})
        cur = c["src_end"]
    if body_end > cur:
        segments.append({"src_start": cur, "src_end": body_end})
    return segments


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--candidates", required=True)
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--preset", default="veryfast")
    p.add_argument("--keep-intermediate", action="store_true")
    args = p.parse_args()

    session = Path(args.session).resolve()
    hid = args.highlight_id
    h_dir = session / "highlights" / hid
    h_dir.mkdir(parents=True, exist_ok=True)

    try:
        cid = int(hid.lstrip("h"))
    except ValueError:
        print(f"ERROR: bad highlight id {hid}", file=sys.stderr)
        return 1

    cands = json.loads(Path(args.candidates).read_text(encoding="utf-8")).get("candidates", [])
    cand = next((c for c in cands if c["id"] == cid), None)
    if not cand:
        print(f"ERROR: candidate id {cid} not found", file=sys.stderr)
        return 1
    hook = {"src_start": cand["src_start"], "src_end": cand["src_end"]}
    body = cand["body"]

    cuts_path = h_dir / "cuts.json"
    cuts = json.loads(cuts_path.read_text(encoding="utf-8")) if cuts_path.exists() else []

    segs = build_segments(hook, body, cuts)
    if not segs:
        print("ERROR: no segments to slice", file=sys.stderr)
        return 1

    source = session / "source.mp4"
    if not source.exists():
        print(f"ERROR: source missing: {source}", file=sys.stderr)
        return 1

    ffmpeg = ffmpeg_path()
    env = os.environ.copy()
    env["TMP"] = env["TEMP"] = env["TMPDIR"] = "D:/temp"

    # Per-segment extraction — re-encode because cuts rarely land on keyframes.
    # All segments encoded with identical params so concat demuxer can stream-copy.
    print(f"[pre_slice] extracting {len(segs)} segment(s)...", file=sys.stderr)
    seg_files: list[Path] = []
    slice_segments: list[dict] = []
    cursor = 0.0
    for i, s in enumerate(segs):
        dur = s["src_end"] - s["src_start"]
        seg_file = h_dir / f"_slice_seg_{i:03d}.mp4"
        run(
            [
                ffmpeg, "-y",
                "-ss", f"{s['src_start']}",
                "-i", str(source),
                "-to", f"{dur}",
                "-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf),
                "-c:a", "aac", "-b:a", "128k",
                "-avoid_negative_ts", "make_zero",
                str(seg_file),
            ],
            env=env,
        )
        seg_files.append(seg_file)
        slice_segments.append({
            "original_src_start": s["src_start"],
            "original_src_end": s["src_end"],
            "slice_start": cursor,
            "slice_end": cursor + dur,
        })
        cursor += dur

    slice_duration = cursor

    print(f"[pre_slice] concat {len(seg_files)} segment(s) → slice ({slice_duration:.2f}s)...", file=sys.stderr)
    concat_list = h_dir / "_slice_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{f.name}'" for f in seg_files) + "\n",
        encoding="utf-8",
    )
    slice_path = h_dir / f"{hid}_slice.mp4"
    run(
        [
            ffmpeg, "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy", str(slice_path),
        ],
        cwd=str(h_dir),
        env=env,
    )

    # Hardlink into remotion/public/ so staticFile("/h<ID>_slice.mp4") serves it.
    public_dir = session / "remotion" / "public"
    public_dir.mkdir(parents=True, exist_ok=True)
    public_path = public_dir / f"{hid}_slice.mp4"
    if public_path.exists():
        public_path.unlink()
    try:
        os.link(slice_path, public_path)
        print(f"[pre_slice] hardlinked → {public_path}", file=sys.stderr)
    except OSError as e:
        print(f"[pre_slice] hardlink failed ({e}), copying...", file=sys.stderr)
        shutil.copy(slice_path, public_path)

    slice_map_path = h_dir / "slice_map.json"
    slice_map_path.write_text(
        json.dumps(
            {
                "slice_path": f"/{hid}_slice.mp4",
                "slice_duration": slice_duration,
                "segments": slice_segments,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    if not args.keep_intermediate:
        for f in seg_files:
            try:
                f.unlink()
            except Exception:
                pass
        try:
            concat_list.unlink()
        except Exception:
            pass

    size_mb = slice_path.stat().st_size / (1024 * 1024)
    print(
        f"[pre_slice] DONE → {slice_path} ({size_mb:.1f} MB, {slice_duration:.2f}s, {len(segs)} segs)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

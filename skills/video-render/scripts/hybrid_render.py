#!/usr/bin/env python3
"""
Hybrid render (Option B) — slice + ffmpeg reframe + Remotion overlay + ffmpeg composite.

Pipeline:
  1. ffmpeg slice source.mp4 to [body.src_start, hook.src_end] WITH audio (stream copy, ~1s)
  2. ffmpeg reframe: crop (face-tracked via crop.json) + scale to target → main.mp4
  3. Reorder slice so HOOK plays first (matches Remotion audioMap convention)
  4. Remotion render with mode="overlay_only" → overlay.webm (vp8 alpha)
  5. ffmpeg composite: main.mp4 + overlay.webm → output.mp4 (h264 + AAC)

Why this is faster than full Remotion render:
  - Remotion frame pipeline (Chrome render → screenshot) skips main video entirely
  - Most overlay frames are mostly transparent — fast to rasterize + encode
  - Main video gets a normal ffmpeg pass (10-30× faster than Chrome rendering)

What it can't do (acceptable trade-off):
  - No shot variation (wide_full / split_top_broll / close_in / medium_out)
  - Face-track interpolation uses ffmpeg crop expressions (smooth enough for talking head)

Usage:
  python hybrid_render.py --session <session> --highlight-id h12 \\
    --candidates <session>/candidates.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def ffmpeg_path() -> str:
    """Remotion's bundled ffmpeg — has `crop`, `scale`, `concat` (used for slice+reframe+concat
    steps). Lacks `overlay` so it cannot be used for the final composite — see ffmpeg_full_path()."""
    helper = Path(__file__).resolve().parents[2] / "_common" / "ffmpeg_helper.py"
    out = subprocess.check_output([sys.executable, str(helper), "ffmpeg-path"], text=True).strip()
    return out


def ffmpeg_full_path() -> str:
    """Full-featured ffmpeg (via imageio_ffmpeg) for the `overlay` filter that the bundled
    Remotion build is missing. Falls back to system ffmpeg if imageio_ffmpeg unavailable."""
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"  # rely on PATH


def run(cmd: list[str], cwd: str | None = None, env: dict | None = None) -> float:
    """Run cmd, return elapsed seconds. Raise on non-zero."""
    print(f"[hybrid] $ {' '.join(str(c) for c in cmd)}", file=sys.stderr)
    t0 = time.time()
    res = subprocess.run(cmd, cwd=cwd, env=env)
    if res.returncode != 0:
        raise SystemExit(f"command failed: exit {res.returncode}")
    return time.time() - t0


def build_crop_xy(keyframes: list[dict], cw: float, ch: float,
                  src_w: int, src_h: int) -> tuple[float, float]:
    """Static crop window center = mean of all keyframes.

    For talking-head sources the face barely moves (typical variance < 100 px), so a
    single static crop is visually indistinguishable from smooth face-track interpolation
    and avoids the cost of generating a deeply-nested ffmpeg `crop=...:'if(...)'` expression
    (ffmpeg's expression parser fails around ~50-100 levels of nesting).

    If your source has significant head motion, swap this for a piecewise-linear expression —
    but keep total expression depth under ~50 levels (e.g. by binning keyframes into 1-2s
    buckets first).
    """
    xs = [k["x_center"] for k in keyframes]
    ys = [k["y_center"] for k in keyframes]
    x_center = sum(xs) / len(xs) if xs else src_w / 2
    y_center = sum(ys) / len(ys) if ys else src_h / 2
    cx = max(0.0, min(src_w - cw, x_center - cw / 2))
    cy = max(0.0, min(src_h - ch, y_center - ch / 2))
    return cx, cy


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--candidates", required=True)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--keep-intermediate", action="store_true")
    args = p.parse_args()

    session = Path(args.session).resolve()
    hid = args.highlight_id
    h_dir = session / "highlights" / hid

    cands = json.loads(Path(args.candidates).read_text(encoding="utf-8")).get("candidates", [])
    try:
        cid = int(hid.lstrip("h"))
    except ValueError:
        print(f"ERROR: bad hid {hid}", file=sys.stderr)
        return 1
    cand = next((c for c in cands if c["id"] == cid), None)
    if not cand:
        print(f"ERROR: candidate {cid} not found", file=sys.stderr)
        return 1

    hook_start = cand["src_start"]
    hook_end = cand["src_end"]
    body_start = cand["body"]["src_start"]
    body_end = cand["body"]["src_end"]
    hook_dur = hook_end - hook_start
    body_dur = body_end - body_start

    # The render plays hook FIRST then body — same as the Remotion audioMap.
    # ffmpeg can't easily stitch out-of-order without re-encoding, so we do:
    #   1. Extract hook segment + body segment separately
    #   2. Reframe each
    #   3. Concat
    #
    # All units in slice-relative time after ffmpeg -ss.

    source_video = Path("D:/Project/ai-rough-cut-video/videos/80-20.mp4")
    if not (session / "source.mp4").exists():
        # try fallback
        pass
    # actual source path
    source = session / "source.mp4"
    if not source.exists():
        source = source_video

    ffmpeg = ffmpeg_path()
    env = os.environ.copy()
    env["TMP"] = env["TEMP"] = env["TMPDIR"] = "D:/temp"

    crop_path = h_dir / "crop.json"
    if not crop_path.exists():
        print(f"ERROR: crop.json missing: {crop_path}", file=sys.stderr)
        return 1
    crop_data = json.loads(crop_path.read_text(encoding="utf-8"))
    src_w = crop_data["src_width"]
    src_h = crop_data["src_height"]
    cw = crop_data["crop_width"]
    ch = crop_data["crop_height"]
    # all scenes' keyframes
    all_kfs: list[dict] = []
    for sc in crop_data.get("scenes", []):
        all_kfs.extend(sc.get("keyframes", []))

    out_w, out_h = args.width, args.height

    timings: dict[str, float] = {}

    # ─── Step 1: extract hook + body segments as raw cuts (stream copy, fast) ───
    print("[hybrid] Step 1: slice source into hook + body parts...", file=sys.stderr)
    hook_raw = h_dir / "_hybrid_hook.mp4"
    body_raw = h_dir / "_hybrid_body.mp4"
    timings["slice_hook"] = run([
        ffmpeg, "-y", "-ss", f"{hook_start}", "-i", str(source), "-to", f"{hook_dur}",
        "-c", "copy", "-avoid_negative_ts", "make_zero", str(hook_raw),
    ], env=env)
    timings["slice_body"] = run([
        ffmpeg, "-y", "-ss", f"{body_start}", "-i", str(source), "-to", f"{body_dur}",
        "-c", "copy", "-avoid_negative_ts", "make_zero", str(body_raw),
    ], env=env)

    # ─── Step 2: reframe hook + body (crop+scale) with face-track expressions ───
    print("[hybrid] Step 2: reframe (ffmpeg crop+scale with face-track expressions)...", file=sys.stderr)

    hook_kfs = [k for k in all_kfs if hook_start <= k["src_time"] <= hook_end] or all_kfs
    body_kfs = [k for k in all_kfs if body_start <= k["src_time"] <= body_end] or all_kfs

    hook_cx, hook_cy = build_crop_xy(hook_kfs, cw, ch, src_w, src_h)
    body_cx, body_cy = build_crop_xy(body_kfs, cw, ch, src_w, src_h)
    print(f"[hybrid] hook crop=({hook_cx:.0f},{hook_cy:.0f})  body crop=({body_cx:.0f},{body_cy:.0f})", file=sys.stderr)

    hook_reframed = h_dir / "_hybrid_hook_reframed.mp4"
    body_reframed = h_dir / "_hybrid_body_reframed.mp4"

    def reframe_filter(cx: float, cy: float) -> str:
        return f"crop={int(cw)}:{int(ch)}:{int(cx)}:{int(cy)},scale={out_w}:{out_h}"

    timings["reframe_hook"] = run([
        ffmpeg, "-y", "-i", str(hook_raw),
        "-vf", reframe_filter(hook_cx, hook_cy),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-c:a", "aac", "-b:a", "128k",
        str(hook_reframed),
    ], env=env)
    timings["reframe_body"] = run([
        ffmpeg, "-y", "-i", str(body_raw),
        "-vf", reframe_filter(body_cx, body_cy),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-c:a", "aac", "-b:a", "128k",
        str(body_reframed),
    ], env=env)

    # ─── Step 3: concat hook + body → main.mp4 ───
    print("[hybrid] Step 3: concat hook + body to main.mp4...", file=sys.stderr)
    concat_list = h_dir / "_hybrid_concat.txt"
    concat_list.write_text(
        f"file '{hook_reframed.name}'\nfile '{body_reframed.name}'\n",
        encoding="utf-8",
    )
    main_path = h_dir / "_hybrid_main.mp4"
    timings["concat"] = run([
        ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(main_path),
    ], cwd=str(h_dir), env=env)

    # ─── Step 4: Remotion render overlay-only ───
    print("[hybrid] Step 4: Remotion render overlay-only...", file=sys.stderr)
    # Patch props.json to set mode="overlay_only" — temporarily
    props_path = h_dir / "props.json"
    if not props_path.exists():
        print(f"ERROR: props.json missing: {props_path}. Run compose first.", file=sys.stderr)
        return 1
    props = json.loads(props_path.read_text(encoding="utf-8"))
    props["mode"] = "overlay_only"
    overlay_props_path = h_dir / "_hybrid_overlay_props.json"
    overlay_props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

    # ProRes 4444 is dramatically faster to encode than VP8/VP9 for alpha output (we measured
    # VP8 ≈ 1 fps which negated all savings). File is large (~600MB for 2min) but we delete it.
    overlay_out = h_dir / "_hybrid_overlay.mov"
    remotion_dir = session / "remotion"

    # Temporarily move source.mp4 out of public/ so Remotion's bundler doesn't copy 613MB
    # for the overlay-only pass (main video isn't rendered, so the source file is unused).
    public_dir = remotion_dir / "public"
    source_in_public = public_dir / "source.mp4"
    source_parked: Path | None = None
    if source_in_public.exists():
        source_parked = remotion_dir.parent / "_source_parked.mp4"
        if source_parked.exists():
            source_parked.unlink()
        source_in_public.rename(source_parked)
        print(f"[hybrid] parked {source_in_public.name} → {source_parked} (skips ~613MB bundle copy)", file=sys.stderr)

    try:
        timings["remotion_overlay"] = run([
            "bunx", "remotion", "render", hid, str(overlay_out.absolute()),
            f"--props={overlay_props_path.absolute()}",
            "--codec=prores",
            "--prores-profile=4444",
            "--pixel-format=yuva444p10le",  # the 'a' = alpha; without this Remotion writes yuv422p12le (no alpha)
            "--image-format=png",            # transparent frames must be PNG
            "--concurrency=4",
            "--overwrite",
        ], cwd=str(remotion_dir), env=env)
    finally:
        # Restore source.mp4 hardlink so Option A and Studio still work afterwards.
        if source_parked and source_parked.exists():
            source_parked.rename(source_in_public)
            print(f"[hybrid] restored {source_in_public}", file=sys.stderr)

    # ─── Step 5: ffmpeg composite main + overlay → final output ───
    # Use full ffmpeg (imageio_ffmpeg) because Remotion's bundled build is configured with
    # --disable-filters and only re-enables a small set that doesn't include `overlay`.
    print("[hybrid] Step 5: composite main + overlay (full ffmpeg for overlay filter)...", file=sys.stderr)
    ffmpeg_full = ffmpeg_full_path()
    output_path = h_dir / "output_hybrid.mp4"
    timings["composite"] = run([
        ffmpeg_full, "-y", "-i", str(main_path), "-i", str(overlay_out),
        "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-map", "0:a?",
        str(output_path),
    ], env=env)

    total = sum(timings.values())
    print(f"\n[hybrid] DONE → {output_path}", file=sys.stderr)
    if output_path.exists():
        size_mb = output_path.stat().st_size / (1024 * 1024)
        print(f"         size: {size_mb:.1f} MB", file=sys.stderr)
    print(f"\n[hybrid] timings:", file=sys.stderr)
    for k, v in timings.items():
        print(f"  {k:25s} {v:7.1f}s", file=sys.stderr)
    print(f"  {'TOTAL':25s} {total:7.1f}s ({total/60:.1f} min)", file=sys.stderr)

    # Cleanup intermediates unless --keep-intermediate
    if not args.keep_intermediate:
        for p in [hook_raw, body_raw, hook_reframed, body_reframed, main_path,
                  concat_list, overlay_out, overlay_props_path]:
            try:
                p.unlink()
            except Exception:
                pass

    return 0


if __name__ == "__main__":
    sys.exit(main())

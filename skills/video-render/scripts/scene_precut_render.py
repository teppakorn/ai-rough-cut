#!/usr/bin/env python3
"""
Scene-precut render (Option C) — per-scene ffmpeg main + Remotion overlay + ffmpeg composite.

Generalises Option B (hybrid_render.py) by honoring `scene_plan.json`: each scene gets
its own ffmpeg filter graph picked from the scene's style + zoom, so shot variations
(`wide_full`, `close_in`, `medium_out`, `split_top_broll`) and footage scenes
(`footage_full`, `footage_bottom_half`) survive the round-trip. Same overlay strategy
as hybrid (subtitle/super/PiP brolls rendered by Remotion on transparent bg).

Required inputs:
  <session>/highlights/<hid>/scene_plan.json          (Claude-produced)
  <session>/highlights/<hid>/crop.json                (face-track keyframes)
  <session>/highlights/<hid>/h<id>_slice.mp4           (from pre_slice.py)
  <session>/highlights/<hid>/slice_map.json           (from pre_slice.py)
  <session>/highlights/<hid>/props.json               (from compose.py — used for overlay-only)
  <session>/candidates.json
  Footage assets at the paths in scene_plan.json (typically /assets/<slug>.mp4)

Outputs:
  <session>/highlights/<hid>/output_scene_precut.mp4
  Intermediate _scene_NNN.mp4 / _main_combined.mp4 / _overlay.mov (deleted unless --keep-intermediate)

Usage:
  python scene_precut_render.py --session <session> --highlight-id h14 \\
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


# ─────────────────────────── ffmpeg discovery ────────────────────────────


def ffmpeg_path() -> str:
    helper = Path(__file__).resolve().parents[2] / "_common" / "ffmpeg_helper.py"
    return subprocess.check_output(
        [sys.executable, str(helper), "ffmpeg-path"], text=True
    ).strip()


def ffmpeg_full_path() -> str:
    """imageio_ffmpeg's binary has the full filter set (gblur, overlay, vstack) that the
    Remotion-bundled ffmpeg lacks. Falls back to system ffmpeg on PATH."""
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def run(cmd: list[str], cwd: str | None = None, env: dict | None = None) -> float:
    print(f"[precut] $ {' '.join(str(c) for c in cmd)}", file=sys.stderr)
    t0 = time.time()
    r = subprocess.run(cmd, cwd=cwd, env=env)
    if r.returncode != 0:
        raise SystemExit(f"command failed: exit {r.returncode}")
    return time.time() - t0


# ───────────────────────── slice-map / time mapping ─────────────────────


def load_slice_map(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"slice_map.json missing: {path} (run pre_slice.py first)")
    return json.loads(path.read_text(encoding="utf-8"))["segments"]


def src_to_slice(src_t: float, segs: list[dict]) -> float:
    for s in segs:
        if s["original_src_start"] <= src_t <= s["original_src_end"] + 1e-6:
            return s["slice_start"] + (src_t - s["original_src_start"])
    raise ValueError(
        f"src_t {src_t:.2f} falls outside any slice segment "
        f"({[(s['original_src_start'], s['original_src_end']) for s in segs]})"
    )


# ──────────────────────────── face-track helpers ────────────────────────


def mean_crop_xy(keyframes: list[dict], cw: float, ch: float,
                 src_w: int, src_h: int) -> tuple[float, float]:
    """Mean of keyframe centers, then clamp into a (cx, cy) top-left within source bounds.
    Mirrors the rationale in hybrid_render.py: for a talking head the head barely drifts,
    so static crop per scene avoids a 50-deep ffmpeg expression."""
    xs = [k["x_center"] for k in keyframes]
    ys = [k["y_center"] for k in keyframes]
    x_center = sum(xs) / len(xs) if xs else src_w / 2
    y_center = sum(ys) / len(ys) if ys else src_h / 2
    cx = max(0.0, min(src_w - cw, x_center - cw / 2))
    cy = max(0.0, min(src_h - ch, y_center - ch / 2))
    return cx, cy


def scene_keyframes(crop_data: dict, src_start: float, src_end: float) -> list[dict]:
    """Pick the keyframes whose src_time falls inside this scene's body range. Fallback to
    all-scenes keyframes if the scene happens to land in the hook gap."""
    all_kfs: list[dict] = []
    for sc in crop_data.get("scenes", []):
        all_kfs.extend(sc.get("keyframes", []))
    in_scene = [k for k in all_kfs if src_start <= k["src_time"] <= src_end]
    return in_scene if in_scene else all_kfs


# ──────────────────────────── filter graph builders ─────────────────────


ZOOM_TO_MULT = {
    "default": 1.0,
    "close": 1.3,
    "medium": 0.75,
    # "wide" → handled by build_wide_full branch.
}


def crop_window(crop_data: dict, scene: dict, zoom_mult: float) -> tuple[int, int, int, int]:
    """Compute the (cw, ch, cx, cy) integer crop window after applying zoom_mult.

    Matches ReframedVideo.tsx:
      cw, ch = base_crop / zoom, clamped to source bounds.
      Crop window centered on face mean (per scene).
    """
    src_w = crop_data["src_width"]
    src_h = crop_data["src_height"]
    base_cw = crop_data["crop_width"]
    base_ch = crop_data["crop_height"]
    cw = min(base_cw / zoom_mult, float(src_w))
    ch = min(base_ch / zoom_mult, float(src_h))
    kfs = scene_keyframes(crop_data, scene["src_start"], scene["src_end"])
    cx, cy = mean_crop_xy(kfs, cw, ch, src_w, src_h)
    return int(round(cw)), int(round(ch)), int(round(cx)), int(round(cy))


def fit_to_output_filter(out_w: int, out_h: int, cw: int, ch: int, cx: int, cy: int,
                          src_w: int, src_h: int) -> str:
    """Reproduce ReframedVideo.tsx's `scale = max(outW/cw, outH/ch)` math in ffmpeg.

    Scales the source by max(outW/cw, outH/ch) so the crop window covers both output
    dimensions, then crops out the centered (cx+cw/2, cy+ch/2) point. Avoids the aspect
    ratio stretch you'd get from a naive `crop=cw:ch,scale=outW:outH` when cw/ch isn't
    exactly the target aspect (which happens whenever zoom-out clamps ch to src_height).
    """
    scale = max(out_w / cw, out_h / ch)
    scaled_w = int(round(src_w * scale))
    scaled_h = int(round(src_h * scale))
    # crop window origin in the scaled image: (cx+cw/2)*scale - outW/2
    crop_x = int(round((cx + cw / 2) * scale - out_w / 2))
    crop_y = int(round((cy + ch / 2) * scale - out_h / 2))
    # clamp to scaled bounds
    crop_x = max(0, min(scaled_w - out_w, crop_x))
    crop_y = max(0, min(scaled_h - out_h, crop_y))
    return f"scale={scaled_w}:{scaled_h},crop={out_w}:{out_h}:{crop_x}:{crop_y}"


def build_main_only(scene: dict, crop_data: dict, slice_path: Path, ss: float, dur: float,
                     args, ffmpeg_bin: str) -> list[str]:
    """Filter for main_only — default / close / medium / wide."""
    out_w, out_h = args.width, args.height
    zoom = scene.get("zoom", "default")

    if zoom == "wide":
        # wide_full: blurred-bg cover + fit-to-width foreground (mirrors ReframedVideo.tsx)
        # CSS uses blur(48px) brightness(0.55) scale(1.15) on bg. ffmpeg sigma ≈ CSS_radius/2.
        # We slightly enlarge the bg before cropping to emulate scale(1.15).
        fc = (
            "[0:v]split[a][b];"
            f"[a]scale={int(out_w*1.15)}:{int(out_h*1.15)}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},gblur=sigma=24,eq=brightness=0.55[bg];"
            f"[b]scale={out_w}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v]"
        )
        return [
            ffmpeg_bin, "-y", "-ss", f"{ss}", "-i", str(slice_path), "-t", f"{dur}",
            "-filter_complex", fc, "-map", "[v]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
            "-pix_fmt", "yuv420p", "-r", str(args.fps), "-vsync", "cfr", "-an",
        ]

    mult = ZOOM_TO_MULT.get(zoom, 1.0)
    src_w = crop_data["src_width"]
    src_h = crop_data["src_height"]
    cw, ch, cx, cy = crop_window(crop_data, scene, mult)
    vf = fit_to_output_filter(out_w, out_h, cw, ch, cx, cy, src_w, src_h)
    return [
        ffmpeg_bin, "-y", "-ss", f"{ss}", "-i", str(slice_path), "-t", f"{dur}",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p", "-r", str(args.fps), "-vsync", "cfr", "-an",
    ]


def asset_fs_path(asset_url: str, session: Path) -> Path:
    """Resolve a `/assets/foo.mp4` URL to the on-disk path used by ffmpeg.
    Prefer the session-local asset; fall back to the Remotion public mirror."""
    rel = asset_url.lstrip("/")
    candidates = [session / rel, session / "remotion" / "public" / rel]
    for c in candidates:
        if c.exists():
            return c
    raise SystemExit(f"asset not found: tried {candidates}")


def build_footage_full(scene: dict, asset_path: Path, dur: float, args,
                        ffmpeg_bin: str) -> list[str]:
    """footage_full — mirrors Broll.tsx cutaway for VIDEO assets: blurred bg cover + crisp
    foreground also cover (both same source). Reads footage from start; loops if shorter
    than scene duration. Main video is NOT decoded for this scene → expected speedup."""
    out_w, out_h = args.width, args.height
    fc = (
        "[0:v]split[a][b];"
        f"[a]scale={int(out_w*1.15)}:{int(out_h*1.15)}:force_original_aspect_ratio=increase,"
        f"crop={out_w}:{out_h},gblur=sigma=20,eq=brightness=0.7[bg];"
        f"[b]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h}[fg];"
        "[bg][fg]overlay=0:0[v]"
    )
    return [
        ffmpeg_bin, "-y", "-stream_loop", "-1", "-i", str(asset_path), "-t", f"{dur}",
        "-filter_complex", fc, "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p", "-r", str(args.fps), "-vsync", "cfr", "-an",
    ]


def build_split_top(scene: dict, crop_data: dict, slice_path: Path, ss: float, dur: float,
                     asset_path: Path, args, ffmpeg_bin: str) -> list[str]:
    """footage_top_half = top half footage + bottom half main with optional main_zoom.

    Mirrors ReframedVideo.tsx split_top_broll: scale = max(outW/cw, halfH/ch).
    """
    out_w, out_h = args.width, args.height
    half_h = out_h // 2
    src_w = crop_data["src_width"]
    src_h = crop_data["src_height"]

    main_zoom = 1.0
    z = scene.get("zoom", "default")
    if z in ("close", "medium"):
        main_zoom = ZOOM_TO_MULT[z]
    # "wide" is rejected by build_scene_plan.py for footage_top_half, but defensively fall
    # back to default here.

    cw, ch, cx, cy = crop_window(crop_data, scene, main_zoom)
    # Bottom-half scaling: target halfH height, not full outH.
    scale = max(out_w / cw, half_h / ch)
    scaled_w = int(round(src_w * scale))
    scaled_h = int(round(src_h * scale))
    crop_x = int(round((cx + cw / 2) * scale - out_w / 2))
    crop_y = int(round((cy + ch / 2) * scale - half_h / 2))
    crop_x = max(0, min(scaled_w - out_w, crop_x))
    crop_y = max(0, min(scaled_h - half_h, crop_y))

    fc = (
        # Input 0 = slice (main), input 1 = footage
        f"[0:v]scale={scaled_w}:{scaled_h},crop={out_w}:{half_h}:{crop_x}:{crop_y}[bot];"
        f"[1:v]scale={out_w}:{half_h}:force_original_aspect_ratio=increase,crop={out_w}:{half_h}[top];"
        "[top][bot]vstack[v]"
    )
    return [
        ffmpeg_bin, "-y",
        "-ss", f"{ss}", "-i", str(slice_path), "-t", f"{dur}",
        "-stream_loop", "-1", "-i", str(asset_path), "-t", f"{dur}",
        "-filter_complex", fc, "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p", "-r", str(args.fps), "-vsync", "cfr", "-an",
    ]


def build_split_bottom(scene: dict, crop_data: dict, slice_path: Path, ss: float, dur: float,
                        asset_path: Path, args, ffmpeg_bin: str) -> list[str]:
    """footage_bottom_half = main with chosen shot variant on top + footage cover on bottom.

    To honor the scene's `zoom`, we render main as a full 1080×1920 frame using the
    main_only filter (default/close/medium/wide) then overlay the bottom-half broll.
    This matches Highlight.tsx's z-order: main full-frame, broll overlays bottom 50%.
    """
    out_w, out_h = args.width, args.height
    half_h = out_h // 2
    zoom = scene.get("zoom", "default")

    if zoom == "wide":
        main_filter = (
            "[0:v]split[a][b];"
            f"[a]scale={int(out_w*1.15)}:{int(out_h*1.15)}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},gblur=sigma=24,eq=brightness=0.55[bg];"
            f"[b]scale={out_w}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[main_full]"
        )
    else:
        mult = ZOOM_TO_MULT.get(zoom, 1.0)
        cw, ch, cx, cy = crop_window(crop_data, scene, mult)
        main_filter = f"[0:v]{fit_to_output_filter(out_w, out_h, cw, ch, cx, cy, crop_data['src_width'], crop_data['src_height'])}[main_full]"

    fc = (
        f"{main_filter};"
        f"[1:v]scale={out_w}:{half_h}:force_original_aspect_ratio=increase,crop={out_w}:{half_h}[bot];"
        f"[main_full][bot]overlay=0:{half_h}[v]"
    )
    return [
        ffmpeg_bin, "-y",
        "-ss", f"{ss}", "-i", str(slice_path), "-t", f"{dur}",
        "-stream_loop", "-1", "-i", str(asset_path), "-t", f"{dur}",
        "-filter_complex", fc, "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p", "-r", str(args.fps), "-vsync", "cfr", "-an",
    ]


# ─────────────────────────── per-scene dispatch ─────────────────────────


def render_scene(idx: int, scene: dict, *, slice_path: Path, segs: list[dict],
                  crop_data: dict, session: Path, args, ffmpeg_bin: str,
                  work_dir: Path, env: dict) -> tuple[Path, float]:
    ss = src_to_slice(scene["src_start"], segs)
    end_slice = src_to_slice(scene["src_end"], segs)
    dur = end_slice - ss
    style = scene["style"]
    out = work_dir / f"_scene_{idx:03d}.mp4"

    if style == "main_only":
        cmd = build_main_only(scene, crop_data, slice_path, ss, dur, args, ffmpeg_bin)
    elif style == "footage_full":
        asset = asset_fs_path(scene_asset_url(scene), session)
        cmd = build_footage_full(scene, asset, dur, args, ffmpeg_bin)
    elif style == "footage_top_half":
        asset = asset_fs_path(scene_asset_url(scene), session)
        cmd = build_split_top(scene, crop_data, slice_path, ss, dur, asset, args, ffmpeg_bin)
    elif style == "footage_bottom_half":
        asset = asset_fs_path(scene_asset_url(scene), session)
        cmd = build_split_bottom(scene, crop_data, slice_path, ss, dur, asset, args, ffmpeg_bin)
    else:
        raise SystemExit(f"unknown scene style: {style!r}")

    elapsed = run(cmd + [str(out)], env=env)
    return out, elapsed


def scene_asset_url(scene: dict) -> str:
    if scene.get("asset_path"):
        ap = scene["asset_path"]
        return ap if ap.startswith("/") else "/" + ap
    if scene.get("slug"):
        return f"/assets/{scene['slug']}.mp4"
    raise SystemExit(f"scene {scene.get('src_start')} has no asset_path or slug")


# ─────────────────────────────── main ───────────────────────────────────


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--candidates", default=None, help="defaults to <session>/candidates.json")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--keep-intermediate", action="store_true")
    p.add_argument(
        "--skip-overlay", action="store_true",
        help="Stop after main-video concat — skip Remotion overlay + composite. Useful for "
             "smoke-testing the ffmpeg filter graphs without the slow Chrome pass.",
    )
    args = p.parse_args()

    session = Path(args.session).resolve()
    hid = args.highlight_id
    h_dir = session / "highlights" / hid
    work_dir = h_dir

    cands_path = Path(args.candidates) if args.candidates else session / "candidates.json"
    cands = json.loads(cands_path.read_text(encoding="utf-8")).get("candidates", [])
    cid = int(hid.lstrip("h"))
    cand = next((c for c in cands if c["id"] == cid), None)
    if not cand:
        print(f"ERROR: candidate {cid} not in {cands_path}", file=sys.stderr)
        return 1

    plan_path = h_dir / "scene_plan.json"
    if not plan_path.exists():
        print(f"ERROR: scene_plan.json missing: {plan_path} (run video-scene-plan first)", file=sys.stderr)
        return 1
    scene_plan = json.loads(plan_path.read_text(encoding="utf-8"))

    crop_path = h_dir / "crop.json"
    if not crop_path.exists():
        print(f"ERROR: crop.json missing: {crop_path}", file=sys.stderr)
        return 1
    crop_data = json.loads(crop_path.read_text(encoding="utf-8"))

    slice_map = load_slice_map(h_dir / "slice_map.json")
    slice_path = session / "remotion" / "public" / f"{hid}_slice.mp4"
    if not slice_path.exists():
        slice_path = h_dir / f"{hid}_slice.mp4"
    if not slice_path.exists():
        print(f"ERROR: slice mp4 missing (looked in remotion/public/ and {h_dir})", file=sys.stderr)
        return 1

    ffmpeg_bin = ffmpeg_full_path()  # need gblur/overlay/vstack — bundled lacks them
    env = os.environ.copy()
    env["TMP"] = env["TEMP"] = env["TMPDIR"] = "D:/temp"

    timings: dict[str, float] = {}

    # Hook is rendered as a single main_only/default scene at the front.
    hook_scene = {
        "src_start": cand["src_start"],
        "src_end": cand["src_end"],
        "style": "main_only",
        "zoom": "default",
    }
    body_scenes = list(scene_plan["scenes"])
    all_scenes = [hook_scene] + body_scenes
    print(f"[precut] {len(all_scenes)} scenes (1 hook + {len(body_scenes)} body) → ffmpeg per-scene pass", file=sys.stderr)

    # ── render scenes ──
    scene_files: list[Path] = []
    for i, sc in enumerate(all_scenes):
        out, elapsed = render_scene(
            i, sc,
            slice_path=slice_path, segs=slice_map,
            crop_data=crop_data, session=session,
            args=args, ffmpeg_bin=ffmpeg_bin,
            work_dir=work_dir, env=env,
        )
        timings[f"scene_{i:03d}_{sc['style']}"] = elapsed
        scene_files.append(out)

    # ── concat ──
    concat_list = work_dir / "_precut_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{f.name}'" for f in scene_files) + "\n",
        encoding="utf-8",
    )
    main_combined = work_dir / "_precut_main.mp4"
    timings["concat"] = run([
        ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(main_combined),
    ], cwd=str(work_dir), env=env)

    # ── mux audio from slice ──
    main_with_audio = work_dir / "_precut_main_av.mp4"
    timings["mux_audio"] = run([
        ffmpeg_bin, "-y", "-i", str(main_combined), "-i", str(slice_path),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
        "-shortest",
        str(main_with_audio),
    ], env=env)

    if args.skip_overlay:
        # Stop after main concat — useful for inspecting the ffmpeg pass without spending
        # a Chrome overlay render.
        out_main_only = h_dir / "output_scene_precut_main_only.mp4"
        if out_main_only.exists():
            out_main_only.unlink()
        main_with_audio.rename(out_main_only)
        print(f"\n[precut] DONE (main only, no overlay) → {out_main_only}", file=sys.stderr)
        _print_timings(timings)
        return 0

    # ── Remotion overlay-only render (reuse hybrid pattern) ──
    props_path = h_dir / "props.json"
    if not props_path.exists():
        print(f"ERROR: props.json missing: {props_path} (run compose first)", file=sys.stderr)
        return 1
    props = json.loads(props_path.read_text(encoding="utf-8"))
    props["mode"] = "overlay_only"
    overlay_props_path = work_dir / "_precut_overlay_props.json"
    overlay_props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

    overlay_out = work_dir / "_precut_overlay.mov"
    remotion_dir = session / "remotion"
    public_dir = remotion_dir / "public"
    source_in_public = public_dir / "source.mp4"
    source_parked: Path | None = None
    if source_in_public.exists():
        source_parked = remotion_dir.parent / "_source_parked_precut.mp4"
        if source_parked.exists():
            source_parked.unlink()
        source_in_public.rename(source_parked)
        print(f"[precut] parked source.mp4 to skip 613MB bundle copy", file=sys.stderr)

    try:
        timings["remotion_overlay"] = run([
            "bunx", "remotion", "render", hid, str(overlay_out.absolute()),
            f"--props={overlay_props_path.absolute()}",
            "--codec=prores",
            "--prores-profile=4444",
            "--pixel-format=yuva444p10le",
            "--image-format=png",
            "--concurrency=4",
            "--overwrite",
        ], cwd=str(remotion_dir), env=env)
    finally:
        if source_parked and source_parked.exists():
            source_parked.rename(source_in_public)

    # ── composite ──
    output_path = h_dir / "output_scene_precut.mp4"
    timings["composite"] = run([
        ffmpeg_bin, "-y", "-i", str(main_with_audio), "-i", str(overlay_out),
        "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-map", "0:a?",
        str(output_path),
    ], env=env)

    print(f"\n[precut] DONE → {output_path}", file=sys.stderr)
    if output_path.exists():
        size_mb = output_path.stat().st_size / (1024 * 1024)
        print(f"         size: {size_mb:.1f} MB", file=sys.stderr)

    _print_timings(timings)

    if not args.keep_intermediate:
        for f in scene_files + [concat_list, main_combined, main_with_audio,
                                 overlay_out, overlay_props_path]:
            try:
                f.unlink()
            except Exception:
                pass

    return 0


def _print_timings(timings: dict[str, float]) -> None:
    print(f"\n[precut] timings:", file=sys.stderr)
    scene_total = 0.0
    for k, v in timings.items():
        print(f"  {k:35s} {v:7.2f}s", file=sys.stderr)
        if k.startswith("scene_"):
            scene_total += v
    total = sum(timings.values())
    print(f"  {'-- scene render subtotal --':35s} {scene_total:7.2f}s", file=sys.stderr)
    print(f"  {'TOTAL':35s} {total:7.2f}s ({total/60:.2f} min)", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())

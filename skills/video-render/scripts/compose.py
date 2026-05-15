#!/usr/bin/env python3
"""
Compose final Remotion props.json from skill outputs.

Reads:
  - candidates.json (for hook + body of the highlight)
  - words.json
  - cuts.json
  - subtitle.json
  - super.json
  - broll.json
  - crop.json
  - slice_map.json  (optional, from pre_slice.py — enables linear playback mode)

Produces:
  - props.json (render-time coordinates, with source-time mapping preserved)

Two render modes:
  - Slice mode (when slice_map.json exists): source.path points to the pre-cut slice;
    audioMap is a single linear segment; subtitle/super/broll/crop/shots get translated
    from original-source-time through the slice_map into slice-time (== render-time).
  - Legacy mode (no slice_map.json): source.path is the original; audioMap is
    multi-segment so Remotion seeks the source per chunk to skip cuts.

Render timeline:
  - Hook plays first (0 → hook_dur in render time)
  - Body plays after, BUT cuts are applied to the body
  - audioMap preserves source ↔ render frame mappings

Usage:
  python compose.py --session <session> --highlight-id h1 \\
    --candidates <session>/candidates.json \\
    --fps 30 --width 1080 --height 1920
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def src_to_render_sec(src_sec: float, audio_map: list[dict]) -> float | None:
    """Map a source time into render time using the audioMap segments."""
    for seg in audio_map:
        if seg["src_start"] <= src_sec <= seg["src_end"]:
            offset = src_sec - seg["src_start"]
            return seg["render_start"] + offset
    return None


def src_range_to_render(src_start: float, src_end: float, audio_map: list[dict]) -> tuple[float, float] | None:
    """Map a source range to render range. Returns None if range is entirely outside played
    content OR if the range straddles non-contiguous segments (e.g. body→hook boundary in
    slice mode where the hook plays first), which would produce a non-positive duration."""
    rs = src_to_render_sec(src_start, audio_map)
    re_ = src_to_render_sec(src_end, audio_map)
    if rs is None or re_ is None:
        return None
    if re_ <= rs:
        return None
    return (rs, re_)


def sec_to_frames(sec: float, fps: int) -> int:
    return int(round(sec * fps))


def build_audio_map(hook: dict, body: dict, cuts: list[dict], fps: int) -> list[dict]:
    """Build piecewise audio map: hook first, then body with cuts removed."""
    segments = []
    cursor_render = 0.0

    # hook segment — full hook, no cuts inside hook (jumpcut prohibits)
    hook_dur = hook["src_end"] - hook["src_start"]
    segments.append({
        "render_start": cursor_render,
        "render_end": cursor_render + hook_dur,
        "src_start": hook["src_start"],
        "src_end": hook["src_end"],
    })
    cursor_render += hook_dur

    # body segments — apply cuts
    body_start = body["src_start"]
    body_end = body["src_end"]

    # sort cuts and clip to body range
    body_cuts = []
    for c in sorted(cuts, key=lambda x: x["src_start"]):
        cs = max(c["src_start"], body_start)
        ce = min(c["src_end"], body_end)
        if ce > cs:
            body_cuts.append({"src_start": cs, "src_end": ce})

    # walk body, emit segments between cuts
    cur = body_start
    for c in body_cuts:
        if c["src_start"] > cur:
            seg_dur = c["src_start"] - cur
            segments.append({
                "render_start": cursor_render,
                "render_end": cursor_render + seg_dur,
                "src_start": cur,
                "src_end": c["src_start"],
            })
            cursor_render += seg_dur
        cur = c["src_end"]
    # tail
    if body_end > cur:
        seg_dur = body_end - cur
        segments.append({
            "render_start": cursor_render,
            "render_end": cursor_render + seg_dur,
            "src_start": cur,
            "src_end": body_end,
        })
        cursor_render += seg_dur

    return segments


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--candidates", required=True)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    args = p.parse_args()

    session = Path(args.session)
    hid = args.highlight_id  # e.g. "h1"
    # extract numeric id
    try:
        cid = int(hid.lstrip("h"))
    except ValueError:
        print(f"ERROR: invalid highlight id: {hid}", file=sys.stderr)
        return 1

    h_dir = session / "highlights" / hid

    # load candidates → find this highlight
    candidates = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
    cand = next((c for c in candidates["candidates"] if c["id"] == cid), None)
    if not cand:
        print(f"ERROR: candidate id {cid} not found in candidates.json", file=sys.stderr)
        return 1

    hook = {"src_start": cand["src_start"], "src_end": cand["src_end"]}
    body = cand["body"]

    # load other JSONs (some may be missing if skill failed; degrade)
    def load_or_empty(name: str, default):
        path = h_dir / name
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return default

    cuts = load_or_empty("cuts.json", [])
    subtitle = load_or_empty("subtitle.json", {"lines": []})
    super_list = load_or_empty("super.json", [])
    broll = load_or_empty("broll.json", [])
    crop = load_or_empty("crop.json", None)
    shots_raw = load_or_empty("shots.json", {"shots": []})

    # Slice mode: pre_slice.py has built a contiguous slice mp4 + slice_map.json.
    # When present, Remotion plays the slice linearly and we emit a single-segment audioMap.
    # When absent (legacy), Remotion seeks the full source per chunk via multi-segment audioMap.
    slice_map_path = h_dir / "slice_map.json"
    use_slice = slice_map_path.exists()

    if use_slice:
        slice_map = json.loads(slice_map_path.read_text(encoding="utf-8"))
        # Internal map: original src_time ↔ slice_time. Used to translate subtitle/super/broll/
        # crop/shots from original-source timestamps into render frames (render frame == slice
        # frame because audioMap is linear).
        audio_map = [
            {
                "render_start": seg["slice_start"],
                "render_end": seg["slice_end"],
                "src_start": seg["original_src_start"],
                "src_end": seg["original_src_end"],
            }
            for seg in slice_map["segments"]
        ]
        total_dur = slice_map["slice_duration"]
        source_rel = slice_map["slice_path"]  # e.g. "/h1_slice.mp4" (served via staticFile)
    else:
        audio_map = build_audio_map(hook, body, cuts, args.fps)
        total_dur = audio_map[-1]["render_end"] if audio_map else 0.0
        # remotion stays in session/remotion/, so source.mp4 sits at ../source.mp4 from there
        source_rel = "../source.mp4"

    duration_in_frames = sec_to_frames(total_dur, args.fps)

    # convert subtitle lines to render frames
    sub_lines = []
    for line in subtitle.get("lines", []):
        words_out = []
        for w in line.get("words", []):
            mapped_s = src_to_render_sec(w["src_start"], audio_map)
            mapped_e = src_to_render_sec(w["src_end"], audio_map)
            if mapped_s is None or mapped_e is None or mapped_e <= mapped_s:
                continue
            wf_s = sec_to_frames(mapped_s, args.fps)
            wf_e = sec_to_frames(mapped_e, args.fps)
            # Sub-frame precision: if both rounds collapse to same frame, give the word
            # at least 1 frame so its <Sequence durationInFrames> stays positive.
            if wf_e <= wf_s:
                wf_e = wf_s + 1
            words_out.append({
                "text": w["text"],
                "render_start_frame": wf_s,
                "render_end_frame": wf_e,
            })
        if not words_out:
            continue
        # Reconstruct line render range from surviving words so it always has positive
        # duration and stays in slice-time order even if the original line straddled a
        # non-contiguous segment boundary (e.g. body→hook in slice mode).
        line_start = min(w["render_start_frame"] for w in words_out)
        line_end = max(w["render_end_frame"] for w in words_out)
        if line_end <= line_start:
            continue
        sub_lines.append({
            "text": line["text"],
            "render_start_frame": line_start,
            "render_end_frame": line_end,
            "words": words_out,
        })

    # convert supers
    sup_out = []
    for s in super_list:
        mapped = src_range_to_render(s["src_start"], s["src_end"], audio_map)
        if not mapped:
            continue
        rs_f = sec_to_frames(mapped[0], args.fps)
        re_f = sec_to_frames(mapped[1], args.fps)
        if re_f <= rs_f:
            continue
        sup_out.append({
            "text": s["text"],
            "render_start_frame": rs_f,
            "render_end_frame": re_f,
            "size_multiplier": s.get("size_multiplier", 2.0),
            "color": s.get("color", "#FFD60A"),
        })

    # convert broll
    broll_out = []
    for b in broll:
        mapped = src_range_to_render(b["src_start"], b["src_end"], audio_map)
        if not mapped:
            continue
        rs_f = sec_to_frames(mapped[0], args.fps)
        re_f = sec_to_frames(mapped[1], args.fps)
        if re_f <= rs_f:
            continue
        broll_out.append({
            "asset": b["asset_path"],
            "label": b.get("label_text", b.get("entity", "")),
            "style": b.get("style", "pip_top_center"),
            "render_start_frame": rs_f,
            "render_end_frame": re_f,
        })

    # convert crop keyframes (per scene)
    # In slice mode a single source scene may span multiple non-contiguous audioMap
    # segments (e.g. hook plays before body in the slice). We split the scene per
    # audioMap segment so each sub-scene has monotonic render times.
    crop_out = None
    if crop and not crop.get("skipped"):
        scenes_out = []
        for sc in crop.get("scenes", []):
            sc_s, sc_e = sc["src_start"], sc["src_end"]
            for seg in audio_map:
                # Intersect this scene's source range with the audioMap segment's source range.
                src_lo = max(sc_s, seg["src_start"])
                src_hi = min(sc_e, seg["src_end"])
                if src_hi <= src_lo:
                    continue
                # Map to render-time. src_to_render_sec stays monotonic INSIDE one segment.
                rs = src_to_render_sec(src_lo, audio_map)
                re_ = src_to_render_sec(src_hi, audio_map)
                if rs is None or re_ is None or re_ <= rs:
                    continue
                kfs_out = []
                for kf in sc.get("keyframes", []):
                    if not (src_lo <= kf["src_time"] <= src_hi):
                        continue
                    rt = src_to_render_sec(kf["src_time"], audio_map)
                    if rt is None:
                        continue
                    kfs_out.append({
                        "frame": sec_to_frames(rt, args.fps),
                        "x_center": kf["x_center"],
                        "y_center": kf["y_center"],
                        "zoom": kf.get("zoom", 1.0),
                    })
                if not kfs_out:
                    continue
                scenes_out.append({
                    "render_start_frame": sec_to_frames(rs, args.fps),
                    "render_end_frame": sec_to_frames(re_, args.fps),
                    "keyframes": kfs_out,
                })
        crop_out = {
            "src_width": crop["src_width"],
            "src_height": crop["src_height"],
            "crop_width": crop["crop_width"],
            "crop_height": crop["crop_height"],
            "target_width": crop["target_width"],
            "target_height": crop["target_height"],
            "scenes": scenes_out,
        }

    # ─── shot variation track ───
    shots_out = []
    for s in shots_raw.get("shots", []):
        mapped = src_range_to_render(s["src_start"], s["src_end"], audio_map)
        if not mapped:
            continue
        entry = {
            "render_start_frame": sec_to_frames(mapped[0], args.fps),
            "render_end_frame":   sec_to_frames(mapped[1], args.fps),
            "shot":               s["shot"],
        }
        # Pass through broll_asset for split_top_broll (top=footage, bottom=main).
        if s.get("broll_asset"):
            entry["broll_asset"] = s["broll_asset"]
        # Pass through main_zoom for split_top_broll (zooms the bottom-half main video).
        if s.get("main_zoom") is not None:
            entry["main_zoom"] = s["main_zoom"]
        shots_out.append(entry)

    # Props audioMap: linear single segment in slice mode (Remotion plays slice 0→end
    # without seeking), multi-segment otherwise (Remotion seeks the full source per chunk).
    if use_slice:
        props_audio_map = [
            {
                "render_start_frame": 0,
                "render_end_frame": duration_in_frames,
                "src_start": 0.0,
                "src_end": total_dur,
            }
        ]
    else:
        props_audio_map = [
            {
                "render_start_frame": sec_to_frames(s["render_start"], args.fps),
                "render_end_frame": sec_to_frames(s["render_end"], args.fps),
                "src_start": s["src_start"],
                "src_end": s["src_end"],
            }
            for s in audio_map
        ]

    props = {
        "id": hid,
        "fps": args.fps,
        "width": args.width,
        "height": args.height,
        "durationInFrames": duration_in_frames,
        "source": {
            "path": source_rel,
            "hook": {**hook, "render_start_frame": 0, "render_end_frame": sec_to_frames(hook["src_end"] - hook["src_start"], args.fps)},
            "body": body,
            "audioMap": props_audio_map,
        },
        "subtitle": sub_lines,
        "super": sup_out,
        "broll": broll_out,
        "reframe": crop_out,
        "shots": shots_out,
    }

    out_path = h_dir / "props.json"
    out_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[compose] OK → {out_path} ({duration_in_frames} frames @ {args.fps}fps = {total_dur:.2f}s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
Build shots.json + broll.json from a Claude-produced scene_plan.json.

Replaces `video-shot-variation/build_shots.py` (random rotation) and the
placement-plan phase of `video-broll-research` for new highlights. See
`skills/video-scene-plan/SKILL.md` for the schema and reasoning rules.

Reads:
  <session>/highlights/<hid>/scene_plan.json
  <session>/candidates.json

Writes:
  <session>/highlights/<hid>/shots.json
  <session>/highlights/<hid>/broll.json

Fetches missing footage from Pexels Videos (PEXELS_API_KEY required) and
mirrors into <session>/remotion/public/assets/ so the Remotion template
can resolve it via staticFile().

Usage:
  python build_scene_plan.py --session <session> --highlight-id h14
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

# Allow `from providers.pexels_video import fetch_video` + `_common.env_loader`.
PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "skills"))
sys.path.insert(0, str(PLUGIN_ROOT / "skills" / "video-broll-research"))
try:
    from _common.env_loader import load_env  # type: ignore
    load_env()
except Exception:
    pass

try:
    from providers.pexels_video import fetch_video  # type: ignore
except Exception:
    fetch_video = None  # type: ignore


VALID_STYLES = {"main_only", "footage_full", "footage_top_half", "footage_bottom_half"}
VALID_ZOOMS = {"wide", "default", "close", "medium"}
SCENE_MIN_SEC = 2.0
SCENE_MAX_SEC = 12.0
BODY_EDGE_TOL_SEC = 0.05


def slugify(s: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_]+", "_", (s or "").strip().lower())
    s = re.sub(r"_+", "_", s).strip("_")
    return s or "footage"


def validate(scene_plan: dict, body: dict) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []
    scenes = scene_plan.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return ["scene_plan.scenes missing or empty"], warns

    if abs(scenes[0]["src_start"] - body["src_start"]) > BODY_EDGE_TOL_SEC:
        errs.append(
            f"first scene src_start {scenes[0]['src_start']:.2f} != body.src_start {body['src_start']:.2f}"
        )
    if abs(scenes[-1]["src_end"] - body["src_end"]) > BODY_EDGE_TOL_SEC:
        errs.append(
            f"last scene src_end {scenes[-1]['src_end']:.2f} != body.src_end {body['src_end']:.2f}"
        )

    prev_end: float | None = None
    prev_style: str | None = None
    for i, sc in enumerate(scenes):
        s = sc.get("src_start")
        e = sc.get("src_end")
        style = sc.get("style")
        zoom = sc.get("zoom", "default")
        if not isinstance(s, (int, float)) or not isinstance(e, (int, float)):
            errs.append(f"scene[{i}] non-numeric times")
            continue
        dur = e - s
        if dur < SCENE_MIN_SEC:
            errs.append(f"scene[{i}] {s:.2f}-{e:.2f} too short ({dur:.2f}s < {SCENE_MIN_SEC})")
        if dur > SCENE_MAX_SEC:
            errs.append(f"scene[{i}] {s:.2f}-{e:.2f} too long ({dur:.2f}s > {SCENE_MAX_SEC})")
        if style not in VALID_STYLES:
            errs.append(f"scene[{i}] invalid style: {style!r}")
        if zoom not in VALID_ZOOMS:
            errs.append(f"scene[{i}] invalid zoom: {zoom!r}")
        if (
            isinstance(style, str)
            and style.startswith("footage_")
            and not (sc.get("footage_query") or sc.get("asset_path"))
        ):
            errs.append(f"scene[{i}] {style} requires footage_query or asset_path")
        if prev_end is not None and abs(s - prev_end) > BODY_EDGE_TOL_SEC:
            errs.append(
                f"scene[{i}] starts at {s:.2f} but previous ended at {prev_end:.2f} (gap or overlap)"
            )
        if (
            prev_style is not None
            and isinstance(style, str)
            and prev_style != "main_only"
            and style != "main_only"
            and prev_style == style
        ):
            warns.append(f"scene[{i}] same footage style {style!r} as previous (visual rhythm)")
        prev_end = e
        prev_style = style

    return errs, warns


def resolve_asset(scene: dict, session: Path, fetched_log: list[dict]) -> str:
    """Resolve a scene's footage to a `/assets/<file>.mp4` path served by staticFile()."""
    if scene.get("asset_path"):
        ap = scene["asset_path"]
        return ap if ap.startswith("/") else "/" + ap

    slug = scene.get("slug") or slugify(scene.get("footage_query", "footage"))
    target = session / "assets" / f"{slug}.mp4"
    reused = target.exists() and target.stat().st_size > 5000

    if not reused:
        if fetch_video is None:
            raise RuntimeError(
                f"asset {target} missing and providers.pexels_video.fetch_video is unavailable "
                "(install requests + ensure skills/video-broll-research is on sys.path)"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"[scene-plan] fetching pexels: {scene['footage_query']!r} -> {target}")
        res = fetch_video(scene["footage_query"], target, orientation="portrait")
        if res is None or not target.exists() or target.stat().st_size < 5000:
            raise RuntimeError(
                f"pexels fetch failed for {scene['footage_query']!r} "
                "(check PEXELS_API_KEY and network)"
            )
        fetched_log.append({"slug": slug, "query": scene["footage_query"], "attribution": res.get("attribution")})
        scene["asset_attribution"] = res.get("attribution", "Video via Pexels")
    else:
        fetched_log.append({"slug": slug, "reused": True})

    # Mirror into remotion/public/assets/ so staticFile resolves the path.
    public_dir = session / "remotion" / "public" / "assets"
    if public_dir.exists():
        dst = public_dir / f"{slug}.mp4"
        if not dst.exists():
            try:
                shutil.copy2(target, dst)
            except Exception as e:  # noqa: BLE001
                print(f"[scene-plan] WARN: could not mirror to public/: {e}", file=sys.stderr)

    return f"/assets/{slug}.mp4"


_ZOOM_TO_SHOT = {
    "wide": "wide_full",
    "close": "close_in",
    "medium": "medium_out",
    "default": "default",
}
_ZOOM_TO_MULTIPLIER = {
    "default": 1.0,
    "close": 1.3,
    "medium": 0.75,
    # "wide" handled by caller — wide_full bypasses crop entirely and doesn't compose
    # with the bottom-half clipping used by split_top_broll.
}


def to_shot(scene: dict) -> dict:
    base = {"src_start": scene["src_start"], "src_end": scene["src_end"]}
    style = scene["style"]
    zoom = scene.get("zoom", "default")
    if style == "main_only":
        return {**base, "shot": _ZOOM_TO_SHOT.get(zoom, "default")}
    if style == "footage_top_half":
        entry: dict = {**base, "shot": "split_top_broll", "broll_asset": scene["_asset_path"]}
        # Apply zoom to the bottom-half main video via main_zoom (consumed by ReframedVideo).
        # "wide" doesn't make sense for a clipped half — fall back to default with a note.
        if zoom == "wide":
            print(
                f"[scene-plan] WARN: footage_top_half {scene['src_start']:.2f}-{scene['src_end']:.2f}"
                " has zoom=wide; treated as default (wide_full needs the full frame)",
                file=sys.stderr,
            )
            zoom = "default"
        mult = _ZOOM_TO_MULTIPLIER.get(zoom, 1.0)
        if mult != 1.0:
            entry["main_zoom"] = mult
        return entry
    if style == "footage_bottom_half":
        # split_screen broll covers the bottom half; the main shot variant controls how the
        # (visible) top half of the frame is composed.
        return {**base, "shot": _ZOOM_TO_SHOT.get(zoom, "default")}
    # footage_full: main is fully covered by cutaway broll — shot type is irrelevant.
    return {**base, "shot": "default"}


def to_broll(scene: dict) -> dict | None:
    style = scene["style"]
    if style in ("main_only", "footage_top_half"):
        return None
    broll_style = "cutaway" if style == "footage_full" else "split_screen"
    return {
        "entity": scene.get("slug") or slugify(scene.get("footage_query", "scene")),
        "type": "CONCEPT",
        "asset_path": scene["_asset_path"],
        "asset_license": "Pexels License (free for use)",
        "asset_attribution": scene.get("asset_attribution", "Video via Pexels"),
        "src_start": scene["src_start"],
        "src_end": scene["src_end"],
        "style": broll_style,
        "label_text": scene.get("label_text", ""),
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--session", required=True)
    p.add_argument("--highlight-id", required=True)
    p.add_argument("--candidates", default=None, help="defaults to <session>/candidates.json")
    args = p.parse_args()

    session = Path(args.session)
    hid = args.highlight_id
    if not hid.startswith("h"):
        print(f"ERROR: highlight-id must look like 'h14', got {hid!r}", file=sys.stderr)
        return 2

    h_dir = session / "highlights" / hid
    plan_path = h_dir / "scene_plan.json"
    if not plan_path.exists():
        print(f"ERROR: {plan_path} not found", file=sys.stderr)
        return 2

    cands_path = Path(args.candidates) if args.candidates else session / "candidates.json"
    candidates = json.loads(cands_path.read_text(encoding="utf-8"))
    cid = int(hid[1:])
    cand = next((c for c in candidates["candidates"] if c["id"] == cid), None)
    if not cand:
        print(f"ERROR: candidate id {cid} not in {cands_path}", file=sys.stderr)
        return 2

    scene_plan = json.loads(plan_path.read_text(encoding="utf-8"))
    body = cand["body"]
    hook = {"src_start": cand["src_start"], "src_end": cand["src_end"]}

    errs, warns = validate(scene_plan, body)
    for w in warns:
        print(f"[scene-plan] WARN: {w}", file=sys.stderr)
    if errs:
        print("[scene-plan] validation FAILED:", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 1

    # Resolve assets for footage scenes.
    fetched_log: list[dict] = []
    for sc in scene_plan["scenes"]:
        if sc["style"] != "main_only":
            sc["_asset_path"] = resolve_asset(sc, session, fetched_log)

    # Emit shots.json (hook first, then body scenes).
    shots_out = [{"src_start": hook["src_start"], "src_end": hook["src_end"], "shot": "default"}]
    for sc in scene_plan["scenes"]:
        shots_out.append(to_shot(sc))
    shots_doc = {"segment_sec": None, "shots": shots_out}
    (h_dir / "shots.json").write_text(
        json.dumps(shots_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Emit broll.json.
    broll_out = []
    for sc in scene_plan["scenes"]:
        b = to_broll(sc)
        if b:
            broll_out.append(b)
    (h_dir / "broll.json").write_text(
        json.dumps(broll_out, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Summary.
    body_dist = Counter(s["shot"] for s in shots_out[1:])
    style_dist = Counter(sc["style"] for sc in scene_plan["scenes"])
    reused = sum(1 for f in fetched_log if f.get("reused"))
    fetched_new = sum(1 for f in fetched_log if not f.get("reused"))
    print(f"[scene-plan] scenes: {len(scene_plan['scenes'])} (body) + 1 (hook)")
    print(f"[scene-plan] style distribution: {dict(style_dist)}")
    print(f"[scene-plan] body shot distribution: {dict(body_dist)}")
    print(f"[scene-plan] broll entries: {len(broll_out)}")
    print(f"[scene-plan] footage reused: {reused} / fetched: {fetched_new}")
    print(f"[scene-plan] wrote {h_dir / 'shots.json'} and {h_dir / 'broll.json'}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

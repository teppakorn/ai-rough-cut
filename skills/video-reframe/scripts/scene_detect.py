#!/usr/bin/env python3
"""
PySceneDetect wrapper. Detects scene boundaries via content detection.

Uses downscale + frame-skip for speed.

Usage:
  python scene_detect.py --input slice.mp4 \\
    --downscale 4 --frame-skip 5 \\
    --src-offset 1724.0 \\
    --output scenes.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from scenedetect import open_video, SceneManager
    from scenedetect.detectors import ContentDetector
except ImportError:
    print("ERROR: scenedetect not installed. Run: pip install scenedetect[opencv]", file=sys.stderr)
    sys.exit(2)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--downscale", type=int, default=4)
    p.add_argument("--frame-skip", type=int, default=5)
    p.add_argument("--threshold", type=float, default=27.0)
    p.add_argument("--src-offset", type=float, default=0.0)
    p.add_argument("--output", required=True)
    args = p.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"ERROR: input not found: {input_path}", file=sys.stderr)
        return 1

    print(f"[scene_detect] processing {input_path.name}...", file=sys.stderr)
    video = open_video(str(input_path))
    sm = SceneManager()
    sm.add_detector(ContentDetector(threshold=args.threshold))

    sm.detect_scenes(
        video=video,
        frame_skip=args.frame_skip,
        show_progress=False,
    )

    scene_list = sm.get_scene_list()
    print(f"[scene_detect] found {len(scene_list)} scenes", file=sys.stderr)

    duration = video.duration.get_seconds() if hasattr(video, "duration") else None

    scenes = []
    if not scene_list:
        # No internal cuts → whole slice is one scene
        scenes.append({
            "src_start": round(args.src_offset, 3),
            "src_end": round(args.src_offset + (duration or 0.0), 3),
            "motion_score": 0.3,
        })
    else:
        for s in scene_list:
            start_sec = s[0].get_seconds()
            end_sec = s[1].get_seconds()
            scenes.append({
                "src_start": round(args.src_offset + start_sec, 3),
                "src_end": round(args.src_offset + end_sec, 3),
                # rough motion score from scene length (longer = static, shorter = motion)
                # we can't easily get a true motion score from SceneManager without reprocessing
                "motion_score": min(1.0, 5.0 / max(1.0, end_sec - start_sec)),
            })

    result = {"scenes": scenes}
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[scene_detect] OK → {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

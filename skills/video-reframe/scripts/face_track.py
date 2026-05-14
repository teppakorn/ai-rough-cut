#!/usr/bin/env python3
"""
Face tracking via MediaPipe BlazeFace, sampled per scene.

For each scene:
  - sample frames every sample_ms (or shorter if motion_score is high)
  - run BlazeFace, pick largest face, record center
  - smooth with low-pass filter
  - emit keyframes

Usage:
  python face_track.py --input slice.mp4 \\
    --scenes scenes.json \\
    --src-offset 1724.0 \\
    --sample-ms 500 \\
    --adaptive-sampling true \\
    --output crop.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    import cv2
    import numpy as np
except ImportError:
    print("ERROR: opencv-python / numpy not installed", file=sys.stderr)
    sys.exit(2)

# Use OpenCV Haar cascade for face detection (built into opencv, no model download needed).
# Slightly less accurate than MediaPipe BlazeFace but ~5ms/frame on CPU and zero setup.
# We can swap in MediaPipe tasks FaceDetector later if a .tflite model is bundled at setup time.
_CASCADE_PATH = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"


def make_detector():
    cascade = cv2.CascadeClassifier(_CASCADE_PATH)
    if cascade.empty():
        raise RuntimeError(f"failed to load cascade: {_CASCADE_PATH}")
    return cascade


def detect_face_center(detector, frame_bgr: np.ndarray):
    """Run Haar cascade, return (cx, cy, w, h, confidence) of largest face, or None."""
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    h, w = frame_bgr.shape[:2]
    # detectMultiScale returns list of (x, y, w, h) bboxes
    faces = detector.detectMultiScale(
        gray,
        scaleFactor=1.15,
        minNeighbors=4,
        minSize=(int(h * 0.08), int(h * 0.08)),
    )
    if len(faces) == 0:
        return None
    # pick largest bbox
    best = None
    best_area = 0
    for (fx, fy, fw, fh) in faces:
        area = fw * fh
        if area > best_area:
            best_area = area
            cx = fx + fw / 2
            cy = fy + fh / 2
            # Haar doesn't give a confidence score; use a quasi-confidence based on
            # bbox area relative to frame
            conf = min(1.0, (fw * fh) / (w * h) * 12.0)
            best = (cx, cy, fw, fh, conf)
    return best


def lowpass(values: list[float], alpha: float = 0.18) -> list[float]:
    """Simple exponential smoothing. Lower alpha = stronger smoothing (less jitter)."""
    if not values:
        return []
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1 - alpha) * out[-1])
    return out


def deadzone(values: list[float], threshold_px: float = 80.0) -> list[float]:
    """Hold position until movement exceeds threshold; then snap to new anchor.

    Output is piecewise-constant: each segment stays at the anchor until the
    incoming smoothed value moves more than threshold_px away. Eliminates
    small swaying motion within a talking head while still following genuine
    motion (e.g., person standing up).
    """
    if not values:
        return []
    anchor = values[0]
    out = [anchor]
    for v in values[1:]:
        if abs(v - anchor) > threshold_px:
            anchor = v
        out.append(anchor)
    return out


def process_scene(cap, fps: float, scene: dict, src_offset: float, sample_ms: int, src_width: int, src_height: int):
    """Process one scene → list of keyframes (src_time relative)."""
    scene_start_src = scene["src_start"]
    scene_end_src = scene["src_end"]
    # convert back to slice-local time
    start_local = scene_start_src - src_offset
    end_local = scene_end_src - src_offset

    sample_step_sec = sample_ms / 1000.0
    sample_times = []
    t = start_local
    while t < end_local:
        sample_times.append(t)
        t += sample_step_sec

    detector = make_detector()

    raw_centers = []  # list of (src_time, cx, cy, conf)
    last_cx = src_width / 2
    last_cy = src_height / 2
    for st in sample_times:
        # seek
        cap.set(cv2.CAP_PROP_POS_MSEC, st * 1000.0)
        ret, frame = cap.read()
        if not ret or frame is None:
            continue
        h, w = frame.shape[:2]
        result = detect_face_center(detector, frame)
        if result is None:
            # fallback to last known
            raw_centers.append((src_offset + st, last_cx, last_cy, 0.0))
            continue
        cx, cy, _, _, conf = result
        last_cx = cx
        last_cy = cy
        raw_centers.append((src_offset + st, cx, cy, conf))

    if not raw_centers:
        # fallback: scene center, single keyframe
        return [{
            "src_time": round(scene_start_src, 3),
            "x_center": round(src_width / 2),
            "y_center": round(src_height / 2),
            "zoom": 1.0,
            "confidence": 0.0,
        }]

    times = [r[0] for r in raw_centers]
    # Stronger smoothing + deadzone reduces sway-following on minor head movement.
    xs_smooth = lowpass([r[1] for r in raw_centers], alpha=0.18)
    ys_smooth = lowpass([r[2] for r in raw_centers], alpha=0.18)
    xs = deadzone(xs_smooth, threshold_px=80.0)
    ys = deadzone(ys_smooth, threshold_px=60.0)
    confs = [r[3] for r in raw_centers]

    return [
        {
            "src_time": round(t, 3),
            "x_center": int(round(x)),
            "y_center": int(round(y)),
            "zoom": 1.0,
            "confidence": round(c, 2),
        }
        for t, x, y, c in zip(times, xs, ys, confs)
    ]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--scenes", required=True)
    p.add_argument("--src-offset", type=float, default=0.0)
    p.add_argument("--sample-ms", type=int, default=500)
    p.add_argument("--adaptive-sampling", type=lambda x: x.lower() == "true", default=True)
    p.add_argument("--target-width", type=int, default=1080)
    p.add_argument("--target-height", type=int, default=1920)
    p.add_argument("--output", required=True)
    args = p.parse_args()

    input_path = Path(args.input)
    scenes_path = Path(args.scenes)
    if not input_path.exists() or not scenes_path.exists():
        print("ERROR: missing input files", file=sys.stderr)
        return 1

    cap = cv2.VideoCapture(str(input_path))
    if not cap.isOpened():
        print("ERROR: cannot open video", file=sys.stderr)
        return 1

    src_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps

    print(f"[face_track] {src_width}×{src_height} @ {fps:.1f}fps, {duration:.1f}s", file=sys.stderr)

    scene_data = json.loads(scenes_path.read_text(encoding="utf-8"))
    scenes = scene_data.get("scenes", [])
    print(f"[face_track] processing {len(scenes)} scenes", file=sys.stderr)

    # compute target crop dims given target aspect 9:16
    target_ratio = args.target_width / args.target_height  # 9/16 = 0.5625
    # we want to fit the target ratio inside source — height stays, width shrinks
    crop_height = src_height
    crop_width = int(round(src_height * target_ratio))
    if crop_width > src_width:
        # source is portrait already; use width-based cap
        crop_width = src_width
        crop_height = int(round(src_width / target_ratio))

    out_scenes = []
    for sc in scenes:
        sample_ms = args.sample_ms
        if args.adaptive_sampling:
            motion = sc.get("motion_score", 0.3)
            if motion > 0.7:
                sample_ms = 200
            elif motion > 0.3:
                sample_ms = 350

        kfs = process_scene(cap, fps, sc, args.src_offset, sample_ms, src_width, src_height)
        out_scenes.append({
            "src_start": sc["src_start"],
            "src_end": sc["src_end"],
            "keyframes": kfs,
        })

    cap.release()

    result = {
        "source_aspect": f"{src_width}:{src_height}",
        "target_aspect": f"{args.target_width}:{args.target_height}",
        "src_width": src_width,
        "src_height": src_height,
        "target_width": args.target_width,
        "target_height": args.target_height,
        "crop_width": crop_width,
        "crop_height": crop_height,
        "skipped": False,
        "scenes": out_scenes,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    n_kf = sum(len(s["keyframes"]) for s in out_scenes)
    print(f"[face_track] OK → {out_path} ({n_kf} keyframes across {len(out_scenes)} scenes)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

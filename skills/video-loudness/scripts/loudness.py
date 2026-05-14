#!/usr/bin/env python3
"""
Loudness analysis via Python (RMS-based, ffmpeg-decoded).

Why not ffmpeg ebur128?
    Remotion's bundled ffmpeg is a stripped build without the `ebur128` filter.
    Instead we decode the audio to PCM (using whatever ffmpeg is available) and
    compute RMS-based loudness in numpy. This is close enough to LUFS for
    highlight ranking and works with the bundled minimal ffmpeg.

Usage:
    python loudness.py --input audio.mp3 --output loud_segments.json \\
        [--step-sec 0.5] [--peak-z-threshold 2.0]

The script auto-resolves an ffmpeg binary via skills/_common/ffmpeg_helper.py
unless --ffmpeg overrides.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np  # type: ignore

# Resolve ffmpeg helper
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from _common.ffmpeg_helper import ffmpeg_path  # type: ignore
except Exception:
    def ffmpeg_path() -> str:
        return "ffmpeg"


def decode_pcm(audio_path: Path, ffmpeg: str, sample_rate: int = 16000) -> tuple[np.ndarray, int]:
    """Decode an audio file to mono PCM via ffmpeg, return (samples_f32, sample_rate)."""
    cmd = [
        ffmpeg, "-loglevel", "error",
        "-i", str(audio_path),
        "-f", "wav",
        "-acodec", "pcm_s16le",
        "-ar", str(sample_rate),
        "-ac", "1",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg decode failed (exit {proc.returncode}): "
            f"{proc.stderr.decode(errors='ignore')[:300]}"
        )
    buf = io.BytesIO(proc.stdout)
    with wave.open(buf, "rb") as wf:
        if wf.getnchannels() != 1:
            raise RuntimeError("expected mono PCM from ffmpeg")
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return data, sr


def rms_dbfs(samples: np.ndarray, window_samples: int) -> np.ndarray:
    """Compute RMS per fixed-size window, return array of dBFS values."""
    n_windows = len(samples) // window_samples
    if n_windows == 0:
        return np.array([], dtype=np.float32)
    # reshape & rms
    trimmed = samples[: n_windows * window_samples].reshape(n_windows, window_samples)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1))
    # convert to dB (avoid log(0))
    db = 20.0 * np.log10(np.maximum(rms, 1e-9))
    return db.astype(np.float32)


def find_peaks(
    times: np.ndarray,
    lufs: np.ndarray,
    z_threshold: float = 2.0,
    min_duration_sec: float = 0.5,
) -> list[dict]:
    if len(lufs) == 0:
        return []
    mean = float(np.mean(lufs))
    std = float(np.std(lufs, ddof=1)) if len(lufs) > 1 else 0.0
    if std < 1e-6:
        return []

    threshold = mean + z_threshold * std

    peaks = []
    in_peak = False
    peak_start = 0.0
    peak_max = -math.inf
    last_t = times[0]
    for t, l in zip(times, lufs):
        if l >= threshold:
            if not in_peak:
                peak_start = float(t)
                peak_max = float(l)
                in_peak = True
            else:
                peak_max = max(peak_max, float(l))
        else:
            if in_peak:
                if float(t) - peak_start >= min_duration_sec:
                    peaks.append({
                        "src_start": round(peak_start, 3),
                        "src_end":   round(float(t), 3),
                        "peak_lufs": round(peak_max, 2),
                        "z_score":   round((peak_max - mean) / std, 2),
                    })
                in_peak = False
                peak_max = -math.inf
        last_t = float(t)
    if in_peak and last_t - peak_start >= min_duration_sec:
        peaks.append({
            "src_start": round(peak_start, 3),
            "src_end":   round(last_t, 3),
            "peak_lufs": round(peak_max, 2),
            "z_score":   round((peak_max - mean) / std, 2),
        })
    peaks.sort(key=lambda p: -p["peak_lufs"])
    return peaks


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="audio/video file (any format ffmpeg decodes)")
    p.add_argument("--output", required=True)
    p.add_argument("--step-sec", type=float, default=0.5, help="downsample window size in seconds")
    p.add_argument("--peak-z-threshold", type=float, default=2.0)
    p.add_argument("--peak-min-duration", type=float, default=0.5)
    p.add_argument("--ffmpeg", default=None, help="override ffmpeg binary path")
    args = p.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(f"ERROR: not found: {in_path}", file=sys.stderr)
        return 1

    ffmpeg = args.ffmpeg or ffmpeg_path()
    print(f"[loudness] ffmpeg={ffmpeg}", file=sys.stderr)
    print(f"[loudness] decoding {in_path}...", file=sys.stderr)
    try:
        samples, sr = decode_pcm(in_path, ffmpeg, sample_rate=16000)
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    duration_sec = len(samples) / sr
    print(f"[loudness] decoded {len(samples)} samples @ {sr}Hz ({duration_sec:.1f}s)", file=sys.stderr)

    window_samples = int(sr * args.step_sec)
    db = rms_dbfs(samples, window_samples)
    times = np.arange(len(db)) * args.step_sec
    print(f"[loudness] {len(db)} windows @ {args.step_sec}s step", file=sys.stderr)

    # Approximate LUFS from dBFS (very rough, but order is what matters for ranking).
    # Real EBU R128 LUFS would need K-weighting filter; we skip that.
    lufs = db  # treat dBFS as proxy LUFS

    baseline = float(np.mean(lufs)) if len(lufs) else -23.0
    peaks = find_peaks(times, lufs, args.peak_z_threshold, args.peak_min_duration)

    print(f"[loudness] baseline={baseline:.2f} dBFS, peaks={len(peaks)}", file=sys.stderr)

    result = {
        "baseline_lufs": round(baseline, 2),  # named lufs for compatibility, actually dBFS
        "step_sec": args.step_sec,
        "method": "rms_dbfs_approx",
        "samples": [
            {
                "src_time": round(float(t), 3),
                "lufs": round(float(l), 2),
                "delta": round(float(l) - baseline, 2),
            }
            for t, l in zip(times, lufs)
        ],
        "peaks": peaks,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[loudness] OK → {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

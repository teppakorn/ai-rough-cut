#!/usr/bin/env python3
"""
Transcribe audio via fal.ai (Wizper or fal-ai/whisper) or ElevenLabs.

Outputs JSON in source-time coordinates.

Usage:
  Stage 1 (segment):
    python transcribe_fal.py \\
      --input audio.mp3 --output transcript.json \\
      --provider wizper --language th \\
      --max-segment-len 4 --merge-chunks false

  Stage 2 (word-level slice):
    python transcribe_fal.py \\
      --input audio_slice.mp3 --output words.json \\
      --provider fal-whisper --chunk-level word \\
      --language th --src-offset 1724.0
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# Load .env (project-root / session / plugin-install)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from _common.env_loader import load_env  # type: ignore
    load_env()
except Exception:
    pass  # dotenv missing or any error — fall back to os.environ

try:
    import fal_client
except ImportError:
    print("ERROR: fal-client not installed. Run: pip install fal-client", file=sys.stderr)
    sys.exit(2)


# ---------------- arg parsing ----------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="audio file path")
    p.add_argument("--output", required=True, help="output JSON path")
    p.add_argument(
        "--provider",
        choices=["wizper", "fal-whisper", "elevenlabs"],
        default="wizper",
    )
    p.add_argument("--language", default="th")
    p.add_argument(
        "--chunk-level",
        choices=["segment", "word"],
        default="segment",
        help="only meaningful for fal-whisper",
    )
    p.add_argument(
        "--max-segment-len",
        type=int,
        default=10,
        help="Wizper: max chunk duration in seconds (Wizper requires >=10)",
    )
    p.add_argument(
        "--merge-chunks",
        type=lambda x: x.lower() == "true",
        default=False,
    )
    p.add_argument(
        "--src-offset",
        type=float,
        default=0.0,
        help="add this offset to all timestamps to map back to source time",
    )
    p.add_argument("--retries", type=int, default=3)
    return p.parse_args()


# ---------------- fal client ----------------

def upload_audio(input_path: str) -> str:
    print(f"[transcribe] Uploading {input_path}...", file=sys.stderr)
    return fal_client.upload_file(input_path)


def call_with_retry(model_id: str, arguments: dict, retries: int = 3) -> dict:
    delays = [5, 15, 45]
    last_err = None
    for attempt in range(retries):
        try:
            result = fal_client.run(model_id, arguments=arguments)
            return result
        except Exception as e:  # broad: fal_client may raise various
            msg = str(e)
            last_err = e
            print(f"[transcribe] attempt {attempt + 1} failed: {msg}", file=sys.stderr)
            if attempt < retries - 1:
                sleep_s = delays[min(attempt, len(delays) - 1)]
                print(f"[transcribe] retrying in {sleep_s}s...", file=sys.stderr)
                time.sleep(sleep_s)
    raise RuntimeError(f"All {retries} attempts failed. Last: {last_err}")


# ---------------- providers ----------------

def transcribe_wizper(args: argparse.Namespace) -> dict:
    audio_url = upload_audio(args.input)
    arguments = {
        "audio_url": audio_url,
        "task": "transcribe",
        "language": args.language,
        "chunk_level": "segment",
        "max_segment_len": args.max_segment_len,
        "merge_chunks": args.merge_chunks,
        "version": "3",
    }
    raw = call_with_retry("fal-ai/wizper", arguments, args.retries)
    return raw


def transcribe_fal_whisper(args: argparse.Namespace) -> dict:
    audio_url = upload_audio(args.input)
    arguments = {
        "audio_url": audio_url,
        "task": "transcribe",
        "language": args.language,
        "chunk_level": args.chunk_level,
        "diarize": False,
        "version": "3",
    }
    raw = call_with_retry("fal-ai/whisper", arguments, args.retries)
    return raw


def transcribe_elevenlabs(args: argparse.Namespace) -> dict:
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY env var not set")

    import requests

    url = "https://api.elevenlabs.io/v1/speech-to-text"
    headers = {"xi-api-key": api_key}
    with open(args.input, "rb") as f:
        files = {"file": f}
        data = {
            "model_id": "scribe_v1",
            "language_code": args.language,
            "timestamps_granularity": "word",
            "diarize": "false",
        }
        resp = requests.post(url, headers=headers, files=files, data=data, timeout=600)
        resp.raise_for_status()
    return resp.json()


# ---------------- normalization to canonical schema ----------------

def normalize_wizper(raw: dict, src_offset: float) -> dict:
    """Wizper output → canonical { text, chunks[{src_start, src_end, text}], language }"""
    chunks = []
    for ch in raw.get("chunks", []):
        ts = ch.get("timestamp", [None, None])
        if ts[0] is None or ts[1] is None:
            continue
        chunks.append({
            "src_start": float(ts[0]) + src_offset,
            "src_end":   float(ts[1]) + src_offset,
            "text":      ch.get("text", "").strip(),
        })
    return {
        "provider": "wizper",
        "text": raw.get("text", ""),
        "chunks": chunks,
        "language": (raw.get("languages") or ["und"])[0],
    }


def normalize_fal_whisper_word(raw: dict, src_offset: float) -> dict:
    """fal-ai/whisper word-level → canonical { words[{src_start, src_end, text, prob}] }"""
    words = []
    for ch in raw.get("chunks", []):
        ts = ch.get("timestamp", [None, None])
        if ts[0] is None or ts[1] is None:
            continue
        words.append({
            "src_start": float(ts[0]) + src_offset,
            "src_end":   float(ts[1]) + src_offset,
            "text":      ch.get("text", "").strip(),
            "prob":      ch.get("probability", 1.0),
        })
    return {
        "provider": "fal-whisper",
        "text": raw.get("text", ""),
        "words": words,
        "src_offset": src_offset,
        "language": (raw.get("languages") or ["und"])[0],
    }


def normalize_elevenlabs(raw: dict, src_offset: float, chunk_level: str) -> dict:
    """ElevenLabs Scribe → canonical schema"""
    if chunk_level == "word":
        words = []
        for w in raw.get("words", []):
            words.append({
                "src_start": float(w.get("start", 0)) + src_offset,
                "src_end":   float(w.get("end", 0)) + src_offset,
                "text":      w.get("text", "").strip(),
                "prob":      w.get("confidence", 1.0),
            })
        return {
            "provider": "elevenlabs",
            "text": raw.get("text", ""),
            "words": words,
            "src_offset": src_offset,
            "language": raw.get("language_code", "und"),
        }
    else:
        # group words by sentences (rough)
        chunks = []
        cur = {"src_start": None, "src_end": None, "text": ""}
        for w in raw.get("words", []):
            if cur["src_start"] is None:
                cur["src_start"] = float(w.get("start", 0)) + src_offset
            cur["src_end"] = float(w.get("end", 0)) + src_offset
            cur["text"] += " " + w.get("text", "")
            if w.get("text", "").rstrip().endswith((".", "?", "!", "ครับ", "ค่ะ")):
                chunks.append({**cur, "text": cur["text"].strip()})
                cur = {"src_start": None, "src_end": None, "text": ""}
        if cur["src_start"] is not None:
            chunks.append({**cur, "text": cur["text"].strip()})
        return {
            "provider": "elevenlabs",
            "text": raw.get("text", ""),
            "chunks": chunks,
            "language": raw.get("language_code", "und"),
        }


# ---------------- main ----------------

def main() -> int:
    args = parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(f"ERROR: input file not found: {in_path}", file=sys.stderr)
        return 1

    if args.provider in ("wizper", "fal-whisper") and not os.environ.get("FAL_KEY"):
        print("ERROR: FAL_KEY env var not set", file=sys.stderr)
        return 1

    print(f"[transcribe] provider={args.provider} input={in_path.name}", file=sys.stderr)

    try:
        if args.provider == "wizper":
            raw = transcribe_wizper(args)
            result = normalize_wizper(raw, args.src_offset)
        elif args.provider == "fal-whisper":
            raw = transcribe_fal_whisper(args)
            if args.chunk_level == "word":
                result = normalize_fal_whisper_word(raw, args.src_offset)
            else:
                # whisper segment level: same shape as wizper basically
                result = normalize_wizper(raw, args.src_offset)
                result["provider"] = "fal-whisper"
        elif args.provider == "elevenlabs":
            raw = transcribe_elevenlabs(args)
            result = normalize_elevenlabs(raw, args.src_offset, args.chunk_level)
        else:
            print(f"ERROR: unknown provider {args.provider}", file=sys.stderr)
            return 1
    except Exception as e:
        print(f"ERROR: transcription failed: {e}", file=sys.stderr)
        return 1

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    n_units = len(result.get("words", result.get("chunks", [])))
    print(f"[transcribe] OK → {out_path} ({n_units} units)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

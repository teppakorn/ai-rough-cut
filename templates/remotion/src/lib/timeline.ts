/**
 * Helpers for converting between source time, render time, and frames.
 *
 * audioMap segments map render-time spans back to source-time spans.
 * All render-time values are stored as FRAMES in props.json.
 */

export type AudioMapSegment = {
  render_start_frame: number;
  render_end_frame: number;
  src_start: number;
  src_end: number;
};

export function srcSecondsToRenderFrame(
  srcSec: number,
  audioMap: AudioMapSegment[],
  fps: number,
): number | null {
  for (const seg of audioMap) {
    if (srcSec >= seg.src_start && srcSec <= seg.src_end) {
      const offsetSec = srcSec - seg.src_start;
      const offsetFrames = Math.round(offsetSec * fps);
      return seg.render_start_frame + offsetFrames;
    }
  }
  return null;
}

export function renderFrameToSrcSeconds(
  renderFrame: number,
  audioMap: AudioMapSegment[],
  fps: number,
): number | null {
  for (const seg of audioMap) {
    if (renderFrame >= seg.render_start_frame && renderFrame <= seg.render_end_frame) {
      const offsetFrames = renderFrame - seg.render_start_frame;
      const offsetSec = offsetFrames / fps;
      return seg.src_start + offsetSec;
    }
  }
  return null;
}

export function clamp(v: number, min: number, max: number): number {
  return Math.min(Math.max(v, min), max);
}

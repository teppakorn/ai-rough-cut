import React from "react";
import { AbsoluteFill, OffthreadVideo, Video, interpolate, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { z } from "zod";

export const cropKeyframeSchema = z.object({
  frame: z.number(),
  x_center: z.number(),
  y_center: z.number(),
  zoom: z.number().default(1.0),
});

export const cropSceneSchema = z.object({
  render_start_frame: z.number(),
  render_end_frame: z.number(),
  keyframes: z.array(cropKeyframeSchema),
});

export const reframeSchema = z.object({
  src_width: z.number(),
  src_height: z.number(),
  crop_width: z.number(),
  crop_height: z.number(),
  target_width: z.number(),
  target_height: z.number(),
  scenes: z.array(cropSceneSchema),
});

export type ReframeProps = z.infer<typeof reframeSchema>;

export const shotSchema = z.object({
  render_start_frame: z.number(),
  render_end_frame: z.number(),
  shot: z.enum(["default", "close_in", "medium_out", "wide_full", "split_top_broll"]),
  /** Asset path for split_top_broll — public-relative URL like "/assets/foo.mp4" */
  broll_asset: z.string().optional(),
  /**
   * Zoom multiplier applied to the main-video half of split_top_broll. Stacks on top of
   * the base face-tracked zoom. Default 1.0 (= base crop). Examples: 1.3 ≈ close_in,
   * 0.75 ≈ medium_out. Ignored for other shot types.
   */
  main_zoom: z.number().optional(),
});

export type ShotProps = z.infer<typeof shotSchema>;

type Props = {
  src: string;
  startFromFrame: number;
  endAtFrame: number;
  reframe: ReframeProps | null;
  shots?: ShotProps[];
  // absoluteOffset: render frame at which this <Sequence> starts. Used to look up shot/scene
  // because useCurrentFrame() inside a Sequence is local (relative to from=...) and we need absolute.
  absoluteFrameOffset?: number;
};

const SHOT_ZOOM: Record<string, number> = {
  default: 1.0,
  close_in: 1.3,
  medium_out: 0.75,
  // wide_full handled specially (bypasses crop)
};

function findActiveScene(scenes: ReframeProps["scenes"], frame: number) {
  for (const sc of scenes) {
    if (frame >= sc.render_start_frame && frame <= sc.render_end_frame) {
      return sc;
    }
  }
  return null;
}

function findActiveShot(shots: ShotProps[] | undefined, frame: number): ShotProps["shot"] {
  if (!shots) return "default";
  const s = shots.find(
    (x) => frame >= x.render_start_frame && frame < x.render_end_frame,
  );
  return s?.shot ?? "default";
}

function findActiveShotEntry(shots: ShotProps[] | undefined, frame: number): ShotProps | null {
  if (!shots) return null;
  return shots.find((x) => frame >= x.render_start_frame && frame < x.render_end_frame) ?? null;
}

function interpolateKeyframes(
  keyframes: ReframeProps["scenes"][number]["keyframes"],
  frame: number,
): { x: number; y: number; zoom: number } {
  if (keyframes.length === 0) return { x: 0, y: 0, zoom: 1 };
  if (keyframes.length === 1) {
    return { x: keyframes[0].x_center, y: keyframes[0].y_center, zoom: keyframes[0].zoom };
  }
  let prev = keyframes[0];
  let next = keyframes[keyframes.length - 1];
  for (let i = 0; i < keyframes.length - 1; i++) {
    if (frame >= keyframes[i].frame && frame <= keyframes[i + 1].frame) {
      prev = keyframes[i];
      next = keyframes[i + 1];
      break;
    }
  }
  if (prev.frame === next.frame) {
    return { x: prev.x_center, y: prev.y_center, zoom: prev.zoom };
  }
  const x = interpolate(frame, [prev.frame, next.frame], [prev.x_center, next.x_center]);
  const y = interpolate(frame, [prev.frame, next.frame], [prev.y_center, next.y_center]);
  const zoom = interpolate(frame, [prev.frame, next.frame], [prev.zoom, next.zoom]);
  return { x, y, zoom };
}

export const ReframedVideo: React.FC<Props> = ({
  src,
  startFromFrame,
  endAtFrame,
  reframe,
  shots,
  absoluteFrameOffset = 0,
}) => {
  const frame = useCurrentFrame();
  const { width: outW, height: outH } = useVideoConfig();
  const absFrame = frame + absoluteFrameOffset;

  const activeShotEntry = findActiveShotEntry(shots, absFrame);
  const activeShot: ShotProps["shot"] = activeShotEntry?.shot ?? "default";

  // ─── SPLIT_TOP_BROLL: top half = video footage, bottom half = main talking head (cropped)
  if (activeShot === "split_top_broll" && activeShotEntry?.broll_asset && reframe) {
    const brollSrc = /^https?:\/\//.test(activeShotEntry.broll_asset)
      ? activeShotEntry.broll_asset
      : staticFile(activeShotEntry.broll_asset);
    // Compute the same crop logic but scale to fit the BOTTOM HALF only (outH/2 instead of outH).
    const { src_width, src_height, crop_width, crop_height } = reframe;
    const scene = findActiveScene(reframe.scenes, absFrame);
    const center = scene
      ? interpolateKeyframes(scene.keyframes, absFrame)
      : { x: src_width / 2, y: src_height / 2, zoom: 1.0 };
    // main_zoom lets a scene_plan footage_top_half scene zoom the bottom-half main video
    // (default 1.0 = legacy behavior; 1.3 ≈ close_in, 0.75 ≈ medium_out).
    const mainZoom = activeShotEntry.main_zoom ?? 1.0;
    const effectiveZoom = center.zoom * mainZoom;
    let cw = crop_width / effectiveZoom;
    let ch = crop_height / effectiveZoom;
    if (cw > src_width) cw = src_width;
    if (ch > src_height) ch = src_height;
    let cx = center.x - cw / 2;
    let cy = center.y - ch / 2;
    cx = Math.max(0, Math.min(cx, src_width - cw));
    cy = Math.max(0, Math.min(cy, src_height - ch));
    const halfH = outH / 2;
    const scale = Math.max(outW / cw, halfH / ch);
    const videoScreenW = src_width * scale;
    const videoScreenH = src_height * scale;
    const offsetX = outW / 2 - (cx + cw / 2) * scale;
    const offsetY = halfH / 2 - (cy + ch / 2) * scale; // center within bottom half

    return (
      <AbsoluteFill style={{ backgroundColor: "#000" }}>
        {/* Top half: video b-roll, cover */}
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: halfH, overflow: "hidden" }}>
          <OffthreadVideo
            src={brollSrc}
            muted
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </div>
        {/* Bottom half: cropped main video */}
        <div style={{ position: "absolute", top: halfH, left: 0, width: "100%", height: halfH, overflow: "hidden" }}>
          <Video
            src={src}
            startFrom={startFromFrame}
            endAt={endAtFrame}
            style={{
              position: "absolute",
              width: videoScreenW,
              height: videoScreenH,
              left: offsetX,
              top: offsetY,
            }}
          />
        </div>
      </AbsoluteFill>
    );
  }

  // ─── WIDE_FULL: show entire source frame fit-to-width with blurred bg
  if (activeShot === "wide_full") {
    return (
      <AbsoluteFill style={{ backgroundColor: "#000" }}>
        {/* Blurred bg — same video scaled to cover, muted to avoid audio doubling */}
        <Video
          src={src}
          startFrom={startFromFrame}
          endAt={endAtFrame}
          muted
          style={{
            position: "absolute",
            inset: 0,
            width: "100%",
            height: "100%",
            objectFit: "cover",
            filter: "blur(48px) brightness(0.55)",
            transform: "scale(1.15)",
          }}
        />
        {/* Foreground — entire source frame, fit-to-width, vertically centered */}
        <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
          <Video
            src={src}
            startFrom={startFromFrame}
            endAt={endAtFrame}
            style={{
              width: "100%",
              height: "auto",
              objectFit: "contain",
            }}
          />
        </AbsoluteFill>
      </AbsoluteFill>
    );
  }

  // ─── default / close_in / medium_out: crop-based
  if (!reframe) {
    // no reframe data — just show video as-is, contained
    return (
      <Video
        src={src}
        startFrom={startFromFrame}
        endAt={endAtFrame}
        style={{ width: "100%", height: "100%", objectFit: "contain" }}
      />
    );
  }

  const { src_width, src_height, crop_width, crop_height } = reframe;
  const scene = findActiveScene(reframe.scenes, absFrame);
  const center = scene
    ? interpolateKeyframes(scene.keyframes, absFrame)
    : { x: src_width / 2, y: src_height / 2, zoom: 1.0 };

  // shot zoom multiplier on top of the base zoom in the keyframe
  const shotZoom = SHOT_ZOOM[activeShot] ?? 1.0;
  const effectiveZoom = center.zoom * shotZoom;

  // crop window centered on (x, y), clamped to source bounds
  let cw = crop_width / effectiveZoom;
  let ch = crop_height / effectiveZoom;
  // clamp crop window to source size
  if (cw > src_width) cw = src_width;
  if (ch > src_height) ch = src_height;
  let cx = center.x - cw / 2;
  let cy = center.y - ch / 2;
  cx = Math.max(0, Math.min(cx, src_width - cw));
  cy = Math.max(0, Math.min(cy, src_height - ch));

  // Scale must cover BOTH dimensions of the output, so we use max(outW/cw, outH/ch).
  // Using only outW/cw can leave the bottom black when the crop window is wider than tall
  // (e.g. shot=medium_out clamps ch to src_height and the resulting aspect is wider than 9:16).
  const scale = Math.max(outW / cw, outH / ch);
  const videoScreenW = src_width * scale;
  const videoScreenH = src_height * scale;
  // Recompute offsets so the crop center stays in the middle of the output viewport.
  const offsetX = outW / 2 - (cx + cw / 2) * scale;
  const offsetY = outH / 2 - (cy + ch / 2) * scale;

  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        overflow: "hidden",
        position: "relative",
        backgroundColor: "#000",
      }}
    >
      <Video
        src={src}
        startFrom={startFromFrame}
        endAt={endAtFrame}
        style={{
          position: "absolute",
          width: videoScreenW,
          height: videoScreenH,
          left: offsetX,
          top: offsetY,
        }}
      />
    </div>
  );
};

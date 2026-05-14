import React from "react";
import { AbsoluteFill, Video, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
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
  shot: z.enum(["default", "close_in", "medium_out", "wide_full"]),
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

  const activeShot = findActiveShot(shots, absFrame);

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

  // scale video so crop window maps to output width
  const scale = outW / cw;
  const videoScreenW = src_width * scale;
  const videoScreenH = src_height * scale;
  const offsetX = -cx * scale;
  const offsetY = -cy * scale;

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

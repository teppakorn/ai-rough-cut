import React from "react";
import { AbsoluteFill, Sequence } from "remotion";
import { z } from "zod";

import { Subtitle, subtitleSchema } from "./components/Subtitle";
import { Super, superSchema } from "./components/Super";
import { Broll, brollSchema } from "./components/Broll";
import { reframeSchema, shotSchema } from "./components/ReframedVideo";
import { AudioStitched, audioMapSchema } from "./components/AudioStitched";

export const propsSchema = z.object({
  id: z.string(),
  fps: z.number().default(30),
  width: z.number().default(1080),
  height: z.number().default(1920),
  durationInFrames: z.number(),
  source: z.object({
    path: z.string(),
    hook: z.object({
      src_start: z.number(),
      src_end: z.number(),
      render_start_frame: z.number(),
      render_end_frame: z.number(),
    }),
    body: z.object({
      src_start: z.number(),
      src_end: z.number(),
    }),
    audioMap: z.array(audioMapSchema),
  }),
  subtitle: z.array(subtitleSchema).default([]),
  super: z.array(superSchema).default([]),
  broll: z.array(brollSchema).default([]),
  reframe: reframeSchema.nullable().default(null),
  shots: z.array(shotSchema).default([]),
  /**
   * Render mode:
   * - "full" (default): main video + all overlays composited together.
   * - "overlay_only": skip main video & shot variation; render ONLY subtitle/super/broll on
   *   transparent bg. Used by the hybrid render pipeline (Option B in video-render SKILL.md).
   */
  mode: z.enum(["full", "overlay_only"]).default("full"),
});

export type HighlightProps = z.infer<typeof propsSchema>;

export const defaultProps: HighlightProps = {
  id: "demo",
  fps: 30,
  width: 1080,
  height: 1920,
  durationInFrames: 60,
  source: {
    path: "",
    hook: { src_start: 0, src_end: 2, render_start_frame: 0, render_end_frame: 60 },
    body: { src_start: 0, src_end: 0 },
    audioMap: [],
  },
  subtitle: [],
  super: [],
  broll: [],
  reframe: null,
  shots: [],
  mode: "full",
};

export const Highlight: React.FC<HighlightProps> = (props) => {
  const { source, subtitle, super: supers, broll, reframe, shots, mode } = props;
  const isOverlayOnly = mode === "overlay_only";

  return (
    <AbsoluteFill style={{ backgroundColor: isOverlayOnly ? "transparent" : "#000" }}>
      {/* Main video — skipped in overlay_only mode (ffmpeg handles it in Option B hybrid) */}
      {!isOverlayOnly && (
        <AudioStitched
          sourcePath={source.path}
          audioMap={source.audioMap}
          reframe={reframe}
          shots={shots}
        />
      )}

      {/* Broll layer */}
      {broll.map((b, i) => (
        <Sequence
          key={`broll-${i}`}
          from={b.render_start_frame}
          durationInFrames={b.render_end_frame - b.render_start_frame}
        >
          <Broll {...b} />
        </Sequence>
      ))}

      {/* Super layer */}
      {supers.map((s, i) => (
        <Sequence
          key={`super-${i}`}
          from={s.render_start_frame}
          durationInFrames={s.render_end_frame - s.render_start_frame}
        >
          <Super {...s} />
        </Sequence>
      ))}

      {/* Subtitle layer */}
      {subtitle.map((line, i) => (
        <Sequence
          key={`sub-${i}`}
          from={line.render_start_frame}
          durationInFrames={line.render_end_frame - line.render_start_frame}
        >
          <Subtitle {...line} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};

import React from "react";
import { AbsoluteFill, useCurrentFrame, spring, useVideoConfig } from "remotion";
import { loadFont } from "@remotion/google-fonts/Kanit";
import { z } from "zod";

const { fontFamily } = loadFont("normal", {
  weights: ["400", "500", "700"],
  subsets: ["thai", "latin", "latin-ext"],
});

export const wordSchema = z.object({
  text: z.string(),
  render_start_frame: z.number(),
  render_end_frame: z.number(),
});

export const subtitleSchema = z.object({
  text: z.string(),
  render_start_frame: z.number(),
  render_end_frame: z.number(),
  words: z.array(wordSchema),
});

export type SubtitleProps = z.infer<typeof subtitleSchema>;

const POP_SCALE_FROM = 1.4;
const POP_DURATION_FRAMES = 8;

/**
 * One-word-at-a-time karaoke style. Centered on screen, large.
 */
export const Subtitle: React.FC<SubtitleProps> = ({ words, render_start_frame }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const absFrame = frame + render_start_frame;

  const active = words.find(
    (w) => absFrame >= w.render_start_frame && absFrame < w.render_end_frame,
  );
  if (!active) return null;

  const sinceStart = absFrame - active.render_start_frame;
  const scale = spring({
    frame: sinceStart,
    fps,
    config: { damping: 12, stiffness: 220, mass: 0.5 },
    from: POP_SCALE_FROM,
    to: 1.0,
    durationInFrames: POP_DURATION_FRAMES,
  });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: "0 40px",
      }}
    >
      <span
        style={{
          fontFamily,
          fontWeight: 700,
          fontSize: 120,
          color: "#FFFFFF",
          transform: `scale(${scale})`,
          display: "inline-block",
          textShadow: "0 6px 18px rgba(0,0,0,0.95), 0 0 10px rgba(0,0,0,0.9)",
          WebkitTextStroke: "6px #000",
          paintOrder: "stroke fill",
          whiteSpace: "nowrap",
          maxWidth: "100%",
          textAlign: "center",
        }}
      >
        {active.text}
      </span>
    </AbsoluteFill>
  );
};

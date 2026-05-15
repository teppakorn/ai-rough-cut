import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { loadFont } from "@remotion/google-fonts/Kanit";
import { z } from "zod";

const { fontFamily } = loadFont("normal", {
  weights: ["400", "500", "700"],
  subsets: ["thai", "latin", "latin-ext"],
});

export const superSchema = z.object({
  text: z.string(),
  render_start_frame: z.number(),
  render_end_frame: z.number(),
  size_multiplier: z.number().default(2.0),
  color: z.string().default("#FFD60A"),
});

export type SuperProps = z.infer<typeof superSchema>;

const FADE_FRAMES = 6;
// Base × size_multiplier = final super px. Bumped 1.5× per feedback (48 → 72).
const SUBTITLE_BASE_PX = 72;

// Pop animation: enters at 2× then springs down to 1× in ~6 frames (~200ms @30fps)
const POP_SCALE_FROM = 2.0;
const POP_DURATION_FRAMES = 6;

export const Super: React.FC<SuperProps> = ({
  text,
  render_start_frame,
  render_end_frame,
  size_multiplier,
  color,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const duration = render_end_frame - render_start_frame;

  const opacity = interpolate(
    frame,
    [0, FADE_FRAMES, duration - FADE_FRAMES, duration],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
  );

  const scale = spring({
    frame,
    fps,
    config: { damping: 14, stiffness: 260, mass: 0.45 },
    from: POP_SCALE_FROM,
    to: 1.0,
    durationInFrames: POP_DURATION_FRAMES,
  });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "flex-start",
        alignItems: "center",
        paddingTop: 60,
      }}
    >
      <div
        style={{
          opacity,
          transform: `scale(${scale})`,
          maxWidth: "92%",
        }}
      >
        <div
          style={{
            fontFamily,
            fontWeight: 700,
            fontSize: Math.round(SUBTITLE_BASE_PX * size_multiplier),
            color,
            textAlign: "center",
            lineHeight: 1.15,
            textShadow: "0 4px 16px rgba(0,0,0,0.95), 0 0 8px rgba(0,0,0,0.9)",
            WebkitTextStroke: "3px #000",
            paintOrder: "stroke fill",
            // wrap long text to a new line so it never overflows the frame width;
            // pre-wrap also honors explicit \n in the source text (used for multi-line hook supers).
            whiteSpace: "pre-wrap",
            wordBreak: "break-word",
          }}
        >
          {text}
        </div>
      </div>
    </AbsoluteFill>
  );
};

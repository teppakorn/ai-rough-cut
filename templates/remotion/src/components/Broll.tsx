import React from "react";
import { AbsoluteFill, Img, staticFile, interpolate, useCurrentFrame } from "remotion";
import { z } from "zod";

export const brollSchema = z.object({
  asset: z.string(),
  label: z.string().default(""),
  style: z.enum(["pip_top_center", "cutaway", "split_screen"]).default("pip_top_center"),
  render_start_frame: z.number(),
  render_end_frame: z.number(),
});

export type BrollProps = z.infer<typeof brollSchema>;

const FADE_FRAMES = 4;

export const Broll: React.FC<BrollProps> = ({ asset, label, style, render_start_frame, render_end_frame }) => {
  const frame = useCurrentFrame();
  const duration = render_end_frame - render_start_frame;
  const opacity = interpolate(
    frame,
    [0, FADE_FRAMES, duration - FADE_FRAMES, duration],
    [0, 1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
  );

  // asset paths in props.json are public/-relative URLs (e.g. "/assets/openai_logo.png").
  // Wrap with staticFile() so Remotion serves them from the public/ folder.
  const src = /^https?:\/\//.test(asset) ? asset : staticFile(asset);

  if (style === "cutaway") {
    return (
      <AbsoluteFill style={{ opacity }}>
        {/* Blurred-scaled background of the same image */}
        <Img
          src={src}
          style={{
            position: "absolute",
            inset: 0,
            width: "100%",
            height: "100%",
            objectFit: "cover",
            filter: "blur(40px) brightness(0.7)",
            transform: "scale(1.15)",
          }}
        />
        {/* Crisp foreground image — no label, no frame */}
        <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
          <Img
            src={src}
            style={{
              maxWidth: "85%",
              maxHeight: "75%",
              objectFit: "contain",
              boxShadow: "0 12px 48px rgba(0,0,0,0.4)",
              borderRadius: 12,
            }}
          />
        </AbsoluteFill>
      </AbsoluteFill>
    );
  }

  if (style === "split_screen") {
    // top half = original (we don't render here; original video shows behind via z-order)
    // bottom half = broll asset, centered
    return (
      <AbsoluteFill style={{ opacity }}>
        <div style={{
          position: "absolute",
          top: "50%",
          left: 0,
          right: 0,
          bottom: 0,
          background: "#111",
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          overflow: "hidden",
        }}>
          <Img src={src} style={{ width: "85%", height: "85%", objectFit: "contain" }} />
        </div>
      </AbsoluteFill>
    );
  }

  // pip_top_center (default) — naked image, no frame/bg/label
  return (
    <AbsoluteFill
      style={{
        opacity,
        justifyContent: "flex-start",
        alignItems: "center",
        paddingTop: 180,
      }}
    >
      <Img
        src={src}
        style={{
          maxWidth: 840,
          maxHeight: 840,
          objectFit: "contain",
        }}
      />
    </AbsoluteFill>
  );
};

import React from "react";
import { AbsoluteFill, Img, OffthreadVideo, staticFile, interpolate, useCurrentFrame } from "remotion";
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

const isVideoAsset = (path: string) => /\.(mp4|webm|mov|m4v)(\?|$)/i.test(path);

const MediaAsset: React.FC<{ src: string; style: React.CSSProperties }> = ({ src, style }) => {
  if (isVideoAsset(src)) {
    return <OffthreadVideo src={src} style={style} muted />;
  }
  return <Img src={src} style={style} />;
};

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

  const isVideo = isVideoAsset(asset);
  // For videos, prefer cover (fill the frame). For images (logos), keep contain.
  const fgFit: React.CSSProperties["objectFit"] = isVideo ? "cover" : "contain";

  if (style === "cutaway") {
    // Video: fill the entire frame with cover (no boxed thumbnail). Image: contain in 85%/75% box.
    //
    // ⚠️ Perf cost: this layout fully covers main video, but Highlight.tsx still keeps
    // <AudioStitched/> rendering as a sibling — so Chrome decodes + reframes the main
    // source for these frames even though no pixels of it will be visible. Measured ~3×
    // slowdown for cutaway frames in h8 profiling (May 2026).
    //
    // TODO: have Highlight.tsx detect cutaway-style brolls active at the current frame
    // and short-circuit AudioStitched into an audio-only invisible 1×1 element
    // (same trick as ai-heygen-short's LayoutFootageZoomBlurBg).
    return (
      <AbsoluteFill style={{ opacity }}>
        {/* Blurred-scaled background of the same asset */}
        <MediaAsset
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
        {/* Foreground */}
        {isVideo ? (
          // Video: cover full 9:16 frame (no margins — same plane as the talking head)
          <MediaAsset
            src={src}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
            }}
          />
        ) : (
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
        )}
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
          <MediaAsset src={src} style={{ width: "100%", height: "100%", objectFit: fgFit }} />
        </div>
      </AbsoluteFill>
    );
  }

  // pip_top_center (default) — naked asset, no frame/bg/label.
  // Logos (images) at ~38% of frame width so they don't dominate; videos slightly larger.
  const pipSize = isVideo ? 540 : 420;
  return (
    <AbsoluteFill
      style={{
        opacity,
        justifyContent: "flex-start",
        alignItems: "center",
        paddingTop: 180,
      }}
    >
      <MediaAsset
        src={src}
        style={{
          width: pipSize,
          height: pipSize,
          objectFit: fgFit,
        }}
      />
    </AbsoluteFill>
  );
};

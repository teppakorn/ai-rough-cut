import React from "react";
import { AbsoluteFill, Sequence, staticFile } from "remotion";
import { z } from "zod";
import { ReframedVideo, ReframeProps, ShotProps } from "./ReframedVideo";

function resolveSrc(p: string): string {
  if (!p) return p;
  if (/^https?:\/\//.test(p)) return p;
  return staticFile(p);
}

export const audioMapSchema = z.object({
  render_start_frame: z.number(),
  render_end_frame: z.number(),
  src_start: z.number(),
  src_end: z.number(),
});

export type AudioMapSegment = z.infer<typeof audioMapSchema>;

type Props = {
  sourcePath: string;
  audioMap: AudioMapSegment[];
  reframe: ReframeProps | null;
  shots?: ShotProps[];
};

export const AudioStitched: React.FC<Props> = ({ sourcePath, audioMap, reframe, shots }) => {
  const fps = 30;
  const resolvedSrc = resolveSrc(sourcePath);

  return (
    <AbsoluteFill>
      {audioMap.map((seg, i) => {
        const durationFrames = seg.render_end_frame - seg.render_start_frame;
        const startFromFrame = Math.round(seg.src_start * fps);
        const endAtFrame = Math.round(seg.src_end * fps);
        return (
          <Sequence
            key={`av-${i}`}
            from={seg.render_start_frame}
            durationInFrames={durationFrames}
          >
            <ReframedVideo
              src={resolvedSrc}
              startFromFrame={startFromFrame}
              endAtFrame={endAtFrame}
              reframe={reframe}
              shots={shots}
              absoluteFrameOffset={seg.render_start_frame}
            />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};

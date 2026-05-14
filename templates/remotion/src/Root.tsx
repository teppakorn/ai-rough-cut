import React from "react";
import { Composition } from "remotion";
import { Highlight, propsSchema, defaultProps } from "./Highlight";

const FPS = __FPS__;
const WIDTH = __WIDTH__;
const HEIGHT = __HEIGHT__;

export const Root: React.FC = () => {
  return (
    <>
      <Composition
        id="Highlight"
        component={Highlight}
        durationInFrames={defaultProps.durationInFrames}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
        defaultProps={defaultProps}
        schema={propsSchema}
        calculateMetadata={({ props }) => ({
          durationInFrames: props.durationInFrames || 60,
          fps: props.fps || FPS,
          width: props.width || WIDTH,
          height: props.height || HEIGHT,
        })}
      />
    </>
  );
};

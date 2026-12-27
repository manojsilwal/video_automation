import React from "react";
import { Composition } from "remotion";
import { EpisodeTimeline } from "./EpisodeTimeline";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="EpisodeTimeline"
      component={EpisodeTimeline}
      durationInFrames={30 * 75}
      fps={30}
      width={1920}
      height={1080}
      defaultProps={{
        title: "Stock Teacher Lesson",
        accent: "#38bdf8",
        bg: "#070b14",
        pipDiameterPx: 264,
        captionSafePct: 14,
      }}
    />
  );
};

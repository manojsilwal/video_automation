import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { StageShell } from "./StageShell";
import { ThreeGrowthBars } from "./ThreeObjects";

export interface EpisodeTimelineProps {
  title: string;
  accent: string;
  bg: string;
  pipDiameterPx: number;
  captionSafePct: number;
}

export const EpisodeTimeline: React.FC<EpisodeTimelineProps> = ({
  title,
  accent,
  bg,
  pipDiameterPx,
  captionSafePct,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const showPip = frame >= fps * 12;

  return (
    <StageShell title={title} accent={accent} bg={bg}>
      <AbsoluteFill>
        <ThreeGrowthBars accent={accent} />
      </AbsoluteFill>
      {showPip && (
        <div
          style={{
            position: "absolute",
            right: 48,
            bottom: `${captionSafePct}%`,
            width: pipDiameterPx,
            height: pipDiameterPx,
            borderRadius: "50%",
            border: `4px solid ${accent}`,
            backgroundColor: "#0f172a",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 18,
            color: "#cbd5e1",
          }}
        >
          Avatar PiP
        </div>
      )}
    </StageShell>
  );
};

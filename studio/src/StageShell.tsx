import React from "react";
import { AbsoluteFill } from "remotion";

interface StageShellProps {
  title: string;
  accent: string;
  bg: string;
  children: React.ReactNode;
}

export const StageShell: React.FC<StageShellProps> = ({ title, accent, bg, children }) => {
  return (
    <AbsoluteFill style={{ backgroundColor: bg, color: "#f8fafc", fontFamily: "system-ui, sans-serif" }}>
      <div
        style={{
          position: "absolute",
          top: 40,
          left: 56,
          right: 56,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          borderBottom: "1px solid rgba(148,163,184,0.22)",
          paddingBottom: 14,
        }}
      >
        <span style={{ fontSize: 24, fontWeight: 500, letterSpacing: "-0.01em" }}>{title}</span>
        <span style={{ width: 10, height: 10, borderRadius: 9999, backgroundColor: accent }} />
      </div>
      {children}
    </AbsoluteFill>
  );
};

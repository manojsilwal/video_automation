import React from "react";
import { ThreeCanvas } from "@remotion/three";
import { interpolate, useCurrentFrame, useVideoConfig } from "remotion";

interface ThreeGrowthBarsProps {
  accent: string;
}

/**
 * Deterministic Three.js financial bar animation driven strictly by useCurrentFrame().
 * Avoid R3F useFrame(), @react-three/postprocessing, and troika-three-text under headless GL.
 */
export const ThreeGrowthBars: React.FC<ThreeGrowthBarsProps> = ({ accent }) => {
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const progress = interpolate(frame, [0, fps * 2], [0, 1], { extrapolateRight: "clamp" });
  const rotY = interpolate(frame, [0, fps * 10], [-0.25, 0.25], { extrapolateRight: "clamp" });
  const heights = [1.0, 1.4, 2.0, 2.9, 4.1];

  return (
    <ThreeCanvas width={width} height={height} camera={{ position: [0, 2.2, 8.5], fov: 42 }}>
      <ambientLight intensity={0.65} />
      <directionalLight position={[5, 8, 5]} intensity={1.8} />
      <group rotation={[0, rotY, 0]} position={[0, -1.6, 0]}>
        {heights.map((h, i) => {
          const cur = Math.max(0.05, h * progress);
          return (
            <mesh key={i} position={[(i - 2) * 1.15, cur / 2, 0]}>
              <boxGeometry args={[0.72, cur, 0.72]} />
              <meshStandardMaterial color={i === heights.length - 1 ? accent : "#334155"} roughness={0.35} />
            </mesh>
          );
        })}
      </group>
    </ThreeCanvas>
  );
};

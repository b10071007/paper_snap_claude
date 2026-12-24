import { Composition } from "remotion";
import manifest from "../public/video.json";
import { FPS, PaperShort, segmentFrames } from "./PaperShort";
import type { Manifest } from "./types";

const data = manifest as Manifest;

export const RemotionRoot: React.FC = () => (
  <Composition
    id="PaperShort"
    component={PaperShort}
    durationInFrames={data.segments.reduce((sum, s) => sum + segmentFrames(s), 0)}
    fps={FPS}
    width={1080}
    height={1920}
    defaultProps={{ manifest: data }}
  />
);

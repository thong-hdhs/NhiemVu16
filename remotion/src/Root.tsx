import React from "react";
import { Composition } from "remotion";
import { FootballNews } from "./FootballNews";

export const RemotionRoot: React.FC = () => (
    <Composition
        id="FootballNews"
        component={FootballNews}
        durationInFrames={1}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={{
            jobId: "preview",
            durationInFrames: 900,
            scenes: [],
        }}
        calculateMetadata={({ props }) => ({
            durationInFrames: props.durationInFrames,
        })}
    />
);

import React from "react";
import {
    AbsoluteFill,
    Audio,
    Sequence,
    interpolate,
    staticFile,
    useCurrentFrame,
    useVideoConfig,
} from "remotion";

type Caption = {
    text: string;
    start: number;
    end: number;
};

type NewsScene = {
    label: string;
    headline: string;
    narration: string;
    source: string;
    source_url: string;
    audio_file: string;
    duration_seconds: number;
    duration_frames: number;
    from_frame: number;
    captions: Caption[];
};

export type FootballNewsProps = {
    jobId: string;
    durationInFrames: number;
    scenes: NewsScene[];
};

const colors = {
    field: "#102b24",
    fieldLight: "#183b31",
    white: "#f5f5ed",
    muted: "#bbcabf",
    lime: "#c8f169",
    line: "rgba(224, 244, 223, 0.12)",
};

export const FootballNews: React.FC<FootballNewsProps> = ({ scenes }) => (
    <AbsoluteFill
        style={{
            backgroundColor: colors.field,
            color: colors.white,
            fontFamily: "Arial, sans-serif",
        }}
    >
        {scenes.map((scene, index) => (
            <Sequence
                key={`${scene.from_frame}-${scene.label}`}
                from={scene.from_frame}
                durationInFrames={scene.duration_frames}
            >
                <NewsSceneView
                    scene={scene}
                    index={index}
                    totalScenes={scenes.length}
                />
            </Sequence>
        ))}
    </AbsoluteFill>
);

const NewsSceneView: React.FC<{
    scene: NewsScene;
    index: number;
    totalScenes: number;
}> = ({ scene, index, totalScenes }) => {
    const frame = useCurrentFrame();
    const { fps } = useVideoConfig();
    const seconds = frame / fps;
    const isIntro = scene.label === "MỞ ĐẦU";
    const isOutro = scene.label === "HẸN GẶP LẠI";
    const caption = scene.captions.find(
        (item) => seconds >= item.start && seconds <= item.end,
    );
    const reveal = interpolate(frame, [0, 16], [34, 0], {
        extrapolateRight: "clamp",
    });
    const opacity = interpolate(frame, [0, 10], [0, 1], {
        extrapolateRight: "clamp",
    });
    const itemNumber = Math.max(1, Math.min(5, index));

    return (
        <AbsoluteFill
            style={{ backgroundColor: colors.field, overflow: "hidden" }}
        >
            <div
                style={{
                    position: "absolute",
                    inset: 0,
                    backgroundColor: colors.fieldLight,
                    clipPath: "polygon(58% 0, 100% 0, 100% 100%, 37% 100%)",
                }}
            />
            <div
                style={{
                    position: "absolute",
                    right: -150,
                    top: 104,
                    width: 850,
                    height: 850,
                    border: `2px solid ${colors.line}`,
                    borderRadius: "50%",
                }}
            />
            <div
                style={{
                    position: "absolute",
                    right: 56,
                    top: 310,
                    width: 440,
                    height: 440,
                    border: `2px solid ${colors.line}`,
                    borderRadius: "50%",
                }}
            />
            <div
                style={{
                    position: "absolute",
                    right: 0,
                    top: "50%",
                    width: 500,
                    borderTop: `2px solid ${colors.line}`,
                }}
            />
            <div
                style={{
                    position: "absolute",
                    left: 0,
                    top: 0,
                    width: 18,
                    height: "100%",
                    backgroundColor: colors.lime,
                }}
            />

            <div
                style={{
                    position: "absolute",
                    left: 84,
                    right: 84,
                    top: 58,
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                }}
            >
                <div
                    style={{ fontSize: 25, fontWeight: 800, letterSpacing: 2 }}
                >
                    SÂN CỎ <span style={{ color: colors.lime }}>/</span> BẢN TIN
                    BÓNG ĐÁ
                </div>
                <div style={{ fontSize: 20, color: colors.muted }}>
                    TIN THỂ THAO · VIỆT NAM
                </div>
            </div>
            <div
                style={{
                    position: "absolute",
                    left: 84,
                    right: 84,
                    top: 112,
                    borderTop: `1px solid ${colors.line}`,
                }}
            />

            <div
                style={{
                    position: "absolute",
                    left: 100,
                    top: 210,
                    width: 1050,
                    opacity,
                    transform: `translateY(${reveal}px)`,
                }}
            >
                <div
                    style={{
                        marginBottom: 28,
                        fontSize: 30,
                        fontWeight: 700,
                        color: colors.lime,
                    }}
                >
                    {isIntro
                        ? "ĐIỂM TIN HÔM NAY"
                        : isOutro
                          ? "SÂN CỎ · HẸN GẶP LẠI"
                          : `TIN ${String(itemNumber).padStart(2, "0")} / 05`}
                </div>
                <div
                    style={{
                        maxWidth: 1050,
                        fontSize: isIntro || isOutro ? 74 : 68,
                        lineHeight: 1.12,
                        fontWeight: 800,
                    }}
                >
                    {scene.headline}
                </div>
            </div>

            {scene.source && (
                <div
                    style={{
                        position: "absolute",
                        left: 100,
                        bottom: 190,
                        fontSize: 22,
                        color: colors.muted,
                    }}
                >
                    NGUỒN: {scene.source}
                </div>
            )}

            {caption && (
                <div
                    style={{
                        position: "absolute",
                        left: 220,
                        right: 220,
                        bottom: 55,
                        padding: "18px 28px",
                        textAlign: "center",
                        backgroundColor: "rgba(5, 17, 14, 0.88)",
                        borderBottom: `4px solid ${colors.lime}`,
                        fontSize: 32,
                        fontWeight: 700,
                        lineHeight: 1.3,
                    }}
                >
                    {caption.text}
                </div>
            )}

            <div
                style={{
                    position: "absolute",
                    right: 84,
                    bottom: 56,
                    fontSize: 19,
                    color: colors.muted,
                }}
            >
                {String(index + 1).padStart(2, "0")}{" "}
                <span style={{ color: colors.lime }}>/</span>{" "}
                {String(totalScenes).padStart(2, "0")}
            </div>
            <Audio src={staticFile(scene.audio_file)} />
        </AbsoluteFill>
    );
};

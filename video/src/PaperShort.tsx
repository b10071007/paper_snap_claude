import katex from "katex";
import "katex/dist/katex.min.css";
import { useLayoutEffect, useRef, useState } from "react";
import {
  AbsoluteFill,
  continueRender,
  delayRender,
  Html5Audio,
  interpolate,
  Series,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type { Manifest, Segment } from "./types";

export const FPS = 30;

export const segmentFrames = (s: Segment) => Math.round(s.seconds * FPS);

// Layout of a 1080×1920 frame. Platform UI covers the bottom ~20% and the right ~15%
// (buttons, caption), so content keeps clear of them.
const PAD_LEFT = 90;
const PAD_RIGHT = 160;
const SUBTITLE_TOP = 1230;

const COLORS = {
  bg: "#0a0f1f",
  text: "#f8fafc",
  muted: "#94a3b8",
  accent: "#38bdf8",
  number: "#fbbf24",
  card: "rgba(148, 163, 184, 0.12)",
};

const FONT = '"Microsoft JhengHei", "Noto Sans TC", "PingFang TC", sans-serif';

const SOURCE_LABEL: Record<Manifest["source"], string> = {
  classic: "經典論文 365",
  latest: "今日 AI 論文",
};

export const PaperShort: React.FC<{ manifest: Manifest }> = ({ manifest }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  return (
    <AbsoluteFill
      style={{ backgroundColor: COLORS.bg, fontFamily: FONT, color: COLORS.text, textWrap: "balance" }}
    >
      <Background frame={frame} />
      <Header manifest={manifest} />
      <Series>
        {manifest.segments.map((seg, i) => (
          <Series.Sequence key={i} durationInFrames={segmentFrames(seg)}>
            <SegmentView seg={seg} manifest={manifest} />
          </Series.Sequence>
        ))}
      </Series>
      {/* Progress bar */}
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          height: 10,
          width: `${(frame / durationInFrames) * 100}%`,
          background: COLORS.accent,
        }}
      />
    </AbsoluteFill>
  );
};

const Background: React.FC<{ frame: number }> = ({ frame }) => {
  // Two soft glows drifting slowly, so still scenes don't look frozen.
  const x = 30 + Math.sin(frame / 90) * 15;
  const y = 25 + Math.cos(frame / 120) * 10;
  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at ${x}% ${y}%, rgba(56,189,248,0.22), transparent 45%),
          radial-gradient(circle at ${100 - x}% ${100 - y}%, rgba(251,191,36,0.12), transparent 40%)`,
      }}
    />
  );
};

const Header: React.FC<{ manifest: Manifest }> = ({ manifest }) => (
  <div style={{ position: "absolute", top: 120, left: PAD_LEFT, right: PAD_RIGHT }}>
    <div style={{ display: "flex", gap: 20, alignItems: "center", fontSize: 34 }}>
      <span style={{ fontWeight: 900, letterSpacing: 4, color: COLORS.accent }}>PAPER SNAP</span>
      <span
        style={{
          padding: "4px 18px",
          borderRadius: 999,
          border: `2px solid ${COLORS.muted}`,
          color: COLORS.muted,
          fontSize: 28,
        }}
      >
        {SOURCE_LABEL[manifest.source]}
      </span>
    </div>
    <div
      style={{
        marginTop: 22,
        fontSize: 32,
        lineHeight: 1.35,
        color: COLORS.muted,
        display: "-webkit-box",
        WebkitLineClamp: 2,
        WebkitBoxOrient: "vertical",
        overflow: "hidden",
      }}
    >
      {manifest.title}
    </div>
  </div>
);

const SegmentView: React.FC<{ seg: Segment; manifest: Manifest }> = ({ seg, manifest }) => {
  const frame = useCurrentFrame();
  const fadeIn = interpolate(frame, [0, 8], [0, 1], { extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ opacity: fadeIn }}>
      <Html5Audio
        src={staticFile(seg.audio)}
        trimBefore={Math.floor((seg.audio_start ?? 0) * FPS)}
      />
      <div
        style={{
          position: "absolute",
          top: 380,
          left: PAD_LEFT,
          right: PAD_RIGHT,
          height: SUBTITLE_TOP - 380 - 40,
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
        }}
      >
        <Visual seg={seg} manifest={manifest} />
      </div>
      <Subtitle seg={seg} />
    </AbsoluteFill>
  );
};

/**
 * Keeps its content on one line and shrinks it, never enlarges it, to the width it is given:
 * for formulas and big numbers, which must not run off the frame or break mid-phrase.
 * Measured once the fonts have loaded, before the frame is captured.
 */
const CONTENT_WIDTH = 1080 - PAD_LEFT - PAD_RIGHT;

const FitWidth: React.FC<{
  children: React.ReactNode;
  width?: number;
  style?: React.CSSProperties;
}> = ({ children, width = CONTENT_WIDTH, style }) => {
  const outer = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(1);
  const [handle] = useState(() => delayRender("Fitting text to the frame"));
  useLayoutEffect(() => {
    let cancelled = false;
    document.fonts.ready.then(() => {
      if (cancelled) return;
      // The parent may not have laid out a width yet (clientWidth 0): trust the given width.
      const box = outer.current?.clientWidth ?? 0;
      const avail = box > 0 ? Math.min(width, box) : width;
      const need = inner.current?.scrollWidth ?? 0;
      setZoom(need > avail && need > 0 ? avail / need : 1);
      continueRender(handle);
    });
    return () => {
      cancelled = true;
    };
  }, [handle, width]);
  return (
    <div ref={outer} style={{ width, maxWidth: "100%", textAlign: "center", ...style }}>
      <div ref={inner} style={{ display: "inline-block", whiteSpace: "nowrap", zoom }}>
        {children}
      </div>
    </div>
  );
};

/** 0→1 spring that starts `delay` frames into the segment. */
const usePop = (delay = 0) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({ frame: frame - delay, fps, config: { damping: 14, mass: 0.7 } });
};

const Pop: React.FC<{ delay?: number; children: React.ReactNode; style?: React.CSSProperties }> = ({
  delay = 0,
  children,
  style,
}) => {
  const p = usePop(delay);
  return (
    <div
      style={{
        opacity: p,
        transform: `translateY(${(1 - p) * 40}px) scale(${0.92 + p * 0.08})`,
        ...style,
      }}
    >
      {children}
    </div>
  );
};

const Visual: React.FC<{ seg: Segment; manifest: Manifest }> = ({ seg, manifest }) => {
  const frames = segmentFrames(seg);
  const lines = seg.on_screen_text.split("\n").filter((l) => l.trim());

  if (seg.kind === "hook") {
    return (
      <Pop>
        <div style={{ fontSize: 118, fontWeight: 900, lineHeight: 1.2 }}>{seg.on_screen_text}</div>
      </Pop>
    );
  }

  if (seg.kind === "cta") {
    return (
      <>
        <Pop>
          <div style={{ fontSize: 92, fontWeight: 900, lineHeight: 1.25 }}>{seg.on_screen_text}</div>
        </Pop>
        <Pop delay={10}>
          <div style={{ marginTop: 50, fontSize: 38, color: COLORS.accent }}>
            arXiv:{manifest.arxiv_id}
          </div>
          <div style={{ marginTop: 24, fontSize: 34, color: COLORS.muted, lineHeight: 1.5 }}>
            {manifest.hashtags.map((t) => `#${t}`).join("  ")}
          </div>
        </Pop>
      </>
    );
  }

  switch (seg.visual) {
    case "key_number": {
      const [before, after] = seg.on_screen_text.split(/\s*→\s*/);
      return (
        <div style={{ textAlign: "center" }}>
          {after === undefined ? (
            <Pop>
              <FitWidth>
                <div style={{ fontSize: 170, fontWeight: 900, color: COLORS.number }}>{before}</div>
              </FitWidth>
            </Pop>
          ) : (
            <>
              <Pop>
                <FitWidth>
                  <div style={{ fontSize: 120, fontWeight: 900, color: COLORS.muted }}>
                    <s>{before}</s>
                  </div>
                </FitWidth>
              </Pop>
              <Pop delay={Math.round(frames * 0.35)}>
                <div style={{ fontSize: 90, color: COLORS.muted }}>↓</div>
                <FitWidth>
                  <div style={{ fontSize: 190, fontWeight: 900, color: COLORS.number }}>{after}</div>
                </FitWidth>
              </Pop>
            </>
          )}
        </div>
      );
    }

    case "formula":
      return (
        <>
          <Pop>
            <div style={{ fontSize: 64, fontWeight: 700, lineHeight: 1.3 }}>{seg.on_screen_text}</div>
          </Pop>
          <Pop delay={12}>
            <div
              style={{
                marginTop: 60,
                padding: "50px 30px",
                borderRadius: 32,
                background: COLORS.card,
                fontSize: 120,
                color: COLORS.number,
              }}
            >
              <FitWidth width={CONTENT_WIDTH - 60}>
                <div
                  dangerouslySetInnerHTML={{
                    __html: katex.renderToString(seg.formula ?? "", {
                      displayMode: true,
                      throwOnError: false,
                    }),
                  }}
                />
              </FitWidth>
            </div>
          </Pop>
        </>
      );

    case "diagram": {
      const steps = seg.diagram_steps ?? [];
      // Steps appear one by one over the first 60% of the segment.
      const gap = Math.round((frames * 0.6) / Math.max(steps.length, 1));
      return (
        <>
          <Pop>
            <div style={{ fontSize: 64, fontWeight: 900, marginBottom: 40 }}>{seg.on_screen_text}</div>
          </Pop>
          {steps.map((step, i) => (
            <Pop key={i} delay={8 + i * gap}>
              {i > 0 && (
                <div style={{ fontSize: 44, color: COLORS.accent, paddingLeft: 40, lineHeight: 1.2 }}>
                  ↓
                </div>
              )}
              <div
                style={{
                  padding: "26px 36px",
                  borderRadius: 24,
                  background: COLORS.card,
                  borderLeft: `10px solid ${COLORS.accent}`,
                  fontSize: 54,
                  fontWeight: 700,
                }}
              >
                {step}
              </div>
            </Pop>
          ))}
        </>
      );
    }

    case "bullets": {
      const gap = Math.round((frames * 0.5) / Math.max(lines.length, 1));
      return (
        <>
          {lines.map((line, i) => (
            <Pop key={i} delay={i * gap} style={{ display: "flex", alignItems: "center", margin: "26px 0" }}>
              <div
                style={{
                  width: 26,
                  height: 26,
                  borderRadius: 999,
                  background: COLORS.accent,
                  marginRight: 32,
                  flexShrink: 0,
                }}
              />
              <div style={{ fontSize: 72, fontWeight: 800, lineHeight: 1.25 }}>{line}</div>
            </Pop>
          ))}
        </>
      );
    }

    case "illustration":
      return (
        <>
          <Illustration svg={seg.illustration_svg ?? ""} frames={frames} />
          <Pop delay={6}>
            <div style={{ marginTop: 30, fontSize: 64, fontWeight: 900, lineHeight: 1.3 }}>
              {seg.on_screen_text}
            </div>
          </Pop>
        </>
      );

    case "figure":
      // No figure images yet: show what the figure would be.
      return (
        <>
          <Pop>
            <div style={{ fontSize: 72, fontWeight: 900, lineHeight: 1.3 }}>{seg.on_screen_text}</div>
          </Pop>
          <Pop delay={10}>
            <div
              style={{
                marginTop: 50,
                padding: 50,
                borderRadius: 28,
                border: `4px dashed ${COLORS.muted}`,
                fontSize: 42,
                color: COLORS.muted,
                lineHeight: 1.45,
              }}
            >
              論文原圖：{seg.figure_hint}
            </div>
          </Pop>
        </>
      );

    case "title":
    case "text":
    default:
      return (
        <Pop>
          <div style={{ fontSize: 92, fontWeight: 900, lineHeight: 1.3 }}>
            {lines.map((l, i) => (
              <div key={i}>{l}</div>
            ))}
          </div>
        </Pop>
      );
  }
};

/** A drawing of the script: its data-step groups fade in one by one over 60% of the scene. */
const Illustration: React.FC<{ svg: string; frames: number }> = ({ svg, frames }) => {
  const frame = useCurrentFrame();
  const steps = Math.max(0, ...[...svg.matchAll(/data-step="(\d+)"/g)].map((m) => Number(m[1])));
  const gap = (frames * 0.6) / Math.max(steps, 1);
  // Frame-driven opacity per step (CSS animations would not render deterministically).
  const rules = Array.from({ length: steps }, (_, k) => {
    const start = 4 + k * gap;
    const o = interpolate(frame, [start, start + 10], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    return `.illustration [data-step="${k + 1}"]{opacity:${o.toFixed(3)}}`;
  }).join("");
  const p = usePop(0);
  return (
    <div
      className="illustration"
      style={{ height: 560, opacity: p, transform: `scale(${0.95 + p * 0.05})` }}
    >
      <style>{`.illustration svg{width:100%;height:100%;overflow:visible}${rules}`}</style>
      <div style={{ width: "100%", height: "100%" }} dangerouslySetInnerHTML={{ __html: svg }} />
    </div>
  );
};

// Subtitles are cut and timed by the backend (video_assets.time_subtitles), from the
// voice's word timings.
const Subtitle: React.FC<{ seg: Segment }> = ({ seg }) => {
  const t = useCurrentFrame() / FPS;
  const subs = seg.subtitles;
  // After the narration ends, keep its last line up.
  const current = (subs.find((s) => t >= s.start && t < s.end) ?? subs[subs.length - 1])?.text;
  if (!current) return null;
  return (
    <div
      style={{
        position: "absolute",
        top: SUBTITLE_TOP,
        left: PAD_LEFT,
        right: PAD_RIGHT,
        display: "flex",
        justifyContent: "center",
      }}
    >
      <div
        style={{
          padding: "18px 34px",
          borderRadius: 20,
          background: "rgba(0, 0, 0, 0.55)",
          fontSize: 54,
          fontWeight: 700,
          lineHeight: 1.35,
          textAlign: "center",
        }}
      >
        {current}
      </div>
    </div>
  );
};

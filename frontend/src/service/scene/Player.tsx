import { type CSSProperties, useEffect, useRef, useState } from "react";
import { Pause, Play, ShieldAlert } from "lucide-react";
import type { Decision, Segment } from "../../api/contract";
import { methodLabel, rangeText, rangeTime, timecode } from "../../lib/format";
import { cx } from "../../ui";
import { isCovered } from "../media/geometry";
import { SCENE_DURATION } from "./model";
import { type SceneMode, SceneView } from "./SceneView";

interface PlayerProps {
  t: number;
  onTime: (t: number) => void;
  decisions: Decision[];
  mode: SceneMode;
  highlight?: string | null;
  caption?: string;
  released?: ReadonlySet<string>;
}

export function ScenePlayer({ t, onTime, decisions, mode, highlight, caption, released }: PlayerProps) {
  const [playing, setPlaying] = useState(false);
  const tRef = useRef(t);
  tRef.current = t;

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const next = tRef.current + (now - last) / 1000;
      last = now;
      if (next >= SCENE_DURATION) {
        onTime(SCENE_DURATION);
        setPlaying(false);
        return;
      }
      onTime(next);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, onTime]);

  const toggle = () => {
    if (!playing && tRef.current >= SCENE_DURATION - 0.05) onTime(0);
    setPlaying((p) => !p);
  };

  return (
    <div className="player">
      <div className="player-frame">
        <SceneView t={t} decisions={decisions} mode={mode} highlight={highlight} released={released} />
        <span className="player-badge">{caption ?? "예시 장면 · 모의 분석"}</span>
      </div>
      <div className="player-controls">
        <button type="button" className="btn btn-secondary btn-icon" onClick={toggle} aria-label={playing ? "일시정지" : "재생"}>
          {playing ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
        </button>
        <span className="player-time mono num">
          {timecode(t)} <span className="muted">/ {timecode(SCENE_DURATION)}</span>
        </span>
        <input
          className="player-scrub"
          type="range"
          min={0}
          max={SCENE_DURATION}
          step={0.1}
          value={t}
          onChange={(e) => onTime(Number(e.target.value))}
          aria-label="재생 위치"
        />
      </div>
    </div>
  );
}

interface TimelineProps {
  t: number;
  segments: Segment[];
  decisions: Decision[];
  selected?: string | null;
  onSeek: (t: number) => void;
  onSelect?: (id: string) => void;
  /** length of the timeline in seconds: the real video's, or the illustrated scene's by default */
  duration?: number;
  /** decisions whose legally required mask the review took off */
  released?: ReadonlySet<string>;
}

export function DecisionTimeline({ t, segments, decisions, selected, onSeek, onSelect, duration = SCENE_DURATION, released }: TimelineProps) {
  const pct = (v: number) => `${Math.min(100, (v / duration) * 100)}%`;
  return (
    <div className="dtl" aria-label="결정 타임라인">
      <div className="dtl-row dtl-scenes">
        <span className="dtl-label">장면</span>
        <div className="dtl-track">
          {segments.map((seg) => (
            <button
              type="button"
              key={seg.id}
              className="dtl-scene"
              style={{ left: pct(seg.start), width: pct(seg.end - seg.start) }}
              onClick={() => onSeek(seg.start)}
              title={`${rangeText([seg.start, seg.end])} ${seg.label}`}
            >
              <span>{seg.label}</span>
            </button>
          ))}
        </div>
      </div>
      {decisions.map((d) => {
        const off = released?.has(d.id) ?? false;
        return (
        <div key={d.id} className={cx("dtl-row", selected === d.id && "is-selected", off && "is-released")}>
          <button type="button" className="dtl-label" onClick={() => onSelect?.(d.id)} title={off ? `${d.targetLabel} · 법적으로 필요한 모자이크 해제` : d.targetLabel}>
            {off ? <ShieldAlert size={13} aria-label="법적으로 필요한 모자이크 해제" className="dtl-released-icon" /> : null}
            <span className="mono">{d.id}</span> {d.targetLabel}
          </button>
          <div className="dtl-track">
            {d.ranges.map(([s, e]) => (
              <button
                type="button"
                key={`${s}-${e}`}
                className={cx("dtl-seg", isCovered(d) ? "seg-mosaic" : off ? "seg-released" : "seg-keep")}
                style={{ left: pct(s), width: pct(Math.max(duration / 180, e - s)) }}
                onClick={() => {
                  onSeek(s);
                  onSelect?.(d.id);
                }}
                aria-label={`${d.id} ${methodLabel(d.method)}${off ? " · 법적으로 필요한 모자이크 해제" : ""} ${rangeTime(s)}부터 ${rangeTime(e)}까지`}
              />
            ))}
          </div>
        </div>
        );
      })}
      <div className="dtl-cursor" style={{ "--pos": Math.min(1, t / duration) } as CSSProperties} aria-hidden="true" />
    </div>
  );
}

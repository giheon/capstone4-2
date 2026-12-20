import { type ReactNode, type RefObject, useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import type { Decision } from "../../api/contract";
import { timecode } from "../../lib/format";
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
  /** filled with what a screen may ask of the player (its keys play and pause) */
  controls?: RefObject<{ toggle: () => void } | null>;
  /** a target on the picture was pressed: the decision it belongs to */
  onPick?: (id: string) => void;
  /** laid over the picture, in the picture's own box */
  children?: ReactNode;
}

export function ScenePlayer({ t, onTime, decisions, mode, highlight, caption, released, controls, onPick, children }: PlayerProps) {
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
  useEffect(() => {
    if (!controls) return;
    controls.current = { toggle };
    return () => {
      controls.current = null;
    };
  });

  return (
    <div className="player">
      <div className="player-frame">
        <SceneView t={t} decisions={decisions} mode={mode} highlight={highlight} released={released} onPick={onPick} />
        {children}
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

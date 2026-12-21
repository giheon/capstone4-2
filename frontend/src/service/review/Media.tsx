// The left column of the plan review: the picture, and under it the target timeline. It owns the clock, so a
// playing video redraws the picture, the playhead and the scene's name, and nothing in the right column.
import { memo, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CaseDetail, Decision } from "../../api/contract";
import { useGeometry } from "../../api/hooks";
import { inRanges } from "../../lib/format";
import { cx } from "../../ui";
import { CasePlayer, type PlayerControls, caseDuration } from "../media";
import { boxesAt, frameAt, isCovered } from "../media/geometry";
import { SCENE_H, SCENE_W, sceneAt, targetShape } from "../scene/model";
import { useScreenKeys } from "./keys";
import { Clock, Lanes } from "./Lanes";
import { GroundTag, hasGroundMark } from "./marks";
import { type Filter, type Row, ownerOf } from "./model";

/** how far a tag stands from its mosaic, in px (the same step the stylesheet moves it by) */
const TAG_GAP = 8;

/** the picture's width in px, kept as the window changes */
function useWidth(): [(el: HTMLElement | null) => void, number] {
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!el) return;
    setWidth(el.clientWidth);
    const seen = new ResizeObserver(() => setWidth(el.clientWidth));
    seen.observe(el);
    return () => seen.disconnect();
  }, [el]);
  return [setEl, width];
}

/**
 * A mosaic's ground tag, beside it on the side that has room. Its place is given in fractions of the picture, and
 * the room in px: the same tag takes a fifth of a small picture and a tenth of a large one, so the side is chosen
 * from the tag's own width (read once it is set; its words do not change while it is shown), not from a fixed share.
 */
function PictureTag({ row, left, right, middle, room, selected }: { row: Row; left: number; right: number; middle: number; room: number; selected: boolean }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [own, setOwn] = useState(0);
  useLayoutEffect(() => {
    if (ref.current) setOwn(ref.current.offsetWidth);
  }, [row]);
  const fits = right * room + TAG_GAP + own <= room;
  // no room on the right: it goes to the left when the left has more of it
  const flip = !fits && left > 1 - right;
  const top = `${middle * 100}%`;
  return (
    <span ref={ref} className={cx("onvideo-tag", flip && "is-flipped", selected && "is-selected")} style={flip ? { right: `${(1 - left) * 100}%`, top } : { left: `${right * 100}%`, top }}>
      <GroundTag row={row} />
    </span>
  );
}

/**
 * On the real video, each mosaic carries the provision it rests on. Its place is the one the server gave for the
 * frame shown, the same the mosaic itself is drawn at: nothing about the picture is worked out here.
 */
function OnVideo({ c, rows, decisions, selected }: { c: CaseDetail; rows: Row[]; decisions: Decision[]; selected: string | null }) {
  const t = useContext(Clock);
  const [picture, room] = useWidth();
  // the request the player itself makes (one answer, shared)
  const geo = useGeometry(c, decisions).data;
  if (!geo) return null;
  const frame = frameAt(geo, t);
  return (
    <div className="onvideo" aria-hidden="true" ref={picture}>
      {rows.flatMap((row) => {
        const d = row.d;
        if (!isCovered(d) || !hasGroundMark(row)) return [];
        const boxes = boxesAt(geo.decisions[d.id], frame);
        if (!boxes.length) return [];
        // a target's boxes of one frame (a face and a body, say) carry one tag, beside the whole of them
        const left = Math.min(...boxes.map((b) => b[0]));
        const right = Math.max(...boxes.map((b) => b[0] + b[2]));
        const middle = (Math.min(...boxes.map((b) => b[1])) + Math.max(...boxes.map((b) => b[1] + b[3]))) / 2;
        return [<PictureTag key={d.id} row={row} left={left} right={right} middle={middle} room={room} selected={selected === d.id} />];
      })}
    </div>
  );
}

/** on the illustrated scene, each mosaic carries the provision it rests on (its place comes from the scene's own model) */
function OnScene({ rows, selected }: { rows: Row[]; selected: string | null }) {
  const t = useContext(Clock);
  const [picture, room] = useWidth();
  const scene = sceneAt(t);
  return (
    <div className="onvideo" aria-hidden="true" ref={picture}>
      {rows.flatMap((row) => {
        const d = row.d;
        if (!isCovered(d) || !inRanges(t, d.ranges) || !hasGroundMark(row)) return [];
        const shape = targetShape(d.targetId, scene, d.shape === "outline");
        if (!shape) return [];
        const right = shape.kind === "ellipse" ? shape.cx + shape.rx : shape.x + shape.w;
        const left = shape.kind === "ellipse" ? shape.cx - shape.rx : shape.x;
        const middle = shape.kind === "ellipse" ? shape.cy : shape.y + shape.h / 2;
        return [<PictureTag key={d.id} row={row} left={left / SCENE_W} right={right / SCENE_W} middle={middle / SCENE_H} room={room} selected={selected === d.id} />];
      })}
    </div>
  );
}

interface Props {
  c: CaseDetail;
  /** every row (the picture draws every decision, whatever the list is filtered to) */
  rows: Row[];
  /** the rows the list shows */
  shown: Row[];
  counts: Record<Filter, number>;
  filter: Filter;
  onFilter: (f: Filter) => void;
  selected: string | null;
  onSelect: (id: string) => void;
  /** what the picture draws: the decisions, and the stretches a shortened mosaic no longer covers (model.cutMarks) */
  decisions: Decision[];
  released: ReadonlySet<string>;
  /** a moment to show, asked for from outside the column (장면 보기): `n` makes the same moment a new request */
  seek: { at: number; n: number };
  onStep: (by: 1 | -1, focusShown: boolean) => void;
}

export const Media = memo(function Media({ c, rows, shown, counts, filter, onFilter, selected, onSelect, decisions, released, seek, onStep }: Props) {
  const duration = caseDuration(c);
  const [t, setT] = useState(seek.at);
  const asked = useRef(seek);
  useEffect(() => {
    if (asked.current === seek) return;
    asked.current = seek;
    setT(seek.at);
  }, [seek]);

  const controls = useRef<PlayerControls | null>(null);
  useScreenKeys({
    toggle: () => controls.current?.toggle(),
    seekBy: (seconds) => setT((now) => Math.min(duration, Math.max(0, now + seconds))),
    step: onStep,
  });

  return (
    <section className="review-media" aria-label="영상과 대상">
      <Clock.Provider value={t}>
        <div className="review-player">
          <CasePlayer c={c} t={t} onTime={setT} decisions={decisions} mode="review" highlight={selected} released={released} controls={controls} onPick={(id) => onSelect(ownerOf(id))}>
            {c.media ? <OnVideo c={c} rows={rows} decisions={decisions} selected={selected} /> : <OnScene rows={rows} selected={selected} />}
          </CasePlayer>
        </div>
        <Lanes rows={shown} counts={counts} filter={filter} onFilter={onFilter} selected={selected} duration={duration} segments={c.segments} real={!!c.media} onSelect={onSelect} onSeek={setT} />
      </Clock.Provider>
    </section>
  );
});

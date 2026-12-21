// The target timeline that is also the target list (design 46 §5.1): one row per decision, with its treatment,
// what it rests on, whether it was edited or needs a look, and when it is on screen. Positions on the track are
// worked out exactly as DecisionTimeline does.
import { type CSSProperties, type RefObject, memo, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronDown, Keyboard, ShieldAlert } from "lucide-react";
import type { Decision, Segment } from "../api/contract";
import { METHOD_LABEL, rangeText, rangeTime } from "../lib/format";
import { NecessityTag } from "../service/guide";
import { isCovered } from "../service/media/geometry";
import { SceneView } from "../service/scene/SceneView";
import { SCENE_DURATION, SCENE_H, SCENE_W, sceneAt, targetShape } from "../service/scene/model";
import type { Weakening } from "../service/stages/Review";
import { cx } from "../ui";
import { SCENE_OF } from "./data";
import type { Ground } from "./ground";
import type { LookId } from "./looks";

export interface Row {
  d: Decision;
  original: Decision;
  weak: Weakening | null;
  /** a legally required mask the review took off */
  released: boolean;
  /** the review guide lists something to check about it */
  check: boolean;
  /** listed under the target it belongs to (a name tag under its person) */
  child: boolean;
  grounds: Ground[];
  /** the audit finding a mosaic was added for, when the analysis recommended none (it cites no legal ground of its own) */
  audit?: string;
}

export type Filter = "all" | "mosaic" | "keep" | "edited" | "check";
export const FILTERS: [Filter, string][] = [["all", "전체"], ["mosaic", "모자이크"], ["keep", "유지"], ["edited", "수정됨"], ["check", "확인 필요"]];
export const passes = (row: Row, filter: Filter): boolean =>
  filter === "all" || (filter === "mosaic" && isCovered(row.d)) || (filter === "keep" && !isCovered(row.d)) || (filter === "edited" && !!row.d.edited) || (filter === "check" && row.check);

/** one treatment as a mark and a word. A legally required mosaic the review took off carries the warning mark instead. */
export function TreatMark({ method, released = false }: { method: Decision["method"]; released?: boolean }) {
  return (
    <span className={cx("dz-treat", `is-${method}`, released && "is-released")}>
      {released ? <ShieldAlert size={13} className="dz-treat-alert" aria-label="법적으로 필요한 모자이크 해제" /> : <span className="dz-treat-mark" aria-hidden="true" />}
      {METHOD_LABEL[method]}
    </span>
  );
}

/** the treatment in a row, in the column every row keeps it in */
export function Treatment({ row }: { row: Row }) {
  return (
    <span className="dz-treat-pair">
      {row.original.method !== row.d.method ? <span className="sr-only">사용자 수정 </span> : null}
      <TreatMark method={row.d.method} released={row.released} />
    </span>
  );
}

/** what the analysis recommended, once the user changed it: struck through at the end of the name, so the marks keep their columns */
function TreatmentWas({ row }: { row: Row }) {
  if (row.original.method === row.d.method) return null;
  return (
    <span className="dz-lane-was">
      <span className="sr-only">분석 권고 </span>
      <s className="dz-treat-was">{METHOD_LABEL[row.original.method]}</s>
    </span>
  );
}

/** the necessity in one word for a row: the full wording stays for a screen reader and on hover */
function ShortNecessity({ row }: { row: Row }) {
  const necessity = row.original.method === "keep" ? null : row.original.necessity;
  if (!necessity) return <span />;
  return necessity === "required" ? (
    <span className="tag nec-required" title="법적으로 필요">
      <span className="sr-only">법적으로 </span>필요
    </span>
  ) : (
    <span className="tag nec-recommended">권고</span>
  );
}

/** look 나: what the treatment rests on, where the treatment is shown. `full` writes the law's name and how many more grounds there are. */
export function GroundTag({ row, full = false }: { row: Row; full?: boolean }) {
  const first = row.grounds[0];
  const necessity = row.original.method === "keep" ? null : row.original.necessity;
  if (!first && row.audit) return <AuditTag finding={row.audit} />;
  if (!first) return full ? <NecessityTag necessity={necessity} /> : <ShortNecessity row={row} />;
  const word = necessity === "required" ? "필요" : necessity === "recommended" ? "권고" : "근거";
  const rest = row.grounds.length - 1;
  return (
    <span className={cx("dz-gtag", necessity ? `is-${necessity}` : "is-keep")} title={`${necessity === "required" ? "법적으로 필요" : necessity === "recommended" ? "권고" : "유지 근거"} · ${row.grounds.map((g) => g.ref.label).join(" · ")}`}>
      <span className="dz-gtag-word">{full && necessity === "required" ? "법적으로 필요" : word}</span>
      <span className="dz-gtag-code">
        {full && first.source ? `${first.source} ` : ""}
        {first.short}
        {full && rest > 0 ? <span className="dz-gtag-more"> 외 {rest}</span> : null}
      </span>
    </span>
  );
}

/** look 나: a mosaic the audit added rests on the audit's finding, not on a provision. It is not drawn as a ground. */
export function AuditTag({ finding }: { finding: string }) {
  return (
    <span className="dz-gtag is-audit" title={`감사 권고 ${finding}로 추가한 처리 · 분석이 인용한 법적 근거 없음`}>
      <span className="dz-gtag-word">감사</span>
      <span className="dz-gtag-code">{finding}</span>
    </span>
  );
}

/** the keys of this screen behind one quiet button: key caps written out over the list read as an editing tool */
function Shortcuts() {
  const panel = useRef<HTMLDivElement>(null);
  // the panel opens in the top layer, so no scrolling area clips it; it is placed under the button that opens it
  const place = (button: HTMLElement) => {
    const r = button.getBoundingClientRect();
    panel.current?.style.setProperty("--dz-pop-top", `${Math.round(r.bottom + 6)}px`);
    panel.current?.style.setProperty("--dz-pop-right", `${Math.round(document.documentElement.clientWidth - r.right)}px`);
  };
  return (
    <>
      <button type="button" className="dz-keys-btn" popoverTarget="dz-keys" onClick={(e) => place(e.currentTarget)}>
        <Keyboard size={14} aria-hidden="true" />
        단축키
      </button>
      <div id="dz-keys" ref={panel} popover="auto" className="dz-keys-pop">
        <dl>
          <dt>
            <kbd>Space</kbd>
          </dt>
          <dd>재생 · 일시정지</dd>
          <dt>
            <kbd>←</kbd>
            <kbd>→</kbd>
          </dt>
          <dd>1초 이동 (Shift와 함께 0.1초)</dd>
          <dt>
            <kbd>↑</kbd>
            <kbd>↓</kbd>
          </dt>
          <dd>대상 이동</dd>
        </dl>
      </div>
    </>
  );
}

/** how many stills a track holds and how wide each is for its height: both follow the track's width (look 다) */
interface StripGrid {
  cells: number;
  aspect: number;
}
const STRIP_DEFAULT: StripGrid = { cells: 12, aspect: 4 / 3 };
/** moments at which each part of the illustrated scene can be seen, for a cell whose own moment shows nothing */
const VISIBLE_AT: Record<string, number[]> = { "person-3": [14, 22, 30, 54], "text-1": [14, 22, 30], "person-3-tattoo": [54, 56], "plate-1": [43, 45, 47] };

/** stills about 4:3 at the row's height, as many as the track is wide; the leftover width is shared so none is stretched */
function useStripGrid(on: boolean) {
  const ref = useRef<HTMLDivElement>(null);
  const [grid, setGrid] = useState(STRIP_DEFAULT);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!on || !el) return;
    const measure = () => {
      const track = el.querySelector<HTMLElement>(".dz-lane-scenes .dz-lane-track");
      if (!track || !track.clientWidth) return;
      const height = (parseFloat(getComputedStyle(el).getPropertyValue("--dz-row-h")) || 40) - 4;
      const cells = Math.max(4, Math.min(24, Math.round(track.clientWidth / ((height * 4) / 3 + 1))));
      const aspect = (track.clientWidth - (cells - 1)) / cells / height;
      setGrid((now) => (now.cells === cells && Math.abs(now.aspect - aspect) < 0.01 ? now : { cells, aspect }));
    };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [on]);
  return [ref, grid] as const;
}

/** look 다: one still of the target at `time`, cut around it, with its treatment applied (a mosaic, or left as it is) */
function StripCell({ d, time, aspect, released }: { d: Decision; time: number; aspect: number; released: boolean }) {
  const sceneId = SCENE_OF[d.targetId] ?? d.targetId;
  const moments = [time, ...(VISIBLE_AT[sceneId] ?? [])];
  const at = moments.find((m) => targetShape(sceneId, sceneAt(m), d.shape === "outline")) ?? time;
  const shape = targetShape(sceneId, sceneAt(at), d.shape === "outline");
  if (!shape) return <span className="dz-cell is-blank" />;
  const box = shape.kind === "ellipse" ? { x: shape.cx - shape.rx, y: shape.cy - shape.ry, w: shape.rx * 2, h: shape.ry * 2 } : shape;
  const ch = Math.min(SCENE_H, SCENE_W / aspect, Math.max(box.h, box.w / aspect) * 2);
  const cw = ch * aspect;
  const x0 = Math.min(SCENE_W - cw, Math.max(0, box.x + box.w / 2 - cw / 2));
  const y0 = Math.min(SCENE_H - ch, Math.max(0, box.y + box.h / 2 - ch / 2));
  const inner: CSSProperties = { width: `${(SCENE_W / cw) * 100}%`, height: `${(SCENE_H / ch) * 100}%`, left: `${(-x0 / cw) * 100}%`, top: `${(-y0 / ch) * 100}%` };
  return (
    <span className={cx("dz-cell", released && "is-released")}>
      <span className="dz-cell-inner" style={inner}>
        <SceneView compact t={at} mode={isCovered(d) ? "output" : "original"} decisions={[{ ...d, targetId: sceneId, ranges: [[0, SCENE_DURATION]] }]} />
      </span>
    </span>
  );
}

/** the moment each cell of a strip shows, or null for an empty cell. A cell holds a still when the target is on screen
    for at least half of it, so a gap between two ranges stays empty; a range too short for that still gets one still. */
export function stripMoments(ranges: Decision["ranges"], duration: number, cells: number): (number | null)[] {
  const step = duration / cells;
  const moments: (number | null)[] = Array.from({ length: cells }, (_, i) => {
    const [from, to] = [i * step, (i + 1) * step];
    let covered = 0;
    let longest: [number, number] | null = null;
    for (const [s, e] of ranges) {
      const [a, b] = [Math.max(from, s), Math.min(to, e)];
      if (b <= a) continue;
      covered += b - a;
      if (!longest || b - a > longest[1] - longest[0]) longest = [a, b];
    }
    return longest && covered >= step / 2 ? (longest[0] + longest[1]) / 2 : null;
  });
  for (const [s, e] of ranges) {
    if (e <= s || moments.some((m, i) => m !== null && i * step < e && (i + 1) * step > s)) continue;
    moments[Math.min(cells - 1, Math.floor((s + e) / 2 / step))] = (s + e) / 2;
  }
  return moments;
}

const Strip = memo(function Strip({ d, duration, cells, aspect, released }: { d: Decision; duration: number; cells: number; aspect: number; released: boolean }) {
  return (
    <span className="dz-strip" style={{ gridTemplateColumns: `repeat(${cells}, minmax(0, 1fr))` }} aria-hidden="true">
      {stripMoments(d.ranges, duration, cells).map((time, i) => (time === null ? <span key={i} className="dz-cell is-blank" /> : <StripCell key={i} d={d} time={time} aspect={aspect} released={released} />))}
    </span>
  );
});

/** how many rows lie below the part of the list that shows (the list scrolls in its own area when there are many) */
function useRowsBelow(body: RefObject<HTMLDivElement | null>, rows: unknown) {
  const [below, setBelow] = useState(0);
  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const measure = () => {
      const bottom = el.getBoundingClientRect().bottom;
      let n = 0;
      for (const lane of el.querySelectorAll(".dz-lane-list > .dz-lane")) {
        const r = lane.getBoundingClientRect();
        if (r.top + r.height / 2 > bottom) n += 1;
      }
      setBelow(n);
    };
    measure();
    el.addEventListener("scroll", measure, { passive: true });
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => {
      el.removeEventListener("scroll", measure);
      watch.disconnect();
    };
  }, [body, rows]);
  return below;
}

interface LaneProps {
  row: Row;
  look: LookId;
  selected: boolean;
  duration: number;
  cells: number;
  aspect: number;
  onSelect: (id: string) => void;
  onSeek: (t: number) => void;
}

const Lane = memo(function Lane({ row, look, selected, duration, cells, aspect, onSelect, onSeek }: LaneProps) {
  const { d } = row;
  const pct = (v: number) => `${Math.min(100, (v / duration) * 100)}%`;
  const state = isCovered(d) ? "is-mosaic" : row.released ? "is-released" : "is-keep";
  return (
    <li className={cx("dz-lane", selected && "is-selected", d.edited && "is-edited", row.released && "is-released", row.child && "is-child")} data-decision={d.id}>
      <button type="button" className="dz-lane-head" onClick={() => onSelect(d.id)} aria-pressed={selected}>
        <span className="dz-lane-id mono">{d.id}</span>
        <span className="dz-lane-name">
          <span className="dz-lane-label">{d.targetLabel}</span>
          <TreatmentWas row={row} />
        </span>
        <span className="dz-lane-marks">
          <Treatment row={row} />
          {look === "b" ? <GroundTag row={row} /> : <ShortNecessity row={row} />}
          {row.check ? (
            <span className="dz-mark is-check">
              확인<span className="sr-only"> 필요</span>
            </span>
          ) : (
            <span />
          )}
        </span>
      </button>
      <div className="dz-lane-track">
        {look === "c" ? <Strip d={d} duration={duration} cells={cells} aspect={aspect} released={row.released} /> : null}
        {d.ranges.map(([s, e]) => (
          <button
            type="button"
            key={`${s}-${e}`}
            className={cx("dz-seg", state)}
            style={{ left: pct(s), width: pct(Math.max(duration / 180, e - s)) }}
            onClick={() => {
              onSeek(s);
              onSelect(d.id);
            }}
            title={rangeText([s, e])}
            aria-label={`${d.id} ${METHOD_LABEL[d.method]}${row.released ? " · 법적으로 필요한 모자이크 해제" : ""} ${rangeTime(s)}부터 ${rangeTime(e)}까지`}
          />
        ))}
      </div>
    </li>
  );
});

interface LanesProps {
  rows: Row[];
  /** how many rows each filter keeps, of all rows */
  counts: Record<Filter, number>;
  filter: Filter;
  onFilter: (f: Filter) => void;
  look: LookId;
  selected: string | null;
  duration: number;
  segments: Segment[];
  onSelect: (id: string) => void;
  onSeek: (t: number) => void;
  /** where the playhead is, 0–1: drawn over the tracks */
  cursor: React.ReactNode;
  /** the scene under the playhead, written out in full (the ruler has room for its number only) */
  scene: React.ReactNode;
}

export function Lanes({ rows, counts, filter, onFilter, look, selected, duration, segments, onSelect, onSeek, cursor, scene }: LanesProps) {
  const pct = (v: number) => `${Math.min(100, (v / duration) * 100)}%`;
  const [body, strip] = useStripGrid(look === "c");
  const below = useRowsBelow(body, rows);
  // a target chosen with the keys or from the panel may be a row scrolled out of the list
  useEffect(() => {
    body.current?.querySelector(".dz-lane.is-selected")?.scrollIntoView({ block: "nearest" });
  }, [body, selected]);
  return (
    <section className="dz-lanes" aria-label="대상 타임라인">
      <div className="dz-lanes-head">
        <div className="dz-filters" role="group" aria-label="대상 거르기">
          {FILTERS.map(([id, label]) => (
            <button key={id} type="button" className={cx("dz-filter", filter === id && "is-on")} aria-pressed={filter === id} onClick={() => onFilter(id)}>
              {label} <span className="num">{counts[id]}</span>
            </button>
          ))}
        </div>
        <Shortcuts />
      </div>
      <div className="dz-lanes-body" ref={body}>
        <div className="dz-lanes-rows">
          <div className="dz-lane dz-lane-scenes">
            <span className="dz-lane-head">{scene}</span>
            <div className="dz-lane-track">
              {segments.map((seg, i) => (
                <button
                  type="button"
                  key={seg.id}
                  className="dz-scene"
                  style={{ left: pct(seg.start), width: pct(seg.end - seg.start) }}
                  onClick={() => onSeek(seg.start)}
                  title={`${rangeText([seg.start, seg.end])} ${seg.label}`}
                  aria-label={`장면 ${i + 1} ${seg.label} ${rangeTime(seg.start)}부터`}
                >
                  {i + 1}
                </button>
              ))}
            </div>
          </div>
          {rows.length ? (
            <ul className="dz-lane-list">
              {rows.map((row) => (
                <Lane key={row.d.id} row={row} look={look} selected={selected === row.d.id} duration={duration} cells={strip.cells} aspect={strip.aspect} onSelect={onSelect} onSeek={onSeek} />
              ))}
            </ul>
          ) : (
            <p className="dz-lanes-empty">이 조건에 맞는 대상이 없습니다.</p>
          )}
          {cursor}
        </div>
        {below > 0 ? (
          <div className="dz-lanes-more">
            <button type="button" onClick={() => body.current?.scrollBy({ top: body.current.clientHeight - 48 })}>
              아래 {below}건
              <ChevronDown size={13} aria-hidden="true" />
            </button>
          </div>
        ) : null}
      </div>
    </section>
  );
}

// The target timeline that is also the target list (design 46 §5.1): one row per decision, with its treatment,
// what it rests on, whether it was edited or needs a look, and when it is on screen. The rows do not move with the
// clock: only the playhead and the name of the scene under it read the time, from the column's own clock.
import { type CSSProperties, type RefObject, createContext, memo, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronDown, Info, ShieldAlert } from "lucide-react";
import type { Segment } from "../../api/contract";
import { methodLabel, rangeText, rangeTime } from "../../lib/format";
import { cx } from "../../ui";
import { isCovered } from "../media/geometry";
import { GroundTag, Treatment, TreatmentWas } from "./marks";
import { FILTERS, type Filter, type Row, maskOf } from "./model";

/** the time the picture shows, for the few things in the left column that follow it */
export const Clock = createContext(0);

/** the playhead over the tracks */
function Cursor({ duration }: { duration: number }) {
  const t = useContext(Clock);
  return <div className="lanes-cursor" style={{ "--pos": Math.min(1, t / duration) } as CSSProperties} aria-hidden="true" />;
}

/** the scene under the playhead, in words: the ruler beside it only has room for scene numbers */
function SceneNow({ segments }: { segments: Segment[] }) {
  const t = useContext(Clock);
  const at = segments.findIndex((seg) => t >= seg.start && t < seg.end);
  const i = at < 0 ? segments.length - 1 : at;
  const seg = segments[i];
  if (!seg) return <>장면</>;
  return (
    <>
      <span className="lane-scene-no num">
        장면 {i + 1}/{segments.length}
      </span>
      <span className="lane-scene-label">{seg.label}</span>
    </>
  );
}

/** how to read the screen, behind one quiet button: what the marks mean and which keys it has */
function Help({ real }: { real: boolean }) {
  const panel = useRef<HTMLDivElement>(null);
  // the panel opens in the top layer, so no scrolling area clips it; it is placed under the button that opens it
  const place = (button: HTMLElement) => {
    const r = button.getBoundingClientRect();
    panel.current?.style.setProperty("--help-top", `${Math.round(r.bottom + 6)}px`);
    panel.current?.style.setProperty("--help-right", `${Math.round(document.documentElement.clientWidth - r.right)}px`);
  };
  return (
    <>
      <button type="button" className="lanes-help" popoverTarget="review-help" onClick={(e) => place(e.currentTarget)}>
        <Info size={14} aria-hidden="true" />
        읽는 법 · 단축키
      </button>
      <div id="review-help" ref={panel} popover="auto" className="help-pop">
        <h3 className="help-title">영상 표시</h3>
        <p className="help-text">
          {real
            ? "지금 계획대로 모자이크를 입힌 미리보기입니다. 고른 결정은 테두리로 표시합니다(점선 모자이크 · 실선 유지)."
            : "미리보기의 점선은 모자이크할 영역, 실선은 그대로 두는 대상입니다."}{" "}
          모자이크는 대상 종류마다 알아볼 수 없는 고정 크기로 적용하며 강도는 조절하지 않습니다. 모자이크 옆의 꼬리표는 그 처리의 필요성과 근거 조문입니다. 영상 속 대상을 누르면 그 대상이 선택됩니다.
        </p>
        <h3 className="help-title">문장 끝 표시</h3>
        <p className="help-text">
          문장 끝의 표시를 누르면 그 문장이 기댄 자료가 보입니다. <span className="mono">A</span> 쟁점별 분석 · <span className="mono">D</span> 처리 판단 · <span className="mono">E</span> 법적 근거 ·{" "}
          <span className="mono">L</span> 판단의 한계 · <span className="mono">Q</span> 사용자 답변
        </p>
        <h3 className="help-title">단축키</h3>
        <dl className="help-keys">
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
        <p className="help-text">Tab으로 옮겨 간 조작부에서는 Space와 방향키가 그 조작부에 쓰입니다.</p>
      </div>
    </>
  );
}

/** how many rows lie below the part of the list that shows (the list scrolls in its own area when there are many) */
function useRowsBelow(body: RefObject<HTMLDivElement | null>, rows: unknown) {
  const [below, setBelow] = useState(0);
  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const measure = () => {
      const bottom = el.getBoundingClientRect().bottom;
      let n = 0;
      for (const lane of el.querySelectorAll(".lane-list > .lane")) {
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

/**
 * The ground and the check columns of the rows are as wide as the widest mark in the list: a mark is never broken
 * or pushed into the track to fit a column. A mark has its own width whatever the column's (the stylesheet sees to
 * that), so the columns are read from the marks, before the list is painted.
 */
function useMarkColumns(body: RefObject<HTMLDivElement | null>, rows: Row[]) {
  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const fit = () => {
      let [ground, check] = [0, 0];
      for (const marks of el.querySelectorAll(".lane-list .lane-marks")) {
        ground = Math.max(ground, Math.ceil(marks.children[1]?.getBoundingClientRect().width ?? 0));
        check = Math.max(check, Math.ceil(marks.children[2]?.getBoundingClientRect().width ?? 0));
      }
      el.style.setProperty("--lane-nec-w", `${ground}px`);
      el.style.setProperty("--lane-check-w", `${check}px`);
    };
    fit();
    // the words are measured again once they are set in the screen's own typeface
    document.fonts.addEventListener("loadingdone", fit);
    return () => document.fonts.removeEventListener("loadingdone", fit);
  }, [body, rows]);
}

interface LaneProps {
  row: Row;
  selected: boolean;
  duration: number;
  onSelect: (id: string) => void;
  onSeek: (t: number) => void;
}

const Lane = memo(function Lane({ row, selected, duration, onSelect, onSeek }: LaneProps) {
  const { d, original } = row;
  const pct = (v: number) => `${Math.min(100, (v / duration) * 100)}%`;
  const state = isCovered(d) ? "is-mosaic" : row.released ? "is-released" : "is-keep";
  // a mask made shorter: the stretch it no longer covers stays on the track, drawn as the target kept there (in red
  // when the mask was not a mere recommendation), so the row shows all the time its target is on screen
  const cutState = row.narrowed ? "is-released" : "is-keep";
  const stretches = [...d.ranges.map((range) => ({ range, cut: false })), ...(row.weak?.cut ?? []).map((range) => ({ range, cut: true }))].sort((a, b) => a.range[0] - b.range[0]);
  return (
    <li className={cx("lane", selected && "is-selected", d.edited && "is-edited", row.released && "is-released", row.narrowed && "is-narrowed", row.child && "is-child")} data-decision={d.id}>
      <button type="button" className="lane-head" onClick={() => onSelect(d.id)} aria-pressed={selected}>
        <span className="lane-id mono">{d.id}</span>
        <span className="lane-name">
          <span className="lane-label">{d.targetLabel}</span>
          <TreatmentWas row={row} />
          {row.narrowed ? (
            <span className="lane-flag is-cut">
              <ShieldAlert size={12} aria-hidden="true" />
              <span className="sr-only">{maskOf(row.weak?.necessity)} </span>구간 축소
            </span>
          ) : d.edited && original.method === d.method ? (
            <span className="lane-flag is-edited">변경</span>
          ) : null}
        </span>
        <span className="lane-marks">
          <Treatment row={row} />
          <GroundTag row={row} />
          {row.check ? (
            <span className="lane-flag is-check">
              확인 필요
            </span>
          ) : (
            <span />
          )}
        </span>
      </button>
      <div className="lane-track">
        {stretches.map(({ range: [s, e], cut }) => (
          <button
            type="button"
            key={`${cut ? "cut" : "on"}-${s}-${e}`}
            className={cx("lane-seg", cut ? cutState : state)}
            style={{ left: pct(s), width: pct(Math.max(duration / 180, e - s)) }}
            onClick={() => {
              // a stretch the mosaic no longer covers is looked at a little inside it: on its first frame the picture
              // may still show the mosaic's last one (the two ranges are set to frames separately)
              onSeek(cut ? s + Math.min(0.6, (e - s) / 2) : s);
              onSelect(d.id);
            }}
            title={rangeText([s, e])}
            aria-label={
              cut
                ? `${d.id} ${maskOf(row.weak?.necessity)} 해제 구간 ${rangeTime(s)}부터 ${rangeTime(e)}까지`
                : `${d.id} ${methodLabel(d.method)}${row.released ? " · 법적으로 필요한 모자이크 해제" : ""} ${rangeTime(s)}부터 ${rangeTime(e)}까지`
            }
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
  selected: string | null;
  duration: number;
  segments: Segment[];
  /** the picture is a real video (the help says how its marks are drawn) */
  real: boolean;
  onSelect: (id: string) => void;
  onSeek: (t: number) => void;
}

export const Lanes = memo(function Lanes({ rows, counts, filter, onFilter, selected, duration, segments, real, onSelect, onSeek }: LanesProps) {
  const pct = (v: number) => `${Math.min(100, (v / duration) * 100)}%`;
  const body = useRef<HTMLDivElement>(null);
  const below = useRowsBelow(body, rows);
  useMarkColumns(body, rows);
  // a target chosen with the keys, on the picture or from the panel may be a row scrolled out of the list
  useEffect(() => {
    const el = body.current;
    const row = el?.querySelector<HTMLElement>(".lane.is-selected");
    if (!el || !row) return;
    const [area, r] = [el.getBoundingClientRect(), row.getBoundingClientRect()];
    // moved inside the list's own area only: the page itself never scrolls for a selection
    if (r.top < area.top) el.scrollTop -= area.top - r.top;
    else if (r.bottom > area.bottom) el.scrollTop += r.bottom - area.bottom;
  }, [selected]);
  return (
    <section className="lanes" aria-label="대상 타임라인">
      <div className="lanes-head">
        <div className="lanes-filters" role="group" aria-label="대상 거르기">
          {FILTERS.map(([id, label]) => (
            <button key={id} type="button" className={cx("lanes-filter", filter === id && "is-on")} aria-pressed={filter === id} onClick={() => onFilter(id)}>
              {label} <span className="num">{counts[id]}</span>
            </button>
          ))}
        </div>
        <Help real={real} />
      </div>
      <div className="lanes-body" ref={body}>
        <div className="lanes-rows">
          <div className="lane lane-scenes">
            <span className="lane-head">
              <SceneNow segments={segments} />
            </span>
            <div className="lane-track">
              {segments.map((seg, i) => (
                <button
                  type="button"
                  key={seg.id}
                  className="lane-scene"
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
            <ul className="lane-list">
              {rows.map((row) => (
                <Lane key={row.d.id} row={row} selected={selected === row.d.id} duration={duration} onSelect={onSelect} onSeek={onSeek} />
              ))}
            </ul>
          ) : (
            <p className="lanes-empty">이 조건에 맞는 대상이 없습니다.</p>
          )}
          <Cursor duration={duration} />
        </div>
        {below > 0 ? (
          <div className="lanes-more">
            <button type="button" onClick={() => body.current?.scrollBy({ top: body.current.clientHeight - 48 })}>
              아래 {below}건
              <ChevronDown size={13} aria-hidden="true" />
            </button>
          </div>
        ) : null}
      </div>
    </section>
  );
});

// The plan review in the layout of design 46 §5.1, built once for every look: video and target timeline on the
// left (they stay in view), the selected target's judgment on the right (it reads down the page), the decision bar
// below. Edits stay in this screen: a mock-up sends nothing.
import { type CSSProperties, memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { RotateCcw, ShieldAlert } from "lucide-react";
import type { CaseDetail, Decision } from "../api/contract";
import { inRanges } from "../lib/format";
import { GuideText } from "../service/guide";
import { CasePlayer, caseDuration } from "../service/media";
import { isCovered } from "../service/media/geometry";
import { SCENE_H, SCENE_W, sceneAt, targetShape } from "../service/scene/model";
import { type Patch, RISK_ORDER, groupMask, kindCounts, weakening } from "../service/stages/Review";
import { FactsList } from "../service/parts";
import { cx } from "../ui";
import { REVIEW, manyTargets } from "./data";
import { Detail } from "./Detail";
import { cardOf, groundsOf } from "./ground";
import { FILTERS, type Filter, GroundTag, Lanes, type Row, passes } from "./Lanes";
import type { Look, LookId } from "./looks";
import { Frame, type Variant } from "./Shell";

type Tab = "decisions" | "facts" | "questions";

/** the playhead over the tracks: the only thing in the timeline that moves with the clock */
function Cursor({ t, duration }: { t: number; duration: number }) {
  return <div className="dz-cursor" style={{ "--pos": Math.min(1, t / duration) } as CSSProperties} aria-hidden="true" />;
}

/** the scene under the playhead, in words: the ruler beside it only has room for scene numbers */
function SceneNow({ t, segments }: { t: number; segments: CaseDetail["segments"] }) {
  const at = segments.findIndex((seg) => t >= seg.start && t < seg.end);
  const i = at < 0 ? segments.length - 1 : at;
  const seg = segments[i];
  if (!seg) return <>장면</>;
  return (
    <>
      <span className="dz-scene-no num">
        장면 {i + 1}/{segments.length}
      </span>
      <span className="dz-scene-label">{seg.label}</span>
    </>
  );
}

/** look 나: on the picture, each mosaic carries the provision it rests on (illustrated scene only) */
export function GroundOverlay({ t, rows, selected }: { t: number; rows: Row[]; selected: string | null }) {
  const scene = sceneAt(t);
  return (
    <div className="dz-onvideo" aria-hidden="true">
      {rows.flatMap((row) => {
        const d = row.d;
        if (!isCovered(d) || !inRanges(t, d.ranges) || (!row.grounds.length && !row.audit)) return [];
        const shape = targetShape(d.targetId, scene, d.shape === "outline");
        if (!shape) return [];
        const right = shape.kind === "ellipse" ? shape.cx + shape.rx : shape.x + shape.w;
        const left = shape.kind === "ellipse" ? shape.cx - shape.rx : shape.x;
        const middle = shape.kind === "ellipse" ? shape.cy : shape.y + shape.h / 2;
        const flip = right / SCENE_W > 0.8;
        const style: CSSProperties = flip ? { right: `${(1 - left / SCENE_W) * 100}%`, top: `${(middle / SCENE_H) * 100}%` } : { left: `${(right / SCENE_W) * 100}%`, top: `${(middle / SCENE_H) * 100}%` };
        return [
          <span key={d.id} className={cx("dz-onvideo-tag", flip && "is-flipped", selected === d.id && "is-selected")} style={style}>
            <GroundTag row={row} />
          </span>,
        ];
      })}
    </div>
  );
}

interface MediaProps {
  c: CaseDetail;
  look: LookId;
  rows: Row[];
  shown: Row[];
  counts: Record<Filter, number>;
  filter: Filter;
  onFilter: (f: Filter) => void;
  selected: string | null;
  onSelect: (id: string) => void;
  /** decisions drawn on the picture (the synthetic ones have no place in the illustrated scene) */
  drawn: Decision[];
  released: ReadonlySet<string>;
  seek: { at: number; n: number };
}

/** the left column owns the clock, so a playing video redraws the picture and the playhead and nothing else */
const Media = memo(function Media({ c, look, rows, shown, counts, filter, onFilter, selected, onSelect, drawn, released, seek }: MediaProps) {
  const duration = caseDuration(c);
  const [t, setT] = useState(seek.at);
  useEffect(() => setT(seek.at), [seek]);

  // On this screen the space bar belongs to the picture, as in any video tool: it plays and pauses. Two places keep
  // the keyboard's own meaning. Where a space is typed or chooses (a field, a list, a radio), it does that. And a
  // control the user reached with the keyboard (Tab) is pressed by space, as controls are everywhere: only a control
  // that was clicked keeps the focus without keeping the space bar, so "click a row, press space" plays.
  useEffect(() => {
    let byKeyboard = false;
    const onPointer = () => {
      byKeyboard = false;
    };
    const typing = (e: KeyboardEvent) => e.metaKey || e.ctrlKey || e.altKey || !!(e.target as HTMLElement).closest("input, select, textarea, [contenteditable]");
    const keepsSpace = (e: KeyboardEvent) => byKeyboard && !!(e.target as HTMLElement).closest("button, a[href], summary, [role='button'], [role='tab']");
    const onDown = (e: KeyboardEvent) => {
      if (e.key === "Tab") byKeyboard = true;
      if (typing(e)) return;
      if (e.key === " ") {
        if (keepsSpace(e)) return;
        e.preventDefault();
        if (!e.repeat) document.querySelector<HTMLButtonElement>(".dz-player .player-controls button")?.click();
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const step = (e.shiftKey ? 0.1 : 1) * (e.key === "ArrowLeft" ? -1 : 1);
        setT((now) => Math.min(duration, Math.max(0, now + step)));
      }
    };
    // a button is pressed when the space bar comes up: for a clicked button that press is taken too
    const onUp = (e: KeyboardEvent) => {
      if (e.key === " " && !typing(e) && !keepsSpace(e)) e.preventDefault();
    };
    window.addEventListener("pointerdown", onPointer, true);
    window.addEventListener("keydown", onDown);
    window.addEventListener("keyup", onUp);
    return () => {
      window.removeEventListener("pointerdown", onPointer, true);
      window.removeEventListener("keydown", onDown);
      window.removeEventListener("keyup", onUp);
    };
  }, [duration]);

  return (
    <section className="dz-media dz-sheet" aria-label="영상과 대상">
      <div className="dz-player">
        <CasePlayer c={c} t={t} onTime={setT} decisions={drawn} mode="review" highlight={selected} released={released} />
        {look === "b" && !c.media ? <GroundOverlay t={t} rows={rows} selected={selected} /> : null}
      </div>
      <Lanes
        rows={shown}
        counts={counts}
        filter={filter}
        onFilter={onFilter}
        look={look}
        selected={selected}
        duration={duration}
        segments={c.segments}
        onSelect={onSelect}
        onSeek={setT}
        cursor={<Cursor t={t} duration={duration} />}
        scene={<SceneNow t={t} segments={c.segments} />}
      />
    </section>
  );
});

export function ReviewScreen({ look }: { look: Look }) {
  const [params] = useSearchParams();
  const variant = (["released", "many"].includes(params.get("state") ?? "") ? params.get("state") : "default") as Variant;
  const c = useMemo(() => (variant === "many" ? manyTargets(REVIEW) : REVIEW), [variant]);
  const plan = c.plan;
  const guide = plan?.guide?.cards.length ? plan.guide : null;
  const duration = caseDuration(c);

  // the "released" state opens as the baseline capture does: the name tag's legally required mosaic taken off
  const [edits, setEdits] = useState<Record<string, Patch>>(() => {
    const initial: Record<string, Patch> = variant === "released" ? { "D-2": { method: "keep" } } : {};
    return initial;
  });
  const [selected, setSelected] = useState<string>(variant === "released" ? "D-2" : "D-1");
  const [filter, setFilter] = useState<Filter>("all");
  const [tab, setTab] = useState<Tab>("decisions");
  const [seek, setSeek] = useState({ at: 12, n: 0 });
  const [notice, setNotice] = useState<string | null>(null);

  const rows = useMemo<Row[]>(() => {
    if (!plan) return [];
    // the review guide's order (masks before keeps, then by risk), then every target next to the one it is on
    const ordered = plan.decisions
      .map((original) => ({ original, order: [original.method === "keep" ? 1 : 0, RISK_ORDER[original.risk] ?? 2] as const }))
      .sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.original.id.localeCompare(b.original.id, undefined, { numeric: true }))
      .map(({ original }) => original);
    const rootOf = (d: Decision) => c.targets.find((target) => target.id === d.targetId)?.attachedTo ?? d.targetId;
    const roots = [...new Set(ordered.map(rootOf))];
    const first = new Set(guide?.first.map((line) => line.card));
    return roots.flatMap((root) =>
      ordered
        .filter((d) => rootOf(d) === root)
        .map((original, i) => {
          const d: Decision = edits[original.id] ? { ...original, ...edits[original.id], edited: true } : original;
          const weak = weakening(original, d);
          const card = cardOf(guide, d);
          return { d, original, weak, released: weak?.level === "strong" && weak.kind === "released", check: !!card && first.has(card.id), child: i > 0, grounds: groundsOf(card, guide) };
        }),
    );
  }, [plan, guide, c.targets, edits]);

  const counts = useMemo(() => Object.fromEntries(FILTERS.map(([id]) => [id, rows.filter((row) => passes(row, id)).length])) as Record<Filter, number>, [rows]);
  const shown = useMemo(() => rows.filter((row) => passes(row, filter)), [rows, filter]);
  const released = useMemo(() => new Set(rows.filter((row) => row.released).map((row) => row.d.id)), [rows]);
  const drawn = useMemo(() => rows.map((row) => row.d).filter((d) => REVIEW.plan?.decisions.some((x) => x.id === d.id)), [rows]);

  const patch = useCallback(
    (id: string, value: Patch) => {
      const original = plan?.decisions.find((d) => d.id === id);
      setEdits((current) => {
        const merged = { ...current[id], ...value };
        const same =
          original &&
          (merged.method ?? original.method) === original.method &&
          (merged.shape ?? original.shape) === original.shape &&
          JSON.stringify(merged.ranges ?? original.ranges) === JSON.stringify(original.ranges);
        const next = { ...current };
        if (same) delete next[id];
        else next[id] = merged;
        return next;
      });
    },
    [plan],
  );
  const reset = useCallback((id: string) => setEdits(({ [id]: _dropped, ...rest }) => rest), []);
  const select = useCallback((id: string) => {
    setSelected(id);
    setTab("decisions");
  }, []);
  const seekTo = useCallback(
    (d: Decision) => {
      const range = d.ranges[0];
      if (range) setSeek((now) => ({ at: Math.min(duration, range[0] + 0.6), n: now.n + 1 }));
    },
    [duration],
  );
  const step = useCallback(
    (by: 1 | -1) => {
      const list = shown.length ? shown : rows;
      const at = list.findIndex((row) => row.d.id === selected);
      const next = list[Math.min(list.length - 1, Math.max(0, (at < 0 ? 0 : at) + by))];
      if (next) setSelected(next.d.id);
    },
    [shown, rows, selected],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || el.closest("input, select, textarea, summary, [role=tablist]")) return;
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
      e.preventDefault();
      step(e.key === "ArrowUp" ? -1 : 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [step]);

  // another target's judgment opens at its head: when the page was scrolled into the last one, or the head would
  // open far down (the case summary unfolded), bring it under the work bar
  const panel = useRef<HTMLElement>(null);
  const lastSelected = useRef(selected);
  useEffect(() => {
    if (lastSelected.current === selected) return;
    lastSelected.current = selected;
    const detail = panel.current?.querySelector(".dz-detail");
    if (!detail) return;
    const top = detail.getBoundingClientRect().top;
    if (top < 96 || top > window.innerHeight * 0.6) detail.scrollIntoView({ block: "start" });
  }, [selected]);

  if (!plan) return null;
  const row = rows.find((r) => r.d.id === selected) ?? rows[0];
  const card = row ? cardOf(guide, row.d) : undefined;
  const weakened = rows.filter((r) => r.weak);
  const strong = weakened.filter((r) => r.weak?.level === "strong");
  const light = weakened.filter((r) => r.weak?.level === "light");
  const editedCount = Object.keys(edits).length;
  const masks = rows.filter((r) => isCovered(r.d));
  const required = masks.filter((r) => r.original.necessity === "required").length;
  const recommended = masks.filter((r) => r.original.necessity === "recommended").length;
  const list = shown.length ? shown : rows;

  const weakList = (group: Row[]) => (
    <ul className="dz-warn-list">
      {group.map(({ d, weak }) => (
        <li key={d.id}>
          <span className="mono">{d.id}</span>
          <span className="dz-warn-target">{d.targetLabel}</span>
          <span className="num dz-warn-change">{weak?.kind === "released" ? "모자이크 → 유지" : `구간 ${weak?.lost.toFixed(1)}초 축소`}</span>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => select(d.id)}>
            보기
          </button>
          <button type="button" className="btn btn-sm dz-warn-undo" onClick={() => reset(d.id)}>
            <RotateCcw size={13} aria-hidden="true" />
            되돌리기
          </button>
        </li>
      ))}
    </ul>
  );

  return (
    <Frame look={look} screen="review" variant={variant} c={c}>
      <main className="dz-main dz-review" style={{ "--dz-rows": rows.length } as CSSProperties}>
        <Media c={c} look={look.id} rows={rows} shown={shown} counts={counts} filter={filter} onFilter={setFilter} selected={row?.d.id ?? null} onSelect={select} drawn={drawn} released={released} seek={seek} />

        <section className="dz-panel" aria-label="검토" ref={panel}>
          <div className="tabs" role="tablist" aria-label="검토 항목">
            {(
              [
                ["decisions", "결정", rows.length],
                ["facts", "사실", c.facts.length],
                ["questions", "미답 질문", c.questions.filter((q) => q.status === "deferred").length],
              ] as const
            ).map(([id, label, count]) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id} className={cx("tab", tab === id && "is-active")} onClick={() => setTab(id)}>
                {label} <span className="tab-count num">{count}</span>
              </button>
            ))}
          </div>

          {tab === "decisions" ? (
            <div role="tabpanel" aria-label="결정" className="dz-tabpanel">
              {strong.length ? (
                <section className="dz-warn is-strong" aria-label="모자이크 해제 · 축소 요약">
                  <header className="dz-warn-head">
                    <ShieldAlert size={18} aria-hidden="true" />
                    <h2>
                      {groupMask(strong.map((r) => r.weak!))} {kindCounts(strong.map((r) => r.weak!))}
                    </h2>
                  </header>
                  <p className="dz-warn-note">
                    {strong.every((r) => r.weak?.necessity === "required") ? "분석이 법적으로 필요하다고 판단한 처리입니다." : "분석이 모자이크하기로 정한 처리입니다."} 이대로 감사를 요청하면 감사 단계에서 요건 충족을 다시
                    확인합니다.
                  </p>
                  {weakList(strong)}
                </section>
              ) : null}
              {light.length ? (
                <section className="dz-warn is-light" aria-label="권고 모자이크 해제 · 축소 요약">
                  <header className="dz-warn-head">
                    <h2>
                      {groupMask(light.map((r) => r.weak!))} {kindCounts(light.map((r) => r.weak!))}
                    </h2>
                  </header>
                  <p className="dz-warn-note">법적으로 필요한 처리로 판단하지 않은 권고입니다.</p>
                  {weakList(light)}
                </section>
              ) : null}

              {guide ? (
                <details className="dz-case-sum">
                  <summary>
                    <h2 className="dz-case-sum-title">사안 판단</h2>
                    <span className="dz-case-sum-line num">
                      모자이크 {masks.length}
                      {masks.length ? ` (법적 필요 ${required} · 권고 ${recommended})` : ""} · 유지 {rows.length - masks.length}
                      {rows.some((r) => r.released) ? <span className="dz-case-sum-warn"> (법적 필요 해제 {rows.filter((r) => r.released).length})</span> : null}
                    </span>
                  </summary>
                  <div className="dz-case-sum-body">
                    <GuideText lines={guide.summary.lines} refs={guide.refs} />
                    {guide.first.length ? (
                      <>
                        <h3 className="dz-sec-title">우선 확인 사항</h3>
                        <ul className="dz-first">
                          {guide.first.map((line, i) => {
                            const target = guide.cards.find((g) => g.id === line.card)?.decisionIds[0];
                            return (
                              <li key={i}>
                                <GuideText lines={[line]} refs={guide.refs} />
                                {target ? (
                                  <button type="button" className="link-button" onClick={() => select(target)}>
                                    <span className="mono">{target}</span> 보기
                                  </button>
                                ) : null}
                              </li>
                            );
                          })}
                        </ul>
                      </>
                    ) : null}
                  </div>
                </details>
              ) : null}

              {row ? (
                <Detail
                  key={row.d.id}
                  row={row}
                  card={card}
                  guide={guide}
                  look={look.id}
                  duration={duration}
                  siblings={card ? rows.filter((r) => r.d.id !== row.d.id && card.decisionIds.includes(r.d.id)) : []}
                  position={{ index: list.findIndex((r) => r.d.id === row.d.id), total: list.length }}
                  onPatch={(value) => patch(row.d.id, value)}
                  onReset={() => reset(row.d.id)}
                  onSeek={() => seekTo(row.d)}
                  onSelect={select}
                  onStep={step}
                />
              ) : null}
              {/* below the judgment, so the judgment starts where it does with five targets */}
              {variant === "many" ? <p className="dz-synthetic">합성 자료입니다. 대상 20건에서 배치가 버티는지 보려고 예시 5건의 판단 글을 되풀이했습니다.</p> : null}
            </div>
          ) : null}
          {tab === "facts" ? (
            <div role="tabpanel" aria-label="사실" className="dz-tabpanel">
              <FactsList facts={c.facts} title="질문에 답하신 내용" />
            </div>
          ) : null}
          {tab === "questions" ? (
            <div role="tabpanel" aria-label="미답 질문" className="dz-tabpanel">
              <p className="muted">남은 질문이 없습니다.</p>
            </div>
          ) : null}
        </section>

        <div className="dz-decide" role="region" aria-label="결정">
          <span className="dz-decide-sum">{editedCount ? <strong>수정 {editedCount}건</strong> : "수정 없음"} · 미답 질문 0건</span>
          {strong.length ? (
            <button type="button" className="dz-decide-warn" onClick={() => select(strong[0].d.id)}>
              <ShieldAlert size={16} aria-hidden="true" />
              <span>
                {groupMask(strong.map((r) => r.weak!))} {kindCounts(strong.map((r) => r.weak!))}
              </span>
            </button>
          ) : null}
          {notice ? (
            <span className="dz-decide-note" role="status">
              {notice}
            </span>
          ) : null}
          <span className="dz-decide-end">
            {editedCount ? (
              <button type="button" className="btn dz-btn-bar" onClick={() => setEdits({})}>
                <RotateCcw size={14} aria-hidden="true" />
                모두 되돌리기
              </button>
            ) : null}
            <button type="button" className="btn btn-primary btn-lg dz-btn-go" onClick={() => setNotice("시안 화면이라 감사 요청은 보내지 않습니다.")}>
              감사 요청
            </button>
          </span>
        </div>
      </main>
    </Frame>
  );
}

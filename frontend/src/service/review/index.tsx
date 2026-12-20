// The plan review (design 46 §5.1): the picture and the target timeline on the left, the judgment of the one
// selected target on the right, the decision bar below. One list, one selection: the picture, a row, a segment of
// its track and the links in the panel all choose the same target. The user's edits live here until 감사 요청
// sends them; the clock lives in the left column (Media), so this component does not render while the picture plays.
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Info, RotateCcw, ShieldAlert } from "lucide-react";
import type { CaseDetail, ReviewGuide } from "../../api/contract";
import { useGeometry, useSubmitReview } from "../../api/hooks";
import { ErrorState, Spinner, TabList, cx } from "../../ui";
import { GuideText } from "../guide";
import { caseDuration } from "../media";
import { isCovered } from "../media/geometry";
import { DeferredQuestions, FactsEditor } from "./Facts";
import { Judgment } from "./Judgment";
import { Media } from "./Media";
import { FILTERS, type Filter, type Patch, type Row, buildRows, cutId, cutMarks, groupMask, kindCounts, momentOf, openingTime, passes, scopeWord } from "./model";

type Tab = "decisions" | "facts" | "questions";

/** every mask the review takes off or shortens, in one place above the judgments: what the audit request carries */
function WeakenedSummary({ rows, onOpen, onReset }: { rows: Row[]; onOpen: (id: string) => void; onReset: (id: string) => void }) {
  if (!rows.length) return null;
  const strong = rows.filter((r) => r.weak?.level === "strong");
  const light = rows.filter((r) => r.weak?.level === "light");
  const weaks = (group: Row[]) => group.flatMap((r) => (r.weak ? [r.weak] : []));
  const list = (group: Row[]) => (
    <ul className="weakened-list">
      {group.map(({ d, weak }) => (
        <li key={d.id}>
          <span className="mono weakened-id">{d.id}</span>
          <span className="weakened-target">
            {d.targetLabel}
            {scopeWord(d) ? ` · ${scopeWord(d)}` : ""}
          </span>
          <span className="weakened-change num">{weak?.kind === "released" ? "모자이크 → 유지" : `구간 ${weak?.lost.toFixed(1)}초 축소`}</span>
          <span className="weakened-actions">
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => onOpen(d.id)}>
              보기
            </button>
            <button type="button" className="btn btn-sm weakened-undo" onClick={() => onReset(d.id)}>
              <RotateCcw size={13} aria-hidden="true" />
              되돌리기
            </button>
          </span>
        </li>
      ))}
    </ul>
  );
  return (
    <section className={cx("weakened", strong.length ? "is-strong" : "is-light")} aria-label="모자이크 해제 · 축소 요약">
      {strong.length ? (
        <>
          <header className="weakened-head">
            <ShieldAlert size={20} aria-hidden="true" />
            <h2>
              {groupMask(weaks(strong))} {kindCounts(weaks(strong))}
            </h2>
          </header>
          <p className="weakened-note">
            {strong.every((r) => r.weak?.necessity === "required") ? "분석이 법적으로 필요하다고 판단한 처리입니다." : "분석이 모자이크하기로 정한 처리입니다."} 이대로 감사를 요청하면 감사 단계에서 요건
            충족을 다시 확인합니다.
          </p>
          {list(strong)}
        </>
      ) : null}
      {light.length ? (
        <div className="weakened-light">
          <header className="weakened-head">
            <Info size={16} aria-hidden="true" />
            <h2>
              {groupMask(weaks(light))} {kindCounts(weaks(light))}
            </h2>
          </header>
          <p className="weakened-note">법적으로 필요한 처리로 판단하지 않은 권고입니다.</p>
          {list(light)}
        </div>
      ) : null}
    </section>
  );
}

/** the judgment of the whole case: its counts in one line that is always there, the guide's own sentences behind it */
function CaseSummary({ guide, rows, onOpen }: { guide: ReviewGuide; rows: Row[]; onOpen: (id: string) => void }) {
  const masks = rows.filter((r) => isCovered(r.d));
  const required = masks.filter((r) => r.original.necessity === "required").length;
  const recommended = masks.filter((r) => r.original.necessity === "recommended").length;
  // a legally required mosaic that is off, wholly or for a stretch: counted in the words the other places use
  const off = [
    ["해제", rows.filter((r) => r.released).length],
    ["구간 축소", rows.filter((r) => r.narrowed).length],
  ]
    .filter(([, n]) => n)
    .map(([word, n]) => `${word} ${n}`)
    .join(" · ");
  return (
    <details className="case-sum">
      <summary>
        <h2 className="case-sum-title">사안 판단</h2>
        <span className="case-sum-line num">
          모자이크 {masks.length}
          {required || recommended ? ` (${[required ? `법적 필요 ${required}` : null, recommended ? `권고 ${recommended}` : null].filter(Boolean).join(" · ")})` : ""} · 유지 {rows.length - masks.length}
          {off ? <span className="case-sum-warn"> (법적 필요 {off})</span> : null}
        </span>
      </summary>
      <div className="case-sum-body">
        <GuideText lines={guide.summary.lines} refs={guide.refs} className="case-sum-text" />
        {guide.first.length ? (
          <>
            <h3 className="jsec-title">우선 확인 사항</h3>
            <ul className="case-first">
              {guide.first.map((line, i) => {
                const target = guide.cards.find((g) => g.id === line.card)?.decisionIds.find((id) => rows.some((r) => r.d.id === id));
                return (
                  <li key={i}>
                    <GuideText lines={[line]} refs={guide.refs} />
                    {target ? (
                      <button type="button" className="link-button" onClick={() => onOpen(target)}>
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
  );
}

export function ReviewStage({ c }: { c: CaseDetail }) {
  const plan = c.plan;
  const duration = caseDuration(c);
  const [selected, setSelected] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, Patch>>({});
  const [tab, setTab] = useState<Tab>("decisions");
  const [filter, setFilter] = useState<Filter>("all");
  const [notice, setNotice] = useState<string | null>(null);
  const [seek, setSeek] = useState(() => ({ at: openingTime(c, duration), n: 0 }));
  /** a target opened from a link (a warning, the case summary): its judgment is brought into view and gets the focus */
  const [opened, setOpened] = useState<{ id: string; n: number } | null>(null);
  const submit = useSubmitReview(c.id);
  const lastPlan = useRef(plan);
  const root = useRef<HTMLDivElement>(null);

  // When the server re-evaluates (late answer or fact edit), drop local edits on decisions it changed.
  useEffect(() => {
    const prev = lastPlan.current;
    lastPlan.current = plan;
    if (!prev || !plan || prev.version === plan.version) return;
    // a new plan numbers its decisions again, so an id can now name another target: an edit follows its target, not the id
    const changed = plan.decisions.filter((d) => {
      const before = prev.decisions.find((x) => x.id === d.id);
      return !before || before.method !== d.method || before.targetId !== d.targetId || before.scope !== d.scope;
    });
    const gone = prev.decisions.filter((d) => !plan.decisions.some((x) => x.id === d.id));
    if (changed.length || gone.length) {
      setEdits((current) => {
        const next = { ...current };
        for (const d of [...changed, ...gone]) delete next[d.id];
        return next;
      });
    }
    if (changed.length) {
      setNotice(`답변을 반영해 결정 ${changed.map((d) => d.id).join(", ")}이(가) 바뀌었습니다.`);
    } else {
      setNotice("다시 평가했습니다. 결정은 그대로입니다.");
    }
  }, [plan]);

  const rows = useMemo(() => (plan ? buildRows(plan, c.targets, edits) : []), [plan, c.targets, edits]);
  const decisions = useMemo(() => rows.map((r) => r.d), [rows]);
  const counts = useMemo(() => Object.fromEntries(FILTERS.map(([id]) => [id, rows.filter((r) => passes(r, id)).length])) as Record<Filter, number>, [rows]);
  const shown = useMemo(() => rows.filter((r) => passes(r, filter)), [rows, filter]);
  // what the picture draws: the decisions, and the stretches a shortened mosaic no longer covers (the target kept there)
  const drawn = useMemo(() => [...decisions, ...cutMarks(rows)], [decisions, rows]);
  // the picture and the timeline mark a required mask that is off in red, where the target itself is drawn: taken
  // off, or off for the stretch it was shortened by
  const released = useMemo(() => new Set([...rows.filter((r) => r.released).map((r) => r.d.id), ...rows.filter((r) => r.narrowed).map((r) => cutId(r.d.id))]), [rows]);
  // the same request the player makes: its answer also says which ranges the renderer will really use
  const geometry = useGeometry(c, drawn);

  const row = rows.find((r) => r.d.id === selected) ?? rows[0];
  const current = row?.d.id ?? null;
  // the keys and the pager move through the rows the list shows (through all of them when it shows none)
  const list = shown.length ? shown : rows;

  const judgment = () => root.current?.querySelector<HTMLElement>(".judgment") ?? null;
  /** the judgment's head, where it is read from: brought under the bars when the page is past it or it opens far down */
  const reveal = () => {
    const el = judgment();
    if (!el) return null;
    const top = el.getBoundingClientRect().top;
    const bars = parseFloat(getComputedStyle(el).scrollMarginTop) || 0;
    if (top < bars - 1 || top > window.innerHeight * 0.6) el.scrollIntoView({ block: "start" });
    return el;
  };

  /** the focus may be inside the judgment that is about to be replaced: it then goes to the judgment that replaces it */
  const refocus = useRef(false);
  const select = useCallback((id: string) => {
    refocus.current = !!root.current?.querySelector(".judgment")?.contains(document.activeElement);
    setSelected(id);
    setTab("decisions");
  }, []);
  const open = useCallback(
    (id: string) => {
      select(id);
      setOpened((last) => ({ id, n: (last?.n ?? 0) + 1 }));
    },
    [select],
  );

  const lastCurrent = useRef(current);
  useEffect(() => {
    if (lastCurrent.current === current) return;
    lastCurrent.current = current;
    const el = reveal();
    if (refocus.current) el?.focus({ preventScroll: true });
    refocus.current = false;
  }, [current]);
  useEffect(() => {
    if (opened) reveal()?.focus({ preventScroll: true });
  }, [opened]);

  const patch = useCallback(
    (id: string, value: Patch) => {
      const original = plan?.decisions.find((d) => d.id === id);
      setEdits((now) => {
        const merged = { ...now[id], ...value };
        const same =
          original &&
          (merged.method ?? original.method) === original.method &&
          (merged.shape ?? original.shape) === original.shape &&
          JSON.stringify(merged.ranges ?? original.ranges) === JSON.stringify(original.ranges);
        const next = { ...now };
        if (same) delete next[id];
        else next[id] = merged;
        return next;
      });
    },
    [plan],
  );
  const reset = useCallback((id: string) => setEdits(({ [id]: _dropped, ...rest }) => rest), []);

  /**
   * The previous or the next row. A row that shows the focus (reached with Tab) hands it to the row stepped to, as a
   * list does; a row that was only clicked keeps it, so the keys stay the picture's.
   */
  const step = useCallback(
    (by: 1 | -1, focusShown = false) => {
      const at = list.findIndex((r) => r.d.id === current);
      const next = at < 0 ? list[0] : list[at + by];
      if (!next) return;
      const follows = focusShown && !!document.activeElement?.closest(".lane-head");
      select(next.d.id);
      if (follows) root.current?.querySelector<HTMLElement>(`.lane[data-decision="${CSS.escape(next.d.id)}"] .lane-head`)?.focus({ preventScroll: true });
    },
    [list, current, select],
  );

  if (!plan) return null;
  // the frame the player draws in: a real video's own shape (never narrower than 4:3), the illustrated scene's 16:9.
  // The whole screen is laid out around it: a narrower picture leaves the judgment more room.
  const frameRatio = c.media && c.video.width > 0 && c.video.height > 0 ? Math.max(c.video.width / c.video.height, 4 / 3) : 16 / 9;
  const guide = plan.guide?.cards.length ? plan.guide : null;
  const editedCount = Object.keys(edits).length;
  const deferred = c.questions.filter((q) => q.status === "deferred");
  // rules m1/m2a pass an unanswered question on as an unconfirmed fact; older rules assume the safer answer
  const unconfirmed = c.questions.some((q) => q.otherLimit);
  // under the mission rules the planner writes no risk of its own (every mask "medium", every keep "low", an audit
  // addition "high"): a tag would show a default as if it were a judgment, so the necessity is the only scale shown
  const mission = unconfirmed || plan.decisions.some((d) => d.necessity || d.analysisIds);
  const weakened = rows.filter((r) => r.weak);
  const strong = weakened.filter((r) => r.weak?.level === "strong");
  const strongWeaks = strong.flatMap((r) => (r.weak ? [r.weak] : []));

  return (
    <div className="review" ref={root} style={{ "--lane-rows": rows.length, "--frame-ratio": frameRatio } as CSSProperties}>
      <Media c={c} rows={rows} shown={shown} counts={counts} filter={filter} onFilter={setFilter} selected={current} onSelect={select} decisions={drawn} released={released} seek={seek} onStep={step} />

      <section className="review-panel" aria-label="검토">
        <TabList
          tabs={[
            { id: "decisions", label: "결정", count: rows.length },
            { id: "facts", label: "사실", count: c.facts.length },
            { id: "questions", label: "미답 질문", count: deferred.length, attention: deferred.length > 0 },
          ]}
          value={tab}
          onChange={setTab}
          label="검토 항목"
          idPrefix="review-tab"
          panelId="review-tabpanel"
        />
        {notice ? (
          <p className="notice tone-warn" role="status">
            {notice}
            <button type="button" className="link-button" onClick={() => setNotice(null)}>
              닫기
            </button>
          </p>
        ) : null}

        <div id="review-tabpanel" className="review-tabpanel" role="tabpanel" aria-labelledby={`review-tab-${tab}`}>
          {tab === "decisions" ? (
            <>
              <WeakenedSummary rows={weakened} onOpen={open} onReset={reset} />
              {guide ? <CaseSummary guide={guide} rows={rows} onOpen={open} /> : null}
              {row ? (
                <Judgment
                  key={row.d.id}
                  row={row}
                  guide={guide}
                  requirements={c.requirements}
                  values={c.targets.find((target) => target.id === row.d.targetId)?.values}
                  applied={geometry.settled ? geometry.data?.decisions[row.d.id]?.ranges : undefined}
                  duration={duration}
                  showRisk={!mission}
                  siblings={row.card ? rows.filter((r) => r.d.id !== row.d.id && row.card?.decisionIds.includes(r.d.id)) : []}
                  position={{ index: list.findIndex((r) => r.d.id === row.d.id), total: list.length }}
                  onPatch={(value) => patch(row.d.id, value)}
                  onReset={() => reset(row.d.id)}
                  onSeek={() => {
                    const at = momentOf(row.d, c, duration);
                    if (at !== null) setSeek((now) => ({ at, n: now.n + 1 }));
                  }}
                  onSelect={select}
                  onStep={step}
                />
              ) : null}
            </>
          ) : null}
          {tab === "facts" ? <FactsEditor c={c} /> : null}
          {tab === "questions" ? <DeferredQuestions c={c} questions={deferred} unconfirmed={unconfirmed} /> : null}
        </div>
      </section>

      <div className="decide-bar review-decide" role="region" aria-label="결정 바">
        <span className="decide-bar-summary review-summary">
          {editedCount ? <strong>변경 {editedCount}건</strong> : "변경 없음"}
          {deferred.length ? <span> · 미답 질문 {deferred.length}건 ({unconfirmed ? "확인되지 않은 사실로 전달" : "보수적 가정 적용 중"})</span> : null}
        </span>
        {strong.length ? (
          // stays in view whatever is scrolled: what the audit request carries with it, one click from the first such target
          <button type="button" className="review-weakened" onClick={() => open(strong[0].d.id)}>
            <ShieldAlert size={16} aria-hidden="true" />
            <span>
              {groupMask(strongWeaks)} {kindCounts(strongWeaks)}
            </span>
          </button>
        ) : null}
        {submit.isError ? <ErrorState error={submit.error} /> : null}
        <span className="decide-bar-end">
          {editedCount ? (
            <button type="button" className="btn btn-lg review-undo-all" onClick={() => setEdits({})}>
              <RotateCcw size={14} aria-hidden="true" />
              모두 되돌리기
            </button>
          ) : null}
          <button type="button" className="btn btn-primary btn-lg" disabled={submit.isPending} onClick={() => submit.mutate({ decisions })}>
            {submit.isPending ? <Spinner /> : null}
            감사 요청
          </button>
        </span>
      </div>
    </div>
  );
}

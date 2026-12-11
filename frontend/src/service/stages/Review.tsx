import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Info, RotateCcw, ShieldAlert } from "lucide-react";
import type { CaseDetail, Decision, GuideCard, GuideLine, Method, Necessity, Question, Range, Requirement, ReviewGuide, Shape, TextValue } from "../../api/contract";
import { useAnswerQuestions, useGeometry, useSubmitReview } from "../../api/hooks";
import { METHOD_LABEL, SHAPE_LABEL, methodLabel, rangeText } from "../../lib/format";
import { CitationList, ErrorState, FactOrigin, RiskTag, Spinner, cx } from "../../ui";
import { GuideEvidence, GuideSummary, GuideText, NecessityTag, SECTION_LABEL, ifChangedFor } from "../guide";
import { CasePlayer, caseDuration } from "../media";
import { DecisionTimeline } from "../scene/Player";

type Patch = Partial<Pick<Decision, "method" | "shape" | "ranges">>;
type Tab = "decisions" | "facts" | "questions";

/** the order the review guide lists decisions in: masks before keeps, then by risk (core/workflow/nodes.py review_guide) */
const RISK_ORDER = { high: 0, uncertain: 1, medium: 2, low: 3 } as const;
/** a target is kept or covered with the mosaic: there is no other treatment */
const METHODS: Method[] = ["keep", "mosaic"];
const METHOD_HINT: Record<Method, string> = {
  keep: "그대로 둡니다",
  mosaic: "알아볼 수 없는 고정 크기의 모자이크로 덮습니다",
};
const SHAPES: Shape[] = ["ellipse", "box", "outline"];

/** where the preview opens: the mock's illustrated scene has a fixed good moment; a real video opens inside the riskiest decision that has a range */
function openingTime(c: CaseDetail, duration: number): number {
  if (!c.media) return 12;
  const first = [...(c.plan?.decisions ?? [])].filter((d) => d.ranges.length > 0).sort((a, b) => RISK_ORDER[a.risk] - RISK_ORDER[b.risk] || a.id.localeCompare(b.id))[0];
  const range = first?.ranges[0];
  if (!range) return Math.min(1, duration / 3);
  return Math.min(duration, range[0] + Math.min(0.6, (range[1] - range[0]) / 2));
}

const sameRanges = (a: Range[], b: Range[]) => a.length === b.length && a.every((r, i) => Math.abs(r[0] - b[i][0]) < 0.0005 && Math.abs(r[1] - b[i][1]) < 0.0005);

/** seconds of `before` that `after` no longer covers */
function uncovered(before: Range[], after: Range[]): number {
  let lost = 0;
  for (const [s, e] of before) {
    let at = s;
    for (const [a, b] of [...after].sort((x, y) => x[0] - y[0])) {
      if (b <= at || a >= e) continue;
      if (a > at) lost += a - at;
      at = Math.max(at, b);
      if (at >= e) break;
    }
    if (at < e) lost += e - at;
  }
  return lost;
}

/**
 * A mask the plan put on that the review takes off or shortens. "strong" unless the analysis called it merely
 * recommended (rules m1/m2a); under older rules a mask has no necessity and still counts as strong. A shape change
 * or a longer range takes nothing off; a range shorter by less than about a frame is not counted.
 */
type Weakening = { kind: "released" | "narrowed"; level: "strong" | "light"; necessity: Necessity | undefined; lost: number };
function weakening(original: Decision, d: Decision): Weakening | null {
  if (original.method === "keep") return null;
  const level = original.necessity === "recommended" ? "light" : "strong";
  if (d.method === "keep") return { kind: "released", level, necessity: original.necessity, lost: original.ranges.reduce((n, [s, e]) => n + e - s, 0) };
  const lost = uncovered(original.ranges, d.ranges);
  return lost > 0.05 ? { kind: "narrowed", level, necessity: original.necessity, lost } : null;
}
/** whose mask it was, in the words the decision card's tag uses */
const maskOf = (n: Necessity | undefined) => (n === "required" ? "법적으로 필요한 모자이크" : n === "recommended" ? "권고 모자이크" : "분석이 정한 모자이크");
const KIND_LABEL: Record<Weakening["kind"], string> = { released: "해제", narrowed: "구간 축소" };
const weakeningTitle = (w: Weakening) => `${maskOf(w.necessity)} ${KIND_LABEL[w.kind]}`;
/** "해제 2건 · 구간 축소 1건" */
const kindCounts = (items: Weakening[]) =>
  (["released", "narrowed"] as const)
    .map((k) => [k, items.filter((w) => w.kind === k).length] as const)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${KIND_LABEL[k]} ${n}건`)
    .join(" · ");
/** one name for a group: the strongest claim every item in it shares */
const groupMask = (items: Weakening[]) => maskOf(items.every((w) => w.necessity === items[0]?.necessity) ? items[0]?.necessity : undefined);

export function ReviewStage({ c }: { c: CaseDetail }) {
  const plan = c.plan;
  const duration = caseDuration(c);
  const [t, setT] = useState(() => openingTime(c, duration));
  const [selected, setSelected] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, Patch>>({});
  const [tab, setTab] = useState<Tab>("decisions");
  const [notice, setNotice] = useState<string | null>(null);
  const submit = useSubmitReview(c.id);
  const lastPlan = useRef(plan);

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

  const decisions = useMemo(
    () =>
      (plan?.decisions ?? [])
        // ordered by the treatment first recommended, so a decision stays where it is while it is being edited
        .map((d) => ({ order: [d.method === "keep" ? 1 : 0, RISK_ORDER[d.risk] ?? 2] as const, d: edits[d.id] ? { ...d, ...edits[d.id], edited: true } : d }))
        .sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.d.id.localeCompare(b.d.id, undefined, { numeric: true }))
        .map(({ d }) => d),
    [plan, edits],
  );
  // the same request the player makes: its answer also says which ranges the renderer will really use
  const geometry = useGeometry(c, decisions);

  if (!plan) return null;
  const editedCount = Object.keys(edits).length;
  const deferred = c.questions.filter((q) => q.status === "deferred");
  // rules m1/m2a pass an unanswered question on as an unconfirmed fact; older rules assume the safer answer
  const unconfirmed = c.questions.some((q) => q.otherLimit);
  // under the mission rules the planner writes no risk of its own (every mask "medium", every keep "low", an audit
  // addition "high"): a tag would show a default as if it were a judgment, so the necessity is the only scale shown
  const mission = unconfirmed || plan.decisions.some((d) => d.necessity || d.analysisIds);
  const weakened = decisions.flatMap((d) => {
    const original = plan.decisions.find((x) => x.id === d.id);
    const w = original && weakening(original, d);
    return w ? [{ d, w }] : [];
  });
  const strong = weakened.filter((x) => x.w.level === "strong");
  // the preview and the timeline mark a required mask taken off in red, where the target itself is drawn
  const released = new Set(strong.filter((x) => x.w.kind === "released").map((x) => x.d.id));
  const focus = selected ?? decisions[0]?.id ?? null;

  const patch = (id: string, value: Patch) => {
    const original = plan.decisions.find((d) => d.id === id);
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
  };

  const guide = plan.guide?.cards.length ? plan.guide : null;
  const card = (d: Decision) => ({
    d,
    original: plan.decisions.find((x) => x.id === d.id) as Decision,
    requirements: c.requirements,
    values: c.targets.find((target) => target.id === d.targetId)?.values,
    applied: geometry.settled ? geometry.data?.decisions[d.id]?.ranges : undefined,
    max: duration,
    showRisk: !mission,
    selected: focus === d.id,
    onSelect: () => setSelected(d.id),
    onSeek: () => seekTo(d),
    onPatch: (value: Patch) => patch(d.id, value),
    onReset: () => patch(d.id, plan.decisions.find((x) => x.id === d.id) as Patch),
  });
  const openCard = (id: string) => {
    const el = document.querySelector<HTMLElement>(`[data-card="${id}"]`);
    el?.scrollIntoView({ behavior: "smooth", block: "start" });
    el?.focus({ preventScroll: true });
  };
  // a decision is opened where it is listed; the decisions tab may first have to be shown
  const openDecision = (id: string) => {
    setSelected(id);
    setTab("decisions");
    requestAnimationFrame(() => {
      const el = document.querySelector<HTMLElement>(`[data-decision="${id}"]`);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
      el?.focus({ preventScroll: true });
    });
  };
  const resetDecision = (id: string) => patch(id, plan.decisions.find((x) => x.id === id) as Patch);

  const seekTo = (d: Decision) => {
    setSelected(d.id);
    const range = d.ranges[0];
    if (range) setT(Math.min(duration, range[0] + (c.media ? Math.min(0.6, (range[1] - range[0]) / 2) : 0.6)));
  };

  return (
    <div className="review">
      <div className="review-media">
        <CasePlayer c={c} t={t} onTime={setT} decisions={decisions} mode="review" highlight={focus} released={released} />
        <DecisionTimeline t={t} segments={c.segments} decisions={decisions} selected={focus} onSeek={setT} onSelect={setSelected} duration={duration} released={released} />
        <p className="review-legend muted small">
          {c.media
            ? "지금 계획대로 모자이크를 입힌 미리보기입니다. 고른 결정은 테두리로 표시합니다(점선 모자이크 · 실선 유지)."
            : "미리보기의 점선은 모자이크할 영역, 실선은 그대로 두는 대상입니다."}{" "}
          모자이크는 대상 종류마다 알아볼 수 없는 고정 크기로 적용하며 강도는 조절하지 않습니다.
        </p>
      </div>

      <div className="review-panel">
        <div className="tabs" role="tablist" aria-label="검토 항목">
          <TabButton id="decisions" tab={tab} setTab={setTab} label="결정" count={decisions.length} />
          <TabButton id="facts" tab={tab} setTab={setTab} label="사실" count={c.facts.length} />
          <TabButton id="questions" tab={tab} setTab={setTab} label="미답 질문" count={deferred.length} attention={deferred.length > 0} />
        </div>
        {notice ? (
          <p className="notice" role="status">
            {notice}
            <button type="button" className="link-button" onClick={() => setNotice(null)}>
              닫기
            </button>
          </p>
        ) : null}

        {tab === "decisions" && guide ? (
          <div className="decision-list is-guided" role="tabpanel" aria-label="결정">
            <WeakenedSummary items={weakened} onOpen={openDecision} onReset={resetDecision} />
            <GuideSummary guide={guide} onCard={openCard} />
            {guide.cards.map((g) => (
              <JudgmentCard key={g.id} card={g} guide={guide} decisions={decisions.filter((d) => g.decisionIds.includes(d.id))} row={card} />
            ))}
            <Unexplained decisions={decisions.filter((d) => !guide.cards.some((g) => g.decisionIds.includes(d.id)))} row={card} />
          </div>
        ) : null}
        {tab === "decisions" && !guide ? (
          <div className="decision-list" role="tabpanel" aria-label="결정">
            <WeakenedSummary items={weakened} onOpen={openDecision} onReset={resetDecision} />
            {decisions.map((d) => (
              <DecisionCard key={d.id} {...card(d)} />
            ))}
          </div>
        ) : null}
        {tab === "facts" ? <FactsEditor c={c} /> : null}
        {tab === "questions" ? <DeferredQuestions c={c} questions={deferred} unconfirmed={unconfirmed} /> : null}
      </div>

      <div className="review-footer">
        <span className="review-summary">
          {editedCount ? <strong>수정 {editedCount}건</strong> : "수정 없음"}
          {deferred.length ? <span> · 미답 질문 {deferred.length}건 ({unconfirmed ? "확인되지 않은 사실로 전달" : "보수적 가정 적용 중"})</span> : null}
        </span>
        {strong.length ? (
          // stays in view whatever is scrolled: what the audit request carries with it, one click from the first such card
          <button type="button" className="review-weakened" onClick={() => openDecision(strong[0].d.id)}>
            <ShieldAlert size={16} aria-hidden="true" />
            <span>
              {groupMask(strong.map((x) => x.w))} {kindCounts(strong.map((x) => x.w))}
            </span>
          </button>
        ) : null}
        {submit.isError ? <ErrorState error={submit.error} /> : null}
        {editedCount ? (
          <button type="button" className="btn btn-ghost" onClick={() => setEdits({})}>
            <RotateCcw size={14} aria-hidden="true" />
            모두 되돌리기
          </button>
        ) : null}
        <button type="button" className="btn btn-primary btn-lg" disabled={submit.isPending} onClick={() => submit.mutate({ decisions })}>
          {submit.isPending ? <Spinner /> : null}
          감사 요청
        </button>
      </div>
    </div>
  );
}

/**
 * Every mask the review takes off or shortens, at the head of the decisions: the analysis' required masks first and
 * loud, recommended ones below and plain. Each can be opened where it is listed or put back as it was.
 */
function WeakenedSummary({ items, onOpen, onReset }: { items: { d: Decision; w: Weakening }[]; onOpen: (id: string) => void; onReset: (id: string) => void }) {
  if (!items.length) return null;
  const strong = items.filter((x) => x.w.level === "strong");
  const light = items.filter((x) => x.w.level === "light");
  const list = (group: typeof items) => (
    <ul className="weakened-list">
      {group.map(({ d, w }) => (
        <li key={d.id}>
          <span className="mono weakened-id">{d.id}</span>
          <span className="weakened-target">
            {d.targetLabel}
            {d.scope === "face" ? " · 얼굴" : d.scope === "body" ? " · 전신" : ""}
          </span>
          <span className="weakened-change num">{w.kind === "released" ? "모자이크 → 유지" : `구간 ${w.lost.toFixed(1)}초 축소`}</span>
          <span className="weakened-actions">
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => onOpen(d.id)}>
              카드로 이동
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
            <h3>
              {groupMask(strong.map((x) => x.w))} {kindCounts(strong.map((x) => x.w))}
            </h3>
          </header>
          <p className="weakened-note">
            {strong.every((x) => x.w.necessity === "required") ? "분석이 법적으로 필요하다고 판단한 처리입니다." : "분석이 모자이크하기로 정한 처리입니다."} 이대로 감사를 요청하면 감사 단계에서
            요건 충족을 다시 확인합니다.
          </p>
          {list(strong)}
        </>
      ) : null}
      {light.length ? (
        <div className="weakened-light">
          <header className="weakened-head">
            <Info size={16} aria-hidden="true" />
            <h3>
              {groupMask(light.map((x) => x.w))} {kindCounts(light.map((x) => x.w))}
            </h3>
          </header>
          <p className="weakened-note">법적으로 필요한 처리로 판단하지 않은 권고입니다.</p>
          {list(light)}
        </div>
      ) : null}
    </section>
  );
}

function TabButton({ id, tab, setTab, label, count, attention }: { id: Tab; tab: Tab; setTab: (t: Tab) => void; label: string; count: number; attention?: boolean }) {
  return (
    <button type="button" role="tab" aria-selected={tab === id} className={cx("tab", tab === id && "is-active")} onClick={() => setTab(id)}>
      {label} <span className={cx("tab-count num", attention && "is-attention")}>{count}</span>
    </button>
  );
}

type RowProps = {
  d: Decision;
  original: Decision;
  requirements: Requirement[];
  /** a text line whose value changed: what it showed when (the decision covers all of them; a range can be cut to one) */
  values?: TextValue[];
  /** the ranges the renderer will use for this decision as it is now, once the server has worked them out */
  applied: Range[] | undefined;
  /** end of the timeline in seconds */
  max: number;
  /** the planner's risk is a judgment only under the older rules */
  showRisk: boolean;
  selected: boolean;
  onSelect: () => void;
  onSeek: () => void;
  onPatch: (p: Patch) => void;
  onReset: () => void;
};

/**
 * One decision. On its own (no review guide) it is a card with its grounds; inside a judgment card it is a row, and
 * the card around it explains it. Changing the treatment shows, right there, what that change means.
 */
function DecisionCard({ d, original, requirements, values, applied, max, showRisk, selected, onSelect, onSeek, onPatch, onReset, row, ifChanged }: RowProps & { row?: boolean; ifChanged?: ReactNode }) {
  const reqs = requirements.filter((r) => d.satisfies.includes(r.id));
  // taking off or shortening a mask the analysis did not call merely recommended is what can leave someone
  // identifiable: the card turns into a warning and says so (role alert); a recommended mask taken off is shown
  // plainly but lighter (role status); adding a mask is only said
  const weak = weakening(original, d);
  const added = !weak && original.method !== d.method;
  const name = `method-${d.id}`;
  const scopeLabel = d.scope === "face" ? "얼굴" : d.scope === "body" ? "전신" : null;
  return (
    <article
      className={cx("dcard", row && "dcard-row", selected && "is-selected", d.edited && "is-edited", weak && `is-weakened-${weak.level}`)}
      data-decision={d.id}
      tabIndex={-1}
      aria-label={row ? `${d.id} ${d.targetLabel}` : undefined}
    >
      <header className="dcard-head">
        {showRisk ? <RiskTag risk={d.risk} /> : null}
        <span className="mono dcard-id">{d.id}</span>
        {row ? (
          <h4 className="dcard-title">
            <button type="button" className="dcard-title-btn" onClick={onSelect} aria-pressed={selected}>
              {d.targetLabel}
              {scopeLabel && (d.method !== "keep" || original.method !== "keep") ? <span className="dcard-scope"> · {scopeLabel}</span> : null}
            </button>
          </h4>
        ) : (
          <h3 className="dcard-title">
            <button type="button" className="dcard-title-btn" onClick={onSelect} aria-expanded={selected}>
              {d.targetLabel}
            </button>
          </h3>
        )}
        <NecessityTag necessity={original.method === "keep" ? null : original.necessity} />
        {d.edited ? <span className="tag tag-edited">수정됨</span> : null}
        {d.source === "auditor" ? <span className="tag">감사 반영</span> : null}
      </header>

      <div className="dcard-controls">
        <div className="segmented" role="radiogroup" aria-label={`${d.id} 처리 방식`}>
          {METHODS.map((m) => (
            <label key={m} title={METHOD_HINT[m]}>
              <input type="radio" name={name} value={m} checked={d.method === m} onChange={() => onPatch({ method: m })} />
              <span className={cx("seg-swatch", `swatch-${m}`)} aria-hidden="true" />
              {METHOD_LABEL[m]}
            </label>
          ))}
        </div>
        <label className="inline-field">
          <span>형태</span>
          <select className="select" value={d.shape ?? "box"} onChange={(e) => onPatch({ shape: e.target.value as Shape })} disabled={d.method === "keep"}>
            {SHAPES.map((s) => (
              <option key={s} value={s}>
                {SHAPE_LABEL[s]}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onSeek}>
          장면 보기
        </button>
        {d.edited && !weak ? (
          <button type="button" className="btn btn-sm btn-ghost" onClick={onReset}>
            되돌리기
          </button>
        ) : null}
      </div>

      {METHODS.includes(d.method) ? null : (
        <p className="muted small">
          저장된 처리 방식 &lsquo;{methodLabel(d.method)}&rsquo;은(는) 이제 고를 수 없습니다. {METHODS.map((m) => METHOD_LABEL[m]).join(" 또는 ")} 중에서 정해 주세요.
        </p>
      )}

      {weak ? (
        <div className={cx("dcard-warning", `is-${weak.level}`)} role={weak.level === "strong" ? "alert" : "status"}>
          <div className="dcard-warning-head">
            {weak.level === "strong" ? <ShieldAlert size={18} aria-hidden="true" /> : <Info size={16} aria-hidden="true" />}
            <strong className="dcard-warning-title">{weakeningTitle(weak)}</strong>
            <button type="button" className="btn btn-sm dcard-warning-undo" onClick={onReset}>
              <RotateCcw size={13} aria-hidden="true" />
              되돌리기
            </button>
          </div>
          <span className="dcard-warning-label">변경 영향</span>
          {ifChanged ?? <p>{d.riskIfChanged}</p>}
        </div>
      ) : added ? (
        <div className="dcard-warning is-quiet" role="status">
          <span className="dcard-warning-label">변경 영향</span>
          {ifChanged ?? <p>{d.riskIfChanged}</p>}
        </div>
      ) : null}

      <RangeEditor ranges={d.ranges} applied={d.method === "keep" ? undefined : applied} max={max} disabled={d.method === "keep"} onChange={(ranges) => onPatch({ ranges })} />

      {row ? (
        values?.length ? (
          <div className={cx("dcard-body", !selected && "is-collapsed")}>
            <ValueList values={values} />
          </div>
        ) : null
      ) : (
        <div className={cx("dcard-body", !selected && "is-collapsed")}>
          <section>
            <h4>근거</h4>
            {reqs.length ? (
              reqs.map((r) => (
                <p key={r.id} className="dcard-req">
                  <span className="mono">{r.id}</span> {r.statement}
                </p>
              ))
            ) : (
              <p className="dcard-req">{d.rationale}</p>
            )}
            <CitationList items={d.citations} />
          </section>
          {values?.length ? <ValueList values={values} /> : null}
          {selected ? (
            <>
              <section>
                <h4>{SECTION_LABEL.ifChanged}</h4>
                <p>{d.riskIfChanged}</p>
              </section>
            </>
          ) : null}
        </div>
      )}
    </article>
  );
}

const CARD_NOTE: Record<GuideCard["status"], string> = {
  model: "AI가 분석 결과를 바탕으로 쓴 설명입니다. 판단은 바꾸지 않았습니다.",
  rewritten: "AI가 분석 결과를 바탕으로 쓴 설명입니다(자동 점검 뒤 한 번 고쳐 썼습니다). 판단은 바꾸지 않았습니다.",
  rule: "설명 글이 점검을 통과하지 못해 분석에 적힌 글을 그대로 옮겼습니다.",
};

/**
 * A judgment card (design 42): one masked target with all its decisions, or kept targets that rest on the same
 * grounds. The conclusion is the decisions themselves; why and what to check stay open, the rest is one click away.
 */
function JudgmentCard({ card, guide, decisions, row }: { card: GuideCard; guide: ReviewGuide; decisions: Decision[]; row: (d: Decision) => RowProps }) {
  const s = card.sections;
  const titleId = `jcard-${card.id}`;
  const labels = card.targets.map((t) => t.label);
  const shownLabels = labels.length > 4 ? [...labels.slice(0, 3), `외 ${labels.length - 3}`] : labels;
  const levels = decisions.map((d) => weakening(row(d).original, d)?.level);
  return (
    <article
      className={cx("jcard", `is-${card.kind}`, levels.includes("strong") ? "is-weakened-strong" : levels.includes("light") && "is-weakened-light")}
      data-card={card.id}
      tabIndex={-1}
      aria-labelledby={titleId}
    >
      <header className="jcard-head">
        <span className="mono jcard-id">{card.id}</span>
        <h3 id={titleId} className="jcard-title">
          {shownLabels.join(" · ")}
        </h3>
        <span className={cx("jcard-kind", `is-${card.kind}`)}>{card.kind === "mask" ? "모자이크" : `유지 ${labels.length > 1 ? `${labels.length}개` : ""}`.trim()}</span>
      </header>

      <div className="jcard-decisions">
        {decisions.map((d) => {
          // shown on the decision itself, so its own id is not repeated after the sentence
          const lines = ifChangedFor(s, d.id).map((line) => ({ ...line, refs: line.refs.filter((r) => r !== d.id) }));
          return <DecisionCard key={d.id} {...row(d)} row ifChanged={lines.length ? <GuideText lines={lines} refs={guide.refs} /> : undefined} />;
        })}
      </div>

      <Section label={SECTION_LABEL.why} lines={s.why} guide={guide} />
      <Section label={SECTION_LABEL.check} lines={s.check} guide={guide} empty={guide.empty.check} />

      <More label={SECTION_LABEL.exceptions}>
        <GuideText lines={s.exceptions} refs={guide.refs} empty={guide.empty.exceptions} />
      </More>
      <More label={SECTION_LABEL.residual}>
        {card.cues.length ? (
          <p className="jcard-cues">
            <span className="jcard-cues-label">분석가가 고려한 식별 단서</span> {card.cues.join(" · ")}
          </p>
        ) : null}
        <GuideText lines={s.residual} refs={guide.refs} empty={guide.empty.residual} />
      </More>
      {s.alternatives.length ? (
        <More label={SECTION_LABEL.alternatives}>
          <GuideText lines={s.alternatives} refs={guide.refs} />
        </More>
      ) : null}
      <More label={`근거 ${card.evidence.length}건`}>
        <GuideEvidence ids={card.evidence} refs={guide.refs} />
        {card.evidence.length ? <p className="jcard-collected muted small">법령 · 판례 등 원문은 {guide.collectedOn}에 수집한 것입니다.</p> : null}
      </More>

      <p className={cx("jcard-note", card.status === "rule" && "is-rule")}>{CARD_NOTE[card.status]}</p>
    </article>
  );
}

function Section({ label, lines, guide, empty }: { label: string; lines: GuideLine[]; guide: ReviewGuide; empty?: string }) {
  if (!lines.length && !empty) return null;
  return (
    <section className="jcard-section">
      <h4>{label}</h4>
      <GuideText lines={lines} refs={guide.refs} empty={empty} />
    </section>
  );
}

function More({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="jcard-more">
      <summary>{label}</summary>
      <div className="jcard-more-body">{children}</div>
    </details>
  );
}

/** Decisions no card explains: the audit added them after the guide was written. They keep their own grounds. */
function Unexplained({ decisions, row }: { decisions: Decision[]; row: (d: Decision) => RowProps }) {
  if (!decisions.length) return null;
  return (
    <section className="jcard-rest" aria-label="설명 없는 결정">
      <h3 className="jcard-rest-title">검토 안내 뒤에 더해진 결정</h3>
      {decisions.map((d) => (
        <DecisionCard key={d.id} {...row(d)} />
      ))}
    </section>
  );
}

/** every stretch a text line was read for, in time order; none is left out (a value read once may be the one that matters) — a long list (a clock) scrolls.
 * A value read by two pieces apart in time has two stretches (the time between was not seen), so the count is of distinct values. */
function ValueList({ values }: { values: TextValue[] }) {
  return (
    <section>
      <h4>읽힌 값 {new Set(values.map((v) => v.text)).size}개</h4>
      <ul className="value-list">
        {values.map((v) => (
          <li key={`${v.start}-${v.text}`}>
            <span className="value-text">&ldquo;{v.text}&rdquo;</span> <span className="muted small num">{rangeText([v.start, v.end])} · {v.count}번 읽음</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function RangeEditor({ ranges, applied, max, disabled, onChange }: { ranges: Range[]; applied: Range[] | undefined; max: number; disabled: boolean; onChange: (r: Range[]) => void }) {
  const set = (i: number, k: 0 | 1, v: number) => {
    const next = ranges.map((r) => [...r] as Range);
    next[i][k] = Math.max(0, Math.min(max, Number.isFinite(v) ? v : 0));
    if (next[i][0] > next[i][1]) next[i] = [next[i][1], next[i][0]];
    onChange(next);
  };
  // the renderer moves a boundary next to where the target appears or disappears onto that moment, and fits every range to whole frames
  const adjusted = applied && !sameRanges(applied, ranges) ? applied : null;
  return (
    <div className="ranges">
      <span className="ranges-label">구간</span>
      {ranges.map(([s, e], i) => (
        <span key={i} className="range">
          <label>
            <span className="sr-only">구간 {i + 1} 시작 (초)</span>
            <input className="input range-input num" type="number" step={0.1} min={0} max={max} value={s} disabled={disabled} onChange={(ev) => set(i, 0, Number(ev.target.value))} />
          </label>
          <span aria-hidden="true">–</span>
          <label>
            <span className="sr-only">구간 {i + 1} 끝 (초)</span>
            <input className="input range-input num" type="number" step={0.1} min={0} max={max} value={e} disabled={disabled} onChange={(ev) => set(i, 1, Number(ev.target.value))} />
          </label>
          <span className="muted small mono num">{rangeText([s, e])}</span>
        </span>
      ))}
      {adjusted ? (
        <p className="ranges-applied" role="status">
          실제 적용 구간 <span className="mono num">{adjusted.length ? adjusted.map(rangeText).join(", ") : "없음"}</span>
          <span className="muted"> · 대상이 나타나고 사라지는 순간과 프레임에 맞춘 값입니다.</span>
        </p>
      ) : null}
    </div>
  );
}

/** The facts are the user's answers. Changing one is answering its question again, so the choices are the question's. */
function FactsEditor({ c }: { c: CaseDetail }) {
  const answer = useAnswerQuestions(c.id);
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const version = c.plan?.version;
  useEffect(() => setPendingKey(null), [version]);
  if (c.facts.length === 0) {
    return (
      <div role="tabpanel" aria-label="사실" className="muted small panel-pad">
        답한 질문이 없어 확인된 사실이 없습니다. 미뤄 둔 질문은 &lsquo;미답 질문&rsquo;에서 답할 수 있습니다.
      </div>
    );
  }
  return (
    <div className="facts-editor" role="tabpanel" aria-label="사실">
      <p className="muted small">질문에 답하신 내용입니다. 답을 고치면 그 사실에 기대는 분석만 다시 평가하고, 결과가 바뀌면 결정에 반영합니다.</p>
      <ul className="facts editable">
        {c.facts.map((f) => {
          const question = c.questions.find((q) => q.id === f.questionId && q.status === "answered");
          // "모름" is always an answer; one stored outside the question's choices is still shown as the current one
          const choices = question ? [...question.options.map((o) => ({ value: o.value, label: o.label })), { value: "unknown", label: "모름" }] : [];
          return (
            <li key={f.key} className="fact">
              <span className="fact-label">{f.label}</span>
              {question ? (
                <select
                  className="select"
                  value={f.value}
                  aria-label={f.label}
                  disabled={answer.isPending || pendingKey !== null}
                  onChange={(e) => {
                    setPendingKey(f.key);
                    answer.mutate({ answers: [{ questionId: question.id, value: e.target.value }] });
                  }}
                >
                  {!choices.some((o) => o.value === f.value) ? <option value={f.value}>{f.valueLabel}</option> : null}
                  {choices.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ) : (
                <span className="fact-value">{f.valueLabel}</span>
              )}
              <span className="fact-meta">
                <FactOrigin fact={f} />
                {pendingKey === f.key ? (
                  <span className="muted small">
                    <Spinner size={12} /> 다시 평가하는 중
                  </span>
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>
      {answer.isError ? <ErrorState error={answer.error} /> : null}
    </div>
  );
}

function DeferredQuestions({ c, questions, unconfirmed }: { c: CaseDetail; questions: Question[]; unconfirmed: boolean }) {
  const answer = useAnswerQuestions(c.id);
  const [values, setValues] = useState<Record<string, string>>({});
  if (questions.length === 0) {
    return (
      <div role="tabpanel" aria-label="미답 질문" className="muted small panel-pad">
        남은 질문이 없습니다.
      </div>
    );
  }
  return (
    <div className="deferred" role="tabpanel" aria-label="미답 질문">
      <p className="muted small">
        {unconfirmed ? "답하지 않은 질문은 확인되지 않은 사실로 분석에 전달했습니다." : "답하지 않은 질문은 안전한 쪽으로 가정해 두었습니다."} 지금 답하면 관련 판단만 다시 평가합니다.
      </p>
      {questions.map((q) => (
        <form
          key={q.id}
          className="deferred-q"
          onSubmit={(e) => {
            e.preventDefault();
            if (values[q.id]) answer.mutate({ answers: [{ questionId: q.id, value: values[q.id] }] });
          }}
        >
          <p className="deferred-prompt">
            <span className="mono">{q.id}</span> {q.prompt}
          </p>
          <p className="muted small">{q.basis}</p>
          <div className="choice-list compact">
            {q.options.map((o) => (
              <label key={o.value} className={cx("choice", values[q.id] === o.value && "is-checked")}>
                <input type="radio" name={`deferred-${q.id}`} value={o.value} checked={values[q.id] === o.value} onChange={() => setValues((v) => ({ ...v, [q.id]: o.value }))} />
                <span className="choice-title">{o.label}</span>
              </label>
            ))}
          </div>
          <button type="submit" className="btn btn-sm btn-primary" disabled={!values[q.id] || answer.isPending}>
            답하고 다시 평가
          </button>
        </form>
      ))}
      {answer.isError ? <ErrorState error={answer.error} /> : null}
    </div>
  );
}

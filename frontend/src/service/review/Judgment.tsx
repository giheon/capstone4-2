// The judgment of the selected target (design 46 §5.1), in the order a person decides in: what the analysis
// recommended and what the user changed, why, on what grounds, the controls, what a change means, what to check.
// The sentences are the review guide's own (or, without a guide, the plan's): nothing is written here.
import { type ReactNode, type Ref, useEffect, useRef } from "react";
import { ChevronDown, ChevronUp, Info, RotateCcw, ShieldAlert } from "lucide-react";
import type { GuideLine, Range, Requirement, ReviewGuide, Shape, TextValue } from "../../api/contract";
import { METHOD_LABEL, SHAPE_LABEL, methodLabel, rangeText } from "../../lib/format";
import { CitationList, RiskTag, cx } from "../../ui";
import { GuideEvidence, GuideText, SECTION_LABEL, ifChangedFor } from "../guide";
import { GroundTag, TreatMark, originWord } from "./marks";
import { AUTHORITY_WORD, CARD_NOTE, METHODS, METHOD_HINT, type Patch, type Row, SHAPES, changes, rangesText, reasonGrounds, scopeWord, weakeningTitle } from "./model";
import { RangeEditor } from "./RangeEditor";

/** `inline` puts the label in the column the "분석 권고" row uses, for a section that is one line of marks or controls */
function Section({ label, children, className, inline = false }: { label: string; children: ReactNode; className?: string; inline?: boolean }) {
  return (
    <section className={cx("jsec", inline && "is-inline", className)}>
      <h3 className="jsec-title">{label}</h3>
      <div className="jsec-body">{children}</div>
    </section>
  );
}

function More({ label, children, ref }: { label: string; children: ReactNode; ref?: Ref<HTMLDetailsElement> }) {
  return (
    <details className="jmore" ref={ref}>
      <summary>{label}</summary>
      <div className="jmore-body">{children}</div>
    </details>
  );
}

interface Props {
  row: Row;
  guide: ReviewGuide | null;
  requirements: Requirement[];
  /** a text line whose value changed: what it showed when (the decision covers all of them; a range can be cut to one) */
  values: TextValue[] | undefined;
  /** the ranges the renderer will use for this decision as it is now, once the server has worked them out */
  applied: Range[] | undefined;
  /** end of the timeline in seconds */
  duration: number;
  /** the planner's risk is a judgment only under the older rules */
  showRisk: boolean;
  /** the other decisions the same judgment covers */
  siblings: Row[];
  position: { index: number; total: number };
  onPatch: (p: Patch) => void;
  onReset: () => void;
  onSeek: () => void;
  onSelect: (id: string) => void;
  onStep: (by: 1 | -1) => void;
}

export function Judgment({ row, guide, requirements, values, applied, duration, showRisk, siblings, position, onPatch, onReset, onSeek, onSelect, onStep }: Props) {
  const { d, original, weak, card } = row;
  const s = card?.sections;
  const refs = guide?.refs ?? {};
  const changed = changes(original, d);
  // taking off or shortening a mask the analysis did not call merely recommended is what can leave someone
  // identifiable: said as an alert; a recommended mask taken off is said plainly (status); adding a mask is only said
  const added = !weak && original.method !== d.method;
  // shown beside the decision itself, so its own id is not repeated after the sentence
  const ifChanged: GuideLine[] = s ? ifChangedFor(s, d.id).map((line) => ({ ...line, refs: line.refs.filter((r) => r !== d.id) })) : [];
  const impact = ifChanged.length ? <GuideText lines={ifChanged} refs={refs} /> : <p className="gline">{d.riskIfChanged}</p>;
  const name = `method-${d.id}`;
  const methodChanged = original.method !== d.method;
  const rest = methodChanged ? changed.slice(1) : changed;
  const reqs = requirements.filter((r) => d.satisfies.includes(r.id));
  const scope = scopeWord(d);
  // under the reason, the grounds the reason points to; everything else the judgment cites (a ruling it weighs as an
  // exception, a document it set apart) is in the full list, one press away
  const listed = reasonGrounds(row.grounds);
  const others = (card ? card.evidence.length : d.citations.length) - listed.length;
  const everyGround = useRef<HTMLDetailsElement>(null);
  const openEveryGround = () => {
    const el = everyGround.current;
    if (!el) return;
    el.open = true;
    el.scrollIntoView({ block: "nearest" });
    el.querySelector("summary")?.focus({ preventScroll: true });
  };

  // the controls stay in reach at the bottom of the window until the page reaches their place, so what a change
  // means may open below the fold: bring it into view the moment it appears (not when a target is merely opened)
  const impactKey = weak ? `${weak.level}-${weak.kind}` : added ? "added" : "";
  const impactRef = useRef<HTMLDivElement>(null);
  const lastImpact = useRef(impactKey);
  useEffect(() => {
    if (impactKey && lastImpact.current !== impactKey) {
      const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      impactRef.current?.scrollIntoView({ block: "nearest", behavior: calm ? "auto" : "smooth" });
    }
    lastImpact.current = impactKey;
  }, [impactKey]);

  return (
    <article className={cx("judgment", weak && `is-weakened-${weak.level}`)} data-decision={d.id} data-card={card?.id} tabIndex={-1} aria-labelledby="judgment-title">
      <header className="judgment-head">
        <span className="mono judgment-id">{d.id}</span>
        <h2 id="judgment-title" className="judgment-title">
          {d.targetLabel}
          {scope && (d.method !== "keep" || original.method !== "keep") ? <span className="judgment-scope"> · {scope}</span> : null}
        </h2>
        {showRisk ? <RiskTag risk={d.risk} /> : null}
        {d.source === "auditor" ? <span className="tag">감사 반영</span> : null}
        {guide && !card ? <span className="tag">검토 안내 뒤에 더해진 결정</span> : null}
      </header>

      <dl className="origin">
        <div className="origin-row">
          <dt>{originWord(original)}</dt>
          <dd>
            <TreatMark method={original.method} />
            <GroundTag row={row} full />
            {original.method !== "keep" ? <span className="origin-rest num">{[original.shape ? SHAPE_LABEL[original.shape] : null, rangesText(original.ranges)].filter(Boolean).join(" · ")}</span> : null}
          </dd>
        </div>
        {changed.length ? (
          <div className="origin-row is-user">
            <dt>사용자 변경</dt>
            <dd>
              {methodChanged ? <TreatMark method={d.method} released={row.released} /> : null}
              {rest.length ? <strong className="num">{rest.join(" · ")}</strong> : null}
              <button type="button" className="btn btn-sm origin-undo" onClick={onReset}>
                <RotateCcw size={13} aria-hidden="true" />
                되돌리기
              </button>
            </dd>
          </div>
        ) : null}
      </dl>

      <Section label={SECTION_LABEL.why} className="judgment-why">
        {s ? (
          <GuideText lines={s.why} refs={refs} />
        ) : reqs.length ? (
          reqs.map((r) => (
            <p key={r.id} className="gline judgment-req">
              <span className="mono">{r.id}</span> {r.statement}
            </p>
          ))
        ) : (
          <p className="gline">{d.rationale}</p>
        )}
      </Section>

      {row.grounds.length ? (
        <Section label="근거" className="judgment-grounds" inline>
          <ul className="ground-list">
            {listed.map((g) => (
              <li key={g.key} className={cx("ground", `is-a${g.ref.authority ?? 3}`)} title={[g.ref.type, g.ref.dates].filter(Boolean).join(" · ") || undefined}>
                <span className="ground-rank">{AUTHORITY_WORD[g.ref.authority ?? 3]}</span>
                <span className="ground-name">
                  {g.mark ? <span className="ground-id mono">{g.mark}</span> : null}
                  {g.ref.label}
                </span>
              </li>
            ))}
            {others > 0 ? (
              <li className="ground-rest">
                <button type="button" className="link-button" onClick={openEveryGround}>
                  그 밖의 인용 자료 {others}건
                </button>
              </li>
            ) : null}
          </ul>
        </Section>
      ) : null}

      <section className="jsec is-inline treatment">
        <h3 className="jsec-title">처리</h3>
        <div className="treatment-controls">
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
              {SHAPES.map((shape) => (
                <option key={shape} value={shape}>
                  {SHAPE_LABEL[shape]}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="btn btn-sm btn-secondary" onClick={onSeek}>
            장면 보기
          </button>
        </div>
      </section>

      {METHODS.includes(d.method) ? null : (
        <p className="judgment-stored">
          저장된 처리 방식 &lsquo;{methodLabel(d.method)}&rsquo;은(는) 이제 고를 수 없습니다. {METHODS.map((m) => METHOD_LABEL[m]).join(" 또는 ")} 중에서 정해 주세요.
        </p>
      )}

      {d.ranges.length ? (
        <div className="judgment-ranges">
          <RangeEditor ranges={d.ranges} applied={d.method === "keep" ? undefined : applied} max={duration} disabled={d.method === "keep"} onChange={(ranges) => onPatch({ ranges })} />
        </div>
      ) : null}

      {weak ? (
        <div ref={impactRef} className={cx("change", `is-${weak.level}`)} role={weak.level === "strong" ? "alert" : "status"}>
          <div className="change-head">
            {weak.level === "strong" ? <ShieldAlert size={18} aria-hidden="true" /> : <Info size={16} aria-hidden="true" />}
            <strong className="change-title">{weakeningTitle(weak)}</strong>
            <button type="button" className="btn btn-sm change-undo" onClick={onReset}>
              <RotateCcw size={13} aria-hidden="true" />
              되돌리기
            </button>
          </div>
          <span className="change-label">{SECTION_LABEL.ifChanged}</span>
          {impact}
        </div>
      ) : added ? (
        <div ref={impactRef} className="change is-quiet" role="status">
          <span className="change-label">{SECTION_LABEL.ifChanged}</span>
          {impact}
        </div>
      ) : !s ? (
        // without a guide the plan's own sentence about a change is all there is to read before changing anything
        <Section label={SECTION_LABEL.ifChanged} className="judgment-effect">
          <p className="gline">{d.riskIfChanged}</p>
        </Section>
      ) : null}

      {s && guide ? (
        <Section label={SECTION_LABEL.check} className="judgment-check">
          <GuideText lines={s.check} refs={refs} empty={guide.empty.check} />
        </Section>
      ) : null}

      {values?.length ? (
        // every stretch a text line was read for, in time order; none is left out (a value read once may be the one
        // that matters). A value read by two pieces apart in time has two stretches, so the count is of distinct values.
        <Section label={`읽힌 값 ${new Set(values.map((v) => v.text)).size}개`} className="judgment-values">
          <ul className="value-list">
            {values.map((v) => (
              <li key={`${v.start}-${v.text}`}>
                <span className="value-text">&ldquo;{v.text}&rdquo;</span>{" "}
                <span className="muted small num">
                  {rangeText([v.start, v.end])} · {v.count}번 읽음
                </span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {siblings.length ? (
        <Section label="같은 판단의 다른 대상" className="judgment-siblings">
          <ul className="siblings">
            {siblings.map((other) => (
              <li key={other.d.id}>
                <button type="button" className="link-button" onClick={() => onSelect(other.d.id)}>
                  <span className="mono">{other.d.id}</span> {other.d.targetLabel}
                  {scopeWord(other.d) ? ` · ${scopeWord(other.d)}` : ""}
                </button>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {s && guide && card ? (
        <>
          <div className="jmores">
            <More label={SECTION_LABEL.exceptions}>
              <GuideText lines={s.exceptions} refs={refs} empty={guide.empty.exceptions} />
            </More>
            <More label={SECTION_LABEL.residual}>
              {card.cues.length ? (
                <p className="judgment-cues">
                  <span className="judgment-cues-label">분석가가 고려한 식별 단서</span> {card.cues.join(" · ")}
                </p>
              ) : null}
              <GuideText lines={s.residual} refs={refs} empty={guide.empty.residual} />
            </More>
            {s.alternatives.length ? (
              <More label={SECTION_LABEL.alternatives}>
                <GuideText lines={s.alternatives} refs={refs} />
              </More>
            ) : null}
            <More label={`근거 전체 ${card.evidence.length}건`} ref={everyGround}>
              <GuideEvidence ids={card.evidence} refs={refs} />
              {card.evidence.length ? <p className="judgment-collected">법령 · 판례 등 원문은 {guide.collectedOn}에 수집한 것입니다.</p> : null}
            </More>
          </div>
          <p className="judgment-note">{CARD_NOTE[card.status]}</p>
        </>
      ) : d.citations.length ? (
        <div className="jmores">
          <More label={`근거 전체 ${d.citations.length}건`} ref={everyGround}>
            <CitationList items={d.citations} />
          </More>
        </div>
      ) : null}

      <nav className="judgment-pager" aria-label="대상 이동">
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => onStep(-1)} disabled={position.index <= 0}>
          <ChevronUp size={15} aria-hidden="true" />
          이전 대상
        </button>
        <span className="num judgment-pager-count">
          {position.index < 0 ? "–" : position.index + 1} / {position.total}
        </span>
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => onStep(1)} disabled={position.index >= position.total - 1}>
          다음 대상
          <ChevronDown size={15} aria-hidden="true" />
        </button>
      </nav>
    </article>
  );
}

// The judgment of the selected target (design 46 §5.1), in the order a person decides in: what the analysis
// recommended and what the user changed, why, on what grounds, the controls, what a change means, what to check.
// The sentences are the review guide's own: nothing is written here.
import { type ReactNode, useEffect, useRef } from "react";
import { ChevronDown, ChevronUp, Info, RotateCcw, ShieldAlert } from "lucide-react";
import type { Decision, GuideCard, GuideLine, ReviewGuide, Shape } from "../api/contract";
import { METHOD_LABEL, SHAPE_LABEL, rangeText } from "../lib/format";
import { GuideEvidence, GuideText, NecessityTag, SECTION_LABEL, ifChangedFor } from "../service/guide";
import { CARD_NOTE, METHODS, METHOD_HINT, type Patch, RangeEditor, SHAPES, weakeningTitle } from "../service/stages/Review";
import { cx } from "../ui";
import { AUTHORITY_WORD } from "./ground";
import { GroundTag, type Row, TreatMark } from "./Lanes";
import type { LookId } from "./looks";

const sameRanges = (a: Decision["ranges"], b: Decision["ranges"]) => JSON.stringify(a) === JSON.stringify(b);
const rangesText = (ranges: Decision["ranges"]) => (ranges.length ? ranges.map(rangeText).join(", ") : "구간 없음");

/** what the review changed, field by field, in the words the controls use */
function changes(original: Decision, d: Decision): string[] {
  const out: string[] = [];
  if (original.method !== d.method) out.push(METHOD_LABEL[d.method]);
  if (d.method !== "keep" && (original.shape ?? "box") !== (d.shape ?? "box")) out.push(`형태 ${SHAPE_LABEL[d.shape ?? "box"]}`);
  if (d.method !== "keep" && !sameRanges(original.ranges, d.ranges)) out.push(`구간 ${rangesText(d.ranges)}`);
  return out;
}

/** `inline` puts the label in the column the "분석 권고" row uses, for a section that is one line of marks or controls */
function Section({ label, children, className, inline = false }: { label: string; children: ReactNode; className?: string; inline?: boolean }) {
  return (
    <section className={cx("dz-sec", inline && "is-inline", className)}>
      <h3 className="dz-sec-title">{label}</h3>
      <div className="dz-sec-body">{children}</div>
    </section>
  );
}

function More({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="dz-more">
      <summary>{label}</summary>
      <div className="dz-more-body">{children}</div>
    </details>
  );
}

interface Props {
  row: Row;
  card: GuideCard | undefined;
  guide: ReviewGuide | null;
  look: LookId;
  duration: number;
  /** the other decisions the same judgment covers */
  siblings: Row[];
  position: { index: number; total: number };
  onPatch: (p: Patch) => void;
  onReset: () => void;
  onSeek: () => void;
  onSelect: (id: string) => void;
  onStep: (by: 1 | -1) => void;
}

export function Detail({ row, card, guide, look, duration, siblings, position, onPatch, onReset, onSeek, onSelect, onStep }: Props) {
  const { d, original, weak } = row;
  const s = card?.sections;
  const refs = guide?.refs ?? {};
  const changed = changes(original, d);
  const added = !weak && original.method !== d.method;
  // shown beside the decision itself, so its own id is not repeated after the sentence
  const ifChanged: GuideLine[] = s ? ifChangedFor(s, d.id).map((line) => ({ ...line, refs: line.refs.filter((r) => r !== d.id) })) : [];
  const impact = ifChanged.length ? <GuideText lines={ifChanged} refs={refs} /> : <p className="gline">{d.riskIfChanged}</p>;
  const name = `method-${d.id}`;
  const methodChanged = original.method !== d.method;
  const rest = methodChanged ? changed.slice(1) : changed;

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
    <article className={cx("dz-detail", weak && `is-weakened-${weak.level}`)} data-decision={d.id} aria-labelledby="dz-detail-title">
      <header className="dz-detail-head">
        <span className="mono dz-detail-id">{d.id}</span>
        <h2 id="dz-detail-title" className="dz-detail-title">
          {d.targetLabel}
        </h2>
      </header>

      <dl className="dz-origin">
        <div className="dz-origin-row">
          <dt>분석 권고</dt>
          <dd>
            <TreatMark method={original.method} />
            {look === "b" ? <GroundTag row={row} full /> : <NecessityTag necessity={original.method === "keep" ? null : original.necessity} />}
            {original.method !== "keep" ? (
              <span className="dz-origin-rest num">
                {SHAPE_LABEL[original.shape ?? "box"]} · {rangesText(original.ranges)}
              </span>
            ) : null}
          </dd>
        </div>
        {changed.length ? (
          <div className="dz-origin-row is-user">
            <dt>사용자 수정</dt>
            <dd>
              {methodChanged ? <TreatMark method={d.method} released={row.released} /> : null}
              {rest.length ? <strong className="num">{rest.join(" · ")}</strong> : null}
              <button type="button" className="btn btn-sm btn-ghost dz-origin-undo" onClick={onReset}>
                <RotateCcw size={13} aria-hidden="true" />
                되돌리기
              </button>
            </dd>
          </div>
        ) : null}
      </dl>

      {s ? (
        <Section label={SECTION_LABEL.why} className="dz-why">
          <GuideText lines={s.why} refs={refs} />
        </Section>
      ) : (
        <Section label="근거" className="dz-why">
          <p className="gline">{d.rationale}</p>
        </Section>
      )}

      {row.grounds.length ? (
        <Section label="근거" className="dz-grounds" inline>
          <ul className="dz-ground-list">
            {row.grounds.map((g) => (
              <li key={g.id} className={cx("dz-ground", `is-a${g.ref.authority ?? 3}`)} title={[g.ref.type, g.ref.dates].filter(Boolean).join(" · ")}>
                <span className="dz-ground-rank">{AUTHORITY_WORD[g.ref.authority ?? 3]}</span>
                <span className="dz-ground-name">
                  <span className="dz-ground-id mono">{g.id}</span>
                  {g.ref.label}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      <section className="dz-sec is-inline dz-treatment">
        <h3 className="dz-sec-title">처리</h3>
        <div className="dz-controls">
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
      <div className="dz-ranges">
        <RangeEditor ranges={d.ranges} applied={undefined} max={duration} disabled={d.method === "keep"} onChange={(ranges) => onPatch({ ranges })} />
      </div>

      {weak ? (
        <div ref={impactRef} className={cx("dz-impact", `is-${weak.level}`)} role={weak.level === "strong" ? "alert" : "status"}>
          <div className="dz-impact-head">
            {weak.level === "strong" ? <ShieldAlert size={18} aria-hidden="true" /> : <Info size={16} aria-hidden="true" />}
            <strong>{weakeningTitle(weak)}</strong>
            <button type="button" className="btn btn-sm dz-impact-undo" onClick={onReset}>
              <RotateCcw size={13} aria-hidden="true" />
              되돌리기
            </button>
          </div>
          <span className="dz-impact-label">{SECTION_LABEL.ifChanged}</span>
          {impact}
        </div>
      ) : added ? (
        <div ref={impactRef} className="dz-impact is-quiet" role="status">
          <span className="dz-impact-label">{SECTION_LABEL.ifChanged}</span>
          {impact}
        </div>
      ) : null}

      {s && guide ? (
        <>
          <Section label={SECTION_LABEL.check}>
            <GuideText lines={s.check} refs={refs} empty={guide.empty.check} />
          </Section>
          {siblings.length ? (
            <Section label="같은 판단의 다른 대상">
              <ul className="dz-siblings">
                {siblings.map((other) => (
                  <li key={other.d.id}>
                    <button type="button" className="link-button" onClick={() => onSelect(other.d.id)}>
                      <span className="mono">{other.d.id}</span> {other.d.targetLabel}
                    </button>
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}
          <div className="dz-mores">
            <More label={SECTION_LABEL.exceptions}>
              <GuideText lines={s.exceptions} refs={refs} empty={guide.empty.exceptions} />
            </More>
            <More label={SECTION_LABEL.residual}>
              {card?.cues.length ? (
                <p className="dz-cues">
                  <span className="dz-cues-label">분석가가 고려한 식별 단서</span> {card.cues.join(" · ")}
                </p>
              ) : null}
              <GuideText lines={s.residual} refs={refs} empty={guide.empty.residual} />
            </More>
            {s.alternatives.length ? (
              <More label={SECTION_LABEL.alternatives}>
                <GuideText lines={s.alternatives} refs={refs} />
              </More>
            ) : null}
            {card ? (
              <More label={`근거 전체 ${card.evidence.length}건`}>
                <GuideEvidence ids={card.evidence} refs={refs} />
                {card.evidence.length ? <p className="dz-collected">법령 · 판례 등 원문은 {guide.collectedOn}에 수집한 것입니다.</p> : null}
              </More>
            ) : null}
          </div>
          {card ? <p className="dz-note">{CARD_NOTE[card.status]}</p> : null}
        </>
      ) : null}

      <nav className="dz-pager" aria-label="대상 이동">
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => onStep(-1)} disabled={position.index <= 0}>
          <ChevronUp size={15} aria-hidden="true" />
          이전 대상
        </button>
        <span className="num dz-pager-count">
          {position.index + 1} / {position.total}
        </span>
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => onStep(1)} disabled={position.index >= position.total - 1}>
          다음 대상
          <ChevronDown size={15} aria-hidden="true" />
        </button>
      </nav>
    </article>
  );
}

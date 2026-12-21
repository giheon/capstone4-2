import { Fragment, useState } from "react";
import { CircleAlert } from "lucide-react";
import type { GuideLine, GuideRef, GuideSections, Necessity, ReviewGuide } from "../api/contract";
import { cx } from "../ui";

/** The review guide (design 42): sentences a model wrote from the analyst's material, each ending in the ids it rests on. */

export const SECTION_LABEL: Record<keyof GuideSections, string> = {
  why: "판단 이유",
  exceptions: "반대 · 예외 사정",
  residual: "남는 식별 위험",
  ifChanged: "변경 영향",
  check: "확인 사항",
  alternatives: "다른 해석",
};

const REF_KIND: Record<GuideRef["kind"], string> = { decision: "처리 판단", analysis: "쟁점별 법적 분석", evidence: "법적 근거", answer: "사용자 답변", limit: "판단의 한계" };
const AUTHORITY: Record<number, string> = { 1: "규범", 2: "해석", 3: "참고" };
export const REF_LEGEND: [string, string][] = [["A", "쟁점별 분석"], ["D", "처리 판단"], ["E", "법적 근거"], ["L", "판단의 한계"], ["Q", "사용자 답변"]];

export function NecessityTag({ necessity }: { necessity?: Necessity | null }) {
  if (necessity === "required") return <span className="tag nec-required">법적으로 필요</span>;
  if (necessity === "recommended") return <span className="tag nec-recommended">권고</span>;
  return null;
}

function refText(id: string, ref: GuideRef | undefined): string {
  if (!ref) return id;
  if (ref.kind === "evidence") return [ref.label, ref.authority ? AUTHORITY[ref.authority] : "", ref.type ?? "", ref.dates ?? ""].filter(Boolean).join(" · ");
  if (ref.kind === "limit") return ref.label;
  return `${REF_KIND[ref.kind]} · ${ref.label}`;
}

type RefMark = { key: string; label: string; ids: string[] };
const REF_ID = /^([A-Z]+-?)(\d+)$/;

/** The ids of one sentence as marks: three or more consecutive ids of one kind (D-3, D-4, D-5 …) read as one range. */
export function refMarks(ids: string[]): RefMark[] {
  const order = new Map<string, number>();
  const parsed = ids.map((id) => {
    const m = REF_ID.exec(id);
    const kind = m ? m[1] : id;
    if (!order.has(kind)) order.set(kind, order.size);
    return { id, kind, n: m ? Number(m[2]) : Number.NaN };
  });
  const sorted = [...parsed].sort((a, b) => (order.get(a.kind) as number) - (order.get(b.kind) as number) || (Number.isNaN(a.n) || Number.isNaN(b.n) ? 0 : a.n - b.n));
  const runs: (typeof parsed)[] = [];
  for (const ref of sorted) {
    const run = runs[runs.length - 1];
    const last = run?.[run.length - 1];
    if (last && last.kind === ref.kind && !Number.isNaN(ref.n) && ref.n === last.n + 1) run.push(ref);
    else runs.push([ref]);
  }
  return runs.flatMap((run) =>
    run.length >= 3 ? [{ key: run.map((r) => r.id).join(","), label: `${run[0].id}–${run[run.length - 1].id}`, ids: run.map((r) => r.id) }] : run.map((r) => ({ key: r.id, label: r.id, ids: [r.id] })),
  );
}

/** Sentences with their reference marks. A mark opens, under its sentence, what it points to. */
export function GuideText({ lines, refs, empty, className }: { lines: GuideLine[]; refs: Record<string, GuideRef>; empty?: string; className?: string }) {
  const [open, setOpen] = useState<string | null>(null);
  if (lines.length === 0) return empty ? <p className={cx("gline is-empty", className)}>{empty}</p> : null;
  return (
    <div className={cx("gtext", className)}>
      {lines.map((line, i) => {
        const marks = refMarks(line.refs);
        const shown = marks.find((mark) => open === `${i}:${mark.key}`);
        return (
          <p key={i} className="gline">
            {line.text}
            {marks.length ? (
              <span className="grefs">
                {marks.map((mark) => {
                  const said = mark.ids.map((id) => `${id} ${refText(id, refs[id])}`).join(", ");
                  return (
                    <button
                      key={mark.key}
                      type="button"
                      className={cx("gref", shown === mark && "is-open")}
                      aria-expanded={shown === mark}
                      aria-label={`근거 ${mark.ids.length > 1 ? `${mark.label}, ` : ""}${said}`}
                      title={said}
                      onClick={() => setOpen(shown === mark ? null : `${i}:${mark.key}`)}
                    >
                      {mark.label}
                    </button>
                  );
                })}
              </span>
            ) : null}
            {shown ? (
              <span className="gref-note" role="note">
                {shown.ids.map((id) => (
                  <span key={id} className="gref-note-item">
                    <span className="mono">{id}</span> {refText(id, refs[id])}
                  </span>
                ))}
              </span>
            ) : null}
          </p>
        );
      })}
    </div>
  );
}

/** The case in a few sentences, and what to look at first across every card. */
export function GuideSummary({ guide, onCard, title = "이 사안의 판단" }: { guide: Pick<ReviewGuide, "summary" | "first" | "refs">; onCard?: (card: string) => void; title?: string }) {
  return (
    <section className="guide-summary" aria-labelledby="guide-summary-title">
      <h3 id="guide-summary-title" className="guide-summary-title">
        {title}
      </h3>
      <GuideText lines={guide.summary.lines} refs={guide.refs} className="guide-summary-text" />
      <p className="guide-hint">
        문장 끝의 표시를 누르면 그 문장이 기댄 자료가 보입니다.{" "}
        {REF_LEGEND.map(([key, label], i) => (
          <Fragment key={key}>
            {i ? " · " : null}
            <span className="guide-hint-item">
              <span className="mono">{key}</span> {label}
            </span>
          </Fragment>
        ))}
      </p>
      {guide.first.length ? (
        <div className="guide-first">
          <h4 className="guide-first-title">
            <CircleAlert size={14} aria-hidden="true" />
            우선 확인 사항
          </h4>
          <ul className="guide-first-list">
            {guide.first.map((line, i) => (
              <li key={i}>
                <GuideText lines={[line]} refs={guide.refs} />
                {line.card && onCard ? (
                  <button type="button" className="link-button guide-first-card" onClick={() => onCard(line.card as string)} aria-label={`판단 카드 ${line.card}로 이동`}>
                    판단 카드 {line.card}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

/** The documents a card rests on: what they are, how authoritative, and when they took effect or were decided. */
export function GuideEvidence({ ids, refs }: { ids: string[]; refs: Record<string, GuideRef> }) {
  if (ids.length === 0) return <p className="gline is-empty">이 판단에 연결된 법적 근거가 없습니다.</p>;
  return (
    <ul className="gevidence">
      {ids.map((id) => {
        const ref = refs[id];
        return (
          <li key={id}>
            <span className="mono gevidence-id">{id}</span>
            {ref?.authority ? <span className={`tag authority-${ref.authority}`}>{AUTHORITY[ref.authority]}</span> : null}
            <span className="gevidence-label">{ref?.label ?? id}</span>
            {ref?.dates ? <span className="gevidence-dates">{ref.dates}</span> : null}
          </li>
        );
      })}
    </ul>
  );
}

/** Lines of the "변경 영향" section about one decision; a sentence that names no decision applies to every one of the card. */
export function ifChangedFor(sections: GuideSections, decisionId: string): GuideLine[] {
  const named = sections.ifChanged.filter((line) => line.refs.includes(decisionId));
  return named.length ? named : sections.ifChanged.filter((line) => !line.refs.some((r) => /^D-\d+$/.test(r)));
}

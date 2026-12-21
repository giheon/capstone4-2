// "대상별 판단": one line per decision until its card is opened; opened, the card is the whole record — each decision
// from the first recommendation to the final treatment with who changed it, then the judgment in full. The line is
// drawn with the plan review's marks, so a treatment and its ground look the same on both screens.
import { type ReactNode, useLayoutEffect, useRef } from "react";
import type { GuideRef, GuideSections, ReportTarget } from "../../api/contract";
import { methodLabel } from "../../lib/format";
import { cx } from "../../ui";
import { GuideEvidence, GuideText, SECTION_LABEL } from "../guide";
import { GroundTag, TreatMark, hasGroundMark } from "../review/marks";
import { weakeningTitle } from "../review/model";
import { type Entry, changeWords } from "./model";

const SECTION_ORDER: (keyof GuideSections)[] = ["why", "exceptions", "residual", "ifChanged", "check", "alternatives"];
const STATUS_NOTE: Record<NonNullable<ReportTarget["status"]>, string> = {
  model: "설명: AI가 분석 결과를 바탕으로 작성",
  rewritten: "설명: AI가 분석 결과를 바탕으로 작성 (자동 점검 뒤 한 번 고쳐 씀)",
  rule: "설명: 점검을 통과하지 못해 분석의 글을 그대로 옮김",
};

/** which part of the target a decision is for, where two decisions of one card would read alike without it */
const scopeOf = (entry: Entry) => (entry.record.scope && !entry.record.target.includes(entry.record.scope) ? entry.record.scope : null);

/** the fold a decision's card is in, by the id the page can be sent to */
export const foldId = (entry: Pick<Entry, "card" | "id">) => `rt-${entry.card?.id ?? entry.id}`;

/**
 * One decision in a line: its number, the target (with the recommendation struck through when the final treatment
 * is another), the final treatment and the ground the recommendation rests on. What happened to a decision that
 * is not as recommended is said in words under it.
 */
function Line({ entry }: { entry: Entry }) {
  const { row, record, final } = entry;
  const scope = scopeOf(entry);
  const swapped = entry.hasFirst && row.original.method !== final.method;
  // the line says that something changed and who changed it; what exactly is in the change log and behind the line
  const notes = [...(entry.added ? ["감사에서 더한 결정"] : []), ...changeWords(entry), ...(entry.added ? [] : record.by)];
  return (
    <span className="rline" data-decision={entry.id}>
      <span className="mono rline-id">{entry.id}</span>
      <span className="rline-name">
        {record.target}
        {scope ? <span className="rline-scope"> · {scope}</span> : null}
        {swapped ? (
          <span className="rline-was">
            <span className="sr-only"> 최초 권고 </span>
            <s className="treat-was">{methodLabel(row.original.method)}</s>
          </span>
        ) : null}
      </span>
      <span className="rline-marks">
        <TreatMark method={final.method} released={row.released} />
        {hasGroundMark(row) ? <GroundTag row={row} /> : <span />}
      </span>
      {entry.weak || notes.length ? (
        <span className="rline-note">
          {entry.weak ? <span className={cx("rline-weak", entry.weak.level === "strong" && "is-strong")}>{weakeningTitle(entry.weak)}</span> : null}
          {notes.map((note) => (
            <span key={note}>{note}</span>
          ))}
        </span>
      ) : null}
    </span>
  );
}

function Pair({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** One decision's record, in the report's own words: first recommended, final, what changed and by whom, the audit. */
function Record({ entry, onShow }: { entry: Entry; onShow?: (entry: Entry) => void }) {
  const { record } = entry;
  const scope = scopeOf(entry);
  return (
    <div className="rrecord" data-decision={entry.id}>
      <div className="rrecord-head">
        <h4 className="rrecord-title">
          <span className="mono">{entry.id}</span> {record.target}
          {scope ? <span className="rline-scope"> · {scope}</span> : null}
        </h4>
        {onShow && entry.final.ranges.length ? (
          <button type="button" className="link-button rrecord-show" onClick={() => onShow(entry)}>
            장면 보기<span className="sr-only"> {entry.id}</span>
          </button>
        ) : null}
      </div>
      <dl className="kv">
        <dt>최초 권고</dt>
        <dd>{record.recommended ?? <span className="muted">{entry.added || record.added ? "없음 · 감사에서 더한 결정" : "기록 없음"}</span>}</dd>
        <dt>최종</dt>
        <dd>{record.final}</dd>
        <dt>변경</dt>
        <dd>
          {record.changes.length ? (
            <>
              {record.changes.map((change) => (
                <span key={change} className="rrecord-item">
                  {change}
                </span>
              ))}
              {record.by.length ? <span className="rrecord-by">{record.by.join(" · ")}</span> : null}
            </>
          ) : record.by.length ? (
            record.by.join(" · ")
          ) : (
            <span className="muted">없음</span>
          )}
        </dd>
        <dt>감사</dt>
        <dd>
          {record.audit.length ? (
            record.audit.map((line) => (
              <span key={line} className="rrecord-item">
                {line}
              </span>
            ))
          ) : (
            <span className="muted">없음</span>
          )}
        </dd>
      </dl>
    </div>
  );
}

interface CardProps {
  card: ReportTarget | null;
  entries: Entry[];
  refs: Record<string, GuideRef>;
  empty: Partial<Record<keyof GuideSections, string>>;
  open: boolean;
  onToggle: (id: string, open: boolean) => void;
  onShow?: (entry: Entry) => void;
}

/** One judgment card as a fold: the lines of its decisions are its head. */
function Card({ card, entries, refs, empty, open, onToggle, onShow }: CardProps) {
  const id = foldId(entries[0]);
  const sections = card?.sections ?? null;
  return (
    <li>
      <details className="rtarget" id={id} open={open} onToggle={(event) => onToggle(id, event.currentTarget.open)}>
        <summary>
          <span className="rtarget-lines">
            {entries.map((entry) => (
              <Line key={entry.id} entry={entry} />
            ))}
          </span>
        </summary>
        <div className="rtarget-body">
          {entries.map((entry) => (
            <Record key={entry.id} entry={entry} onShow={onShow} />
          ))}
          {card ? (
            <dl className="rtarget-sections">
              {sections ? (
                SECTION_ORDER.filter((key) => key !== "alternatives" || sections.alternatives.length).map((key) => (
                  <Pair key={key} label={SECTION_LABEL[key]}>
                    <GuideText lines={sections[key]} refs={refs} empty={empty[key] ?? "분석에서 기록하지 않았습니다."} />
                  </Pair>
                ))
              ) : card.reasons.length ? (
                <Pair label="판단 이유">
                  {card.reasons.map((reason, i) => (
                    <p key={i} className="gline">
                      {reason}
                    </p>
                  ))}
                </Pair>
              ) : null}
              {card.facts.length ? (
                <Pair label="확인된 사실관계">
                  <ul className="rtarget-facts">
                    {card.facts.map((fact) => (
                      <li key={fact.id}>
                        <span className="mono">{fact.id}</span> {fact.text}
                        {fact.relied ? <span className="tag rtarget-relied">분석이 기댄 사실</span> : null}
                      </li>
                    ))}
                  </ul>
                </Pair>
              ) : null}
              {card.cues.length ? <Pair label="분석가가 고려한 식별 단서">{card.cues.join(" · ")}</Pair> : null}
              {card.evidence.length ? (
                <Pair label="근거">
                  <GuideEvidence ids={card.evidence} refs={refs} />
                </Pair>
              ) : null}
            </dl>
          ) : null}
          {card?.status ? <p className={cx("jcard-note", card.status === "rule" && "is-rule")}>{STATUS_NOTE[card.status]}</p> : null}
        </div>
      </details>
    </li>
  );
}

interface TargetsProps {
  entries: Entry[];
  refs: Record<string, GuideRef>;
  empty: Partial<Record<keyof GuideSections, string>>;
  open: ReadonlySet<string>;
  onToggle: (id: string, open: boolean) => void;
  onAll: (ids: string[]) => void;
  onShow?: (entry: Entry) => void;
}

export function Targets({ entries, refs, empty, open, onToggle, onAll, onShow }: TargetsProps) {
  const list = useRef<HTMLOListElement>(null);
  // the cards, in the report's order: the decisions of one card stay together
  const cards: { card: ReportTarget | null; entries: Entry[] }[] = [];
  for (const entry of entries) {
    const last = cards[cards.length - 1];
    if (last && entry.card && last.card === entry.card) last.entries.push(entry);
    else cards.push({ card: entry.card, entries: [entry] });
  }
  const ids = cards.map((c) => foldId(c.entries[0]));
  const allOpen = ids.length > 0 && ids.every((id) => open.has(id));
  // the ground tags keep one column down the list, as wide as the widest of them: a tag is never broken to fit
  useLayoutEffect(() => {
    const el = list.current;
    if (!el) return;
    const fit = () => {
      let width = 0;
      for (const tag of el.querySelectorAll(".rline-marks > :nth-child(2)")) width = Math.max(width, Math.ceil(tag.getBoundingClientRect().width));
      el.style.setProperty("--rline-ground-w", `${width}px`);
    };
    fit();
    document.fonts.addEventListener("loadingdone", fit);
    return () => document.fonts.removeEventListener("loadingdone", fit);
  }, [entries]);
  return (
    <section id="r-targets" className="result-section report-targets" aria-labelledby="r-targets-title">
      <div className="rsec-head">
        <h3 id="r-targets-title" className="section-title">
          대상별 판단
        </h3>
        <button type="button" className="btn btn-sm btn-secondary" onClick={() => onAll(allOpen ? [] : ids)}>
          {allOpen ? "모두 접기" : "모두 펼치기"}
        </button>
      </div>
      <p className="rsec-lead">결정마다 한 줄입니다. 줄을 누르면 처음 권고한 처리부터 사용자 변경 · 감사를 거친 최종 처리까지의 기록과 판단 전문이 열립니다.</p>
      <ol className="rtargets" ref={list}>
        {cards.map(({ card, entries: mine }) => {
          const id = foldId(mine[0]);
          return <Card key={id} card={card} entries={mine} refs={refs} empty={empty} open={open.has(id)} onToggle={onToggle} onShow={onShow} />;
        })}
      </ol>
    </section>
  );
}

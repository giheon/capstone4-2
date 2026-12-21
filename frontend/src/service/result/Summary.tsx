// The three summaries of the result, kept apart (design 46 §14.13). The review guide's summary is written once,
// at the analysis: a change made in the review or an audit recommendation applied after it does not rewrite it. So
// the final state is counted here by rule from the final decisions, what changed is listed from the report's own
// record of each decision, and the guide's summary is shown as what it is: the analysis' words before the review.
import { Fragment } from "react";
import { CircleAlert, Info, ShieldAlert } from "lucide-react";
import type { Report } from "../../api/contract";
import { cx } from "../../ui";
import { GuideText, REF_LEGEND } from "../guide";
import { groupMask, kindCounts, weakeningTitle } from "../review/model";
import { Section, VerdictCounts } from "./Sections";
import { type Entry, type Final, ORIGIN_WORD, sinceFirst, stamp } from "./model";

const scopeOf = (entry: Entry) => (entry.record.scope && !entry.record.target.includes(entry.record.scope) ? ` · ${entry.record.scope}` : "");

/** the masks of the first recommendation that the output lacks or has for a shorter time, one group */
function Weakened({ entries, strong, onOpen }: { entries: Entry[]; strong: boolean; onOpen: (entry: Entry) => void }) {
  const weaks = entries.flatMap((entry) => (entry.weak ? [entry.weak] : []));
  const kinds = new Set(weaks.map((weak) => weak.kind));
  const seen = kinds.size > 1 ? "출력 영상에서 해제한 대상과 줄인 구간은 모자이크 없이 보입니다." : kinds.has("released") ? "출력 영상에서 이 대상은 모자이크 없이 보입니다." : "출력 영상에서 줄인 구간은 모자이크 없이 보입니다.";
  const judged = !strong ? "분석이 법적으로 필요한 처리로 판단하지 않은 권고입니다." : weaks.every((weak) => weak.necessity === "required") ? "분석이 법적으로 필요하다고 판단한 처리입니다." : "분석이 모자이크하기로 정한 처리입니다.";
  return (
    <div className={cx("notice", strong ? "tone-err" : "rweak-light", "rweak")}>
      {strong ? <ShieldAlert size={18} aria-hidden="true" /> : <Info size={18} aria-hidden="true" />}
      <div className="notice-body">
        <strong className="notice-title">
          {groupMask(weaks)} {kindCounts(weaks)}
        </strong>
        <p className="rweak-said">
          {judged} {seen}
        </p>
        <ul className="rweak-list">
          {entries.map((entry) => (
            <li key={entry.id}>
              <span className="mono rweak-id">{entry.id}</span>
              <span className="rweak-target">
                {entry.record.target}
                {scopeOf(entry)}
              </span>
              <span className="rweak-change num">{entry.weak?.kind === "released" ? "모자이크 → 유지" : `구간 ${entry.weak?.lost.toFixed(1)}초 축소`}</span>
              <button type="button" className="link-button rweak-open" onClick={() => onOpen(entry)}>
                판단 보기<span className="sr-only"> {entry.id}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** The output as it is: counted from the final decisions, by rule. Nothing here is a sentence a model wrote. */
export function FinalSummary({ final, onOpen }: { final: Final; onOpen: (entry: Entry) => void }) {
  const audit = final.audit;
  const advice = audit ? [audit.applied ? `적용 ${audit.applied}건` : "", audit.declined ? `위험 수용 ${audit.declined}건` : "", audit.open ? `미결 ${audit.open}건` : ""].filter(Boolean).join(" · ") : "";
  return (
    <Section id="r-final" title="최종 처리 요약" lead="검토와 감사를 거쳐 출력 영상에 적용한 최종 결정을 센 값입니다.">
      {final.strong.length ? <Weakened entries={final.strong} strong onOpen={onOpen} /> : null}
      <dl className="kv rfinal-counts">
        <dt>모자이크</dt>
        <dd>
          <strong className="num">{final.masks}건</strong>
          {final.origins.length ? ` (${final.origins.map(([origin, n]) => `${ORIGIN_WORD[origin]} ${n}`).join(" · ")})` : ""}
        </dd>
        <dt>유지</dt>
        <dd>
          <strong className="num">{final.keeps}건</strong>
        </dd>
        <dt>감사 권고</dt>
        <dd>{advice || <span className="muted">없음</span>}</dd>
        <dt>출력 검증</dt>
        <dd>
          <VerdictCounts checks={final.checks} />
        </dd>
      </dl>
      {final.light.length ? <Weakened entries={final.light} strong={false} onOpen={onOpen} /> : null}
    </Section>
  );
}

/** What is not as first recommended, decision by decision, in the report's own words, with who changed it. */
export function ChangeLog({ entries, onOpen }: { entries: Entry[]; onOpen: (entry: Entry) => void }) {
  const changed = entries.filter((entry) => entry.changed);
  const since = sinceFirst(entries);
  const lead = !since.known
    ? "최초 권고를 따로 남기지 않은 보고서입니다. 달라진 결정은 아래 기록에서 볼 수 있습니다."
    : changed.length === 0
      ? "없음. 최초 권고를 그대로 적용했습니다."
      : [since.changed ? `최초 권고와 달라진 결정 ${since.changed}건` : "", since.added ? `감사에서 더한 결정 ${since.added}건` : ""].filter(Boolean).join(", ") + "입니다.";
  return (
    <Section id="r-changes" title="변경 내역" lead={lead}>
      {changed.length ? (
        <ol className="dlist rchanges">
          {changed.map((entry) => (
            <li key={entry.id} data-decision={entry.id}>
              <div className="dlist-main">
                <p className="rchange-head">
                  <span className="mono rchange-id">{entry.id}</span>
                  <strong>
                    {entry.record.target}
                    {scopeOf(entry)}
                  </strong>
                </p>
                <p className="rchange-what">
                  {entry.weak ? (
                    <span className={cx("rline-weak", entry.weak.level === "strong" && "is-strong")}>
                      {entry.weak.level === "strong" ? <ShieldAlert size={14} aria-hidden="true" /> : null}
                      {weakeningTitle(entry.weak)}
                    </span>
                  ) : null}
                  {entry.added ? <span>감사에서 더한 결정 · {entry.record.final}</span> : null}
                  {entry.record.changes.map((change) => (
                    <span key={change}>{change}</span>
                  ))}
                </p>
                {entry.record.by.length || entry.record.audit.length ? (
                  <p className="rchange-who">
                    {entry.record.by.length ? <span>{entry.record.by.join(" · ")}</span> : null}
                    {entry.record.audit.map((line) => (
                      <span key={line}>{line}</span>
                    ))}
                  </p>
                ) : null}
              </div>
              <button type="button" className="link-button dlist-end" onClick={() => onOpen(entry)}>
                판단 보기<span className="sr-only"> {entry.id}</span>
              </button>
            </li>
          ))}
        </ol>
      ) : null}
    </Section>
  );
}

/** The analysis' own summary, as it was written before the review, under a note that says so. */
export function FirstSummary({ guide, entries, onCard }: { guide: NonNullable<Report["guide"]>; entries: Entry[]; onCard: (card: string) => void }) {
  const since = sinceFirst(entries);
  const written = stamp(guide.basis?.createdAt);
  const after =
    since.changed && since.added
      ? `그 뒤 결정 ${since.changed}건이 바뀌고 ${since.added}건이 더해졌지만 이 글은 다시 쓰지 않았습니다.`
      : since.changed
        ? `그 뒤 결정 ${since.changed}건이 바뀌었지만 이 글은 다시 쓰지 않았습니다.`
        : since.added
          ? `그 뒤 결정 ${since.added}건이 더해졌지만 이 글은 다시 쓰지 않았습니다.`
          : "그 뒤 바뀌거나 더해진 결정은 없습니다.";
  return (
    <Section id="r-first" title="최초 분석 요약">
      <p className="rorigin">
        <Info size={15} aria-hidden="true" />
        <span>
          분석이 검토 전에 쓴 요약입니다{written ? ` (${written} 작성)` : ""}. {after}
          {since.changed || since.added ? (
            <>
              {" "}
              최종 상태는 <a href="#r-final">최종 처리 요약</a>과 <a href="#r-changes">변경 내역</a>에 있습니다.
            </>
          ) : null}
        </span>
      </p>
      <GuideText lines={guide.summary.lines} refs={guide.refs} className="rfirst-text" />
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
        <div className="rfirst-checks">
          <h4 className="rfirst-checks-title">
            <CircleAlert size={14} aria-hidden="true" />
            우선 확인 사항
          </h4>
          <ul className="dlist">
            {guide.first.map((line, i) => (
              <li key={i}>
                <div className="dlist-main">
                  <GuideText lines={[line]} refs={guide.refs} />
                </div>
                {line.card ? (
                  <button type="button" className="link-button dlist-end" onClick={() => onCard(line.card as string)}>
                    판단 보기<span className="sr-only"> {line.card}</span>
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Section>
  );
}

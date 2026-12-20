import { AlertTriangle, Check, Circle, CircleAlert } from "lucide-react";
import type { Activity, CaseDetail, Fact } from "../api/contract";
import { seconds } from "../lib/format";
import { FactOrigin, cx } from "../ui";

/**
 * The mark of a line of the log, in the work bar's vocabulary: a check for something finished, the alert circle
 * for something that waits for the user, a triangle for a warning, a small ring for a plain report. Four forms, so
 * a line's kind is told without its colour.
 */
function FeedMark({ tone }: { tone: Activity["tone"] }) {
  if (tone === "done") return <Check size={14} strokeWidth={2.75} aria-hidden="true" className="feed-icon" />;
  if (tone === "wait") return <CircleAlert size={14} strokeWidth={2.25} aria-hidden="true" className="feed-icon" />;
  if (tone === "warn") return <AlertTriangle size={14} strokeWidth={2.25} aria-hidden="true" className="feed-icon" />;
  return <Circle size={8} strokeWidth={3} aria-hidden="true" className="feed-icon" />;
}

/** 진행 기록: the lines a run has reported, newest first; `t` is how long after the run's start a line came */
export function ActivityFeed({ items, limit = 12 }: { items: Activity[]; limit?: number }) {
  const shown = [...items].reverse().slice(0, limit);
  if (shown.length === 0) return <p className="muted">작업을 시작하는 중입니다.</p>;
  return (
    <ol className="dlist feed" aria-label="진행 기록" aria-live="polite">
      {shown.map((item, i) => {
        const after = seconds(Math.floor(item.t / 1000));
        return (
          <li key={item.seq} className={cx("feed-item", `tone-${item.tone}`, i === 0 && "is-latest")}>
            <FeedMark tone={item.tone} />
            <span className="feed-text">{item.text}</span>
            <span className="feed-time num" title={`작업 시작 후 ${after}`}>
              {after}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function FoundSummary({ c }: { c: CaseDetail }) {
  const p = c.perception;
  return (
    <section className="side-block found" aria-labelledby="found-title">
      <h2 id="found-title" className="side-title">
        영상 분석 결과
      </h2>
      {p ? (
        <dl className="found-grid">
          <div>
            <dt>사람</dt>
            <dd className="num">{p.people}</dd>
          </div>
          <div>
            <dt>번호판</dt>
            <dd className="num">{p.plates}</dd>
          </div>
          <div>
            <dt>글자</dt>
            <dd className="num">{p.texts}</dd>
          </div>
          <div>
            <dt>장면</dt>
            <dd className="num">{p.scenes}</dd>
          </div>
        </dl>
      ) : (
        <p className="muted small">영상을 분석하면 여기에 정리됩니다.</p>
      )}
    </section>
  );
}

/** what the user has answered so far; nothing read off the video is listed here (that is the "found" summary) */
export function FactsList({ facts, title = "사용자 답변" }: { facts: Fact[]; title?: string }) {
  if (facts.length === 0) return null;
  return (
    <section className="side-block" aria-label={title}>
      <h2 className="side-title">{title}</h2>
      <ul className="facts">
        {facts.map((f) => (
          <li key={f.key} className="fact">
            <span className="fact-label">{f.label}</span>
            <span className="fact-value">{f.valueLabel}</span>
            <FactOrigin fact={f} />
          </li>
        ))}
      </ul>
    </section>
  );
}

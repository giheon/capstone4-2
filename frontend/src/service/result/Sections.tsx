// The sections of the result after the judgments, in the order of the report: the masks by necessity, what may
// still identify someone, the limits, the audit's advice, the legal questions, the checks of the output, the script,
// the record, the notices and the documents cited. The words are the report's; nothing is written again here.
import { type ReactNode, useState } from "react";
import type { Report, ReportIssue, VerificationRow } from "../../api/contract";
import { rangeText } from "../../lib/format";
import { CitationList, cx } from "../../ui";
import { HEAD_ROWS, foldsAt, historyLine, measureLine } from "./model";

/** a section of the document: the contents point to its id */
export function Section({ id, title, lead, className, children }: { id: string; title: string; lead?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section id={id} className={cx("result-section", className)} aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className="section-title">
        {title}
      </h3>
      {lead ? <p className="rsec-lead">{lead}</p> : null}
      {children}
    </section>
  );
}

/** A long list as its head and a way to the rest: what is shown, and the button under it (none when the list is shown whole). */
function useHead<T>(rows: T[], unit: string): [T[], ReactNode] {
  const [all, setAll] = useState(false);
  if (!foldsAt(rows.length)) return [rows, null];
  return [
    all ? rows : rows.slice(0, HEAD_ROWS),
    <button key="more" type="button" className="btn btn-sm btn-secondary rmore" onClick={() => setAll(!all)}>
      {all ? `처음 ${HEAD_ROWS}${unit}만 보기` : `전체 보기 (${rows.length}${unit})`}
    </button>,
  ];
}

function MeasureList({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="measure">
      <h4 className="measure-title">
        {title} <span className="num muted">{items.length}</span>
      </h4>
      {items.length ? (
        <ul className="report-list">
          {items.map((line, i) => (
            <li key={i}>{measureLine(line)}</li>
          ))}
        </ul>
      ) : (
        <p className="muted small">없음</p>
      )}
    </div>
  );
}

export function Measures({ measures }: { measures: NonNullable<Report["measures"]> }) {
  return (
    <Section id="r-measures" title="법적으로 필요한 처리 · 권고하는 처리">
      <div className="measures">
        <MeasureList title="법적으로 필요한 처리" items={measures.required} />
        <MeasureList title="권고하는 처리" items={measures.recommended} />
      </div>
    </Section>
  );
}

export function Residual({ lines }: { lines: string[] }) {
  return (
    <Section id="r-residual" title="남는 식별 위험">
      <ul className="report-list">
        {lines.map((line, i) => (
          <li key={i}>{line}</li>
        ))}
      </ul>
    </Section>
  );
}

export function Limits({ limits }: { limits: NonNullable<Report["limits"]> }) {
  return (
    <Section id="r-limits" title="판단의 한계">
      <ul className="report-list">
        {limits.map((limit) => (
          <li key={limit.id}>
            <span className="mono">{limit.id}</span> <strong>{limit.kind}</strong> {limit.item}
            {limit.why ? <span className="muted"> · 이유: {limit.why}</span> : null}
            {limit.about.length ? <span className="muted"> · 대상: {limit.about.join(", ")}</span> : null}
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function AuditAdvice({ audit }: { audit: NonNullable<Report["audit"]> }) {
  return (
    <Section id="r-audit" title="감사 권고">
      <ul className="report-list">
        {audit.map((a) => (
          <li key={a.id}>
            <span className="mono">{a.id}</span> {a.target ? `${a.target} · ` : ""}
            {a.title} <span className="tag">{a.status}</span>
            {a.recommendation ? <span className="muted"> · 권고: {a.recommendation}</span> : null}
            {a.reason ? <span className="muted"> · 사유: {a.reason}</span> : null}
          </li>
        ))}
      </ul>
    </Section>
  );
}

const ANSWER_LABEL: Record<NonNullable<ReportIssue["answer"]>, string> = { applies: "그렇다", not_applies: "아니다", uncertain: "정하지 못함", settled: "판단함" };
const LIMIT_LABEL = { uncertainty: "해소하지 못한 불확실성", assumption: "판단에 사용한 가정", other: "판단의 한계" } as const;

/** The legal analysis, one legal question at a time: the question and its answer are the line, the rest is behind it. */
export function Issues({ issues, source }: { issues: ReportIssue[]; source: boolean }) {
  return (
    <Section
      id="r-issues"
      title="쟁점별 분석"
      lead={
        source
          ? "대상별 판단의 설명이 기댄 분석가의 기록을 고치지 않고 싣습니다. 처리를 바꾸지 않는 질문도 함께 적었습니다. 질문을 누르면 이유와 근거가 열립니다."
          : "이 영상에 대해 따진 법적 질문과 답입니다. 처리를 바꾸지 않는 질문도 사안을 설명하려고 함께 적었습니다. 질문을 누르면 이유와 근거가 열립니다."
      }
    >
      <ol className="legal-issues">
        {issues.map((issue) => (
          <li key={issue.id}>
            <details className="legal-issue">
              <summary className="legal-issue-head">
                <span className="mono legal-issue-id">{issue.id}</span>
                <h4 className="legal-issue-question">{issue.question}</h4>
                {issue.conclusion === undefined && issue.answer ? (
                  <span className={cx("tag", "legal-issue-answer", issue.answer === "uncertain" && "is-open")}>{ANSWER_LABEL[issue.answer]}</span>
                ) : issue.answer === "uncertain" ? (
                  <span className="tag legal-issue-answer is-open">남은 불확실성 있음</span>
                ) : null}
              </summary>
              <div className="legal-issue-body">
                {issue.conclusion !== undefined ? <p className="legal-issue-conclusion">{issue.conclusion}</p> : null}
                <p className="legal-issue-reasoning">{issue.reasoning}</p>
                <dl className="legal-issue-meta">
                  {issue.facts.length ? (
                    <div>
                      <dt>기댄 사실</dt>
                      <dd>
                        <ul className="legal-issue-facts">
                          {/* two facts of one question can read the same: the place in the list is the key */}
                          {issue.facts.map((fact, i) => (
                            <li key={i}>{fact}</li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                  ) : null}
                  <div>
                    <dt>근거</dt>
                    <dd>
                      <CitationList items={issue.citations} showUse empty="이 판단에 든 근거가 없습니다." />
                    </dd>
                  </div>
                  {issue.limits?.length ? (
                    <div>
                      <dt>남은 한계</dt>
                      <dd>
                        <ul className="legal-issue-facts">
                          {issue.limits.map((limit, i) => (
                            <li key={i}>
                              {LIMIT_LABEL[limit.kind] ?? "판단의 한계"}: {limit.item} <span className="muted">(이유: {limit.why})</span>
                            </li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                  ) : null}
                  <div>
                    <dt>기댄 결정</dt>
                    <dd>{issue.decisions.length ? issue.decisions.map((d) => `${d.target}: ${d.treatment}`).join(", ") : <span className="muted">없음 · 사안의 설명</span>}</dd>
                  </div>
                </dl>
              </div>
            </details>
          </li>
        ))}
      </ol>
    </Section>
  );
}

const VERDICT_WORD: Record<VerificationRow["verdict"], string> = { pass: "통과", warn: "경고", fail: "실패", info: "참고" };

/** a count of checks by verdict, as the marks the table uses: "통과 8" "경고 1" */
export function VerdictCounts({ checks }: { checks: Record<VerificationRow["verdict"], number> }) {
  const order: VerificationRow["verdict"][] = ["fail", "warn", "pass", "info"];
  if (order.every((verdict) => checks[verdict] === 0)) return <span className="muted">기록 없음</span>;
  return (
    <span className="verdict-counts">
      {order
        .filter((verdict) => checks[verdict] > 0)
        .map((verdict, i) => (
          <span key={verdict} className={cx("verdict", `verdict-${verdict}`)}>
            {/* read aloud as a list ("통과 8, 참고 1"); the gap between the marks says it on screen */}
            {i ? <span className="sr-only">, </span> : null}
            {VERDICT_WORD[verdict]} {checks[verdict]}
          </span>
        ))}
    </span>
  );
}

/** The checks of the output against the original. Never folded: a check that warned or failed must not be behind a button. */
export function Verification({ rows, real }: { rows: VerificationRow[]; real: boolean }) {
  const unchecked = rows.some((row) => row.check.startsWith("모자이크한 대상의 노출") && row.output.startsWith("실시 안 함"));
  return (
    <Section
      id="r-verify"
      title="출력 검증"
      lead={
        unchecked
          ? "이 설정에서는 출력에서 모자이크한 대상을 다시 찾는 검사를 하지 않았습니다. 추적이 놓친 자리에 대상이 보이는지는 확인하지 않았습니다."
          : undefined
      }
    >
      <div className="table-wrap">
        <table className="table rverify">
          <thead>
            <tr>
              <th scope="col">항목</th>
              <th scope="col">원본</th>
              <th scope="col">출력</th>
              <th scope="col">판정</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.check} className={cx(row.verdict === "fail" && "is-failed", row.verdict === "warn" && "is-warned")}>
                <th scope="row" className="row-head">
                  {row.check}
                </th>
                <td className="mono">{row.original}</td>
                <td className="mono">
                  {row.output}
                  {row.note ? <span className="cell-note">{row.note}</span> : null}
                </td>
                <td>
                  <span className={cx("verdict", `verdict-${row.verdict}`)}>{VERDICT_WORD[row.verdict]}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="rsec-foot">
        {real ? "출력 파일을 원본과 비교해 잰 값입니다. 하나라도 실패하면 작업을 완료로 표시하지 않습니다. 경고는 완료로 표시하되 이 표에 남깁니다." : "수치는 모의 실행의 예시 값입니다."}
      </p>
    </Section>
  );
}

/** The video second by second. A time moves the output picture, which is brought to the screen when it is not on it. */
export function Script({ rows, onShow }: { rows: Report["script"]; onShow: (start: number, end: number) => void }) {
  const [shown, more] = useHead(rows, "행");
  return (
    <Section id="r-script" title="초 단위 스크립트" lead="구간을 누르면 출력 영상이 그 장면으로 갑니다.">
      <div className="table-wrap">
        <table className="table script">
          <thead>
            <tr>
              <th scope="col">구간</th>
              <th scope="col">장면</th>
              <th scope="col">대상</th>
              <th scope="col">처리</th>
              <th scope="col">근거</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={i}>
                <td className="mono nowrap">
                  <button type="button" className="link-button" onClick={() => onShow(row.start, row.end)}>
                    {rangeText([row.start, row.end])}
                  </button>
                </td>
                <td>{row.scene}</td>
                <td>{row.target}</td>
                <td className="nowrap">{row.treatment}</td>
                <td className="muted">{row.basis}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {more}
    </Section>
  );
}

export function History({ lines }: { lines: string[] }) {
  const [shown, more] = useHead(lines, "건");
  return (
    <Section id="r-history" title="질문 · 수정 · 감사 기록">
      {lines.length ? (
        <ul className="history">
          {shown.map((line, i) => (
            <li key={i}>{historyLine(line)}</li>
          ))}
        </ul>
      ) : (
        <p className="muted small">기록이 없습니다.</p>
      )}
      {more}
    </Section>
  );
}

export function Notices({ lines }: { lines: string[] }) {
  return (
    <Section id="r-notices" title="알아 둘 점">
      {lines.length ? (
        <ul className="notices">
          {lines.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      ) : (
        <p className="muted small">알아 둘 점이 없습니다.</p>
      )}
    </Section>
  );
}

export function Citations({ items }: { items: Report["citations"] }) {
  const [shown, more] = useHead(items, "건");
  return (
    <Section id="r-citations" title="인용한 근거">
      <CitationList items={shown} empty="인용한 근거가 없습니다." />
      {more}
    </Section>
  );
}

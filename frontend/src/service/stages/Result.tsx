import { useState, type ReactNode } from "react";
import { Download, FileJson, FileText } from "lucide-react";
import type { CaseDetail, GuideRef, GuideSections, Report, ReportIssue, ReportTarget, VerificationRow } from "../../api/contract";
import { api } from "../../api/client";
import { bytes, rangeText, seconds, usd } from "../../lib/format";
import { CitationList, ErrorState, cx } from "../../ui";
import { GuideEvidence, GuideSummary, GuideText, NecessityTag, SECTION_LABEL } from "../guide";
import { CasePlayer, caseDuration } from "../media";

const ANSWER_LABEL: Record<NonNullable<ReportIssue["answer"]>, string> = { applies: "그렇다", not_applies: "아니다", uncertain: "정하지 못함", settled: "판단함" };
const LIMIT_LABEL = { uncertainty: "해소하지 못한 불확실성", assumption: "판단에 사용한 가정", other: "판단의 한계" } as const;

/** The legal analysis, one legal question at a time: what was asked, the answer, why, and what rests on it. */
function IssueSections({ issues, source = false }: { issues: ReportIssue[]; source?: boolean }) {
  return (
    <section className="result-section" aria-labelledby="issues-title">
      <h3 id="issues-title" className="section-title">
        쟁점별 분석
      </h3>
      <p className="muted small">
        {source
          ? "위 대상별 판단의 설명이 기댄 분석가의 기록을 고치지 않고 싣습니다. 처리를 바꾸지 않는 질문도 함께 적었습니다."
          : "이 영상에 대해 따진 법적 질문과 답입니다. 처리를 바꾸지 않는 질문도 사안을 설명하려고 함께 적었습니다."}
      </p>
      <ol className="legal-issues">
        {issues.map((issue) => (
          <li key={issue.id} className="legal-issue">
            <div className="legal-issue-head">
              <span className="mono legal-issue-id">{issue.id}</span>
              <h4 className="legal-issue-question">{issue.question}</h4>
              {issue.conclusion === undefined && issue.answer ? (
                <span className={cx("tag", "legal-issue-answer", issue.answer === "uncertain" && "is-open")}>{ANSWER_LABEL[issue.answer]}</span>
              ) : issue.answer === "uncertain" ? (
                <span className="tag legal-issue-answer is-open">남은 불확실성 있음</span>
              ) : null}
            </div>
            {issue.conclusion !== undefined ? <p className="legal-issue-conclusion">{issue.conclusion}</p> : null}
            <p className="legal-issue-reasoning">{issue.reasoning}</p>
            <dl className="legal-issue-meta">
              {issue.facts.length ? (
                <div>
                  <dt>기댄 사실</dt>
                  <dd>
                    <ul className="legal-issue-facts">
                      {issue.facts.map((f) => (
                        <li key={f}>{f}</li>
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
                      {issue.limits.map((limit) => (
                        <li key={limit.item}>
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
          </li>
        ))}
      </ol>
    </section>
  );
}

const SECTION_ORDER: (keyof GuideSections)[] = ["why", "exceptions", "residual", "ifChanged", "check", "alternatives"];
const STATUS_NOTE: Record<NonNullable<ReportTarget["status"]>, string> = {
  model: "설명: AI가 분석 결과를 바탕으로 작성",
  rewritten: "설명: AI가 분석 결과를 바탕으로 작성 (자동 점검 뒤 한 번 고쳐 씀)",
  rule: "설명: 점검을 통과하지 못해 분석의 글을 그대로 옮김",
};
const KIND_LABEL: Record<ReportTarget["kind"], string> = { mask: "모자이크", keep: "유지", added: "감사가 더한 처리" };

/** One judgment card, as a record: each decision from first recommended to final, then the explanation in full. */
function TargetSection({ target, refs, empty }: { target: ReportTarget; refs: Record<string, GuideRef>; empty: Partial<Record<keyof GuideSections, string>> }) {
  const titleId = `rtarget-${target.id}`;
  // what the target is in the end: a masked target the review left as it is reads as kept
  const kind = target.kind === "mask" && target.rows.every((row) => row.final === "유지") ? "keep" : target.kind;
  return (
    <li className="rtarget" aria-labelledby={titleId}>
      <div className="rtarget-head">
        <span className="mono rtarget-id">{target.id}</span>
        <h4 id={titleId} className="rtarget-title">
          {target.labels.join(" · ")}
        </h4>
        <span className={cx("jcard-kind", `is-${kind}`)}>{KIND_LABEL[kind]}</span>
      </div>
      <div className="table-wrap">
        <table className="table rtarget-table">
          <thead>
            <tr>
              <th scope="col">결정</th>
              <th scope="col">최초 권고</th>
              <th scope="col">최종</th>
              <th scope="col">변경</th>
              <th scope="col">감사</th>
            </tr>
          </thead>
          <tbody>
            {target.rows.map((row) => (
              <tr key={row.decision}>
                <th scope="row" className="row-head">
                  <span className="mono">{row.decision}</span> {row.target}
                  {row.scope && !(row.final.startsWith("유지") && (row.recommended ?? "유지").startsWith("유지")) ? <span className="muted"> · {row.scope}</span> : null}
                </th>
                <td>{row.recommended ?? <span className="muted">{row.added ? "감사에서 더함" : "없음"}</span>}</td>
                <td>
                  {row.final} <NecessityTag necessity={row.final === "유지" ? null : row.necessity} />
                </td>
                <td>
                  {row.changes.length ? (
                    <>
                      {row.changes.join(", ")}
                      {row.by.length ? <span className="cell-note">{row.by.join(" · ")}</span> : null}
                    </>
                  ) : (
                    <span className="muted">그대로</span>
                  )}
                </td>
                <td>{row.audit.length ? row.audit.map((a) => <span key={a} className="rtarget-audit">{a}</span>) : <span className="muted">없음</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="rtarget-sections">
        {target.sections ? (
          SECTION_ORDER.filter((k) => k !== "alternatives" || target.sections?.alternatives.length).map((k) => (
            <Row key={k} label={SECTION_LABEL[k]}>
              <GuideText lines={(target.sections as GuideSections)[k]} refs={refs} empty={empty[k] ?? "분석에서 기록하지 않았습니다."} />
            </Row>
          ))
        ) : target.reasons.length ? (
          <Row label="판단 이유">
            {target.reasons.map((r) => (
              <p key={r} className="gline">
                {r}
              </p>
            ))}
          </Row>
        ) : null}
        {target.facts.length ? (
          <Row label="확인된 사실관계">
            <ul className="rtarget-facts">
              {target.facts.map((f) => (
                <li key={f.id}>
                  <span className="mono">{f.id}</span> {f.text}
                  {f.relied ? <span className="tag rtarget-relied">분석이 기댄 사실</span> : null}
                </li>
              ))}
            </ul>
          </Row>
        ) : null}
        {target.cues.length ? <Row label="분석가가 고려한 식별 단서">{target.cues.join(" · ")}</Row> : null}
        {target.evidence.length ? (
          <Row label="근거">
            <GuideEvidence ids={target.evidence} refs={refs} />
          </Row>
        ) : null}
      </dl>
      {target.status ? <p className={cx("jcard-note", target.status === "rule" && "is-rule")}>{STATUS_NOTE[target.status]}</p> : null}
    </li>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** The review guide's part of the report (design 42): who was masked and why, the masks by necessity, what may still
 * identify someone, the limits of the judgment, and the audit's advice. The text is the guide's, not written again. */
function GuideReport({ report, children }: { report: Report; children: ReactNode }) {
  const refs = report.guide?.refs ?? {};
  const empty = report.guide?.empty ?? {};
  return (
    <>
      {report.guide ? <GuideSummary guide={report.guide} title="요약" /> : null}
      {report.targets?.length ? (
        <section className="result-section report-targets" aria-labelledby="targets-title">
          <h3 id="targets-title" className="section-title">
            대상별 판단
          </h3>
          <p className="muted small">처음 권고한 처리와 검토 · 감사를 거친 최종 처리를 대상마다 나란히 적었습니다.</p>
          <ol className="rtargets">
            {report.targets.map((target) => (
              <TargetSection key={target.id} target={target} refs={refs} empty={empty} />
            ))}
          </ol>
        </section>
      ) : null}
      {report.measures ? (
        <section className="result-section" aria-labelledby="measures-title">
          <h3 id="measures-title" className="section-title">
            법적으로 필요한 처리 · 권고하는 처리
          </h3>
          <div className="measures">
            <MeasureList title="법적으로 필요한 처리" items={report.measures.required} />
            <MeasureList title="권고하는 처리" items={report.measures.recommended} />
          </div>
        </section>
      ) : null}
      {report.residual?.length ? (
        <section className="result-section" aria-labelledby="residual-title">
          <h3 id="residual-title" className="section-title">
            남는 식별 위험
          </h3>
          <ul className="report-list">
            {report.residual.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {report.limits?.length ? (
        <section className="result-section" aria-labelledby="limits-title">
          <h3 id="limits-title" className="section-title">
            판단의 한계
          </h3>
          <ul className="report-list">
            {report.limits.map((limit) => (
              <li key={limit.id}>
                <span className="mono">{limit.id}</span> <strong>{limit.kind}</strong> {limit.item}
                {limit.why ? <span className="muted"> · 이유: {limit.why}</span> : null}
                {limit.about.length ? <span className="muted"> · 대상: {limit.about.join(", ")}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {report.audit?.length ? (
        <section className="result-section" aria-labelledby="audit-title">
          <h3 id="audit-title" className="section-title">
            감사 권고
          </h3>
          <ul className="report-list">
            {report.audit.map((a) => (
              <li key={a.id}>
                <span className="mono">{a.id}</span> {a.target ? `${a.target} · ` : ""}
                {a.title} <span className="tag">{a.status}</span>
                {a.recommendation ? <span className="muted"> · 권고: {a.recommendation}</span> : null}
                {a.reason ? <span className="muted"> · 사유: {a.reason}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {/* the analyst's own record the cards were written from: after the conclusions, so it is a source, not a second reading */}
      {children}
    </>
  );
}

function MeasureList({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="measure">
      <h4 className="measure-title">
        {title} <span className="num muted">{items.length}</span>
      </h4>
      {items.length ? (
        <ul className="report-list">
          {items.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : (
        <p className="muted small">없음</p>
      )}
    </div>
  );
}

const VERDICT_WORD: Record<VerificationRow["verdict"], string> = { pass: "통과", warn: "경고", fail: "실패", info: "참고" };

export function ResultStage({ c }: { c: CaseDetail }) {
  const report = c.report;
  const duration = caseDuration(c);
  const [t, setT] = useState(() => (c.media ? Math.min(1, duration / 3) : 12));
  const [view, setView] = useState<"output" | "original">("output");
  if (!report || !c.plan) return null;
  const applied = c.findings.filter((f) => f.status === "applied").length;
  const accepted = c.findings.filter((f) => f.status === "rejected").length;
  const failed = report.verification.filter((r) => r.verdict === "fail").length;
  // a warning (a local defect left after one more render) completes the case and stays visible (design 41)
  const warned = report.verification.filter((r) => r.verdict === "warn").length;
  // a case whose output failed verification is not marked complete, but its report is still worth reading
  const unfinished = c.status === "FAILED";
  const unchecked = report.verification.some((r) => r.check.startsWith("모자이크한 대상의 노출") && r.output.startsWith("실시 안 함"));
  const media = c.media;
  // a report from design 42 on: the guide's sections first, in the order of the HTML report
  const guided = Boolean(report.guide || report.targets?.length);
  return (
    <div className="result">
      {unfinished ? (
        <ErrorState error={new Error(c.error ? `이 작업은 완료로 표시하지 않았습니다. ${c.error}` : "이 작업은 완료로 표시하지 않았습니다. 출력 검증에서 실패한 항목이 있습니다.")} />
      ) : null}
      <section className="result-top">
        <div className="result-media">
          <div className="segmented view-toggle" role="radiogroup" aria-label="보기">
            <label>
              <input type="radio" name="result-view" checked={view === "output"} onChange={() => setView("output")} />
              출력
            </label>
            <label>
              <input type="radio" name="result-view" checked={view === "original"} onChange={() => setView("original")} />
              원본
            </label>
          </div>
          <CasePlayer c={c} t={t} onTime={setT} decisions={c.plan.decisions} mode={view} caption={view === "output" ? "출력 미리보기 · 예시 장면" : "원본 · 예시 장면"} />
        </div>
        <div className="result-summary">
          <p className={cx("eyebrow", unfinished ? "is-failed" : warned > 0 && "is-warned")}>{unfinished ? "검증 실패" : warned ? `완료 · 검증 경고 ${warned}` : "완료"}</p>
          <h2 className="result-title">{failed || unfinished ? "출력 검증에 실패한 항목이 있습니다" : "처리한 곳 외에는 원본과 같은 영상입니다"}</h2>
          <dl className="result-stats">
            <div>
              <dt>결정</dt>
              <dd className="num">{c.plan.decisions.filter((d) => d.method !== "keep").length}건 처리 · {c.plan.decisions.filter((d) => d.method === "keep").length}건 유지</dd>
            </div>
            <div>
              <dt>감사 권고</dt>
              <dd className="num">
                적용 {applied} · 위험 수용 {accepted}
              </dd>
            </div>
            <div>
              <dt>처리 시간</dt>
              <dd className="num">{seconds(report.elapsedSec)}</dd>
            </div>
            <div>
              <dt>비용</dt>
              <dd className="num">{usd(report.costUsd)}</dd>
            </div>
          </dl>
          <div className="downloads">
            {media ? (
              media.output ? (
                <a className={cx("btn", unfinished ? "btn-secondary" : "btn-primary")} href={`${media.output}?download=true`} download={report.output.filename} aria-describedby="video-download-note">
                  <Download size={15} aria-hidden="true" />
                  출력 영상 · {bytes(report.output.sizeBytes)}
                </a>
              ) : null
            ) : (
              <button type="button" className="btn btn-primary" disabled aria-describedby="video-download-note">
                <Download size={15} aria-hidden="true" />
                출력 영상 · {bytes(report.output.sizeBytes)}
              </button>
            )}
            {media?.reportHtml ? (
              <a className="btn btn-secondary" href={media.reportHtml} target="_blank" rel="noreferrer">
                <FileText size={15} aria-hidden="true" />
                보고서 열기
              </a>
            ) : null}
            <a className="btn btn-secondary" href={api.reportUrl(c.id)} download>
              <FileJson size={15} aria-hidden="true" />
              보고서 JSON
            </a>
          </div>
          <p id="video-download-note" className="muted small">
            {media ? (
              <>
                <span className="mono">{report.output.filename}</span> · {report.output.codec}
                {unfinished ? " · 검증에 실패한 출력이므로 그대로 게시하지 마세요." : ""}
                {media.output ? "" : " · 출력 파일이 만들어지지 않았습니다."}
              </>
            ) : (
              "모의 백엔드는 영상 파일을 만들지 않습니다. 원본 스트림 렌더는 구현 단계(M4)에서 연결됩니다."
            )}
          </p>
        </div>
      </section>

      {guided ? (
        <GuideReport report={report}>{report.issues?.length ? <IssueSections issues={report.issues} source={Boolean(report.guide)} /> : null}</GuideReport>
      ) : null}

      <section className="result-section" aria-labelledby="verify-title">
        <h3 id="verify-title" className="section-title">
          출력 검증
        </h3>
        {unchecked ? (
          <p className="muted small">
            이 설정에서는 출력에서 가린 대상을 다시 찾는 검사를 하지 않았습니다. 계획한 자리에 모자이크가 들어갔는지는 확인했지만, 추적이 놓친 자리에 대상이 보이는지는 확인하지 않았습니다.
          </p>
        ) : null}
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">항목</th>
                <th scope="col">원본</th>
                <th scope="col">출력</th>
                <th scope="col">판정</th>
              </tr>
            </thead>
            <tbody>
              {report.verification.map((row) => (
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
        {media ? (
          <p className="muted small">출력 파일을 원본과 비교해 잰 값입니다. 하나라도 실패하면 작업을 완료로 표시하지 않습니다. 경고는 완료로 표시하되 이 표에 남깁니다.</p>
        ) : (
          <p className="muted small">수치는 모의 실행의 예시 값입니다. 처리 영역 밖 화질 기준(45 dB · 0.99)은 구현 단계에서 실제 영상으로 확정합니다.</p>
        )}
      </section>

      <section className="result-section" aria-labelledby="script-title">
        <h3 id="script-title" className="section-title">
          초 단위 스크립트
        </h3>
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
              {report.script.map((row, i) => (
                <tr key={i}>
                  <td className="mono nowrap">
                    <button type="button" className="link-button" onClick={() => setT(media ? Math.min(duration, row.start + Math.min(0.5, (row.end - row.start) / 2)) : row.start + 0.5)}>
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
      </section>

      {!guided && report.issues?.length ? <IssueSections issues={report.issues} /> : null}

      <section className="result-cols">
        <div className="result-col">
          <h3 className="section-title">질문 · 수정 · 감사 기록</h3>
          <ul className="history">
            {report.history.map((h, i) => (
              <li key={i}>{h}</li>
            ))}
          </ul>
        </div>
        <div className="result-col">
          <h3 className="section-title">알아 둘 점</h3>
          <ul className="notices">
            {report.notices.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </div>
        <div className="result-col">
          <h3 className="section-title">인용한 근거</h3>
          <CitationList items={report.citations} />
        </div>
      </section>
    </div>
  );
}

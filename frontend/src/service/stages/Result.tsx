import { useState } from "react";
import { Download, FileJson, FileText } from "lucide-react";
import type { CaseDetail, ReportIssue, VerificationRow } from "../../api/contract";
import { api } from "../../api/client";
import { bytes, rangeText, seconds, usd } from "../../lib/format";
import { CitationList, ErrorState, cx } from "../../ui";
import { CasePlayer, caseDuration } from "../media";

const ANSWER_LABEL: Record<NonNullable<ReportIssue["answer"]>, string> = { applies: "그렇다", not_applies: "아니다", uncertain: "정하지 못함", settled: "판단함" };
const LIMIT_LABEL = { uncertainty: "해소하지 못한 불확실성", assumption: "판단에 사용한 가정", other: "판단의 한계" } as const;

/** The legal analysis, one legal question at a time: what was asked, the answer, why, and what rests on it. */
function IssueSections({ issues }: { issues: ReportIssue[] }) {
  return (
    <section className="result-section" aria-labelledby="issues-title">
      <h3 id="issues-title" className="section-title">
        쟁점별 분석
      </h3>
      <p className="muted small">이 영상에 대해 따진 법적 질문과 답입니다. 처리를 바꾸지 않는 질문도 사안을 설명하려고 함께 적었습니다.</p>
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

      {report.issues?.length ? <IssueSections issues={report.issues} /> : null}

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

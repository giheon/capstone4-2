// The top of the result (design 46, stage 1): the output and what was done, the summary, the judgment of each
// target from first recommendation to final, and the grounds cited. The order is the report's; the sections below
// these are not part of the mock-up.
import { useMemo, useState } from "react";
import { Download, FileDown } from "lucide-react";
import type { GuideRef, ReportTarget } from "../api/contract";
import { bytes, seconds } from "../lib/format";
import { GuideText, SECTION_LABEL } from "../service/guide";
import { CasePlayer } from "../service/media";
import { SceneView } from "../service/scene/SceneView";
import { CitationList, cx } from "../ui";
import { RESULT } from "./data";
import { AUTHORITY_WORD, compactGround } from "./ground";
import { AuditTag, type Row } from "./Lanes";
import type { Look } from "./looks";
import { GroundOverlay } from "./ReviewScreen";
import { Frame } from "./Shell";

const SECTIONS: [string, string, boolean][] = [
  ["summary", "요약", true],
  ["targets", "대상별 판단", true],
  ["measures", "법적으로 필요한 처리 · 권고하는 처리", false],
  ["residual", "남는 식별 위험", false],
  ["limits", "판단의 한계", false],
  ["audit", "감사 권고", false],
  ["verify", "출력 검증", false],
  ["script", "초 단위 처리 기록", false],
  ["cited", "인용한 근거", true],
];

/** the audit finding a target was added for ("감사 권고 F-1을 적용했습니다." → F-1): the analysis recommended nothing for it */
const findingOf = (target: ReportTarget) => /F-\d+/.exec(target.reasons.join(" "))?.[0] ?? "추가";

/**
 * What happened to the plan after the summary was written. The summary is written once, at the review; a change made
 * at the review or an audit recommendation applied after it changes the plan and leaves that text as it was. The
 * rows of the final plan say who changed what, so the screen can state the gap without rewriting anyone's text.
 */
function sinceSummary(targets: ReportTarget[]) {
  const rows = targets.flatMap((target) => target.rows);
  const addedRows = rows.filter((r) => !r.recommended);
  const changedRows = rows.filter((r) => r.recommended && (r.by.length > 0 || r.changes.length > 0));
  return {
    added: new Set(targets.filter((target) => target.rows.some((r) => !r.recommended)).map((target) => target.id)).size,
    changed: new Set(targets.filter((target) => target.rows.some((r) => r.recommended && (r.by.length > 0 || r.changes.length > 0))).map((target) => target.id)).size,
    by: [...new Set([...addedRows, ...changedRows].flatMap((r) => r.by))],
  };
}

/** a target's grounds, the highest authority first */
const groundsOfTarget = (target: ReportTarget, refs: Record<string, GuideRef>) =>
  target.evidence
    .flatMap((id, order) => (refs[id] ? [{ id, order, ref: refs[id], ...compactGround(refs[id].label) }] : []))
    .sort((a, b) => (a.ref.authority ?? 9) - (b.ref.authority ?? 9) || a.order - b.order);

/** "얼굴 모자이크 · 5.0~38.0초 · 법적으로 필요한 처리" → the treatment alone */
const treatmentOf = (text: string | null) => (text ?? "").split(" · ")[0];

export function ResultScreen({ look }: { look: Look }) {
  const c = RESULT;
  const report = c.report;
  const plan = c.plan;
  const [t, setT] = useState(12);
  const [view, setView] = useState<"output" | "original">("output");
  const [open, setOpen] = useState<string | null>(report?.targets?.[0]?.id ?? null);
  const refs = useMemo(() => report?.guide?.refs ?? {}, [report]);
  // look 나: the output picture carries the tag of each mosaic, as the review's picture does
  const tagged = useMemo<Row[]>(() => {
    if (!report || !plan) return [];
    return plan.decisions.map((d) => {
      const target = report.targets?.find((tg) => tg.rows.some((r) => r.decision === d.id));
      const first = target?.rows.find((r) => r.decision === d.id);
      return { d, original: d, weak: null, released: false, check: false, child: false, grounds: target ? groundsOfTarget(target, refs) : [], audit: target && first && !first.recommended ? findingOf(target) : undefined };
    });
  }, [report, plan, refs]);
  if (!report || !plan) return null;
  const masked = plan.decisions.filter((d) => d.method !== "keep").length;
  const applied = (report.audit ?? []).filter((a) => a.status === "적용").length;
  const added = (report.targets ?? []).flatMap((target) => target.rows).filter((r) => !r.recommended).length;

  const groundsOf = (target: ReportTarget) => groundsOfTarget(target, refs);
  // the summary's plan is older than the final one: say what is not in it
  const stale = !!report.guide && report.guide.basis.planVersion !== plan.version;
  const since = sinceSummary(report.targets ?? []);

  return (
    <Frame look={look} screen="result" c={c}>
      <main className="dz-main dz-result">
        <section className="dz-result-top dz-sheet" aria-label="결과">
          <div className="dz-result-media">
            <div className="dz-player">
              <CasePlayer c={c} t={t} onTime={setT} decisions={plan.decisions} mode={view} caption={view === "output" ? "출력 미리보기 · 예시 장면" : "원본 · 예시 장면"} />
              {look.id === "b" && view === "output" && !c.media ? <GroundOverlay t={t} rows={tagged} selected={null} /> : null}
            </div>
          </div>
          <div className="dz-result-sum">
            <h2 className="dz-result-title">출력 영상과 검증 결과</h2>
            <dl className="dz-stats">
              <div>
                <dt>결정</dt>
                <dd className="num">
                  {masked}건 모자이크 · {plan.decisions.length - masked}건 유지
                  {added ? <span className="dz-stats-note"> · 감사에서 추가 {added}건 포함</span> : null}
                </dd>
              </div>
              <div>
                <dt>감사 권고</dt>
                <dd className="num">{applied}건 적용</dd>
              </div>
              <div>
                <dt>처리 시간</dt>
                <dd className="num">{seconds(report.elapsedSec)}</dd>
              </div>
            </dl>
            <div className="dz-result-actions">
              <button type="button" className="btn btn-primary dz-btn-go">
                <Download size={15} aria-hidden="true" />
                출력 영상 · {bytes(report.output.sizeBytes)}
              </button>
              <button type="button" className="btn btn-secondary">
                <FileDown size={15} aria-hidden="true" />
                보고서 PDF
              </button>
              <div className="segmented" role="radiogroup" aria-label="보기">
                <label>
                  <input type="radio" name="dz-view" checked={view === "output"} onChange={() => setView("output")} />
                  출력
                </label>
                <label>
                  <input type="radio" name="dz-view" checked={view === "original"} onChange={() => setView("original")} />
                  원본
                </label>
              </div>
            </div>
            <p className="dz-result-file">
              <span className="mono">{report.output.filename}</span> · {report.output.codec}
            </p>
          </div>
        </section>

        <div className="dz-doc">
          <nav className="dz-toc" aria-label="보고서 목차">
            <h2 className="dz-toc-title">보고서</h2>
            <ol>
              {SECTIONS.map(([id, label, built]) => (
                <li key={id}>{built ? <a href={`#dz-${id}`}>{label}</a> : <span className="dz-toc-later">{label}</span>}</li>
              ))}
            </ol>
            <p className="dz-toc-note">흐린 절은 시안 범위 밖입니다. 순서는 보고서 PDF와 같습니다.</p>
          </nav>

          <article className="dz-article">
            {report.guide ? (
              <section id="dz-summary" className="dz-doc-sec" aria-labelledby="dz-summary-h">
                <h2 id="dz-summary-h" className="dz-doc-h">
                  요약
                </h2>
                {stale && (since.added || since.changed) ? (
                  <p className="dz-sum-note">
                    이 요약은 검토 단계에서 쓴 글입니다. 그 뒤{" "}
                    {[since.added ? `추가된 대상 ${since.added}건` : "", since.changed ? `처리가 달라진 대상 ${since.changed}건` : ""].filter(Boolean).join("과 ")}
                    {since.by.length ? `(${since.by.join(" · ")})` : ""}은 이 글에 없고, <a href="#dz-targets">대상별 판단</a>에 있습니다.
                  </p>
                ) : null}
                <GuideText lines={report.guide.summary.lines} refs={refs} />
              </section>
            ) : null}

            <section id="dz-targets" className="dz-doc-sec" aria-labelledby="dz-targets-h">
              <h2 id="dz-targets-h" className="dz-doc-h">
                대상별 판단
              </h2>
              <p className="dz-doc-lead">처음 권고한 처리와 검토 · 감사를 거친 최종 처리를 대상마다 나란히 적었습니다.</p>
              <ol className="dz-rtargets">
                {(report.targets ?? []).map((target) => {
                  const grounds = groundsOf(target);
                  const first = target.rows[0];
                  const isOpen = open === target.id;
                  const necessity = first?.necessity ?? null;
                  const decision = plan.decisions.find((d) => d.id === first?.decision);
                  return (
                    <li key={target.id} className={cx("dz-rtarget", isOpen && "is-open", `is-${target.kind}`)}>
                      <button type="button" className="dz-rtarget-head" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : target.id)}>
                        {look.id === "c" && decision ? (
                          <span className="dz-rtarget-still" aria-hidden="true">
                            <SceneView compact t={decision.ranges[0] ? decision.ranges[0][0] + 7 : 12} mode="output" decisions={plan.decisions} />
                          </span>
                        ) : null}
                        <span className="dz-rtarget-name">{target.labels.join(" · ")}</span>
                        <span className="dz-rtarget-flow">
                          {first?.recommended && treatmentOf(first.recommended) === treatmentOf(first.final) ? (
                            <>
                              <strong>{treatmentOf(first.final)}</strong>
                              <span className="dz-rtarget-was">{first.recommended === first.final || !first.changes.length ? "권고대로" : first.changes.join(", ")}</span>
                            </>
                          ) : (
                            <>
                              <span className="dz-rtarget-was">{first?.recommended ? treatmentOf(first.recommended) : "감사에서 추가"}</span>
                              <span aria-hidden="true">→</span>
                              <span className="sr-only">최종</span>
                              <strong>{treatmentOf(first?.final ?? "")}</strong>
                            </>
                          )}
                        </span>
                        {look.id === "b" && grounds[0] ? (
                          <span className={cx("dz-gtag", necessity ? `is-${necessity}` : "is-keep")}>
                            <span className="dz-gtag-word">{necessity === "required" ? "필요" : necessity === "recommended" ? "권고" : "근거"}</span>
                            <span className="dz-gtag-code">{grounds[0].short}</span>
                          </span>
                        ) : look.id === "b" && first && !first.recommended ? (
                          <AuditTag finding={findingOf(target)} />
                        ) : necessity ? (
                          <span className={cx("tag", necessity === "required" ? "nec-required" : "nec-recommended")}>{necessity === "required" ? "법적으로 필요" : "권고"}</span>
                        ) : (
                          <span />
                        )}
                      </button>
                      {isOpen ? (
                        <div className="dz-rtarget-body">
                          <table className="dz-rtable">
                            <thead>
                              <tr>
                                <th scope="col">대상</th>
                                <th scope="col">처음 권고</th>
                                <th scope="col">변경</th>
                                <th scope="col">최종</th>
                              </tr>
                            </thead>
                            <tbody>
                              {target.rows.map((r) => (
                                <tr key={r.decision}>
                                  <th scope="row">
                                    <span className="mono">{r.decision}</span> {r.target}
                                  </th>
                                  <td className="num">{r.recommended ?? "권고 없음 (감사에서 추가)"}</td>
                                  <td>
                                    {r.changes.length ? r.changes.join(", ") : "없음"}
                                    {r.by.length ? <span className="dz-rtable-by"> · {r.by.join(" · ")}</span> : null}
                                  </td>
                                  <td className="num">
                                    <strong>{r.final}</strong>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                          {target.sections ? (
                            <>
                              <h3 className="dz-sec-title">{SECTION_LABEL.why}</h3>
                              <GuideText lines={target.sections.why} refs={refs} />
                            </>
                          ) : (
                            target.reasons.map((reason) => (
                              <p key={reason} className="gline">
                                {reason}
                              </p>
                            ))
                          )}
                          {grounds.length ? (
                            <>
                              <h3 className="dz-sec-title">근거</h3>
                              <ul className="dz-ground-list">
                                {grounds.map((g) => (
                                  <li key={g.id} className={cx("dz-ground", `is-a${g.ref.authority ?? 3}`)}>
                                    <span className="dz-ground-rank">{AUTHORITY_WORD[g.ref.authority ?? 3]}</span>
                                    <span className="dz-ground-name">
                                      <span className="dz-ground-id mono">{g.id}</span>
                                      {g.ref.label}
                                    </span>
                                    <span className="dz-ground-meta">{[g.ref.type, g.ref.dates].filter(Boolean).join(" · ")}</span>
                                  </li>
                                ))}
                              </ul>
                            </>
                          ) : null}
                        </div>
                      ) : null}
                    </li>
                  );
                })}
              </ol>
            </section>

            <section id="dz-cited" className="dz-doc-sec" aria-labelledby="dz-cited-h">
              <h2 id="dz-cited-h" className="dz-doc-h">
                인용한 근거
              </h2>
              <CitationList items={report.citations} />
              <p className="dz-collected">법령 · 판례 등 원문은 {report.guide?.collectedOn}에 수집한 것입니다.</p>
            </section>
          </article>
        </div>
      </main>
    </Frame>
  );
}

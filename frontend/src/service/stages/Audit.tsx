// The audit (감사): what the audit found in the plan the user sent, and what the user decides about each finding
// (design 46, stage 4). The procedure is what it was: every finding gets "apply the recommendation" or "refuse and
// take the risk" (a refusal with its reason), all of it is sent at once, and while a return is still offered the
// user can go back to the plan instead. What the screen adds is display only: the target a finding is about is drawn
// with the plan review's marks, and the decide bar says what goes on with the action.
import { useState } from "react";
import { Check, CircleAlert, ShieldAlert } from "lucide-react";
import type { CaseDetail, Citation, Decision, Finding, Requirement } from "../../api/contract";
import { useSubmitAudit } from "../../api/hooks";
import { rangeText, timecode } from "../../lib/format";
import { ErrorState, Spinner, cx } from "../../ui";
import { CaseStill } from "../media";
import { GroundTag, Treatment, TreatmentWas, hasGroundMark } from "../review/marks";
import { AUTHORITY_WORD, type Patch, type Row, type Weakening, buildRows, groupMask, kindCounts, maskOf, scopeWord, weakeningTitle } from "../review/model";

const TYPE_LABEL: Record<Finding["type"], string> = {
  residual_identifier: "남은 식별 단서",
  requirement_unmet: "요건 미충족",
  over_redaction: "과잉 처리",
  inconsistency: "불일치",
};

/** how severe: a word, and how many of the mark's three bars are drawn */
const SEVERITY: Record<Finding["severity"], { word: string; bars: number }> = {
  high: { word: "심각", bars: 3 },
  medium: { word: "보통", bars: 2 },
  low: { word: "낮음", bars: 1 },
};
const SEVERITIES = ["high", "medium", "low"] as const;

interface Resolution {
  action?: "apply" | "reject";
  reason: string;
}

/** a refusal counts once its reason is this long */
const REASON_MIN = 4;
const reasonMissing = (r: Resolution | undefined) => r?.action === "reject" && r.reason.trim().length < REASON_MIN;

/** the finding is about this requirement: its title names the id as a whole (REQ-1 is not part of REQ-10) */
function namesRequirement(f: Finding, id: string): boolean {
  const whole = new RegExp(`(^|[^\\w-])${id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`);
  return whole.test(f.title);
}

/** the finding that says a requirement is not met (the mock's findings name theirs by number) */
function findingsAbout(c: CaseDetail, r: Requirement): Finding[] {
  if (c.media) return c.findings.filter((f) => f.type === "requirement_unmet" && namesRequirement(f, r.id));
  const hit = c.findings.find((f) => f.ranges.length && (f.id === `F-${r.id}` || (f.id === "F-2" && r.id === "REQ-3") || (f.id === "F-1" && r.id === "REQ-1")));
  return hit ? [hit] : [];
}

// Actual applicability is private to the real backend until it resolves the finding.
const applyLabel = (c: CaseDetail) => c.media ? "권고 반영 요청" : "권고 적용";

function FindingLink({ finding, resolution, apply }: { finding: Finding; resolution?: Resolution; apply: string }) {
  const pending = !resolution?.action || reasonMissing(resolution);
  const state = resolution?.action === "apply" ? apply : resolution?.action === "reject" ? (pending ? "거부 사유 필요" : "위험 수용") : "확인 필요";
  return (
    <span className={cx("audit-req-state", pending && "is-open")}>
      {pending ? <CircleAlert size={14} aria-hidden="true" /> : null}
      <button type="button" className="link-button" onClick={() => show(finding.id)}>{finding.id} {state}</button>
    </span>
  );
}

/**
 * The plan's decisions as the plan review draws them, each beside what was first recommended (`plan.recommended`,
 * which the review guide keeps): a mask the review took off or shortened is then found by the review's own rule and
 * drawn with the review's own marks. A plan stored without its first recommendation (a guide made by rule) still
 * tells a release by what the decision carries: a keep the user set that has a necessity, or a requirement it was
 * to meet, was a mask. A shortened range cannot be told there.
 */
function planRows(c: CaseDetail): Row[] {
  const plan = c.plan;
  if (!plan) return [];
  const first = new Map((plan.recommended?.decisions ?? []).map((d) => [d.id, d] as const));
  const edits: Record<string, Patch> = {};
  const decisions = plan.decisions.map((d): Decision => {
    const was = first.get(d.id);
    if (was) {
      edits[d.id] = { method: d.method, shape: d.shape, ranges: d.ranges };
      return { ...d, ...was, source: "planner", edited: false };
    }
    if (!plan.recommended && d.source === "user" && d.method === "keep" && (d.necessity || d.satisfies.length > 0)) {
      edits[d.id] = { method: "keep" };
      return { ...d, method: "mosaic", source: "planner", edited: false };
    }
    return d;
  });
  return buildRows({ ...plan, decisions }, c.targets, edits);
}

/** a mask the analysis did not call a mere recommendation, off or shortened in the plan as it stands */
const strongWeak = (row: Row): Weakening | null => (row.weak?.level === "strong" ? row.weak : null);

/** bring a finding to the top of the work, from its severity down, and put the keyboard on its conclusion */
function show(id: string): void {
  const title = document.getElementById(`finding-${id}-title`);
  (title?.closest(".finding") ?? title)?.scrollIntoView({ block: "start" });
  title?.focus({ preventScroll: true });
}

export function AuditStage({ c }: { c: CaseDetail }) {
  const findings = c.findings;
  const [res, setRes] = useState<Record<string, Resolution>>({});
  const submit = useSubmitAudit(c.id);
  const set = (id: string, value: Partial<Resolution>) =>
    setRes((current) => ({ ...current, [id]: { ...(current[id] ?? { reason: "" }), ...value } }));
  const rows = planRows(c);

  const open = findings.filter((f) => !res[f.id]?.action);
  const unreasoned = findings.filter((f) => reasonMissing(res[f.id]));
  const applied = findings.filter((f) => res[f.id]?.action === "apply").length;
  // A refusal counts once its reason is written: until then it is neither decided nor undecided, and the bar says
  // which is missing.
  const rejected = findings.filter((f) => res[f.id]?.action === "reject" && !reasonMissing(res[f.id])).length;
  const ready = open.length === 0 && unreasoned.length === 0;
  const canReturn = c.canReturnToReview !== false;

  // The mock defines its fixes in advance. On real records the current plan is the only known state.
  const mockFindingFor = (row: Row) => c.media ? undefined : findings.find((f) => f.type === "requirement_unmet" && f.targetId === row.d.targetId);
  const left = rows.filter((row) => strongWeak(row) && res[mockFindingFor(row)?.id ?? ""]?.action !== "apply");
  const leftWeaks = left.flatMap((row) => (row.weak ? [row.weak] : []));
  const leftFinding = left.map(mockFindingFor).find((f) => f !== undefined);
  const leftWords = `${c.media ? "현재 계획 · " : ""}${groupMask(leftWeaks)} ${kindCounts(leftWeaks)}`;

  return (
    <div className="audit">
      <div className="audit-body">
        <div className="stage-grid">
          <section className="stage-main" aria-labelledby="audit-title">
            <h2 id="audit-title" className="stage-title">
              {findings.length ? `감사에서 확인할 사항 ${findings.length}건` : "감사에서 확인할 사항이 없습니다"}
            </h2>
            <p className="stage-lead">
              {c.media
                ? "검토한 계획을 보호 요건과 대조했습니다."
                : "분석과 계획을 만든 모델과 다른 모델이 검토에서 바뀐 계획을 요건과 관찰에 대조해 다시 검증했습니다."}
              {c.media && findings.length > 0 ? " 권고 반영을 요청해도 시스템이 적용할 수 없는 처리는 위험 수용으로 기록됩니다." : ""}
              {findings.length ? " 권고를 거부하면 사유와 함께 ‘위험 수용’으로 보고서에 남습니다." : ""}
              {findings.length && canReturn ? " 계획으로 돌아가면 여기서 고른 것은 남지 않고, 고친 계획으로 감사를 다시 받습니다." : ""}
            </p>
            {findings.length > 1 ? (
              <ul className="audit-counts" aria-label="심각도별 건수">
                {SEVERITIES.map((level) => {
                  const n = findings.filter((f) => f.severity === level).length;
                  return n ? (
                    <li key={level}>
                      <SeverityMark level={level} />
                      <span className="num">{n}건</span>
                    </li>
                  ) : null;
                })}
              </ul>
            ) : null}
            {findings.length ? (
              <ol className="dlist finding-list">
                {findings.map((f) => (
                  <FindingItem key={f.id} c={c} f={f} rows={rows.filter((row) => row.d.targetId === f.targetId)} value={res[f.id]} onChange={(v) => set(f.id, v)} />
                ))}
              </ol>
            ) : null}
          </section>
          {c.requirements.length ? (
            <aside className="stage-side">
              <section className="side-block" aria-labelledby="audit-reqs-title">
                <h2 id="audit-reqs-title" className="side-title">
                  요건 충족 점검
                </h2>
                <ul className="dlist audit-reqs">
                  {c.requirements.map((r) => {
                    const hits = findingsAbout(c, r);
                    return (
                      <li key={r.id} data-requirement={r.id}>
                        <span className="mono audit-req-id">{r.id}</span>
                        <span className="audit-req-text">
                          <span className="audit-req-statement">{r.statement}</span>
                          {hits.length ? hits.map((f) => (
                            <FindingLink key={f.id} finding={f} resolution={res[f.id]} apply={applyLabel(c)} />
                          )) : (
                            <span className="audit-req-state is-met">
                              {c.media ? "연결된 미충족 소견 없음" : <><Check size={14} aria-hidden="true" />충족</>}
                            </span>
                          )}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </section>
            </aside>
          ) : null}
        </div>
      </div>

      <div className="decide-bar audit-decide" role="region" aria-label="결정 바">
        <span className="decide-bar-summary audit-summary" id="audit-summary">
          {findings.length ? (
            <>
              <strong className="num">
                결정 {findings.length - open.length - unreasoned.length} / {findings.length}
              </strong>
              <span className="num">
                {applyLabel(c)} {applied} · {c.media ? "거부 선택" : "위험 수용"} {rejected}
              </span>
              {open.length ? <span className="num">미정 {open.length}건</span> : null}
              {unreasoned.length ? <span className="audit-need num">거부 사유 {unreasoned.length}건 필요</span> : null}
            </>
          ) : (
            "감사 소견 없음"
          )}
        </span>
        {left.length ? (
          // The review's warning, one step later: what the action leaves off as the choices stand. It leads to the
          // finding about it; a release the audit raised nothing about has no finding to lead to.
          leftFinding ? (
            <button type="button" className="audit-released" onClick={() => show(leftFinding.id)}>
              <ShieldAlert size={16} aria-hidden="true" />
              <span>{leftWords}</span>
            </button>
          ) : (
            <span className="audit-released">
              <ShieldAlert size={16} aria-hidden="true" />
              <span>{leftWords}</span>
            </span>
          )
        ) : null}
        {submit.isError ? <ErrorState error={submit.error} /> : null}
        <span className="decide-bar-end">
          {canReturn ? (
            <button type="button" className="btn btn-lg audit-back" disabled={submit.isPending} onClick={() => submit.mutate({ resolutions: [], backToReview: true })}>
              계획으로 돌아가 직접 고치기
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-primary btn-lg"
            aria-describedby="audit-summary"
            disabled={!ready || submit.isPending}
            onClick={() =>
              submit.mutate({
                resolutions: findings.map((f) => ({ findingId: f.id, action: res[f.id].action as "apply" | "reject", reason: res[f.id].reason || undefined })),
              })
            }
          >
            {submit.isPending ? <Spinner /> : null}
            {findings.length ? "결정 반영하고 출력 영상 만들기" : "출력 영상 만들기"}
          </button>
        </span>
      </div>
    </div>
  );
}

/** severity as a tag: a mark that counts (three bars, two, one) and the word. Ink only: red is not a severity. */
function SeverityMark({ level }: { level: Finding["severity"] }) {
  const { word, bars } = SEVERITY[level];
  return (
    <span className={cx("tag", "sev", `sev-${level}`)}>
      <svg className="sev-bars" width="11" height="10" viewBox="0 0 11 10" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <rect key={i} className={i < bars ? "is-on" : undefined} x={i * 4} y={6 - i * 3} width="3" height={4 + i * 3} />
        ))}
      </svg>
      {word}
    </span>
  );
}

/** a ground the audit cites, as the judgment's ground list draws one: its weight, then its name as the law writes it */
function GroundLine({ cite }: { cite: Citation }) {
  return (
    <li>
      {cite.placeholder ? (
        // stands in for a document the corpus does not hold yet: not drawn as a ground
        <span className="finding-ground-missing">{cite.label}</span>
      ) : (
        <span className={cx("ground", `is-a${cite.authority}`)} title={[cite.kind, cite.dates].filter(Boolean).join(" · ") || undefined}>
          <span className="ground-rank">{AUTHORITY_WORD[cite.authority]}</span>
          <span className="ground-name">{cite.label}</span>
        </span>
      )}
      {cite.note ? <span className="finding-ground-note">{cite.note}</span> : null}
    </li>
  );
}

/** what refusing leaves in the output, for a finding about a mask the analysis did not call a mere recommendation */
const refusalLeaves = (weak: Weakening) =>
  weak.kind === "released" ? `이 대상은 ${maskOf(weak.necessity)} 없이 출력됩니다.` : `이 대상의 ${weak.lost.toFixed(1)}초 구간은 ${maskOf(weak.necessity)} 없이 출력됩니다.`;

function FindingItem({ c, f, rows, value, onChange }: { c: CaseDetail; f: Finding; rows: Row[]; value?: Resolution; onChange: (v: Partial<Resolution>) => void }) {
  const firstRange = f.ranges[0];
  const at = firstRange ? firstRange[0] + Math.min(1.2, (firstRange[1] - firstRange[0]) / 2) : null;
  const name = `finding-${f.id}`;
  // the one red a finding carries: it says a requirement is not met, about a target whose mask the review took off or shortened
  const weak = f.type === "requirement_unmet" ? (rows.map(strongWeak).find((w) => w !== null) ?? null) : null;
  const grounds = [...f.citations].sort((a, b) => a.authority - b.authority);
  return (
    <li className="finding" data-finding={f.id}>
      <div className="finding-main">
        <header className="finding-head">
          <SeverityMark level={f.severity} />
          <span className="mono finding-id">{f.id}</span>
          <span className="finding-type">{TYPE_LABEL[f.type]}</span>
          {f.ranges.length ? <span className="mono num finding-ranges">{f.ranges.map(rangeText).join(", ")}</span> : null}
        </header>
        <h3 id={`${name}-title`} className="finding-title" tabIndex={-1}>
          {f.title}
        </h3>
        <p className="finding-detail">{f.detail}</p>
        <div className="finding-rows">
          <div className="finding-row">
            <span className="finding-label">{c.media && rows.length ? "대상의 현재 계획" : "대상"}</span>
            <div className="finding-target">
              {rows.length ? (
                rows.map((row) => {
                  const strong = f.type === "requirement_unmet" ? strongWeak(row) : null;
                  return (
                    <span key={row.d.id} className="finding-decision">
                      <span className="mono finding-decision-id">{row.d.id}</span>
                      <span className="finding-target-name">
                        {row.d.targetLabel}
                        {scopeWord(row.d) ? ` · ${scopeWord(row.d)}` : ""}
                      </span>
                      <Treatment row={row} />
                      <TreatmentWas row={row} />
                      {hasGroundMark(row) ? <GroundTag row={row} /> : null}
                      {strong ? (
                        <span className="finding-weak num">
                          {strong.kind === "narrowed" ? <ShieldAlert size={13} aria-hidden="true" /> : null}
                          {weakeningTitle(strong)}
                          {strong.kind === "narrowed" ? ` ${strong.lost.toFixed(1)}초` : ""}
                        </span>
                      ) : null}
                    </span>
                  );
                })
              ) : (
                <span className="finding-decision">
                  <span className="finding-target-name">{f.targetLabel}</span>
                  <span className="tag">계획에 없는 대상</span>
                </span>
              )}
            </div>
          </div>
          {grounds.length ? (
            <div className="finding-row">
              <span className="finding-label">근거</span>
              <ul className="finding-grounds">
                {grounds.map((cite) => (
                  <GroundLine key={cite.id} cite={cite} />
                ))}
              </ul>
            </div>
          ) : null}
          <div className="finding-row">
            <span className="finding-label">권고</span>
            <p className="finding-rec">{f.recommendation}</p>
          </div>
        </div>
      </div>
      {at === null ? (
        <p className="field-hint">소견에 기록된 구간 없음</p>
      ) : (
        <figure className="finding-still">
          <div className="frame-thumb">
            <CaseStill c={c} t={at} focus={[{ targetId: f.targetId, label: f.id }]} />
          </div>
          <figcaption className="mono num">{timecode(at)}</figcaption>
        </figure>
      )}
      <div className="finding-row finding-decide">
        <span className="finding-label" id={`${name}-decide`}>
          결정
        </span>
        <div className="finding-choice">
          <div className="choice-list compact" role="radiogroup" aria-labelledby={`${name}-decide ${name}-title`}>
            <label className={cx("choice choice-inline", value?.action === "apply" && "is-checked")}>
              <input type="radio" name={name} checked={value?.action === "apply"} onChange={() => onChange({ action: "apply" })} />
              <span className="choice-title">{applyLabel(c)}</span>
            </label>
            <label className={cx("choice choice-inline", value?.action === "reject" && "is-checked")}>
              <input type="radio" name={name} checked={value?.action === "reject"} onChange={() => onChange({ action: "reject" })} />
              <span className="choice-title">거부하고 위험 수용</span>
            </label>
          </div>
          {value?.action === "reject" && weak && !c.media ? (
            <p className="finding-means" role="status">
              <ShieldAlert size={16} aria-hidden="true" />
              {refusalLeaves(weak)}
            </p>
          ) : null}
          {value?.action === "reject" ? (
            <label className="field finding-reason">
              <span className="field-label">거부 사유</span>
              <textarea className="textarea" rows={2} value={value.reason} onChange={(e) => onChange({ reason: e.target.value })} placeholder="예: 손짓이 인터뷰 맥락상 중요해 형태를 바꾸지 않음" />
              <span className="field-hint">보고서에 기록됩니다. {REASON_MIN}자 이상 적어 주세요.</span>
            </label>
          ) : null}
        </div>
      </div>
    </li>
  );
}

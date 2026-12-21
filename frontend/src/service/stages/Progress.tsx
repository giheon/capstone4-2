// The one frame of the screens of a case that waits (design 46, stage 5): the analysis, the legal judgment, the
// audit and the rendering while the run works on its own, and a paused run. On the left what is being done now, in
// a sentence, what this step does, and the lines the run has reported, newest first. Beside it what comes to the
// user next, and what the case has so far. The work bar above already names the step and the state: neither is
// said again here as a header. Nothing on these screens measures how far along the run is, because nothing the
// run reports does.
import type { ReactNode } from "react";
import { Check } from "lucide-react";
import type { Activity, CaseDetail, RenderStep } from "../../api/contract";
import { Spinner, cx } from "../../ui";
import { ActivityFeed, FactsList, FoundSummary } from "../parts";
import { type StepId, stepLabel, stepNumber } from "../steps";

/** the two columns: `main` is the reading column, `side` what stands beside it */
export function Progress({ titleId, main, side, bar, className }: { titleId: string; main: ReactNode; side: ReactNode; bar?: ReactNode; className?: string }) {
  return (
    <div className={cx("progress", bar ? "has-bar" : null, className)}>
      <div className="progress-cols">
        <section className="progress-main" aria-labelledby={titleId}>
          {main}
        </section>
        <aside className="progress-side">{side}</aside>
      </div>
      {bar}
    </div>
  );
}

/** what is being done now, and what this step does. The spinner is the screen's sign that the run is alive. */
export function WorkingHead({ id, title, lead }: { id: string; title: string; lead: string }) {
  return (
    <header className="progress-head">
      <h2 id={id} className="progress-title">
        <Spinner size={18} />
        <span>{title}</span>
      </h2>
      <p className="progress-lead">{lead}</p>
    </header>
  );
}

/** 진행 기록: every line the run has reported, newest first, with how long after the start each came */
export function ActivityLog({ items }: { items: Activity[] }) {
  return (
    <section className="progress-block" aria-labelledby="log-title">
      <div className="progress-label-row">
        <h3 id="log-title" className="progress-label">
          진행 기록
        </h3>
        {items.length ? <span className="progress-label-note">작업 시작 후 지난 시간</span> : null}
      </div>
      <ActivityFeed items={items} limit={Infinity} />
    </section>
  );
}

/** 출력 과정: the sub-steps of rendering the backend reports. A sub-step says its state with its mark and in words. */
export function RenderSteps({ steps }: { steps: RenderStep[] }) {
  if (steps.length === 0) return null;
  const WORD = { done: "완료", running: "진행 중", pending: "대기" } as const;
  return (
    <section className="progress-block" aria-labelledby="render-steps-title">
      <h3 id="render-steps-title" className="progress-label">
        출력 과정
      </h3>
      <ol className="dlist render-steps">
        {steps.map((step, i) => (
          <li key={step.label} className={cx("render-step", `is-${step.state}`)} aria-current={step.state === "running" ? "step" : undefined}>
            <span className="step-mark" aria-hidden="true">
              {step.state === "done" ? <Check size={12} strokeWidth={3} /> : i + 1}
            </span>
            <span className="render-name">{step.label}</span>
            {step.detail ? <span className="render-detail num">{step.detail}</span> : null}
            <span className="render-state">{WORD[step.state]}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

/**
 * 다음 순서: the step in which the user is asked or shown something next, in the work bar's notation (a filled
 * number when the case already stands on that step, an outlined one for a step to come), and what that will be.
 */
export function NextStep({ step, here, children }: { step: StepId; here: boolean; children: ReactNode }) {
  return (
    <section className="side-block" aria-labelledby="next-title">
      <h2 id="next-title" className="side-title">
        다음 순서
      </h2>
      <div className={cx("next-step", here && "is-here")}>
        <span className="step-mark" aria-hidden="true">
          {stepNumber(step)}
        </span>
        <span className="next-name">{stepLabel(step)}</span>
        <p className="next-text">{children}</p>
      </div>
      <p className="next-note">창을 닫아도 작업은 계속됩니다. 처음 화면의 최근 작업에서 다시 열 수 있습니다.</p>
    </section>
  );
}

/** 처리 계획: how many targets the plan covers with a mosaic and how many it keeps, with the marks of the two treatments */
function PlanCounts({ c }: { c: CaseDetail }) {
  if (!c.plan) return null;
  const mosaic = c.plan.decisions.filter((d) => d.method === "mosaic").length;
  const keep = c.plan.decisions.filter((d) => d.method === "keep").length;
  return (
    <section className="side-block" aria-labelledby="plan-counts-title">
      <h2 id="plan-counts-title" className="side-title">
        처리 계획
      </h2>
      <ul className="plan-counts">
        <li>
          <span className="seg-swatch swatch-mosaic" aria-hidden="true" />
          <span>
            모자이크 <span className="num">{mosaic}</span>건
          </span>
        </li>
        <li>
          <span className="seg-swatch swatch-keep" aria-hidden="true" />
          <span>
            유지 <span className="num">{keep}</span>건
          </span>
        </li>
      </ul>
    </section>
  );
}

/** what the case has so far, in one order on every waiting screen: a block is there when it has something to say */
export function CaseSoFar({ c }: { c: CaseDetail }) {
  return (
    <>
      <FoundSummary c={c} />
      <PlanCounts c={c} />
      <FactsList facts={c.facts} title="사용자 답변" />
    </>
  );
}

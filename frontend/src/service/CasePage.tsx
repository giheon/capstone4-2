import { Component, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { Activity, Check, FlaskConical, Info, Minus, Pause, X } from "lucide-react";
import { isNotFound } from "../api/client";
import type { CaseDetail, CaseStatus, RunEvent } from "../api/contract";
import { useBackendKind, useCase, useCaseLive, usePauseCase } from "../api/hooks";
import { STATUS_LABEL, isRunning, needsUser, seconds } from "../lib/format";
import { EmptyState, ErrorState, Skeleton, Spinner, cx } from "../ui";
import { AnalyzingStage } from "./stages/Analyzing";
import { IdentityStage } from "./stages/Identity";
import { QuestionsStage } from "./stages/Questions";
import { ReviewStage } from "./stages/Review";
import { AuditStage } from "./stages/Audit";
import { PartialStage } from "./stages/Partial";
import { PausedStage } from "./stages/Paused";
import { RenderingStage } from "./stages/Rendering";
import { ResultStage } from "./stages/Result";

import { STEPS, type StepId } from "./steps";
import { StatusMark } from "./statusMark";
export type { StepId } from "./steps";

const STEP_OF: Record<CaseStatus, StepId> = {
  QUEUED: "analyze",
  ANALYZING: "analyze",
  AWAITING_IDENTITY: "identity",
  ANALYZING_LEGAL: "legal",
  AWAITING_ANSWERS: "legal",
  PLANNING: "legal",
  AWAITING_REVIEW: "review",
  AUDITING: "audit",
  AWAITING_AUDIT_CONFIRM: "audit",
  RENDERING: "result",
  COMPLETED: "result",
  FAILED: "result", // a failed case stays on the step it failed in, as a paused one does: see stepOf
  PAUSED: "analyze",
};

/** the status a run had when it stopped (paused or failed): the last one the event stream reported before that */
function statusBeforeStop(events: RunEvent[]): CaseStatus | null {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const e = events[i];
    if (e.kind === "run.status" && e.status !== "PAUSED" && e.status !== "FAILED") return e.status;
  }
  return null;
}

/**
 * The step a case is on. A paused or failed case keeps the step it was in; without the event stream, the data it
 * has says how far it got. A case whose output failed its verification has its result screen, and stands there.
 */
function stepOf(c: CaseDetail, was: CaseStatus | null): StepId {
  if (c.status !== "PAUSED" && c.status !== "FAILED") return STEP_OF[c.status];
  if (c.status === "FAILED" && c.report && c.plan) return "result";
  if (was) return STEP_OF[was];
  if (c.report || c.renderSteps.length) return "result";
  if (c.findings.length) return "audit";
  if (c.plan) return "review";
  if (c.perception) return "legal";
  return "analyze";
}

/**
 * A run that covered only part of the pipeline and ended there (a Lab section experiment): COMPLETED, but with
 * no output and no report. It has no result screen.
 */
function isPartial(c: CaseDetail): boolean {
  return c.status === "COMPLETED" && (!!c.stoppedAfter || !c.report);
}

/** the graph node a partial run ended after → the step that node belongs to */
const STEP_ENDED: Record<string, StepId> = { perceive: "analyze", legal_analyst: "legal", review_guide: "legal", auditor: "audit" };

/** the last step a partial run finished: the node it ended after, or else what it has says how far it went */
function lastStepOf(c: CaseDetail): StepId {
  const named = c.stoppedAfter ? STEP_ENDED[c.stoppedAfter] : undefined;
  return named ?? (c.plan || c.requirements.length || c.analyses.length ? "legal" : "analyze");
}

/** a stage that cannot be drawn says so in its place, and the rest of the page stays */
class StageBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return <ErrorState error={new Error(`이 단계의 화면을 그리지 못했습니다. (${error.message})`)} onRetry={() => this.setState({ error: null })} />;
  }
}

export function CasePage() {
  const { caseId } = useParams();
  const query = useCase(caseId);
  const stream = useCaseLive(caseId);
  const backend = useBackendKind();
  const status = query.data?.status;
  const previous = useRef<{ caseId?: string; status: CaseStatus } | null>(null);
  useLayoutEffect(() => {
    if (!status) return;
    if (previous.current && previous.current.caseId === caseId && previous.current.status !== status) {
      window.scrollTo(0, 0);
    }
    previous.current = { caseId, status };
  }, [caseId, status]);

  // while there is no case to name there is no work bar: the message sits where the step's work would
  if (query.isLoading) {
    return (
      <main id="main-content" tabIndex={-1} className="case-page">
        <div className="stage">
          <Skeleton lines={4} />
        </div>
      </main>
    );
  }
  if (query.isError || !query.data) {
    const notFound = isNotFound(query.error);
    return (
      <main id="main-content" tabIndex={-1} className="case-page">
        <div className="stage">
          {notFound ? (
          <EmptyState
            title="작업을 찾을 수 없습니다"
            action={
              <Link to="/" className="btn btn-primary">
                새 작업 만들기
              </Link>
            }
          >
            {backend === "mock" ? "모의 백엔드는 개발 서버를 다시 시작하면 작업 목록을 비웁니다." : "주소가 바뀌었거나 지워진 작업입니다."}
          </EmptyState>
        ) : (
            <ErrorState error={query.error} onRetry={() => void query.refetch()} />
          )}
        </div>
      </main>
    );
  }
  const c = query.data;
  const was = c.status === "PAUSED" || c.status === "FAILED" ? statusBeforeStop(stream.events) : null;
  const partial = isPartial(c);
  const step = partial ? lastStepOf(c) : stepOf(c, was);
  const stageKey = `${c.id}:${c.status === "PAUSED" ? "paused" : partial ? "partial" : step}`;
  return (
    <main id="main-content" tabIndex={-1} className="case-page">
      <WorkBar c={c} current={step} ended={partial} live={stream.connected} canPause={backend === "real"} />
      <div className="stage" key={stageKey}>
        <StageBoundary key={stageKey}>
          <StageView c={c} was={was} />
        </StageBoundary>
      </div>
    </main>
  );
}

function StageView({ c, was }: { c: CaseDetail; was: CaseStatus | null }) {
  switch (c.status) {
    case "AWAITING_IDENTITY":
      return <IdentityStage c={c} />;
    case "AWAITING_ANSWERS":
      return <QuestionsStage c={c} />;
    case "AWAITING_REVIEW":
      return <ReviewStage c={c} />;
    case "AWAITING_AUDIT_CONFIRM":
      return <AuditStage c={c} />;
    case "RENDERING":
      return <RenderingStage c={c} />;
    case "COMPLETED":
      return isPartial(c) ? <PartialStage c={c} /> : <ResultStage c={c} />;
    case "PAUSED":
      return <PausedStage c={c} was={was} />;
    case "FAILED":
      // output verification failed: the report exists and says which checks did not pass
      if (c.report && c.plan) return <ResultStage c={c} />;
      return (
        <ErrorState error={new Error(c.error ? `처리 중 오류가 발생했습니다: ${c.error}` : "처리 중 오류가 발생했습니다.")} />
      );
    default:
      return <AnalyzingStage c={c} />;
  }
}

/** asks a running case to stop; it pauses once the step it is in has finished */
function PauseButton({ c }: { c: CaseDetail }) {
  const pause = usePauseCase(c.id);
  const [asked, setAsked] = useState(false);
  const running = isRunning(c.status);
  useEffect(() => {
    if (!running) setAsked(false);
  }, [running]);
  if (!running) return null;
  return (
    <span className="pause-control">
      <button
        type="button"
        className="btn btn-sm btn-ghost"
        disabled={pause.isPending || asked}
        title="지금 하는 단계가 끝나면 멈춥니다. 멈춘 작업은 이어서 진행할 수 있습니다."
        onClick={() => pause.mutate(undefined, { onSuccess: () => setAsked(true) })}
      >
        {pause.isPending || asked ? <Spinner size={13} /> : <Pause size={14} aria-hidden="true" />}
        {asked ? "멈추는 중" : "멈춤"}
      </button>
      {pause.isError ? (
        <span className="pause-control-error" role="alert">
          {pause.error instanceof Error ? pause.error.message : "멈추지 못했습니다."}
        </span>
      ) : null}
    </span>
  );
}

/**
 * The work bar (작업 바): the one row under the header on every screen of a case. Which video this is and what
 * state the case is in, the seven steps, and the ways out to the lab. It replaced the case header and the stepper
 * that stood under it (design 46, stage 2); what those two said is all here.
 */
export function WorkBar({ c, current, ended, live, canPause }: { c: CaseDetail; current: StepId; ended: boolean; live: boolean; canPause: boolean }) {
  const fileInfo = useId();
  const v = c.video;
  const name = c.upload?.filename ?? c.title;
  const specs = [seconds(v.durationSec), `${v.width}×${v.height}`, `${v.fps} fps`, v.codec, v.audio];
  const note = c.upload ? "분석 결과는 예시 시나리오(카페 인터뷰) 기준" : "";
  const specsLine = specs.join(" · ") + (note ? ` — ${note}` : "");
  const over = c.status === "COMPLETED" || c.status === "FAILED";
  const waiting = needsUser(c.status) || c.status === "PAUSED";
  return (
    <header className="workbar">
      <div className="workbar-case">
        <div className="case-title-row">
          <h1 className="case-title" title={name}>{name}</h1>
          <button type="button" className="case-info-button" popoverTarget={fileInfo} aria-label="영상 파일 정보">
            <Info size={15} aria-hidden="true" />
          </button>
        </div>
        <div className="case-info" id={fileInfo} popover="auto" role="group" aria-label="영상 파일 정보">
          <strong>{name}</strong>
          <p>{specsLine}</p>
        </div>
        {/* the state is never cut: the specifications beside it give way first */}
        <div className="workbar-case-line">
          <p className={cx("case-status", waiting && "is-waiting", c.status === "FAILED" && "is-failed", c.status === "COMPLETED" && !isPartial(c) && "is-done")}>
            <span className="case-status-mark" aria-hidden="true">
              <StatusMark c={c} partial={isPartial(c)} />
            </span>
            {needsUser(c.status) ? <span className="attention">응답이 필요합니다 · </span> : null}
            {c.status === "PAUSED" ? <span className="attention">계속하려면 확인이 필요합니다 · </span> : null}
            {isPartial(c) ? "일부 구간만 실행" : STATUS_LABEL[c.status]}
          </p>
          {/* each specification stays whole: the ones that do not fit drop off the end, and the title has them all */}
          <p className="case-specs num" title={specsLine}>
            {specs.map((spec, i) => (
              <span key={spec}>{i ? ` · ${spec}` : spec}</span>
            ))}
            {note ? <span>{` — ${note}`}</span> : null}
          </p>
        </div>
      </div>
      <Stepper c={c} current={current} ended={ended} />
      <div className="workbar-end">
        {canPause ? <PauseButton c={c} /> : null}
        {c.experimentId ? (
          <Link to={`/lab/experiments/${c.experimentId}`} className="workbar-link" title="이 작업은 구간 실험의 실행입니다. 답을 마치면 결과가 그 실험에 들어갑니다">
            <FlaskConical size={14} aria-hidden="true" />
            <span>구간 실험</span>
          </Link>
        ) : null}
        <Link to={`/lab/runs/${c.id}`} className="workbar-link" title="이 작업의 에이전트 토폴로지와 메모리를 실험실에서 봅니다">
          <Activity size={14} aria-hidden="true" />
          <span>실험실에서 보기</span>
        </Link>
        {/* a case that is over has nothing left to follow: the mark is for a run still going */}
        {over ? null : <span className={cx("live-dot", live && "is-live")} role="img" title={live ? "실시간 연결됨" : "연결 대기"} aria-label={live ? "실시간 연결됨" : "연결 대기"} />}
      </div>
    </header>
  );
}

/**
 * The seven steps on one row. A step says its state with its mark and in words: a check when done, a dash and
 * 필요 없음 when it was not needed, a filled number where the case stands, with 응답 필요 or 멈춤 under the name when
 * it waits there, a cross and 실패 where the run failed.
 * `ended`: the run stopped for good after `current` (a partial run): the steps up to it are done and none is in progress.
 */
function Stepper({ c, current, ended = false }: { c: CaseDetail; current: StepId; ended?: boolean }) {
  const currentIndex = STEPS.findIndex((s) => s.id === current);
  const identitySkipped = c.identity === null && currentIndex > STEPS.findIndex((s) => s.id === "identity");
  const paused = c.status === "PAUSED";
  const failed = c.status === "FAILED";
  const waiting = needsUser(c.status) || paused;
  /** what the step the case stands on says under its name */
  const said = failed ? "실패" : paused ? "멈춤" : waiting ? "응답 필요" : "";
  return (
    <div className="workbar-steps">
      <ol className="stepper" aria-label="진행 단계">
        {STEPS.map((step, i) => {
          const done = ended ? i <= currentIndex : i < currentIndex || (c.status === "COMPLETED" && step.id === "result");
          const here = !ended && i === currentIndex && c.status !== "COMPLETED";
          const isCurrent = here && !failed;
          const isFailed = here && failed;
          const skipped = step.id === "identity" && identitySkipped;
          return (
            <li
              key={step.id}
              className={cx("step", done && "is-done", isCurrent && "is-current", skipped && "is-skipped", isCurrent && waiting && "is-waiting", isCurrent && paused && "is-paused", isFailed && "is-failed")}
              aria-current={isCurrent ? "step" : undefined}
            >
              {/* the mark: a check when done, a dash when not needed, a cross where the run failed, a pause sign where it stopped, else the number */}
              <span className="step-mark" aria-hidden="true">
                {skipped ? <Minus size={11} strokeWidth={3} /> : done ? <Check size={12} strokeWidth={3} /> : isFailed ? <X size={11} strokeWidth={3} /> : isCurrent && paused ? <Pause size={10} strokeWidth={3} /> : i + 1}
              </span>
              <span className="step-label">
                <span className="step-name">{step.label}</span>
                {done && !skipped ? <span className="sr-only"> 완료</span> : null}
                {skipped ? <span className="step-sub">필요 없음</span> : null}
                {here && said ? <span className="step-sub">{said}</span> : null}
              </span>
            </li>
          );
        })}
      </ol>
      {/* where seven steps do not fit, the same in one line; the list above stays for a screen reader */}
      <p className="stepper-short num" aria-hidden="true">
        {currentIndex + 1} / {STEPS.length} {STEPS[currentIndex].label}
        {said ? <span className="stepper-short-state"> · {said}</span> : null}
      </p>
    </div>
  );
}

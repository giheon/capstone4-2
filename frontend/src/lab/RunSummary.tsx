import { ObservationLinks } from "./ObservationSettings";
// The right panel: this run in one screen. It is always about the run, never about a node, and every figure is
// read from the folded events at the replay cursor, so a replay shows the summary as it stood then.
import { type ReactNode, useId, useState } from "react";
import { Link } from "react-router";
import { CircleX, Info, PanelRightClose, PanelRightOpen, TriangleAlert } from "lucide-react";
import type { GraphSpec, RunWaiting } from "../api/contract";
import { type LabRun, experimentPath, isStageExperimentId } from "../api/stage";
import { clock, duration, money } from "../lib/format";
import type { RunState } from "../lib/runState";
import { cx } from "../ui";
import { StatusIcon, StatusMark } from "./StatusIcon";
import { STATUS_WORD } from "./status";
import { type Attention, type SectionLabels, type SectionProgress, attention, nowStatus, results, resumedBefore, sectionProgress, totals } from "./runFacts";
import { ANSWER_LABEL } from "./useRunView";

/** rows of "주의할 것" before the rest is folded into "외 n건" */
const ATTENTION_ROWS = 4;

interface Props {
  runId: string;
  graph: GraphSpec;
  state: RunState;
  now: number;
  /** the run's entry in the run list: what it is part of (an experiment), which the events do not say */
  run?: LabRun;
  labels: SectionLabels;
  /** what a person has to answer on the service screen right now, if anything */
  answer: RunWaiting | null;
  /** select a node and bring it into view */
  onGo: (nodeId: string) => void;
  collapsed: boolean;
  beforeEnd: boolean;
  onCollapse: (collapsed: boolean) => void;
}

function Block({ name, children }: { name: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className="sum-block" aria-labelledby={id}>
      <h3 id={id} className="sum-name">
        {name}
      </h3>
      <div className="sum-content">{children}</div>
    </section>
  );
}

export function RunSummary({ runId, graph, state, now, run, labels, answer, onGo, collapsed, onCollapse, beforeEnd }: Props) {
  const [allAttention, setAllAttention] = useState(false);
  if (collapsed) {
    return (
      <aside className="summary is-collapsed" aria-label="실행 요약">
        <button type="button" className="btn btn-sm btn-ghost btn-icon" onClick={() => onCollapse(false)} aria-expanded={false} aria-label="실행 요약 펼치기" title="실행 요약 펼치기">
          <PanelRightOpen size={15} aria-hidden="true" />
        </button>
      </aside>
    );
  }
  const label = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  const path = (id: string) => {
    const parent = graph.nodes.find((n) => n.id === id)?.parent;
    return parent ? `${label(parent)} › ${label(id)}` : label(id);
  };
  const status = nowStatus(state, now);
  const sections = sectionProgress(state, now, labels);
  const rows = attention(state, graph, labels);
  const shown = allAttention ? rows : rows.slice(0, ATTENTION_ROWS);
  const produced = results(state);
  const sum = totals(state, now);
  const enteredAt = resumedBefore(state, labels);
  const node = status.node && graph.nodes.some((n) => n.id === status.node) ? status.node : null;

  return (
    <aside className="summary" aria-label="실행 요약">
      <div className="sum-head">
        <h2>실행 요약</h2>
        <button type="button" className="btn btn-sm btn-ghost btn-icon" onClick={() => onCollapse(true)} aria-expanded aria-label="실행 요약 접기" title="실행 요약 접기">
          <PanelRightClose size={15} aria-hidden="true" />
        </button>
      </div>
      <div className="sum-body">
        <Block name="지금 상태">
          <p className={cx("sum-now", `tone-${status.tone}`)} data-testid="run-now">
            <StatusMark status={status.tone} size={12}>
              {status.label}
            </StatusMark>
            {status.tone === "done" ? <span className="num"> · {status.detail}</span> : null}
            {status.tone === "running" || status.tone === "waiting" ? <span className="num"> · {clock(waitedOrRun(state, now, node))}</span> : null}
            {node && status.tone !== "waiting" ? (
              <>
                {" · "}
                <button type="button" className="link-button" onClick={() => onGo(node)}>
                  {path(node)}
                </button>
                {status.tone === "done" ? "까지 실행" : status.tone === "running" ? "" : "에서 멈춤"}
              </>
            ) : null}
          </p>
          {status.tone === "waiting" ? (
            <p className="sum-asked">
              {node ? (
                <button type="button" className="link-button" onClick={() => onGo(node)}>
                  {status.detail}
                </button>
              ) : (
                status.detail
              )}
            </p>
          ) : null}
          {status.reason ? (
            <p className="sum-reason" title={status.reason}>
              {status.reason}
            </p>
          ) : null}
          {answer && (status.tone === "waiting" || status.tone === "paused") ? (
            <Link to={`/cases/${runId}`} className="btn btn-sm btn-secondary sum-answer">
              {ANSWER_LABEL[answer]}
            </Link>
          ) : null}
        </Block>

        <Block name="구간 진행">
          <ol className="sec-list">
            {sections.map((s) => (
              <li key={s.id}>
                <SectionRow section={s} onGo={onGo} />
              </li>
            ))}
          </ol>
        </Block>

        <Block name="주의할 것">
          {rows.length === 0 ? (
            <p className="sum-none">특이 사항 없음</p>
          ) : (
            <ul className="att-list">
              {shown.map((row) => (
                <li key={row.key}>
                  <AttentionRow row={row} onGo={onGo} />
                </li>
              ))}
              {rows.length > ATTENTION_ROWS ? (
                <li>
                  <button type="button" className="link-button att-more" onClick={() => setAllAttention(!allAttention)} aria-expanded={allAttention}>
                    {allAttention ? "줄이기" : `외 ${rows.length - ATTENTION_ROWS}건`}
                  </button>
                </li>
              ) : null}
            </ul>
          )}
        </Block>

        <Block name="결과">
          {produced.length === 0 ? (
            <p className="sum-none">아직 없음</p>
          ) : (
            <dl className="sum-kv">
              {produced.map((row) => (
                <div key={row.key} data-result={row.key}>
                  <dt>{row.label}</dt>
                  <dd title={row.full}>{row.text}</dd>
                </div>
              ))}
            </dl>
          )}
        </Block>

        <Block name="합계">
          <dl className="sum-kv">
            <div>
              <dt>시간</dt>
              <dd className="num">
                {duration(sum.ms)}
                {sum.waits > 0 ? <span className="sum-sub"> · 사람 응답 대기 제외 {duration(sum.workedMs)}</span> : null}
              </dd>
            </div>
            <div>
              <dt>비용</dt>
              <dd className="num" data-testid="run-cost">
                {money(state.costUsd)} <span className="sum-sub">/ {state.costCapUsd > 0 ? `상한 ${money(state.costCapUsd)}` : "상한 없음"}</span>
              </dd>
            </div>
            <div>
              <dt>호출</dt>
              <dd className="num">
                LLM {state.llmCalls} · 도구 {state.toolCalls}
              </dd>
            </div>
            <div>
              <dt>토큰</dt>
              <dd className="num" title={state.cachedIn ? `입력 가운데 캐시 ${state.cachedIn.toLocaleString()}` : undefined}>
                입력 {state.tokensIn.toLocaleString()} · 출력 {state.tokensOut.toLocaleString()}
              </dd>
            </div>
          </dl>
        </Block>

        <Block name="출처">
          <dl className="sum-kv">
            <div>
              <dt>프로필</dt>
              <dd>
                {state.profile ? (
                  <>
                    {state.profileId ? (
                      <Link to={`/lab/profiles/${state.profileId}`} className="sum-profile">
                        {state.profile}
                      </Link>
                    ) : (
                      <span className="sum-profile">{state.profile}</span>
                    )}
                    {state.configHash ? <span className="mono sum-hash">{state.configHash}</span> : null}
                  </>
                ) : (
                  "—"
                )}
              </dd>
            </div>
            {state.forkedFrom ? (
              <div>
                <dt>이어 감</dt>
                <dd>
                  <Link to={`/lab/runs/${state.forkedFrom}`} className="mono">
                    {state.forkedFrom}
                  </Link>
                  {enteredAt ? <span className="sum-sub"> · ‘{enteredAt}’ 앞에서</span> : null}
                </dd>
              </div>
            ) : null}
            {run?.experimentId ? (
              <div>
                <dt>실험</dt>
                <dd title={run.variant ? `조합: ${run.variant}` : undefined}>
                  <Link to={experimentPath(run.experimentId)}>{isStageExperimentId(run.experimentId) ? "구간 실험" : "평가 실험"}</Link>
                  {run.variant ? <span className="sum-sub"> · 조합: {run.variant}</span> : null}
                </dd>
              </div>
            ) : null}
          </dl>
          {!beforeEnd && <ObservationLinks caseId={runId} />}
        </Block>
      </div>
    </aside>
  );
}

/** how long the node the run stands at has been running or waiting */
function waitedOrRun(state: RunState, now: number, node: string | null): number {
  const startedAt = node ? state.nodes[node]?.startedAt : undefined;
  return startedAt === undefined ? now : now - startedAt;
}

/** a section that stands still or failed says how long: a stopwatch while it may still go on, an amount once it cannot */
const TIMED: SectionProgress["status"][] = ["running", "waiting", "paused", "error"];

function SectionRow({ section, onGo }: { section: SectionProgress; onGo: (id: string) => void }) {
  const { status, ms } = section;
  const settled = status === "done" || status === "reused";
  return (
    <button type="button" className={cx("sec-row", `st-${status}`)} onClick={() => onGo(section.main)} data-section={section.id} data-status={status}>
      <StatusIcon status={status} size={12} label={null} />
      <span className="sec-name">{section.label}</span>
      {settled ? (
        <>
          <span className="sec-time num" title={section.waitMs > 0 ? `사람 응답 대기 ${duration(section.waitMs)} 포함` : undefined}>
            {/* a check says "done"; a section taken whole from the step store says so in words */}
            {status === "reused" ? `${STATUS_WORD.reused} ` : <span className="sr-only">{STATUS_WORD.done} </span>}
            {ms === null ? "" : duration(ms)}
          </span>
          <span className="sec-cost num">{section.costUsd > 0 ? money(section.costUsd) : "—"}</span>
        </>
      ) : (
        <span className="sec-word num">
          {STATUS_WORD[status]}
          {ms !== null && TIMED.includes(status) ? ` ${status === "error" ? duration(ms) : clock(ms)}` : ""}
        </span>
      )}
    </button>
  );
}

const TONE_ICON = { error: CircleX, warn: TriangleAlert, info: Info } as const;

function AttentionRow({ row, onGo }: { row: Attention; onGo: (id: string) => void }) {
  const Icon = TONE_ICON[row.tone];
  const body = (
    <>
      <Icon size={12} className="att-icon" aria-hidden="true" />
      <span>{row.text}</span>
    </>
  );
  return row.node ? (
    <button type="button" className={cx("att-row", `tone-${row.tone}`)} onClick={() => onGo(row.node as string)}>
      {body}
    </button>
  ) : (
    <span className={cx("att-row", `tone-${row.tone}`)}>{body}</span>
  );
}

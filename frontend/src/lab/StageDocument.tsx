// 단계별 입력 · 출력: the run as a document that is read by scrolling. The five sections in pipeline order; in
// each, one block per node: what went in, what came out, how it was processed, and what went wrong. Nothing has
// a height of its own and nothing is cut: text wraps, long single items unfold in place.
//
// Structured results (facts, questions, requirements, decisions, …) are the case's own, read whole from the case
// API; per-call content (messages, tool arguments and results) is the run's event record. A node's results are
// shown only once the folded events say the node ran at the replay cursor, so a replay never shows the future.
import { type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router";
import { ArrowUp } from "lucide-react";
import type { BudgetKey, CaseDetail, GraphNodeSpec, GraphSpec } from "../api/contract";
import { useCase, useCaseLive } from "../api/hooks";
import { useSections } from "../api/stage";
import { clock, duration, money } from "../lib/format";
import { type LlmCall, type MemoryItem, REUSE_CHANNEL, type RunState, messageNode, withinNode } from "../lib/runState";
import { cx } from "../ui";
import { StatusIcon } from "./StatusIcon";
import { KIND_LABEL as PART_KIND } from "./pipelineParts";
import { SECTIONS, SECTION_WORD, STATUS_WORD, type SectionLabels, type SectionProgress, type ViewStatus, asked, nodeProcess, sectionIdOf, sectionProgress, viewStatus } from "./runFacts";
import { Defs, Group, Structured, Whole, parsedJson, stageInput, stageOutput } from "./stageResults";

const KIND_LABEL: Record<GraphNodeSpec["kind"], string> = {
  start: "시작",
  end: "종료",
  step: "단계",
  subgraph: "서브그래프",
  agent: "에이전트",
  model: "모델 호출",
  tool: "도구",
  human: "사람 응답",
  validator: "검증기",
};

const BUDGET_LABEL: Record<BudgetKey, string> = { tool_calls: "도구 호출", searches: "검색", question_rounds: "질문 라운드", retries: "검증 재시도" };

const ROLE_LABEL: Record<MemoryItem["role"], string> = {
  system: "시스템 프롬프트",
  user: "파이프라인 메시지", // written by the pipeline's code (the brief, a validator's note), not by a person
  assistant: "모델의 답",
  tool: "도구 결과",
  call: "도구 호출",
};

interface Props {
  runId: string;
  graph: GraphSpec;
  state: RunState;
  now: number;
  labels: SectionLabels;
  selected: string | null;
  /** the latest explicit pick of a node: each one brings that node's block into view */
  picked: { id: string; seq: number } | null;
  /** a replay whose cursor stands before the end of the record */
  beforeEnd: boolean;
  /** open the event log on a node's events */
  onEvents: (id: string) => void;
  /** the document has its content (the events and the case's results): what is below it stands where it will stay */
  onReady: () => void;
}

/** what every block needs to know about the run */
interface Ctx {
  graph: GraphSpec;
  state: RunState;
  now: number;
  detail: CaseDetail | undefined;
  selected: string | null;
  onEvents: (id: string) => void;
  /** node id → the steps it reads the results of (the server's own table) */
  upstream: Map<string, string[]>;
}

function ran(status: ViewStatus): boolean {
  return status !== "idle" && status !== "resumed";
}

/** the node's own work is over: its output can be shown */
function settled(status: ViewStatus): boolean {
  return status === "done" || status === "reused" || status === "error";
}

export function StageDocument({ runId, graph, state, now, labels, selected, picked, beforeEnd, onEvents, onReady }: Props) {
  useCaseLive(runId);
  const detail = useCase(runId);
  const sections = useSections();
  const root = useRef<HTMLElement>(null);
  const progress = sectionProgress(state, now, labels);
  const upstream = new Map((sections.data ?? []).flatMap((s) => s.steps).map((step) => [step.node, step.after] as const));
  const ctx: Ctx = { graph, state, now, detail: detail.data, selected, onEvents, upstream };

  // A pick brings the node's block to the top of the window. The blocks above it grow when the case's results
  // arrive, so the first pick of a page opened by link waits for both the events and those results.
  const ready = state.lastSeq > 0 && !detail.isLoading;
  const shown = useRef(0);
  useEffect(() => {
    if (ready) onReady();
    // once, when the content first stands
  }, [ready]);
  useEffect(() => {
    // the address follows a pick a moment later: wait until the selection is the picked node
    if (!picked || picked.seq === shown.current || picked.id !== selected || !ready) return;
    shown.current = picked.seq;
    const find = (selector: string) => root.current?.querySelector<HTMLElement>(selector);
    const node = (id: string) => find(`[data-node="${CSS.escape(id)}"]`);
    // a node inside an agent that left no record of its own is found at the agent; one of a section that did not
    // run here at the section's one line
    const target = node(picked.id) ?? node(picked.id.split("/")[0]) ?? find(`[data-section="${sectionIdOf(picked.id) ?? ""}"]`);
    target?.scrollIntoView({ block: "start", behavior: "instant" });
  }, [picked, selected, ready]);

  return (
    <section className="run-block stages" ref={root} aria-labelledby="stages-title">
      <header className="run-block-head">
        <h2 id="stages-title" className="run-block-title">
          단계별 입력 · 출력
        </h2>
        {detail.isError ? <span className="run-block-note">이 실행의 케이스 결과를 불러오지 못해, 이벤트에 남은 내용만 보입니다.</span> : null}
      </header>
      {progress.map((section, i) => (
        <StageSection key={section.id} section={section} nodes={SECTIONS[i].nodes} ctx={ctx} beforeEnd={beforeEnd} />
      ))}
    </section>
  );
}

function toTop() {
  window.scrollTo({ top: 0, behavior: "instant" });
}

function StageSection({ section, nodes, ctx, beforeEnd }: { section: SectionProgress; nodes: string[]; ctx: Ctx; beforeEnd: boolean }) {
  const { graph, state } = ctx;
  const specs = nodes.flatMap((id) => graph.nodes.find((n) => n.id === id) ?? []);
  const statuses = specs.map((spec) => viewStatus(state, spec.id));
  const anyRan = statuses.some(ran);
  const from = state.resumed?.from;
  return (
    <section className="stage" aria-labelledby={`stage-${section.id}`} data-section={section.id} data-status={section.status}>
      <header className="stage-head">
        <h3 id={`stage-${section.id}`} className="stage-title">
          {section.label}
        </h3>
        <span className={cx("stage-status", `st-${section.status}`)}>
          <StatusIcon status={section.status === "paused" ? "waiting" : section.status} size={12} />
          {SECTION_WORD[section.status]}
        </span>
        {section.ms !== null ? (
          <span className="stage-figure num">
            {duration(section.ms)}
            {section.waitMs >= 1000 ? ` (사람 응답 대기 ${duration(section.waitMs)} 포함)` : ""}
          </span>
        ) : null}
        {section.costUsd > 0 ? <span className="stage-figure num">{money(section.costUsd)}</span> : null}
        <button type="button" className="btn btn-sm btn-ghost stage-top" onClick={toTop}>
          <ArrowUp size={13} aria-hidden="true" />
          그래프로
        </button>
      </header>
      {beforeEnd && anyRan ? <p className="stage-note">재생 위치가 실행의 끝보다 앞입니다. 아래 표와 목록은 이 실행이 끝난 뒤의 결과이고, 대화와 호출 기록만 재생 위치까지입니다.</p> : null}
      {!anyRan ? (
        // a section nothing of which ran here is one line, not a column of empty blocks
        <p className="stage-skip">
          {statuses.every((s) => s === "resumed") ? (
            <>
              이어 감 — 앞 실행의 결과를 씀
              {from ? (
                <>
                  {" · "}
                  <Link to={`/lab/runs/${from}`} className="mono">
                    {from}
                  </Link>
                </>
              ) : null}
            </>
          ) : (
            "미실행"
          )}
        </p>
      ) : (
        specs.map((spec) => <NodeBlock key={spec.id} spec={spec} ctx={ctx} />)
      )}
    </section>
  );
}

/** a node that did not run in this run: one muted line */
function SkippedNode({ spec, status, ctx }: { spec: GraphNodeSpec; status: ViewStatus; ctx: Ctx }) {
  const from = ctx.state.resumed?.from;
  return (
    <p className={cx("nb-skip", ctx.selected === spec.id && "is-selected")} data-node={spec.id}>
      <StatusIcon status={status} size={12} />
      <span className="nb-skip-name">{spec.label}</span>
      {status === "resumed" ? (
        <>
          이어 감 — 앞 실행의 결과를 씀
          {from ? (
            <Link to={`/lab/runs/${from}?node=${encodeURIComponent(spec.id)}`} className="mono">
              {from}
            </Link>
          ) : null}
        </>
      ) : (
        "미실행"
      )}
    </p>
  );
}

/** the newest thing a node put into the state */
function lastWriteBy(state: RunState, nodeId: string) {
  let found: { channel: string; summary: string; t: number; seq: number } | null = null;
  for (const channel of Object.values(state.channels)) {
    if (channel.name === REUSE_CHANNEL) continue;
    for (const entry of channel.history) {
      if (entry.writer === nodeId && (!found || entry.seq > found.seq)) found = { channel: channel.name, summary: entry.summary, t: entry.t, seq: entry.seq };
    }
  }
  return found;
}

/** how long the model call took: what the run measured, else the length of the node's task it happened in */
function callDuration(state: RunState, call: LlmCall): string {
  if (call.ms > 0) return duration(call.ms);
  const task = state.tasks.find((t) => t.node === call.node && t.startSeq < call.seq && (t.endSeq === undefined || t.endSeq > call.seq));
  return task?.end !== undefined ? duration(task.end - task.start) : "—";
}

interface Turn {
  call: LlmCall;
  /** what was added to the conversation before this call: the first brief, tool results, answers, a validator's note */
  input: MemoryItem[];
  /** what the model answered with: tool calls, and text when the run recorded any */
  output: MemoryItem[];
}

/**
 * An agent's conversation cut at each call of its model. What the model said (tool calls, text) belongs to the
 * call it follows; everything else (results, answers, notes) is what the next call was newly given. What comes
 * after the last call has no call to belong to (`rest`), as does everything when the run recorded no call.
 */
function turnsOf(conversation: MemoryItem[], calls: LlmCall[]): { turns: Turn[]; rest: MemoryItem[] } {
  const ordered = [...calls].sort((a, b) => a.seq - b.seq);
  const turns: Turn[] = ordered.map((call) => ({ call, input: [], output: [] }));
  const rest: MemoryItem[] = [];
  for (const item of conversation) {
    const after = ordered.filter((call) => call.seq < item.seq).length - 1; // the call this item follows
    const said = item.role === "call" || item.role === "assistant";
    if (said && after >= 0) turns[after].output.push(item);
    else if (!said && after + 1 < turns.length) turns[after + 1].input.push(item);
    else rest.push(item);
  }
  return { turns, rest };
}

/** what a message is called: a tool the graph hands over to a person (an interrupt) is a question to them and their answer */
function roleLabel(graph: GraphSpec, agent: string, m: MemoryItem): string {
  const owner = messageNode(agent, m.role, m.tool);
  const human = graph.edges.some((e) => e.source === owner && e.kind === "interrupt");
  if (human && m.role === "call") return "사용자에게 질문";
  if (human && m.role === "tool") return "사용자 답변";
  return ROLE_LABEL[m.role];
}

/** one turn in a line: what came in → what the model called */
function gist(graph: GraphSpec, agent: string, turn: Turn): string {
  const name = (m: MemoryItem) => (m.tool ? `${roleLabel(graph, agent, m)}(${m.tool})` : roleLabel(graph, agent, m));
  const once = (items: MemoryItem[]) => {
    const count = new Map<string, number>();
    for (const m of items) count.set(name(m), (count.get(name(m)) ?? 0) + 1);
    return [...count].map(([label, n]) => (n > 1 ? `${label} ×${n}` : label)).join(" + ");
  };
  return `${once(turn.input) || "새 입력 없음"} → ${once(turn.output) || "기록된 출력 없음"}`;
}

function ConvList({ items, agent, graph, selected }: { items: MemoryItem[]; agent: string; graph: GraphSpec; selected: string | null }) {
  return (
    <ol className="conv">
      {items.map((m) => {
        const owner = messageNode(agent, m.role, m.tool);
        const args = m.role === "call" && m.text ? parsedJson(m.text) : undefined;
        return (
          <li key={m.seq} className={cx("conv-item", `role-${m.role}`, selected === owner && owner !== agent && "is-selected")} data-node={owner === agent ? undefined : owner} data-seq={m.seq}>
            <p className="conv-head">
              <span className="conv-role">{roleLabel(graph, agent, m)}</span>
              {m.tool ? <span className="mono conv-tool">{m.tool}</span> : null}
              <span className="conv-time mono num">{clock(m.t)}</span>
            </p>
            {!m.text ? (
              <p className="doc-none">인자 없음</p>
            ) : args !== undefined && typeof args === "object" && args !== null ? (
              <div className="doc-text conv-args">
                <Structured value={args} />
              </div>
            ) : (
              <Whole text={m.text} mono={m.role === "call"} folded={m.role === "system"} label={m.role === "system" ? "시스템 프롬프트 전체 보기" : "전체 보기"} />
            )}
          </li>
        );
      })}
    </ol>
  );
}

function NodeBlock({ spec, ctx, step = false }: { spec: GraphNodeSpec; ctx: Ctx; step?: boolean }) {
  const { graph, state, now, detail, selected, onEvents } = ctx;
  const status = viewStatus(state, spec.id);
  if (!ran(status)) return <SkippedNode spec={spec} status={status} ctx={ctx} />;

  const run = state.nodes[spec.id];
  const process = nodeProcess(state, spec);
  const label = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  const cost = state.llm.reduce((sum, call) => (withinNode(spec.id, call.node) ? sum + call.costUsd : sum), 0);
  const isAgent = spec.kind === "agent";
  const waits = spec.kind === "human" ? state.waits.filter((w) => w.node === spec.id) : [];
  const answered = waits.filter((w) => w.end !== undefined);
  const validations = state.validations.filter((v) => withinNode(spec.id, v.node));
  const reuse = state.reuse[spec.id] ?? [];
  const conversation = isAgent ? (state.memory[spec.id] ?? []) : [];
  const turns = turnsOf(conversation, isAgent ? process.calls : []);
  const inner = spec.kind === "subgraph" ? graph.nodes.filter((n) => n.view === spec.drill) : [];
  const mark = (id: string) => (selected === id ? "is-selected" : undefined);

  /* ----- input ----- */
  const reads = spec.reads.map((name) => ({ name, channel: state.channels[name] })).filter((r) => r.channel);
  // a step of the perception subgraph names no channels: what it reads is the result of the steps in front of it
  const before = spec.reads.length ? [] : (ctx.upstream.get(spec.id) ?? []).map((id) => ({ id, wrote: lastWriteBy(state, id) }));
  const structuredIn = detail ? stageInput(spec.id, detail) : null;

  /* ----- output ----- */
  const written = new Set<string>(run?.writes ?? []);
  for (const channel of Object.values(state.channels)) {
    if (channel.name !== REUSE_CHANNEL && channel.history.some((h) => withinNode(spec.id, h.writer))) written.add(channel.name);
  }
  const outputs = [...written].flatMap((name) => {
    const channel = state.channels[name];
    if (!channel) return [];
    const index = channel.history.map((h) => withinNode(spec.id, h.writer)).lastIndexOf(true);
    return [{ name, channel, mine: index >= 0 ? { version: index + 1, ...channel.history[index] } : null }];
  });
  const bare = [...written].filter((name) => !state.channels[name]);
  const structuredOut = detail && (settled(status) || (spec.kind === "human" && answered.length > 0)) ? stageOutput(spec.id, detail) : null;

  /* ----- problems ----- */
  const problems: { key: string; text: string }[] = [];
  const stopped = status === "error" && state.status === "FAILED" ? [...state.activity].reverse().find((a) => a.tone === "warn") : undefined;
  if (status === "error") problems.push({ key: "failed", text: stopped ? `이 노드에서 실행이 멈췄습니다: ${stopped.text}` : "이 노드가 실패했습니다. 이유는 이벤트에 기록되지 않았습니다." });
  for (const v of validations) {
    if (v.ok) continue;
    for (const issue of v.issues) problems.push({ key: `v${v.seq}:${issue}`, text: `${clock(v.t)} ${label(v.node)} 되돌림 · ${issue}` });
  }
  for (const call of state.tools) {
    if (call.ok === false && withinNode(spec.id, `${call.agent}/${call.tool}`)) problems.push({ key: `t${call.seq}`, text: `${clock(call.start)} ${call.tool} 호출 실패 · ${call.text ?? call.summary ?? ""}` });
  }
  if ((spec.kind === "step" || spec.kind === "human") && run && run.runs > 1) problems.push({ key: "again", text: `${run.runs}회 실행했습니다 (다시 실행 ${run.runs - 1}회).` });
  const retries = isAgent ? state.budgets[spec.id]?.retries : undefined;
  if (retries && retries.used > 0) problems.push({ key: "retries", text: `검증 재시도 ${retries.used}/${retries.limit}회를 썼습니다.` });

  // texts of a run recorded before the record kept them whole end in an ellipsis: said once for the block
  const texts = [...conversation.map((m) => m.text), ...waits.flatMap((w) => [w.summary, w.resume ?? ""])];
  const wasCut = texts.some((text) => text.endsWith("…"));

  const lastWait = waits[waits.length - 1];
  // the "part" of a person's node is whoever answered
  const part = spec.kind === "human" ? (!lastWait ? "" : lastWait.end === undefined ? "응답 대기 중" : lastWait.auto ? "자동 응답" : "사람 응답") : process.caption;
  const hasProcess = process.parts.length > 0 || reuse.length > 0 || process.calls.length > 0 || waits.length > 0 || validations.length > 0 || isAgent;
  const hasInput = !!structuredIn || waits.length > 0 || reads.length > 0 || before.length > 0;
  const hasOutput = !!structuredOut || answered.length > 0 || outputs.length > 0 || bare.length > 0;
  const Heading = step ? "h5" : "h4";

  return (
    <article className={cx("nb", step && "nb-step", selected === spec.id && "is-selected")} data-node={spec.id} data-status={status}>
      <header className="nb-head">
        <span className={cx("nb-status", `st-${status}`)}>
          <StatusIcon status={status} size={12} />
          {STATUS_WORD[status]}
        </span>
        <Heading className="nb-title">{spec.label}</Heading>
        <span className="nb-kind">{KIND_LABEL[spec.kind]}</span>
        {part ? (
          <span className="nb-part">
            <span className="nb-part-name">{part}</span>
            {process.skipped ? " · 이 프로필에서 생략" : process.uncalled ? " · 이번 실행에서 호출 없음" : ""}
          </span>
        ) : null}
        <span className="nb-run num">
          실행 {run?.runs ?? 0}회 · {status === "running" || status === "waiting" ? clock((run?.totalMs ?? 0) + (run?.startedAt !== undefined ? now - run.startedAt : 0)) : duration(run?.totalMs ?? 0)}
          {cost > 0 ? ` · ${money(cost)}` : ""}
        </span>
        <button type="button" className="btn btn-sm btn-ghost nb-events" onClick={() => onEvents(spec.id)}>
          이벤트
        </button>
      </header>
      {wasCut ? <p className="nb-cut">‘…’로 끝나는 글은 기록될 때 잘린 것입니다 (이전 실행: 잘린 채 기록됨).</p> : null}

      <div className="nb-io">
        <section className="nb-col" aria-label={`${spec.label} 입력`}>
          <h5 className="nb-col-title">입력</h5>
          {waits.length ? (
            <Group title="물은 때와 내용">
              <ul className="doc-plain">
                {waits.map((w) => (
                  <li key={`${w.id}-${w.seq}`}>
                    <span className="mono num">{clock(w.start)}</span> {asked(w)}
                  </li>
                ))}
              </ul>
            </Group>
          ) : null}
          {structuredIn}
          {before.length ? (
            <Group title="앞 단계의 결과">
              <Defs rows={before.map(({ id, wrote }) => [label(id), wrote ? wrote.summary : <span className="muted">{state.resumed ? "이 실행의 기록에 없음 (앞 실행에서 온 값)" : "아직 쓰이지 않음"}</span>] as [string, ReactNode])} />
            </Group>
          ) : null}
          {reads.length ? (
            <Group title="읽은 상태 채널">
              <ChannelDefs rows={reads.map(({ name, channel }) => ({ name, meta: `v${channel.version} · ${channel.writer} · ${clock(channel.t)}`, summary: channel.summary }))} />
            </Group>
          ) : null}
          {hasInput ? null : <p className="doc-none">이 노드가 무엇을 읽는지는 그래프와 이벤트에 기록되지 않습니다.</p>}
        </section>

        <section className="nb-col" aria-label={`${spec.label} 출력`}>
          <h5 className="nb-col-title">출력</h5>
          {answered.length ? (
            <Group title="답한 때와 내용">
              <ul className="doc-plain">
                {answered.map((w) => (
                  <li key={`${w.id}-${w.seq}`}>
                    <span className="mono num">{clock(w.end ?? 0)}</span> {w.auto ? "자동 응답" : "사람 응답"} · {w.resume}
                  </li>
                ))}
              </ul>
            </Group>
          ) : null}
          {structuredOut}
          {outputs.length || bare.length ? (
            <Group title="쓴 상태 채널">
              {outputs.length ? <ChannelDefs rows={outputs.map(({ name, channel, mine }) => ({ name, meta: mine ? `v${mine.version} · ${clock(mine.t)}` : `v${channel.version} · ${channel.writer} 기록 · ${clock(channel.t)}`, summary: mine ? mine.summary : channel.summary }))} /> : null}
              {bare.length ? (
                <p className="doc-none">
                  요약 없이 쓴 채널: <span className="mono">{bare.join(", ")}</span>
                </p>
              ) : null}
            </Group>
          ) : null}
          {hasOutput ? null : <p className="doc-none">{settled(status) ? "이 노드가 쓴 것은 이벤트에 기록되지 않았습니다." : "아직 끝나지 않았습니다."}</p>}
        </section>
      </div>

      {hasProcess ? (
        <section className="nb-process" aria-label={`${spec.label} 처리`}>
          <h5 className="nb-col-title">처리</h5>
          {process.parts.length ? (
            <Group title="쓴 부품">
              <Defs rows={process.parts.map((p) => [p.slotLabel, <>{p.label}<span className="doc-meta">{PART_KIND[p.kind]}</span></>] as [string, ReactNode])} />
              {process.recorded.length ? <p className="doc-para">호출에 기록된 모델: {process.recorded.join(", ")}</p> : null}
            </Group>
          ) : null}
          {reuse.length ? (
            <Group title="저장된 결과 재사용">
              <ul className="doc-plain">
                {reuse.map((hit) => (
                  <li key={hit.seq}>
                    {hit.step ? <span className="mono">{hit.step}</span> : null} {hit.summary}
                    {hit.source ? (
                      <>
                        {" · 계산한 실행 "}
                        <Link to={`/lab/runs/${hit.source}`} className="mono">
                          {hit.source}
                        </Link>
                      </>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Group>
          ) : null}
          {waits.length ? (
            <Group title="기다린 시간">
              <ul className="doc-plain">
                {waits.map((w) => (
                  <li key={`${w.id}-${w.seq}`}>
                    <span className="mono num">{clock(w.start)}</span>부터 <span className="num">{duration((w.end ?? now) - w.start)}</span> · {w.end === undefined ? "응답 대기 중" : w.auto ? "시스템이 자동으로 답함" : "사람이 답함"}
                  </li>
                ))}
              </ul>
            </Group>
          ) : null}
          {isAgent && state.budgets[spec.id] ? (
            <Group title="예산">
              <dl className="doc-budgets">
                {(Object.keys(BUDGET_LABEL) as BudgetKey[]).flatMap((key) => {
                  const b = state.budgets[spec.id]?.[key];
                  return b ? (
                    <div key={key} className={cx(b.limit > 0 && b.used >= b.limit && "is-spent")}>
                      <dt>{BUDGET_LABEL[key]}</dt>
                      <dd className="mono num">
                        {b.used}/{b.limit}
                      </dd>
                    </div>
                  ) : (
                    []
                  );
                })}
              </dl>
            </Group>
          ) : null}
          {process.calls.length && !isAgent ? (
            <div className="doc-anchor">
              <Group title="LLM 호출" note={`${process.calls.length}회`}>
                <table className="doc-table doc-calls">
                  <thead>
                    <tr>
                      <th scope="col">차례</th>
                      <th scope="col">시각</th>
                      <th scope="col">모델</th>
                      <th scope="col" className="num">
                        입력 토큰
                      </th>
                      <th scope="col" className="num">
                        출력 토큰
                      </th>
                      <th scope="col" className="num">
                        비용
                      </th>
                      <th scope="col" className="num">
                        걸린 시간
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {process.calls.map((c, i) => (
                      <tr key={c.seq}>
                        <th scope="row" className="mono num">
                          {i + 1}
                        </th>
                        <td className="mono num">{clock(c.t)}</td>
                        <td>{c.model}</td>
                        <td className="mono num">
                          {c.tokensIn.toLocaleString()}
                          {c.cachedIn ? <span className="doc-sub">캐시 {c.cachedIn.toLocaleString()}</span> : null}
                        </td>
                        <td className="mono num">{c.tokensOut.toLocaleString()}</td>
                        <td className="mono num">{money(c.costUsd)}</td>
                        <td className="mono num">{callDuration(state, c)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Group>
            </div>
          ) : null}
          {validations.length ? (
            <div className={cx("doc-anchor", isAgent && mark(`${spec.id}/validate`))} data-node={isAgent ? `${spec.id}/validate` : undefined}>
              <Group title="검사" note={`${validations.length}회`}>
                <ul className="doc-plain">
                  {validations.map((v) => (
                    <li key={v.seq}>
                      <span className="mono num">{clock(v.t)}</span> {label(v.node)} — {v.ok ? "통과" : `되돌림 (지적 ${v.issues.length}건)`}
                    </li>
                  ))}
                </ul>
              </Group>
            </div>
          ) : null}
          {isAgent ? (
            <div className={cx("doc-anchor", "doc-turns", mark(`${spec.id}/model`))} data-node={`${spec.id}/model`}>
              <Group
                title="추론"
                note={conversation.length ? `모델 호출 ${turns.turns.length}회 · 도구 호출 ${conversation.filter((m) => m.role === "call").length}` : undefined}
              >
                {conversation.length === 0 ? (
                  <p className="doc-none">이 실행에서 이 에이전트는 모델과 주고받은 것이 없습니다.</p>
                ) : (
                  <>
                    <p className="doc-note">
                      모델을 한 번 부를 때마다 한 회차입니다. 회차마다 그때 새로 들어간 것(입력)과 모델이 정한 것(출력)을 적습니다. 모델에는 앞 회차의 대화 전체가 매번 다시 들어가므로 입력 토큰은
                      회차가 갈수록 늘고, 여기에는 새로 더해진 것만 보입니다. 이 모델은 글로 답하지 않고 도구 호출로 결과를 냅니다. 판단은 마지막 도구 호출의 인자에 들어 있습니다.
                    </p>
                    <ol className="turns">
                      {turns.turns.map((turn, index) => (
                        <li key={turn.call.seq} className="turn" data-turn={index + 1}>
                          <p className="turn-head">
                            <strong>추론 {index + 1}회차</strong>
                            <span className="mono num">{clock(turn.call.t)}</span>
                            <span>{turn.call.model}</span>
                            <span className="mono num">
                              입력 {turn.call.tokensIn.toLocaleString()} · 출력 {turn.call.tokensOut.toLocaleString()} 토큰 · {money(turn.call.costUsd)}
                              {callDuration(state, turn.call) !== "—" ? ` · ${callDuration(state, turn.call)}` : ""}
                            </span>
                          </p>
                          <p className="turn-gist">{gist(graph, spec.id, turn)}</p>
                          <div className="turn-io">
                            <section className="turn-col" aria-label={`추론 ${index + 1}회차 입력`}>
                              <h6 className="turn-title">{index === 0 ? "입력 — 처음 받은 것" : "입력 — 이번에 새로 받은 것"}</h6>
                              {turn.input.length ? <ConvList items={turn.input} agent={spec.id} graph={graph} selected={selected} /> : <p className="doc-none">새로 받은 것 없이 다시 불렸습니다.</p>}
                            </section>
                            <section className="turn-col" aria-label={`추론 ${index + 1}회차 출력`}>
                              <h6 className="turn-title">출력 — 모델이 정한 것</h6>
                              {turn.output.length ? <ConvList items={turn.output} agent={spec.id} graph={graph} selected={selected} /> : <p className="doc-none">도구를 부르지 않았고, 답의 본문은 기록에 없습니다.</p>}
                            </section>
                          </div>
                        </li>
                      ))}
                    </ol>
                    {turns.rest.length ? (
                      <div className="turn-rest">
                        <h6 className="turn-title">{turns.turns.length ? "마지막 호출 뒤에 돌아온 것" : "주고받은 것"}</h6>
                        <ConvList items={turns.rest} agent={spec.id} graph={graph} selected={selected} />
                      </div>
                    ) : null}
                  </>
                )}
              </Group>
            </div>
          ) : null}
        </section>
      ) : null}

      {inner.length ? (
        <section className="nb-steps" aria-label={`${spec.label} 내부 단계`}>
          <h5 className="nb-col-title">내부 단계</h5>
          {inner.map((n) => (
            <NodeBlock key={n.id} spec={n} ctx={ctx} step />
          ))}
        </section>
      ) : null}

      {problems.length ? (
        <section className="nb-problems" aria-label={`${spec.label} 문제`}>
          <h5 className="nb-col-title">문제</h5>
          <ul className="doc-plain">
            {problems.map((p) => (
              <li key={p.key}>{p.text}</li>
            ))}
          </ul>
        </section>
      ) : null}
    </article>
  );
}

/** state channels: their name and version, then what they held */
function ChannelDefs({ rows }: { rows: { name: string; meta: string; summary: string }[] }) {
  return (
    <dl className="doc-channels">
      {rows.map((row) => (
        <div key={row.name}>
          <dt>
            <span className="mono doc-channel">{row.name}</span>
            <span className="doc-meta mono num">{row.meta}</span>
          </dt>
          <dd>{row.summary}</dd>
        </div>
      ))}
    </dl>
  );
}

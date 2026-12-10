// What the topology screen says about a run, derived from the folded events (`RunState`) and nothing else: the
// status a node or a section shows, the parts a node used in this run, what needs attention, what the run
// produced. The graph cards, the summary panel and the node sheet all read these, so they cannot disagree, and a
// replay shows them as of its cursor.
import type { BudgetKey, GraphNodeSpec, GraphSpec, RunComponent } from "../api/contract";
import { type LlmCall, type NodeRun, type RunState, type WaitSpan, withinNode } from "../lib/runState";
import { clock, money } from "../lib/format";

/* ---------- sections ---------- */

interface SectionNodes {
  id: string;
  /** used until the server's own labels have loaded */
  label: string;
  /** the node a click on the section goes to */
  main: string;
  /** top-level graph nodes of the section, in the order the pipeline runs them; a node's inner nodes belong with it */
  nodes: string[];
}

/** the one table that places graph nodes in the pipeline's sections */
export const SECTIONS: SectionNodes[] = [
  { id: "perception", label: "영상 정보 추출", main: "perceive", nodes: ["ingest", "perceive"] },
  { id: "analysis", label: "법률 분석", main: "legal_analyst", nodes: ["await_identity", "legal_analyst", "await_answers"] },
  { id: "plan", label: "계획", main: "plan", nodes: ["plan", "review_guide"] },
  { id: "review", label: "검토 · 감사", main: "auditor", nodes: ["await_review", "auditor", "await_audit_confirm"] },
  { id: "render", label: "렌더 · 검증", main: "render_original", nodes: ["render_original", "verify_output", "report"] },
];

const ORDER = SECTIONS.flatMap((s) => s.nodes);
const LAST_NODE = ORDER[ORDER.length - 1];

/**
 * Nodes the table does not list as a section's own, placed where the node they lead into is. A run that continues
 * in front of the people check enters at `intake` (the node is in the graph whether the check is on or off), and
 * without this it had no place in the order: nothing before it was shown as carried over.
 */
const PLACED_AT: Record<string, string> = { intake: "legal_analyst", await_intake: "legal_analyst" };

/** the top-level node a node sits in: `perceive/ocr` → `perceive`, `legal_analyst/model` → `legal_analyst` */
function top(nodeId: string): string {
  const node = nodeId.split("/")[0];
  return PLACED_AT[node] ?? node;
}

function sectionIndex(nodeId: string): number {
  return SECTIONS.findIndex((s) => s.nodes.includes(top(nodeId)));
}

/** the id of the section a node belongs to */
export function sectionIdOf(nodeId: string): string | undefined {
  return SECTIONS[sectionIndex(nodeId)]?.id;
}

/** the server's section labels by id, over the table's own */
export type SectionLabels = Record<string, string>;

function sectionLabel(index: number, labels: SectionLabels): string {
  const section = SECTIONS[index];
  return section ? (labels[section.id] ?? section.label) : "";
}

/** the section a run that continues from a checkpoint entered in ("" when the run does not say where it entered) */
export function resumedBefore(state: RunState, labels: SectionLabels): string {
  const entry = state.resumed?.entry;
  return entry ? sectionLabel(sectionIndex(entry), labels) : "";
}

/* ---------- status ---------- */

/**
 * What a node shows. `idle` is "has not run" and nothing else: waiting is only ever waiting for a person.
 * `reused`: the result came from the step store. `resumed`: the run continues from a checkpoint behind this node.
 */
export type ViewStatus = "idle" | "running" | "waiting" | "done" | "reused" | "resumed" | "error";

export const STATUS_WORD: Record<ViewStatus, string> = {
  idle: "미실행",
  running: "실행 중",
  waiting: "응답 대기",
  done: "완료",
  reused: "재사용",
  resumed: "이어 감",
  error: "실패",
};

/** a run that continues from a checkpoint entered behind this node: its result came with the checkpoint */
function carriedOver(state: RunState, nodeId: string): boolean {
  const entry = state.resumed?.entry;
  if (!entry) return false;
  const at = ORDER.indexOf(top(entry));
  const here = ORDER.indexOf(top(nodeId));
  return here >= 0 && here < at;
}

/** the node's whole result was taken from the step store (a node may also reuse only one of its steps) */
function tookStored(state: RunState, nodeId: string): boolean {
  const name = nodeId.split("/").pop();
  return (state.reuse[nodeId] ?? []).some((hit) => !hit.step || hit.step === name);
}

export function viewStatus(state: RunState, nodeId: string): ViewStatus {
  const run = state.nodes[nodeId];
  if (!run || run.status === "idle") return carriedOver(state, nodeId) ? "resumed" : "idle";
  if (run.status === "cached") return "reused";
  // a node still open when the run ended is where a failed run stopped
  if (run.status === "running" && state.ended) return state.status === "FAILED" ? "error" : "done";
  if (run.status === "done" && tookStored(state, nodeId)) return "reused";
  return run.status;
}

function finished(run: NodeRun | undefined): run is NodeRun {
  return !!run && run.runs > 0 && run.status !== "running" && run.status !== "waiting";
}

/* ---------- the parts a node used in this run ---------- */

/** which of a node's parts name it on its card; the others are listed in its sheet */
const HEADLINE: Record<string, string[]> = {
  search_law: ["rag.embedding", "rag.retrieval", "rag.reranker"],
  detect_track: ["perception.face_detector", "perception.object_detector", "perception.tracker"],
};

function isModelSlot(part: RunComponent): boolean {
  return part.slot.startsWith("llm.") || (part.slot.startsWith("vlm.") && part.slot !== "vlm.input_mode");
}

export interface NodeProcess {
  /** every part of this run the node uses, the ones on its card first */
  parts: RunComponent[];
  /** the line under the node's name in the graph, and the first line of its sheet: one text for both */
  caption: string;
  /** the caption names parts of this run (otherwise it is what the node is, from the graph) */
  fromRun: boolean;
  /** the model the node is given by the run's profile, if it has one */
  model: RunComponent | null;
  /** model calls this run recorded for the node */
  calls: LlmCall[];
  /** model names in the calls that differ from the profile's part (they should not; shown when they do) */
  recorded: string[];
  /** the node has a model, finished in this run, and never called it */
  uncalled: boolean;
  /** the profile turns this node's model off */
  skipped: boolean;
}

export function nodeProcess(state: RunState, spec: GraphNodeSpec): NodeProcess {
  // an agent is its model: the profile names the model on the agent's inner node
  const owners = spec.kind === "agent" ? [spec.id, `${spec.id}/model`] : [spec.id];
  const all = state.components.filter((c) => c.usedBy.some((user) => owners.includes(user)));
  // the rule plan (planner.method = rule) calls no model: its part is the method, not the planner model left in the profile
  const ruled = all.find((c) => c.slot === "planner.method" && c.candidate === "rule");
  const model = ruled ? null : (all.find(isModelSlot) ?? null);
  const wanted = HEADLINE[spec.id.split("/").pop() ?? ""];
  const picked = ruled ? [ruled] : wanted ? wanted.flatMap((slot) => all.filter((c) => c.slot === slot)) : [];
  const headline = picked.length ? picked : model ? [model] : all.filter((c) => c.kind !== "option");
  const parts = [...headline, ...all.filter((c) => !headline.includes(c))];
  const calls = state.llm.filter((c) => owners.includes(c.node));
  const recorded = [...new Set(calls.map((c) => c.model))].filter((name) => name !== model?.label);
  const skipped = model?.kind === "option";
  const fromRun = headline.length > 0;
  return {
    parts,
    // Before the run has named its parts nothing is claimed: the graph's own captions name models it may not use.
    // A person's node has no part: who answered is in the run's record, not in the graph.
    caption: fromRun ? headline.map((c) => c.short).join(" · ") : state.components.length && spec.kind !== "human" ? (spec.sublabel ?? "") : "",
    fromRun,
    model,
    calls,
    recorded,
    uncalled: !!model && !skipped && calls.length === 0 && finished(state.nodes[spec.id]),
    skipped,
  };
}

/* ---------- section progress ---------- */

export type SectionStatus = ViewStatus | "paused";

export const SECTION_WORD: Record<SectionStatus, string> = { ...STATUS_WORD, paused: "멈춤" };

export interface SectionProgress {
  id: string;
  label: string;
  main: string;
  status: SectionStatus;
  /** time the section took so far, waits for a person included; null when nothing of it ran here */
  ms: number | null;
  /** of `ms`, the time spent waiting for a person */
  waitMs: number;
  costUsd: number;
}

/** total length of the union of the intervals */
function covered(spans: [number, number][]): number {
  let total = 0;
  let end = Number.NEGATIVE_INFINITY;
  for (const [from, to] of [...spans].sort((a, b) => a[0] - b[0])) {
    if (to <= end) continue;
    total += to - Math.max(from, end);
    end = to;
  }
  return total;
}

function waited(waits: WaitSpan[], now: number): number {
  return covered(waits.map((w) => [w.start, w.end ?? now]));
}

export function sectionProgress(state: RunState, now: number, labels: SectionLabels): SectionProgress[] {
  // A section stands as its own nodes stand. What happens inside one of them (a tool call an agent's model made
  // and that failed) is that node's affair: it is listed under what needs attention, it does not fail the section.
  const ranIn = SECTIONS.map((section) => section.nodes.filter((id) => (state.nodes[id]?.runs ?? 0) > 0));
  const furthest = ranIn.reduce((last, ids, i) => (ids.length ? i : last), -1);
  return SECTIONS.map((section, i) => {
    const inside = (id: string) => section.nodes.includes(top(id));
    const statuses = ranIn[i].map((id) => viewStatus(state, id));
    let status: SectionStatus;
    if (statuses.includes("waiting")) status = "waiting";
    else if (statuses.includes("error")) status = "error";
    else if (statuses.includes("running")) status = "running";
    else if (statuses.length === 0) status = section.nodes.every((id) => carriedOver(state, id)) ? "resumed" : "idle";
    // between two of its nodes the furthest section is still the one the run is in
    else if (i === furthest && !state.ended && !finished(state.nodes[section.nodes[section.nodes.length - 1]])) status = state.status === "PAUSED" ? "paused" : "running";
    else status = statuses.every((s) => s === "reused") ? "reused" : "done";
    const spans = state.tasks.filter((t) => inside(t.node)).map((t): [number, number] => [t.start, t.end ?? now]);
    return {
      id: section.id,
      label: labels[section.id] ?? section.label,
      main: section.main,
      status,
      ms: spans.length ? covered(spans) : null,
      waitMs: waited(state.waits.filter((w) => inside(w.node)), now),
      costUsd: state.llm.reduce((sum, call) => (inside(call.node) ? sum + call.costUsd : sum), 0),
    };
  });
}

/* ---------- what the run is doing now ---------- */

const ASKED: Record<WaitSpan["payload"], string> = {
  identity: "대상 확인",
  questions: "질문 답변",
  review: "계획 검토",
  audit: "감사 권고 확인",
};

/** what a person is asked at a node that waits: the kind of question and the run's own summary of it */
export function asked(wait: WaitSpan): string {
  return `${ASKED[wait.payload]} · ${wait.summary}`;
}

export interface NowStatus {
  tone: "idle" | "running" | "waiting" | "done" | "error" | "paused";
  label: string;
  /** the node the line is about: where it runs, waits or stopped */
  node: string | null;
  detail: string;
  /** a failure's or a pause's reason, in the run's own words */
  reason?: string;
}

/** the node a run that is not going on stands at: the innermost one that failed or never ended */
function stoppedAt(state: RunState): string | null {
  const failed = Object.keys(state.nodes).filter((id) => state.nodes[id].status === "error");
  const open = state.tasks.filter((t) => t.end === undefined).map((t) => t.node);
  const candidates = failed.length ? failed : open;
  // the last one that holds no other candidate inside it
  return [...candidates].reverse().find((id) => !candidates.some((other) => other !== id && withinNode(id, other))) ?? null;
}

function lastWarning(state: RunState): string | undefined {
  return [...state.activity].reverse().find((a) => a.tone === "warn")?.text;
}

export function nowStatus(state: RunState, now: number): NowStatus {
  const wait = [...state.waits].reverse().find((w) => w.end === undefined);
  if (state.status === "FAILED") {
    return { tone: "error", label: "실패", node: stoppedAt(state), detail: "", reason: lastWarning(state) ?? "실패한 이유가 기록되지 않았습니다." };
  }
  if (state.ended || state.status === "COMPLETED") {
    // a run of part of the pipeline ends before the last node
    const reached = finished(state.nodes[LAST_NODE]);
    const last = reached ? null : ([...state.tasks].reverse().find((t) => t.end !== undefined && ORDER.includes(t.node))?.node ?? null);
    return { tone: "done", label: "완료", node: last, detail: clock(now) };
  }
  if (state.status === "PAUSED") return { tone: "paused", label: "멈춤", node: stoppedAt(state), detail: "", reason: lastWarning(state) };
  if (wait) return { tone: "waiting", label: "응답 대기", node: wait.node, detail: asked(wait) };
  if (state.status === null) return { tone: "idle", label: "시작 전", node: null, detail: "" };
  return { tone: "running", label: "실행 중", node: stoppedAt(state), detail: "" };
}

/* ---------- attention ---------- */

export interface Attention {
  key: string;
  tone: "error" | "warn" | "info";
  text: string;
  /** the node the row is about */
  node: string | null;
}

const BUDGET_WORD: Record<BudgetKey, string> = {
  tool_calls: "도구 호출",
  searches: "검색",
  question_rounds: "질문 라운드",
  retries: "검증 재시도",
};

export function attention(state: RunState, graph: GraphSpec, labels: SectionLabels): Attention[] {
  const label = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  const kind = (id: string) => graph.nodes.find((n) => n.id === id)?.kind;
  const rows: Attention[] = [];

  const failedCalls = new Map<string, number>();
  for (const call of state.tools) if (call.ok === false) failedCalls.set(`${call.agent}/${call.tool}`, (failedCalls.get(`${call.agent}/${call.tool}`) ?? 0) + 1);
  const failed = Object.keys(state.nodes).filter((id) => viewStatus(state, id) === "error" && !failedCalls.has(id));
  for (const id of failed) {
    // the innermost node says where; the nodes around it failed because it did
    if (failed.some((other) => other !== id && withinNode(id, other))) continue;
    rows.push({ key: `failed:${id}`, tone: "error", text: `${label(id)} 실패`, node: id });
  }
  for (const [id, count] of failedCalls) rows.push({ key: `call:${id}`, tone: "error", text: `${label(id)} 호출 실패 ${count}회`, node: id });

  if (state.costCapUsd > 0 && state.costUsd >= state.costCapUsd) {
    const at = state.llm[state.llm.length - 1]?.node ?? null;
    rows.push({ key: "cap", tone: "error", text: `비용 상한 도달 ${money(state.costUsd)} / ${money(state.costCapUsd)}${state.status === "PAUSED" ? " · 멈춤" : ""}`, node: at });
  }

  const sentBack = new Map<string, number>();
  for (const v of state.validations) if (!v.ok) sentBack.set(v.node, (sentBack.get(v.node) ?? 0) + 1);
  for (const [id, count] of sentBack) rows.push({ key: `back:${id}`, tone: "warn", text: `${label(id)} 되돌림 ${count}회`, node: id });

  for (const [id, run] of Object.entries(state.nodes)) {
    // model turns and tool calls repeat by design; a step or a person's turn that ran again was sent back to
    const again = kind(id) === "step" || kind(id) === "human";
    if (again && run.runs > 1) rows.push({ key: `again:${id}`, tone: "warn", text: `${label(id)} ${run.runs}회 실행`, node: id });
  }

  for (const [agent, budgets] of Object.entries(state.budgets)) {
    for (const key of Object.keys(BUDGET_WORD) as BudgetKey[]) {
      const b = budgets[key];
      if (!b || b.limit <= 0) continue;
      if (b.used >= b.limit) rows.push({ key: `budget:${agent}:${key}`, tone: "warn", text: `${label(agent)} ${BUDGET_WORD[key]} 예산 소진 ${b.used}/${b.limit}`, node: agent });
      else if (key === "retries" && b.used > 0) rows.push({ key: `retry:${agent}`, tone: "warn", text: `${label(agent)} 검증 재시도 ${b.used}회`, node: agent });
    }
  }

  const entry = state.resumed?.entry;
  if (state.resumed) {
    const section = resumedBefore(state, labels);
    rows.push({ key: "resumed", tone: "info", text: section ? `체크포인트에서 이어 감: ‘${section}’ 앞까지` : "체크포인트에서 이어 감", node: entry && kind(entry) ? entry : null });
  }
  const hits = Object.entries(state.reuse).flatMap(([id, list]) => list.map((hit) => ({ id, seq: hit.seq })));
  if (hits.length) {
    const first = hits.reduce((a, b) => (b.seq < a.seq ? b : a));
    rows.push({ key: "reuse", tone: "info", text: `저장된 결과 재사용 ${hits.length}단계`, node: first.id });
  }
  return rows;
}

/* ---------- results ---------- */

export interface ResultRow {
  key: string;
  label: string;
  text: string;
  /** the channel's summary as the run wrote it */
  full: string;
}

/** "프레임 수: pass · VMAF: info · …" → "통과 9 · 참고 2"; a summary of another shape is shown as it is */
function verdicts(summary: string): string {
  const found = [...summary.matchAll(/: (pass|fail|warn|info)\b/g)].map((m) => m[1]);
  if (found.length === 0) return summary;
  const count = (verdict: string) => found.filter((v) => v === verdict).length;
  const parts = [`통과 ${count("pass")}`, count("fail") ? `실패 ${count("fail")}` : "", count("warn") ? `경고 ${count("warn")}` : "", count("info") ? `참고 ${count("info")}` : ""];
  return parts.filter(Boolean).join(" · ");
}

/* The panel is a summary: each result is one short line, and what the run wrote in full is in the stage's own
   block below (and in the row's title). A summary of another shape is shown as it is. */

/** "REQ-1 · REQ-2 · REQ-3" → "3건" */
function counted(summary: string): string {
  const ids = summary.split(" · ");
  return ids.every((id) => /^[A-Z]+-\d+$/.test(id)) ? `${ids.length}건` : summary;
}

/** "생성 2 → 제거 0 → 질문 2" → "2건" */
function questionCount(summary: string): string {
  const count = /질문 (\d+)\s*$/.exec(summary);
  return count ? `${count[1]}건` : summary;
}

/** "장면 2 · 인물 1 (원본 시간 기준)" → "장면 2 · 인물 1" */
const withoutNote = (summary: string): string => summary.replace(/\s*\([^)]*\)\s*$/, "");

/** "계획 v1 · 결정 6건" → "v1 · 결정 6건": the row is already labelled 계획 */
const withoutLabel = (summary: string): string => summary.replace(/^계획\s+/, "");

const RESULT_CHANNELS: { key: string; label: string; channels: string[]; show?: (summary: string) => string }[] = [
  { key: "understanding", label: "영상 이해", channels: ["understanding", "targets"], show: withoutNote },
  { key: "questions", label: "질문", channels: ["questions"], show: questionCount },
  { key: "requirements", label: "요건", channels: ["requirements"], show: counted },
  { key: "plan", label: "계획", channels: ["plan"], show: withoutLabel },
  { key: "verification", label: "출력 검증", channels: ["verification"], show: verdicts },
];

/** what the run has produced so far, one row per result that exists */
export function results(state: RunState): ResultRow[] {
  return RESULT_CHANNELS.flatMap(({ key, label, channels, show }) => {
    const channel = channels.map((name) => state.channels[name]).find(Boolean);
    if (!channel) return [];
    let text = show ? show(channel.summary) : channel.summary;
    if (key === "questions") {
      const answer = [...state.waits].reverse().find((w) => w.payload === "questions");
      if (answer) text += answer.end === undefined ? " · 응답 대기" : answer.auto ? " · 자동 응답" : " · 사람 응답";
    }
    return [{ key, label, text, full: channel.summary }];
  });
}

/* ---------- totals ---------- */

export interface Totals {
  ms: number;
  /** `ms` without the time spent waiting for a person */
  workedMs: number;
  /** how many times the run waited for a person (not counting the questions it answered itself) */
  waits: number;
}

export function totals(state: RunState, now: number): Totals {
  // a wait the run answered itself is over in milliseconds: only a person's turn is time the pipeline did not work
  const people = state.waits.filter((w) => !w.auto);
  return { ms: now, workedMs: Math.max(0, now - waited(people, now)), waits: people.length };
}

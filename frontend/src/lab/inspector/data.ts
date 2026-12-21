import type { GraphSpec, NodeKind, RunEvent } from "../../api/contract";
import { sectionIdOf } from "../runFacts";

export type RecordRef = {
  id: string;
  kind: string;
  title: string;
  group: string;
  call: string;
  message: string;
  toolIds?: string[];
  inputToolIds?: string[];
  sourceCase?: string;
  requestGroup?: string;
};
export type RecordHit = RecordRef & { field: string; snippet: string };
export type Kind = "단계" | "모델" | "도구" | "검색" | "질문·답변" | "검증" | "상태" | "대화" | "기록";
export const kinds: Kind[] = ["단계", "모델", "도구", "검색", "질문·답변", "검증", "상태", "대화", "기록"];
export interface Entry {
  seq: number;
  t: number;
  title: string;
  kind: Kind;
  section: string;
  node: string;
  nodeKind?: NodeKind;
  events: RunEvent[];
  status: string;
  duration?: number;
  end?: number;
}

function describe(e: RunEvent, names: Map<string, string>): [Kind, string, string] {
  switch (e.kind) {
    case "node.start":
    case "node.end":
      return ["단계", names.get(e.node) ?? e.node, e.node];
    case "tool.call":
    case "tool.result":
      return [/search_law|get_document/.test(e.tool) ? "검색" : "도구", e.tool, e.agent];
    case "llm":
      return ["모델", e.model, e.node];
    case "interrupt":
    case "resume":
      return ["질문·답변", names.get(e.node) ?? e.node, e.node];
    case "validator":
      return ["검증", names.get(e.node) ?? e.node, e.node];
    case "state":
      return ["상태", e.channel, e.writer];
    case "message":
      return [
        "대화",
        { system: "시스템 지시", user: "입력 메시지", assistant: "모델 응답", tool: "도구 메시지" }[e.role],
        e.agent,
      ];
    case "budget":
      return ["상태", "실행 한도", e.agent];
    case "checkpoint":
      return ["기록", "체크포인트 " + e.step, ""];
    case "activity":
      return ["기록", e.text, ""];
    case "edge":
      return ["기록", e.edge, ""];
    case "renamed":
      return ["질문·답변", "선택지 수정", e.agent];
    case "run.status":
      return ["상태", e.status, ""];
    case "run.start":
      return ["기록", "실행 시작", ""];
    case "run.end":
      return ["기록", "실행 종료", ""];
    default:
      return ["기록", String((e as RunEvent).kind), ""];
  }
}
function key(e: RunEvent) {
  switch (e.kind) {
    case "node.start":
    case "node.end":
      return e.task && JSON.stringify(["node", e.node, e.task]);
    case "tool.call":
    case "tool.result":
      return e.call && JSON.stringify(["tool", e.agent, e.tool, e.call]);
    case "interrupt":
    case "resume":
      return e.id && JSON.stringify(["wait", e.id]);
    default:
      return "";
  }
}
function outcome(e: RunEvent) {
  switch (e.kind) {
    case "node.end":
      return { ok: "완료", cached: "재사용", error: "실패" }[e.result];
    case "tool.result":
    case "validator":
      return e.ok ? "완료" : "실패";
    case "node.start":
    case "tool.call":
      return "시작";
    case "interrupt":
      return "응답 대기";
    case "resume":
      return e.auto ? "자동 응답" : "직접 응답";
    case "state":
      return e.channel === "reuse" ? "재사용" : "";
    case "activity":
      return e.tone === "warn" ? "경고" : "";
    default:
      return "";
  }
}
export function entries(events: RunEvent[], graph: GraphSpec): Entry[] {
  const nodeTypes = new Map(graph.nodes.map((n) => [n.id, n.kind]));
  const names = new Map(graph.nodes.map((n) => [n.id, n.label]));
  const list: Entry[] = [];
  const opened = new Map<string, Entry>();
  const starts = new Map<string, number>();
  for (const e of events) {
    const id = key(e);
    if (id && ["node.start", "tool.call", "interrupt"].includes(e.kind)) starts.set(id, (starts.get(id) ?? 0) + 1);
  }
  const seenBudgets = new Set<string>();
  let budgetBatch: Entry | undefined;
  const batchKeys = new Set<string>();
  for (const e of events) {
    if (e.kind === "budget") {
      const previous = budgetBatch?.events.at(-1);
      const sameSnapshot = budgetBatch?.title === "실행 한도" ? e.used === 0 : previous?.t === e.t;
      if (sameSnapshot && budgetBatch && previous?.seq === e.seq - 1 && budgetBatch.node === e.agent && !batchKeys.has(e.key)) {
        budgetBatch.events.push(e);
        batchKeys.add(e.key);
        if (atLimit(e)) budgetBatch.status = "한도 도달";
        continue;
      }
      batchKeys.clear();
    } else {
      budgetBatch = undefined;
    }
    const id = key(e);
    const isEnd = e.kind === "node.end" || e.kind === "tool.result" || e.kind === "resume";
    const pair = id && isEnd && starts.get(id) === 1 ? opened.get(id) : undefined;
    if (pair) {
      pair.events.push(e);
      if (pair.end === undefined) {
        pair.end = e.t;
        pair.duration = e.t - pair.t;
      }
      pair.status = outcome(e);
      continue;
    }
    const [kind, title, node] = describe(e, names);
    const row: Entry = {
      seq: e.seq,
      t: e.t,
      kind,
      title,
      node,
      nodeKind: nodeTypes.get(node),
      section: sectionIdOf(node) ?? "run",
      events: [e],
      status: outcome(e),
    };
    if (e.kind === "llm" && e.ms > 0) {
      row.duration = e.ms;
      row.end = e.t;
    }
    if (e.kind === "budget") {
      row.title = seenBudgets.has(e.agent) || e.used !== 0 ? "실행 한도 갱신" : "실행 한도";
      row.status = atLimit(e) ? "한도 도달" : "";
      budgetBatch = row;
      seenBudgets.add(e.agent);
      batchKeys.add(e.key);
    }
    list.push(row);
    if (id && !isEnd) opened.set(id, row);
  }
  return list;
}
export const isCall = (r: Entry) => ["모델", "도구", "검색"].includes(r.kind);
export const sourceUrl = (run: string, id?: string) =>
  "/lab/runs/" + encodeURIComponent(run) + "/records" + (id ? "/" + encodeURIComponent(id) : "");
export function printable(value: unknown): string {
  if (typeof value === "string") return value;
  return JSON.stringify(value, null, 2) ?? "";
}
export function findText(value: unknown, query: string): boolean {
  return printable(value).toLocaleLowerCase().includes(query.toLocaleLowerCase());
}
export function valueAtPath(value: unknown, path: string) {
  let node = value;
  for (const key of path
    .replace(/\[(\d+)\]/g, ".$1")
    .split(".")
    .filter(Boolean)) {
    if (!node || typeof node !== "object" || !Object.hasOwn(node, key)) return undefined;
    node = (node as Record<string, unknown>)[key];
  }
  return node;
}
export const budgetLabels: Record<string, string> = {
  tool_calls: "도구 호출",
  searches: "검색",
  question_rounds: "질문 라운드",
  retries: "검증 재시도",
};
export function evidenceId(chunk: string) {
  const m = /^(.+?)::(.+)::(\d+)$/.exec(chunk);
  return m ? m[1] + "#" + m[2] + "@" + m[3] : chunk;
}

export type BudgetEvent = Extract<RunEvent, { kind: "budget" }>;

export function atLimit(event: BudgetEvent) {
  return event.limit > 0 && event.used >= event.limit;
}

import { expect, test } from "@playwright/test";
import type { GraphSpec, RunEvent, RunEventBody } from "../src/api/contract";
import { entries, type RecordRef } from "../src/lab/inspector/data";
import { ancestors, buildFlow, type FlowBranch } from "../src/lab/inspector/flow";

const graph: GraphSpec = { graph: "test", version: "1", nodes: [], edges: [] };
const agent = "legal_analyst";
const node = (name: string, task: string): RunEventBody => ({ kind: "node.start", node: name, task });
const end = (name: string, task: string): RunEventBody => ({
  kind: "node.end",
  node: name,
  task,
  result: "ok",
  costUsd: 0,
  writes: [],
});
const llm = (id: string): RunEventBody => ({
  kind: "llm",
  node: agent + "/model",
  agent,
  model: "modelA",
  messageId: id,
  tokensIn: 50,
  cachedIn: 0,
  tokensOut: 10,
  costUsd: 0,
  ms: 50,
});
const call = (id: string): RunEventBody => ({ kind: "tool.call", agent, tool: "search_law", call: id, args: "{}" });
const result = (id: string): RunEventBody => ({
  kind: "tool.result",
  agent,
  tool: "search_law",
  call: id,
  summary: "result",
  ok: true,
});
const budget = (key: "tool_calls" | "searches", used: number, limit: number): RunEventBody => ({
  kind: "budget",
  agent,
  key,
  used,
  limit,
});
const events = (...bodies: RunEventBody[]) =>
  bodies.map((body, i) => ({ ...body, seq: i + 1, t: Math.floor(i / 5) }) as RunEvent);
const transcript: RecordRef = {
  id: "abc",
  kind: "message",
  title: "대화",
  group: "test",
  message: "model-reply",
  call: "",
  toolIds: ["a", "b"],
};

function trace(stream: RunEvent[], records: RecordRef[] = []) {
  const rows = entries(stream, graph);
  const flow = buildFlow(rows, records);
  const all: number[] = [];
  function visit(branch: FlowBranch) {
    if (branch.row) all.push(...branch.row.events.map((e) => e.seq));
    branch.children.forEach(visit);
  }
  flow.sections.forEach(visit);
  expect(all.sort((a, b) => a - b)).toEqual(stream.map((e) => e.seq));
  return flow;
}

test("execution context and explicit model→tool links are distinct; parallel budgets remain agent-wide", () => {
  const stream = events(
    node(agent, "agent"),
    budget("tool_calls", 0, 24),
    budget("searches", 0, 12),
    node(agent + "/model", "turn"),
    llm("model-reply"),
    call("a"),
    call("b"),
    end(agent + "/model", "turn"),
    node(agent + "/search_law", "A"),
    node(agent + "/search_law", "B"),
    budget("searches", 2, 12),
    result("a"),
    end(agent + "/search_law", "A"),
    result("b"),
    end(agent + "/search_law", "B"),
    end(agent, "agent"),
  );
  const local = trace(stream);
  expect(local.items.get(2)?.row?.events.map((e) => e.seq)).toEqual([2, 3]);
  expect(ancestors(local.items.get(2)).at(-1)?.title).toBe("초기 설정");
  expect(local.items.get(6)?.parent?.row?.seq).toBe(4);
  expect(local.budgetsByCall.size).toBe(0);
  expect(ancestors(local.items.get(11)).map((x) => x.row?.seq)).not.toContain(6);
  const identified = trace(stream, [transcript]);
  expect(identified.items.get(6)?.parent?.row?.seq).toBe(5);
  expect(identified.items.get(7)?.parent?.row?.seq).toBe(5);
  expect(trace(stream, [transcript, { ...transcript, id: "conflict", message: "another" }]).items.get(6)?.parent?.row?.seq).toBe(
    4,
  );
});

test("unique tool results, budget changes, exhaustion, and original event numbers survive navigation and replay", () => {
  const tool = agent + "/search_law";
  const stream = events(
    node(agent, "A"),
    budget("tool_calls", 0, 2),
    budget("searches", 0, 3),
    node(agent + "/model", "M"),
    llm("m"),
    call("a"),
    end(agent + "/model", "M"),
    node(tool, "T"),
    budget("searches", 3, 3),
    budget("tool_calls", 1, 2),
    result("a"),
    end(tool, "T"),
    end(agent, "A"),
  );
  const flow = trace(stream);
  expect(flow.items.get(9)?.row?.status).toBe("한도 도달");
  expect(flow.budgetsByCall.get(6)?.flatMap((r) => r.events.map((e) => e.seq))).toEqual([9, 10]);
  expect(flow.items.get(9)?.parent?.row?.seq).toBe(6);
  expect(
    trace(stream.slice(0, 2))
      .items.get(2)
      ?.row?.events.map((e) => e.seq),
  ).toEqual([2]);
  expect(trace(stream.slice(0, 10)).budgetsByCall.size).toBe(0);
});

test("interleaved agents, repeated budget keys, and separate later snapshots stay separate", () => {
  const stream = events(
    budget("tool_calls", 0, 2),
    { ...budget("searches", 0, 3), agent: "research" } as RunEventBody,
    budget("searches", 1, 3),
    budget("searches", 2, 3),
    budget("tool_calls", 1, 2),
  );
  stream[4].t = 1000;
  expect(entries(stream, graph).map((r) => r.events.length)).toEqual([1, 1, 1, 1, 1]);
  trace(stream);
});

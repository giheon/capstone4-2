import type { RecordRef, Entry } from "./data";
import { parseValue } from "./ToolView";
import { returnedDocuments } from "./evidence";

export interface FlowBranch {
  id: string;
  title: string;
  row?: Entry;
  children: FlowBranch[];
  parent?: FlowBranch;
  expanded?: boolean;
  summary?: string;
}

function unique<T>(items: T[]) {
  return items.length === 1 ? items[0] : undefined;
}

function taskContains(task: Entry, seq: number) {
  return task.seq < seq && seq < (task.events.find((e) => e.kind === "node.end")?.seq ?? Infinity);
}

function attach(parent: FlowBranch, child: FlowBranch) {
  parent.children.push(child);
  child.parent = parent;
}

export function ancestors(branch?: FlowBranch) {
  const items: FlowBranch[] = [];
  for (let p = branch?.parent; p; p = p.parent) items.unshift(p);
  return items;
}

/** Build a display tree over the visible event prefix. A task interval is execution context;
 * a model→tool edge needs an explicit message/tool ID. Parallel intervals never break a tie. */
export function buildFlow(rows: Entry[], records: RecordRef[]) {
  const sections = new Map<string, FlowBranch>();
  const items = new Map<number, FlowBranch>();
  const groups = new Map<string, FlowBranch>();
  function section(id: string) {
    let branch = sections.get(id);
    if (!branch) {
      branch = { id: "section:" + id, title: id, children: [] };
      sections.set(id, branch);
    }
    return branch;
  }
  function group(parent: FlowBranch, kind: string, title: string, expanded = false) {
    const id = parent.id + "/" + kind;
    let branch = groups.get(id);
    if (!branch) {
      branch = { id, title, expanded, children: [] };
      groups.set(id, branch);
      attach(parent, branch);
    }
    return branch;
  }

  const tasks = rows.filter((r) => r.events[0].kind === "node.start");
  const calls = rows.filter((r) => r.events[0].kind === "tool.call");
  const models = rows.filter((r) => r.events[0].kind === "llm");
  const scopes = new Map<string, Entry[]>();
  for (const task of tasks) {
    const siblings = scopes.get(task.node) ?? [];
    siblings.push(task);
    scopes.set(task.node, siblings);
  }
  function active(node: string, seq: number) {
    return unique((scopes.get(node) ?? []).filter((r) => taskContains(r, seq)));
  }
  const turnNumbers = new Map<string, number>();
  for (const row of rows) {
    const branch: FlowBranch = { id: "e:" + row.seq, row, title: row.title, children: [] };
    if (row.events[0].kind === "node.start") {
      if (row.node.endsWith("/model")) {
        const n = 1 + (turnNumbers.get(row.node) ?? 0);
        turnNumbers.set(row.node, n);
        branch.title = "추론 " + n;
      } else if (!row.node.includes("/")) branch.expanded = true;
    }
    items.set(row.seq, branch);
  }

  const messages = records.filter((r) => r.kind === "message" || r.kind === "dispatch");
  const requestingModel = new Map<number, Entry>();
  const toolForTask = new Map<number, Entry>();
  const taskCandidates = new Map<Entry, Entry[]>();
  for (const call of calls) {
    const event = call.events[0];
    if (event.kind !== "tool.call" || !event.call) continue;
    const agentCalls = calls.filter((r) => {
      const e = r.events[0];
      return e.kind === "tool.call" && e.agent === event.agent && e.call === event.call;
    });
    if (agentCalls.length !== 1) continue;
    const message = unique([...new Set(messages.filter((r) => r.toolIds?.includes(event.call)).map((r) => r.message))]);
    if (message) {
      const model = unique(
        models.filter((r) => {
          const e = r.events[0];
          return e.kind === "llm" && e.agent === event.agent && e.messageId === message && r.seq < call.seq;
        }),
      );
      if (model) requestingModel.set(call.seq, model);
    }
    const result = call.events.find((e) => e.kind === "tool.result");
    const task = result && active(event.agent + "/" + event.tool, result.seq);
    if (task && call.seq < task.seq) {
      const candidates = taskCandidates.get(task) ?? [];
      candidates.push(call);
      taskCandidates.set(task, candidates);
    }
  }
  for (const [task, candidates] of taskCandidates) {
    const call = unique(candidates);
    if (call) toolForTask.set(task.seq, call);
  }

  const waitOwner = new Map<number, Entry>();
  const bySeq = new Map(rows.map((r) => [r.seq, r.events[0]]));
  for (const row of rows) {
    const wait = row.events[0];
    if (wait.kind !== "interrupt") continue;
    const task = active(wait.node, wait.seq);
    const start = task?.events[0];
    if (!task || start?.kind !== "node.start" || start.task !== wait.node + "#" + wait.id) continue;
    const edge = bySeq.get(task.seq - 1);
    if (edge?.kind !== "edge" || edge.dir !== "fwd") continue;
    const [from, to] = edge.edge.split("->");
    const source = to === wait.node && active(from, task.seq);
    const call = source && toolForTask.get(source.seq);
    if (call) waitOwner.set(task.seq, call);
  }

  const budgetsByCall = new Map<number, Entry[]>();
  const firstReasoning = new Map<string, number>();
  function beforeReasoning(r: Entry, parent: FlowBranch) {
    const id = parent.id + "/" + r.node;
    if (!firstReasoning.has(id)) {
      const end = parent.row?.events.find((e) => e.kind === "node.end")?.seq ?? Infinity;
      const first = rows.find((candidate) => {
        const e = candidate.events[0];
        return (
          candidate.seq > (parent.row?.seq ?? 0) &&
          candidate.seq < end &&
          ((e.kind === "llm" && e.agent === r.node) || (e.kind === "node.start" && e.node === r.node + "/model"))
        );
      });
      firstReasoning.set(id, first?.seq ?? Infinity);
    }
    return r.seq < firstReasoning.get(id)!;
  }

  for (const row of rows) {
    const e = row.events[0];
    const item = items.get(row.seq)!;
    const isTask = e.kind === "node.start";
    const ownerNode = isTask ? row.node.split("/").slice(0, -1).join("/") : row.node;
    const enclosing = ownerNode && active(ownerNode, row.seq);
    let parent = enclosing ? items.get(enclosing.seq)! : section(row.section);
    if (e.kind === "tool.call") {
      const model = requestingModel.get(row.seq);
      const turn = active(e.agent + "/model", row.seq);
      if (model || turn) parent = items.get((model ?? turn)!.seq)!;
    } else if (isTask && waitOwner.has(row.seq)) {
      parent = items.get(waitOwner.get(row.seq)!.seq)!;
    } else if (isTask && toolForTask.has(row.seq)) {
      parent = group(items.get(toolForTask.get(row.seq)!.seq)!, "diagnostics", "단계 기록");
    } else if (e.kind === "budget" || e.kind === "message") {
      const insideInitial = beforeReasoning(row, parent) && (e.kind === "budget" || e.role === "system" || e.role === "user");
      if (insideInitial) {
        parent = group(parent, "setup:" + row.node, "초기 설정", true);
      } else {
        // The budget is agent-wide. Attribute the observation to a tool's execution
        // only if exactly one of that agent's tool tasks covers the entire batch.
        const last = row.events.at(-1)!.seq;
        const covering = tasks.filter(
          (t) =>
            t.node.startsWith(row.node + "/") &&
            !t.node.endsWith("/model") &&
            (e.kind !== "message" || (e.role === "tool" && t.node === row.node + "/" + e.tool)) &&
            t.seq < last &&
            (t.events.find((x) => x.kind === "node.end")?.seq ?? Infinity) > row.seq,
        );
        const task = unique(covering);
        const call = task && taskContains(task, row.seq) && taskContains(task, last) && toolForTask.get(task.seq);
        if (call && (e.kind === "budget" || e.role === "tool")) {
          parent = items.get(call.seq)!;
          if (e.kind === "budget") {
            const history = budgetsByCall.get(call.seq) ?? [];
            history.push(row);
            budgetsByCall.set(call.seq, history);
          }
        } else if (e.kind === "budget" && !row.status) {
          parent = group(parent, "budgets", "실행 한도 이력");
        } else if (e.kind === "message" && e.role === "assistant") {
          const turn = active(e.agent + "/model", row.seq);
          if (turn) parent = items.get(turn.seq)!;
        }
      }
    } else if (["기록", "상태"].includes(row.kind) && !["경고", "실패"].includes(row.status)) {
      parent = group(parent, "diagnostics", "상태·진단 기록");
    }
    attach(parent, item);
  }

  for (const branch of items.values()) {
    if (!branch.row?.node.endsWith("/model") || branch.row.events[0].kind !== "node.start") continue;
    const children = branch.children.flatMap((c) => [c, ...(c.row?.kind === "모델" ? c.children : [])]);
    const names = children.flatMap((c) => {
      const event = c.row?.events[0];
      if (event?.kind !== "tool.call") return [];
      if (event.tool !== "search_law") return [event.tool];
      const args = parseValue(event.args);
      const queries =
        args && typeof args === "object" && "queries" in args && Array.isArray(args.queries) ? args.queries.length : undefined;
      const result = c.row?.events.find((e) => e.kind === "tool.result");
      const docs = result?.text && returnedDocuments(result.text).docs;
      return [
        [event.tool, queries !== undefined && `요청 질의 ${queries}개`, docs && docs.length > 0 && `반환 근거 ${docs.length}건`]
          .filter(Boolean)
          .join(" · "),
      ];
    });
    branch.summary = names.length ? names.join(" · ") : children.find((c) => c.row?.kind === "모델")?.title;
  }
  return { sections, items, budgetsByCall };
}

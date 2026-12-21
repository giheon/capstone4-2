import type { RunEvent } from "../../api/contract";
import { sourceUrl, type Entry } from "./data";
import { request } from "../../api/client";

type Doc = { id: string; title: string; group: string; lines: string[] };
export function returnedDocuments(text: string) {
  const docs: Doc[] = [];
  const intro: string[] = [];
  let group = "",
    current: Doc | undefined;
  for (const line of text.split("\n")) {
    const heading = /^\[(규범|해석|참고)\]\s*$/.exec(line);
    const item = /^\[([^\]\s]+#[^\]]+)\]\s+(.+)$/.exec(line);
    if (heading) {
      group = heading[1];
      current = undefined;
    } else if (item) {
      current = { id: item[1], title: item[2], group, lines: [] };
      docs.push(current);
    } else if (current) current.lines.push(line);
    else if (line.trim()) intro.push(line);
  }
  return { docs, intro };
}

export type SearchResult = Extract<RunEvent, { kind: "tool.result" }>;

export function resultHeaders(event: SearchResult) {
  if (!event.ok || !event.text || !["search_law", "get_document"].includes(event.tool)) return [];
  if (event.tool === "get_document" && event.text.split("\n", 1)[0].includes("— 차례 (")) return [];
  return returnedDocuments(event.text).docs.map((doc) => doc.id);
}

export function rankHeaders(rows: Entry[], call?: string) {
  if (!call) return new Set<string>();
  const matches = rows.filter(row => row.events.some(e => "call" in e && e.call === call));
  if (matches.length !== 1) return new Set<string>();
  const results = matches[0].events.filter((e): e is SearchResult => e.kind === "tool.result" && e.tool === "search_law");
  // A trace names a call, not a particular version of a conflicting return.
  if (!results.length || results.some(e => e.text !== results[0].text)) return new Set<string>();
  return new Set(resultHeaders(results[0]));
}

export function rankEvidenceId(chunk: string, headers: Set<string>) {
  const match = /^(.+?)::(.+)::(\d+)$/.exec(chunk);
  if (!match) return headers.has(chunk) ? chunk : undefined;
  const base = match[1] + "#" + match[2];
  const partial = base + "@" + match[3];
  const candidates = (match[3] === "0" ? [base, partial] : [partial]).filter(id => headers.has(id));
  return candidates.length === 1 ? candidates[0] : undefined;
}

function mentions(value: unknown, id: string): boolean {
  if (typeof value === "string") return value === id || value.includes("[" + id + "]") || value.includes(JSON.stringify(id));
  if (Array.isArray(value)) return value.some(v => mentions(v, id));
  return !!value && typeof value === "object" && Object.values(value).some(v => mentions(v, id));
}

type InputMessage = {
  role?: string;
  type?: string;
  content?: unknown;
  tool_call_id?: string;
  call_id?: string;
  output?: unknown;
  tool_calls?: unknown;
};

type WireRequest = {
  messages?: InputMessage[];
  input?: string | InputMessage[];
  system?: unknown;
  instructions?: unknown;
};

type Capture = {
  case_id?: string;
  attempts?: { request?: WireRequest; incomplete?: boolean; omissions?: string[] }[];
  human_text?: string;
  human_content?: unknown;
  system_content?: unknown;
};

export const sourceQuery = (run: string, id: string) => ({
  queryKey: ["inspector-source", run, id],
  queryFn: () => request<Capture>(sourceUrl(run, id)),
  staleTime: 15_000,
});

function wireMessages(wire: WireRequest) {
  return [...(wire.messages ?? []), ...(Array.isArray(wire.input) ? wire.input : [])];
}

function toolBodyText(content: unknown) {
  if (typeof content === "string") return content;
  if (!Array.isArray(content) || !content.every(b => b?.type === "text" && typeof b.text === "string")) return undefined;
  return content.length === 1 ? content[0].text as string : undefined;
}

// An ID can survive even if the event text was shortened. Confirm content only on exact equality.
export function wireToolBodies(payload: Capture, call: string) {
  const values: (string | undefined)[] = [];
  for (const attempt of payload.attempts ?? []) {
    if (!attempt.request) continue;
    for (const msg of wireMessages(attempt.request)) {
      if (msg.role === "tool" && msg.tool_call_id === call) values.push(toolBodyText(msg.content));
      if (msg.type === "function_call_output" && msg.call_id === call) values.push(toolBodyText(msg.output));
      if (msg.role !== "user" || !Array.isArray(msg.content)) continue;
      for (const block of msg.content) {
        if (block?.type === "tool_result" && block.tool_use_id === call) values.push(toolBodyText(block.content));
      }
    }
  }
  return values;
}

export function inspectCapture(payload: Capture, kind: string, run: string, id: string) {
  if (kind === "dispatch") {
    const attempts = payload.attempts ?? [];
    const matched = attempts.some(({ request: wire }) => {
      if (!wire) return false;
      const messages = wireMessages(wire).flatMap(m => [m.content, m.tool_calls, m.output]);
      return mentions([wire.system, wire.instructions, typeof wire.input === "string" && wire.input, ...messages], id);
    });
    return { matched, incomplete: !attempts.length || attempts.some(a => !a.request || a.incomplete || !!a.omissions?.length) };
  }
  const input = [payload.human_text, payload.human_content, payload.system_content];
  if (payload.case_id && payload.case_id !== run) return { matched: false, incomplete: true };
  return { matched: mentions(input, id), incomplete: input.every(v => v == null) };
}

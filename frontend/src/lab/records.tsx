// The run's records, as they are: the event log, the state channels and the checkpoints, three tabs of one block
// at the bottom of the page. They scroll with the page; nothing here has a height of its own.
import { Fragment, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, memo, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { ChevronDown, ChevronRight, CircleHelp } from "lucide-react";
import type { GraphNodeSpec, GraphSpec } from "../api/contract";
import { useRunStream } from "../api/events";
import { clock, money } from "../lib/format";
import { REUSE_CHANNEL, type RunState, checkpointBefore, eventOfNode, withinNode } from "../lib/runState";
import { cx } from "../ui";
import { Popover } from "./Popover";

/** what a record list needs to know about the run and the node selected in the diagram */
interface Focus {
  runId: string;
  node: string | null;
  /** the node's label, for the note above a list */
  label: string;
}

/** one line above a list: what the marks in it mean, or that the selected node left nothing here */
function NodeNote({ hits, children }: { hits: number; children: ReactNode }) {
  return (
    <p className={cx("rec-note", hits === 0 && "is-empty")} role={hits === 0 ? "status" : undefined}>
      {children}
    </p>
  );
}

/** read by screen readers in front of a marked row: the mark itself is a tint and heavier text */
function HitLabel() {
  return <span className="sr-only">선택한 노드의 기록 </span>;
}

/* ---------- events ---------- */

const FILTERS = [
  ["all", "전체"],
  ["node", "노드"],
  ["tool", "도구"],
  ["llm", "LLM"],
  ["state", "상태"],
  ["human", "사람"],
  ["activity", "활동"],
] as const;

type EventFilter = (typeof FILTERS)[number][0];
type RunEvent = ReturnType<typeof useRunStream>["events"][number];

function groupOf(kind: RunEvent["kind"]): EventFilter {
  switch (kind) {
    case "node.start":
    case "node.end":
    case "edge":
    case "checkpoint":
      return "node";
    case "tool.call":
    case "tool.result":
      return "tool";
    case "llm":
    case "message":
      return "llm";
    case "state":
    case "budget":
    case "validator":
    case "renamed":
      return "state";
    case "interrupt":
    case "resume":
      return "human";
    // what the run said and where it stood: the place a failure's reason is found
    default:
      return "activity";
  }
}

/** rows of a long log shown at first: its newest ones; the earlier ones are one press away */
const EVENT_WINDOW = 500;

interface EventRowData {
  seq: number;
  t: number;
  kind: RunEvent["kind"];
  text: string;
  hit: boolean;
  warn: boolean;
}

const EventRow = memo(function EventRow({ seq, t, kind, text, hit, warn }: EventRowData) {
  return (
    <li className={cx("event-row rec", `ev-${kind.replace(".", "-")}`, hit && "is-hit", warn && "is-warn")} data-seq={seq} data-hit={hit || undefined}>
      <span className="mono num ev-seq">
        {hit ? <HitLabel /> : null}#{seq}
      </span>
      <span className="mono num ev-time">{clock(t)}</span>
      <span className="ev-kind mono">{kind}</span>
      <span className="ev-text">{text}</span>
    </li>
  );
});

interface EventLogProps {
  upto: number;
  focus: Focus;
  filter: EventFilter;
  onFilter: (filter: EventFilter) => void;
  /** only the selected node's events */
  scoped: boolean;
  onScoped: (scoped: boolean) => void;
}

function EventLog({ upto, focus, filter, onFilter, scoped: wantScoped, onScoped }: EventLogProps) {
  const { runId, node: selected } = focus;
  const stream = useRunStream(runId);
  /** the run whose earlier events the user asked to see */
  const [wholeRun, setWholeRun] = useState<string | null>(null);
  const scoped = wantScoped && selected !== null;
  const all = useMemo(() => {
    const out: EventRowData[] = [];
    for (const e of stream.events) {
      if (e.seq > upto) break;
      if (filter !== "all" && groupOf(e.kind) !== filter) continue;
      const hit = eventOfNode(e, selected);
      if (scoped && !hit) continue;
      out.push({ seq: e.seq, t: e.t, kind: e.kind, text: describe(e), hit, warn: e.kind === "activity" && e.tone === "warn" });
    }
    return out;
  }, [stream.events, stream.version, upto, filter, scoped, selected]);
  const hits = all.reduce((n, r) => n + (r.hit ? 1 : 0), 0);
  // a long log starts at its newest rows, unless that would hide records of the selected node
  const firstHit = all.findIndex((r) => r.hit);
  let start = wholeRun === runId ? 0 : Math.max(0, all.length - EVENT_WINDOW);
  if (firstHit !== -1 && firstHit < start) start = 0;
  const rows = start > 0 ? all.slice(start) : all;

  const filterLabel = FILTERS.find(([id]) => id === filter)?.[1] ?? "";
  return (
    <div className="events">
      <div className="event-head">
        <div className="event-filters">
          <div className="segmented small-seg" role="radiogroup" aria-label="이벤트 종류">
            {FILTERS.map(([id, label]) => (
              <label key={id}>
                <input type="radio" name="event-filter" checked={filter === id} onChange={() => onFilter(id)} />
                {label}
              </label>
            ))}
          </div>
          <label className="check small">
            <input type="checkbox" checked={wantScoped && selected !== null} onChange={(e) => onScoped(e.target.checked)} disabled={!selected} />
            선택한 노드만
          </label>
        </div>
        {selected ? (
          <NodeNote hits={hits}>
            {hits
              ? `${focus.label} 노드 이벤트 ${hits}건`
              : filter === "all"
                ? `${focus.label} 노드가 남긴 이벤트는 없습니다.`
                : `‘${filterLabel}’ 종류에는 ${focus.label} 노드의 이벤트가 없습니다.`}
          </NodeNote>
        ) : null}
      </div>
      {rows.length === 0 && !(selected && hits === 0) ? (
        <p className="rec-empty">{filter === "all" && !scoped ? "아직 이벤트가 없습니다." : "조건에 맞는 이벤트가 없습니다."}</p>
      ) : null}
      <ol className="event-list">
        {start > 0 ? (
          <li className="event-more">
            <button type="button" className="link-button rec-more" onClick={() => setWholeRun(runId)}>
              앞선 이벤트 {start}건 보기
            </button>
          </li>
        ) : null}
        {rows.map((r) => (
          // a list of only the node's events needs no marks
          <EventRow key={r.seq} {...r} hit={r.hit && !scoped} />
        ))}
      </ol>
    </div>
  );
}

function describe(e: RunEvent): string {
  switch (e.kind) {
    case "run.start":
      return `${e.title} · ${e.profile}`;
    case "run.status":
      return e.status;
    case "node.start":
      return e.node;
    case "node.end":
      return `${e.node} → ${e.result}${e.writes.length ? ` · writes ${e.writes.join(", ")}` : ""}`;
    case "edge":
      return `${e.edge}${e.dir === "back" ? " (반환)" : ""}`;
    case "llm":
      return `${e.agent} · ${e.model} · in ${e.tokensIn}${e.cachedIn ? ` (캐시 ${e.cachedIn})` : ""} → out ${e.tokensOut} · ${money(e.costUsd)}`;
    case "tool.call":
      return `${e.agent}/${e.tool}(${e.args})`;
    case "tool.result":
      return `${e.agent}/${e.tool} ${e.ok ? "ok" : "fail"} · ${e.summary}`;
    case "message":
      return `${e.agent} ${e.role}: ${e.text}`;
    case "state":
      return `${e.channel} ← ${e.writer}: ${e.summary}`;
    case "interrupt":
      return `${e.node} interrupt(${e.payload}) · ${e.summary}`;
    case "resume":
      return `${e.node} resume · ${e.summary}`;
    case "checkpoint":
      return `${e.id} 단계 ${e.step} → 다음 ${e.next.join(", ")}`;
    case "budget":
      return `${e.agent} ${e.key} ${e.used}/${e.limit}`;
    case "validator":
      return `${e.node} ${e.ok ? "통과" : `되돌림: ${e.issues.join("; ")}`}`;
    case "renamed":
      return `${e.agent} ${e.factKey} 선택지 값 변경: ${Object.entries(e.values).map(([given, used]) => `${given} → ${used}`).join(", ")}`;
    case "activity":
      return e.text;
    case "run.end":
      return e.status;
    default:
      return "";
  }
}

/* ---------- state channels ---------- */

function reuseSummary(history: { writer: string }[]): string {
  const steps = [...new Set(history.map((h) => h.writer).filter((w) => w !== "__start__"))].map((w) => w.split("/").pop());
  const resumed = history.some((h) => h.writer === "__start__");
  return [resumed ? "체크포인트에서 이어 감 (그 앞 단계는 실행하지 않음)" : "", steps.length ? `저장된 결과를 가져온 단계 ${steps.length}개: ${steps.join(", ")}` : ""].filter(Boolean).join(" · ");
}

function StateTable({ state, spec, focus }: { state: RunState; spec: GraphNodeSpec | null; focus: Focus }) {
  const reads = spec?.reads ?? [];
  // a channel sits where its latest write happened: the table reads top → bottom in the order the run wrote state
  const channels = Object.values(state.channels)
    .sort((a, b) => a.seq - b.seq)
    // the versions the selected node wrote (v1 is the first entry of the history)
    .map((c) => ({ ...c, mine: c.history.flatMap((h, i) => (withinNode(focus.node, h.writer) ? [i + 1] : [])) }));
  const [open, setOpen] = useState<string | null>(null);
  const hits = channels.filter((c) => c.mine.length > 0).length;
  const readHits = channels.filter((c) => reads.includes(c.name)).length;
  if (channels.length === 0) {
    return (
      <div className="records">
        <p className="rec-empty">아직 기록된 상태가 없습니다. 노드가 상태 채널에 쓰면 여기에 한 줄씩 쌓입니다.</p>
      </div>
    );
  }
  return (
    <div className="records">
      {focus.node ? (
        <NodeNote hits={hits + readHits}>
          {hits || readHits ? `${focus.label} 노드가 쓴 채널 ${hits}개 · 읽는 채널 ${readHits}개` : `${focus.label} 노드가 읽거나 쓴 상태 채널은 없습니다.`}
        </NodeNote>
      ) : null}
      <table className="rec-table state-table">
        <thead>
          <tr>
            <th scope="col">채널</th>
            <th scope="col">버전</th>
            <th scope="col">마지막으로 쓴 곳</th>
            <th scope="col">시각</th>
            <th scope="col">요약</th>
          </tr>
        </thead>
        <tbody>
          {channels.map((c) => {
            const hit = c.mine.length > 0;
            const read = reads.includes(c.name);
            const expanded = open === c.name;
            return (
              <Fragment key={c.name}>
                <tr className={cx("rec", hit && "is-hit", read && "is-read")} data-seq={c.seq} data-channel={c.name} data-hit={hit || undefined}>
                  <th scope="row">
                    <button type="button" className="row-toggle channel-btn" onClick={() => setOpen(expanded ? null : c.name)} aria-expanded={expanded}>
                      {expanded ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
                      <span className="mono channel-name">
                        {hit ? <HitLabel /> : null}
                        {c.name}
                      </span>
                    </button>
                    {c.name === REUSE_CHANNEL ? <span className="channel-tag">재사용 기록</span> : null}
                    {hit ? <span className="channel-tag is-write">씀 {c.mine.length < c.history.length ? c.mine.map((v) => `v${v}`).join(", ") : ""}</span> : null}
                    {read ? <span className="channel-tag">읽음</span> : null}
                  </th>
                  <td className="mono num">v{c.version}</td>
                  <td className="mono channel-writer">{c.writer}</td>
                  <td className="mono num">{clock(c.t)}</td>
                  <td className="channel-summary">{c.name === REUSE_CHANNEL ? reuseSummary(c.history) : c.summary}</td>
                </tr>
                {expanded ? (
                  <tr className="row-detail state-history">
                    <td colSpan={5}>
                      <ol className="channel-history">
                        {c.history.map((h, i) => (
                          <li key={h.seq} className={cx(c.mine.includes(i + 1) && "is-hit")}>
                            <span className="mono num">v{i + 1}</span>
                            <span className="mono num">{clock(h.t)}</span>
                            <span className="mono">{h.writer}</span>
                            <span>{h.summary}</span>
                          </li>
                        ))}
                      </ol>
                    </td>
                  </tr>
                ) : null}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- checkpoints ---------- */

/** LangGraph checkpoint ids are time-ordered UUIDs that share their first block within a run: show the blocks that differ */
function shortCheckpoint(id: string): string {
  const blocks = id.split("-");
  return blocks.length === 5 && id.length === 36 ? `…${blocks.slice(1, 4).join("-")}` : id;
}

// Read-only: a run is looked at here. Running again with other parts, from one of these checkpoints or from the
// start, is what a section experiment does.
function Checkpoints({ state, focus }: { state: RunState; focus: Focus }) {
  const checkpoints = state.checkpoints;
  const mine = (next: string[]) => checkpointBefore(focus.node, next);
  const hits = checkpoints.filter((c) => mine(c.next)).length;
  if (checkpoints.length === 0) {
    return (
      <div className="records checkpoints">
        <p className="rec-empty">아직 체크포인트가 없습니다. 노드가 한 단계 끝날 때마다 그때의 상태가 하나씩 저장됩니다.</p>
      </div>
    );
  }
  return (
    <div className="records checkpoints">
      {focus.node ? (
        <NodeNote hits={hits}>
          {hits ? `${focus.label} 노드 직전에 저장된 체크포인트 ${hits}건` : `${focus.label} 노드 직전에 저장된 체크포인트는 없습니다.`}
        </NodeNote>
      ) : null}
      <table className="rec-table ckpt-table">
        <thead>
          <tr>
            <th scope="col">체크포인트</th>
            <th scope="col" className="num">순번</th>
            <th scope="col" className="num">시각</th>
            <th scope="col">다음에 실행할 노드</th>
          </tr>
        </thead>
        <tbody>
          {checkpoints.map((c) => {
            const hit = mine(c.next);
            return (
              <tr key={c.id} className={cx("ckpt rec", hit && "is-hit")} data-seq={c.seq} data-hit={hit || undefined}>
                <th scope="row" className="mono ckpt-id" title={c.id}>
                  {hit ? <HitLabel /> : null}
                  {shortCheckpoint(c.id)}
                </th>
                <td className="mono num ckpt-step">{c.step}</td>
                <td className="mono num">{clock(c.t)}</td>
                <td className="mono ckpt-next">{c.next.length ? c.next.join(", ") : "끝"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- the block ---------- */

const RECORD_TABS = ["events", "state", "checkpoints"] as const;
export type RecordTab = (typeof RECORD_TABS)[number];

export function isRecordTab(value: string | null): value is RecordTab {
  return (RECORD_TABS as readonly string[]).includes(value ?? "");
}

const TAB_LABEL: Record<RecordTab, string> = { events: "이벤트", state: "상태", checkpoints: "체크포인트" };

interface Props {
  runId: string;
  graph: GraphSpec;
  state: RunState;
  selected: string | null;
  tab: RecordTab;
  onTab: (tab: RecordTab) => void;
  /** only the selected node's events (set from a node's "이벤트" button, cleared here) */
  scoped: boolean;
  onScoped: (scoped: boolean) => void;
}

export function RunRecords({ runId, graph, state, selected, tab, onTab, scoped, onScoped }: Props) {
  const [filter, setFilter] = useState<EventFilter>("all");
  const tabs = useRef<HTMLDivElement>(null);
  const spec = selected ? (graph.nodes.find((n) => n.id === selected) ?? null) : null;
  const focus: Focus = { runId, node: selected, label: spec?.label ?? selected ?? "" };
  const counts: Record<RecordTab, number> = { events: state.lastSeq, state: Object.keys(state.channels).length, checkpoints: state.checkpoints.length };

  const onTabKey = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const at = RECORD_TABS.indexOf(tab);
    const to = { ArrowRight: (at + 1) % RECORD_TABS.length, ArrowLeft: (at + RECORD_TABS.length - 1) % RECORD_TABS.length, Home: 0, End: RECORD_TABS.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    onTab(RECORD_TABS[to]);
    tabs.current?.querySelector<HTMLElement>(`[data-tab="${RECORD_TABS[to]}"]`)?.focus();
  };

  return (
    <section className="run-block run-records" id="run-records" aria-labelledby="run-records-title">
      <header className="run-block-head">
        <h2 id="run-records-title" className="run-block-title">
          기록
        </h2>
        <div className="tabs rec-tabs" role="tablist" aria-labelledby="run-records-title" ref={tabs} onKeyDown={onTabKey}>
          {RECORD_TABS.map((id) => (
            <button key={id} type="button" role="tab" id={`rec-tab-${id}`} data-tab={id} aria-selected={tab === id} aria-controls="rec-panel" tabIndex={tab === id ? 0 : -1} className={cx("tab", tab === id && "is-active")} onClick={() => onTab(id)}>
              {TAB_LABEL[id]}
              <span className="tab-count num">{counts[id]}</span>
            </button>
          ))}
        </div>
        <Popover label="기록 읽는 법" side="below" className="btn-ghost btn-icon" button={<CircleHelp size={15} aria-hidden="true" />}>
          <ul className="help-list">
            <li>세 목록 모두 시간순입니다(위가 먼저). 노드를 고르면 그 노드의 기록이 바탕색과 굵은 글씨로 표시됩니다.</li>
            <li>재생을 켜면 목록도 그 이벤트 시점까지만 보입니다.</li>
            <li>
              여기서는 실행을 읽기만 합니다. 부품을 바꾸거나 체크포인트에서 이어 실행하는 일은 <Link to="/lab/experiments">구간 실험</Link>에서 합니다.
            </li>
          </ul>
        </Popover>
      </header>
      <div className="rec-panel" role="tabpanel" id="rec-panel" aria-labelledby={`rec-tab-${tab}`}>
        {tab === "events" ? <EventLog upto={state.lastSeq} focus={focus} filter={filter} onFilter={setFilter} scoped={scoped} onScoped={onScoped} /> : null}
        {tab === "state" ? <StateTable state={state} spec={spec} focus={focus} /> : null}
        {tab === "checkpoints" ? <Checkpoints state={state} focus={focus} /> : null}
      </div>
    </section>
  );
}

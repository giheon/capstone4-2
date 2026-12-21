// Task flow as a Gantt: one lane per stage/actor, bars are LangGraph tasks (node runs, tool calls, human waits).
import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { clock, duration } from "../lib/format";
import { type RunState, type TaskSpan, withinNode } from "../lib/runState";
import { cx } from "../ui";
import { viewStatus } from "./runFacts";
import { STATUS_WORD } from "./status";

interface Lane {
  id: string;
  label: string;
  match: (node: string) => boolean;
}

const LANES: Lane[] = [
  { id: "ingest", label: "수집", match: (n) => n === "ingest" },
  { id: "perceive", label: "지각 (병렬)", match: (n) => n.startsWith("perceive/") },
  { id: "identity", label: "사람 · 대상 확인", match: (n) => n === "await_identity" },
  { id: "intake", label: "사람 · 신원 · 동의 확인", match: (n) => n === "intake" || n === "await_intake" },
  { id: "la-model", label: "Analyst · 추론", match: (n) => n === "legal_analyst/model" },
  { id: "la-tools", label: "Analyst · 도구", match: (n) => n.startsWith("legal_analyst/") && n !== "legal_analyst/model" },
  { id: "answers", label: "사람 · 질문 답변", match: (n) => n === "await_answers" },
  { id: "plan", label: "계획 · 검토 안내", match: (n) => n === "plan" || n === "review_guide" },
  { id: "review", label: "사람 · 검토", match: (n) => n === "await_review" },
  // a run whose audit is one deterministic step has no model or tool tasks inside the auditor: show the step itself
  { id: "au-check", label: "Auditor · 요건 대조", match: () => false },
  { id: "au-model", label: "Auditor · 추론", match: (n) => n === "auditor/model" },
  { id: "au-tools", label: "Auditor · 도구", match: (n) => n.startsWith("auditor/") && n !== "auditor/model" },
  { id: "confirm", label: "사람 · 권고 확인", match: (n) => n === "await_audit_confirm" },
  { id: "output", label: "렌더 · 검증 · 보고서", match: (n) => n === "render_original" || n === "verify_output" || n === "report" },
];

type BarKind = "human" | "model" | "validator" | "tool" | "step";

function barKind(node: string): BarKind {
  if (node.startsWith("await_")) return "human";
  if (node.endsWith("/model")) return "model";
  if (node.endsWith("/validate")) return "validator";
  if (node.startsWith("legal_analyst/") || node.startsWith("auditor/")) return "tool";
  return "step";
}

/** what a bar is, in words: its form says the same (lab.css, .bar-*), and neither is told by colour */
const KIND_WORD: Record<BarKind, string> = { model: "모델 호출", tool: "도구 호출", step: "단계", validator: "검증", human: "사람 응답" };
const REUSED_WORD = "저장된 결과 재사용";

/** the key above the lanes: every form a bar can take, drawn as the bars are, with its word */
const KEY: [form: string, word: string][] = [
  ["bar-model", KIND_WORD.model],
  ["bar-tool", KIND_WORD.tool],
  ["bar-step", KIND_WORD.step],
  ["bar-validator", KIND_WORD.validator],
  ["bar-human", KIND_WORD.human],
  ["is-reused", REUSED_WORD],
  ["is-error", STATUS_WORD.error],
];

function shortName(node: string): string {
  const name = node.split("/").pop() ?? node;
  return name.replace(/^await_/, "");
}

const STEPS = [1000, 2000, 5000, 10000, 15000, 30000, 60000, 120000, 300000];
/** px of a lane row; a bar is 4px shorter */
const ROW = 22;

interface Props {
  state: RunState;
  now: number;
  selected: string | null;
  onSelect: (id: string) => void;
  open: boolean;
  onToggle: () => void;
}

export function TaskTimeline({ state, now, selected, onSelect, open, onToggle }: Props) {
  const trackRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, [open]);

  const total = Math.max(now, state.lastT, 8000) * 1.04;
  const x = (t: number) => (t / total) * width;
  const step = STEPS.find((s) => total / s <= 9) ?? 600000;
  const ticks = Array.from({ length: Math.floor(total / step) + 1 }, (_, i) => i * step);

  const lanes = useMemo(() => {
    const auditorInner = state.tasks.some((t) => t.node.startsWith("auditor/"));
    return LANES.map((lane) => {
      const spans = state.tasks.filter((t) => lane.match(t.node) || (lane.id === "au-check" && !auditorInner && t.node === "auditor"));
      // greedy packing so parallel tasks get their own row inside the lane
      const rows: TaskSpan[][] = [];
      for (const span of spans) {
        const end = (s: TaskSpan) => s.end ?? Number.POSITIVE_INFINITY;
        const row = rows.find((r) => end(r[r.length - 1]) <= span.start);
        if (row) row.push(span);
        else rows.push([span]);
      }
      return { lane, rows };
    }).filter((l) => l.rows.length > 0);
  }, [state.tasks]);

  const reused = (node: string) => viewStatus(state, node) === "reused";

  return (
    <section className={cx("run-block timeline", !open && "is-closed")} aria-labelledby="timeline-title">
      <header className="run-block-head">
        <h2 id="timeline-title" className="run-block-title">
          태스크 흐름
        </h2>
        <span className="run-block-note num">
          태스크 {state.tasks.length} · 사람 응답 {state.waits.length}회
        </span>
        <button type="button" className="btn btn-sm btn-ghost run-block-fold" onClick={onToggle} aria-expanded={open} aria-controls="timeline-body">
          {open ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
          {open ? "접기" : "펼치기"}
        </button>
      </header>
      {open ? (
        <ul className="tl-key" aria-label="막대 읽는 법">
          {KEY.map(([form, word]) => (
            <li key={form}>
              <span className={cx("tl-bar-sample", form)} aria-hidden="true" />
              {word}
            </li>
          ))}
        </ul>
      ) : null}
      {open ? (
        <div className="tl-grid" id="timeline-body">
          <div className="tl-axis-label" />
          <div className="tl-axis" ref={trackRef}>
            {ticks.map((t) => (
              <span key={t} className="tl-tick mono num" style={{ left: x(t) }}>
                {clock(t)}
              </span>
            ))}
          </div>
          {lanes.map(({ lane, rows }) => (
            <LaneRow key={lane.id} label={lane.label} rows={rows} x={x} now={now} selected={selected} onSelect={onSelect} ticks={ticks} reused={reused} />
          ))}
          {lanes.length === 0 ? <p className="rec-empty tl-empty">아직 실행된 태스크가 없습니다. 노드가 실행되면 시간 순서대로 막대가 놓입니다.</p> : null}
          <div className="tl-now" style={{ left: `calc(var(--tl-label) + ${x(now)}px)` }} aria-hidden="true" />
        </div>
      ) : null}
    </section>
  );
}

function LaneRow({
  label,
  rows,
  x,
  now,
  selected,
  onSelect,
  ticks,
  reused,
}: {
  label: string;
  rows: TaskSpan[][];
  x: (t: number) => number;
  now: number;
  selected: string | null;
  onSelect: (id: string) => void;
  ticks: number[];
  reused: (node: string) => boolean;
}) {
  return (
    <>
      <div className="tl-lane-label" style={{ height: rows.length * ROW + 6 }}>
        {label}
      </div>
      <div className="tl-lane" style={{ height: rows.length * ROW + 6 }}>
        {ticks.map((t) => (
          <span key={t} className="tl-grid-line" style={{ left: x(t) }} />
        ))}
        {rows.map((row, r) =>
          row.map((span) => {
            const end = span.end ?? now;
            const left = x(span.start);
            const w = Math.max(3, x(end) - left);
            const kind = barKind(span.node);
            const name = shortName(span.node);
            const stored = reused(span.node);
            const failed = span.result === "error";
            // what the bar is and what became of it, in words, before when and how long
            const said = [span.node, KIND_WORD[kind], stored ? REUSED_WORD : "", failed ? STATUS_WORD.error : "", `${clock(span.start)}–${span.end !== undefined ? clock(span.end) : "진행 중"}`, duration(end - span.start)].filter(Boolean).join(" · ");
            return (
              <button
                type="button"
                key={span.task}
                className={cx(
                  "tl-bar",
                  `bar-${kind}`,
                  span.end === undefined && "is-open",
                  stored && "is-reused",
                  failed && "is-error",
                  // a node holds what is inside it: an agent's bars are its model turns and tool calls
                  withinNode(selected, span.node) && "is-selected",
                )}
                style={{ left, width: w, top: 3 + r * ROW }}
                onClick={() => onSelect(span.node)}
                title={said}
                aria-label={said}
              >
                {/* the name stands on its own solid ground: the bar's fill (a hatch, a mid grey) is not a text background */}
                {w > 58 ? <span className="tl-bar-text">{name}</span> : null}
              </button>
            );
          }),
        )}
      </div>
    </>
  );
}

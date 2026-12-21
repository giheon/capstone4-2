import { useQuery } from "@tanstack/react-query";
import { returnedDocuments, sourceQuery, wireToolBodies } from "./evidence";
import { ArrowDownLeft, ArrowRight, BookOpenText, Check, ChevronRight, CornerDownRight, Terminal } from "lucide-react";
import type { RunEvent } from "../../api/contract";
import { duration } from "../../lib/format";
import { type Entry, type RecordRef } from "./data";
import type { FlowBranch } from "./flow";
import { Disclosure, Highlight, Reader } from "./Reader";

export function parseValue(s: string): unknown {
  try {
    return JSON.parse(s);
  } catch {
    return s;
  }
}
type Result = Extract<RunEvent, { kind: "tool.result" }>;
function ResultView({
  result,
  query,
  cited,
  onEvidence,
}: {
  result: Result;
  query: string;
  cited: Set<string>;
  onEvidence: (id: string) => void;
}) {
  const text = result.text ?? result.summary;
  const parsed = result.tool === "search_law" && result.text !== undefined ? returnedDocuments(text) : undefined;
  if (!parsed?.docs.length)
    return (
      <Reader
        title={result.text === undefined ? "반환 요약" : result.tool === "get_document" ? "법률 원문" : "반환값"}
        value={parseValue(text)}
        tree
        query={query}
      />
    );
  return (
    <div className="ri-documents">
      {parsed.intro.map((line, i) => (
        <p className="ri-caption" key={i}>
          {line}
        </p>
      ))}
      {parsed.docs.map((d, i) => (
        <details className="ri-doc" key={i}>
          <summary>
            <BookOpenText size={15} />
            <span>
              <small>
                {d.group}
                {d.group && " · "}
                {d.id}
              </small>
              <strong>
                <Highlight text={d.title} query={query} />
              </strong>
            </span>
            {cited.has(d.id) && (
              <span className="ri-cited">
                <Check size={12} />
                인용
              </span>
            )}
            <ChevronRight size={14} />
          </summary>
          <div className="ri-doc-body">
            <Highlight text={d.lines.join("\n").trim()} query={query} />
            <button className="ri-action" onClick={() => onEvidence(d.id)}>
              근거 추적 <ArrowRight size={13} />
            </button>
          </div>
        </details>
      ))}
      <Disclosure label="도구 응답 전문">
        <Reader title="도구 응답" value={text} query={query} />
      </Disclosure>
    </div>
  );
}
function ConsumerLink({ run, record, call, results, open }: {
  run: string; record: RecordRef; call: string; results: Result[]; open: (id: string) => void;
}) {
  const capture = useQuery({ ...sourceQuery(run, record.id), retry: false });
  const bodies = capture.data ? wireToolBodies(capture.data, call) : [];
  const matched = results.some(r => r.text !== undefined && bodies.includes(r.text));
  const label = matched ? "반환 본문 일치" : bodies.length ? "반환 ID 일치" : "반환 ID 색인";
  return <button onClick={() => open(record.id)}>{label} · {record.title}</button>;
}

export function ToolView({
  run,
  row,
  branch,
  rows,
  selectedSeq,
  related,
  cited,
  query,
  select,
  openRecord,
  onEvidence,
}: {
  run: string;
  row: Entry;
  branch?: FlowBranch;
  rows: Entry[];
  selectedSeq: number;
  related: RecordRef[];
  cited: Set<string>;
  query: string;
  select: (r: Entry) => void;
  openRecord: (id: string) => void;
  onEvidence: (id: string) => void;
}) {
  const call = row.events[0];
  if (call.kind !== "tool.call" && call.kind !== "tool.result") return null;
  const args = call.kind === "tool.call" ? parseValue(call.args) : undefined;
  const fields = args && typeof args === "object" && !Array.isArray(args) ? Object.entries(args) : undefined;
  const results = row.events.filter((e): e is Result => e.kind === "tool.result");
  const resultId = results.find((r) => r.seq === selectedSeq)?.seq;
  const task = branch?.children
    .find((b) => !b.row && b.title === "단계 기록")
    ?.children.find((b) => b.row?.events[0].kind === "node.start")?.row;
  const consumers = related.filter((rec) => rec.kind === "dispatch" && rec.inputToolIds?.includes(call.call));
  const later =
    results.length === 1
      ? rows
          .filter(
            (r) =>
              r.seq > results[0].seq &&
              r.events[0].kind === "llm" &&
              r.events[0].agent === call.agent &&
              r.duration !== undefined &&
              r.t - r.duration > results[0].t,
          )
          .sort((a, b) => a.t - a.duration! - (b.t - b.duration!))[0]
      : undefined;
  const rank = related.find((r) => r.kind === "retrieval");
  return (
    <div className="ri-tool-io">
      {call.kind === "tool.call" && !resultId && (
        <section>
          <header>
            <Terminal size={16} />
            <h3>호출 인자</h3>
            {fields && <small>{fields.length}개 필드</small>}
          </header>
          {fields?.length ? (
            fields.map(([name, value]) => (
              <div className="ri-arg" key={name}>
                <code>{name}</code>
                {call.tool === "ask_user" &&
                name === "questions" &&
                Array.isArray(value) &&
                value.every((q) => q && typeof q.prompt_ko === "string") ? (
                  <ol className="ri-query-list">
                    {value.map((question, i) => (
                      <li key={i}>
                        <details className="ri-q-argument">
                          <summary>{question.prompt_ko}</summary>
                          <Reader title="질문 인자" value={question} tree query={query} />
                        </details>
                      </li>
                    ))}
                  </ol>
                ) : Array.isArray(value) && value.every((v) => typeof v === "string") ? (
                  <ol className="ri-query-list">
                    {value.map((v, i) => (
                      <li key={i}>
                        <Highlight text={v} query={query} />
                      </li>
                    ))}
                  </ol>
                ) : typeof value === "string" ? (
                  <p>
                    <Highlight text={value} query={query} />
                  </p>
                ) : (
                  <Reader title={name} value={value} tree query={query} />
                )}
              </div>
            ))
          ) : (
            <Reader title="도구 입력" value={args} query={query} />
          )}
        </section>
      )}
      {task && !resultId && (
        <div className="ri-execution">
          <CornerDownRight size={14} />
          <span>{results.some((r) => r.blocked) ? "도구 처리 단계" : "도구 실행"}</span>
          <button onClick={() => select(task)}>{task.node}</button>
          {task.duration !== undefined && <time>{duration(task.duration)}</time>}
        </div>
      )}
      {results
        .filter((r) => !resultId || r.seq === resultId)
        .map((r) => (
          <section key={r.seq}>
            <header>
              <ArrowDownLeft size={17} />
              <h3>반환 결과</h3>
              <small>{r.blocked ? "실행 전 차단" : r.ok ? "성공" : "실패"}</small>
              {rank && (
                <button className="ri-action" onClick={() => openRecord(rank.id)}>
                  검색 순위 <ArrowRight size={13} />
                </button>
              )}
            </header>
            <ResultView result={r} cited={cited} query={query} onEvidence={onEvidence} />
          </section>
        ))}
      {!results.length && <p className="ri-caption">반환 기록 없음</p>}
      {consumers.length > 0 && (
        <div className="ri-links">
          {consumers.map((r) => (
            <ConsumerLink key={r.id} run={run} record={r} call={call.call}
              results={resultId ? results.filter(res => res.seq === resultId) : results} open={openRecord} />
          ))}
        </div>
      )}
      {!consumers.length && later && (
        <div className="ri-execution">
          <CornerDownRight size={14} />
          <span>반환 후 모델 호출 · 시작 시각 기준</span>
          <button onClick={() => select(later)}>
            {later.title} <ArrowRight size={12} />
          </button>
        </div>
      )}
    </div>
  );
}

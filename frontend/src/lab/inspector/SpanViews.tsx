import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Check, CircleAlert, CopyCheck, Equal, FileInput, MessageSquare, Minus, Plus } from "lucide-react";
import type { Dispatch } from "./Lineage";
import { HistoryInput, HistoryMessage, type CallHistory } from "./ModelHistory";
import { request } from "../../api/client";
import type { RunEvent } from "../../api/contract";
import { type Entry, type RecordRef, sourceUrl } from "./data";
import { Disclosure, Highlight, Reader } from "./Reader";
import { types, type SpanType } from "./semantics";

export function TypeMark({ type }: { type: SpanType }) {
  const { icon: Icon, label, family } = types[type];
  return (
    <span className="ri-type" data-family={family}>
      <Icon size={14} aria-hidden="true" />
      {label}
    </span>
  );
}

export function MessageView({
  role,
  title,
  value,
  query,
}: {
  role: "system" | "user" | "assistant" | "tool";
  title: string;
  value: unknown;
  query: string;
}) {
  const type = role === "tool" ? "toolMessage" : role;
  return (
    <section className="ri-message" data-family={types[type].family}>
      <TypeMark type={type} />
      {Array.isArray(value) && value.length > 0 ? (
        <>
          <h3>{title}</h3>
          {value.map((block, index) => {
            if (typeof block === "string") return <Reader key={index} title="텍스트" value={block} query={query} />;
            if (block && typeof block === "object") {
              if (["text", "input_text", "output_text"].includes(block.type) && typeof block.text === "string")
                return <Reader key={index} title="텍스트" value={block.text} query={query} />;
              if (block.type === "tool_use" && typeof block.name === "string")
                return (
                  <div className="ri-chat-tool" key={index}>
                    <TypeMark type="tool" />
                    <strong>{block.name}</strong>
                    <Disclosure label="호출 인자">
                      <Reader title={block.name} value={block.input} query={query} tree />
                    </Disclosure>
                  </div>
                );
            }
            return (
              <Disclosure
                key={index}
                label={typeof block?.type === "string" ? block.type + " 블록" : "메시지 블록 " + (index + 1)}
              >
                <Reader title="블록 원문" value={block} query={query} tree />
              </Disclosure>
            );
          })}
          <Reader compact title={title + " 원문"} value={value} query={query} />
        </>
      ) : (
        <Reader title={title} value={value} query={query} tree={typeof value === "object"} />
      )}
    </section>
  );
}

type Model = Extract<RunEvent, { kind: "llm" }>;
type Capture = {
  case_id?: string;
  node?: string;
  capture_point?: string;
  human_text?: string;
  human_content?: unknown;
  system_content?: unknown;
};
export function ModelIO({
  team,
  dispatch,
  run,
  model,
  first,
  captured,
  related,
  query,
  open,
  linkedTools,
  stepTools,
  select,
}: {
  team: boolean;
  dispatch?: Dispatch;
  linkedTools: Entry[];
  stepTools: Entry[];
  select: (r: Entry) => void;
  run: string;
  model: Model;
  first: boolean;
  captured?: RecordRef;
  related: RecordRef[];
  query: string;
  open: (id: string) => void;
}) {
  const attempt = dispatch?.attempts.at(-1);
  const hasWireInput = !!attempt?.request && !attempt.incomplete && !attempt.omissions.length;
  const hasWireReply = dispatch?.status === "complete" && !!dispatch.output?.length && !dispatch.outputOmissions?.length;
  const historyEnabled = team && (!hasWireInput || !hasWireReply) && model.node === "legal_analyst/model";
  const checkpoint = useQuery({
    queryKey: ["model-history", run, model.seq],
    enabled: historyEnabled, retry: false,
    queryFn: () => request<CallHistory>("/lab/runs/" + encodeURIComponent(run) + "/model-history/" + model.seq),
  });
  const history = historyEnabled ? checkpoint.data : undefined;
  const response = related.filter((r) => r.kind === "message" && (r.role === "ai" || r.role === "assistant") && r.message === model.messageId);
  const stored = useQuery({
    queryKey: ["inspector-dispatch", run, captured?.id, model.inputSha],
    enabled: team && !hasWireInput && !!(first && captured && model.node === "legal_analyst/model" && model.messagesIn === 1 && model.inputSha),
    retry: false,
    queryFn: async () => {
      const data = await request<Capture>(sourceUrl(run, captured!.id));
      if (
        data.case_id !== run ||
        data.node !== model.node ||
        data.capture_point !== "model_dispatch" ||
        typeof data.human_content !== "string" ||
        !globalThis.crypto?.subtle
      )
        return null;
      // The graph fingerprints the input history before middleware adds the system prompt.
      // Only confirm the archived single-human-message shape here.
      const serialized = '[["human", ' + JSON.stringify(data.human_content) + ", null, null]]";
      const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(serialized));
      const prefix = [...new Uint8Array(hash).slice(0, 8)].map((n) => n.toString(16).padStart(2, "0")).join("");
      return prefix === model.inputSha ? data : null;
    },
  });
  const data = first && captured ? stored.data : null;
  const showReply = !hasWireReply || model.stop || linkedTools.length > 0 || stepTools.length > 0;
  if (hasWireInput && !showReply) return null;
  return (
    <div className="ri-io-grid">
      {!hasWireInput && <section className="ri-io-col">
        <h3>
          <FileInput size={15} />
          모델 입력
        </h3>
        {data && captured ? (
          <div className="ri-dispatch-ready">
            <p className="ri-caption">첫 요청 · 입력 해시 일치</p>
            <MessageView role="user" title="입력 메시지" value={data.human_content} query={query} />
            <button className="ri-action" onClick={() => open(captured.id)}>
              시스템 지시 · 도구 정의 <ArrowRight size={13} />
            </button>
          </div>
        ) : history && (history.messages.length > 0 || history.related.length > 0) ? (
          <HistoryInput history={history} query={query} />
        ) : (
          <>
            <strong className="ri-measure">
              {model.messagesIn === undefined ? "—" : model.messagesIn}
              <small> 메시지</small>
            </strong>
            <p className="ri-caption">
              {(stored.isFetching || checkpoint.isFetching) ? "기록 대조 중…" : stored.isError || checkpoint.isError || history?.status === "unavailable" ? "입력 기록 조회 실패" : history?.inputAmbiguous ? "대조된 대화가 서로 다름" : "연결된 입력 전문 없음"}
            </p>
            {stored.isError && (
              <button className="ri-action" onClick={() => stored.refetch()}>
                재시도
              </button>
            )}
          </>
        )}
      </section>}
      {showReply && <section className="ri-io-col">
        <h3>
          <MessageSquare size={15} />
          모델 응답
        </h3>
        {model.stop && (
          <>
            <div className="ri-measure ri-stop">{model.stop}</div>
            <p className="ri-caption">종료 사유</p>
          </>
        )}
        {hasWireReply ? null : response.length === 1 ? (
          <button className="ri-action" onClick={() => open(response[0].id)}>
            응답 메시지 열기 <ArrowRight size={13} />
          </button>
        ) : history?.reply ? (
          <div data-history="reply">
            <p className="ri-caption">체크포인트 응답 · 메시지 ID 일치</p>
            <HistoryMessage message={history.reply} query={query} />
          </div>
        ) : (
          <p className="ri-caption">{history?.replyAmbiguous ? "같은 ID의 응답 내용이 서로 다름" : checkpoint.isError || history?.status === "unavailable" ? "응답 기록 조회 실패" : "연결된 응답 전문 없음"}</p>
        )}
        {(linkedTools.length > 0 || stepTools.length > 0) && (
          <div className="ri-model-tools">
            {[
              { calls: linkedTools, label: "모델이 요청한 도구", showArgs: false },
              { calls: stepTools, label: "같은 모델 단계의 도구 호출", showArgs: !dispatch?.output?.length && !history?.reply && response.length !== 1 },
            ].map(({ calls, label, showArgs }) => {
              return (
                calls.length > 0 && (
                  <div key={label}>
                    <small>{label}</small>
                    {calls.map((r) => (
                      <div key={r.seq}>
                        <button className="ri-action" onClick={() => select(r)}>
                          <ArrowRight size={13} />
                          {r.title}
                        </button>
                        {showArgs && r.events[0].kind === "tool.call" && (
                          <Reader compact title="기록된 호출 인자" value={r.events[0].args} query={query} />
                        )}
                      </div>
                    ))}
                  </div>
                )
              );
            })}
          </div>
        )}
      </section>}
    </div>
  );
}

export function ValidationView({ event }: { event: Extract<RunEvent, { kind: "validator" }> }) {
  const Icon = event.ok ? Check : CircleAlert;
  return (
    <section className="ri-verdict" data-outcome={event.ok ? "ok" : "fail"}>
      <div>
        <Icon size={21} />
        <h3>{event.ok ? "검증 통과" : "검증 실패"}</h3>
        <small>지적 사항 {event.issues.length}건</small>
      </div>
      {!!event.issues.length && (
        <ol>
          {event.issues.map((s, i) => (
            <li key={i}>{s}</li>
          ))}
        </ol>
      )}
    </section>
  );
}

export function StateDiff({
  prior,
  current,
  query,
}: {
  prior?: Extract<RunEvent, { kind: "state" }>;
  current: Extract<RunEvent, { kind: "state" }>;
  query: string;
}) {
  const same = prior?.summary === current.summary;
  return (
    <section className="ri-change">
      <header>
        <h3>상태 기록 비교</h3>
        <code>{current.channel}</code>
      </header>
      {prior && (
        <div>
          <Minus size={14} />
          <small>이전 기록</small>
          <p>
            <Highlight text={prior.summary} query={query} />
          </p>
        </div>
      )}
      <div>
        {same ? <Equal size={14} /> : <Plus size={14} />}
        <small>{same ? "동일한 기록" : "현재 기록"}</small>
        <p>
          <Highlight text={current.summary} query={query} />
        </p>
      </div>
    </section>
  );
}

export function DuplicateMessage({
  row,
  openResult,
  text,
  query,
}: {
  row: Entry;
  openResult: () => void;
  text: string;
  query: string;
}) {
  return (
    <div className="ri-duplicate">
      <CopyCheck size={18} />
      <div>
        <h3>도구 반환값과 같은 메시지</h3>
        <button className="ri-action" onClick={openResult}>
          {row.title} 반환 결과 <ArrowRight size={13} />
        </button>
        <Disclosure label="메시지 본문">
          <MessageView role="tool" title="도구 메시지" value={text} query={query} />
        </Disclosure>
      </div>
    </div>
  );
}

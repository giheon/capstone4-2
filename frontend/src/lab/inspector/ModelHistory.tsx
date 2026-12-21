import { Disclosure, Reader } from "./Reader";

type Call = { id: string; name: string; args: Record<string, unknown> };
type Message = { role: string; content: string; calls: Call[]; toolCallId?: string };
type Related = { seq: number; kind: string; tool?: string; role?: string; args?: string; text?: string; summary?: string; messageSeq?: number };

export type CallHistory = {
  messages: Message[]; reply: Message | null; priorCount: number | null; related: Related[];
  status: string; inputAmbiguous: boolean; replyAmbiguous: boolean;
};

const roles: Record<string, string> = { user: "User", assistant: "Assistant", tool: "Tool Message", system: "System" };

export function HistoryMessage({ message, query }: {message: Message; query: string}) {
  return <div className="ri-history-message">
    <small>{roles[message.role] ?? message.role}</small>
    {message.content && <Reader compact title={message.role === "tool" ? "도구 반환 원문" : "메시지 본문"} value={message.content} query={query} />}
    {message.calls.map((call, i) => {
      const previews = call.name === "ask_user" && Array.isArray(call.args.questions)
        ? call.args.questions.map(q => q?.prompt_ko).filter((q): q is string => typeof q === "string")
        : call.name === "search_law" && Array.isArray(call.args.queries)
          ? call.args.queries.filter((q): q is string => typeof q === "string") : [];
      return <div key={i}><strong>{call.name}</strong>
        {previews.length > 0 && <ul>{previews.map((text, j) => <li key={j}>{text}</li>)}</ul>}
        <Reader compact title="호출 인자" value={call.args} query={query} tree />
      </div>;
    })}
  </div>;
}

export function HistoryInput({ history, query }: {history: CallHistory; query: string}) {
  if (!history.messages.length) return <div data-history="events">
    <p className="ri-caption">관련 이벤트 · 모델 입력 여부 미확인</p>
    {history.inputAmbiguous && <p>대조된 대화가 서로 다릅니다.</p>}
    {history.status === "unavailable" && <p>체크포인트 조회 실패</p>}
    {history.related.map(e => <Reader key={e.seq} compact title={`#${e.seq}${e.messageSeq ? " · #" + e.messageSeq : ""} · ${e.tool ?? e.role ?? e.kind}`} value={e.args ?? e.text ?? e.summary ?? ""} query={query}/>)}
  </div>;
  const prior = history.priorCount ?? 0;
  return <div data-history="input">
    <p className="ri-caption">체크포인트 대화 · {history.messages.length}개 일치</p>
    {prior > 0 && <Disclosure label={`이전 호출과 동일한 메시지 ${prior}개`}>
      {history.messages.slice(0, prior).map((m,i) => <HistoryMessage key={i} message={m} query={query} />)}
    </Disclosure>}
    {prior > 0 && <p className="ri-caption">이전 호출 이후 추가된 메시지</p>}
    {history.messages.slice(prior).map((m,i) => <HistoryMessage key={i} message={m} query={query} />)}
    <small className="ri-caption">그래프에 저장된 대화 · 미들웨어 적용 전</small>
  </div>;
}

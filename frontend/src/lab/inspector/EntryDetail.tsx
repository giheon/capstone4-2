import { Check, ChevronRight, Circle, CornerDownRight } from "lucide-react";
import { Link } from "react-router";
import { type Question, type CaseDetail } from "../../api/contract";
import { duration, money } from "../../lib/format";
import { type Entry, type RecordRef, type BudgetEvent, budgetLabels, atLimit } from "./data";
import type { FlowBranch } from "./flow";
import { ModelIO, MessageView, TypeMark, ValidationView, StateDiff, DuplicateMessage } from "./SpanViews";
import { StageArtifacts, DispatchPanel, useDispatchRecord } from "./Lineage";
import { resultHeaders } from "./evidence";
import { ToolView } from "./ToolView";
import { spanType, types } from "./semantics";
import { Reader, Disclosure } from "./Reader";

export function QuestionDetail({ q, query }: { q: Question; query: string }) {
  const actual = q.options.find((o) => o.value === q.answer)?.label ?? q.answer;
  return (
    <section className="ri-answer">
      <div className="ri-path">
        {q.id} · {q.round}라운드
      </div>
      <h3>{q.prompt}</h3>
      <ul>
        {q.options.map((o) => (
          <li key={o.value} className={o.value === q.answer ? "picked" : ""}>
            {o.value === q.answer ? <Check size={14} /> : <Circle size={12} />} {o.label}
            {o.value === q.answer && <small>선택</small>}
          </li>
        ))}
      </ul>
      <p>
        <b>응답</b> {q.answerText || actual || (q.status === "pending" ? "응답 대기" : "미기록")}
      </p>
      <Disclosure label="질문 기록">
        <Reader title="저장 원문" value={q} query={query} />
      </Disclosure>
    </section>
  );
}
function Limits({ events, selectedSeq }: { events: BudgetEvent[]; selectedSeq?: number }) {
  return (
    <table className="ri-limits">
      <thead>
        <tr>
          <th scope="col">항목</th>
          <th scope="col">사용</th>
          <th scope="col">한도</th>
          <th scope="col">기록</th>
        </tr>
      </thead>
      <tbody>
        {events.map((e) => (
          <tr key={e.seq} data-selected={e.seq === selectedSeq || undefined}>
            <th scope="row">
              {budgetLabels[e.key]}
              {atLimit(e) && <small>한도 도달</small>}
            </th>
            <td>{e.used}</td>
            <td>
              {e.limit}
              {e.key === "question_rounds" ? "라운드" : "회"}
            </td>
            <td>#{e.seq}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type Props = {
  selectEvent: (seq: number) => void;
  runId: string;
  row: Entry;
  trail: string[];
  branch?: FlowBranch;
  budgetHistory: Entry[];
  team: boolean;
  selectedSeq: number;
  rows: Entry[];
  detail?: CaseDetail;
  records: RecordRef[];
  query: string;
  select: (r: Entry) => void;
  openRecord: (id: string) => void;
  onEvidence: (id: string) => void;
};
export function EntryDetail({
  selectEvent,
  team,
  runId,
  row,
  trail,
  branch,
  budgetHistory,
  selectedSeq,
  rows,
  detail,
  records,
  query,
  select,
  openRecord,
  onEvidence,
}: Props) {
  const e = row.events[0];
  const callId = "call" in e && e.call;
  const uniqueCall = callId && rows.filter((r) => r.events[0].kind === "tool.call" && r.events[0].call === callId).length === 1;
  const messageId = e.kind === "llm" ? e.messageId : undefined;
  const uniqueMessage =
    messageId && rows.filter((r) => r.events[0].kind === "llm" && r.events[0].messageId === messageId).length === 1;
  const related = records.filter((r) => (uniqueCall && r.call === callId) || (uniqueMessage && r.message === messageId));
  const dispatch = related.filter((r) => r.kind === "dispatch");
  const wireRecord = team && e.kind === "llm" && dispatch.length === 1 ? dispatch[0] : undefined;
  const wire = useDispatchRecord(runId, wireRecord);
  const score = records.find((r) => r.kind === "evaluation");
  const childWork =
    branch?.children.filter((b) => b.row && b.row.events[0].kind !== "budget" && b.row.events[0].kind !== "message") ?? [];
  const responses = row.events.filter((e) => e.kind === "tool.result");
  const returnedIds = new Set(responses.flatMap(resultHeaders));
  const citedRefs = new Set(
    [...(detail?.analyses ?? []), ...(detail?.requirements ?? [])].flatMap((a) => a.citations?.map((c) => c.id) ?? []),
  );
  const citations = [...citedRefs].filter((id) => returnedIds.has(id));
  const linkedTools = e.kind === "llm" ? childWork.flatMap((b) => (b.row?.events[0].kind === "tool.call" ? [b.row] : [])) : [];
  const modelStep = branch?.parent;
  const stepTools =
    e.kind === "llm" && modelStep?.row?.node === e.node
      ? modelStep.children.flatMap((b) => (b.row?.events[0].kind === "tool.call" ? [b.row] : []))
      : [];
  const parentEvent = branch?.parent?.row?.events[0];
  const requestingMessages =
    e.kind === "tool.call" && parentEvent?.kind === "llm" && parentEvent.messageId
      ? records.filter((r) => r.message === parentEvent.messageId && r.toolIds?.includes(e.call))
      : [];
  const wait = row.events.find((e) => e.kind === "resume");
  const prior =
    e.kind === "state"
      ? rows.filter((r) => r.seq < row.seq && r.events[0].kind === "state" && r.events[0].channel === e.channel).at(-1)?.events[0]
      : undefined;
  const type = spanType(row);
  const selectedResult = row.events.find((item) => item.kind === "tool.result" && item.seq === selectedSeq);
  const status = selectedResult?.kind === "tool.result" ? (selectedResult.ok ? "완료" : "실패") : row.status;
  const displayType = selectedResult ? "result" : type;
  const owningTool = branch?.parent?.row;
  const matchingReturns =
    e.kind === "message" && e.role === "tool" && owningTool?.events[0].kind === "tool.call"
      ? owningTool.events.filter(
          (x) => x.kind === "tool.result" && x.seq < e.seq && x.tool === e.tool && x.agent === e.agent && x.text === e.text,
        )
      : [];
  const first = e.kind === "llm" && rows.find((r) => r.events[0].kind === "llm" && r.node === e.node) === row;
  const phaseSources =
    e.kind === "llm" && e.node === "legal_analyst/model"
      ? records.filter((r) => r.title === "분석가 첫 요청")
      : row.node.endsWith("/inspect_visual") || ("tool" in e && e.tool === "inspect_visual")
        ? records.filter(r => r.kind === "vlm" && r.requestGroup?.startsWith("analyst/inspect/") && r.title.startsWith("재확인 요청"))
        : row.section === "perception"
          ? records.filter((r) => r.kind === "vlm" && r.title === "입력 프롬프트")
          : [];
  const following =
    e.kind === "validator" && !e.ok
      ? rows
          .filter(
            (r) =>
              r.seq > row.seq &&
              (r.events[0].kind === "validator" || (r.events[0].kind === "tool.call" && r.events[0].tool === "finalize")),
          )
          .slice(0, 2)
      : [];
  return (
    <>
      <div className="ri-path">
        {trail.join(" › ")} · 이벤트 #{selectedResult?.seq ?? row.seq}
        {e.kind === "budget" && row.events.length > 1 ? "–" + row.events.at(-1)!.seq : ""}
      </div>
      <div className="ri-span-heading" data-family={types[displayType].family}>
        <TypeMark type={displayType} />
        <h2>{branch?.title ?? row.title}</h2>
      </div>
      <div className="ri-meta">
        {status && <strong data-status={status}>{status}</strong>}
        <span>시각 {duration(selectedResult?.t ?? row.t)}</span>
        {!selectedResult && row.duration !== undefined && <span>소요 시간 {duration(row.duration)}</span>}
      </div>
      {e.kind === "node.start" && detail && (
        <StageArtifacts
          rows={rows}
          team={team}
          run={runId}
          node={e.node}
          start={row.seq}
          detail={detail}
          again={rows.some((r) => r.node === e.node && r.seq > row.seq && r.events[0].kind === "node.start")}
        />
      )}
      {score &&
        ((e.kind === "tool.call" && e.tool === "search_law") ||
          e.kind === "validator" ||
          (e.kind === "node.start" && ["verify_output", "report"].includes(e.node))) && (
          <button className="ri-action" onClick={() => openRecord(score.id)}>
            {score.title}
          </button>
        )}
      {e.kind === "llm" && (
        <>
          <dl className="ri-numbers">
            <div>
              <dt>입력 토큰</dt>
              <dd>{e.tokensIn.toLocaleString()}</dd>
            </div>
            <div>
              <dt>캐시 입력</dt>
              <dd>{e.cachedIn?.toLocaleString() ?? "미기록"}</dd>
            </div>
            <div>
              <dt>출력 토큰</dt>
              <dd>{e.tokensOut.toLocaleString()}</dd>
            </div>
            <div>
              <dt>비용</dt>
              <dd>{money(e.costUsd)}</dd>
            </div>
          </dl>
          {wireRecord && (
            wire.data ? <DispatchPanel data={wire.data} /> : <p>{wire.isError ? "호출 기록 조회 실패" : "호출 기록 로딩…"}</p>
          )}
          {(!wireRecord || !wire.isPending) && <ModelIO
            team={team}
            dispatch={wire.data}
            run={runId}
            model={e}
            first={first}
            captured={phaseSources.find((r) => r.title === "분석가 첫 요청")}
            related={related}
            query={query}
            open={openRecord}
            linkedTools={linkedTools}
            stepTools={stepTools}
            select={select}
          />}
        </>
      )}
      {requestingMessages.length > 0 && (
        <div className="ri-links">
          {requestingMessages.map((r) => (
            <button key={r.id} onClick={() => openRecord(r.id)}>
              도구를 요청한 모델 응답
            </button>
          ))}
        </div>
      )}
      {(e.kind === "tool.call" || e.kind === "tool.result") && (
        <ToolView
          run={runId}
          row={row}
          branch={branch}
          rows={rows}
          selectedSeq={selectedSeq}
          related={[
            ...related,
            ...records.filter((r) => uniqueCall && r.kind === "dispatch" && r.inputToolIds?.includes(callId!)),
          ]}
          cited={citedRefs}
          query={query}
          select={select}
          openRecord={openRecord}
          onEvidence={onEvidence}
        />
      )}
      {citations.length > 0 && (
        <Disclosure label={"반환 결과에서 인용된 근거 · " + citations.length}>
          <div className="ri-links">
            {citations.map((id) => (
              <button key={id} onClick={() => onEvidence(id)}>
                {id}
              </button>
            ))}
          </div>
        </Disclosure>
      )}
      {e.kind === "validator" && <ValidationView event={e} />}
      {phaseSources.length > 0 && (
        <Disclosure label="같은 단계의 저장 자료">
          <div className="ri-links">
            {phaseSources.map((s) => (
              <button key={s.id} onClick={() => openRecord(s.id)}>
                {s.group} · {s.title}
              </button>
            ))}
          </div>
        </Disclosure>
      )}
      {following.length > 0 && (
        <>
          <h3>이후 제출·검증 기록</h3>
          <div className="ri-links">
            {following.map((r) => (
              <button key={r.seq} onClick={() => select(r)}>
                #{r.seq} {r.title}
              </button>
            ))}
          </div>
        </>
      )}
      {!selectedResult && budgetHistory.length > 0 && (
        <section>
          <h3>호출 중 기록된 한도</h3>
          <Limits events={budgetHistory.flatMap((r) => r.events.filter((e) => e.kind === "budget"))} />
        </section>
      )}
      {e.kind === "message" &&
        (matchingReturns.length === 1 && owningTool ? (
          <DuplicateMessage row={owningTool} openResult={() => selectEvent(matchingReturns[0].seq)} text={e.text} query={query} />
        ) : (
          <MessageView role={e.role} title={row.title} value={e.text} query={query} />
        ))}
      {e.kind === "interrupt" && (
        <>
          <Reader title="대기 사유" value={e.summary} query={query} />
          {!!detail?.questions?.length && <Link to="?view=flow&item=s%3Aquestions">이 실행의 전체 질문·답변</Link>}
          {wait?.kind === "resume" && <Reader title={wait.auto ? "자동 응답" : "직접 응답"} value={wait.summary} query={query} />}
        </>
      )}
      {e.kind === "state" && (
        <>
          <StateDiff prior={prior?.kind === "state" ? prior : undefined} current={e} query={query} />
          {e.source && <Link to={"/lab/runs/" + encodeURIComponent(e.source)}>출처 실행 · {e.source}</Link>}
        </>
      )}
      {e.kind === "activity" && <p>{e.text}</p>}
      {e.kind === "budget" && <Limits events={row.events.filter((e) => e.kind === "budget")} selectedSeq={selectedSeq} />}
      {!selectedResult && e.kind !== "llm" && childWork.length > 0 && (
        <section>
          <h3>{row.node.endsWith("/model") ? "이 추론에서 기록된 작업" : "하위 작업"}</h3>
          <div className="ri-operations">
            {childWork.map((b) => (
              <button key={b.id} onClick={() => select(b.row!)}>
                <TypeMark type={spanType(b.row!)} />
                <span className="ri-operation-copy">
                  <strong>{b.title}</strong>
                  {b.summary && <small>{b.summary}</small>}
                </span>
                <ChevronRight className="ri-operation-end" size={14} aria-hidden="true" />
              </button>
            ))}
          </div>
        </section>
      )}
      {related.length > 0 && (
        <>
          <h3>연결된 원문</h3>
          <div className="ri-links">
            {related.map((r) => (
              <button key={r.id} onClick={() => openRecord(r.id)}>
                {r.title}
              </button>
            ))}
          </div>
        </>
      )}
      {detail &&
        e.kind === "tool.call" &&
        e.tool === "ask_user" &&
        detail.questions
          .filter((q) => q.group?.startsWith("ask." + e.call + ".") || q.group === "ask." + e.call)
          .map((q) => <QuestionDetail key={q.id} q={q} query={query} />)}
      {e.kind === "node.start" && row.events.find((x) => x.kind === "node.end")?.writes?.length ? (
        <section className="ri-write-set">
          <h3>기록한 상태 필드</h3>
          {row.events
            .find((x) => x.kind === "node.end")!
            .writes.map((w, i) => (
              <code key={i}>{w}</code>
            ))}
        </section>
      ) : null}
      {e.kind === "checkpoint" && (
        <div className="ri-change">
          <header>
            <h3>체크포인트</h3>
            <code>{e.step}</code>
          </header>
          <p>{e.id}</p>
          <p>다음 단계 · {e.next.join(" · ") || "없음"}</p>
        </div>
      )}
      {e.kind === "renamed" && (
        <section className="ri-change">
          <header>
            <h3>선택지 변경</h3>
            <code>{e.factKey}</code>
          </header>
          {Object.entries(e.values).map(([from, to]) => (
            <div key={from}>
              <CornerDownRight size={14} />
              <span>{from}</span>
              <span>{to}</span>
            </div>
          ))}
        </section>
      )}
      {e.kind === "run.start" && (
        <Reader
          title="실행 설정"
          value={{ profile: e.profile, configHash: e.configHash, models: e.models, components: e.components }}
          tree
          query={query}
        />
      )}
      {(e.kind === "run.status" || e.kind === "run.end") && <p className="ri-transition">{e.status}</p>}
      {e.kind === "edge" && <div className="ri-transition">{e.edge.split("->").join(" → ")}</div>}
      {e.kind === "llm" && (
        <Disclosure label="관련 기록 탐색">
          <NeighbourMessages rows={rows} model={e} select={select} />
        </Disclosure>
      )}
      {e.kind === "budget" ? (
        <Disclosure label="이벤트 원문">
          <Reader title="저장 JSON" value={row.events} query={query} tree={!query} />
        </Disclosure>
      ) : (
        <Reader
          compact
          title="이벤트 원문"
          value={selectedResult ?? (row.events.length === 1 ? e : row.events)}
          query={query}
          tree={!query}
        />
      )}
    </>
  );
}

function NeighbourMessages({
  rows,
  model,
  select,
}: {
  rows: Entry[];
  model: Extract<Entry["events"][number], { kind: "llm" }>;
  select: (r: Entry) => void;
}) {
  const nearest = rows
    .filter((r) => r.events[0].kind === "message" && r.node === model.agent)
    .sort((a, b) => Math.abs(a.seq - model.seq) - Math.abs(b.seq - model.seq))
    .slice(0, 6)
    .sort((a, b) => a.seq - b.seq);
  return (
    <section>
      <p className="ri-caption">실행 순서상 가까운 대화</p>
      <div className="ri-operations">
        {nearest.map((r) => (
          <button key={r.seq} onClick={() => select(r)}>
            <TypeMark type={spanType(r)} />
            <strong className="ri-operation-copy">{r.title}</strong>
            <span className="ri-operation-end">#{r.seq}</span>
          </button>
        ))}
      </div>
      {!nearest.length && <p>대화 기록 없음</p>}
    </section>
  );
}

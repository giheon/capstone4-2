import { Coverage, DispatchPanel, Evaluation, type Dispatch, type Score } from "./Lineage";
import { ArrowDownWideNarrow, ScanLine } from "lucide-react";
import { TypeMark, MessageView } from "./SpanViews";
import { Link } from "react-router";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { CaseDetail } from "../../api/contract";
import { sourceUrl, valueAtPath, type RecordHit, type Entry, type RecordRef } from "./data";
import { inspectCapture, rankEvidenceId, rankHeaders, resultHeaders, sourceQuery, type SearchResult } from "./evidence";
import { Disclosure, Reader } from "./Reader";

type Rank = string | [string, number];
interface Ranking {
  query?: string;
  dense?: Rank[];
  bm25?: Rank[];
  fused?: Rank[];
  reranked?: Rank[];
  result?: string[];
}
interface Retrieval {
  queries: string[];
  call?: string;
  steps: Ranking[];
  result: string[];
}
const columns = [
  ["dense", "벡터"],
  ["bm25", "BM25"],
  ["fused", "결합 순위 · 점수"],
  ["reranked", "리랭킹 순위 · 점수"],
] as const;
export function CitationIndex({ detail, onEvidence }: { detail?: CaseDetail; onEvidence: (id: string) => void }) {
  const uses = new Map<string, { label: string; uses: Set<string> }>();
  for (const x of [...(detail?.analyses ?? []), ...(detail?.requirements ?? [])])
    for (const c of x.citations ?? []) {
      const ref = uses.get(c.id) ?? { label: c.label, uses: new Set<string>() };
      ref.uses.add(x.id);
      uses.set(c.id, ref);
    }
  return (
    <section className="ri-evidence">
      <h3>
        최종 인용 <small>{uses.size}</small>
      </h3>
      {[...uses].map(([id, c]) => (
        <button key={id} onClick={() => onEvidence(id)}>
          <strong>{c.label}</strong>
          <code>{id}</code>
          <span>{[...c.uses].join(" · ")}</span>
        </button>
      ))}
      {!uses.size && <p>저장된 최종 인용이 없습니다.</p>}
    </section>
  );
}
function Ranks({ data, rows, detail, onEvidence }: { data: Retrieval; rows: Entry[]; detail?: CaseDetail; onEvidence: (id: string) => void }) {
  const headers = rankHeaders(rows, data.call);
  const [index, setIndex] = useState(0);
  const steps = data.steps ?? [],
    step = steps[index] ?? {};
  const ranked = new Map<string, Record<string, { position: number; score: string }>>();
  for (const [key] of columns)
    (step[key] ?? []).forEach((raw, i) => {
      const id = typeof raw === "string" ? raw : raw[0],
        score = typeof raw === "string" ? "" : Number(raw[1]).toPrecision(3);
      const row = ranked.get(id) ?? {};
      row[key] = { position: i + 1, score };
      ranked.set(id, row);
    });
  const result = new Set(data.result ?? []);
  const stepResults = new Set(step.result ?? []);
  for (const id of stepResults) if (!ranked.has(id)) ranked.set(id, {});
  for (const id of result) if (!ranked.has(id)) ranked.set(id, {});
  const order = [...result, ...[...ranked.keys()].filter((id) => !result.has(id))];
  return (
    <>
      <div className="ri-rank-head">
        <ArrowDownWideNarrow size={20} />
        <h3>질의별 후보 순위</h3>
        <span>표시 문서 {order.length}개</span>
      </div>
      {steps.length > 0 && (
        <select aria-label="검색 단계" value={index} onChange={(e) => setIndex(Number(e.target.value))}>
          {steps.map((s, i) => (
            <option key={i} value={i}>
              {i + 1} · {s.query ?? "검색"}
            </option>
          ))}
        </select>
      )}
      <div className="ri-table-scroll" tabIndex={0} aria-label="검색 순위 표">
        <table>
          <thead>
            <tr>
              <th>근거 ID</th>
              {columns.map(([k, l]) => (
                <th key={k}>{l}</th>
              ))}
              <th>질의 결과</th>
              <th>호출 반환</th>
              <th>인용 판단</th>
            </tr>
          </thead>
          <tbody>
            {order.map((chunk) => {
              const id = result.has(chunk) ? rankEvidenceId(chunk, headers) : undefined,
                ranks = ranked.get(chunk) ?? {};
              return (
                <tr key={chunk} data-returned={result.has(chunk) || undefined}>
                  <td>
                    {id ? <button onClick={() => onEvidence(id)}>{id}</button> : <code title="검색 청크 ID">{chunk}</code>}
                  </td>
                  {columns.map(([k]) => {
                    const cell = ranks[k];
                    const shift = k === "reranked" && cell && ranks.fused ? ranks.fused.position - cell.position : 0;
                    return (
                      <td key={k} className="ri-rank-cell">
                        {cell ? (
                          <>
                            <b>{cell.position}</b>
                            {cell.score && <small title="검색 점수"> · {cell.score}</small>}
                            {shift !== 0 && (
                              <em aria-label={"결합 순위 대비 " + Math.abs(shift) + "위 " + (shift > 0 ? "상승" : "하락")}>
                                {shift > 0 ? "↑" : "↓"}
                                {Math.abs(shift)}
                              </em>
                            )}
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                    );
                  })}
                  <td>{stepResults.has(chunk) ? "선정" : "—"}</td>
                  <td>{result.has(chunk) ? "반환" : "—"}</td>
                  <td>
                    {detail?.analyses
                      ?.filter((a) => a.citations.some((c) => c.id === id))
                      .map((a) => a.id)
                      .join(", ") || "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
function ObservationFields({ value, query }: { value: Record<string, unknown>; query: string }) {
  const fields: Record<string, string> = {
    depiction: "등장 형태",
    age_band: "연령대",
    position_ko: "위치",
    appearance: "외형적 특징",
    actions: "행동",
    description_ko: "인물 설명",
    summary_ko: "요약",
    label_ko: "장면명",
    place_type: "장소 유형",
  };
  return (
    <section className="ri-observations">
      <h3>관찰 필드</h3>
      <dl>
        {Object.entries(value).map(([key, v]) => (
          <div key={key}>
            <dt>{fields[key] ?? key}</dt>
            <dd>{typeof v === "string" ? v : <Reader title={key} value={v} tree query={query} />}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
export function SourcePanel({
  run,
  match,
  record,
  rows,
  all,
  detail,
  query,
  select,
  onEvidence,
}: {
  run: string;
  match: RecordHit | null;
  record: RecordRef;
  rows: Entry[];
  all: RecordRef[];
  detail?: CaseDetail;
  query: string;
  select: (s: string) => void;
  onEvidence: (id: string) => void;
}) {
  const url = sourceUrl(run, record.id);
  const data = useQuery({
    ...sourceQuery(run, record.id),
    enabled: record.kind !== "image",
    retry: false,
  });
  const group = all.filter((r) => (record.requestGroup ? r.requestGroup === record.requestGroup : r.group === record.group));
  const obj = data.data && typeof data.data === "object" ? (data.data as Record<string, unknown>) : undefined;
  const roles = {
    ai: "assistant",
    assistant: "assistant",
    human: "user",
    user: "user",
    tool: "tool",
    system: "system",
  } as const;
  const key = obj?.type;
  const role = typeof key === "string" && Object.hasOwn(roles, key) ? roles[key as keyof typeof roles] : undefined;
  const localRecord = !record.ownership || record.ownership === "local";
  const images = group.filter((r) => r.kind === "image");
  return (
    <>
      <TypeMark
        type={
          record.kind === "retrieval"
            ? "retrieval"
            : record.kind === "image"
              ? "image"
              : record.kind === "vlm"
                ? "vlm"
                : record.kind === "message"
                  ? role === "tool"
                    ? "toolMessage"
                    : (role ?? "event")
                  : record.kind === "analyst" || record.kind === "dispatch"
                    ? "llm"
                    : record.kind === "evaluation"
                      ? "validation"
                      : "event"
        }
      />
      <div className="ri-path">{record.group} / 저장 자료</div>
      <h2>{record.title}</h2>
      {record.requestGroup?.startsWith("analyst/inspect/") && (
        <p className="ri-note">같은 폴더에 보관된 재확인 요청·응답·이미지입니다. 개별 모델 호출 ID는 미기록입니다.</p>
      )}
      {record.ownership === "unknown" && record.requestGroup?.startsWith("perception/vlm_v2/") && (
        <p className="ri-note">이 관찰을 생성한 실행의 출처가 확인되지 않았습니다.</p>
      )}
      {record.sourceCase && record.sourceCase !== run && (
        <p className="ri-note">
          재사용한 자료 · <Link to={"/lab/runs/" + encodeURIComponent(record.sourceCase)}>출처 실행 {record.sourceCase}</Link>
        </p>
      )}
      {record.kind === "image" ? (
        <img className="ri-full-image" src={"/api" + url} alt={record.group + " " + record.title} />
      ) : data.isError ? (
        <p role="alert">
          자료 조회 실패 <button onClick={() => data.refetch()}>재시도</button>
        </p>
      ) : data.isPending ? (
        <p>자료 불러오는 중…</p>
      ) : (
        <>
          {record.kind === "dispatch" && <DispatchPanel data={data.data as Dispatch} />}
          {record.kind === "evaluation" && <Evaluation score={data.data as Score} rows={localRecord ? rows : []} title={record.title} />}
          {record.kind === "vlm" && record.requestGroup && group.some(r => r.title === "채택 결과") && ["채택 결과", "입력 프롬프트"].includes(record.title) && (
            <Disclosure label="분석가 첫 입력에서 보기">
              <Coverage run={run} group={record.requestGroup} />
            </Disclosure>
          )}
          {record.title === "분석가 첫 요청" && all.some((r) => r.kind === "vlm" && r.title === "채택 결과") && (
            <Disclosure label="관찰별 입력 위치">
              {all
                .filter((r) => r.kind === "vlm" && r.title === "채택 결과" && r.requestGroup)
                .map((r) => (
                  <Disclosure key={r.id} label={r.group}>
                    <button className="ri-action" onClick={() => select(r.id)}>
                      채택된 VLM 관찰
                    </button>
                    <Coverage run={run} group={r.requestGroup!} />
                  </Disclosure>
                ))}
            </Disclosure>
          )}
          {match && (
            <Reader
              title={"검색 일치 · " + match.field}
              value={valueAtPath(data.data, match.field) ?? match.snippet}
              query={query}
            />
          )}
          {record.kind === "retrieval" && obj && (
            <Ranks rows={localRecord ? rows : []} data={obj as unknown as Retrieval} detail={localRecord ? detail : undefined} onEvidence={onEvidence} />
          )}
          {record.kind === "analyst" && obj && typeof obj.human_text === "string" && (
            <>
              <MessageView role="system" title="시스템 지시" value={obj.system_content} query={query} />
              <MessageView role="user" title="분석가 첫 메시지" value={obj.human_text} query={query} />
              <Reader title="도구 정의" value={obj.tools} tree query={query} />
            </>
          )}
          {record.kind === "vlm" && (
            <div className="ri-siblings">
              {group
                .filter((r) => r.id !== record.id && ["입력 프롬프트", "채택 결과", "실패 결과", "중단 결과"].includes(r.title))
                .map((r) => (
                  <button key={r.id} className="ri-action" onClick={() => select(r.id)}>
                    {r.title} →
                  </button>
                ))}
            </div>
          )}
          {record.kind === "vlm" && obj && typeof obj.prompt === "string" && (
            <>
              {images.length > 0 && (
                <div className="ri-film-head">
                  <ScanLine size={16} />
                  <h3>입력 프레임</h3>
                  <small>{images.length}장</small>
                </div>
              )}
              <div className="ri-film">
                {images.map((r) => {
                  const meta = Array.isArray(obj.images)
                    ? obj.images.find((m) => m && "이미지 " + m.image_index === r.title)
                    : null;
                  const inspectFrame = Array.isArray(obj.frames) ? obj.frames[Number(r.title.split(" ")[1]) - 1]?.[0] : null;
                  return (
                    <button key={r.id} onClick={() => select(r.id)}>
                      <img loading="lazy" src={"/api" + sourceUrl(run, r.id)} alt={record.group + " " + r.title} />
                      <span>
                        <strong>
                          {meta?.segment_id ?? r.title.split(" · ")[0]}
                          {typeof meta?.frame_index === "number" && " · f" + meta.frame_index}
                          {typeof inspectFrame === "number" && " · f" + inspectFrame}
                        </strong>
                        <small>
                          {[meta?.role, typeof meta?.time_s === "number" ? meta.time_s.toFixed(2) + "초" : null, meta?.track_id]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                      </span>
                    </button>
                  );
                })}
              </div>
              <Reader title="입력 프롬프트" value={obj.prompt} query={query} />
            </>
          )}
          {record.kind === "message" && obj && (
            <>
              {role ? (
                <MessageView role={role} title="메시지 본문" value={obj.content} query={query} />
              ) : (
                <Reader title="메시지 본문" value={obj.content} query={query} />
              )}
              {Array.isArray(obj.toolCalls) && obj.toolCalls.length > 0 && (
                <Reader compact title="도구 호출 요청" value={obj.toolCalls} tree query={query} />
              )}
            </>
          )}
          {record.kind === "vlm" &&
            record.title === "채택 결과" &&
            obj?.result != null &&
            (typeof obj.result === "object" && !Array.isArray(obj.result) ? (
              <ObservationFields value={obj.result as Record<string, unknown>} query={query} />
            ) : (
              <Reader title="관찰 필드" value={obj.result} query={query} />
            ))}
          <Reader
            compact={
              record.kind === "evaluation" ||
              record.kind === "dispatch" ||
              record.kind === "retrieval" ||
              record.kind === "message" ||
              (record.kind === "vlm" && (typeof obj?.prompt === "string" || obj?.result != null)) ||
              typeof obj?.human_text === "string"
            }
            title={record.kind === "retrieval" ? "검색 기록 원문" : "저장 원문"}
            value={data.data}
            query={query}
            tree={false}
          />
        </>
      )}
      {record.kind === "vlm" && (
        <div className="ri-links">
          {group
            .filter((r) => r.kind !== "image" && r.id !== record.id)
            .map((r) => (
              <button key={r.id} onClick={() => select(r.id)}>
                {r.title}
              </button>
            ))}
        </div>
      )}
    </>
  );
}

export function EvidenceDetail({
  runId,
  id,
  rows,
  detail,
  records,
  select,
  openRecord,
}: {
  runId: string;
  id: string;
  rows: Entry[];
  detail?: CaseDetail;
  records: RecordRef[];
  select: (row: Entry) => void;
  openRecord: (s: string) => void;
}) {
  const client = useQueryClient();
  const matches = rows.flatMap(row => row.events.flatMap(e => {
    if (e.kind !== "tool.result" || !e.text?.includes("[" + id + "]")) return [];
    return [{ row, result: e, direct: resultHeaders(e).includes(id) }];
  }));
  const citations = [...(detail?.analyses ?? []), ...(detail?.requirements ?? [])].filter((a) =>
    a.citations?.some((c) => c.id === id),
  );
  const requests = records.filter(
    (r) => r.kind === "dispatch" || (r.kind === "analyst" && ["분석가 첫 요청", "재평가 요청", "사전 질문 입력"].includes(r.title)),
  );
  const verified = useQuery({
    queryKey: ["inspector-citation-inputs", runId, id, requests.map((r) => r.id)],
    queryFn: async ({ signal }) => {
      const found: RecordRef[] = [];
      let failed = 0, incomplete = 0;
      for (const r of requests) {
        signal.throwIfAborted();
        try {
          const payload = await client.fetchQuery(sourceQuery(runId, r.id));
          const check = inspectCapture(payload, r.kind, runId, id);
          if (check.matched) found.push(r);
          if (check.incomplete) incomplete++;
        } catch {
          failed++;
        }
      }
      return { found, failed, incomplete };
    },
    retry: false,
  });
  function resultLink(row: Entry, result: SearchResult, direct: boolean) {
    const callRows = rows.filter(r => r.events.some(e => "call" in e && e.call === result.call));
    return (
      <div className="ri-links" key={result.seq}>
        <button onClick={() => select({ ...row, seq: result.seq })}>
          #{result.seq} {result.tool} · {direct ? "직접 반환" : "본문 참조"}
        </button>
        {callRows.length === 1 && records.filter(r => r.kind === "retrieval" && r.call && r.call === result.call).map(r => (
          <button key={r.id} onClick={() => openRecord(r.id)}>검색 순위</button>
        ))}
      </div>
    );
  }
  const source = citations.flatMap((a) => a.citations ?? []).find((c) => c.id === id);
  return (
    <>
      <div className="ri-path">근거 추적 / 인용</div>
      <h2>{source?.label ?? id}</h2>
      <code>{id}</code>
      <h3>도구 반환 · 검색 경로</h3>
      {matches.filter(m => m.direct).map(m => resultLink(m.row, m.result, true))}
      {!matches.some(m => m.direct) && <p>저장된 반환 헤더에서 이 근거 ID가 확인되지 않았습니다.</p>}
      {matches.some(m => !m.direct) && (
        <>
          <h3>본문에서 참조한 경로</h3>
          {matches.filter(m => !m.direct).map(m => resultLink(m.row, m.result, false))}
        </>
      )}
      <h3>실제 모델 입력에서 확인된 근거</h3>
      {verified.isError ? (
        <p>
          모델 입력 조회 실패 <button onClick={() => verified.refetch()}>재시도</button>
        </p>
      ) : verified.isFetching ? (
        <p>입력 기록 대조 중…</p>
      ) : verified.data?.found.length ? (
        <div className="ri-links">
          {verified.data.found.map((r) => (
            <button key={r.id} onClick={() => openRecord(r.id)}>
              {r.title}
            </button>
          ))}
        </div>
      ) : (
        <p>열람 가능한 요청 캡처에서 이 근거 ID가 확인되지 않았습니다.</p>
      )}
      {verified.data && (
        <p className="ri-caption">
          대조 범위 · 분석가 입력 사본 {requests.filter(r => r.kind === "analyst").length}건 · SDK 요청 {requests.filter(r => r.kind === "dispatch").length}건
          {verified.data.incomplete > 0 && ` · 본문 일부 또는 전체 미보관 ${verified.data.incomplete}건`}
          {verified.data.failed > 0 && <> · 조회 실패 {verified.data.failed}건 <button onClick={() => verified.refetch()}>재시도</button></>}
        </p>
      )}
      <h3>인용한 판단 · 요건</h3>
      {citations.map((a) => (
        <Reader key={a.id} title={a.id} value={a} tree />
      ))}
      {!citations.length && <p>일치하는 인용 기록이 없습니다.</p>}
    </>
  );
}
export function SourcesList({ records, select }: { records: RecordRef[]; select: (id: string) => void }) {
  const titles = new Map<string, RecordRef[]>();
  for (const r of records) {
    if (r.kind === "image") continue;
    const group = titles.get(r.group) ?? [];
    group.push(r);
    titles.set(r.group, group);
  }
  return (
    <>
      {[...titles].map(([k, v]) => (
        <Disclosure key={k} label={k + " · " + v.length}>
          <div className="ri-links">
            {v.map((r) => (
              <button key={r.id} onClick={() => select(r.id)}>
                {r.title}
                {r.ownership === "inherited" && r.kind !== "evaluation" ? " · 재사용" : ""}
                {r.call ? " · " + r.call.slice(-8) : ""}
              </button>
            ))}
          </div>
        </Disclosure>
      ))}
    </>
  );
}

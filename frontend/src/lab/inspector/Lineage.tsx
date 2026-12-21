import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { request } from "../../api/client";
import type { CaseDetail } from "../../api/contract";
import { StageGroupHeading, stageInput, stageOutput } from "../stageResults";
import { Disclosure, Reader } from "./Reader";
import { MessageView, TypeMark } from "./SpanViews";
import { type Entry, type RecordRef, sourceUrl } from "./data";

const root = (run: string) => "/lab/runs/" + encodeURIComponent(run);
const modes: Record<string, string> = {
  ingest_probe: "scene",
  make_proxy: "scene",
  detect_track: "detection",
  group_identities: "group",
  ocr: "ocr",
  check_candidates: "candidates",
  assemble: "assembled",
  render_original: "render",
};
type Box = { id: string; box: number[]; shape?: string; source: string; owners?: string[]; score?: number };
type Frame = {
  frame: number;
  pts: number | null;
  total: number;
  previous: number | null;
  next: number | null;
  source: string | null;
  video: { width: number; height: number };
  boxes: Box[];
  tracks: { id: string; kind: string; owners: string[] }[];
  proxy?: { width: number; height: number; scale: number; frame_count: number; pts_identical: boolean };
  persons?: { id: string; face_tracks: string[]; body_tracks: string[] }[];
  readings?: unknown[];
  candidates?: { kind: string; plateTracks?: string[]; sources?: string[]; status: string; reason: string }[];
  segments?: { id: string; start_frame: number; end_frame: number; keyframes: number[] }[];
};
function FramePanel({ run, mode, detail }: { run: string; mode: string; detail: CaseDetail }) {
  const [query] = useSearchParams();
  const initial = query.get("frame");
  const [frame, setFrame] = useState<number | null>(initial && /^\d+$/.test(initial) ? Number(initial) : null);
  const [draft, setDraft] = useState<string | null>(null);
  const [filter, setFilter] = useState(mode === "render" ? (query.get("decision") ?? "") : "");
  const params = new URLSearchParams({ mode, [mode === "render" ? "decision" : "track"]: filter });
  if (frame !== null) params.set("frame", String(frame));
  const url = root(run) + "/frame-data?" + params;
  const res = useQuery({ queryKey: ["inspection", url], queryFn: () => request<Frame>(url), placeholderData: keepPreviousData, retry: false });
  const data = res.data;
  if (!data) return <p className="ri-caption">{res.isError ? "프레임 기록 조회 실패" : "프레임 조회 중…"}</p>;
  const render = mode === "render";
  const choose = (v: string) => {
    setDraft(null);
    setFilter(v);
    setFrame(null);
  };
  const jump = (n: number) => {
    setDraft(null);
    setFrame(Math.max(0, Math.min(data.total - 1, n)));
  };
  const commit = () => {
    if (draft !== null && draft.trim() && Number.isSafeInteger(Number(draft))) jump(Number(draft));
    else setDraft(null);
  };
  return (
    <section className="ri-artifact">
      <header>
        <h3>{render ? "렌더 영역" : "프레임별 관찰"}</h3>
        <small>{data.source ?? "자료 미보관"}</small>
      </header>
      {data.proxy && (
        <p className="ri-caption">
          프록시 {data.proxy.width} × {data.proxy.height} · {data.proxy.frame_count}프레임 · PTS{" "}
          {data.proxy.pts_identical ? "원본과 일치" : "차이 있음"}
        </p>
      )}
      <div className="ri-controls">
        {mode !== "scene" && (
          <label>
            {render ? "처리 결정" : "트랙"}{" "}
            <select value={filter} onChange={(e) => choose(e.target.value)}>
              <option value="">전체</option>
              {render
                ? detail.plan?.decisions.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.id} · {d.targetLabel}
                    </option>
                  ))
                : data.tracks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.id} · {t.kind} {t.owners.join(" · ")}
                    </option>
                  ))}
            </select>
          </label>
        )}
        <button disabled={res.isPlaceholderData || data.previous === null} onClick={() => jump(data.previous!)}>
          이전 좌표
        </button>
        <label>
          프레임{" "}
          <input
            type="number"
            aria-label="원본 프레임"
            min={0}
            max={Math.max(0, data.total - 1)}
            value={draft ?? frame ?? data.frame}
            title="Enter 또는 입력칸을 벗어나면 조회합니다"
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Enter") commit();
              if (e.key === "Escape") setDraft(null);
            }}
          />
        </label>
        <button disabled={res.isPlaceholderData || data.next === null} onClick={() => jump(data.next!)}>
          다음 좌표
        </button>
      </div>
      {detail.media?.ready && data.video.width > 0 && (
        <div className="ri-frame-overlay" style={{ aspectRatio: data.video.width + "/" + data.video.height }}>
          <img alt={`프레임 ${data.frame} · 프록시`} src={detail.media.frame + "?index=" + data.frame + "&w=800"} />
          <svg viewBox={`0 0 ${data.video.width} ${data.video.height}`} aria-hidden="true">
            {data.boxes.map((b, i) => {
              const [x, y, w, h] = b.box;
              return b.shape === "ellipse" ? (
                <ellipse key={i} cx={x + w / 2} cy={y + h / 2} rx={w / 2} ry={h / 2} />
              ) : (
                <rect key={i} x={x} y={y} width={w} height={h} />
              );
            })}
          </svg>
        </div>
      )}
      <p className="ri-caption">
        프레임 {data.frame} · 원본 {data.video.width} × {data.video.height} · PTS {data.pts ?? "미기록"} ·{" "}
        {data.source ? `저장 영역 ${data.boxes.length}개` : "영역 미기록"}
      </p>
      {!!data.boxes.length && (
        <table className="ri-limits">
          <thead>
            <tr>
              <th>대상</th>
              <th>출처</th>
              <th>좌표 (x, y, w, h)</th>
            </tr>
          </thead>
          <tbody>
            {data.boxes.map((b, i) => (
              <tr key={i}>
                <th>{[b.id, ...(b.owners ?? [])].join(" · ")}</th>
                <td>{b.source}</td>
                <td>{b.box.map((n) => Number(n.toFixed(1))).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data.persons && (
        <Disclosure label={`인물 그룹 ${data.persons.length}개`}>
          {data.persons.map((p) => (
            <p key={p.id}>
              <strong>{p.id}</strong> · 얼굴 {p.face_tracks.join(", ") || "없음"} · 몸 {p.body_tracks.join(", ") || "없음"}
            </p>
          ))}
        </Disclosure>
      )}
      {data.segments?.map((s) => (
        <p key={s.id}>
          {s.id} · {s.start_frame}–{s.end_frame} 프레임{" "}
          {s.keyframes.map((f) => (
            <button className="ri-action" key={f} onClick={() => jump(f)}>
              f{f}
            </button>
          ))}
        </p>
      ))}
      {data.readings?.length ? <Reader title="이 프레임의 OCR 판독" value={data.readings} tree /> : null}
      {data.candidates?.map((c, i) => (
        <p key={i}>
          <strong>{c.sources?.join(" · ")}</strong>　{c.status} · {c.reason}
        </p>
      ))}
      {render && detail.media?.output && (
        <Disclosure label="최종 출력 영상">
          <video controls preload="none" src={detail.media.output} />
        </Disclosure>
      )}
    </section>
  );
}

const stageNodes = new Set([
  "plan",
  "review_guide",
  "await_review",
  "auditor",
  "await_audit_confirm",
  "render_original",
  "verify_output",
  "report",
]);
export function StageArtifacts({
  rows,
  run,
  node,
  detail,
  again,
  start,
  team,
}: {
  run: string;
  node: string;
  detail: CaseDetail;
  again: boolean;
  start: number;
  rows: Entry[];
  team: boolean;
}) {
  const mode = modes[node.split("/").at(-1)!];
  if (!mode && !stageNodes.has(node)) return null;
  if (again)
    return <p className="ri-note">이후 같은 단계가 다시 실행됐습니다. 최종 산출물은 마지막 실행에서 확인할 수 있습니다.</p>;
  const reviewEvents = node === "await_review" ? rows.flatMap((r) => r.events).filter((event) => event.seq >= start) : [];
  const interrupt = reviewEvents.find((event) => event.kind === "interrupt" && event.node === node);
  const submitted = reviewEvents.some((event) =>
    (event.kind === "node.end" && event.node === node && event.result === "ok") ||
    (event.kind === "resume" && interrupt?.kind === "interrupt" && event.id === interrupt.id)
  );
  const review = submitted ? "submitted" : interrupt ? "waiting" : "unknown";
  const pendingReview = node === "await_review" && review !== "submitted";
  const plan = detail.plan;
  const before = plan?.recommended;
  const render = rows.filter((r) => r.node === "render_original" && r.events[0].kind === "node.start").at(-1);
  const targets = detail.report?.targets;
  return (
    <StageGroupHeading.Provider value="h4">
      <div className="ri-stage-artifacts">
        {mode && team && <FramePanel key={node} run={run} mode={mode} detail={detail} />}
        {stageNodes.has(node) && (
          <section className="ri-artifact">
            <header>
              <h3>{pendingReview ? "현재 검토 권고" : "실행 최종 저장본"}</h3>
            </header>
            {(node === "plan" || pendingReview) && stageInput(node, detail)}
            {["await_review", "await_audit_confirm", "plan"].includes(node) && !pendingReview && before && (
              <Disclosure label={`최초 권고 v${before.planVersion} → 최종 계획 v${plan.version}`}>
                <table className="ri-limits">
                  <thead>
                    <tr>
                      <th>결정</th>
                      <th>최초 권고</th>
                      <th>최종 결정</th>
                      <th>출처</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.decisions.map((d) => {
                      const old = before.decisions.find((o) => o.id === d.id);
                      return (
                        <tr key={d.id}>
                          <th>
                            {d.id} · {d.targetLabel}
                          </th>
                          <td>
                            {old?.method ?? "미기록"} · {old?.scope}
                          </td>
                          <td>
                            {d.method} · {d.scope}
                          </td>
                          <td>{d.source}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </Disclosure>
            )}
            {node === "auditor" && !detail.findings.length ? <p>저장된 감사 지적 0건</p> : stageOutput(node, detail, review)}
            {["await_review", "plan"].includes(node) && plan && !before && <p className="ri-caption">최초 권고 사본 미보관</p>}
            {node === "report" && !!targets?.length && (
              <Disclosure label="보고서 대상별 판단 근거">
                {targets.map((t) => (
                  <section className="ri-lineage-list" key={t.id}>
                    <h4>{t.labels.join(" · ") || t.id}</h4>
                    {t.rows.map((r) => (
                      <div key={r.decision}>
                        <strong>{r.decision}</strong> · {r.recommended ?? "최초 권고 미기록"} → {r.final}
                        {team && render && plan?.decisions.some((d) => d.id === r.decision) && (
                          <Link
                            className="ri-action"
                            to={`?view=flow&item=e:${render.seq}&decision=${encodeURIComponent(r.decision)}`}
                          >
                            렌더 영역
                          </Link>
                        )}
                      </div>
                    ))}
                    {!!t.analyses.length && <p>판단 {t.analyses.join(" · ")}</p>}
                    {!!t.facts.length && (
                      <ul>
                        {t.facts.map((f) => (
                          <li key={f.id}>
                            {f.id} · {f.text}
                          </li>
                        ))}
                      </ul>
                    )}
                    {!!t.evidence.length && <p>보고서 근거 {t.evidence.join(" · ")}</p>}
                  </section>
                ))}
              </Disclosure>
            )}
            {node === "review_guide" && plan?.guide && <Reader compact title="저장된 검토 안내" value={plan.guide} tree />}
          </section>
        )}
      </div>
    </StageGroupHeading.Provider>
  );
}

type CoverageRow = { path: string; line?: number; text?: string; matched: boolean };
export function Coverage({ run, group }: { run: string; group: string }) {
  const url = root(run) + "/observation-coverage?group=" + encodeURIComponent(group);
  const q = useQuery({ queryKey: ["coverage", url], queryFn: () => request<CoverageRow[]>(url), retry: false });
  if (q.isError) return <p>분석가 입력 대조 자료 조회 실패</p>;
  if (q.isPending) return <p className="ri-caption">입력 위치 조회 중…</p>;
  if (!q.data?.length) return <p className="ri-caption">이 관찰과 연결된 첫 입력 위치가 없습니다.</p>;
  return (
    <div className="ri-lineage-list">
      {q.data.map((row) => (
        <details key={row.path}>
          <summary>
            <strong>{row.path.split("/").slice(-2).join("/")}</strong> · {row.line}행 ·{" "}
            {row.matched ? "원문 일치" : "대조 불일치"}
          </summary>
          <code>{row.path}</code>
          <pre>{row.text}</pre>
        </details>
      ))}
    </div>
  );
}

type Change = { field: string; operation: string; before: unknown; after: unknown; beforeIndex?: number; afterIndex?: number };
export type Dispatch = {
  baseline: string;
  referencedRecord?: string;
  status: string;
  error?: string;
  attempts: {
    request?: Record<string, unknown>;
    changes?: Change[];
    httpStatus?: number;
    omissions: string[];
    incomplete?: boolean;
  }[];
  output?: { content: unknown; tool_calls?: { id?: string; name?: string; args?: unknown }[]; response_metadata?: unknown }[] | null;
  outputOmissions?: string[];
};
function ToolRequests({ calls }: { calls: unknown[] }) {
  return (
    <>
      {calls.map((value, i) => {
        if (!value || typeof value !== "object") return <Reader key={i} title="도구 호출" value={value} />;
        const item = value as { id?: string; function?: { name?: string; arguments?: unknown }; name?: string; args?: unknown };
        const name = item.function?.name ?? item.name;
        if (!name) return <Reader key={i} title="도구 호출" value={value} tree />;
        return (
          <div key={i} className="ri-chat-tool">
            <TypeMark type="tool" />
            <strong>{name}</strong>
            {item.id && <code className="ri-caption">{item.id}</code>}
            <Disclosure label="호출 인자">
              <Reader title={name} value={item.function?.arguments ?? item.args} tree />
            </Disclosure>
          </div>
        );
      })}
    </>
  );
}
function RequestField({ field, value }: { field: string; value: unknown }) {
  if (field !== "messages" || !Array.isArray(value)) return <Reader title={field} value={value} tree />;
  return (
    <>
      {value.map((m, i) => {
        if (!m || typeof m !== "object" || !["system", "user", "assistant", "tool"].includes(m.role))
          return <Reader key={i} title={`메시지 ${i + 1}`} value={m} tree />;
        const labels: Record<string, string> = {
          system: "시스템 지시",
          user: "사용자 메시지",
          assistant: "이전 모델 응답",
          tool: "도구 반환",
        };
        return (
          <div key={i}>
            {m.content && <MessageView role={m.role} title={labels[m.role]} value={m.content} query="" />}
            {Array.isArray(m.tool_calls) && <ToolRequests calls={m.tool_calls} />}
            {m.tool_call_id && <code className="ri-caption">{m.tool_call_id}</code>}
          </div>
        );
      })}
    </>
  );
}

function DispatchOutput({ data }: { data: Dispatch }) {
  return (
    <>
      <h3>모델 출력</h3>
      {data.output === null && <p>응답 구성 요소 미보관</p>}
      {data.outputOmissions?.length ? <p>응답 보호 필드·미디어 제외 · {data.outputOmissions.join(", ")}</p> : null}
      {data.output?.map((message, i) => {
        const blocks = Array.isArray(message.content) ? message.content : [];
        // Anthropic also exposes its native tool_use blocks as normalized LangChain tool calls.
        const extra = message.tool_calls?.filter(call => !blocks.some(block =>
          block?.type === "tool_use" && call.id && block.id === call.id && block.name === call.name &&
          JSON.stringify(block.input) === JSON.stringify(call.args)
        ));
        const hasContent = Array.isArray(message.content) ? blocks.length > 0 : !!message.content;
        return (
          <div key={i}>
            {(hasContent || !extra?.length) && <MessageView role="assistant" title="응답" value={message.content} query="" />}
            {!!extra?.length && <ToolRequests calls={extra} />}
          </div>
        );
      })}
      {data.status !== "complete" && (
        <p>{data.status === "partial" ? "부분 응답" : data.status === "error" ? "호출 실패" : "미완료"}{data.error && " · " + data.error}</p>
      )}
    </>
  );
}

export function DispatchPanel({ data }: { data: Dispatch }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [query] = useSearchParams();
  const sourceQuery = new URLSearchParams(query);
  if (data.referencedRecord) sourceQuery.set("item", "r:" + data.referencedRecord);
  const at = selected ?? data.attempts.length - 1;
  const a = data.attempts[at];
  if (!a)
    return (
      <section className="ri-artifact">
        <p>보관된 HTTP 요청 없음</p>
        <DispatchOutput data={data} />
      </section>
    );
  return (
    <section className="ri-artifact">
      <header>
        <h3>
          {data.baseline === "previous" ? "이번 입력의 변경" : data.baseline === "first" ? "최초 입력" : "직전 요청 비교 불가"}
        </h3>
        {data.attempts.length > 1 && (
          <label>
            전송 시도{" "}
            <select value={at} onChange={(e) => setSelected(Number(e.target.value))}>
              {data.attempts.map((v, i) => (
                <option key={i} value={i}>
                  {i + 1} · {v.httpStatus ?? "응답 없음"}
                </option>
              ))}
            </select>
          </label>
        )}
      </header>
      {data.referencedRecord && (
        <p className="ri-caption"><Link to={{ search: sourceQuery.toString() }}>입력에서 참조한 호출 보기</Link></p>
      )}
      {a.incomplete && <p>입력 구성 요소 미보관</p>}
      {a.omissions.length > 0 && <p>보호 필드·미디어 제외 · {a.omissions.join(", ")}</p>}
      {a.changes ? (
        a.changes.length ? (
          a.changes.map((c, i) => (
            <div key={i}>
              <strong>
                {c.field} · {{ insert: "추가", replace: "변경", delete: "삭제" }[c.operation]}
              </strong>
              {c.operation !== "insert" && <Reader compact title="이전 값" value={c.before} />}
              {c.operation !== "delete" && <RequestField field={c.field} value={c.after} />}
            </div>
          ))
        ) : (
          <p>이전 요청과 동일</p>
        )
      ) : (
        a.request && (
          <>
            {a.request.system != null && <Reader compact title="시스템 지시" value={a.request.system} />}
            <RequestField
              field={a.request.messages ? "messages" : "input"}
              value={a.request.messages ?? a.request.input ?? a.request.instructions}
            />
          </>
        )
      )}
      {a.request && <Reader compact title="전체 요청 · 전송 JSON" value={a.request} tree />}
      {at === data.attempts.length - 1 && <DispatchOutput data={data} />}
    </section>
  );
}
export function useDispatchRecord(run: string, record?: RecordRef) {
  return useQuery({
    queryKey: ["inspector-source", run, record?.id],
    queryFn: () => request<Dispatch>(sourceUrl(run, record!.id)),
    enabled: !!record,
    retry: false,
  });
}

export type Score = {
  provenance?: { caseId: string; evaluator: string; planVersion?: number | null; decisionsSha256?: string; regionsSha256?: string };
  sources?: { rows: { needed: string[]; delivered?: boolean; cited?: boolean; stopped?: string }[] } | null;
  targets?: {
    mask: Record<string, { rows: { target: string; cause: string | null; lostAt: unknown[] }[] }>;
    keep: Record<string, { rows: { target: string; cause: string | null; lostAt: unknown[] }[] }>;
  };
  rulesVersion?: string;
};
export function Evaluation({ score, rows, title }: { score: Score; rows: Entry[]; title: string }) {
  const render = rows.filter((r) => r.node === "render_original" && r.events[0].kind === "node.start").at(-1);
  const sections = [
    ["facts", "사실 질문"],
    ["consistency", "응답·판단 일관성"],
    ["reflection", "사실 변경 반영"],
    ["authorityUse", "판례 활용"],
    ["quality", "출력 품질"],
    ["floors", "회귀 기준"],
  ] as const;
  const fields = score as Record<string, unknown>;
  return (
    <section className="ri-artifact">
      <header>
        <h3>{title === "자체 채점 결과" ? "저장된 자체 채점" : title}</h3>
        <small>{score.rulesVersion}</small>
      </header>
      {score.provenance && (
        <p className="ri-caption">
          평가기 {score.provenance.evaluator} · 대상 실행 {score.provenance.caseId}
          {score.provenance.planVersion != null && ` · 계획 v${score.provenance.planVersion}`}
        </p>
      )}
      {rows.some((r) => r.kind === "검색") && (
        <Link className="ri-action" to="?view=evidence">
          이 실행의 검색·인용 기록
        </Link>
      )}
      {score.sources ? (
        <table className="ri-limits">
          <thead>
            <tr>
              <th>필수 근거</th>
              <th>전달</th>
              <th>인용</th>
              <th>채점 판정</th>
            </tr>
          </thead>
          <tbody>
            {score.sources.rows.map((r, i) => (
              <tr key={i}>
                <th>{r.needed.join(" / ")}</th>
                <td>{yes(r.delivered)}</td>
                <td>{yes(r.cited)}</td>
                <td>{r.stopped ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>필수 근거 미평가</p>
      )}
      {score.targets &&
        Object.entries({
          ...Object.fromEntries(Object.entries(score.targets.mask ?? {}).map(([k, v]) => ["가림 · " + k, v])),
          ...Object.fromEntries(Object.entries(score.targets.keep ?? {}).map(([k, v]) => ["유지 · " + k, v])),
        }).map(([k, v]) => (
          <div key={k}>
            <h4>{k}</h4>
            {v.rows?.map((r) => (
              <div key={r.target}>
                {r.target} · {r.cause ?? "손실 사유 없음"}{" "}
                {r.lostAt?.length > 0 && (
                  <Disclosure label="누락 프레임">
                    {render &&
                      r.lostAt
                        .filter((x): x is number[] => Array.isArray(x) && Number.isInteger(x[0]))
                        .map((x, i) => (
                          <Link className="ri-action" key={i} to={`?view=flow&item=e:${render.seq}&frame=${x[0]}`}>
                            f{x[0]} 저장 영역
                          </Link>
                        ))}
                    <Reader title="프레임 · 정답 영역 · 판정" value={r.lostAt} />
                  </Disclosure>
                )}
              </div>
            ))}
          </div>
        ))}
      {sections.map(
        ([key, label]) =>
          fields[key] != null && (
            <Disclosure key={key} label={label}>
              <Reader title={label} value={fields[key]} tree />
            </Disclosure>
          ),
      )}
    </section>
  );
}
function yes(v: boolean | undefined) {
  return v === true ? "확인" : v === false ? "없음" : "미평가";
}

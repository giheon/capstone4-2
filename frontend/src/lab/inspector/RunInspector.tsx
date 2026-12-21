import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { Archive, ArrowLeft, ArrowRight, CircleX, Clock3, FileSearch, Layers3, ListFilter, Search, Workflow } from "lucide-react";
import type { GraphSpec } from "../../api/contract";
import { request } from "../../api/client";
import { useCase, useCaseLive } from "../../api/hooks";
import { useTargets } from "../../api/observability";
import { type LabRun } from "../../api/stage";
import { duration, money } from "../../lib/format";
import { ObservationLinks } from "../ObservationSettings";
import { sectionProgress, totals } from "../runFacts";
import { STATUS_WORD } from "../status";
import { type RunView } from "../useRunView";
import { useStored } from "../useStored";
import { budgetLabels, entries, findText, isCall, kinds, sourceUrl, type Entry, type RecordHit, type RecordRef } from "./data";
import { EntryDetail, QuestionDetail } from "./EntryDetail";
import { Disclosure, Highlight, Reader } from "./Reader";
import { CitationIndex, EvidenceDetail, SourcePanel, SourcesList } from "./Sources";
import { ancestors, buildFlow } from "./flow";
import { CallTimeline } from "./CallTimeline";
import { FlowNav } from "./FlowNav";
import { spanType, types } from "./semantics";
import "./inspector.css";
import "./semantic.css";

const views = [
  ["flow", "실행 흐름", Workflow],
  ["evidence", "근거 추적", FileSearch],
  ["time", "시간 분석", Clock3],
] as const;
const snapshotNames: Record<string, string> = {
  questions: "질문·답변",
  segments: "장면",
  analyses: "법률 분석",
  targets: "처리 대상",
  report: "보고서",
  identity: "대상 확인",
  intake: "사전 질문",
  plan: "처리 계획",
  requirements: "보호 요건",
  keeps: "유지 대상",
  findings: "감사 결과",
  renderSteps: "렌더 단계",
  perception: "영상 관찰",
  facts: "확인된 사실",
};
const noRecords: RecordRef[] = [];
const number = (n: number) => n.toLocaleString();
function SelectFilter({
  label,
  value,
  set,
  options,
}: {
  label: string;
  value: string;
  set: (v: string) => void;
  options: string[];
}) {
  return (
    <select aria-label={label} value={value} onChange={(e) => set(e.target.value)}>
      <option value="">{label}</option>
      {options.map((s) => (
        <option key={s}>{s}</option>
      ))}
    </select>
  );
}
function Timeline({ rows, now, select }: { rows: Entry[]; now: number; select: (r: Entry) => void }) {
  const [sort, setSort] = useState("시작 순");
  const timed = rows.filter((r) => ["단계", "모델", "도구", "검색", "질문·답변"].includes(r.kind));
  const startTime = (r: Entry) => (r.events[0].kind === "llm" && r.duration !== undefined ? Math.max(0, r.t - r.duration) : r.t);
  timed.sort(sort === "소요 시간 순" ? (a, b) => (b.duration ?? -1) - (a.duration ?? -1) : (a, b) => startTime(a) - startTime(b));
  return (
    <>
      <div className="ri-section-head">
        <h3>작업 타임라인</h3>
        <select aria-label="시간 정렬" value={sort} onChange={(e) => setSort(e.target.value)}>
          <option>시작 순</option>
          <option>소요 시간 순</option>
        </select>
      </div>
      <div className="ri-axis">
        <span>작업</span>
        <div>
          <span>0초</span>
          <span>{duration(now)}</span>
        </div>
        <span>소요 시간</span>
      </div>
      {timed.map((r) => {
        const start = startTime(r);
        return (
          <button
            key={r.seq}
            className="ri-time-row"
            data-family={types[spanType(r)].family}
            data-kind={r.kind}
            onClick={() => select(r)}
          >
            <span>
              #{r.seq} {r.title}
              <small>{r.kind === "질문·답변" ? r.status || "사용자 대기" : r.kind}</small>
            </span>
            <i>
              <b
                style={{
                  left: (100 * start) / Math.max(1, now) + "%",
                  width: (100 * (r.duration ?? 0)) / Math.max(1, now) + "%",
                }}
              />
            </i>
            <span>{r.duration === undefined ? "미기록" : duration(r.duration)}</span>
          </button>
        );
      })}
    </>
  );
}

export function RunInspector({
  runId,
  run,
  graph,
  view,
  bar,
}: {
  runId: string;
  run?: LabRun;
  graph: GraphSpec;
  view: RunView;
  bar: ReactNode;
}) {
  const [params, setParams] = useSearchParams();
  const mode = views.find((v) => v[0] === params.get("view"))?.[0] ?? "flow";
  const selected = params.get("item") ?? "";
  function route(item: string, nextMode: string = mode) {
    if (item && (item !== selected || nextMode !== mode)) {
      const origin = document.activeElement;
      if (origin instanceof HTMLElement && origin.closest(".ri-nav")) lastPick.current = origin;
      else if (!selected) lastPick.current = null;
      if (pane.current?.contains(origin) || matchMedia("(max-width: 760px)").matches) {
        focusAfterPick.current = "detail";
      }
    }
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        n.delete("frame");
        n.delete("decision");
        n.delete("node");
        n.delete("tab");
        if (item) n.set("item", item);
        else n.delete("item");
        n.set("view", nextMode);
        return n;
      },
      { preventScrollReset: true },
    );
  }
  const [query, setQuery] = useState(""),
    [term, setTerm] = useState(""),
    [kind, setKind] = useState(""),
    [status, setStatus] = useState(""),
    [actor, setActor] = useState(""),
    [phase, setPhase] = useState("");
  const [filterOpen, setFilterOpen] = useState(false),
    [limit, setLimit] = useState(80);
  const [width, setWidth] = useStored(
    "privframe.lab.inspector.width",
    36,
    (n): n is number => typeof n === "number" && n >= 24 && n <= 62,
  );
  const work = useRef<HTMLDivElement>(null),
    pane = useRef<HTMLElement>(null),
    search = useRef<HTMLInputElement>(null),
    lastPick = useRef<HTMLElement | null>(null);
  const focusAfterPick = useRef<"list" | "detail" | null>(null);
  useLayoutEffect(() => {
    const target = focusAfterPick.current;
    focusAfterPick.current = null;
    if (target === "list") {
      const origin = lastPick.current;
      if (origin?.getClientRects().length && !origin.matches(":disabled")) origin.focus();
      else search.current?.focus();
    } else if (target === "detail") {
      const focused = document.activeElement;
      if (!pane.current?.contains(focused) || focused?.matches(":disabled")) pane.current?.focus();
    }
  }, [mode, selected]);
  const [sourcePage, setSourcePage] = useState(0);
  const [searchHit, setSearchHit] = useState<RecordHit | null>(null);
  useEffect(() => {
    const h = setTimeout(() => {
      setTerm(query.trim());
      setSourcePage(0);
    }, 180);
    return () => clearTimeout(h);
  }, [query]);
  useEffect(() => setLimit(80), [term, kind, status, actor, phase, mode]);
  const { state, now } = view,
    partial = view.beforeEnd;
  const events = useMemo(
    () => view.stream.events.filter((e) => !partial || e.seq <= view.cursor),
    [view.stream.version, view.stream.events, view.cursor, partial],
  );
  const rows = useMemo(() => entries(events, graph), [events, graph]);
  const bySeq = useMemo(() => new Map(rows.flatMap((r) => r.events.map((e) => [e.seq, r] as const))), [rows]);
  const sections = sectionProgress(state, now, {});
  const total = totals(state, now);
  const team = useTargets().data?.inspector === true;
  useCaseLive(runId);
  const caseQuery = useCase(runId),
    detail = partial ? undefined : caseQuery.data;
  const source = useQuery({
    queryKey: ["inspector-records", runId],
    queryFn: () => request<RecordRef[]>(sourceUrl(runId)),
    enabled: team && !partial,
    refetchInterval: state.ended ? false : 15000,
    retry: false,
  });
  const records: RecordRef[] = team && !partial ? (source.data ?? noRecords) : noRecords;
  const local = useMemo(() => records.filter((r) => !r.ownership || r.ownership === "local"), [records]);
  const flow = useMemo(() => buildFlow(rows, local), [rows, local]);

  const selection = bySeq.get(Number(selected.slice(2)));
  const chosen = selected.startsWith("e:") ? selection : undefined;
  const savedScroll = useRef(new Map<string, number>());
  useEffect(() => {
    const el = pane.current;
    if (!el) return;
    el.scrollTop = savedScroll.current.get(mode + selected) ?? 0;
    const remember = () => savedScroll.current.set(mode + selected, el.scrollTop);
    el.addEventListener("scroll", remember);
    return () => el.removeEventListener("scroll", remember);
  }, [mode, selected]);
  const ref = selected.startsWith("r:") ? records.find((x) => x.id === selected.slice(2)) : undefined;
  const snap = selected.startsWith("s:") ? selected.slice(2) : "";
  const evId = selected.startsWith("c:") ? selected.slice(2) : "";
  function pick(item: string, hit: RecordHit | null = null) {
    setSearchHit(hit);
    route(item);
  }
  function clearSelection() {
    focusAfterPick.current = "list";
    route("");
  }
  const searchable = useMemo(
    () =>
      new Map(
        rows.map((r) => [
          r.seq,
          [
            r.title,
            flow.items.get(r.seq)?.title,
            r.node,
            r.kind,
            types[spanType(r)].label,
            r.status,
            ...r.events.map((e) => "#" + e.seq),
            ...r.events.flatMap((e) => (e.kind === "budget" ? [budgetLabels[e.key]] : [])),
            JSON.stringify(r.events),
          ]
            .join(" ")
            .toLowerCase(),
        ]),
      ),
    [rows, flow],
  );
  const filtered = useMemo(
    () =>
      rows.filter(
        (r) =>
          (!phase || r.section === phase) &&
          (!kind || kind === r.kind) &&
          (!status || r.status === status) &&
          (!actor || r.title === actor) &&
          (!term || searchable.get(r.seq)?.includes(term.toLowerCase())),
      ),
    [rows, phase, kind, status, actor, term, searchable],
  );
  const searching = !!(term || kind || status || actor || phase);
  const list = mode === "evidence" && !searching ? filtered.filter((r) => r.kind === "검색") : filtered;
  const browseCalls = list.filter(isCall);
  const relevant = (offset: number) => {
    if (!chosen) return offset > 0 ? browseCalls[0] : browseCalls.at(-1);
    return offset > 0 ? browseCalls.find((r) => r.seq > chosen.seq) : [...browseCalls].reverse().find((r) => r.seq < chosen.seq);
  };
  const select = (r: Entry) => pick("e:" + r.seq),
    openRecord = (id: string) => pick("r:" + id);
  const related = (id: string) => route("c:" + id, "evidence");
  const flowSections = [
    ...sections.map((s) => ({ id: s.id, label: s.label, status: STATUS_WORD[s.status] })),
    { id: "run", label: "실행 이벤트", status: "" },
  ];
  const hierarchyView = mode !== "evidence" && !(term || kind || status || actor);
  const flags = rows.filter(
    (r) => r.status === "실패" || r.status === "경고" || r.status === "응답 대기" || r.status === "한도 도달",
  );
  const snapHits = useMemo(
    () =>
      term && detail
        ? Object.entries(detail)
            .filter(([k, v]) => findText(k + " " + (snapshotNames[k] ?? ""), term) || findText(v, term))
            .map(([k]) => k)
        : [],
    [detail, term],
  );
  const hasFilters = !!(kind || phase || actor || status);
  const eligibleSources = useMemo(() => {
    if (!hasFilters) return undefined;
    const nodes = rows.filter(
      (r) =>
        (!phase || r.section === phase) &&
        (!kind || r.kind === kind) &&
        (!status || r.status === status) &&
        (!actor || r.title === actor),
    );
    const calls = new Set(nodes.flatMap((r) => r.events.flatMap((e) => ("call" in e && e.call ? [e.call] : []))));
    const messages = new Set(nodes.flatMap((r) => r.events.flatMap((e) => ("messageId" in e ? [e.messageId] : []))));
    return records
      .filter((r) => {
        if ((r.call && calls.has(r.call)) || (r.message && messages.has(r.message))) return true;
        const section = r.requestGroup?.startsWith("perception/") || (r.kind === "vlm" && !r.requestGroup) ? "perception" : "analysis";
        const type = r.kind === "retrieval" ? "검색" : r.kind === "message" ? "대화" : "모델";
        return !actor && !status && (!phase || phase === section) && (!kind || kind === type);
      })
      .map((r) => r.id);
  }, [hasFilters, rows, records, phase, kind, status, actor]);
  useEffect(() => setSourcePage(0), [phase, kind, status, actor]);
  const remote = useQuery({
    queryKey: ["inspector-find", runId, term, sourcePage, eligibleSources],
    enabled: team && !partial && !!term,
    queryFn: () =>
      request<{ hits: RecordHit[]; next: number | null }>("/lab/runs/" + encodeURIComponent(runId) + "/record-search", {
        method: "POST",
        body: JSON.stringify({ query: term, start: sourcePage, records: eligibleSources }),
      }),
    retry: false,
    staleTime: 0,
    gcTime: 0,
  });
  const hitList = term
    ? [
        ...list.map((r) => ({ item: "e:" + r.seq, hit: null as RecordHit | null })),
        ...(!hasFilters ? snapHits.map((k) => ({ item: "s:" + k, hit: null as RecordHit | null })) : []),
        ...(!partial && team ? (remote.data?.hits ?? []).map((h) => ({ item: "r:" + h.id, hit: h })) : []),
      ]
    : [];
  const atHit = hitList.findIndex((x) => x.item === selected && (!searchHit || x.hit?.field === searchHit.field));
  function moveHit(direction: number) {
    if (hitList.length) {
      const pos = atHit < 0 ? (direction > 0 ? 0 : hitList.length - 1) : (atHit + direction + hitList.length) % hitList.length;
      const x = hitList[pos];
      pick(x.item, x.hit);
    }
  }
  function rowButton(r: Entry, title = r.title, summary?: string) {
    const type = spanType(r);
    const active = chosen?.seq === r.seq && !(r.events[0].kind === "tool.call" && Number(selected.slice(2)) !== r.seq);
    const { icon: Icon, family, label } = types[type];
    return (
      <button
        key={r.seq}
        data-seq={r.seq}
        data-family={family}
        data-span={type}
        className={"ri-item " + (active ? "selected" : "")}
        onClick={() => select(r)}
        aria-current={active ? "true" : undefined}
      >
        <i className="ri-glyph">
          <Icon size={15} />
        </i>
        <span>
          <strong>{title}</strong>
          {summary && <span className="ri-turn-summary">{summary}</span>}
          <small>
            {label}
            {r.status ? " · " + r.status : ""}
          </small>
        </span>
        {r.status === "실패" ? (
          <CircleX size={15} className="ri-bad" />
        ) : r.duration !== undefined ? (
          <time>{duration(r.duration)}</time>
        ) : null}
      </button>
    );
  }
  const navigation = (
    <div className="ri-callnav">
      <button
        disabled={!relevant(-1)}
        onClick={() => {
          const r = relevant(-1);
          if (r) select(r);
        }}
        aria-label="이전 호출"
      >
        <ArrowLeft size={15} />
      </button>
      <button
        disabled={!relevant(1)}
        onClick={() => {
          const r = relevant(1);
          if (r) select(r);
        }}
        aria-label="다음 호출"
      >
        <ArrowRight size={15} />
      </button>
    </div>
  );
  function setPosition(x: number) {
    const box = work.current?.getBoundingClientRect();
    if (box) setWidth(Math.max(24, Math.min(62, Math.round(((x - box.left) / box.width) * 100))));
  }
  const progress = sections.filter((s) => s.ms !== null);
  const summary = (
    <>
      <div className="ri-path">{state.profile || run?.profile}</div>
      <h2>실행 개요</h2>
      <CallTimeline rows={rows} now={now} open={() => route("", "time")} />
      <div className="ri-section-head">
        <h3>단계별 소요 시간</h3>
        <span>{progress.length}개 단계</span>
      </div>
      <div className="ri-phases">
        {sections.map((s) => (
          <button
            key={s.id}
            onClick={() => {
              setPhase(s.id);
              route("");
            }}
          >
            <span>{s.label}</span>
            <i>
              <b style={{ width: (100 * (s.ms ?? 0)) / Math.max(1, ...progress.map((p) => p.ms ?? 0)) + "%" }} />
            </i>
            <span>{s.ms === null ? STATUS_WORD[s.status] : duration(s.ms)}</span>
          </button>
        ))}
      </div>
      {flags.length > 0 && (
        <>
          <div className="ri-section-head">
            <h3>확인할 기록</h3>
            <span>{flags.length}건</span>
          </div>
          {flags.slice(0, 6).map((r) => rowButton(r))}
          {flags.length > 6 && <Disclosure label="나머지 기록">{flags.slice(6).map((r) => rowButton(r))}</Disclosure>}
        </>
      )}
      {!partial && detail && (
        <Disclosure label="단계별 최종 결과">
          <div className="ri-links">
            {Object.keys(detail)
              .filter((k) => k in snapshotNames)
              .map((k) => (
                <button key={k} onClick={() => pick("s:" + k)}>
                  {snapshotNames[k]}
                </button>
              ))}
          </div>
        </Disclosure>
      )}
      {team && !partial && (
        <Disclosure label={"저장 자료 · " + records.length}>
          <SourcesList records={records} select={openRecord} />
        </Disclosure>
      )}
      {records
        .filter((r) => r.kind === "evaluation")
        .map((r) => (
          <button className="ri-action" key={r.id} onClick={() => openRecord(r.id)}>
            {r.title}
          </button>
        ))}
      {!partial && <ObservationLinks caseId={runId} />}
    </>
  );
  return (
    <main id="main-content" tabIndex={-1} className="ri-main">
      {bar}
      <div className="ri-stats">
        {[
          ["소요 시간", duration(total.ms)],
          ["사용자 대기", duration(total.ms - total.workedMs)],
          ["모델 / 도구", state.llmCalls + " / " + state.toolCalls],
          ["토큰 · 입력 / 출력", number(state.tokensIn) + " / " + number(state.tokensOut)],
          ["비용 / 상한", money(state.costUsd) + " / " + (state.costCapUsd ? money(state.costCapUsd) : "—")],
        ].map(([k, v]) => (
          <div key={k}>
            <small>{k}</small>
            <strong>{v}</strong>
          </div>
        ))}
        <details>
          <summary>실행 조건</summary>
          <section>
            <Reader
              title="프로필 · 모델 · 예산"
              value={{
                profile: state.profile,
                configHash: state.configHash,
                models: state.models,
                components: state.components,
                budgets: Object.fromEntries(
                  Object.entries(state.budgets).map(([a, b]) => [
                    a,
                    Object.fromEntries(Object.entries(b).map(([k, v]) => [budgetLabels[k] ?? k, v])),
                  ]),
                ),
                cachedInputTokens: state.cachedIn,
                policyF1: partial ? undefined : run?.policyF1,
              }}
              tree
            />
            {state.forkedFrom && <Link to={"/lab/runs/" + state.forkedFrom}>출처 실행 · {state.forkedFrom}</Link>}
          </section>
        </details>
      </div>
      <nav className="ri-tabs" aria-label="실행 분석 보기">
        {views.map(([v, name, Icon]) => (
          <button key={v} aria-current={mode === v ? "page" : undefined} onClick={() => route("", v)}>
            <Icon size={16} />
            {name}
          </button>
        ))}
        <Link
          to={
            chosen?.node && graph.nodes.some((n) => n.id === chosen.node)
              ? "?view=records&node=" + encodeURIComponent(chosen.node)
              : "?view=records"
          }
        >
          <Archive size={15} />
          전체 기록
        </Link>
      </nav>
      <div
        ref={work}
        data-mode={mode}
        className={"ri-work " + (selected ? "has-selection" : "")}
        style={{ "--ri-list": width + "%" } as CSSProperties}
      >
        <aside className="ri-nav" aria-label="실행 탐색">
          <div className="ri-tools">
            <div className="ri-search">
              <Search size={16} />
              <input
                ref={search}
                type="search"
                value={query}
                maxLength={256}
                aria-label="실행 전체 검색"
                placeholder="실행 전체 검색"
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <button aria-label="실행 필터" aria-expanded={filterOpen} onClick={() => setFilterOpen(!filterOpen)}>
              <ListFilter size={17} />
            </button>
          </div>
          {(filterOpen || searching) && (
            <div className="ri-filters">
              <SelectFilter label="유형" value={kind} set={setKind} options={kinds} />
              <select aria-label="단계" value={phase} onChange={(e) => setPhase(e.target.value)}>
                <option value="">단계</option>
                {sections.map((s) => (
                  <option value={s.id} key={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
              <SelectFilter
                label="상태"
                value={status}
                set={setStatus}
                options={[...new Set(rows.map((r) => r.status).filter(Boolean))]}
              />
              <SelectFilter
                label="모델·도구"
                value={actor}
                set={setActor}
                options={[...new Set(rows.filter(isCall).map((r) => r.title))]}
              />
              {searching && (
                <button
                  onClick={() => {
                    setKind("");
                    setPhase("");
                    setStatus("");
                    setActor("");
                    setQuery("");
                  }}
                >
                  초기화
                </button>
              )}
            </div>
          )}
          <div className="ri-list">
            <div className="ri-section-head">
              <h2>{searching && !hierarchyView ? "검색 결과" : mode === "evidence" ? "검색 호출" : "단계 탐색"}</h2>
              {!searching && navigation}
            </div>
            {term && (
              <div className="ri-section-head">
                <span>
                  {atHit >= 0 ? atHit + 1 + " / " : ""}
                  {hitList.length}개 일치{remote.data?.next != null ? " · 추가 결과 있음" : ""}
                </span>
                <div className="ri-callnav">
                  <button disabled={!hitList.length} aria-label="이전 검색 결과" onClick={() => moveHit(-1)}>
                    <ArrowLeft size={14} />
                  </button>
                  <button disabled={!hitList.length} aria-label="다음 검색 결과" onClick={() => moveHit(1)}>
                    <ArrowRight size={14} />
                  </button>
                </div>
              </div>
            )}
            {!hierarchyView ? (
              <>
                {list.slice(0, limit).map((r) => rowButton(r))}
                {list.length > limit && <button onClick={() => setLimit(limit + 80)}>이벤트 더 보기</button>}
                {!list.length && <p>일치하는 이벤트가 없습니다.</p>}
              </>
            ) : (
              <FlowNav
                roots={flow.sections}
                sections={flowSections}
                selection={chosen && flow.items.get(chosen.seq)}
                phase={phase}
                selectEvent={(seq) => pick("e:" + seq)}
                selectedSeq={Number(selected.slice(2))}
                renderRow={rowButton}
              />
            )}
            {term && (
              <>
                {!hasFilters &&
                  snapHits.map((k) => (
                    <button className="ri-item" key={k} onClick={() => pick("s:" + k)}>
                      <Layers3 size={14} />
                      <span>
                        {snapshotNames[k] ?? k}
                        <small>케이스 저장 결과</small>
                      </span>
                    </button>
                  ))}
                {team && !partial && (
                  <>
                    <h3>저장 원문</h3>
                    {remote.isFetching && <p>원문 검색 중…</p>}
                    {remote.isError && (
                      <p role="alert">
                        원문 검색 실패 <button onClick={() => remote.refetch()}>재시도</button>
                      </p>
                    )}
                    {remote.data?.hits.map((h, i) => (
                      <button key={h.id + h.field + i} className="ri-hit" onClick={() => pick("r:" + h.id, h)}>
                        <strong>
                          {h.group} · {h.title}
                        </strong>
                        <code>{h.field}</code>
                        <span>
                          <Highlight text={h.snippet} query={term} />
                        </span>
                      </button>
                    ))}
                    <div className="ri-links">
                      {sourcePage > 0 && <button onClick={() => setSourcePage(Math.max(0, sourcePage - 40))}>이전 결과</button>}
                      {remote.data?.next != null && <button onClick={() => setSourcePage(remote.data!.next!)}>다음 결과</button>}
                    </div>
                  </>
                )}
              </>
            )}
            {team && !partial && (
              <Disclosure label="저장 원문 탐색">
                <SourcesList records={records} select={openRecord} />
                {source.isError && (
                  <p>
                    자료 조회 실패 <button onClick={() => source.refetch()}>재시도</button>
                  </p>
                )}
              </Disclosure>
            )}
          </div>
        </aside>
        <div
          className="ri-divider"
          role="separator"
          tabIndex={0}
          aria-label="탐색 패널 너비"
          aria-orientation="vertical"
          aria-valuemin={24}
          aria-valuemax={62}
          aria-valuenow={width}
          onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId)) setPosition(e.clientX);
          }}
          onPointerUp={(e) => e.currentTarget.releasePointerCapture(e.pointerId)}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              e.preventDefault();
              setWidth(Math.max(24, Math.min(62, width + (e.key === "ArrowRight" ? 2 : -2))));
            }
          }}
        />
        <section className="ri-detail" aria-label="선택 상세" tabIndex={-1} ref={pane}>
          <div className="ri-sheet">
            {selected && (
              <div className="ri-section-head">
                <button className="ri-back" onClick={clearSelection}>
                  <ArrowLeft size={14} /> {mode === "flow" ? "실행 개요" : views.find((v) => v[0] === mode)?.[1]}
                </button>
                {navigation}
              </div>
            )}
            {/* The reader resets for each record. The call navigation above keeps its keyboard focus. */}
            <Fragment key={selected + mode}>{chosen ? (
              <EntryDetail
                team={team && !partial}
                selectEvent={(seq) => pick("e:" + seq)}
                runId={runId}
                branch={flow.items.get(chosen.seq)}
                trail={ancestors(flow.items.get(chosen.seq)).map((b) =>
                  b.id.startsWith("section:")
                    ? (flowSections.find((s) => "section:" + s.id === b.id)?.label ?? b.title)
                    : b.title,
                )}
                budgetHistory={flow.budgetsByCall.get(chosen.seq) ?? []}
                selectedSeq={Number(selected.slice(2))}
                row={chosen}
                rows={rows}
                detail={detail}
                query={term}
                records={local}
                select={select}
                openRecord={openRecord}
                onEvidence={related}
              />
            ) : ref ? (
              <SourcePanel
                rows={rows}
                run={runId}
                match={searchHit?.id === ref.id ? searchHit : null}
                record={ref}
                all={records}
                detail={detail}
                query={term}
                select={openRecord}
                onEvidence={related}
              />
            ) : snap && detail && Object.hasOwn(detail, snap) ? (
              <>
                <h2>{snapshotNames[snap] ?? snap}</h2>
                {snap === "questions" ? (
                  detail.questions.map((q) => <QuestionDetail key={q.id} q={q} query={term} />)
                ) : (
                  <Reader title="저장 결과" value={detail[snap as keyof typeof detail]} query={term} />
                )}
              </>
            ) : evId && !partial ? (
              <EvidenceDetail
                runId={runId}
                id={evId}
                rows={rows}
                detail={detail}
                records={local}
                select={select}
                openRecord={openRecord}
              />
            ) : selected ? (
              <p>{source.isFetching ? "기록 불러오는 중…" : "현재 위치에서 열람할 수 없는 기록입니다."}</p>
            ) : mode === "time" ? (
              <>
                <h2>시간 분석</h2>
                <Timeline rows={filtered} now={now} select={select} />
              </>
            ) : mode === "evidence" ? (
              <>
                <h2>근거 추적</h2>
                <CitationIndex detail={detail} onEvidence={related} />
                {records
                  .filter((r) => r.kind === "retrieval")
                  .map((r) => (
                    <button key={r.id} className="ri-textlink" onClick={() => openRecord(r.id)}>
                      {r.title} · {r.call}
                    </button>
                  ))}
              </>
            ) : (
              summary
            )}</Fragment>
          </div>
        </section>
      </div>
    </main>
  );
}

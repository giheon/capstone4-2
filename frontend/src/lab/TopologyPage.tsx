import { lazy, Suspense, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, type RefObject, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { Background, BackgroundVariant, MiniMap, ReactFlow, ReactFlowProvider, useKeyPress, useReactFlow, useStore } from "@xyflow/react";
import { ArrowLeft, ArrowUp, ChevronRight, Crosshair, Map as MapIcon, Maximize, Minus, Pause, Play, Plus, Radio, RotateCcw, Shapes } from "lucide-react";
import type { GraphSpec, GraphView, RunWaiting } from "../api/contract";
import { useRunStream } from "../api/events";
import { useGraph, useRuns } from "../api/hooks";
import { type LabRun, experimentPath, isStageExperimentId, useSections } from "../api/stage";
import { STATUS_LABEL } from "../lib/format";
import type { RunState } from "../lib/runState";
import { EmptyState, ErrorState, Spinner, cx } from "../ui";
import { buildFlow, focusNode, nodeCenter } from "./flow/build";
import { edgeTypes } from "./flow/edges";
import { nodeTypes } from "./flow/nodes";
import { StatusIcon, StatusMark } from "./StatusIcon";
import { type LabStatus, NOT_STARTED, STATUS_WORD, ofCase } from "./status";
import { Popover } from "./Popover";
import { type RecordTab, RunRecords, isRecordTab } from "./records";
import { SECTIONS, type SectionLabels, sectionIdOf, sectionProgress } from "./runFacts";
import { RunSummary } from "./RunSummary";
import { StageDocument } from "./StageDocument";
import { TaskTimeline } from "./TaskTimeline";
import { ANSWER_LABEL, type RunView, awaitsPerson, useRunView, waitingOf } from "./useRunView";
import { isBoolean, useStored } from "./useStored";

const Inspector = lazy(() => import("./inspector/RunInspector").then(m => ({ default: m.RunInspector })));

const FIT = { padding: { top: "20px", right: "20px", bottom: "24px", left: "20px" } } as const;
const MIN_ZOOM = 0.3;
const MAX_ZOOM = 1.6;

// One run, opened from the run list (`/lab/runs/:runId`). Which run is shown is the address; the way to another
// run is back through the list. The page is read top to bottom and scrolls as a whole: the graph with the run's
// summary, the task flow, every node's input and output, then the raw records. The selected node and the open
// list of the records are in the address too (`?node=plan&tab=state`), so a view can be handed over as a link.
export function TopologyPage() {
  const { runId } = useParams();
  const [params] = useSearchParams();
  const runs = useRuns();
  const graph = useGraph();
  const stream = useRunStream(runId);
  // the list as it was before this run was opened cannot say that the run does not exist
  const openedAt = useMemo(() => Date.now(), [runId]);
  const run = (runs.data as LabRun[] | undefined)?.find((r) => r.id === runId);
  const listed = run !== undefined;
  const refetch = runs.refetch;
  useEffect(() => {
    if (!listed) void refetch();
  }, [runId, listed, refetch]);

  if (!runId) return <Navigate replace to="/lab/runs" />;
  // a run that has just been started may reach the stream before it reaches the list
  const known = run?.source === "live" || stream.events.length > 0;
  if (!known) {
    if (run) return <NoRun runId={runId} summary={run} />;
    if (runs.isError) return <LabError error={runs.error} />;
    if (!runs.data || runs.dataUpdatedAt < openedAt) return <LabLoading />;
    return <NoRun runId={runId} />;
  }
  if (graph.isLoading) return <LabLoading />;
  if (graph.isError || !graph.data) return <LabError error={graph.error} />;
  if (params.get("view") !== "records" && !params.has("node") && !params.has("tab")) {
    return <Suspense fallback={<LabLoading/>}><InspectorScreen key={runId} runId={runId} graph={graph.data} run={run}/></Suspense>;
  }
  return (
    // another run is another screen: nothing of the view (zoom, selection, replay position) carries over
    <ReactFlowProvider key={runId}>
      <Topology runId={runId} graph={graph.data} run={run} />
    </ReactFlowProvider>
  );
}

function InspectorScreen({runId,graph,run}:{runId:string;graph:GraphSpec;run?:LabRun}) {
  const view=useRunView(runId,run?.status);
  return <Inspector runId={runId} graph={graph} run={run} view={view}
    bar={<RunBar runId={runId} view={view} run={run} answer={run ? awaitsPerson(run) : null}/>}/>;
}

/** the address names a run the server does not have, or (`summary`) one it only keeps numbers of */
function NoRun({ runId, summary }: { runId: string; summary?: LabRun }) {
  return (
    <main id="main-content" tabIndex={-1} className="lab-empty">
      <EmptyState
        title={summary ? "이 실행은 이벤트 기록이 없습니다" : "이 실행을 찾을 수 없습니다"}
        action={
          <Link to="/lab/runs" className="btn btn-primary">
            <ArrowLeft size={15} aria-hidden="true" />
            실행 목록으로
          </Link>
        }
      >
        <span className="mono">{runId}</span>
        {summary
          ? ` · ${summary.profile} · 모델 ${summary.llmCalls}회 · 도구 ${summary.toolCalls}회 · ${summary.elapsedSec}초 · $${summary.costUsd}`
          : " 실행이 서버에 없습니다. 주소를 확인하거나 실행 목록에서 다시 찾아 주세요."}
      </EmptyState>
    </main>
  );
}

function LabLoading() {
  return (
    <main id="main-content" tabIndex={-1} className="lab-empty">
      <Spinner size={18} label="불러오는 중" />
    </main>
  );
}

function LabError({ error }: { error: unknown }) {
  return (
    <main id="main-content" tabIndex={-1} className="lab-empty">
      <ErrorState error={error} />
    </main>
  );
}

function Topology({ runId, graph, run }: { runId: string; graph: GraphSpec; run?: LabRun }) {
  const view = useRunView(runId, run?.status);
  const sections = useSections();
  const labels = useMemo<SectionLabels>(() => Object.fromEntries((sections.data ?? []).map((s) => [s.id, s.label])), [sections.data]);
  const [params, setParams] = useSearchParams();
  const flow = useReactFlow();
  const { state, now } = view;

  // what is selected and which list of the records is open are read from the address
  const wanted = params.get("node");
  const selectedSpec = useMemo(() => graph.nodes.find((n) => n.id === wanted && n.kind !== "start" && n.kind !== "end") ?? null, [graph, wanted]);
  const selected = selectedSpec?.id ?? null;
  const wantedTab = params.get("tab");
  const tab: RecordTab = isRecordTab(wantedTab) ? wantedTab : "events";

  const [graphView, setGraphView] = useState<GraphView>(selectedSpec?.view ?? "main");
  const [follow, setFollow] = useState(true);
  const [showMap, setShowMap] = useState(false);
  // while ⌘ or Ctrl is held the wheel over the graph zooms it; otherwise the wheel is the page's
  const zoomKey = useKeyPress(["Meta", "Control"]);
  // the latest explicit pick: each one brings the picked node's block into view. A page opened on a node starts with one.
  const [picked, setPicked] = useState<{ id: string; seq: number } | null>(selected ? { id: selected, seq: 1 } : null);
  /** the event log lists only the selected node's events */
  const [scoped, setScoped] = useState(false);
  const [summaryCollapsed, setSummaryCollapsed] = useStored("privframe.lab.summary.collapsed", false, isBoolean);
  const [timelineOpen, setTimelineOpen] = useStored("privframe.lab.timeline.open", true, isBoolean);
  const canvas = useRef<HTMLDivElement>(null);
  /** the graph is shown whole: it stays whole when the canvas changes size (the summary collapses, the window is resized) */
  const fitted = useRef(true);
  const initialized = useRef(false);
  const openedAt = useRef(0);
  const overviewed = useRef(false);

  const show = useCallback(
    (next: { node?: string | null; tab?: RecordTab }) => {
      setParams(
        () => {
          // read from the address, not from the hook's copy: that copy is one render behind, so a tab picked and then
          // a node picked right after it would write the old tab back
          const p = new URLSearchParams(window.location.search);
          if (next.node !== undefined) {
            if (next.node) p.set("node", next.node);
            else p.delete("node");
          }
          if (next.tab !== undefined) p.set("tab", next.tab);
          // the list the records open on is not written
          if (p.get("tab") === "events") p.delete("tab");
          if (!p.has("node") && !p.has("tab")) p.set("view", "records");
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  /** an explicit pick (diagram node, timeline bar, a row of the summary): select the node and go to its block */
  const pick = useCallback(
    (id: string) => {
      show({ node: id });
      setPicked((last) => ({ id, seq: (last?.seq ?? 0) + 1 }));
    },
    [show],
  );
  const deselect = useCallback(() => show({ node: null }), [show]);

  /** a node's "이벤트": the event log, on that node's events */
  const showEvents = useCallback(
    (id: string) => {
      show({ node: id, tab: "events" });
      setScoped(true);
      // the log is re-listed for the node first; then the page goes to it
      requestAnimationFrame(() => document.getElementById("run-records")?.scrollIntoView({ block: "start", behavior: "instant" }));
    },
    [show],
  );

  // a link that names a list of the records opens on the records, once the document above them has its content
  const opensOnRecords = useRef(!!wantedTab && !selected);
  const onDocumentReady = useCallback(() => {
    if (!opensOnRecords.current) return;
    opensOnRecords.current = false;
    document.getElementById("run-records")?.scrollIntoView({ block: "start", behavior: "instant" });
  }, []);

  const fit = useCallback(
    (duration = 300) => {
      fitted.current = true;
      void flow.fitView({ ...FIT, duration });
    },
    [flow],
  );

  // a finished run opens as an overview; a live run follows the active node
  useEffect(() => {
    if (overviewed.current || view.stream.events.length === 0) return;
    if (!initialized.current) {
      initialized.current = true;
      openedAt.current = performance.now();
      setFollow(!state.ended);
    }
    // a server may send the backlog of a finished run over several frames: the end arriving right after the
    // first events still means the run was already over when it was opened
    if (state.ended && performance.now() - openedAt.current < 1500) {
      overviewed.current = true;
      setFollow(false);
      window.setTimeout(() => fit(250), 60);
    }
  }, [view.stream.events.length, state.ended, fit]);

  // the node that is selected is in the graph that is shown (a link to a step inside a subgraph opens the subgraph)
  useEffect(() => {
    if (selectedSpec) setGraphView(selectedSpec.view);
  }, [selectedSpec]);

  const onDrill = useCallback(
    (next: GraphView) => {
      setGraphView(next);
      if (!selectedSpec || selectedSpec.view === next || selectedSpec.drill === next) return;
      // leaving a subgraph with one of its steps selected: the selection goes to the node that holds the subgraph
      const holder = graph.nodes.find((n) => n.drill === selectedSpec.view && n.view === next);
      show({ node: holder?.id ?? null });
    },
    [graph, selectedSpec, show],
  );

  /** a row of the summary: pick the node, and have the graph show it too */
  const goTo = useCallback(
    (id: string) => {
      const spec = graph.nodes.find((n) => n.id === id);
      if (!spec) return;
      pick(id);
      setFollow(false);
      if (spec.view !== graphView) return; // the other graph is opened whole
      const c = nodeCenter(graph, id);
      if (!c) return;
      fitted.current = false;
      void flow.setCenter(c.x, c.y, { zoom: flow.getZoom(), duration: 300 });
    },
    [graph, graphView, pick, flow],
  );

  const { nodes, edges } = useMemo(() => buildFlow(graph, graphView, state, now, onDrill), [graph, graphView, state, now, onDrill]);
  const nodesWithSelection = useMemo(() => nodes.map((n) => (n.id === selected ? { ...n, selected: true } : n)), [nodes, selected]);

  // follow the active node while live
  const focus = focusNode(state, graphView);
  const lastFocus = useRef<string | null>(null);
  useEffect(() => {
    if (!follow || !focus || focus === lastFocus.current) return;
    lastFocus.current = focus;
    const c = nodeCenter(graph, focus);
    if (!c) return;
    fitted.current = false;
    void flow.setCenter(c.x, c.y, { zoom: 0.8, duration: 450 });
  }, [follow, focus, graph, flow]);

  // fit when switching graph views
  useEffect(() => {
    lastFocus.current = null;
    const id = window.setTimeout(() => fit(300), 30);
    return () => window.clearTimeout(id);
  }, [graphView, fit]);

  // a graph shown whole stays whole when the canvas changes size
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    let frame = 0;
    const resized = new ResizeObserver(() => {
      if (!fitted.current) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => void flow.fitView(FIT));
    });
    resized.observe(el);
    return () => {
      resized.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [flow]);

  // Escape lets go of the selected node (a popover that is open takes the key first)
  useEffect(() => {
    if (!selected) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") deselect();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected, deselect]);

  /** Enter or Space on a focused node picks it, like a click */
  const onCanvasKey = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const target = event.target as HTMLElement;
    if (!target.classList.contains("react-flow__node") || !target.dataset.id) return;
    event.preventDefault();
    pick(target.dataset.id);
  };

  // What a person has to answer on the service screen, as of now (not as of the replay cursor). The list says it
  // (`waitingFor`, else its status), but the list is polled: a status the live stream already shows is newer.
  const liveStatus = view.mode === "live" ? state.status : null;
  const answer = !run || run.autopilot ? null : liveStatus && liveStatus !== run.status ? waitingOf(liveStatus) : awaitsPerson(run);
  const holder = graphView === "main" ? null : graph.nodes.find((n) => n.drill === graphView);

  return (
    <main id="main-content" tabIndex={-1} className="topo">
      <RunBar records runId={runId} view={view} run={run} answer={answer} />
      <div className={cx("topo-body", summaryCollapsed && "no-summary")}>
        <div className="topo-canvas">
          <div className="canvas-bar" role="toolbar" aria-label="그래프 보기">
            <nav className="canvas-crumb" aria-label="그래프 위치">
              {holder ? (
                <>
                  <button type="button" className="link-button" onClick={() => onDrill("main")}>
                    전체 토폴로지
                  </button>
                  <ChevronRight size={13} aria-hidden="true" />
                  <span aria-current="location">{holder.label} 서브그래프</span>
                </>
              ) : (
                <span aria-current="location">전체 토폴로지</span>
              )}
            </nav>
            <div className="canvas-tools">
              <button
                type="button"
                className={cx("btn btn-sm btn-secondary", follow && "is-on")}
                aria-pressed={follow}
                onClick={() => {
                  lastFocus.current = null;
                  setFollow((f) => !f);
                }}
                title="실행 중인 노드로 화면을 옮깁니다"
              >
                <Crosshair size={14} aria-hidden="true" />
                따라가기
              </button>
              <button type="button" className="btn btn-sm btn-secondary" onClick={() => fit()}>
                <Maximize size={14} aria-hidden="true" />
                전체 보기
              </button>
              <ZoomControls
                onZoom={() => {
                  fitted.current = false;
                }}
              />
              <button type="button" className={cx("btn btn-sm btn-secondary", showMap && "is-on")} aria-pressed={showMap} onClick={() => setShowMap((m) => !m)}>
                <MapIcon size={14} aria-hidden="true" />
                미니맵
              </button>
              <Popover
                label="범례"
                side="below"
                button={
                  <>
                    <Shapes size={14} aria-hidden="true" />
                    범례
                  </>
                }
              >
                <Legend />
              </Popover>
            </div>
          </div>
          <CanvasFrame frame={canvas} onKeyDown={onCanvasKey}>
            <ReactFlow
              nodes={nodesWithSelection}
              edges={edges}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              colorMode="dark"
              fitView
              fitViewOptions={FIT}
              minZoom={MIN_ZOOM}
              maxZoom={MAX_ZOOM}
              nodesDraggable={false}
              nodesConnectable={false}
              edgesFocusable={false}
              elementsSelectable
              // the page scrolls: the wheel over the graph scrolls the page. Zoom is the buttons, a pinch, or the wheel
              // with ⌘ or Ctrl held (the library zooms on Ctrl alone while the page keeps its wheel, so the key is read here)
              zoomOnScroll={zoomKey}
              preventScrolling={zoomKey}
              onNodeClick={(_, node) => {
                if (node.type !== "start" && node.type !== "end") pick(node.id);
              }}
              onPaneClick={deselect}
              onMoveStart={(event) => {
                // a move the user made (not a fit or a follow)
                if (!event) return;
                setFollow(false);
                fitted.current = false;
              }}
              proOptions={{ hideAttribution: false }}
            >
              <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="var(--line)" />
              {showMap ? (
                <MiniMap pannable zoomable position="bottom-left" nodeColor={miniColor} maskColor="rgba(21,24,29,0.72)" style={{ width: 168, height: 104 }} />
              ) : null}
            </ReactFlow>
          </CanvasFrame>
        </div>
        <RunSummary
          runId={runId}
          graph={graph}
          state={state}
          now={now}
          run={run}
          labels={labels}
          answer={answer}
          onGo={goTo}
          collapsed={summaryCollapsed}
          onCollapse={setSummaryCollapsed}
        />
      </div>
      <JumpLine graph={graph} state={state} now={now} labels={labels} selected={selected} onNode={goTo} />
      <TaskTimeline state={state} now={now} selected={selected} onSelect={pick} open={timelineOpen} onToggle={() => setTimelineOpen(!timelineOpen)} />
      <StageDocument
        runId={runId}
        graph={graph}
        state={state}
        now={now}
        labels={labels}
        selected={selected}
        picked={picked}
        beforeEnd={view.mode === "replay" && view.cursor < view.lastSeq}
        onEvents={showEvents}
        onReady={onDocumentReady}
      />
      <RunRecords runId={runId} graph={graph} state={state} selected={selected} tab={tab} onTab={(next) => show({ tab: next })} scoped={scoped} onScoped={setScoped} />
    </main>
  );
}

/** the parts of the page below the graph the line goes to, in the order they stand */
const JUMP_PARTS = ".topo > .timeline, .stages > .stage[data-section], #run-records";
const partName = (el: HTMLElement) => el.dataset.section ?? (el.id === "run-records" ? "records" : "timeline");

/**
 * The way about a run's page once the graph is scrolled away (the page is one document of some 30,000px): to a section
 * of the document, to a node's block (as a pick in the graph or the summary does), to the task flow, to the records,
 * and back to the graph. It stands in the page under the graph and from there on stays under the run bar: nothing
 * above it moves when it sticks, and it never covers the graph. It says which part the page is in.
 */
function JumpLine({ graph, state, now, labels, selected, onNode }: { graph: GraphSpec; state: RunState; now: number; labels: SectionLabels; selected: string | null; onNode: (id: string) => void }) {
  const line = useRef<HTMLElement>(null);
  const [here, setHere] = useState<string | null>(null);
  const progress = sectionProgress(state, now, labels);

  // the run bar's height and the line's own are what a block the page goes to comes to rest under (lab.css)
  useLayoutEffect(() => {
    const el = line.current;
    const topo = el?.closest<HTMLElement>(".topo");
    const bar = topo?.querySelector<HTMLElement>(".runbar");
    if (!el || !topo || !bar) return;
    const set = () => {
      topo.style.setProperty("--runbar-h", `${bar.offsetHeight}px`);
      topo.style.setProperty("--jump-h", `${el.offsetHeight}px`);
    };
    set();
    const seen = new ResizeObserver(set);
    seen.observe(el);
    seen.observe(bar);
    return () => seen.disconnect();
  }, []);

  // the part the page is in: the last whose head has passed under the line
  useEffect(() => {
    let frame = 0;
    const measure = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const edge = (line.current?.getBoundingClientRect().bottom ?? 0) + 24;
        let at: string | null = null;
        for (const part of document.querySelectorAll<HTMLElement>(JUMP_PARTS)) if (part.getBoundingClientRect().top <= edge) at = partName(part);
        setHere(at);
      });
    };
    measure();
    window.addEventListener("scroll", measure, { passive: true });
    window.addEventListener("resize", measure);
    return () => {
      window.removeEventListener("scroll", measure);
      window.removeEventListener("resize", measure);
      cancelAnimationFrame(frame);
    };
  }, []);

  const go = (selector: string) => {
    const target = document.querySelector<HTMLElement>(selector);
    if (!target) return;
    target.tabIndex = -1;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start", behavior: "instant" });
  };
  const current = (name: string) => (here === name ? ({ "aria-current": "location" } as const) : {});
  const nodes = SECTIONS.map((section) => ({
    section,
    specs: graph.nodes.filter((node) => node.kind !== "start" && node.kind !== "end" && sectionIdOf(node.id) === section.id),
  }));
  const picked = nodes.some(({ specs }) => specs.some((spec) => spec.id === selected)) ? (selected as string) : "";

  return (
    <nav className="topo-jump" ref={line} aria-label="실행 안 이동">
      <button type="button" className="jump-link" onClick={() => { go(".canvas-frame"); window.scrollTo({ top: 0, behavior: "instant" }); }}>
        <ArrowUp size={13} aria-hidden="true" />
        그래프
      </button>
      <button type="button" className="jump-link" onClick={() => go(".topo > .timeline")} {...current("timeline")}>
        태스크 흐름
      </button>
      <span className="jump-rule" aria-hidden="true" />
      {progress.map((section) => (
        <button key={section.id} type="button" className={cx("jump-link", `st-${section.status}`)} data-jump-section={section.id} onClick={() => go(`.stages > .stage[data-section="${CSS.escape(section.id)}"]`)} {...current(section.id)}>
          <StatusIcon status={section.status} size={12} label={null} />
          {section.label}
          <span className="sr-only"> · {STATUS_WORD[section.status]}</span>
        </button>
      ))}
      <select className="select jump-node" aria-label="노드로 이동" value={picked} onChange={(e) => (e.target.value ? onNode(e.target.value) : undefined)}>
        <option value="">노드로 이동</option>
        {nodes.map(({ section, specs }, i) => (
          <optgroup key={section.id} label={progress[i]?.label ?? section.label}>
            {specs.map((spec) => (
              <option key={spec.id} value={spec.id}>
                {spec.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
      <span className="jump-rule" aria-hidden="true" />
      <button type="button" className="jump-link" onClick={() => go("#run-records")} {...current("records")}>
        기록
      </button>
    </nav>
  );
}

function CanvasFrame({ frame, onKeyDown, children }: { frame: RefObject<HTMLDivElement | null>; onKeyDown: (event: ReactKeyboardEvent<HTMLDivElement>) => void; children: ReactNode }) {
  return (
    // the keys handled here are the ones a focused node receives
    <div className="canvas-frame" ref={frame} onKeyDown={onKeyDown} aria-label="멀티에이전트 토폴로지" role="region">
      {children}
    </div>
  );
}

function ZoomControls({ onZoom }: { onZoom: () => void }) {
  const flow = useReactFlow();
  const zoom = useStore((s) => s.transform[2]);
  return (
    <div className="zoom" role="group" aria-label="확대 · 축소" title="⌘ 또는 Ctrl을 누른 채 휠을 돌려도 확대 · 축소합니다">
      <button
        type="button"
        className="btn btn-sm btn-secondary btn-icon"
        aria-label="축소"
        disabled={zoom <= MIN_ZOOM + 0.001}
        onClick={() => {
          onZoom();
          void flow.zoomOut({ duration: 150 });
        }}
      >
        <Minus size={14} aria-hidden="true" />
      </button>
      <span className="zoom-value mono num" aria-live="off">
        {Math.round(zoom * 100)}%
      </span>
      <button
        type="button"
        className="btn btn-sm btn-secondary btn-icon"
        aria-label="확대"
        disabled={zoom >= MAX_ZOOM - 0.001}
        onClick={() => {
          onZoom();
          void flow.zoomIn({ duration: 150 });
        }}
      >
        <Plus size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

/** the small map shows where the nodes lie, not what they are: an agent's frame is a surface, every node one ink step */
function miniColor(node: { type?: string }): string {
  return node.type === "agent" ? "var(--surface-3)" : "var(--mark-3)";
}

const LEGEND_STATUS: [LabStatus, string][] = [
  ["idle", "아직 실행하지 않음"],
  ["running", "지금 실행하고 있음"],
  ["waiting", "사람의 응답을 기다림"],
  ["done", "이 실행에서 계산함"],
  ["reused", "저장된 결과를 가져옴"],
  ["resumed", "앞선 실행의 체크포인트에서 이어 가 실행하지 않음"],
  ["error", "여기서 실패함"],
];

function Legend() {
  return (
    <div className="legend">
      <dl className="legend-list">
        {LEGEND_STATUS.map(([status, meaning]) => (
          <div key={status} className={`st-${status}`}>
            <dt>
              <StatusIcon status={status} size={12} label={null} />
              {STATUS_WORD[status]}
            </dt>
            <dd>{meaning}</dd>
          </div>
        ))}
      </dl>
      <dl className="legend-list">
        <div>
          <dt>
            <i className="lg-line" />
            실선
          </dt>
          <dd>항상 가는 길</dd>
        </div>
        <div>
          <dt>
            <i className="lg-line lg-cond" />
            긴 점선
          </dt>
          <dd>조건에 따라 가는 길</dd>
        </div>
        <div>
          <dt>
            <i className="lg-line lg-retry" />
            짧은 점선
          </dt>
          <dd>재시도 · 되돌림</dd>
        </div>
        <div>
          <dt>
            <i className="lg-line lg-human" />
            호박색 점선
          </dt>
          <dd>사람에게 물음</dd>
        </div>
      </dl>
    </div>
  );
}

function RunBar({ runId, view, run, answer, records = false }: { records?: boolean;  runId: string; view: RunView; run?: LabRun; answer: RunWaiting | null }) {
  const { state, mode, setMode, cursor, setCursor, playing, setPlaying, lastSeq, stream } = view;
  const title = state.title || run?.title;
  return (
    <div className="runbar">
      <Link to="/lab/runs" className="runbar-back">
        <ArrowLeft size={14} aria-hidden="true" />
        실행 목록
      </Link>
      <div className="runbar-run">
        <h1 className="runbar-title" title={title}>
          {title ?? runId}
        </h1>
        {title ? <span className="runbar-id mono">{runId}</span> : null}
      </div>
      <RunStatus state={state} />
      <div className="run-mode">
        <div className="segmented" role="radiogroup" aria-label="보기 방식">
          <label>
            <input type="radio" name="run-mode" checked={mode === "live"} onChange={() => setMode("live")} />
            <Radio size={13} aria-hidden="true" />
            {/* a run that is over has nothing live: the first option is where it ended */}
            {stream.ended ? "최종 상태" : "실시간"}
          </label>
          <label>
            <input type="radio" name="run-mode" checked={mode === "replay"} onChange={() => setMode("replay")} disabled={lastSeq === 0} />
            <RotateCcw size={13} aria-hidden="true" />
            재생
          </label>
        </div>
        {mode === "replay" ? (
          <div className="replay">
            <button
              type="button"
              className="btn btn-sm btn-secondary btn-icon"
              onClick={() => {
                if (!playing && cursor >= lastSeq) setCursor(1);
                setPlaying(!playing);
              }}
              aria-label={playing ? "일시정지" : "재생"}
            >
              {playing ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}
            </button>
            <input
              type="range"
              min={1}
              max={Math.max(1, lastSeq)}
              value={Math.max(1, cursor)}
              onChange={(e) => {
                setPlaying(false);
                setCursor(Number(e.target.value));
              }}
              aria-label="이벤트 위치"
            />
            <span className="mono num replay-pos">
              #{cursor}/{lastSeq}
            </span>
          </div>
        ) : null}
      </div>
      <div className="runbar-actions">
        {records && <Link className="btn btn-sm btn-ghost" to="?view=flow">실행 분석</Link>}
        {run?.experimentId ? (
          <Link to={experimentPath(run.experimentId)} className="btn btn-sm btn-ghost">
            {isStageExperimentId(run.experimentId) ? "구간 실험 보기" : "평가 실험 보기"}
          </Link>
        ) : null}
        {/* a run that answers itself has no service screen; one that waits for a person is answered there */}
        {run && !run.autopilot ? (
          <Link to={`/cases/${runId}`} className={cx("btn btn-sm", answer ? "btn-primary" : "btn-ghost")}>
            {answer ? ANSWER_LABEL[answer] : "서비스 화면"}
          </Link>
        ) : null}
      </div>
    </div>
  );
}

/** what the run does or asks, in the service's words, with the Lab's mark for the status that amounts to */
function RunStatus({ state }: { state: RunState }) {
  return (
    <StatusMark status={ofCase(state.status)} className="run-status">
      {state.status ? STATUS_LABEL[state.status] : NOT_STARTED}
    </StatusMark>
  );
}

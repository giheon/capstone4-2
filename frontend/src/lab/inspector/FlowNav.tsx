import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight, CornerDownLeft, ListTree } from "lucide-react";
import type { Entry } from "./data";
import { ancestors, type FlowBranch } from "./flow";

type Section = { id: string; label: string; status: string };

export function FlowNav({
  sections,
  roots,
  selection,
  phase,
  renderRow,
  selectEvent,
  selectedSeq,
}: {
  sections: Section[];
  roots: Map<string, FlowBranch>;
  selection?: FlowBranch;
  phase: string;
  selectEvent: (seq: number) => void;
  selectedSeq: number;
  renderRow: (r: Entry, title?: string, summary?: string) => ReactNode;
}) {
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const root = useRef<HTMLDivElement>(null);
  const reveal = ancestors(selection);
  if (selection?.children.length || selection?.row?.events.some((e) => e.kind === "tool.result")) reveal.push(selection);
  const path = JSON.stringify(reveal.map((x) => x.id));
  useEffect(() => {
    const ids: string[] = JSON.parse(path);
    if (ids.length) setOverrides((old) => ({ ...old, ...Object.fromEntries(ids.map((id) => [id, true])) }));
  }, [selection?.id, selectedSeq, path]);
  const defaultSection = phase || sections.find((s) => roots.get(s.id)?.children.length)?.id;
  function toggle(id: string, open: boolean) {
    setOverrides((old) => ({ ...old, [id]: !open }));
  }
  // Scroll just the list, keeping the detail and the page at their reading positions.
  const lastReveal = useRef("");
  useLayoutEffect(() => {
    const key = (selection?.id ?? "") + selectedSeq + path;
    if (lastReveal.current === key) return;
    const el = root.current?.querySelector<HTMLElement>('[aria-current="true"]');
    const list = el?.closest<HTMLElement>(".ri-list");
    if (!el || !list || list.clientHeight === 0) return;
    lastReveal.current = key;
    const box = el.getBoundingClientRect(),
      frame = list.getBoundingClientRect();
    if (box.top < frame.top) list.scrollTop += box.top - frame.top;
    else if (box.bottom > frame.bottom) list.scrollTop += box.bottom - frame.bottom;
  }, [selection?.id, selectedSeq, path, overrides]);

  function branch(b: FlowBranch): ReactNode {
    const open = overrides[b.id] ?? b.expanded ?? false;
    const arrow = open ? <ChevronDown size={14} /> : <ChevronRight size={14} />;
    const results = b.row?.events[0].kind === "tool.call" ? b.row.events.filter((e) => e.kind === "tool.result") : [];
    const expandable = b.children.length > 0 || results.length > 0;
    return (
      <li key={b.id}>
        {b.row ? (
          <div className="ri-branch-row">
            {expandable ? (
              <button
                className="ri-toggle"
                aria-label={b.title + " 하위 기록"}
                aria-expanded={open}
                onClick={() => toggle(b.id, open)}
              >
                {arrow}
              </button>
            ) : (
              <span className="ri-toggle-space" />
            )}
            {renderRow(b.row, b.title, b.summary)}
          </div>
        ) : (
          <button type="button" className="ri-folder" aria-expanded={open} onClick={() => toggle(b.id, open)}>
            {arrow}
            <ListTree size={14} />
            <span>{b.title}</span>
            <small>{b.children.length}</small>
          </button>
        )}
        {expandable && open && (
          <ul>
            {[
              ...b.children.map((child) => ({
                seq: child.row?.seq ?? child.children[0]?.row?.seq ?? 0,
                view: branch(child),
              })),
              ...results.map((r) => ({
                seq: r.seq,
                view: (
                  <li key={"result:" + r.seq}>
                    <button
                      className="ri-result-leaf"
                      aria-current={selectedSeq === r.seq ? "true" : undefined}
                      onClick={() => selectEvent(r.seq)}
                    >
                      <CornerDownLeft size={14} /> Tool Result <span>{r.ok ? "성공" : "실패"}</span>
                    </button>
                  </li>
                ),
              })),
            ]
              .sort((a, b) => a.seq - b.seq)
              .map((item) => item.view)}
          </ul>
        )}
      </li>
    );
  }
  return (
    <div className="ri-flow-tree" ref={root}>
      {sections
        .filter((s) => !phase || phase === s.id)
        .map((s) => {
          const b = roots.get(s.id),
            nodes = b?.children ?? [],
            id = "section:" + s.id;
          const open = nodes.length > 0 && (overrides[id] ?? s.id === defaultSection);
          return (
            <div className="ri-group" key={s.id}>
              <button aria-expanded={open} disabled={!nodes.length} onClick={() => toggle(id, open)}>
                {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                <span>
                  {s.label}
                  <small>{s.status}</small>
                </span>
              </button>
              {open && <ul>{nodes.map(branch)}</ul>}
            </div>
          );
        })}
    </div>
  );
}

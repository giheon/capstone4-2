import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Copy, Maximize2, X, ArrowDown, ArrowUp } from "lucide-react";
import { printable } from "./data";

export function Highlight({ text, query = "" }: { text: string; query?: string }) {
  if (!query.trim()) return <>{text}</>;
  const parts = [],
    haystack = text.toLowerCase(),
    needle = query.toLowerCase();
  let pos = 0,
    i = haystack.indexOf(needle);
  while (i >= 0) {
    parts.push(text.slice(pos, i), <mark key={i}>{text.slice(i, i + needle.length)}</mark>);
    pos = i + needle.length;
    i = haystack.indexOf(needle, pos);
  }
  return (
    <>
      {parts}
      {text.slice(pos)}
    </>
  );
}
function Branch({ name, value, depth, query }: { name: string; value: unknown; depth: number; query: string }) {
  if (value === null || typeof value !== "object")
    return (
      <div className="ri-leaf">
        <b>{name}</b>
        <span>
          <Highlight text={printable(value)} query={query} />
        </span>
      </div>
    );
  const entries = Object.entries(value);
  return (
    <details className="ri-branch" open={depth === 0 || undefined}>
      <summary>
        {name} <small>{Array.isArray(value) ? "[" + entries.length + "]" : "{" + entries.length + "}"}</small>
      </summary>
      <LazyBranch entries={entries} depth={depth} query={query} />
    </details>
  );
}
function LazyBranch({ entries, depth, query }: { entries: [string, unknown][]; depth: number; query: string }) {
  const host = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(depth === 0);
  useEffect(() => {
    const el = host.current?.parentElement as HTMLDetailsElement | null;
    if (!el) return;
    const toggle = () => setOpen(el.open);
    toggle();
    el.addEventListener("toggle", toggle);
    return () => el.removeEventListener("toggle", toggle);
  }, []);
  return (
    <div ref={host}>
      {open && entries.map(([k, v]) => <Branch key={k} name={k} value={v} depth={depth + 1} query={query} />)}
    </div>
  );
}
export function Reader({
  title,
  value,
  query = "",
  tree = false,
  compact = false,
}: {
  title: string;
  value: unknown;
  query?: string;
  tree?: boolean;
  compact?: boolean;
}) {
  const [expanded, setExpanded] = useState(false),
    [structured, setStructured] = useState(tree),
    [copy, setCopy] = useState("");
  const [showBody, setShowBody] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null),
    openButton = useRef<HTMLButtonElement>(null);
  const [local, setLocal] = useState(query),
    [hit, setHit] = useState(0);
  const text = printable(value);
  const object = typeof value === "object" && value !== null;
  const expandedBody = useRef<HTMLPreElement>(null);
  useEffect(() => {
    if (expanded) {
      dialog.current?.showModal();
      setLocal(query);
      setHit(0);
    }
  }, [expanded, query]);
  function close() {
    dialog.current?.close();
    setExpanded(false);
    openButton.current?.focus();
  }
  useEffect(() => {
    const marks = expandedBody.current?.querySelectorAll("mark");
    if (!marks?.length) return;
    const current = marks[((hit % marks.length) + marks.length) % marks.length];
    current.scrollIntoView({ block: "nearest" });
    current.dataset.current = "true";
    return () => {
      delete current.dataset.current;
    };
  }, [hit, local, expanded]);
  const count = local ? text.toLowerCase().split(local.toLowerCase()).length - 1 : 0;
  return (
    <section className={"ri-reader" + (compact ? " ri-raw" : "")}>
      <header>
        <h3>
          {compact ? (
            <button className="ri-raw-toggle" aria-expanded={showBody} onClick={() => setShowBody(!showBody)}>
              {showBody ? <ChevronDown size={14} /> : <ChevronRight size={14} />} {title}
            </button>
          ) : (
            title
          )}
        </h3>
        <div>
          {object && (!compact || showBody) && (
            <button onClick={() => setStructured(!structured)}>{structured ? "원문" : "트리"}</button>
          )}
          <button
            aria-label={title + " 복사"}
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(text);
                setCopy("복사됨");
              } catch {
                setCopy("복사 실패");
              }
            }}
          >
            <Copy size={14} />
            {copy}
          </button>
          <button ref={openButton} onClick={() => setExpanded(true)} aria-label={title + " 확대"}>
            <Maximize2 size={14} />
          </button>
        </div>
      </header>
      {(!compact || showBody) &&
        (structured && object ? (
          <div className="ri-code">
            <Branch name="JSON" value={value} depth={0} query={query} />
          </div>
        ) : (
          <pre className={object ? "ri-code" : "ri-code ri-prose"} tabIndex={0}>
            <Highlight text={text} query={query} />
          </pre>
        ))}
      {expanded && (
        <dialog
          ref={dialog}
          className="ri-modal"
          aria-label={title + " 원문"}
          onCancel={(e) => {
            e.preventDefault();
            close();
          }}
        >
          <header>
            <h2>{title}</h2>
            <button onClick={close} aria-label="원문 닫기">
              <X size={18} />
            </button>
          </header>
          <div className="ri-find">
            <input
              aria-label="원문에서 찾기"
              placeholder="원문에서 찾기"
              autoFocus
              value={local}
              onChange={(e) => {
                setLocal(e.target.value);
                setHit(0);
              }}
            />
            <span>{count ? (((hit % count) + count) % count) + 1 + "/" + count : "0"}</span>
            <button disabled={!count} aria-label="이전 일치" onClick={() => setHit(hit - 1)}>
              <ArrowUp size={15} />
            </button>
            <button disabled={!count} aria-label="다음 일치" onClick={() => setHit(hit + 1)}>
              <ArrowDown size={15} />
            </button>
          </div>
          <pre ref={expandedBody} tabIndex={0}>
            <Highlight text={text} query={local} />
          </pre>
        </dialog>
      )}
    </section>
  );
}
export function Disclosure({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="ri-disclosure">
      <button aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />} {label}
      </button>
      {open && children}
    </div>
  );
}

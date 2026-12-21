// The Lab's one status display. Wherever a status is shown (a card of the graph, a row of a run's summary, the head of
// a section or of a node in the document, a run in a table, an experiment in a list) it is this mark and this word,
// and one rule in lab.css colours them ("status: one mark and one word"): the element that holds a status carries
// `st-<status>`, its mark is `.ti-st`. The statuses and their words are in status.ts.
import type { ReactNode } from "react";
import { Ban, Check, ChevronsRight, CircleDashed, Database, Loader2, MessageCircleQuestion, Pause, X } from "lucide-react";
import { cx } from "../ui";
import { type LabStatus, STATUS_WORD } from "./status";

/**
 * The mark of a status. Beside its word it is decoration (`label={null}`); alone, as on a card of the graph, it is
 * the status and carries the word for whoever cannot see it.
 */
export function StatusIcon({ status, size = 13, label }: { status: LabStatus; size?: number; label?: string | null }) {
  const said = label === null ? ({ "aria-hidden": true } as const) : ({ role: "img", "aria-label": label ?? STATUS_WORD[status] } as const);
  switch (status) {
    case "running":
      return <Loader2 size={size} className="ti ti-st ti-spin" {...said} />;
    case "waiting":
      return <MessageCircleQuestion size={size} className="ti ti-st" {...said} />;
    case "paused":
      return <Pause size={size} className="ti ti-st" {...said} />;
    case "queued":
      return <CircleDashed size={size} className="ti ti-st" {...said} />;
    case "done":
      return <Check size={size} strokeWidth={3} className="ti ti-st" {...said} />;
    case "reused":
      return <Database size={size} className="ti ti-st" {...said} />;
    case "resumed":
      return <ChevronsRight size={size} className="ti ti-st" {...said} />;
    case "skipped":
      return <Ban size={size} className="ti ti-st" {...said} />;
    case "error":
      return <X size={size} strokeWidth={3} className="ti ti-st" {...said} />;
    default:
      return <span className="ti ti-st ti-idle" {...said} />;
  }
}

/** the mark and the word together: the part every table, list and heading uses. `children` replaces the word where a screen says more ("응답 대기 2", "대상 확인 필요"). */
export function StatusMark({ status, children, className, size = 13 }: { status: LabStatus; children?: ReactNode; className?: string; size?: number }) {
  return (
    <span className={cx("lab-status", `st-${status}`, className)}>
      <StatusIcon status={status} size={size} label={null} />
      {children ?? STATUS_WORD[status]}
    </span>
  );
}

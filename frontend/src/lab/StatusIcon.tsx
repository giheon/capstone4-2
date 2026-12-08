// The status glyph of the summary, the stage blocks and the run bar. The graph's cards draw their own
// (flow/nodes.tsx): they have six looks, the panels name seven statuses.
import { Check, ChevronsRight, Clock3, Database, Loader2, X } from "lucide-react";
import { STATUS_WORD, type ViewStatus } from "./runFacts";

export function StatusIcon({ status, size = 13 }: { status: ViewStatus; size?: number }) {
  const label = STATUS_WORD[status];
  switch (status) {
    case "running":
      return <Loader2 size={size} className="ti ti-spin" aria-label={label} />;
    case "waiting":
      return <Clock3 size={size} className="ti" aria-label={label} />;
    case "done":
      return <Check size={size} strokeWidth={3} className="ti" aria-label={label} />;
    case "reused":
      return <Database size={size} className="ti" aria-label={label} />;
    case "resumed":
      return <ChevronsRight size={size} className="ti" aria-label={label} />;
    case "error":
      return <X size={size} strokeWidth={3} className="ti" aria-label={label} />;
    default:
      return <span className="ti ti-idle" aria-label={label} />;
  }
}

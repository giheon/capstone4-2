import { Check, CircleAlert, CircleDashed, Pause, X } from "lucide-react";
import type { CaseSummary } from "../api/contract";
import { needsUser } from "../lib/format";
import { Spinner } from "../ui";

type Stated = Pick<CaseSummary, "status" | "stoppedAfter">;

/** a run that covered only part of the pipeline and ended there, as far as a list of cases can tell */
const ranPartly = (c: Stated): boolean => c.status === "COMPLETED" && !!c.stoppedAfter;

/**
 * The mark the work bar draws before a case's state, for anything that lists cases: a spinner while the run works,
 * an alert circle when it waits for an answer, a pause sign, a check, a dashed circle for a partial run, a cross
 * for a failure. The work bar can also identify a partial run from its detailed report.
 */
export function StatusMark({ c, partial = ranPartly(c) }: { c: Stated; partial?: boolean }) {
  if (c.status === "FAILED") return <X size={13} strokeWidth={2.5} aria-hidden="true" />;
  if (c.status === "PAUSED") return <Pause size={12} strokeWidth={2.5} aria-hidden="true" />;
  if (needsUser(c.status)) return <CircleAlert size={13} strokeWidth={2.25} aria-hidden="true" />;
  if (c.status === "COMPLETED") return partial ? <CircleDashed size={13} strokeWidth={2.25} aria-hidden="true" /> : <Check size={13} strokeWidth={2.75} aria-hidden="true" />;
  return <Spinner size={12} />;
}

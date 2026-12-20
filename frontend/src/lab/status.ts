// The Lab's status vocabulary: every status a screen can show, and the one word for each. The display is
// StatusIcon.tsx; the rule that colours it is in lab.css ("status: one mark and one word").
import type { CaseStatus } from "../api/contract";
import { needsUser } from "../lib/format";
import type { NodeStatus } from "../lib/runState";

/**
 * `idle` is "has not run" and nothing else. `waiting` is only ever waiting for a person; `paused` is a run that was
 * stopped (by someone, or by a limit); `queued` is a run that waits for its turn. `reused`: the result came from the
 * step store. `resumed`: the run continues from a checkpoint behind this point. `skipped`: left out on purpose.
 */
export type LabStatus = "idle" | "queued" | "running" | "waiting" | "paused" | "done" | "reused" | "resumed" | "skipped" | "error";

/** "대기" alone is never said: a thing waits for an answer (응답 대기) or for its turn (차례 대기) */
export const STATUS_WORD: Record<LabStatus, string> = {
  idle: "미실행",
  queued: "차례 대기",
  running: "실행 중",
  waiting: "응답 대기",
  paused: "멈춤",
  done: "완료",
  reused: "재사용",
  resumed: "이어 감",
  skipped: "건너뜀",
  error: "실패",
};

/** a run that has no status yet: said of a run, where a node says 미실행 */
export const NOT_STARTED = "시작 전";

/** a node's status as the Lab shows it: `cached` is the step store's own word for `reused` */
export function ofNode(status: NodeStatus): LabStatus {
  return status === "cached" ? "reused" : status;
}

/** the status a run's state amounts to. Its words stay the service's (`STATUS_LABEL`): they say what the run does or asks. */
export function ofCase(status: CaseStatus | null | undefined): LabStatus {
  if (!status) return "idle";
  if (status === "COMPLETED") return "done";
  if (status === "FAILED") return "error";
  if (status === "PAUSED") return "paused";
  if (status === "QUEUED") return "queued";
  return needsUser(status) ? "waiting" : "running";
}

// What the result works out from a finished case, without drawing anything (design 46 §5.2, stage 5). The report's
// summary is the review guide's: it is written once, before the review, and an edit made in the review or an audit
// recommendation applied after it does not rewrite it. So the screen counts the final state itself, by rule, from
// the final decisions, and lists what changed since the first recommendation. Nothing here judges: a treatment, its
// necessity and its grounds are the analysis' own, and a change is what the report's record says it is.
import type { CaseDetail, Decision, Report, ReportTarget, VerificationRow } from "../../api/contract";
import { METHOD_LABEL } from "../../lib/format";
import { type Patch, type Row, type Weakening, buildRows, changes, sameRanges } from "../review/model";

export type ReportRow = ReportTarget["rows"][number];

/** where a mosaic of the output comes from */
export type MaskOrigin = "required" | "recommended" | "review" | "audit" | "unlabelled";

/** one decision of the report */
export interface Entry {
  id: string;
  /** the report's own record of it: first recommended, final, what changed, by whom, the audit findings on its target */
  record: ReportRow;
  /** the judgment card it belongs to in the report; a report stored before the cards has none */
  card: ReportTarget | null;
  /** the decision as the output has it */
  final: Decision;
  /** the plan review's row for it, for the review's marks: `original` is the first recommendation, `d` the final treatment */
  row: Row;
  /** the plan kept what was first recommended for it (a decision the audit added has no first recommendation) */
  hasFirst: boolean;
  /** the final treatment is not the first recommendation, or the decision was added after it */
  changed: boolean;
  added: boolean;
  /** a mask of the first recommendation that the output does not have, or has for a shorter time */
  weak: Weakening | null;
  origin: MaskOrigin | null;
}

const scopeless = (d: Decision): ReportRow => ({
  decision: d.id,
  target: d.targetLabel,
  scope: "",
  recommended: null,
  final: d.method === "keep" ? "유지" : METHOD_LABEL[d.method],
  necessity: d.necessity ?? null,
  changes: [],
  by: [],
  audit: [],
  added: false,
});

/**
 * Every decision of the output, in the report's order (card by card). The review's rows are built from the first
 * recommendations with the final treatment laid over them as the review's edits are, so the marks, the grounds and
 * what counts as a mask taken off are the review's own rules and not a second copy of them.
 */
export function entriesOf(c: CaseDetail): Entry[] {
  const plan = c.plan;
  const report = c.report;
  if (!plan || !report) return [];
  const before = new Map((plan.recommended?.decisions ?? []).map((d) => [d.id as string, d]));
  const patches: Record<string, Patch> = {};
  const firsts = plan.decisions.map((final) => {
    const first = before.get(final.id);
    if (!first) return final;
    const original: Decision = { ...final, ...first, source: "planner", edited: false };
    const patch: Patch = {};
    if (original.method !== final.method) patch.method = final.method;
    if ((original.shape ?? "box") !== (final.shape ?? "box")) patch.shape = final.shape;
    if (!sameRanges(original.ranges, final.ranges)) patch.ranges = final.ranges;
    if (Object.keys(patch).length) patches[final.id] = patch;
    return original;
  });
  const rows = new Map(buildRows({ ...plan, decisions: firsts }, c.targets, patches).map((row) => [row.d.id, row]));
  const finals = new Map(plan.decisions.map((d) => [d.id, d]));
  const listed: { record: ReportRow; card: ReportTarget | null }[] = report.targets?.length
    ? report.targets.flatMap((card) => card.rows.map((record) => ({ record, card })))
    : plan.decisions.map((d) => ({ record: scopeless(d), card: null }));
  return listed.flatMap(({ record, card }) => {
    const final = finals.get(record.decision);
    const row = rows.get(record.decision);
    if (!final || !row) return [];
    const hasFirst = before.has(final.id);
    const added = !hasFirst && (record.added || final.source === "auditor");
    const masked = final.method !== "keep";
    const byAudit = final.source === "auditor" || record.by.includes("감사");
    const origin: MaskOrigin | null = !masked
      ? null
      : hasFirst && row.original.method === "keep"
        ? byAudit ? "audit" : "review"
        : added
          ? "audit"
          : !hasFirst && final.source === "user"
            ? "review"
            : (row.original.necessity ?? final.necessity ?? "unlabelled");
    // a report stored before the cards has no record of what changed: the difference from the first recommendation is worked out here
    const kept = card || !hasFirst ? record : { ...record, changes: changes(row.original, final) };
    const told = { ...kept, by: kept.by.map(whoWord) };
    return [{ id: final.id, record: told, card, final, row, hasFirst, changed: added || told.by.length > 0 || told.changes.length > 0, added, weak: row.weak, origin }];
  });
}

/**
 * Who changed a decision, in the glossary's words. The report records the user's edit as "사용자 검토" and its
 * history line as "검토 변경 D-1 …"; the screen calls it what the review calls it, "사용자 변경".
 */
const WHO: Record<string, string> = { "사용자 검토": "사용자 변경" };
export const whoWord = (by: string) => WHO[by] ?? by;
export const historyLine = (line: string) => (line.startsWith("검토 변경 ") ? `사용자 변경 ${line.slice("검토 변경 ".length)}` : line);
/** a mask of the report's lists that was changed after the first recommendation ends "— 사용자 검토에서 바꿈, 최종: …" */
export const measureLine = (line: string) => line.replace("— 사용자 검토에서 바꿈,", "— 사용자 변경,");

/** the state of the output, counted from the final decisions */
export interface Final {
  masks: number;
  keeps: number;
  origins: [MaskOrigin, number][];
  /** masks the analysis did not call a mere recommendation that are off or shorter in the output */
  strong: Entry[];
  /** recommended masks that are off or shorter */
  light: Entry[];
  audit: { applied: number; declined: number; open: number } | null;
  checks: Record<VerificationRow["verdict"], number>;
}

export const ORIGIN_WORD: Record<MaskOrigin, string> = {
  required: "법적으로 필요",
  recommended: "권고",
  review: "사용자가 더함",
  audit: "감사에서 더함",
  unlabelled: "필요성 기록 없음",
};
const ORIGIN_ORDER: MaskOrigin[] = ["required", "recommended", "review", "audit", "unlabelled"];

export function finalOf(entries: Entry[], c: CaseDetail, report: Report): Final {
  const masked = entries.filter((e) => e.origin !== null);
  const count = (origin: MaskOrigin) => masked.filter((e) => e.origin === origin).length;
  const origins = ORIGIN_ORDER.map((origin) => [origin, count(origin)] as [MaskOrigin, number]).filter(([, n]) => n > 0);
  const findings = c.findings;
  const checks = { pass: 0, warn: 0, fail: 0, info: 0 };
  for (const row of report.verification) checks[row.verdict] += 1;
  return {
    masks: masked.length,
    keeps: entries.length - masked.length,
    // every mask without a recorded necessity and nothing else to tell them apart by: the split says nothing
    origins: origins.length === 1 && origins[0][0] === "unlabelled" ? [] : origins,
    strong: entries.filter((e) => e.weak?.level === "strong"),
    light: entries.filter((e) => e.weak?.level === "light"),
    audit: findings.length
      ? { applied: findings.filter((f) => f.status === "applied").length, declined: findings.filter((f) => f.status === "rejected").length, open: findings.filter((f) => f.status === "open").length }
      : null,
    checks,
  };
}

/** what the first summary cannot know: how many decisions were changed after it, and how many were added */
export function sinceFirst(entries: Entry[]): { changed: number; added: number; known: boolean } {
  return { changed: entries.filter((e) => e.changed && !e.added).length, added: entries.filter((e) => e.added).length, known: entries.some((e) => e.hasFirst || e.card) };
}

/** 2026-12-19T10:35:52Z → "2026-12-19 19:35", in the reader's own time */
export function stamp(iso: string | undefined): string | null {
  const at = iso ? new Date(iso) : null;
  if (!at || Number.isNaN(at.getTime())) return null;
  const two = (n: number) => String(n).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())} ${two(at.getHours())}:${two(at.getMinutes())}`;
}

/** a long list shows this many rows until it is asked for in full; one that is only a little longer is shown whole */
export const HEAD_ROWS = 8;
export const foldsAt = (n: number) => n > HEAD_ROWS + 2;

/**
 * A decision's changes in a word each, for its line: "구간 5.0~38.0초 → 5.0~30.0초" is "구간 변경". A change of
 * treatment is drawn by the line's marks, and a shortened range is said by what it did to the mask, so neither is
 * repeated here.
 */
export function changeWords(entry: Entry): string[] {
  const words = entry.record.changes
    .map((change) => change.split(" ")[0])
    .filter((word) => word !== "처리" && !(word === "구간" && entry.weak?.kind === "narrowed"))
    .map((word) => `${word} 변경`);
  return [...new Set(words)];
}

/* ---------- the sections of the document, in the report's order ---------- */

export interface SectionLink {
  id: string;
  label: string;
  /** a state the contents carry beside the name: a check that warned or failed */
  note?: { text: string; tone: "warn" | "err" };
}

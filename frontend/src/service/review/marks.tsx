// The marks a treatment is shown with, wherever it is shown (a row, the judgment, the picture): the treatment as a
// mark and a word, and the ground tag — how necessary the analysis judged the treatment, and the provision it
// rests on, in one mark.
import { ShieldAlert } from "lucide-react";
import type { Decision } from "../../api/contract";
import { methodLabel } from "../../lib/format";
import { cx } from "../../ui";
import { NecessityTag } from "../guide";
import { isCovered } from "../media/geometry";
import { type Row, leadGround, reasonGrounds } from "./model";

/** one treatment as a mark and a word. A legally required mosaic the review took off carries the warning mark instead. */
export function TreatMark({ method, released = false }: { method: Decision["method"]; released?: boolean }) {
  return (
    <span className={cx("treat", method === "keep" ? "is-keep" : "is-mosaic", released && "is-released")}>
      {released ? <ShieldAlert size={13} className="treat-alert" aria-label="법적으로 필요한 모자이크 해제" /> : <span className="treat-mark" aria-hidden="true" />}
      {methodLabel(method)}
    </span>
  );
}

/** the treatment in a row, in the column every row keeps it in */
export function Treatment({ row }: { row: Row }) {
  return (
    <span className="treat-pair">
      {row.original.method !== row.d.method ? <span className="sr-only">사용자 변경 </span> : null}
      <TreatMark method={row.d.method} released={row.released} />
    </span>
  );
}

/** what the plan had before the user changed the treatment: struck through at the end of the name, so the marks keep their columns */
export function TreatmentWas({ row }: { row: Row }) {
  if (row.original.method === row.d.method) return null;
  return (
    <span className="lane-was">
      <span className="sr-only">{originWord(row.original)} </span>
      <s className="treat-was">{methodLabel(row.original.method)}</s>
    </span>
  );
}

/** who the plan's treatment is from: the analysis, an audit recommendation the user applied, or an earlier review */
export const originWord = (original: Pick<Decision, "source">) => (original.source === "auditor" ? "감사 반영" : original.source === "user" ? "이전 검토" : "분석 권고");

/** the necessity in one word for a row: the full wording stays for a screen reader and on hover */
function ShortNecessity({ row }: { row: Row }) {
  const necessity = row.original.method === "keep" ? null : row.original.necessity;
  if (!necessity) return <span />;
  return necessity === "required" ? (
    <span className="tag nec-required" title="법적으로 필요">
      <span className="sr-only">법적으로 </span>필요
    </span>
  ) : (
    <span className="tag nec-recommended">권고</span>
  );
}

/** a mosaic the user put on a target the plan keeps: nothing the analysis cites is its ground */
const addedByUser = (row: Row) => row.original.method === "keep" && isCovered(row.d);

/** whether a row has anything to tag its treatment with: a ground, an audit finding, the user's own addition, or at least a necessity */
export const hasGroundMark = (row: Row) => row.grounds.length > 0 || row.original.source === "auditor" || addedByUser(row) || (row.original.method !== "keep" && !!row.original.necessity);

/**
 * What the treatment rests on, where the treatment is shown. `full` (the judgment, beside the treatment the plan
 * recommends) cites the ground as the list of grounds under it writes it, and says how many more the list has; a
 * row and the picture (beside the treatment as it stands) carry the short mark.
 *
 * The tag never claims more than the analysis did. It names a ground only when the judgment's reason points to one;
 * otherwise it says how many grounds there are. A mosaic an audit recommendation added rests on that finding, and a
 * mosaic the user added on the user's own decision: neither is drawn as a legal ground, and the ground the analysis
 * kept the target on is not shown as the ground of a mosaic the user put there. Without any ground the necessity
 * alone is shown.
 */
export function GroundTag({ row, full = false }: { row: Row; full?: boolean }) {
  const first = leadGround(row.grounds);
  const necessity = row.original.method === "keep" ? null : row.original.necessity;
  if (!full && addedByUser(row)) {
    return (
      <span className="gtag is-user" title="사용자가 더한 모자이크 · 분석 권고는 유지">
        <span className="gtag-word">사용자</span>
        <span className="gtag-code">추가</span>
      </span>
    );
  }
  if (!row.grounds.length && row.original.source === "auditor") {
    return (
      <span className="gtag is-audit" title="감사 권고를 적용해 더한 처리 · 분석이 인용한 법적 근거 없음">
        <span className="gtag-word">감사</span>
        <span className="gtag-code">반영</span>
      </span>
    );
  }
  if (!row.grounds.length) return full ? <NecessityTag necessity={necessity} /> : <ShortNecessity row={row} />;
  const word = necessity === "required" ? "필요" : necessity === "recommended" ? "권고" : "근거";
  // the grounds the judgment lists under its reason, besides the one named
  const rest = reasonGrounds(row.grounds).length - 1;
  const count = `${necessity ? "근거 " : ""}${row.grounds.length}건`;
  const said = necessity === "required" ? "법적으로 필요" : necessity === "recommended" ? "권고" : row.original.method === "keep" ? "유지 근거" : "근거";
  return (
    <span className={cx("gtag", necessity ? `is-${necessity}` : "is-keep")} title={`${said} · ${row.grounds.map((g) => g.ref.label).join(" · ")}`}>
      <span className="gtag-word">{full && necessity === "required" ? "법적으로 필요" : word}</span>
      <span className="gtag-code">
        {first ? (full ? first.cite : first.short) : count}
        {first && full && rest > 0 ? <span className="gtag-more"> 외 {rest}</span> : null}
      </span>
    </span>
  );
}

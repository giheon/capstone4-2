// What the plan review works out from a case, without drawing anything (design 46 §5.1): the rows of the target
// timeline, which masks an edit takes off, and the ground a treatment is tagged with. Nothing here judges: the
// treatment, its necessity and its grounds are the analysis' own.
import type { CaseDetail, Decision, GuideCard, GuideRef, Method, Necessity, Plan, Range, ReviewGuide, Shape, Target } from "../../api/contract";
import { METHOD_LABEL, SHAPE_LABEL, rangeText } from "../../lib/format";
import { isCovered } from "../media/geometry";

export type Patch = Partial<Pick<Decision, "method" | "shape" | "ranges">>;

/** the order the review guide lists decisions in: masks before keeps, then by risk (core/workflow/nodes.py review_guide) */
export const RISK_ORDER = { high: 0, uncertain: 1, medium: 2, low: 3 } as const;
/** a target is kept or covered with the mosaic: there is no other treatment */
export const METHODS: Method[] = ["keep", "mosaic"];
export const METHOD_HINT: Record<Method, string> = {
  keep: "그대로 둡니다",
  mosaic: "알아볼 수 없는 고정 크기의 모자이크로 덮습니다",
};
export const SHAPES: Shape[] = ["ellipse", "box", "outline"];

export const CARD_NOTE: Record<GuideCard["status"], string> = {
  model: "AI가 분석 결과를 바탕으로 쓴 설명입니다. 판단은 바꾸지 않았습니다.",
  rewritten: "AI가 분석 결과를 바탕으로 쓴 설명입니다(자동 점검 뒤 한 번 고쳐 썼습니다). 판단은 바꾸지 않았습니다.",
  rule: "설명 글이 점검을 통과하지 못해 분석에 적힌 글을 그대로 옮겼습니다.",
};

/** where the preview opens: the mock's illustrated scene has a fixed good moment; a real video opens inside the riskiest decision that has a range */
export function openingTime(c: CaseDetail, duration: number): number {
  if (!c.media) return 12;
  const first = [...(c.plan?.decisions ?? [])].filter((d) => d.ranges.length > 0).sort((a, b) => RISK_ORDER[a.risk] - RISK_ORDER[b.risk] || a.id.localeCompare(b.id))[0];
  const range = first?.ranges[0];
  if (!range) return Math.min(1, duration / 3);
  return Math.min(duration, range[0] + Math.min(0.6, (range[1] - range[0]) / 2));
}

/** a moment inside a decision's first range, to look at it: a little after it starts */
export function momentOf(d: Decision, c: CaseDetail, duration: number): number | null {
  const range = d.ranges[0];
  if (!range) return null;
  return Math.min(duration, range[0] + (c.media ? Math.min(0.6, (range[1] - range[0]) / 2) : 0.6));
}

export const sameRanges = (a: Range[], b: Range[]) => a.length === b.length && a.every((r, i) => Math.abs(r[0] - b[i][0]) < 0.0005 && Math.abs(r[1] - b[i][1]) < 0.0005);

/** the parts of `before` that `after` no longer covers, in the order of `before` */
function uncovered(before: Range[], after: Range[]): Range[] {
  const out: Range[] = [];
  const sorted = [...after].sort((x, y) => x[0] - y[0]);
  for (const [s, e] of before) {
    let at = s;
    for (const [a, b] of sorted) {
      if (b <= at || a >= e) continue;
      if (a > at) out.push([at, a]);
      at = Math.max(at, b);
      if (at >= e) break;
    }
    if (at < e) out.push([at, e]);
  }
  return out;
}
const seconds = (ranges: Range[]) => ranges.reduce((n, [s, e]) => n + e - s, 0);

/**
 * A mask the plan put on that the review takes off or shortens. "strong" unless the analysis called it merely
 * recommended (rules m1/m2a); under older rules a mask has no necessity and still counts as strong. A shape change
 * or a longer range takes nothing off; a range shorter by less than about a frame is not counted.
 */
export type Weakening = {
  kind: "released" | "narrowed";
  level: "strong" | "light";
  necessity: Necessity | undefined;
  lost: number;
  /** the stretches a shortened mask no longer covers (a mask taken off has none of its own: its stretches are the decision's) */
  cut: Range[];
};
export function weakening(original: Decision, d: Decision): Weakening | null {
  if (original.method === "keep") return null;
  const level = original.necessity === "recommended" ? "light" : "strong";
  if (d.method === "keep") return { kind: "released", level, necessity: original.necessity, lost: seconds(original.ranges), cut: [] };
  const cut = uncovered(original.ranges, d.ranges);
  const lost = seconds(cut);
  return lost > 0.05 ? { kind: "narrowed", level, necessity: original.necessity, lost, cut: cut.filter(([s, e]) => e - s > 0.005) } : null;
}
/** whose mask it was, in the words the necessity tag uses */
export const maskOf = (n: Necessity | undefined) => (n === "required" ? "법적으로 필요한 모자이크" : n === "recommended" ? "권고 모자이크" : "분석이 정한 모자이크");
const KIND_LABEL: Record<Weakening["kind"], string> = { released: "해제", narrowed: "구간 축소" };
export const weakeningTitle = (w: Weakening) => `${maskOf(w.necessity)} ${KIND_LABEL[w.kind]}`;
/** "해제 2건 · 구간 축소 1건" */
export const kindCounts = (items: Weakening[]) =>
  (["released", "narrowed"] as const)
    .map((k) => [k, items.filter((w) => w.kind === k).length] as const)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${KIND_LABEL[k]} ${n}건`)
    .join(" · ");
/** one name for a group: the strongest claim every item in it shares */
export const groupMask = (items: Weakening[]) => maskOf(items.every((w) => w.necessity === items[0]?.necessity) ? items[0]?.necessity : undefined);

/* ---------- the ground a treatment is tagged with ---------- */

const CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮";
/** "1" → ① · "1~2" → ①~② (a number past ⑮ stays a number) */
const circled = (numbers: string) => numbers.replace(/\d+/g, (n) => CIRCLED[Number(n) - 1] ?? n);

/**
 * A ground's name cut down to what fits in a tag: the provision or the case number, and whose it is. Only the way
 * it is written is shortened; the whole name stays in the tag's title and in the list of grounds. `short` is the
 * mark for a row and for the picture, where a tag has a few characters; `cite` is the citation for the judgment,
 * where it stands over the list of grounds and is written as the list writes it. The forms are the ones the corpus
 * gives (core/rag/knowledge.py) and the shorter ones of the mock (`short` shown):
 *   개인정보 보호법 제17조제1항 · 개인정보 보호법 제15조(개인정보의 수집ㆍ이용) 제1~2항  → 제17조① · 제15조①~②
 *   개인정보 보호법 제2조(정의) 제1~7호 · … 제2조제1호가목                              → 제2조 1~7호 · 제2조 1호 가목
 *   대법원 2021다219116 판결요지 [1]                                                    → 2021다219116
 *   개인정보보호위원회 제2023-107-017호 별지 2.가.                                       → 제2023-107-017호
 *   이동형 영상정보처리기기 안내서 91쪽                                                  → 안내서 91쪽
 */
export function compactGround(label: string): { short: string; source: string | null; cite: string } {
  const statute = /^(.+?)\s+(제\d+조(?:의\d+)?)(?:\([^)]*\))?\s*(?:제([\d~]+)항)?\s*(?:제([\d~]+)호)?\s*(?:([가-하])목)?$/.exec(label);
  if (statute) {
    const [, law, article, para, item, sub] = statute;
    // cited in the name's own words: only the article's title in brackets is left out
    const cite = label.replace(/\s*\([^)]*\)\s*/, " ").replace(/\s+/g, " ").trim();
    return { source: law, cite, short: `${article}${para ? circled(para) : ""}${item ? ` ${item}호` : ""}${sub ? ` ${sub}목` : ""}` };
  }
  const ruling = /^(대법원|헌법재판소|\S+법원)\s+(\d{2,4}[가-힣]+\d+)(?:\s.*)?$/.exec(label);
  if (ruling) return { source: ruling[1], short: ruling[2], cite: `${ruling[1]} ${ruling[2]}` };
  const decision = /^(\S+위원회)\s+(제[\d-]+호)(?:\s.*)?$/.exec(label);
  if (decision) return { source: decision[1], short: decision[2], cite: `${decision[1]} ${decision[2]}` };
  const page = /^(?:(.+)\s)?(\S+)\s+(\d+쪽)$/.exec(label);
  if (page) return { source: page[1] ?? null, short: `${page[2]} ${page[3]}`, cite: label };
  return { source: null, short: label, cite: label };
}

export interface Ground {
  key: string;
  /** the number the guide's sentences point to it with (E1); a decision without a guide card has none */
  mark?: string;
  ref: GuideRef;
  short: string;
  source: string | null;
  /** the citation in the name's own words (the judgment's tag) */
  cite: string;
  /** the judgment's reason (판단 이유) points to it */
  cited: boolean;
}

export const cardOf = (guide: ReviewGuide | null, d: Pick<Decision, "id">): GuideCard | undefined => guide?.cards.find((g) => g.decisionIds.includes(d.id));

/**
 * The grounds a decision's treatment rests on: by authority (규범 · 해석 · 참고), within one authority the ones the
 * judgment's reason points to first, otherwise in the order listed. With a guide card they are the documents the
 * card's analyses cite; without one, the decision's own citations that are in the corpus. A document the analysis
 * set apart or cited against is not what the treatment rests on: it is left to the full list of grounds.
 */
export function groundsOf(d: Decision, card: GuideCard | undefined, guide: ReviewGuide | null): Ground[] {
  const apart = new Set(d.citations.filter((c) => c.use === "contrary" || c.use === "distinguished").map((c) => c.id));
  const cited = new Set(card?.sections.why.flatMap((line) => line.refs));
  const listed: (Ground & { order: number })[] =
    card && guide
      ? card.evidence.flatMap((id, order) => {
          const ref = guide.refs[id];
          if (!ref || (ref.evidenceId && apart.has(ref.evidenceId))) return [];
          return [{ key: id, mark: id, ref, order, cited: cited.has(id), ...compactGround(ref.label) }];
        })
      : d.citations
          .filter((c) => !c.placeholder && !apart.has(c.id))
          // without a guide there is no reason to follow: a document the decision itself cites in support is the one it points to
          .map((c, order) => ({ key: c.id, ref: { kind: "evidence" as const, label: c.label, authority: c.authority, type: c.kind, dates: c.dates }, order, cited: c.use === "supports", ...compactGround(c.label) }));
  return listed.sort((a, b) => (a.ref.authority ?? 9) - (b.ref.authority ?? 9) || Number(b.cited) - Number(a.cited) || a.order - b.order);
}

/**
 * The one ground a tag names: of the grounds the judgment's reason points to, the one of the highest authority.
 * When the reason points to none, no ground is named: a document the analysis merely has on its list (a definition
 * clause, say) is not put forward as what the treatment rests on, and the tag says how many grounds there are.
 */
export const leadGround = (grounds: Ground[]): Ground | undefined => grounds.find((g) => g.cited);

/** the grounds the judgment lists under its reason: the ones the reason points to; all of them when it points to none (nothing sets one apart) */
export function reasonGrounds(grounds: Ground[]): Ground[] {
  const cited = grounds.filter((g) => g.cited);
  return cited.length ? cited : grounds;
}

export const AUTHORITY_WORD: Record<number, string> = { 1: "규범", 2: "해석", 3: "참고" };

/* ---------- the rows of the target timeline ---------- */

export interface Row {
  /** the decision as it stands in this review (the user's edits applied) */
  d: Decision;
  /** the decision as the plan has it */
  original: Decision;
  weak: Weakening | null;
  /** a legally required mask the review took off */
  released: boolean;
  /** a legally required mask the review made shorter: off for the stretches in `weak.cut` */
  narrowed: boolean;
  /** the review guide lists something to check about it */
  check: boolean;
  /** listed under the target it belongs to (a name tag under its person) */
  child: boolean;
  card: GuideCard | undefined;
  grounds: Ground[];
}

/**
 * One row per decision: in the review guide's order (masks before keeps, then by risk, by the treatment first
 * recommended so a row stays where it is while it is edited), then every target next to the one it is on.
 */
export function buildRows(plan: Plan, targets: Target[], edits: Record<string, Patch>): Row[] {
  const guide = plan.guide?.cards.length ? plan.guide : null;
  const ordered = plan.decisions
    .map((original) => ({ original, order: [original.method === "keep" ? 1 : 0, RISK_ORDER[original.risk] ?? 2] as const }))
    .sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.original.id.localeCompare(b.original.id, undefined, { numeric: true }))
    .map(({ original }) => original);
  const rootOf = (d: Decision) => targets.find((target) => target.id === d.targetId)?.attachedTo ?? d.targetId;
  const roots = [...new Set(ordered.map(rootOf))];
  const first = new Set(guide?.first.map((line) => line.card));
  return roots.flatMap((root) =>
    ordered
      .filter((d) => rootOf(d) === root)
      .map((original, i) => {
        const d: Decision = edits[original.id] ? { ...original, ...edits[original.id], edited: true } : original;
        const weak = weakening(original, d);
        const card = cardOf(guide, d);
        const strong = weak?.level === "strong";
        return { d, original, weak, released: strong && weak?.kind === "released", narrowed: strong && weak?.kind === "narrowed", check: !!card && first.has(card.id), child: i > 0, card, grounds: groundsOf(original, card, guide) };
      }),
  );
}

/**
 * On the picture, the stretch a shortened mask no longer covers is the target kept for that time. The picture draws
 * decisions, so it is given one of its own for the stretch: the same target and part, kept, for the time cut. It is
 * never part of the plan and never sent. Its id is the decision's with a word after it, which is also how the
 * picture labels it ("D-2 구간 유지"); pressed on the picture, it chooses the decision it belongs to.
 */
const CUT_WORD = " 구간";
export const cutId = (id: string) => `${id}${CUT_WORD}`;
export const ownerOf = (id: string) => (id.endsWith(CUT_WORD) ? id.slice(0, -CUT_WORD.length) : id);
export const cutMarks = (rows: Row[]): Decision[] => rows.flatMap((r) => (r.weak?.cut.length ? [{ ...r.d, id: cutId(r.d.id), method: "keep" as const, ranges: r.weak.cut }] : []));

export type Filter = "all" | "mosaic" | "keep" | "edited" | "check";
export const FILTERS: [Filter, string][] = [["all", "전체"], ["mosaic", "모자이크"], ["keep", "유지"], ["edited", "변경됨"], ["check", "확인 필요"]];
export const passes = (row: Row, filter: Filter): boolean =>
  filter === "all" || (filter === "mosaic" && isCovered(row.d)) || (filter === "keep" && !isCovered(row.d)) || (filter === "edited" && !!row.d.edited) || (filter === "check" && row.check);

export const rangesText = (ranges: Range[]) => (ranges.length ? ranges.map(rangeText).join(", ") : "구간 없음");

/** what the review changed in a decision, field by field, in the words the controls use */
export function changes(original: Decision, d: Decision): string[] {
  const out: string[] = [];
  if (original.method !== d.method) out.push(METHOD_LABEL[d.method]);
  if (d.method !== "keep" && (original.shape ?? "box") !== (d.shape ?? "box")) out.push(`형태 ${SHAPE_LABEL[d.shape ?? "box"]}`);
  if (d.method !== "keep" && !sameRanges(original.ranges, d.ranges)) out.push(`구간 ${rangesText(d.ranges)}`);
  return out;
}

/** a face or a whole figure is named with its target, as the same person may have both (not when the target's name already says it) */
export function scopeWord(d: Pick<Decision, "scope" | "targetLabel">): string | null {
  const word = d.scope === "face" ? "얼굴" : d.scope === "body" ? "전신" : null;
  return word && !d.targetLabel.includes(word) ? word : null;
}

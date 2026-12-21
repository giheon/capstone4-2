// The ground tag (design 46, look 나): the provision a treatment rests on, short enough to sit where the treatment
// is shown. The short form is made by rule from the label the guide carries; the full label stays one hover away
// and is written out in the detail.
import type { Decision, GuideCard, GuideRef, ReviewGuide } from "../api/contract";

const CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮";

/** "개인정보 보호법 제17조제1항" → 제17조① · "… 제2조제1호가목" → 제2조 1호 가목 · "대법원 2004다16280" → 2004다16280 */
export function compactGround(label: string): { short: string; source: string | null } {
  const statute = /^(.+?)\s+(제\d+조(?:의\d+)?)(?:제(\d+)항)?(?:제(\d+)호)?(?:([가-하])목)?$/.exec(label);
  if (statute) {
    const [, law, article, para, item, sub] = statute;
    const circled = para ? (CIRCLED[Number(para) - 1] ?? `제${para}항`) : "";
    return { source: law, short: `${article}${circled}${item ? ` ${item}호` : ""}${sub ? ` ${sub}목` : ""}` };
  }
  const ruling = /^(대법원|헌법재판소|.+법원)\s+(\S+)$/.exec(label);
  if (ruling) return { source: ruling[1], short: ruling[2] };
  return { source: null, short: label };
}

export interface Ground {
  id: string;
  ref: GuideRef;
  short: string;
  source: string | null;
}

/** every ground of a judgment card, the highest authority first (the order the card lists them in otherwise) */
export function groundsOf(card: GuideCard | undefined, guide: ReviewGuide | null): Ground[] {
  if (!card || !guide) return [];
  return card.evidence
    .flatMap((id, order) => {
      const ref = guide.refs[id];
      return ref ? [{ id, ref, order, ...compactGround(ref.label) }] : [];
    })
    .sort((a, b) => (a.ref.authority ?? 9) - (b.ref.authority ?? 9) || a.order - b.order);
}

export const cardOf = (guide: ReviewGuide | null, d: Pick<Decision, "id">): GuideCard | undefined => guide?.cards.find((g) => g.decisionIds.includes(d.id));

export const AUTHORITY_WORD: Record<number, string> = { 1: "규범", 2: "해석", 3: "참고" };

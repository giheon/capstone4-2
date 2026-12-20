// Material of the design mock-ups (design 46, stage 1). The case is the mock backend's own sample, captured through
// its API at the plan review and at the result (fixtures/*.json); nothing here is sent anywhere.
import type { CaseDetail, CaseSummary, Decision, GuideCard, GuideLine, Range, Target } from "../api/contract";
import casesJson from "./fixtures/cases.json";
import resultJson from "./fixtures/result.json";
import reviewJson from "./fixtures/review.json";

export const REVIEW = reviewJson as unknown as CaseDetail;
export const RESULT = resultJson as unknown as CaseDetail;
export const CASES = casesJson as unknown as CaseSummary[];

interface Extra {
  label: string;
  target: string;
  kind: Target["kind"];
  scope: Decision["scope"];
  /** the sample decision whose judgment text is repeated */
  like: string;
  ranges: Range[];
  /** the target this one is on (a name tag on a person) */
  on?: string;
  /** the part of the illustrated scene shown in its place on a strip of stills */
  scene: string;
}

// Fifteen more targets, so a list of twenty can be looked at. Their labels are made up; their judgment text is
// the sample's, repeated, and every screen that shows them says so.
const EXTRA: Extra[] = [
  { label: "person-3 · 직원 전신", target: "syn-body-3", kind: "person", scope: "body", like: "D-1", ranges: [[49, 58]], on: "person-3", scene: "person-3" },
  { label: "person-3 왼팔 문신", target: "syn-tattoo-3", kind: "region", scope: "region", like: "D-1", ranges: [[51.7, 58.3]], on: "person-3", scene: "person-3-tattoo" },
  { label: "person-4 · 손님 얼굴", target: "person-4", kind: "person", scope: "face", like: "D-1", ranges: [[8, 21]], scene: "person-3" },
  { label: "person-4 휴대전화 화면", target: "text-4", kind: "text", scope: "text", like: "D-2", ranges: [[12, 19.5]], on: "person-4", scene: "text-1" },
  { label: "person-5 · 손님 얼굴", target: "person-5", kind: "person", scope: "face", like: "D-1", ranges: [[14, 33]], scene: "person-2" },
  { label: "person-6 · 배달 기사 얼굴", target: "person-6", kind: "person", scope: "face", like: "D-1", ranges: [[35, 39.5]], scene: "person-3" },
  { label: "person-6 조끼 글자", target: "text-6", kind: "text", scope: "text", like: "D-2", ranges: [[35, 39.5]], on: "person-6", scene: "text-1" },
  { label: "person-7 · 창밖 보행자 얼굴", target: "person-7", kind: "person", scope: "face", like: "D-3", ranges: [[22, 26]], scene: "person-2" },
  { label: "person-8 · 창밖 보행자 얼굴", target: "person-8", kind: "person", scope: "face", like: "D-3", ranges: [[43, 47]], scene: "person-3" },
  { label: "창밖 오토바이 번호판", target: "plate-2", kind: "plate", scope: "plate", like: "D-3", ranges: [[30, 32.4]], scene: "plate-1" },
  { label: "카운터 영수증 글자", target: "text-7", kind: "text", scope: "text", like: "D-2", ranges: [[60, 66]], scene: "text-1" },
  { label: "노트북 화면", target: "text-8", kind: "text", scope: "text", like: "D-3", ranges: [[0, 72]], scene: "text-2" },
  { label: "person-9 · 인터뷰 진행자 얼굴", target: "person-9", kind: "person", scope: "face", like: "D-4", ranges: [[0, 4.5], [62, 72]], scene: "person-2" },
  { label: "메뉴판", target: "text-3", kind: "text", scope: "region", like: "D-5", ranges: [[10, 30]], scene: "text-2" },
  { label: "벽면 포스터 글자", target: "text-9", kind: "text", scope: "region", like: "D-5", ranges: [[0, 72]], scene: "text-2" },
];

/** the part of the illustrated scene that stands for a target on a strip of stills (the sample's own targets are themselves) */
export const SCENE_OF: Record<string, string> = Object.fromEntries(EXTRA.map((e) => [e.target, e.scene]));

/** the sample case with twenty decisions instead of five (synthetic: for looking at the layout only) */
export function manyTargets(c: CaseDetail): CaseDetail {
  const plan = c.plan;
  const guide = plan?.guide;
  if (!plan || !guide) return c;
  const decisions = [...plan.decisions];
  const cards = [...guide.cards];
  const refs = { ...guide.refs };
  const targets = [...c.targets];
  EXTRA.forEach((extra, i) => {
    const n = plan.decisions.length + i + 1;
    const id = `D-${n}`;
    const like = plan.decisions.find((d) => d.id === extra.like) as Decision;
    const card = guide.cards.find((g) => g.decisionIds.includes(like.id)) as GuideCard;
    const swap = (ids: string[]) => ids.map((r) => (r === like.id ? id : r));
    decisions.push({ ...like, id, targetId: extra.target, targetLabel: extra.label, scope: extra.scope, ranges: extra.ranges });
    cards.push({
      ...card,
      id: `G-${n}`,
      targets: [{ id: extra.target, label: extra.label }],
      decisionIds: [id],
      sections: Object.fromEntries(Object.entries(card.sections).map(([key, lines]) => [key, (lines as GuideLine[]).map((line) => ({ ...line, refs: swap(line.refs) }))])) as unknown as GuideCard["sections"],
    });
    refs[id] = { kind: "decision", label: extra.label };
    if (!targets.some((t) => t.id === extra.target)) {
      targets.push({ id: extra.target, kind: extra.kind, label: extra.label, detail: "합성 대상", ranges: extra.ranges, cues: [], attachedTo: extra.on, tracks: [], personal: true });
    }
  });
  return { ...c, targets, plan: { ...plan, decisions, guide: { ...guide, cards, refs } } };
}

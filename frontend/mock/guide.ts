// The review guide of the mock case (design 42): judgment cards built the way the backend's explain.Material.cards()
// builds them, with sentences a model would write, and the report's sections that rest on them (report.build_targets).
// The sentences are written for the sample scenario; the numbering, grouping and report rows follow the backend rules.
import type {
  Analysis,
  Citation,
  Decision,
  Finding,
  GuideCard,
  GuideLine,
  GuideRef,
  GuideSections,
  Plan,
  Question,
  Report,
  ReportTarget,
  Requirement,
  ReviewGuide,
  Target,
} from "../src/api/contract";
import { METHOD_LABEL, SHAPE_LABEL } from "../src/lib/format";
import type { Answers } from "./scenario";

export const COLLECTED_ON = "2026-11-13";
const EMPTY: ReviewGuide["empty"] = {
  exceptions: "분석에서 반대 근거나 예외 사정을 기록하지 않았습니다.",
  residual: "분석에서 처리 범위 밖에 남는 식별 가능 단서를 기록하지 않았습니다.",
  check: "이 판단에 남은 확인 사항이 없습니다.",
};
const SCOPE_LABEL: Record<Decision["scope"], string> = { face: "얼굴", body: "전신", text: "글자", plate: "번호판", region: "영역" };
const NECESSITY_LABEL = { required: "법적으로 필요한 처리", recommended: "권고하는 처리" } as const;
const LIMIT_KIND = { uncertainty: "해소하지 못한 불확실성", assumption: "판단에 사용한 가정", other: "판단의 한계" } as const;
/** the documents' dates in the corpus, as the guide shows them */
const DATES: Record<string, string> = {
  "pipa-2-1": "시행 2026-03-17",
  "pipa-2-1-ga": "시행 2026-03-17",
  "pipa-15-1-1": "시행 2026-03-17",
  "pipa-17-1": "시행 2026-03-17",
  "std-2-9": "시행 2025-10-02",
  "pipc-pseudo-2026": "발행 2026-03-02",
};
/** the identifying cues the analyst weighed, per target */
const CUES: Record<string, string[]> = {
  "person-3": ["앞치마", "명찰 글자", "뒷모습 재등장"],
  "text-1": ["성명 추정 글자", "읽힌 값 2개"],
  "plate-1": ["번호판 높이 24px"],
  "person-2": ["정면 얼굴", "목소리"],
  "text-2": ["상호"],
};
/** a short name for each target in the case summary */
const SHORT: Record<string, string> = { "person-3": "직원 얼굴", "text-1": "명찰", "plate-1": "번호판", "person-2": "인터뷰 대상 얼굴", "text-2": "간판" };

/** what stays unresolved in the analysis: an uncertainty it could not settle, or an assumption it made */
export interface Limit {
  key: "staff" | "scope" | "consent" | "sign";
  kind: keyof typeof LIMIT_KIND;
  item: string;
  why: string;
  aboutTargets: string[];
  aboutAnalyses: string[];
}

export function limitsFor(answers: Answers, analyses: Analysis[]): Limit[] {
  const has = (id: string) => analyses.some((a) => a.id === id);
  const shown = answers.scope !== "private";
  const out: Limit[] = [];
  if (shown && has("A-1"))
    out.push({ key: "staff", kind: "assumption", item: "직원이 영상 공개에 동의하지 않았다고 보았습니다", why: "직원의 동의 여부는 영상으로 알 수 없고, 묻지 않았습니다", aboutTargets: ["person-3"], aboutAnalyses: ["A-1"] });
  if (answers.scopeAssumed)
    out.push({ key: "scope", kind: "assumption", item: "공개 범위를 불특정 다수로 보았습니다", why: "공개 범위 질문에 답하지 않았습니다", aboutTargets: [], aboutAnalyses: ["A-1", "A-2", "A-3"].filter(has) });
  if (shown && answers.consentAssumed)
    out.push({ key: "consent", kind: "assumption", item: "인터뷰 대상이 공개에 동의하지 않았다고 보았습니다", why: "공개 동의 질문에 답하지 않았거나 모른다고 답했습니다", aboutTargets: ["person-2"], aboutAnalyses: ["A-4"] });
  if (has("A-5"))
    out.push({ key: "sign", kind: "uncertainty", item: "간판의 상호가 직원을 알아보는 데 쓰일 수 있는지", why: "결합 용이성을 판단할 근거가 부족해 유지하고 보고서에 기록했습니다", aboutTargets: ["text-2"], aboutAnalyses: ["A-5"] });
  return out;
}

const ranges = (rs: [number, number][]) => rs.map(([a, b]) => `${a.toFixed(1)}~${b.toFixed(1)}초`).join(", ") || "구간 없음";
const answerText = (q: Question) => (q.status === "deferred" ? "미답" : q.answer === "unknown" ? "모름" : (q.options.find((o) => o.value === q.answer)?.label ?? q.answer ?? ""));

/** The case's analyses, decisions, answers and limits, numbered the way every card cites them (explain.Material). */
export class Material {
  readonly evidence = new Map<string, string>();
  readonly citations = new Map<string, Citation>();
  readonly questions: Question[];
  readonly limits: Map<string, Limit>;

  constructor(
    readonly plan: Plan,
    readonly analyses: Analysis[],
    readonly requirements: Requirement[],
    questions: Question[],
    limits: Limit[],
    readonly targets: Target[] = [],
  ) {
    this.questions = questions.filter((q) => q.status === "answered" || q.status === "deferred");
    this.limits = new Map(limits.map((u, i) => [`L${i + 1}`, u]));
    for (const a of analyses) for (const c of a.citations) this.number(c);
    for (const source of [...requirements, ...plan.decisions]) for (const c of source.citations) this.number(c);
  }

  private number(c: Citation): string {
    if (!this.evidence.has(c.id)) {
      const ref = `E${this.evidence.size + 1}`;
      this.evidence.set(c.id, ref);
      const { use: _use, note: _note, comparison: _comparison, ...doc } = c;
      this.citations.set(ref, doc);
    }
    return this.evidence.get(c.id) as string;
  }

  analysesOf(d: Decision): string[] {
    const ids = [...d.satisfies.flatMap((r) => this.requirements.find((x) => x.id === r)?.derivedFrom ?? []), ...(d.analysisIds ?? (d.analysisId ? [d.analysisId] : []))];
    return [...new Set(ids)].filter((id) => this.analyses.some((a) => a.id === id));
  }

  reasonOf(d: Decision): string {
    return d.rationale || [...new Set(d.satisfies.map((r) => this.requirements.find((x) => x.id === r)?.statement).filter(Boolean))].join(" / ");
  }

  label(targetId: string, fallback?: string): string {
    return this.targets.find((t) => t.id === targetId)?.label ?? fallback ?? targetId;
  }

  limitOf(key: Limit["key"]): string | undefined {
    return [...this.limits.entries()].find(([, u]) => u.key === key)?.[0];
  }

  /** masked targets one card each, in the order of the decisions; then the kept targets, grouped by the analyses, the reason and the cues */
  cards(): { id: string; kind: "mask" | "keep"; decisions: Decision[] }[] {
    const decisions = this.plan.decisions;
    const masked = [...new Set(decisions.filter((d) => d.method !== "keep").map((d) => d.targetId))];
    const cards: { id: string; kind: "mask" | "keep"; decisions: Decision[] }[] = masked.map((target) => ({ id: "", kind: "mask", decisions: decisions.filter((d) => d.targetId === target) }));
    const groups = new Map<string, Decision[]>();
    for (const d of decisions) {
      if (masked.includes(d.targetId)) continue;
      const key = JSON.stringify([this.analysesOf(d), d.rationale, d.method === "keep" ? [] : (CUES[d.targetId] ?? [])]);
      groups.set(key, [...(groups.get(key) ?? []), d]);
    }
    for (const group of groups.values()) cards.push({ id: "", kind: "keep", decisions: group });
    return cards.map((card, i) => ({ ...card, id: `G-${i + 1}` }));
  }

  /** the analyses a card rests on: those its decisions name, or else those that name its targets */
  cardAnalyses(decisions: Decision[]): string[] {
    const ids = [...new Set(decisions.flatMap((d) => this.analysesOf(d)))];
    if (ids.length) return ids;
    const targets = new Set(decisions.map((d) => d.targetId));
    return this.analyses.filter((a) => a.targets.some((t) => targets.has(t))).map((a) => a.id);
  }

  refs(): Record<string, GuideRef> {
    const out: Record<string, GuideRef> = {};
    for (const d of this.plan.decisions) out[d.id] = { kind: "decision", label: `${d.targetLabel} ${SCOPE_LABEL[d.scope] ?? d.scope} ${METHOD_LABEL[d.method] ?? d.method}` };
    for (const a of this.analyses) out[a.id] = { kind: "analysis", label: a.question };
    for (const [ref, c] of this.citations) out[ref] = { kind: "evidence", label: c.label, evidenceId: c.id, authority: c.authority, type: c.kind, ...(DATES[c.id] ? { dates: DATES[c.id] } : {}) };
    for (const q of this.questions) out[q.id] = { kind: "answer", label: `${q.prompt} → ${answerText(q)}` };
    for (const [ref, u] of this.limits) out[ref] = { kind: "limit", label: `${LIMIT_KIND[u.kind]}: ${u.item}` };
    return out;
  }
}

type Ref = string | undefined | false;
const ln = (text: string, ...refs: Ref[]): GuideLine => ({ text, refs: refs.filter((r): r is string => Boolean(r)) });
const none = (): GuideSections => ({ why: [], exceptions: [], residual: [], ifChanged: [], check: [], alternatives: [] });

/** what changing a decision means, without claiming what the audit will find */
function ifChanged(d: Decision): GuideLine {
  const scope = SCOPE_LABEL[d.scope] ?? d.scope;
  if (d.necessity === "recommended")
    return ln(`${scope} 모자이크는 법적으로 필요한 처리로 판단하지 않은 권고입니다. 풀거나 구간을 줄일지는 처리 판단의 이유를 보고 정할 수 있습니다.`, d.id);
  return ln(`${scope} 모자이크는 분석이 법적으로 필요하다고 판단한 처리입니다. 풀거나 구간을 줄이면 감사 단계에서 요건 충족을 다시 확인합니다.`, d.id);
}

const KEEP_IF_CHANGED = "분석은 이 대상을 유지로 판단했습니다. 모자이크를 추가하는 처리안은 분석에서 판단하지 않았습니다. 모자이크한 만큼 영상의 쓸모는 줄어듭니다.";

/** The sentences of one card, as the review guide's model writes them for the sample case. */
function writeCard(kind: "mask" | "keep", decisions: Decision[], m: Material, a: Answers): GuideSections {
  const s = none();
  const e = (citationId: string) => m.evidence.get(citationId);
  const q = (id: string) => (m.questions.some((x) => x.id === id) ? id : undefined);
  const L = (key: Limit["key"]) => m.limitOf(key);
  const d = decisions[0];
  const target = d.targetId;

  if (kind === "keep") {
    const ids = decisions.map((x) => x.id);
    s.ifChanged.push(ln(KEEP_IF_CHANGED, ...ids));
    if (a.scope === "private") {
      s.why.push(ln("영상을 공개하지 않는다는 사용자 답변에 따라, 분석은 이 대상을 유지로 판단했습니다.", q("Q1"), ...m.cardAnalyses(decisions)));
      s.check.push(ln("공개 범위가 바뀌면 이 처리 판단도 달라집니다. 공개하기 전에 공개 범위 질문에 다시 답하세요.", q("Q1")));
      return s;
    }
    if (target === "person-2") {
      s.why.push(ln("인터뷰 대상은 영상 공개까지 동의했다고 사용자가 답했습니다.", q("Q2"), "A-4"));
      s.why.push(ln("정보주체의 동의를 받은 경우의 수집 · 이용 조항에 따라, 분석은 얼굴을 유지로 판단했습니다.", "A-4", e("pipa-15-1-1")));
      s.exceptions.push(ln("촬영에만 동의하고 공표에는 동의하지 않은 사안의 판례가 있습니다. 이 사안은 공개 동의가 있어 그 판례와 구별됩니다.", e("2021da219116"), "A-4"));
      s.residual.push(ln("얼굴을 유지하므로 인터뷰 대상의 얼굴과 목소리가 그대로 공개됩니다.", d.id));
      if (a.captions === "yes") s.residual.push(ln("자막에 이름을 적으면 얼굴과 이름이 함께 공개됩니다.", q("Q3")));
      s.check.push(ln("동의 범위에 이 영상을 올릴 플랫폼이 들어 있는지 확인하세요. 동의가 철회되면 출력 영상을 다시 만들어야 합니다.", q("Q2")));
      return s;
    }
    if (target === "text-2") {
      s.why.push(ln("간판의 상호 \"○○커피\"는 장소 정보입니다. 분석은 상호만으로 특정 개인을 알아보기는 어렵다고 보고 유지로 판단했습니다.", "A-5", e("pipa-2-1")));
      s.residual.push(ln("간판으로 영상 속 매장이 어디인지 알려집니다.", d.id));
      s.check.push(ln("해소하지 못한 불확실성: 간판의 상호가 직원을 알아보는 데 쓰일 수 있는지 판단할 근거가 부족합니다.", L("sign")));
      s.alternatives.push(ln("상호와 명찰의 성명을 함께 보면 직원을 좁힐 수 있다는 해석도 가능합니다. 분석은 근거가 부족해 이 해석을 택하지 않았습니다.", "A-5", L("sign")));
      return s;
    }
    // a target whose legal issue the analysis did not settle: its decision stayed a keep
    s.why.push(ln("분석이 이 대상에 대한 법적 쟁점을 판단하지 못해 처리 판단이 유지로 남았습니다.", ...ids));
    s.check.push(ln("이 대상을 다룬 쟁점별 법적 분석이 없습니다. 화면에서 직접 확인하세요.", ...ids));
    return s;
  }

  for (const x of decisions) if (x.method !== "keep") s.ifChanged.push(ifChanged(x));
  if (target === "person-3") {
    s.why.push(ln("직원은 촬영이나 공개에 동의했다는 사실관계가 확인되지 않은 제3자입니다.", "A-1", L("staff")));
    if (a.scopeAssumed) s.why.push(ln("공개 범위에 대한 사용자 답변이 없어 불특정 다수에게 공개한다고 가정했고, 이 가정에서 분석은 직원의 얼굴 모자이크를 법적으로 필요한 처리로 판단했습니다.", L("scope"), "A-1", e("pipa-17-1")));
    else if (a.scope === "limited") s.why.push(ln("제한된 사람에게 공개한다는 사용자 답변이 있지만, 분석은 공유 범위가 넓어질 수 있다고 보아 직원의 얼굴 모자이크를 법적으로 필요한 처리로 판단했습니다.", q("Q1"), "A-1", e("pipa-17-1")));
    else s.why.push(ln("영상을 불특정 다수에게 공개한다는 사용자 답변에 따라, 분석은 직원의 얼굴을 알아볼 수 없게 하는 것을 법적으로 필요한 처리로 판단했습니다.", q("Q1"), "A-1", e("pipa-17-1")));
    s.why.push(ln("얼굴이 담긴 영상은 개인을 알아볼 수 있는 정보라는 것이 개인정보 정의 조항의 내용입니다.", e("pipa-2-1")));
    s.exceptions.push(ln("직원이 인터뷰의 주된 대상이 아니고 화면 뒤편에서 움직인다는 점은 판단을 달리할 사정으로 볼 여지가 있습니다. 분석은 초상권의 보호 범위에 관한 판례를 들어 공개 범위를 더 무겁게 보았습니다.", "A-1", e("2004da16280")));
    s.residual.push(ln("얼굴을 모자이크해도 앞치마와 체형 같은 외형 단서는 남습니다. 매장을 아는 사람이라면 직원을 알아볼 가능성이 있습니다.", d.id));
    s.residual.push(ln("00:49~00:58의 뒷모습 인물도 같은 처리 판단에 포함했습니다.", d.id));
    s.check.push(ln("판단에 사용한 가정: 직원이 영상 공개에 동의하지 않았다고 보았습니다. 동의를 받았다면 이 처리 판단은 달라질 수 있습니다.", L("staff")));
    if (a.scopeAssumed) s.check.push(ln("판단에 사용한 가정: 공개 범위를 불특정 다수로 보았습니다. 미답 질문에 답하면 다시 평가합니다.", L("scope"), q("Q1")));
  } else if (target === "text-1") {
    s.why.push(ln("명찰에 성명으로 보이는 글자 \"김○○ 바리스타\"가 있습니다. 성명은 그 자체로 개인을 알아볼 수 있는 정보입니다.", "A-2", e("pipa-2-1-ga")));
    s.why.push(ln("얼굴만 모자이크하면 명찰의 이름으로 직원을 알아볼 가능성이 남으므로, 분석은 글자 모자이크를 법적으로 필요한 처리로 판단했습니다.", "A-2", e("pipa-2-1")));
    s.residual.push(ln("명찰은 00:52~00:55에도 읽혔습니다. 이 구간은 처리 판단의 구간 밖입니다.", d.id));
    s.check.push(ln("명찰이 다시 보이는 00:52~00:55 구간도 모자이크가 필요한지 화면에서 확인하세요.", d.id));
  } else if (target === "plate-1") {
    s.why.push(ln("창밖 차량의 번호판은 다른 정보와 쉽게 결합하면 차량 소유자를 알아볼 수 있는 정보입니다.", "A-3", e("pipa-2-1")));
    s.why.push(ln("차량이 창밖으로 잠깐 지나가고 이 영상의 내용과 관련이 적어, 분석은 번호판 모자이크를 권고하는 처리로 판단했습니다.", "A-3", e("pipc-pseudo-2026")));
    s.residual.push(ln("번호판을 모자이크해도 차량의 색상과 차종은 그대로 남습니다.", d.id));
    s.check.push(ln("번호판은 00:40.2부터 보이지만 처리 판단의 구간은 00:41.0부터입니다. 처음 0.8초를 확인하세요.", d.id));
  } else if (target === "person-2") {
    s.why.push(ln("인터뷰 대상이 영상 공개에 동의했는지 확인되지 않았습니다.", q("Q2"), "A-4", L("consent")));
    s.why.push(ln("촬영에 동의했다고 공표에 동의한 것은 아니라는 판례에 따라, 분석은 얼굴 모자이크를 법적으로 필요한 처리로 판단했습니다.", "A-4", e("2021da219116")));
    s.exceptions.push(ln("공개 동의를 받았다면 정보주체의 동의 조항에 따라 얼굴을 유지할 근거가 생깁니다.", e("pipa-15-1-1"), "A-4"));
    s.residual.push(ln("얼굴을 모자이크해도 목소리와 말한 내용은 그대로 남습니다.", d.id));
    s.check.push(ln("판단에 사용한 가정: 인터뷰 대상이 공개에 동의하지 않았다고 보았습니다. 공개 동의 질문에 답하면 이 처리 판단을 다시 평가합니다.", L("consent"), q("Q2")));
  } else {
    s.why.push(ln(m.reasonOf(d), ...m.cardAnalyses(decisions), d.id));
  }
  return s;
}

function summaryLines(m: Material, a: Answers): GuideLine[] {
  const decisions = m.plan.decisions;
  const masks = decisions.filter((d) => d.method !== "keep");
  const names = (ds: Decision[]) => ds.map((d) => SHORT[d.targetId] ?? d.targetLabel).join(" · ");
  const required = masks.filter((d) => d.necessity === "required");
  const recommended = masks.filter((d) => d.necessity === "recommended");
  const lines = [ln(`이 영상에서 다룬 법적 쟁점은 ${m.analyses.length}건이고, 처리 판단은 ${decisions.length}건입니다.`, ...m.analyses.map((x) => x.id))];
  if (masks.length)
    lines.push(
      ln(
        `모자이크 ${masks.length}건 중 법적으로 필요한 처리는 ${required.length}건${required.length ? `(${names(required)})` : ""}, 권고하는 처리는 ${recommended.length}건${recommended.length ? `(${names(recommended)})` : ""}입니다.`,
        ...masks.map((d) => d.id),
      ),
    );
  else lines.push(ln("영상을 공개하지 않는다는 사용자 답변에 따라 모든 대상을 유지로 판단했습니다.", m.questions.some((x) => x.id === "Q1") && "Q1", ...decisions.map((d) => d.id)));
  const interviewee = decisions.find((d) => d.targetId === "person-2");
  if (interviewee && a.scope !== "private")
    lines.push(
      interviewee.method === "keep"
        ? ln("인터뷰 대상의 얼굴은 공개까지 동의했다는 사용자 답변에 따라 유지합니다.", m.questions.some((x) => x.id === "Q2") && "Q2", interviewee.id)
        : ln("인터뷰 대상의 공개 동의가 확인되지 않아 얼굴도 모자이크합니다.", interviewee.id, m.limitOf("consent")),
    );
  if (m.limits.size) lines.push(ln(`해소하지 못한 불확실성 · 판단에 사용한 가정이 ${m.limits.size}건 있습니다. 우선 확인 사항을 보세요.`, ...m.limits.keys()));
  return lines;
}

/** what to look at first, gathered from every card: each limit and open answer once, with the card it is on */
function firstChecks(cards: GuideCard[], m: Material): ReviewGuide["first"] {
  const seen = new Set<string>();
  const out: ReviewGuide["first"] = [];
  for (const card of cards)
    for (const line of card.sections.check) {
      const keys = line.refs.filter((r) => m.limits.has(r) || m.questions.some((x) => x.id === r)).sort();
      const k = keys.length ? keys : [line.text];
      if (k.every((x) => seen.has(x))) continue;
      k.forEach((x) => seen.add(x));
      out.push({ ...line, card: card.id });
    }
  for (const [ref, u] of m.limits) if (!seen.has(ref)) out.push(ln(`${LIMIT_KIND[u.kind]}: ${u.item}`, ref));
  return out;
}

/** The review guide of a plan: the cards, the case summary, what to look at first and what every id stands for. */
export function writeGuide(args: { plan: Plan; analyses: Analysis[]; requirements: Requirement[]; questions: Question[]; answers: Answers; targets: Target[] }): ReviewGuide {
  const m = new Material(args.plan, args.analyses, args.requirements, args.questions, limitsFor(args.answers, args.analyses), args.targets);
  const refs = m.refs();
  const known = (lines: GuideLine[]) => lines.map((line) => ({ ...line, refs: line.refs.filter((r) => r in refs) }));
  const cards: GuideCard[] = m.cards().map((card) => {
    const analysisIds = m.cardAnalyses(card.decisions);
    const sections = writeCard(card.kind, card.decisions, m, args.answers);
    const targets = [...new Set(card.decisions.map((d) => d.targetId))];
    return {
      id: card.id,
      kind: card.kind,
      targets: targets.map((t) => ({ id: t, label: m.label(t, card.decisions.find((d) => d.targetId === t)?.targetLabel) })),
      decisionIds: card.decisions.map((d) => d.id),
      analysisIds,
      evidence: [...new Set(analysisIds.flatMap((id) => m.analyses.find((x) => x.id === id)?.citations.map((c) => m.evidence.get(c.id) as string) ?? []))],
      cues: [...new Set(card.decisions.flatMap((d) => CUES[d.targetId] ?? []))],
      sections: Object.fromEntries(Object.entries(sections).map(([k, lines]) => [k, known(lines)])) as unknown as GuideSections,
      status: "model",
    };
  });
  return {
    version: 1,
    summary: { lines: known(summaryLines(m, args.answers)), status: "model" },
    first: firstChecks(cards, m),
    cards,
    refs,
    empty: EMPTY,
    collectedOn: COLLECTED_ON,
    basis: { analysisHash: "mock", planVersion: args.plan.version, createdAt: new Date().toISOString(), model: "Claude Sonnet 5.5", modelId: "claude-sonnet-5-5", prompt: "mock" },
    counts: { cards: cards.length, model: cards.length, rule: 0, reused: 0 },
  };
}

/** The decisions as the review guide first showed them, before the review and the audit change them. */
export function recommendedOf(plan: Plan): NonNullable<Plan["recommended"]> {
  const keys = ["id", "targetId", "targetLabel", "scope", "method", "shape", "ranges", "necessity", "satisfies", "analysisIds", "analysisId"] as const;
  return {
    planVersion: plan.version,
    decisions: plan.decisions.map((d) => Object.fromEntries(keys.filter((k) => d[k] !== undefined).map((k) => [k, structuredClone(d[k])])) as Partial<Decision>),
  };
}

/* ---------- the report's sections (report.build_targets · build_measures · build_residual · build_limits · build_audit) ---------- */

function treatmentLine(d: Partial<Decision>, necessity = true): string {
  if (d.method === "keep") return "유지";
  const line = `${SCOPE_LABEL[d.scope as Decision["scope"]] ?? d.scope} ${METHOD_LABEL[d.method as Decision["method"]] ?? d.method} · ${ranges(d.ranges ?? [])}`;
  return line + (necessity && d.necessity ? ` · ${NECESSITY_LABEL[d.necessity]}` : "");
}

function decisionRow(final: Decision, before: Partial<Decision> | undefined, edits: string[], findings: Finding[]): ReportTarget["rows"][number] {
  const changes: string[] = [];
  if (before) {
    if (before.method !== final.method) changes.push(`처리 ${METHOD_LABEL[before.method as Decision["method"]]} → ${METHOD_LABEL[final.method]}`);
    if (final.method !== "keep" && JSON.stringify(before.ranges ?? []) !== JSON.stringify(final.ranges)) changes.push(`구간 ${ranges(before.ranges ?? [])} → ${ranges(final.ranges)}`);
    if (final.method !== "keep" && before.shape !== final.shape) changes.push(`형태 ${before.shape ? SHAPE_LABEL[before.shape] : "없음"} → ${final.shape ? SHAPE_LABEL[final.shape] : "없음"}`);
  }
  const by = [edits.some((e) => e.startsWith(`검토 변경 ${final.id} `)) && "사용자 검토", final.source === "auditor" && "감사"].filter((x): x is string => Boolean(x));
  const audit = findings
    .filter((f) => f.targetId === final.targetId && (f.status === "applied" || f.status === "rejected"))
    .map((f) => `감사 ${f.id} ${f.status === "applied" ? "적용" : "위험 수용"}: ${f.title}${f.status === "rejected" && f.rejectReason ? ` (사유: ${f.rejectReason})` : ""}`);
  return {
    decision: final.id,
    target: final.targetLabel,
    scope: SCOPE_LABEL[final.scope] ?? final.scope,
    recommended: before ? treatmentLine(before) : null,
    final: treatmentLine(final, false),
    necessity: final.necessity ?? null,
    changes,
    by,
    audit,
    added: !before && final.source === "auditor",
  };
}

export function reportSections(args: {
  plan: Plan;
  analyses: Analysis[];
  requirements: Requirement[];
  questions: Question[];
  findings: Finding[];
  answers: Answers;
  edits: string[];
  targets: Target[];
  verification: Report["verification"];
}): Pick<Report, "guide" | "targets" | "measures" | "residual" | "limits" | "audit"> & { evidence: Map<string, string>; guided: boolean } {
  const { plan } = args;
  const limits = limitsFor(args.answers, args.analyses);
  const m = new Material(plan, args.analyses, args.requirements, args.questions, limits, args.targets);
  const guide = plan.guide ?? null;
  const before = new Map((plan.recommended?.decisions ?? []).map((d) => [d.id as string, d]));
  type Card = Pick<ReportTarget, "id" | "kind" | "labels" | "sections" | "status" | "evidence" | "cues" | "analyses"> & { targets: string[] };
  const cards: Card[] = guide
    ? guide.cards.map((c) => ({ id: c.id, kind: c.kind as ReportTarget["kind"], targets: c.targets.map((t) => t.id), labels: c.targets.map((t) => t.label), sections: c.sections, status: c.status, evidence: c.evidence, cues: c.cues, analyses: c.analysisIds }))
    : m.cards().map((c) => {
        const targets = [...new Set(c.decisions.map((d) => d.targetId))];
        const analyses = m.cardAnalyses(c.decisions);
        return {
          id: c.id, kind: c.kind as ReportTarget["kind"], targets, labels: targets.map((t) => m.label(t)), sections: null, status: null,
          evidence: [...new Set(analyses.flatMap((id) => m.analyses.find((x) => x.id === id)?.citations.map((x) => m.evidence.get(x.id) as string) ?? []))],
          cues: [...new Set(c.decisions.flatMap((d) => CUES[d.targetId] ?? []))], analyses,
        };
      });
  const placed = new Set(cards.flatMap((c) => c.targets));
  const extra = plan.decisions.filter((d) => !placed.has(d.targetId));
  if (extra.length)
    cards.push({ id: `G-${cards.length + 1}`, kind: "added", targets: [...new Set(extra.map((d) => d.targetId))], labels: [...new Set(extra.map((d) => d.targetLabel))], sections: null, status: null, evidence: [], cues: [], analyses: [] });
  const relied = (q: Question, analyses: string[]) => analyses.some((id) => m.analyses.find((x) => x.id === id)?.dependsOn.includes(q.factKey));
  const targets: ReportTarget[] = cards.map((card) => {
    const mine = plan.decisions.filter((d) => card.targets.includes(d.targetId));
    const { targets: _targets, ...shown } = card;
    return {
      ...shown,
      rows: mine.map((d) => decisionRow(d, before.get(d.id), args.edits, args.findings)),
      reasons: [...new Set(mine.map((d) => m.reasonOf(d)).filter(Boolean))],
      facts: m.questions
        .filter((q) => q.targets.some((t) => card.targets.includes(t)) || q.targets.length === 0)
        .map((q) => ({ id: q.id, text: `${q.prompt} → ${answerText(q)}`, relied: relied(q, card.analyses), about: q.targets.map((t) => m.label(t)) })),
    };
  });
  const masks = plan.decisions.filter((d) => d.method !== "keep");
  const measure = (d: Decision) => `${d.targetLabel} ${treatmentLine(d, false)}`;
  const residual = targets.filter((t) => t.cues.length).map((t) => `${t.labels.join(", ")}: 분석가가 고려한 식별 가능 단서 — ${t.cues.join(", ")}`);
  if (args.verification.some((v) => v.output === "실시 안 함 (이 설정에서 끔)"))
    residual.push("모자이크한 대상의 노출 검사(출력 전체 프레임)는 이 설정에서 실시하지 않았습니다. 추적 · 그룹 오류로 계획 밖 자리에 보이는 대상은 확인하지 않았습니다.");
  const status: Record<string, string> = { applied: "적용", rejected: "위험 수용" };
  return {
    guide: guide ? { summary: guide.summary, first: guide.first, refs: guide.refs, empty: guide.empty, basis: guide.basis, counts: guide.counts, collectedOn: guide.collectedOn } : null,
    targets,
    measures: masks.some((d) => d.necessity) ? { required: masks.filter((d) => d.necessity === "required").map(measure), recommended: masks.filter((d) => d.necessity === "recommended").map(measure) } : null,
    residual,
    limits: [...m.limits.entries()].map(([id, u]) => ({ id, kind: LIMIT_KIND[u.kind], item: u.item, why: u.why, about: u.aboutTargets.map((t) => m.label(t)), analyses: u.aboutAnalyses })),
    audit: args.findings.map((f) => ({ id: f.id, title: f.title, target: f.targetLabel, recommendation: f.recommendation, status: status[f.status] ?? "확인 전", ...(f.rejectReason ? { reason: f.rejectReason } : {}) })),
    evidence: m.evidence,
    guided: guide !== null,
  };
}

/** the last notice; its first sentence and its place are fixed (design 42 §6 A12) */
export function disclaimer(guided: boolean): string {
  const written = guided ? "설명 글은 AI가 분석 결과를 바탕으로 작성했으며" : "법적 분석은 AI가 작성했으며";
  return `이 보고서는 법률 자문이 아닙니다. 근거는 수집한 법령 · 판례 등 원문(수집 기준일 ${COLLECTED_ON})에 한정됩니다. ${written}, AI가 근거를 검색해 제시했다는 사실만으로 그 해석의 정확성이나 이 영상의 적법성이 보장되지 않습니다. 최종 판단과 책임은 게시하는 사람에게 있습니다.`;
}

export function citationDates(id: string): string | undefined {
  return DATES[id];
}

// API contract between the PrivFrame web app and its backend.
// M2: served by the mock in /mock (Vite plugin). M4: FastAPI implements the same shapes.
// Times are seconds on the ORIGINAL video timeline unless a field says otherwise.

export type CaseStatus =
  | "QUEUED"
  | "ANALYZING"
  | "AWAITING_IDENTITY"
  | "ANALYZING_LEGAL"
  | "AWAITING_ANSWERS"
  | "PLANNING"
  | "AWAITING_REVIEW"
  | "AUDITING"
  | "AWAITING_AUDIT_CONFIRM"
  | "RENDERING"
  | "COMPLETED"
  | "FAILED"
  /** stopped before finishing; `pauseReason` says why and the case continues from its last checkpoint */
  | "PAUSED";

/** budget = cost cap reached · user = stopped on request · restart = the server restarted mid-run */
export type PauseReason = "budget" | "user" | "restart";

export type Authority = 1 | 2 | 3;
/**
 * What a decision does to its target: it is kept, or covered with a mosaic — the only redaction, at a fixed level
 * per kind of target (there is deliberately no strength). Only what is on screen is a target.
 */
export type Method = "keep" | "mosaic";
export type Shape = "ellipse" | "box" | "outline";
export type TargetKind = "person" | "plate" | "text" | "region";
/** the part of a target a requirement or a decision is about */
export type Scope = "face" | "body" | "text" | "plate" | "region";
/** seconds, half-open `[start, end)` and aligned to frames: a target visible to the end of a 10 s video has `[0, 10]` */
export type Range = [number, number];

export interface VideoMeta {
  filename: string;
  sizeBytes: number;
  durationSec: number;
  width: number;
  height: number;
  fps: string;
  codec: string;
  audio: string;
  frameCount: number;
  sample: boolean;
}

export interface UploadInfo {
  filename: string;
  sizeBytes: number;
  durationSec?: number;
  width?: number;
  height?: number;
}

export interface CaseSummary {
  id: string;
  title: string;
  createdAt: string;
  status: CaseStatus;
  /** the video the analysis results describe (M2: always the sample scenario) */
  video: VideoMeta;
  /** what the user actually uploaded, when it differs from the analysed sample */
  upload?: UploadInfo;
  costUsd: number;
  costCapUsd: number;
  autopilot: boolean;
  forkedFrom?: string;
  /** the graph node a run of only part of the pipeline ended after: COMPLETED, but without output or report */
  stoppedAfter?: string;
  /** the Lab section experiment this case is a run of (`/lab/experiments/{id}`) */
  experimentId?: string;
}

export interface Citation {
  id: string;
  label: string;
  authority: Authority;
  kind: string;
  note?: string;
  /** true when the item stands in for a source that is not in the corpus yet */
  placeholder?: boolean;
  /** How the analysis citing it uses it. A relation between that analysis and the document, not a property of the document */
  use?: CitationUse;
  /** For a judgment or decision: how that case compares with this one */
  comparison?: Comparison;
  /** In the report's merged list: every analysis (or requirement) that used the document, and how */
  uses?: CitationUseRef[];
  /** In the report's merged list (design 42): the number the review guide cites it by, and its dates in the corpus */
  ref?: string;
  dates?: string;
}

export type CitationUse = "supports" | "contrary" | "distinguished";

export interface Comparison {
  issue?: string;
  holding?: string;
  facts?: string;
  same?: string;
  different?: string;
  quote?: string;
}

export interface CitationUseRef {
  /** the analysis (A-1) or, for a document only a requirement cites, the requirement */
  by: string;
  use: CitationUse;
  note?: string;
}

/**
 * Something the video alone cannot show, which the Legal Analyst asked and the user answered: one for each
 * answered question, and nothing else. What the video shows is in the scenes and targets, never restated here.
 * To change a fact, answer its question again (AnswersRequest).
 */
export interface Fact {
  key: string;
  label: string;
  value: string;
  valueLabel: string;
  /** the question this is the answer to */
  questionId: string;
}

export interface Target {
  id: string;
  kind: TargetKind;
  label: string;
  detail: string;
  /** when the target is on screen */
  ranges: Range[];
  cues: string[];
  attachedTo?: string;
  tracks: string[];
  personal: boolean;
  /** a text line whose value changed: every value it showed, in time order (absent when it read one way) */
  values?: TextValue[];
}

/** one value a text line showed: readings in a row that read the same */
export interface TextValue {
  text: string;
  /** seconds */
  start: number;
  end: number;
  /** how many readings */
  count: number;
  confidence: number;
}

export interface QuestionOption {
  value: string;
  label: string;
  detail?: string;
}

export interface Question {
  id: string;
  factKey: string;
  round: number;
  prompt: string;
  /** the short name of the fact asked about; an answer is filed as a fact under it */
  note?: string;
  options: QuestionOption[];
  basis: string;
  citations: Citation[];
  impact: { option: string; effect: string }[];
  status: "pending" | "answered" | "deferred" | "removed";
  answer?: string;
  removedReason?: string;
  targets: string[];
  frameAt?: number;
  /**
   * one card per group, one row per target. "intake.identity" · "intake.consent": the people check before the
   * analysis. "ask.<call>.<n>": a question the analyst asked about several targets (rules m1), answered per target
   */
  group?: string;
  /** rules m1: the question also takes an answer the user types (value "other"), up to this many characters */
  otherLimit?: number;
  /** what the user typed when the answer is "other" */
  answerText?: string;
}

/** the people check before the analysis: whom it asks, and why the others are not asked */
export interface IntakeDetail {
  asked: string[];
  others: { target: string; reason: string }[];
  how: "all" | "model" | "fallback";
}

export interface IdentityQuestion {
  id: string;
  prompt: string;
  detail: string;
  candidates: { label: string; at: number; target: string; note: string }[];
  options: QuestionOption[];
  status: "pending" | "answered";
  answer?: string;
}

export interface Analysis {
  id: string;
  question: string;
  /** "settled" is written by rules m1 only: the judgment is in `conclusion`, and "uncertain" there means an unresolved uncertainty is linked to the analysis.
   *  Absent under rules m2b (design 37): nothing is classified as uncertain */
  applicability?: "applies" | "not_applies" | "uncertain" | "settled";
  /** rules m1: the judgment on the issue in a sentence */
  conclusion?: string;
  reasoning: string;
  citations: Citation[];
  dependsOn: string[];
  targets: string[];
}

export interface Requirement {
  id: string;
  statement: string;
  targets: string[];
  ranges: Range[];
  derivedFrom: string[];
  citations: Citation[];
  /** which part of each target must be unidentifiable */
  scope: Scope;
}

/** rules r3: a target the analyst leaves as it is, and the analyses that conclusion rests on */
export interface Keep {
  target: string;
  analyses: string[];
  reason: string;
  /** rules m1: the identifying cues the analyst weighed for this target (design 42) */
  cues?: string[];
}

export interface Decision {
  id: string;
  targetId: string;
  targetLabel: string;
  scope: Scope;
  method: Method;
  shape?: Shape;
  ranges: Range[];
  satisfies: string[];
  analysisId?: string;
  rationale: string;
  citations: Citation[];
  similarCases: Citation[];
  riskIfChanged: string;
  risk: "high" | "medium" | "low" | "uncertain";
  source: "planner" | "user" | "auditor";
  edited: boolean;
  /** rules m1: whether the analysis judged this mask legally required or only recommended */
  necessity?: Necessity;
  /** rules m1: every analysis a keep rests on */
  analysisIds?: string[];
}

export type Necessity = "required" | "recommended";

export interface Plan {
  version: number;
  decisions: Decision[];
  unsatisfied: { requirementId: string; reason: string }[];
  /** design 42: the explanation a model wrote beside the decisions (profile part review.guide on a model) */
  guide?: ReviewGuide;
  /** design 42: the decisions as the review guide first showed them, for the report */
  recommended?: { planVersion: number; decisions: Partial<Decision>[] };
}

/** One sentence of the review guide and the ids it rests on (A-1 analysis, D-1 decision, E1 document, L1 limit, Q2 answer) */
export interface GuideLine {
  text: string;
  refs: string[];
}

export interface GuideSections {
  why: GuideLine[];
  exceptions: GuideLine[];
  residual: GuideLine[];
  ifChanged: GuideLine[];
  check: GuideLine[];
  alternatives: GuideLine[];
}

/** One judgment card: a masked target (its face and body decisions together), or kept targets that rest on the same grounds */
export interface GuideCard {
  id: string;
  kind: "mask" | "keep";
  targets: { id: string; label: string }[];
  decisionIds: string[];
  analysisIds: string[];
  /** the documents its analyses cite, by E-number */
  evidence: string[];
  /** the identifying cues the analyst weighed */
  cues: string[];
  sections: GuideSections;
  /** model: passed the checks · rewritten: passed after one rewrite · rule: the analyst's own words stand in */
  status: "model" | "rewritten" | "rule";
  issues?: string[];
  reused?: boolean;
}

export interface GuideRef {
  kind: "decision" | "analysis" | "evidence" | "answer" | "limit";
  label: string;
  evidenceId?: string;
  authority?: Authority;
  type?: string;
  /** e.g. "시행 2026-03-17" */
  dates?: string;
}

export interface ReviewGuide {
  version: number;
  summary: { lines: GuideLine[]; status: GuideCard["status"]; issues?: string[]; reused?: boolean };
  /** what to look at first, gathered from every card */
  first: (GuideLine & { card?: string })[];
  cards: GuideCard[];
  refs: Record<string, GuideRef>;
  /** what to show for a section a card leaves empty */
  empty: Partial<Record<keyof GuideSections, string>>;
  collectedOn: string;
  basis: { analysisHash: string; planVersion: number; createdAt: string; model: string; modelId: string; prompt: string };
  counts: { cards: number; model: number; rule: number; reused: number };
}

export interface Finding {
  id: string;
  type: "residual_identifier" | "requirement_unmet" | "over_redaction" | "inconsistency";
  severity: "high" | "medium" | "low";
  title: string;
  detail: string;
  targetId: string;
  targetLabel: string;
  ranges: Range[];
  citations: Citation[];
  recommendation: string;
  status: "open" | "applied" | "rejected";
  rejectReason?: string;
}

export interface VerificationRow {
  check: string;
  original: string;
  output: string;
  /** warn: a local defect left after one more render; the case still completes (design 41) */
  verdict: "pass" | "warn" | "fail" | "info";
  note?: string;
}

export interface ScriptRow {
  start: number;
  end: number;
  /** the scene's label */
  scene: string;
  target: string;
  treatment: string;
  basis: string;
}

export interface Report {
  finishedAt: string;
  elapsedSec: number;
  costUsd: number;
  output: { filename: string; sizeBytes: number; codec: string };
  verification: VerificationRow[];
  script: ScriptRow[];
  history: string[];
  notices: string[];
  citations: Citation[];
  /** One section per legal question the analysis answered. Absent in a report stored before the sections */
  issues?: ReportIssue[];
  /** design 42 (absent in a report stored before): the review guide's summary and ids, one section per judgment card,
   * the masks by necessity, what may still identify someone, the analyst's limits and the audit's advice */
  guide?: Pick<ReviewGuide, "summary" | "first" | "refs" | "empty" | "basis" | "counts" | "collectedOn"> | null;
  targets?: ReportTarget[];
  measures?: { required: string[]; recommended: string[] } | null;
  residual?: string[];
  limits?: { id: string; kind: string; item: string; why: string; about: string[]; analyses: string[] }[];
  audit?: { id: string; title: string; target: string; recommendation: string; status: string; reason?: string }[];
}

/** One judgment card in the report: every decision from first recommended to final, and the guide's text when there is one */
export interface ReportTarget {
  id: string;
  kind: "mask" | "keep" | "added";
  labels: string[];
  sections: GuideSections | null;
  status: GuideCard["status"] | null;
  evidence: string[];
  cues: string[];
  analyses: string[];
  rows: {
    decision: string;
    target: string;
    scope: string;
    recommended: string | null;
    final: string;
    necessity?: Necessity | null;
    changes: string[];
    by: string[];
    audit: string[];
    added: boolean;
  }[];
  reasons: string[];
  facts: { id: string; text: string; relied: boolean; about: string[] }[];
}

export interface ReportIssue {
  id: string;
  question: string;
  /** absent (null) under rules m2b */
  answer?: Analysis["applicability"] | null;
  reasoning: string;
  /** the answered questions this judgment rests on, as "질문 → 답" */
  facts: string[];
  citations: Citation[];
  /** the decisions that rest on this judgment; none when the issue explains the case without changing a decision */
  decisions: { decision: string; target: string; treatment: string }[];
  /** rules m1: the judgment in a sentence, shown in place of the answer label */
  conclusion?: string;
  /** rules m1: what stays unresolved about this judgment */
  limits?: { kind: "uncertainty" | "assumption" | "other"; item: string; why: string }[];
}

export interface Activity {
  seq: number;
  t: number;
  text: string;
  tone: "info" | "wait" | "done" | "warn";
}

export interface PerceptionSummary {
  scenes: number;
  people: number;
  plates: number;
  texts: number;
  tracks: number;
}

export interface RenderStep {
  label: string;
  state: "pending" | "running" | "done";
  detail?: string;
}

export interface Segment {
  id: string;
  start: number;
  end: number;
  label: string;
}

/** Real media of a case (real backend only; the M2 mock has none and the screens draw the illustration). */
export interface CaseMedia {
  /** H.264 MP4 of the whole video: upright, short side ≤ 640, same duration as the original */
  proxy: string;
  /** JPEG still: `?t=<seconds>&w=<pixels>` */
  frame: string;
  /** where each decision's mosaic goes (`Geometry`): GET for the current plan, POST `GeometryRequest` for an edited one */
  geometry: string;
  /** true once the analysis proxy exists */
  ready: boolean;
  /** the rendered output (same codec as the original); `?download=true` downloads it */
  output?: string;
  /** printable HTML report */
  reportHtml?: string;
}

/** [x, y, w, h] as fractions (0–1) of the upright frame, already enlarged the way the renderer enlarges it */
export type FrameBox = [number, number, number, number];

/** where one decision's mosaic goes, frame by frame */
export interface DecisionGeometry {
  shape: "ellipse" | "box";
  /** multiplies the mosaic block size (text and plates: 2.5) */
  strength: number;
  /** the ranges the renderer will actually use: a boundary within 0.5 s of where the target appears or disappears is moved onto that moment, and everything is aligned to frames */
  ranges: Range[];
  /** runs of consecutive frames: [first frame index, one box per frame] */
  runs: [number, FrameBox[]][];
}

/**
 * Preview geometry, computed by the server with the renderer's own rules. The client draws exactly this and
 * never interpolates, pads or bridges on its own, so the preview and the output cannot disagree.
 */
export interface Geometry {
  width: number;
  height: number;
  durationSec: number;
  /** start time (s) of every frame of the original: frame i is shown from frames[i] to frames[i + 1], the last one to durationSec */
  frames: number[];
  /** decision id → its geometry. Present for every decision, kept ones too (the area a mosaic would cover). */
  decisions: Record<string, DecisionGeometry>;
  /** mosaic block = the region's short side × strength / mosaicBlocks */
  mosaicBlocks: number;
}

/** what the geometry of a decision depends on */
export type GeometryDecision = Pick<Decision, "id" | "targetId" | "scope" | "method" | "shape" | "ranges">;

/** `POST /api/cases/{id}/geometry`: the geometry of a plan that is not saved yet (the review screen's edits) */
export interface GeometryRequest {
  decisions: GeometryDecision[];
}

/** `GET /api/config`: what kind of backend answers, so the screens can tell a real run from the M2 mock */
export interface BackendConfig {
  backend: "mock" | "real";
  /** the server has an example video for `sample` cases and Lab demo runs */
  sampleAvailable: boolean;
  keys?: { openrouter: boolean; anthropic: boolean; langsmith: boolean };
  running?: number;
}

export interface CaseDetail extends CaseSummary {
  facts: Fact[];
  perception: PerceptionSummary | null;
  segments: Segment[];
  targets: Target[];
  identity: IdentityQuestion | null;
  intake?: IntakeDetail | null;
  questions: Question[];
  analyses: Analysis[];
  requirements: Requirement[];
  /** rules r3 only: the targets left as they are; absent or null under other rules */
  keeps?: Keep[] | null;
  plan: Plan | null;
  findings: Finding[];
  /** set while the case waits for the audit confirmation; false once the allowed returns to the review are used up */
  canReturnToReview?: boolean;
  renderSteps: RenderStep[];
  report: Report | null;
  activity: Activity[];
  error?: string;
  /** output checks that ended with a warning; the case is complete (design 41) */
  warnings?: string[];
  media?: CaseMedia;
  pauseReason?: PauseReason;
}

/* ---------- requests ---------- */

/** JSON body of `POST /api/cases` on the M2 mock. The real backend takes `multipart/form-data` (`UploadCaseRequest`). */
export interface CreateCaseRequest {
  filename: string;
  sizeBytes: number;
  durationSec?: number;
  width?: number;
  height?: number;
  sample: boolean;
}

/** `POST /api/cases` on the real backend: form fields `file`, `sample`. The video is the only thing the user gives. */
export interface UploadCaseRequest {
  /** the video; omitted when `sample` runs the server's example video */
  file?: File;
  sample: boolean;
}

/** `POST /api/cases/{id}/resume`: a higher cap is required after a budget pause */
export interface ResumeRequest {
  costCapUsd?: number;
}

/** value may also be "unknown" (모름) or "later" (나중에) */
export interface AnswersRequest {
  /** `text` goes with value "other" on a question that has `otherLimit` */
  answers: { questionId: string; value: string; text?: string }[];
}

export interface IdentityRequest {
  questionId: string;
  value: string;
}

export interface ReviewRequest {
  decisions: Decision[];
}

export interface AuditRequest {
  resolutions: { findingId: string; action: "apply" | "reject"; reason?: string }[];
}

/* ---------- Lab: topology, run events, LLMOps ---------- */

export type NodeKind =
  | "start"
  | "end"
  | "step"
  | "subgraph"
  | "agent"
  | "model"
  | "tool"
  | "human"
  | "validator";

export type Side = "l" | "r" | "t" | "b";
export type GraphView = "main" | "perceive";

export interface GraphNodeSpec {
  id: string;
  view: GraphView;
  kind: NodeKind;
  label: string;
  sublabel?: string;
  parent?: string;
  x: number;
  y: number;
  w: number;
  h: number;
  description: string;
  reads: string[];
  writes: string[];
  model?: string;
  drill?: GraphView;
}

export interface GraphEdgeSpec {
  id: string;
  view: GraphView;
  source: string;
  target: string;
  kind: "flow" | "conditional" | "tool" | "interrupt" | "retry" | "wrap";
  label?: string;
  sourceHandle: Side;
  targetHandle: Side;
  /** for "wrap" edges: the y of the horizontal corridor between rows */
  corridorY?: number;
}

export interface GraphSpec {
  graph: string;
  version: string;
  nodes: GraphNodeSpec[];
  edges: GraphEdgeSpec[];
}

export type BudgetKey = "tool_calls" | "searches" | "question_rounds" | "retries";

export type RunEventBody =
  | {
      kind: "run.start";
      title: string;
      /** profile display name; a fork shows its override ("baseline-v2 · 분석 Gemini 3.8 Flash") */
      profile: string;
      profileId?: string;
      configHash: string;
      /** role → model label (analyst, planner, review_guide, auditor, report, vlm, vlm_person, inspect) */
      models: Record<string, string>;
      /** every pipeline part this run uses, one per catalog slot */
      components?: RunComponent[];
      costCapUsd?: number;
      forkedFrom?: string;
      checkpoint?: string;
    }
  | { kind: "run.status"; status: CaseStatus }
  | { kind: "node.start"; node: string; task: string }
  | {
      kind: "node.end";
      node: string;
      task: string;
      result: "ok" | "cached" | "error";
      costUsd: number;
      writes: string[];
    }
  | { kind: "edge"; edge: string; dir: "fwd" | "back" }
  | {
      kind: "llm";
      node: string;
      agent: string;
      model: string;
      messageId?: string;
      messagesIn?: number;
      inputSha?: string;
      stop?: string;
      tokensIn: number;
      /** input tokens served from the provider's prompt cache (billed at ~10%) */
      cachedIn: number;
      tokensOut: number;
      costUsd: number;
      ms: number;
    }
  | { kind: "tool.call"; agent: string; tool: string; call: string; args: string }
  | {
      kind: "tool.result";
      blocked?: boolean;
      agent: string;
      tool: string;
      call: string;
      ok: boolean;
      /** one line for a list */
      summary: string;
      /** the whole result; runs recorded before 2026-11-18 have only the summary */
      text?: string;
    }
  | {
      kind: "message";
      agent: string;
      role: "system" | "user" | "assistant" | "tool";
      text: string;
      call?: string;
      tool?: string;
    }
  | {
      kind: "state";
      channel: string;
      writer: string;
      summary: string;
      /** on the `reuse` channel: the stored step that was taken (`checkpoint` for a run that continues from one) */
      step?: string;
      /** on the `reuse` channel: the run the stored result or the checkpoint comes from */
      source?: string;
      /** on the `reuse` channel of a run that continues from a checkpoint: the graph node it entered at */
      entry?: string;
    }
  | {
      kind: "interrupt";
      node: string;
      id: string;
      payload: "identity" | "questions" | "review" | "audit";
      summary: string;
    }
  | { kind: "resume"; node: string; id: string; summary: string; auto: boolean }
  | { kind: "checkpoint"; id: string; step: number; next: string[] }
  | { kind: "budget"; agent: string; key: BudgetKey; used: number; limit: number }
  | { kind: "validator"; node: string; ok: boolean; issues: string[] }
  // rules m2a · m2b: option values of a question the ask tool changed so that they do not repeat (given → used)
  | { kind: "renamed"; agent: string; call: string; factKey: string; values: Record<string, string> }
  | { kind: "activity"; text: string; tone: Activity["tone"] }
  | { kind: "run.end"; status: "COMPLETED" | "FAILED" };

export type RunEvent = { seq: number; t: number } & RunEventBody;

export interface RunSummary {
  id: string;
  title: string;
  status: CaseStatus;
  profile: string;
  startedAt: string;
  elapsedSec: number;
  costUsd: number;
  llmCalls: number;
  toolCalls: number;
  questions: number;
  live: boolean;
  autopilot: boolean;
  forkedFrom?: string;
  /** the graph node a fork entered at */
  forkedAt?: string;
  /** the graph node a run of only part of the pipeline ended after */
  stoppedAfter?: string;
  source: "live" | "history";
  scenario: string;
  policyF1?: number;
  profileId?: string;
  experimentId?: string;
  /** what the run has stopped for: a person's answer of that kind, or `paused` */
  waitingFor?: RunWaiting;
  /** a run whose questions and reviews a person answers on the service screen (no automatic answers) */
  interactive?: boolean;
}

export type RunWaiting = "identity" | "questions" | "review" | "audit" | "paused";

export interface StartRunRequest {
  /** profile id; the service default profile when omitted */
  profileId?: string;
}

export interface StrategyResult {
  id: string;
  label: string;
  description: string;
  policyF1: number;
  missRate: number;
  overRate: number;
  questions: number;
  counterfactualChange: number;
  costUsd: number;
  latencySec: number;
  proposed?: boolean;
}

export interface ScenarioScore {
  id: string;
  title: string;
  scores: Record<string, number>;
}

export interface CounterfactualResult {
  id: string;
  label: string;
  expected: "change" | "invariant";
  observed: number;
  passed: boolean;
}

export interface AblationResult {
  id: string;
  label: string;
  variable: string;
  deltaF1: number;
  deltaQuestions: number;
  deltaCost: number;
  note: string;
}

export interface ExperimentReport {
  id: string;
  title: string;
  dataset: string;
  repetitions: number;
  createdAt: string;
  gate: { metric: string; threshold: string; value: string; passed: boolean }[];
  strategies: StrategyResult[];
  scenarios: ScenarioScore[];
  counterfactuals: CounterfactualResult[];
  ablations: AblationResult[];
}

/* ---------- Lab: pipeline catalog and profiles (configs/pipeline) ---------- */

/** api = an external API · local = a model run here · builtin = code path · option = a setting */
export type AdapterKind = "api" | "local" | "builtin" | "option";
export type Capability = "tools" | "json" | "image" | "video";
export type ModelTier = "frontier" | "efficient";

export interface CatalogAdapter {
  id: string;
  label: string;
  kind: AdapterKind;
  /** what `ref` means for this adapter */
  ref: string;
  example?: string;
  lookup?: "openrouter";
  /** false for code paths and settings: new ones need code, not a catalog entry */
  addable: boolean;
}

export interface CatalogCandidate {
  id: string;
  label: string;
  short?: string;
  adapter: string;
  ref?: string;
  sourcePath?: string;
  license?: string;
  /** USD per 1M tokens */
  price?: { in: number; out: number };
  caps?: Capability[];
  tier?: ModelTier;
  lawirko?: number;
  status?: "planned";
  note?: string;
  source: "file" | "lab";
  addedAt?: string;
}

export interface CatalogSlot {
  id: string;
  stage: string;
  label: string;
  usedBy: string[];
  adapters: string[];
  requires: Capability[];
  default: string;
  candidates: CatalogCandidate[];
  /** "when-changed": the part enters the profile hash only when it is not at its default (design 41) */
  hash?: "when-changed";
  /** Original default when the selectable default later changed. */
  hashBaseline?: string;
}

export interface CatalogStage {
  id: string;
  label: string;
  description: string;
  slots: CatalogSlot[];
}

export interface CatalogParam {
  id: string;
  stage: string;
  label: string;
  unit: string;
  default: number;
  min: number;
  max: number;
  step: number;
}

export interface Catalog {
  /** repository-relative path of the catalog file */
  path: string;
  modifiedAt: string;
  adapters: CatalogAdapter[];
  stages: CatalogStage[];
  params: CatalogParam[];
}

export interface AddCandidateRequest {
  slot: string;
  adapter: string;
  ref: string;
  label: string;
  license?: string;
  price?: { in: number; out: number };
  caps?: Capability[];
  tier?: ModelTier;
  note?: string;
}

/** model facts read from OpenRouter's public model list */
export interface CandidateLookup {
  ref: string;
  label: string;
  price: { in: number; out: number };
  caps: Capability[];
  tier: ModelTier;
  contextLength?: number;
}

export interface RunComponent {
  slot: string;
  stage: string;
  slotLabel: string;
  candidate: string;
  label: string;
  short: string;
  kind: AdapterKind;
  tier?: ModelTier;
  usedBy: string[];
}

export interface ProfileSpec {
  id: string;
  name: string;
  description: string;
  base?: string;
  /** slot id → candidate id */
  selections: Record<string, string>;
  /** param id → value */
  params: Record<string, number>;
}

export interface ProfileIssue {
  level: "error" | "warn" | "info";
  slot?: string;
  text: string;
}

export interface ProfileEstimate {
  /** simulated cost of the sample case (72 s) */
  costUsd: number;
  apiParts: number;
  localParts: number;
}

/** where the service uses a profile: the one every upload runs with */
export type ServiceTarget = "default";

export interface ProfileCheck {
  configHash: string;
  issues: ProfileIssue[];
  estimate: ProfileEstimate;
  components: RunComponent[];
}

export interface ProfileSummary extends ProfileSpec, ProfileCheck {
  path: string;
  source: "file" | "lab";
  updatedAt: string;
  /** where the service uses this profile */
  service: ServiceTarget[];
  gate: "passed" | "failed" | "not_run";
  lastExperiment?: { id: string; createdAt: string; policyF1: number; costUsd: number; passed: boolean };
}

/* ---------- Lab: experiments computed from runs ---------- */

export interface GateRow {
  metric: string;
  threshold: string;
  value: string;
  passed: boolean;
}

export interface ProfileMetrics {
  profileId: string;
  name: string;
  configHash: string;
  runs: number;
  policyF1: number;
  missRate: number;
  overRate: number;
  rangeErrors: number;
  requirementRecall: number;
  requirementPrecision: number;
  citationValidity: number;
  questions: number;
  toolCalls: number;
  coverageWarnings: number;
  costUsd: number;
  latencySec: number;
  gate: GateRow[];
  passed: boolean;
}

export interface DecisionDiff {
  profileId: string;
  target: string;
  expected: "모자이크" | "유지";
  actual: "모자이크" | "유지";
  kind: "omission" | "over" | "range";
  cause: string;
}

export interface ExperimentSummary {
  id: string;
  title: string;
  kind: "computed" | "example";
  createdAt: string;
  dataset: string;
  profiles: string[];
  runs: number;
  passed?: Record<string, boolean>;
}

export interface ComputedExperiment {
  kind: "computed";
  id: string;
  title: string;
  createdAt: string;
  dataset: string;
  scenarios: { id: string; title: string; executed: boolean }[];
  repetitions: number;
  baseline: string;
  metrics: ProfileMetrics[];
  diffs: DecisionDiff[];
  runs: RunSummary[];
  /** how the M2 mock turns profile choices into behaviour, shown next to the numbers */
  rules: string[];
}

export type ExperimentDetail = ComputedExperiment | ({ kind: "example" } & ExperimentReport);

export interface StartExperimentRequest {
  profiles: string[];
  baseline: string;
  dataset: string;
  repetitions: number;
  title?: string;
}

export interface LabSettings {
  speed: number;
}

// What each node of the pipeline took in and gave out, in full, from the case's own results (`GET /api/cases/{id}`):
// the scenes and targets a video was read into, the facts and questions of the legal analysis, the requirements,
// the plan's decisions, the audit's findings, the output and its verification. Nothing here is cut or clamped —
// text wraps, lists are lists, and a table's cells grow with what they hold.
import { createContext, type ReactNode, useContext, useState } from "react";
import type { CaseDetail, Citation, Decision, Finding, Keep, Question, Range, Requirement, Target } from "../api/contract";
import { METHOD_LABEL, SHAPE_LABEL, bytes, duration, methodLabel, rangeText, timecode } from "../lib/format";
import { CitationList, FactOrigin, RiskTag, SeverityTag, cx } from "../ui";

/* ---------- small pieces of the document ---------- */

export const StageGroupHeading = createContext<"h4" | "h6">("h6");

/** a labelled group inside a node's input, output or process */
export function Group({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  const Heading = useContext(StageGroupHeading);
  return (
    <div className="doc-group">
      <Heading className="doc-group-title">
        {title}
        {note ? <span className="doc-group-note">{note}</span> : null}
      </Heading>
      {children}
    </div>
  );
}

/** key–value pairs as a definition table */
export function Defs({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="doc-defs">
      {rows.map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** lines of a long text shown before it is unfolded */
const FOLD_HEAD = 12;
/** a single item longer than this starts folded: it opens in place, whole */
const FOLD_LINES = 40;
const FOLD_CHARS = 4000;

/**
 * A text of the run, whole. Only a very long one (a system prompt, a tool result of dozens of lines) starts folded:
 * its first lines and a control that unfolds the rest where it stands. Folded text is not rendered at all, so
 * nothing is ever clipped.
 */
export function Whole({ text, mono, folded, label = "전체 보기" }: { text: string; mono?: boolean; folded?: boolean; label?: string }) {
  const [open, setOpen] = useState(false);
  const lines = text.split("\n");
  const head = lines.slice(0, FOLD_HEAD).join("\n").slice(0, 900);
  // an item that is always long (a system prompt) folds whenever it is more than its first lines
  const long = folded ? head !== text : lines.length > FOLD_LINES || text.length > FOLD_CHARS;
  const shown = !long || open ? text : head;
  return (
    <div className="doc-whole">
      <pre className={cx("doc-text", mono && "mono")}>{shown}</pre>
      {long ? (
        <button type="button" className="link-button doc-fold" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "접기" : `${label} (${lines.length.toLocaleString()}줄 · ${text.length.toLocaleString()}자)`}
        </button>
      ) : null}
    </div>
  );
}

/**
 * A JSON value laid out to be read: an object as name–value rows, a list of objects as numbered entries, a list of
 * plain values on one line, text as wrapping text. Nothing is cut and nothing folds: it is as long as the value.
 */
export function Structured({ value }: { value: unknown }): ReactNode {
  if (value === null || value === undefined || value === "") return <span className="doc-none">없음</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="doc-none">없음</span>;
    if (value.every((v) => v === null || typeof v !== "object")) return <span className="st-text">{value.map((v) => String(v)).join(", ")}</span>;
    return (
      <ol className="st-list">
        {value.map((item, index) => (
          <li key={index}>
            <Structured value={item} />
          </li>
        ))}
      </ol>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return <span className="doc-none">없음</span>;
    return (
      <dl className="st-kv">
        {entries.map(([name, item]) => (
          <div key={name} className={nested(item) ? "is-under" : undefined}>
            <dt className="mono">{name}</dt>
            <dd>
              <Structured value={item} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span className="st-text">{String(value)}</span>;
}

/** a value with rows of its own: it reads better under its name than squeezed beside it */
function nested(value: unknown): boolean {
  if (Array.isArray(value)) return value.some((v) => v !== null && typeof v === "object");
  return value !== null && typeof value === "object" && Object.keys(value).length > 0;
}

/** the value of a JSON text, or undefined when the text is not JSON (an argument line cut by an older run) */
export function parsedJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/* ---------- words ---------- */

const KIND_WORD: Record<string, string> = {
  person: "사람",
  plate: "번호판",
  text: "글자",
  region: "영역",
};
const SCOPE_WORD: Record<string, string> = {
  face: "얼굴",
  body: "전신",
  text: "글자",
  plate: "번호판",
  region: "영역",
};
const APPLIES_WORD: Record<string, string> = {
  applies: "적용됨",
  not_applies: "적용 안 됨",
  uncertain: "불확실",
  settled: "판단함",
};
const QUESTION_WORD: Record<Question["status"], string> = {
  pending: "답을 기다림",
  answered: "답함",
  deferred: "나중에 답하기로 함",
  removed: "묻지 않음",
};
const FINDING_WORD: Record<Finding["type"], string> = {
  residual_identifier: "남은 식별 단서",
  requirement_unmet: "요건 미충족",
  over_redaction: "과잉 처리",
  inconsistency: "불일치",
};
const FINDING_STATUS: Record<Finding["status"], string> = {
  open: "확인 전",
  applied: "권고 적용",
  rejected: "거부 (위험 수용)",
};
const SOURCE_WORD: Record<Decision["source"], string> = {
  planner: "계획",
  user: "사용자",
  auditor: "감사",
};
const VERDICT_WORD: Record<string, string> = {
  pass: "통과",
  warn: "경고",
  fail: "실패",
  info: "참고",
};

/** a word of the vocabulary above, or the stored value when a run recorded one this screen does not know */
const word = (words: Record<string, string>, value: string) => words[value] ?? value;

/** when a target is on screen, or a decision applies; some (a file's tags) have no time range at all */
function Ranges({ list, lead = "" }: { list: Range[]; lead?: string }) {
  return list.length ? (
    <span className="mono num">
      {lead}
      {list.map(rangeText).join(", ")}
    </span>
  ) : (
    <span className="muted">{lead}구간 없음</span>
  );
}

function Ids({ ids }: { ids: string[] }) {
  return ids.length ? <span className="mono">{ids.join(", ")}</span> : <span className="muted">없음</span>;
}

function Cites({ items }: { items: Citation[] }) {
  return items.length ? <CitationList items={items} /> : null;
}

/** the label of the option a question was answered with */
function answerOf(q: { options: { value: string; label: string }[]; answer?: string }): string {
  if (q.answer === undefined) return "";
  if (q.answer === "unknown") return "모름";
  if (q.answer === "later") return "나중에";
  return q.options.find((o) => o.value === q.answer)?.label ?? q.answer;
}

/* ---------- lists ---------- */

function TargetTable({ targets }: { targets: Target[] }) {
  return (
    <table className="doc-table">
      <thead>
        <tr>
          <th scope="col">대상</th>
          <th scope="col">종류</th>
          <th scope="col">무엇인가</th>
          <th scope="col">화면에 있는 구간</th>
        </tr>
      </thead>
      <tbody>
        {targets.map((t) => (
          <tr key={t.id}>
            <th scope="row">
              <span className="mono">{t.id}</span>
              <br />
              {t.label}
            </th>
            <td>{word(KIND_WORD, t.kind)}</td>
            <td>
              {t.detail}
              {t.cues.length ? <span className="doc-sub">알아볼 단서: {t.cues.join(" · ")}</span> : null}
              {t.attachedTo ? (
                <span className="doc-sub">
                  <span className="mono">{t.attachedTo}</span>에 붙어 있음
                </span>
              ) : null}
            </td>
            <td>
              <Ranges list={t.ranges} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RequirementList({ items }: { items: Requirement[] }) {
  return (
    <ol className="doc-items">
      {items.map((r) => (
        <li key={r.id} data-item={r.id}>
          <p className="doc-item-head">
            <span className="mono doc-id">{r.id}</span>
            <span className="doc-statement">{r.statement}</span>
          </p>
          <Defs
            rows={[
              ["대상", <Ids key="t" ids={r.targets} />],
              ["범위", word(SCOPE_WORD, r.scope)],
              ["구간", <Ranges key="r" list={r.ranges} />],
              ["나온 분석", <Ids key="d" ids={r.derivedFrom} />],
            ]}
          />
          <Cites items={r.citations} />
        </li>
      ))}
    </ol>
  );
}

function KeepList({ items }: { items: Keep[] }) {
  return (
    <ol className="doc-items">
      {items.map((k) => (
        <li key={k.target} data-item={k.target}>
          <p className="doc-item-head">
            <span className="mono doc-id">{k.target}</span>
            <span className="doc-statement">{k.reason}</span>
          </p>
          <Defs rows={[["기대는 분석", <Ids key="a" ids={k.analyses} />]]} />
        </li>
      ))}
    </ol>
  );
}

function QuestionList({ items }: { items: Question[] }) {
  return (
    <ol className="doc-items">
      {items.map((q) => (
        <li key={q.id} data-item={q.id}>
          <p className="doc-item-head">
            <span className="mono doc-id">{q.id}</span>
            <span className="doc-statement">{q.prompt}</span>
          </p>
          <Defs
            rows={[
              [
                "상태",
                q.status === "answered"
                  ? `${QUESTION_WORD.answered}: ${answerOf(q)}`
                  : q.status === "removed" && q.removedReason
                    ? `${QUESTION_WORD.removed} — ${q.removedReason}`
                    : QUESTION_WORD[q.status],
              ],
              ["라운드", String(q.round)],
              ["선택지", q.options.map((o) => o.label).join(" / ")],
              ["묻는 까닭", q.basis],
              ...(q.impact.length ? ([["답에 따라", <ImpactList key="i" q={q} />]] as [string, ReactNode][]) : []),
              ["대상", <Ids key="t" ids={q.targets} />],
            ]}
          />
          <Cites items={q.citations} />
        </li>
      ))}
    </ol>
  );
}

function ImpactList({ q }: { q: Question }) {
  return (
    <ul className="doc-plain">
      {q.impact.map((i) => (
        <li key={i.option}>
          {q.options.find((o) => o.value === i.option)?.label ?? i.option} → {i.effect}
        </li>
      ))}
    </ul>
  );
}

function DecisionTable({ decisions }: { decisions: Decision[] }) {
  return (
    <table className="doc-table">
      <thead>
        <tr>
          <th scope="col">결정</th>
          <th scope="col">대상 · 범위</th>
          <th scope="col">처리</th>
          <th scope="col">구간</th>
          <th scope="col">충족 요건</th>
          <th scope="col">까닭과 근거</th>
        </tr>
      </thead>
      <tbody>
        {decisions.map((d) => (
          <tr key={d.id} data-item={d.id}>
            <th scope="row" className="mono">
              {d.id}
            </th>
            <td>
              {d.targetLabel}
              <span className="doc-sub">
                <span className="mono">{d.targetId}</span> · {word(SCOPE_WORD, d.scope)}
              </span>
            </td>
            <td>
              <strong className={cx("doc-method", d.method in METHOD_LABEL && `is-${d.method}`)}>{methodLabel(d.method)}</strong>
              {d.shape ? <span className="doc-sub">{SHAPE_LABEL[d.shape] ?? d.shape}</span> : null}
              {d.edited || d.source !== "planner" ? <span className="doc-sub">{SOURCE_WORD[d.source] ?? d.source}이 고침</span> : null}
            </td>
            <td>
              <Ranges list={d.ranges} />
            </td>
            <td>
              <Ids ids={d.satisfies} />
            </td>
            <td>
              {d.rationale}
              <Cites items={d.citations} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FindingList({ items }: { items: Finding[] }) {
  return (
    <ol className="doc-items">
      {items.map((f) => (
        <li key={f.id} data-item={f.id}>
          <p className="doc-item-head">
            <span className="mono doc-id">{f.id}</span>
            <SeverityTag severity={f.severity} />
            <span className="doc-statement">{f.title}</span>
          </p>
          <p className="doc-para">{f.detail}</p>
          <Defs
            rows={[
              ["종류", FINDING_WORD[f.type] ?? f.type],
              ["대상", `${f.targetLabel} (${f.targetId})`],
              ["구간", <Ranges key="r" list={f.ranges} />],
              ["권고", f.recommendation],
              ["처리", f.status === "rejected" && f.rejectReason ? `${FINDING_STATUS.rejected} — ${f.rejectReason}` : (FINDING_STATUS[f.status] ?? f.status)],
            ]}
          />
          <Cites items={f.citations} />
        </li>
      ))}
    </ol>
  );
}

/* ---------- what a node took in ---------- */

/** the structured input of a node, or null when the case has nothing for it */
export function stageInput(nodeId: string, c: CaseDetail): ReactNode {
  switch (nodeId) {
    case "ingest": {
      const file = c.upload ?? c.video;
      return (
        <Group title="올린 파일">
          <Defs
            rows={[
              [
                "파일",
                <span key="f" className="mono">
                  {file.filename}
                </span>,
              ],
              ["크기", bytes(file.sizeBytes)],
            ]}
          />
        </Group>
      );
    }
    case "await_identity":
      return c.identity ? (
        <Group title="물은 것">
          <p className="doc-statement">{c.identity.prompt}</p>
          <p className="doc-para">{c.identity.detail}</p>
          <Defs
            rows={[
              [
                "후보",
                <ul key="c" className="doc-plain">
                  {c.identity.candidates.map((cand) => (
                    <li key={`${cand.target}-${cand.at}`}>
                      {cand.label} · {timecode(cand.at)} · <span className="mono">{cand.target}</span> — {cand.note}
                    </li>
                  ))}
                </ul>,
              ],
              ["선택지", c.identity.options.map((o) => o.label).join(" / ")],
            ]}
          />
        </Group>
      ) : null;
    case "legal_analyst":
      // what it starts from is the video as it was read; the facts come later, from the answers it asks for
      return c.targets.length ? (
        <Group title="영상에서 찾은 대상" note={`${c.targets.length}개`}>
          <ul className="doc-plain">
            {c.targets.map((t) => (
              <li key={t.id}>
                <span className="mono">{t.id}</span> {t.label} · {word(KIND_WORD, t.kind)} · <Ranges list={t.ranges} />
              </li>
            ))}
          </ul>
        </Group>
      ) : null;
    case "await_answers": {
      const asked = c.questions.filter((q) => q.status !== "removed");
      return asked.length ? (
        <Group title="물은 질문" note={`${asked.length}건`}>
          <ol className="doc-items">
            {asked.map((q) => (
              <li key={q.id}>
                <p className="doc-item-head">
                  <span className="mono doc-id">{q.id}</span>
                  <span className="doc-statement">{q.prompt}</span>
                </p>
                <Defs rows={[["선택지", q.options.map((o) => o.label).join(" / ")]]} />
              </li>
            ))}
          </ol>
        </Group>
      ) : null;
    }
    case "plan":
      return c.requirements.length ? (
        <Group title="보호 요건" note={`${c.requirements.length}건`}>
          <RequirementList items={c.requirements} />
        </Group>
      ) : null;
    case "review_guide":
    case "await_review":
    case "auditor":
      return c.plan ? (
        <Group title="계획" note={`v${c.plan.version}`}>
          <ul className="doc-plain">
            {c.plan.decisions.map((d) => (
              <li key={d.id}>
                <span className="mono">{d.id}</span> {d.targetLabel} · {word(SCOPE_WORD, d.scope)} — {methodLabel(d.method)}
                {d.ranges.length ? <Ranges list={d.ranges} lead=" · " /> : null}
              </li>
            ))}
          </ul>
        </Group>
      ) : null;
    case "await_audit_confirm":
      return c.findings.length ? (
        <Group title="확인을 구한 발견" note={`${c.findings.length}건`}>
          <ul className="doc-plain">
            {c.findings.map((f) => (
              <li key={f.id}>
                <span className="mono">{f.id}</span> {f.title} — {f.recommendation}
              </li>
            ))}
          </ul>
        </Group>
      ) : null;
    case "render_original":
      return c.plan ? (
        <Group title="입힐 처리">
          <ul className="doc-plain">
            {c.plan.decisions
              .filter((d) => d.method !== "keep")
              .map((d) => (
                <li key={d.id}>
                  <span className="mono">{d.id}</span> {d.targetLabel} · {word(SCOPE_WORD, d.scope)} — {methodLabel(d.method)}
                  {d.ranges.length ? <Ranges list={d.ranges} lead=" · " /> : null}
                </li>
              ))}
            {c.plan.decisions.every((d) => d.method === "keep") ? <li className="muted">가릴 대상이 없습니다 (모두 유지).</li> : null}
          </ul>
        </Group>
      ) : null;
    default:
      return null;
  }
}

/* ---------- what a node gave out ---------- */

/** the structured output of a node, or null when the case has nothing for it */
export function stageOutput(nodeId: string, c: CaseDetail, review: "waiting" | "submitted" | "unknown"): ReactNode {
  switch (nodeId) {
    case "ingest":
      return (
        <Group title="원본 영상">
          <Defs
            rows={[
              ["길이", duration(c.video.durationSec * 1000)],
              [
                "해상도",
                <span key="r" className="num">
                  {c.video.width}×{c.video.height}
                </span>,
              ],
              [
                "프레임",
                <span key="f" className="num">
                  {c.video.frameCount.toLocaleString()}프레임 · {c.video.fps} fps
                </span>,
              ],
              ["코덱", c.video.codec],
              ["오디오", c.video.audio],
            ]}
          />
        </Group>
      );
    case "perceive":
      if (!c.perception && !c.segments.length && !c.targets.length) return null;
      return (
        <>
          {c.perception ? (
            <Group title="찾은 것">
              <Defs
                rows={[
                  ["장면", `${c.perception.scenes}개`],
                  ["사람", `${c.perception.people}명`],
                  ["번호판", `${c.perception.plates}개`],
                  ["글자", `${c.perception.texts}곳`],
                  ["추적한 트랙", `${c.perception.tracks}개`],
                ]}
              />
            </Group>
          ) : null}
          {c.segments.length ? (
            <Group title="장면" note={`${c.segments.length}개`}>
              <ol className="doc-plain">
                {c.segments.map((s) => (
                  <li key={s.id}>
                    <span className="mono">{s.id}</span> <span className="mono num">{rangeText([s.start, s.end])}</span> {s.label}
                  </li>
                ))}
              </ol>
            </Group>
          ) : null}
          {c.targets.length ? (
            <Group title="대상" note={`${c.targets.length}개`}>
              <TargetTable targets={c.targets} />
            </Group>
          ) : null}
        </>
      );
    case "await_identity":
      return c.identity?.status === "answered" ? (
        <Group title="받은 답">
          <p className="doc-statement">{answerOf(c.identity)}</p>
        </Group>
      ) : null;
    case "legal_analyst":
      if (!c.questions.length && !c.analyses.length && !c.requirements.length && !c.keeps?.length) return null;
      return (
        <>
          {c.questions.length ? (
            <Group title="질문" note={`${c.questions.length}건`}>
              <QuestionList items={c.questions} />
            </Group>
          ) : null}
          {c.analyses.length ? (
            <Group title="분석" note={`${c.analyses.length}건`}>
              <ol className="doc-items">
                {c.analyses.map((a) => (
                  <li key={a.id} data-item={a.id}>
                    <p className="doc-item-head">
                      <span className="mono doc-id">{a.id}</span>
                      {a.applicability ? <span className={cx("tag", `applies-${a.applicability}`)}>{word(APPLIES_WORD, a.applicability)}</span> : null}
                      <span className="doc-statement">{a.question}</span>
                    </p>
                    <p className="doc-para">{a.reasoning}</p>
                    <Defs
                      rows={[
                        ["대상", <Ids key="t" ids={a.targets} />],
                        ["기대는 사실", <Ids key="d" ids={a.dependsOn} />],
                      ]}
                    />
                    <Cites items={a.citations} />
                  </li>
                ))}
              </ol>
            </Group>
          ) : null}
          {c.requirements.length ? (
            <Group title="보호 요건" note={`${c.requirements.length}건`}>
              <RequirementList items={c.requirements} />
            </Group>
          ) : null}
          {c.keeps?.length ? (
            <Group title="유지" note={`${c.keeps.length}건`}>
              <KeepList items={c.keeps} />
            </Group>
          ) : null}
        </>
      );
    case "await_answers": {
      const answered = c.questions.filter((q) => q.status === "answered" || q.status === "deferred");
      if (!answered.length && !c.facts.length) return null;
      return (
        <>
          {answered.length ? (
            <Group title="받은 답">
              <Defs rows={answered.map((q) => [q.id, q.status === "deferred" ? "나중에" : answerOf(q)] as [string, ReactNode])} />
            </Group>
          ) : null}
          {c.facts.length ? (
            <Group title="사실" note={`${c.facts.length}건`}>
              <table className="doc-table">
                <thead>
                  <tr>
                    <th scope="col">사실</th>
                    <th scope="col">값</th>
                    <th scope="col">어느 질문의 답인가</th>
                  </tr>
                </thead>
                <tbody>
                  {c.facts.map((f) => (
                    <tr key={f.key} data-item={f.key}>
                      <th scope="row">
                        {f.label}
                        <span className="doc-sub mono">{f.key}</span>
                      </th>
                      <td>{f.valueLabel}</td>
                      <td>
                        <FactOrigin fact={f} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Group>
          ) : null}
        </>
      );
    }
    case "plan":
      return c.plan ? (
        <>
          <Group title="결정" note={`계획 v${c.plan.version} · ${c.plan.decisions.length}건${c.plan.version > 1 ? " · 검토와 감사를 거친 최종본" : ""}`}>
            <DecisionTable decisions={c.plan.decisions} />
          </Group>
          {c.plan.unsatisfied.length ? (
            <Group title="충족하지 못한 요건" note={`${c.plan.unsatisfied.length}건`}>
              <Defs rows={c.plan.unsatisfied.map((u) => [u.requirementId, u.reason] as [string, ReactNode])} />
            </Group>
          ) : null}
        </>
      ) : null;
    case "review_guide":
      return c.plan ? (
        <Group title="결정별 검토 안내">
          <table className="doc-table">
            <thead>
              <tr>
                <th scope="col">결정</th>
                <th scope="col">위험</th>
                <th scope="col">고치면 생기는 일</th>
                <th scope="col">비슷한 사례</th>
              </tr>
            </thead>
            <tbody>
              {c.plan.decisions.map((d) => (
                <tr key={d.id}>
                  <th scope="row">
                    <span className="mono">{d.id}</span>
                    <span className="doc-sub">{d.targetLabel}</span>
                  </th>
                  <td>
                    <RiskTag risk={d.risk} />
                  </td>
                  <td>{d.riskIfChanged}</td>
                  <td>{d.similarCases.length ? <CitationList items={d.similarCases} /> : <span className="muted">없음</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Group>
      ) : null;
    case "await_review": {
      if (review !== "submitted") return (
        <Group title="계획 검토">
          <p className="doc-para">{review === "waiting" ? "검토 응답을 기다리고 있습니다." : "검토 제출 여부를 확인할 기록이 없습니다."}</p>
        </Group>
      );
      const edited = c.plan?.decisions.filter((d) => d.edited || d.source === "user") ?? [];
      return c.plan ? (
        <Group title="검토자가 고친 것" note={edited.length ? `${edited.length}건` : undefined}>
          {edited.length ? (
            <ul className="doc-plain">
              {edited.map((d) => (
                <li key={d.id}>
                  <span className="mono">{d.id}</span> {d.targetLabel} · {word(SCOPE_WORD, d.scope)} — {methodLabel(d.method)}
                  {d.ranges.length ? <Ranges list={d.ranges} lead=" · " /> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="doc-para">검토 제출이 기록됐습니다. 저장된 계획에 사용자가 고친 결정이 없습니다.</p>
          )}
        </Group>
      ) : null;
    }
    case "auditor":
      return (
        <Group title="발견" note={c.findings.length ? `${c.findings.length}건` : undefined}>
          {c.findings.length ? <FindingList items={c.findings} /> : <p className="doc-para">발견한 문제가 없습니다. 계획이 모든 요건을 충족합니다.</p>}
        </Group>
      );
    case "await_audit_confirm": {
      const settled = c.findings.filter((f) => f.status !== "open");
      return settled.length ? (
        <Group title="권고에 대한 답">
          <Defs rows={settled.map((f) => [f.id, f.status === "rejected" && f.rejectReason ? `${FINDING_STATUS.rejected} — ${f.rejectReason}` : FINDING_STATUS[f.status]] as [string, ReactNode])} />
        </Group>
      ) : null;
    }
    case "render_original":
      if (!c.report && !c.renderSteps.length) return null;
      return (
        <>
          {c.report ? (
            <Group title="출력 파일">
              <Defs
                rows={[
                  [
                    "파일",
                    <span key="f" className="mono">
                      {c.report.output.filename}
                    </span>,
                  ],
                  ["크기", bytes(c.report.output.sizeBytes)],
                  ["코덱", c.report.output.codec],
                  ...(c.media?.output
                    ? ([
                        [
                          "받기",
                          <a key="d" href={`${c.media.output}?download=true`}>
                            출력 영상 내려받기
                          </a>,
                        ],
                      ] as [string, ReactNode][])
                    : []),
                ]}
              />
            </Group>
          ) : null}
          {c.renderSteps.length ? (
            <Group title="렌더 단계">
              <ol className="doc-plain">
                {c.renderSteps.map((s) => (
                  <li key={s.label}>
                    {s.label}
                    {s.detail ? ` — ${s.detail}` : ""}
                  </li>
                ))}
              </ol>
            </Group>
          ) : null}
        </>
      );
    case "verify_output":
      return c.report?.verification.length ? (
        <Group title="출력 검증" note={`${c.report.verification.length}항목`}>
          <table className="doc-table">
            <thead>
              <tr>
                <th scope="col">검사</th>
                <th scope="col">원본</th>
                <th scope="col">출력</th>
                <th scope="col">판정</th>
              </tr>
            </thead>
            <tbody>
              {c.report.verification.map((v) => (
                <tr key={v.check}>
                  <th scope="row">
                    {v.check}
                    {v.note ? <span className="doc-sub">{v.note}</span> : null}
                  </th>
                  <td>{v.original}</td>
                  <td>{v.output}</td>
                  <td>
                    <strong className={cx("doc-verdict", `is-${v.verdict}`)}>{word(VERDICT_WORD, v.verdict)}</strong>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Group>
      ) : null;
    case "report":
      return c.report ? (
        <>
          <Group title="초 단위 스크립트" note={`${c.report.script.length}행`}>
            <table className="doc-table">
              <thead>
                <tr>
                  <th scope="col">구간</th>
                  <th scope="col">장면</th>
                  <th scope="col">대상</th>
                  <th scope="col">처리</th>
                  <th scope="col">근거</th>
                </tr>
              </thead>
              <tbody>
                {c.report.script.map((row, i) => (
                  <tr key={`${row.start}-${row.target}-${i}`}>
                    <th scope="row" className="mono num">
                      {rangeText([row.start, row.end])}
                    </th>
                    <td>{row.scene}</td>
                    <td>{row.target}</td>
                    <td>{row.treatment}</td>
                    <td>{row.basis}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Group>
          {c.report.notices.length ? (
            <Group title="알림">
              <ul className="doc-plain">
                {c.report.notices.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </Group>
          ) : null}
          {c.report.history.length ? (
            <Group title="질문과 답의 기록">
              <ul className="doc-plain">
                {c.report.history.map((h) => (
                  <li key={h}>{h}</li>
                ))}
              </ul>
            </Group>
          ) : null}
          {c.report.citations.length ? (
            <Group title="인용" note={`${c.report.citations.length}건`}>
              <CitationList items={c.report.citations} />
            </Group>
          ) : null}
          {c.media?.reportHtml ? (
            <p className="doc-para">
              <a href={c.media.reportHtml} target="_blank" rel="noreferrer">
                보고서 열기
              </a>
            </p>
          ) : null}
        </>
      ) : null;
    default:
      return null;
  }
}

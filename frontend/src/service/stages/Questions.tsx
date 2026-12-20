import { Check, ChevronRight, Circle, Clock3 } from "lucide-react";
import { useState } from "react";
import type { CaseDetail, Question } from "../../api/contract";
import { useAnswerQuestions } from "../../api/hooks";
import { timecode } from "../../lib/format";
import { CitationList, EmptyState, ErrorState, Spinner, cx } from "../../ui";
import { CaseStill, shortTargetLabel } from "../media";
import { FactsList } from "../parts";

const TARGET_SHORT: Record<string, string> = {
  "person-2": "인터뷰 대상",
  "person-3": "직원",
  "text-1": "명찰",
  "plate-1": "번호판",
};

const PEOPLE_CARDS: { group: string; lead: string }[] = [
  { group: "intake.identity", lead: "사람마다 가장 가까운 것을 고르세요." },
  { group: "intake.consent", lead: "이번에 하려는 일(게시 · 전달 · 내부 이용 등)에 대해 각자 동의했는지 고르세요. 그 동의로 무엇을 모자이크할지는 분석에서 근거를 찾아 정합니다." },
];

/** what the quiet answers lead to. Under rules m1 nothing is assumed for an unknown fact: the analysis states it as not confirmed */
const UNKNOWN_MEANS = { unconfirmed: "확인되지 않은 사실로 분석에 전달됩니다", assumed: "안전한 쪽으로 가정합니다" };
const LATER_MEANS = "검토 화면에서 답할 수 있습니다";
const OTHER_MEANS = "맞는 답이 없으면 직접 적습니다";

/** one card of the screen: a question of its own, or one question asked of several targets (one row each) */
interface Card {
  rows: Question[];
  /** the short name the answer is filed under, when the question has one */
  topic?: string;
  lead?: string;
  perTarget: boolean;
}

/** the numbers of a card's questions: "Q1", or "Q5–Q9" when it is asked of several targets */
const numbersOf = (rows: Question[]) => (rows.length > 1 ? `${rows[0].id}–${rows[rows.length - 1].id}` : rows[0].id);

export function QuestionsStage({ c }: { c: CaseDetail }) {
  const pending = c.questions.filter((q) => q.status === "pending");
  const removed = c.questions.filter((q) => q.status === "removed");
  const [values, setValues] = useState<Record<string, string>>({});
  const [texts, setTexts] = useState<Record<string, string>>({});
  const submit = useAnswerQuestions(c.id);
  // "기타" counts as an answer once something is typed; until then the question is one answered later
  const given = (q: Question) => (values[q.id] === "other" && !texts[q.id]?.trim() ? undefined : values[q.id]);
  // what is sent for a question: the value chosen, and "later" for one left alone
  const sent = (q: Question) => given(q) ?? "later";
  // an answer is a value that is not "later": "모름" is one, a question put off is not
  const answered = pending.filter((q) => sent(q) !== "later").length;
  const later = pending.length - answered;
  const round = pending[0]?.round ?? 1;
  const people = pending.filter((q) => q.group?.startsWith("intake."));
  // a question the analyst asked about several targets (rules m1): one card, one row and one answer per target
  const perTarget = [...new Set(pending.filter((q) => q.group && !q.group.startsWith("intake.")).map((q) => q.group as string))];
  const own = pending.filter((q) => !q.group);
  const typed = pending.some((q) => q.otherLimit);
  const set = (id: string) => (v: string) => setValues((prev) => ({ ...prev, [id]: v }));
  const type = (id: string) => (v: string) => setTexts((prev) => ({ ...prev, [id]: v }));

  // the cards in the order they are shown: the people check, the analyst's own questions, its questions per target
  const cards: Card[] = [
    ...PEOPLE_CARDS.flatMap(({ group, lead }) => {
      const rows = people.filter((q) => q.group === group);
      return rows.length ? [{ rows, topic: rows[0].note ? `사람 확인 · ${rows[0].note}` : "사람 확인", lead, perTarget: true }] : [];
    }),
    ...own.map((q) => ({ rows: [q], topic: q.note, perTarget: false })),
    ...perTarget.map((group) => {
      const rows = pending.filter((q) => q.group === group);
      return { rows, topic: rows[0].note, perTarget: true };
    }),
  ];
  // the people check's cards stand first, and the people it did not ask right under them
  const peopleCards = cards.filter((card) => card.rows[0].group?.startsWith("intake.")).length;

  const send = () =>
    submit.mutate({
      answers: pending.map((q) => {
        const value = sent(q);
        return value === "other" ? { questionId: q.id, value, text: texts[q.id].trim() } : { questionId: q.id, value };
      }),
    });

  /** the answer a question has so far, as the list beside the questions says it */
  const stateOf = (card: Card): { kind: "answered" | "later" | "none"; text: string } => {
    if (card.perTarget) {
      const n = card.rows.filter((q) => sent(q) !== "later").length;
      const peopleOnly = card.rows.every((q) => q.targets.length === 1 && c.targets.some((t) => t.id === q.targets[0] && t.kind === "person"));
      return { kind: n === card.rows.length ? "answered" : "none", text: `${n} / ${card.rows.length}${peopleOnly ? "명" : "건"}` };
    }
    const q = card.rows[0];
    const value = given(q);
    if (value === undefined) return { kind: "none", text: "답 없음" };
    if (value === "later") return { kind: "later", text: "나중에 답하기" };
    if (value === "unknown") return { kind: "answered", text: "모름" };
    if (value === "other") return { kind: "answered", text: `기타: ${texts[q.id].trim()}` };
    return { kind: "answered", text: q.options.find((o) => o.value === value)?.label ?? value };
  };

  const lead = people.length ? (
    <>
      누구인지와 이번 이용에 동의했는지만 사람마다 고르세요. 이 답은 사실로만 쓰이고, 무엇을 모자이크할지는 분석에서 법령과 판례를 찾아 정합니다. 모르면
      &lsquo;모름&rsquo;을 고르세요. {typed ? "확인되지 않은 사실로 분석에 전달됩니다." : "안전한 쪽으로 가정해 진행합니다."}
    </>
  ) : typed ? (
    <>영상만으로는 알 수 없는 사실입니다. 질문마다 묻는 이유를 함께 적었습니다. 모르면 &lsquo;모름&rsquo;을 고르고, 맞는 답이 없으면 &lsquo;기타&rsquo;에 직접 적으세요.</>
  ) : (
    <>
      영상만으로는 알 수 없는데 결과를 바꾸는 사실만 골랐습니다. 질문마다 묻는 이유와 답에 따라 달라지는 처리를 함께 적었습니다. 모르면 &lsquo;모름&rsquo;을
      고르세요. 안전한 쪽으로 가정해 진행합니다.
    </>
  );

  return (
    <div className="answers answers-questions">
      <div className="answers-body">
        <section className="answers-main" aria-labelledby="questions-title">
          <header className="answers-head">
            <h2 id="questions-title" className="stage-title">
              {pending.length === 0
                ? "지금 답할 질문이 없습니다"
                : people.length
                  ? `분석 전에 화면 속 사람 ${new Set(people.flatMap((q) => q.targets)).size}명에 대해 여쭙니다`
                  : `판단에 필요한 사실 ${pending.length}가지를 여쭙니다`}
            </h2>
            {pending.length ? (
              <p className="stage-lead">
                {round > 1 ? "앞서 답하신 내용에 이어 더 여쭙니다. " : null}
                {lead}
              </p>
            ) : null}
          </header>
          {pending.length === 0 ? <EmptyState title="답할 질문이 도착하지 않았습니다">질문이 도착하면 여기에 보입니다.</EmptyState> : null}
          <div className="question-list">
            {cards.map((card, i) => (
              <div key={card.rows[0].id} className="question-item">
                {card.perTarget ? (
                  <PeopleCard c={c} card={card} unconfirmed={typed} values={values} texts={texts} onChange={set} onType={type} />
                ) : (
                  <QuestionCard c={c} q={card.rows[0]} value={values[card.rows[0].id]} text={texts[card.rows[0].id] ?? ""} onChange={set(card.rows[0].id)} onType={type(card.rows[0].id)} />
                )}
                {peopleCards && i === peopleCards - 1 && c.intake?.others.length ? <NotAsked c={c} others={c.intake.others} unconfirmed={typed} /> : null}
              </div>
            ))}
          </div>
        </section>
        <aside className="answers-side">
          {cards.length ? (
            <section className="answers-note answer-status" aria-labelledby="answer-status-title">
              <h2 id="answer-status-title" className="answers-note-title">
                답변 현황{" "}
                <span className="answers-note-count num">
                  {answered} / {pending.length}
                </span>
              </h2>
              <ol className="dlist answer-status-list">
                {cards.map((card) => {
                  const state = stateOf(card);
                  const Icon = { answered: Check, later: Clock3, none: Circle }[state.kind];
                  const first = card.rows[0].id;
                  return (
                    <li key={first} data-question={first} className={cx("answer-status-row", `is-${state.kind}`)}>
                      <button type="button" className="answer-status-go" onClick={() => goTo(first)}>
                        <span className="answer-status-id num">{numbersOf(card.rows)}</span>
                        <span className="answer-status-name">{card.topic ?? card.rows[0].prompt}</span>
                      </button>
                      <span className="answer-state">
                        <Icon size={14} aria-hidden="true" />
                        <span>{state.text}</span>
                      </span>
                    </li>
                  );
                })}
              </ol>
            </section>
          ) : null}
          <FactsList facts={c.facts} title="앞서 답한 사실" />
          {removed.length ? (
            <section className="answers-note" aria-labelledby="answers-removed-title">
              <h2 id="answers-removed-title" className="answers-note-title">
                묻지 않은 질문 <span className="answers-note-count num">{removed.length}</span>
              </h2>
              <ul className="dlist answers-removed">
                {removed.map((q) => (
                  <li key={q.id}>
                    <span className="answers-removed-prompt">{q.prompt}</span>
                    {q.removedReason ? <span className="answers-removed-reason">{q.removedReason}</span> : null}
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </aside>
      </div>
      <div className="decide-bar answers-decide" role="region" aria-label="결정 바">
        <span className="decide-bar-summary">
          {pending.length ? (
            <>
              <strong className="answers-count num" aria-live="polite">
                답변 {answered} / {pending.length}
              </strong>
              {later ? <span className="answers-decide-note">답하지 않은 질문은 검토 화면에서 다시 답할 수 있습니다.</span> : null}
            </>
          ) : (
            <span>답할 질문 없음</span>
          )}
        </span>
        {submit.isError ? <ErrorState error={submit.error} /> : null}
        <span className="decide-bar-end">
          {/* nothing answered: every question is put off, which the procedure allows, so the action says so and is not the filled one */}
          <button type="button" className={cx("btn btn-lg", answered ? "btn-primary" : "btn-secondary")} onClick={send} disabled={submit.isPending} aria-busy={submit.isPending || undefined}>
            {submit.isPending ? <Spinner /> : null}
            {pending.length === 0 ? "질문 없이 계속" : answered === 0 ? "모두 나중에 답하기" : later ? `답변 보내기 · ${later}개는 나중에` : "답변 보내기"}
          </button>
        </span>
      </div>
    </div>
  );
}

/** bring a question under the frame and give it the focus (the list of answers is the way to it) */
function goTo(id: string) {
  const card = document.getElementById(`question-${id}`);
  if (!card) return;
  card.focus({ preventScroll: true });
  card.scrollIntoView({ block: "start" });
}

function personName(c: CaseDetail, id: string): { name: string; detail?: string } {
  const target = c.targets.find((t) => t.id === id);
  return { name: target?.label ?? id, detail: target?.detail };
}

/** a card's first line: the number of its question and the short name its answer is filed under */
function Head({ rows, topic }: { rows: Question[]; topic?: string }) {
  return (
    <header className="qcard-head">
      <span className="qcard-id num">{numbersOf(rows)}</span>
      {topic ? <span className="qcard-topic">{topic}</span> : null}
    </header>
  );
}

/** why the question is asked: always open. The list of its grounds is one press away */
function Reason({ q }: { q: Question }) {
  return (
    <div className="qcard-row qcard-reason">
      <span className="qcard-label">묻는 이유</span>
      <div className="qcard-reason-body">
        <p>{q.basis}</p>
        {q.citations.length ? (
          <details className="qcard-grounds">
            <summary>
              <ChevronRight size={14} aria-hidden="true" />
              근거 {q.citations.length}건
            </summary>
            <CitationList items={q.citations} />
          </details>
        ) : null}
      </div>
    </div>
  );
}

/** the answer the user types when no option fits (a question with `otherLimit`): shown once "기타" is chosen */
function OtherText({ q, label, value, onType }: { q: Question; label: string; value: string; onType: (v: string) => void }) {
  return (
    <label className="other-text">
      <span className="sr-only">{label}</span>
      <input className="input" type="text" value={value} maxLength={q.otherLimit} placeholder={`직접 입력 (${q.otherLimit}자까지)`} onChange={(e) => onType(e.target.value)} autoFocus />
    </label>
  );
}

interface RowsProps {
  c: CaseDetail;
  card: Card;
  /** an unknown fact goes to the analysis as not confirmed (rules m1); otherwise the safer answer is assumed */
  unconfirmed: boolean;
  values: Record<string, string>;
  texts: Record<string, string>;
  onChange: (id: string) => (v: string) => void;
  onType: (id: string) => (v: string) => void;
}

/** one question asked about several targets: the people check's cards, and a question of the analyst with targets (rules m1). One row and one answer each, with the target in the frame */
function PeopleCard({ c, card, unconfirmed, values, texts, onChange, onType }: RowsProps) {
  const { rows, topic, lead } = card;
  const first = rows[0];
  const name = `pc-${first.id}`;
  const typed = rows.some((q) => q.otherLimit);
  return (
    <article className="qcard pcard" id={`question-${first.id}`} aria-labelledby={`${name}-title`} tabIndex={-1}>
      <Head rows={rows} topic={topic} />
      <h3 id={`${name}-title`} className="qcard-title">
        {first.prompt}
      </h3>
      {lead ? <p className="pcard-lead">{lead}</p> : null}
      <ul className="pcard-rows">
        {rows.map((q) => {
          const person = personName(c, q.targets[0] ?? "");
          const value = values[q.id];
          const quiet = [
            { value: "unknown", label: "모름" },
            { value: "later", label: "나중에" },
            ...(q.otherLimit ? [{ value: "other", label: "기타" }] : []),
          ];
          return (
            <li key={q.id} className="pcard-row">
              {q.frameAt !== undefined ? (
                <div className="frame-thumb pcard-thumb">
                  <CaseStill c={c} t={q.frameAt} focus={q.targets.map((id) => ({ targetId: id, label: shortTargetLabel(c.targets.find((t) => t.id === id), id) }))} />
                </div>
              ) : null}
              <div className="pcard-who">
                <span className="pcard-name">{person.name}</span>
                {person.detail ? <span className="pcard-detail">{person.detail}</span> : null}
                <span className="pcard-id num">{q.id}</span>
              </div>
              <fieldset className="pcard-choices">
                <legend className="sr-only">
                  {person.name}: {q.prompt}
                </legend>
                <div className="choice-list compact">
                  {q.options.map((o) => (
                    <label key={o.value} className={cx("choice choice-inline", value === o.value && "is-checked")}>
                      <input type="radio" name={`q-${q.id}`} value={o.value} checked={value === o.value} onChange={() => onChange(q.id)(o.value)} />
                      <span className="choice-title">{o.label}</span>
                    </label>
                  ))}
                </div>
                <div className="choice-list compact">
                  {quiet.map((o) => (
                    <label key={o.value} className={cx("choice choice-inline choice-quiet", value === o.value && "is-checked")}>
                      <input type="radio" name={`q-${q.id}`} value={o.value} checked={value === o.value} onChange={() => onChange(q.id)(o.value)} />
                      <span className="choice-title">{o.label}</span>
                    </label>
                  ))}
                </div>
                {q.otherLimit && value === "other" ? <OtherText q={q} label={`${person.name}: 직접 입력`} value={texts[q.id] ?? ""} onType={onType(q.id)} /> : null}
              </fieldset>
            </li>
          );
        })}
      </ul>
      {/* what the quiet answers lead to, said once for the rows above, in the words of a single question's choices */}
      <p className="pcard-legend">
        <span>
          <b>모름</b>: {unconfirmed ? UNKNOWN_MEANS.unconfirmed : UNKNOWN_MEANS.assumed}.
        </span>
        <span>
          <b>나중에</b>: {LATER_MEANS}.
        </span>
        {typed ? (
          <span>
            <b>기타</b>: {OTHER_MEANS}.
          </span>
        ) : null}
      </p>
      <Reason q={first} />
    </article>
  );
}

/** the people the check did not ask, and why: their identity and consent stay unknown to the analysis (rules m1/m2a
 * state that as not confirmed; older rules assume the safer answer) */
function NotAsked({ c, others, unconfirmed }: { c: CaseDetail; others: { target: string; reason: string }[]; unconfirmed: boolean }) {
  return (
    <details className="pcard-others">
      <summary>
        <ChevronRight size={14} aria-hidden="true" />
        <span>
          묻지 않은 사람 {others.length}명 <span className="pcard-others-note">· {unconfirmed ? "신원과 동의를 확인하지 않은 채로 분석합니다" : "신원과 동의를 알 수 없는 것으로 보고 안전한 쪽으로 처리합니다"}</span>
        </span>
      </summary>
      <ul className="dlist">
        {others.map((o) => (
          <li key={o.target}>
            <span className="pcard-name">{personName(c, o.target).name}</span>
            <span className="pcard-reason">{o.reason}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function QuestionCard({ c, q, value, text, onChange, onType }: { c: CaseDetail; q: Question; value?: string; text: string; onChange: (v: string) => void; onType: (v: string) => void }) {
  const name = `q-${q.id}`;
  const extra = [
    { value: "unknown", label: "모름", detail: q.otherLimit ? UNKNOWN_MEANS.unconfirmed : UNKNOWN_MEANS.assumed },
    { value: "later", label: "나중에 답하기", detail: LATER_MEANS },
    ...(q.otherLimit ? [{ value: "other", label: "기타", detail: OTHER_MEANS }] : []),
  ];
  return (
    <article className="qcard" id={`question-${q.id}`} aria-labelledby={`${name}-title`} tabIndex={-1}>
      <Head rows={[q]} topic={q.note} />
      <h3 id={`${name}-title`} className="qcard-title">
        {q.prompt}
      </h3>
      <div className="qcard-row">
        <span className="qcard-label" aria-hidden="true">
          답
        </span>
        <div className={cx("qcard-body", q.frameAt === undefined && "is-plain")}>
          <fieldset className="choice-list">
            <legend className="sr-only">{q.prompt}</legend>
            {/* a choice is named by its title alone; what it means is its description */}
            {q.options.map((o) => (
              <label key={o.value} className={cx("choice", value === o.value && "is-checked")}>
                <input
                  type="radio"
                  name={name}
                  value={o.value}
                  checked={value === o.value}
                  onChange={() => onChange(o.value)}
                  aria-labelledby={`${name}-${o.value}-t`}
                  aria-describedby={o.detail ? `${name}-${o.value}-d` : undefined}
                />
                <span className="choice-text">
                  <span id={`${name}-${o.value}-t`} className="choice-title">
                    {o.label}
                  </span>
                  {o.detail ? (
                    <span id={`${name}-${o.value}-d`} className="choice-detail">
                      {o.detail}
                    </span>
                  ) : null}
                </span>
              </label>
            ))}
            <div className="choice-extra">
              {extra.map((o) => (
                <label key={o.value} className={cx("choice choice-quiet", value === o.value && "is-checked")}>
                  <input
                    type="radio"
                    name={name}
                    value={o.value}
                    checked={value === o.value}
                    onChange={() => onChange(o.value)}
                    aria-labelledby={`${name}-${o.value}-t`}
                    aria-describedby={`${name}-${o.value}-d`}
                  />
                  <span className="choice-text">
                    <span id={`${name}-${o.value}-t`} className="choice-title">
                      {o.label}
                    </span>
                    <span id={`${name}-${o.value}-d`} className="choice-detail">
                      {o.detail}
                    </span>
                  </span>
                </label>
              ))}
              {q.otherLimit && value === "other" ? <OtherText q={q} label={`${q.prompt}: 직접 입력`} value={text} onType={onType} /> : null}
            </div>
          </fieldset>
          {q.frameAt !== undefined ? (
            <figure className="qcard-frame">
              <div className="frame-thumb">
                <CaseStill
                  c={c}
                  t={q.frameAt}
                  focus={q.targets.map((id) => ({
                    targetId: id,
                    label: c.media ? shortTargetLabel(c.targets.find((target) => target.id === id), id) : (TARGET_SHORT[id] ?? id),
                  }))}
                />
              </div>
              <figcaption className="num">관련 장면 {timecode(q.frameAt)}</figcaption>
            </figure>
          ) : null}
        </div>
      </div>
      <Reason q={q} />
      {q.impact.length ? (
        <div className="qcard-row">
          <span className="qcard-label" aria-hidden="true">
            답변별 처리
          </span>
          <div className="table-wrap">
            <table className="table qcard-impact">
              <caption className="sr-only">답변별 처리</caption>
              <thead>
                <tr>
                  <th scope="col">답</th>
                  <th scope="col">처리</th>
                </tr>
              </thead>
              <tbody>
                {q.impact.map((row) => (
                  <tr key={row.option}>
                    <th scope="row">{q.options.find((o) => o.value === row.option)?.label ?? row.option}</th>
                    <td>{row.effect}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </article>
  );
}

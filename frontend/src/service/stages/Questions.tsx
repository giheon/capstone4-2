import { useState } from "react";
import type { CaseDetail, Question } from "../../api/contract";
import { useAnswerQuestions } from "../../api/hooks";
import { timecode } from "../../lib/format";
import { CitationList, ErrorState, Spinner, cx } from "../../ui";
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
  { group: "intake.consent", lead: "이번에 하려는 일(게시 · 전달 · 내부 이용 등)에 대해 각자 동의했는지 고르세요. 그 동의로 무엇을 가릴지는 분석에서 근거를 찾아 정합니다." },
];

export function QuestionsStage({ c }: { c: CaseDetail }) {
  const pending = c.questions.filter((q) => q.status === "pending");
  const removed = c.questions.filter((q) => q.status === "removed");
  const [values, setValues] = useState<Record<string, string>>({});
  const [texts, setTexts] = useState<Record<string, string>>({});
  const submit = useAnswerQuestions(c.id);
  // "기타" counts as an answer once something is typed; until then the question is one answered later
  const given = (q: Question) => (values[q.id] === "other" && !texts[q.id]?.trim() ? undefined : values[q.id]);
  const answered = pending.filter((q) => given(q)).length;
  const round = pending[0]?.round ?? 1;
  const people = pending.filter((q) => q.group?.startsWith("intake."));
  // a question the analyst asked about several targets (rules m1): one card, one row and one answer per target
  const perTarget = [...new Set(pending.filter((q) => q.group && !q.group.startsWith("intake.")).map((q) => q.group as string))];
  const own = pending.filter((q) => !q.group);
  const typed = pending.some((q) => q.otherLimit);
  const set = (id: string) => (v: string) => setValues((prev) => ({ ...prev, [id]: v }));
  const type = (id: string) => (v: string) => setTexts((prev) => ({ ...prev, [id]: v }));

  const send = () =>
    submit.mutate({
      answers: pending.map((q) => {
        const value = given(q) ?? "later";
        return value === "other" ? { questionId: q.id, value, text: texts[q.id].trim() } : { questionId: q.id, value };
      }),
    });

  return (
    <div className="stage-grid">
      <section className="stage-main" aria-labelledby="questions-title">
        {people.length ? (
          <>
            <h2 id="questions-title" className="stage-title">
              분석 전에 화면 속 사람 {new Set(people.flatMap((q) => q.targets)).size}명에 대해 여쭙니다
            </h2>
            <p className="stage-lead">
              누구인지와 이번 이용에 동의했는지만 사람마다 고르세요. 이 답은 사실로만 쓰이고, 무엇을 가릴지는 분석에서 법령과 판례를 찾아 정합니다.
              모르면 &lsquo;모름&rsquo;을 고르세요. {typed ? "확인되지 않은 사실로 분석에 전달됩니다." : "안전한 쪽으로 가정해 진행합니다."}
            </p>
          </>
        ) : (
          <>
            <h2 id="questions-title" className="stage-title">
              판단에 필요한 사실 {pending.length}가지를 여쭙니다
            </h2>
            {typed ? (
              <p className="stage-lead">
                영상만으로는 알 수 없는 사실입니다. 질문마다 묻는 이유를 함께 적었습니다. 모르면 &lsquo;모름&rsquo;을 고르고, 맞는 답이 없으면
                &lsquo;기타&rsquo;에 직접 적으세요.
              </p>
            ) : (
              <p className="stage-lead">
                영상만으로는 알 수 없는데 결과를 바꾸는 사실만 골랐습니다. 질문마다 묻는 이유와 답에 따라 달라지는 처리를 함께 적었습니다.
                모르면 &lsquo;모름&rsquo;을 고르세요. 안전한 쪽으로 가정해 진행합니다.
              </p>
            )}
            <p className="round-meta num">
              {c.media ? `라운드 ${round} · 질문 ${pending.length}개` : `라운드 ${round} / 2 · 질문 ${pending.length}개 (한 번에 최대 6개)`}
            </p>
          </>
        )}
        <div className="question-list">
          {PEOPLE_CARDS.map(({ group, lead }) => {
            const rows = people.filter((q) => q.group === group);
            return rows.length ? <PeopleCard key={group} c={c} rows={rows} kicker={`사람 확인 · ${rows[0].note ?? ""}`} lead={lead} values={values} texts={texts} onChange={set} onType={type} /> : null;
          })}
          {people.length && c.intake?.others.length ? <NotAsked c={c} others={c.intake.others} unconfirmed={typed} /> : null}
          {own.map((q, i) => (
            <QuestionCard key={q.id} c={c} q={q} index={i} value={values[q.id]} text={texts[q.id] ?? ""} onChange={set(q.id)} onType={type(q.id)} />
          ))}
          {perTarget.map((group) => {
            const rows = pending.filter((q) => q.group === group);
            return <PeopleCard key={group} c={c} rows={rows} kicker={rows[0].note ?? rows[0].factKey} values={values} texts={texts} onChange={set} onType={type} />;
          })}
        </div>
        {submit.isError ? <ErrorState error={submit.error} /> : null}
        <div className="form-actions sticky-actions">
          <button type="button" className="btn btn-primary btn-lg" onClick={send} disabled={submit.isPending}>
            {submit.isPending ? <Spinner /> : null}
            {answered === pending.length ? "답변 보내기" : `답변 보내기 · ${pending.length - answered}개는 나중에`}
          </button>
          <span className="muted small">답하지 않은 질문은 검토 화면에서 다시 답할 수 있습니다.</span>
        </div>
      </section>
      <aside className="stage-side">
        <FactsList facts={c.facts} title="앞서 답한 사실" />
        {removed.length ? (
          <section className="side-block">
            <h2 className="side-title">질문 게이트가 뺀 질문</h2>
            <ul className="removed-list">
              {removed.map((q) => (
                <li key={q.id}>
                  <span className="removed-prompt">{q.prompt}</span>
                  <span className="muted small">{q.removedReason}</span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </aside>
    </div>
  );
}

const QUIET = [
  { value: "unknown", label: "모름" },
  { value: "later", label: "나중에" },
];
const OTHER = { value: "other", label: "기타" };

function personName(c: CaseDetail, id: string): { name: string; detail?: string } {
  const target = c.targets.find((t) => t.id === id);
  return { name: target?.label ?? id, detail: target?.detail };
}

interface RowsProps {
  c: CaseDetail;
  rows: Question[];
  kicker: string;
  lead?: string;
  values: Record<string, string>;
  texts: Record<string, string>;
  onChange: (id: string) => (v: string) => void;
  onType: (id: string) => (v: string) => void;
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

/** one question asked about several targets: the people check's cards, and a question of the analyst with targets (rules m1). One row and one answer each, with the target in the frame */
function PeopleCard({ c, rows, kicker, lead, values, texts, onChange, onType }: RowsProps) {
  const first = rows[0];
  const name = `pc-${first.group}`;
  return (
    <article className="qcard pcard" aria-labelledby={`${name}-title`}>
      <header className="qcard-head">
        <span className="qcard-id mono">{rows.length > 1 ? `${first.id}–${rows[rows.length - 1].id}` : first.id}</span>
        <span className="qcard-key">{kicker}</span>
      </header>
      <h3 id={`${name}-title`} className="qcard-title">
        {first.prompt}
      </h3>
      {lead ? <p className="pcard-lead">{lead}</p> : null}
      <ul className="pcard-rows">
        {rows.map((q) => {
          const person = personName(c, q.targets[0] ?? "");
          const value = values[q.id];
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
                <span className="muted small mono num">{q.id}</span>
              </div>
              <fieldset className="pcard-choices">
                <legend className="sr-only">
                  {person.name}: {q.prompt}
                </legend>
                {q.options.map((o) => (
                  <label key={o.value} className={cx("pill", value === o.value && "is-checked")}>
                    <input type="radio" name={`q-${q.id}`} value={o.value} checked={value === o.value} onChange={() => onChange(q.id)(o.value)} />
                    <span>{o.label}</span>
                  </label>
                ))}
                <span className="pcard-sep" aria-hidden="true" />
                {(q.otherLimit ? [...QUIET, OTHER] : QUIET).map((o) => (
                  <label key={o.value} className={cx("pill pill-quiet", value === o.value && "is-checked")}>
                    <input type="radio" name={`q-${q.id}`} value={o.value} checked={value === o.value} onChange={() => onChange(q.id)(o.value)} />
                    <span>{o.label}</span>
                  </label>
                ))}
                {q.otherLimit && value === "other" ? <OtherText q={q} label={`${person.name}: 직접 입력`} value={texts[q.id] ?? ""} onType={onType(q.id)} /> : null}
              </fieldset>
            </li>
          );
        })}
      </ul>
      <details className="qcard-why">
        <summary>왜 묻나요</summary>
        <div className="qcard-why-body">
          <p>{first.basis}</p>
        </div>
      </details>
    </article>
  );
}

/** the people the check did not ask, and why: their identity and consent stay unknown to the analysis (rules m1/m2a
 * state that as not confirmed; older rules assume the safer answer) */
function NotAsked({ c, others, unconfirmed }: { c: CaseDetail; others: { target: string; reason: string }[]; unconfirmed: boolean }) {
  return (
    <details className="pcard-others">
      <summary>
        묻지 않은 사람 {others.length}명{" "}
        <span className="muted">· {unconfirmed ? "신원과 동의를 확인하지 않은 채로 분석합니다" : "신원과 동의를 알 수 없는 것으로 보고 안전한 쪽으로 처리합니다"}</span>
      </summary>
      <ul>
        {others.map((o) => (
          <li key={o.target}>
            <span className="pcard-name">{personName(c, o.target).name}</span>
            <span className="muted small">{o.reason}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function QuestionCard({ c, q, index, value, text, onChange, onType }: { c: CaseDetail; q: Question; index: number; value?: string; text: string; onChange: (v: string) => void; onType: (v: string) => void }) {
  const name = `q-${q.id}`;
  const extra = [
    // under rules m1 nothing is assumed for an unknown fact: the analysis states it as not confirmed
    { value: "unknown", label: "모름", detail: q.otherLimit ? "확인되지 않은 사실로 분석에 전달됩니다" : "안전한 쪽으로 가정합니다" },
    { value: "later", label: "나중에 답하기", detail: "검토 화면에서 답할 수 있습니다" },
    ...(q.otherLimit ? [{ value: "other", label: "기타", detail: "맞는 답이 없으면 직접 적습니다" }] : []),
  ];
  return (
    <article className="qcard" aria-labelledby={`${name}-title`}>
      <header className="qcard-head">
        <span className="qcard-id mono">{q.id}</span>
        <span className="qcard-key mono">{q.factKey}</span>
      </header>
      <h3 id={`${name}-title`} className="qcard-title">
        {q.prompt}
      </h3>
      {q.note ? <p className="qcard-note">{q.note}</p> : null}
      <div className="qcard-body">
        <fieldset className="choice-list">
          <legend className="sr-only">{q.prompt}</legend>
          {q.options.map((o) => (
            <label key={o.value} className={cx("choice", value === o.value && "is-checked")}>
              <input type="radio" name={name} value={o.value} checked={value === o.value} onChange={() => onChange(o.value)} />
              <span className="choice-text">
                <span className="choice-title">{o.label}</span>
                {o.detail ? <span className="choice-detail">{o.detail}</span> : null}
              </span>
            </label>
          ))}
          <div className="choice-extra">
            {extra.map((o) => (
              <label key={o.value} className={cx("choice choice-quiet", value === o.value && "is-checked")}>
                <input type="radio" name={name} value={o.value} checked={value === o.value} onChange={() => onChange(o.value)} />
                <span className="choice-text">
                  <span className="choice-title">{o.label}</span>
                  <span className="choice-detail">{o.detail}</span>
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
            <figcaption className="muted small mono num">관련 장면 {timecode(q.frameAt)}</figcaption>
          </figure>
        ) : null}
      </div>
      <details className="qcard-why" open={index === 0}>
        <summary>{q.impact.length ? "왜 묻나요 · 답에 따라 달라지는 처리" : "왜 묻나요"}</summary>
        <div className="qcard-why-body">
          <p>{q.basis}</p>
          <CitationList items={q.citations} />
          {q.impact.length ? (
            <table className="impact">
              <caption className="sr-only">답변별로 달라지는 처리</caption>
              <thead>
                <tr>
                  <th scope="col">답</th>
                  <th scope="col">달라지는 처리</th>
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
          ) : null}
        </div>
      </details>
    </article>
  );
}

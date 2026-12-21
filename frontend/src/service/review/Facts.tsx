// The two other tabs of the review: the facts the user gave (answering one again re-evaluates what rests on it) and
// the questions that were put off.
import { useEffect, useState } from "react";
import type { CaseDetail, Question } from "../../api/contract";
import { useAnswerQuestions } from "../../api/hooks";
import { ErrorState, FactOrigin, Spinner, cx } from "../../ui";

/** The facts are the user's answers. Changing one is answering its question again, so the choices are the question's. */
export function FactsEditor({ c }: { c: CaseDetail }) {
  const answer = useAnswerQuestions(c.id);
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const version = c.plan?.version;
  useEffect(() => setPendingKey(null), [version]);
  if (c.facts.length === 0) {
    return <p className="muted small panel-pad">답한 질문이 없어 확인된 사실이 없습니다. 미뤄 둔 질문은 &lsquo;미답 질문&rsquo;에서 답할 수 있습니다.</p>;
  }
  return (
    <div className="facts-editor">
      <p className="muted small">질문에 답하신 내용입니다. 답을 고치면 그 사실에 기대는 분석만 다시 평가하고, 결과가 바뀌면 결정에 반영합니다.</p>
      <ul className="facts editable">
        {c.facts.map((f) => {
          const question = c.questions.find((q) => q.id === f.questionId && q.status === "answered");
          // "모름" is always an answer; one stored outside the question's choices is still shown as the current one
          const choices = question ? [...question.options.map((o) => ({ value: o.value, label: o.label })), { value: "unknown", label: "모름" }] : [];
          return (
            <li key={f.key} className="fact">
              <span className="fact-label">{f.label}</span>
              {question ? (
                <select
                  className="select"
                  value={f.value}
                  aria-label={f.label}
                  disabled={answer.isPending || pendingKey !== null}
                  onChange={(e) => {
                    setPendingKey(f.key);
                    answer.mutate({ answers: [{ questionId: question.id, value: e.target.value }] });
                  }}
                >
                  {!choices.some((o) => o.value === f.value) ? <option value={f.value}>{f.valueLabel}</option> : null}
                  {choices.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ) : (
                <span className="fact-value">{f.valueLabel}</span>
              )}
              <span className="fact-meta">
                <FactOrigin fact={f} />
                {pendingKey === f.key ? (
                  <span className="muted small">
                    <Spinner size={12} /> 다시 평가하는 중
                  </span>
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>
      {answer.isError ? <ErrorState error={answer.error} /> : null}
    </div>
  );
}

export function DeferredQuestions({ c, questions, unconfirmed }: { c: CaseDetail; questions: Question[]; unconfirmed: boolean }) {
  const answer = useAnswerQuestions(c.id);
  const [values, setValues] = useState<Record<string, string>>({});
  if (questions.length === 0) {
    return <p className="muted small panel-pad">남은 질문이 없습니다.</p>;
  }
  return (
    <div className="deferred">
      <p className="muted small">
        {unconfirmed ? "답하지 않은 질문은 확인되지 않은 사실로 분석에 전달했습니다." : "답하지 않은 질문은 안전한 쪽으로 가정해 두었습니다."} 지금 답하면 관련 판단만 다시 평가합니다.
      </p>
      {questions.map((q) => (
        <form
          key={q.id}
          className="deferred-q"
          onSubmit={(e) => {
            e.preventDefault();
            if (values[q.id]) answer.mutate({ answers: [{ questionId: q.id, value: values[q.id] }] });
          }}
        >
          <p className="deferred-prompt">
            <span className="mono">{q.id}</span> {q.prompt}
          </p>
          <p className="muted small">{q.basis}</p>
          <div className="choice-list compact">
            {q.options.map((o) => (
              <label key={o.value} className={cx("choice", values[q.id] === o.value && "is-checked")}>
                <input type="radio" name={`deferred-${q.id}`} value={o.value} checked={values[q.id] === o.value} onChange={() => setValues((v) => ({ ...v, [q.id]: o.value }))} />
                <span className="choice-title">{o.label}</span>
              </label>
            ))}
          </div>
          <button type="submit" className="btn btn-sm btn-primary" disabled={!values[q.id] || answer.isPending}>
            답하고 다시 평가
          </button>
        </form>
      ))}
      {answer.isError ? <ErrorState error={answer.error} /> : null}
    </div>
  );
}

import { useId, useState } from "react";
import type { CaseDetail } from "../../api/contract";
import { useAnswerIdentity } from "../../api/hooks";
import { timecode } from "../../lib/format";
import { EmptyState, ErrorState, Spinner, cx } from "../../ui";
import { CaseStill } from "../media";
import { ActivityFeed } from "../parts";

/**
 * 대상 확인: whether two appearances are one person. The two stills side by side, the choices in one row under
 * them, each saying what choosing it does, and the one action in the decision bar. No legal question is asked here.
 */
export function IdentityStage({ c }: { c: CaseDetail }) {
  const q = c.identity;
  const [choice, setChoice] = useState("");
  const answer = useAnswerIdentity(c.id);
  const uid = useId();
  if (!q) {
    return (
      <div className="answers answers-identity">
        <div className="answers-body">
          <section className="answers-main">
            <EmptyState title="확인할 장면이 없습니다">확인이 필요한 장면이 도착하면 여기에 보입니다.</EmptyState>
          </section>
        </div>
      </div>
    );
  }
  const chosen = q.options.find((o) => o.value === choice);
  return (
    <div className="answers answers-identity">
      <div className="answers-body">
        <section className="answers-main" aria-labelledby="identity-title">
          <header className="answers-head">
            <h2 id="identity-title" className="stage-title">
              {q.prompt}
            </h2>
            <p className="stage-lead">{q.detail}</p>
          </header>
          <form
            id="identity-form"
            className="identity-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (choice) answer.mutate({ questionId: q.id, value: choice });
            }}
          >
            <div className="identity-pair">
              {q.candidates.map((cand) => (
                <figure key={`${cand.target}-${cand.at}`} className="identity-shot">
                  <div className="frame-thumb">
                    <CaseStill c={c} t={cand.at} focus={[{ targetId: cand.target, label: cand.label }]} />
                  </div>
                  <figcaption>
                    <span className="identity-shot-name">{cand.label}</span>
                    <span className="identity-shot-at num">
                      {timecode(cand.at)} · {cand.note}
                    </span>
                  </figcaption>
                </figure>
              ))}
            </div>
            <fieldset className="choice-list identity-choices">
              <legend className="sr-only">같은 사람인가요</legend>
              {/* a choice is named by its title alone; what choosing it does is its description */}
              {q.options.map((o) => (
                <label key={o.value} className={cx("choice", choice === o.value && "is-checked")}>
                  <input
                    type="radio"
                    name="identity"
                    value={o.value}
                    checked={choice === o.value}
                    onChange={() => setChoice(o.value)}
                    aria-labelledby={`${uid}-${o.value}-t`}
                    aria-describedby={o.detail ? `${uid}-${o.value}-d` : undefined}
                  />
                  <span className="choice-text">
                    <span id={`${uid}-${o.value}-t`} className="choice-title">
                      {o.label}
                    </span>
                    {o.detail ? (
                      <span id={`${uid}-${o.value}-d`} className="choice-detail">
                        {o.detail}
                      </span>
                    ) : null}
                  </span>
                </label>
              ))}
            </fieldset>
            <p className="answers-hint">본인·제3자·동의 같은 법적 판단은 여기서 묻지 않습니다.</p>
          </form>
        </section>
        <aside className="answers-side">
          <section className="answers-note" aria-labelledby="identity-found-title">
            <h2 id="identity-found-title" className="answers-note-title">
              영상에서 찾은 대상 <span className="answers-note-count num">{c.targets.length}</span>
            </h2>
            <ul className="dlist answers-found">
              {c.targets.map((t) => (
                <li key={t.id}>
                  <span className="answers-found-name">{t.label}</span>
                  <span className="answers-found-detail">{t.detail}</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="answers-note" aria-labelledby="identity-feed-title">
            <h2 id="identity-feed-title" className="answers-note-title">
              진행 기록
            </h2>
            <ActivityFeed items={c.activity} limit={5} />
          </section>
        </aside>
      </div>
      <div className="decide-bar answers-decide" role="region" aria-label="결정 바">
        <span className="decide-bar-summary" aria-live="polite">
          {chosen ? (
            <>
              <strong>선택: {chosen.label}</strong>
              {chosen.detail ? <span className="answers-decide-note">{chosen.detail}</span> : null}
            </>
          ) : (
            <span>선택 없음</span>
          )}
        </span>
        {answer.isError ? <ErrorState error={answer.error} /> : null}
        <span className="decide-bar-end">
          <button type="submit" form="identity-form" className="btn btn-primary btn-lg" disabled={!choice || answer.isPending} aria-busy={answer.isPending || undefined}>
            {answer.isPending ? <Spinner /> : null}
            확인하고 계속
          </button>
        </span>
      </div>
    </div>
  );
}

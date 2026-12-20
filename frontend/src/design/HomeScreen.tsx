// The home screen (design 46, stage 1): uploading is the one thing to do here; the example video is a visible
// second way in; recent work is a list with its status; the steps are the work bar's seven.
import { useState } from "react";
import { Link } from "react-router";
import { ArrowRight, Upload, X } from "lucide-react";
import { STATUS_LABEL, needsUser, relativeTime } from "../lib/format";
import { SceneView } from "../service/scene/SceneView";
import { cx } from "../ui";
import { CASES, RESULT, REVIEW } from "./data";
import type { Look } from "./looks";
import { Frame } from "./Shell";

// the five lines the home screen has today, on the seven steps the work bar shows. The two lines marked new are
// not on any screen yet: they go to the copy table before stage 4.
const STEPS: [string, string][] = [
  ["업로드", "영상을 올립니다. 원본은 그대로 보존됩니다."],
  ["영상 분석", "사람·글자·번호판과 장면을 찾습니다."],
  ["대상 확인", "같은 사람인지 확실하지 않은 대상만 확인합니다."],
  ["법적 판단", "법적 판단에 필요한데 영상으로 알 수 없는 사실만 묻습니다."],
  ["계획 검토", "처리마다 판단 이유와 근거, 변경 영향을 보고 직접 고칩니다."],
  ["감사", "다른 모델이 수정된 계획을 다시 검증합니다."],
  ["결과", "출력 영상과 초 단위 보고서를 받고 검증 결과를 확인합니다."],
];

// what the list looks like with work in every state: the captured case and two made-up neighbours
const RECENT = [
  { id: "r1", title: "매장 홍보 영상 2차.mp4", status: "AWAITING_REVIEW" as const, createdAt: new Date(Date.now() - 14 * 60_000).toISOString() },
  { id: CASES[0]?.id ?? "r2", title: CASES[0]?.title ?? "카페 인터뷰 (예시 영상)", status: "COMPLETED" as const, createdAt: new Date(Date.now() - 3 * 3_600_000).toISOString() },
  { id: "r3", title: "행사 스케치_최종.mov", status: "ANALYZING" as const, createdAt: new Date(Date.now() - 2 * 60_000).toISOString() },
];

export function HomeScreen({ look }: { look: Look }) {
  const [sample, setSample] = useState(false);
  const [notice, setNotice] = useState(false);
  const decisions = RESULT.plan?.decisions ?? REVIEW.plan?.decisions ?? [];
  return (
    <Frame look={look} screen="home">
      <main className="dz-main dz-home">
        <section className="dz-home-main" aria-labelledby="dz-home-title">
          <h1 id="dz-home-title" className="dz-home-title">
            새 작업
          </h1>
          <form
            className="dz-new"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              setNotice(true);
            }}
          >
            {sample ? (
              <div className="dz-source">
                <span className="dz-source-thumb" aria-hidden="true">
                  <SceneView compact t={12} mode="original" />
                </span>
                <span className="dz-source-text">
                  <strong>카페 인터뷰 (예시 영상)</strong>
                  <span>01:12 · 인터뷰 대상 1명, 직원 1명, 창밖 차량 1대</span>
                </span>
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setSample(false)}>
                  <X size={14} aria-hidden="true" />
                  빼기
                </button>
              </div>
            ) : (
              <label className="dz-drop">
                <Upload size={22} aria-hidden="true" />
                <span className="dz-drop-title">영상 파일을 끌어다 놓거나 눌러서 고르세요</span>
                <span className="dz-drop-hint">MP4 · MOV · MKV, 5분 이하. 원본은 그대로 보존됩니다.</span>
                <input type="file" accept="video/*,.mov,.mkv" className="sr-only" />
              </label>
            )}
            <div className="dz-submit">
              <button type="submit" className="btn btn-primary btn-lg dz-btn-go" disabled={!sample} aria-disabled={!sample}>
                분석 시작
              </button>
              <span className="dz-submit-note" role="status">
                {notice ? "시안 화면이라 작업을 만들지 않습니다." : sample ? "" : "영상을 먼저 고르세요."}
              </span>
            </div>
          </form>

          <section className="dz-sample" aria-labelledby="dz-sample-title">
            <div className="dz-sample-text">
              <h2 id="dz-sample-title" className="dz-aside-title">
                올릴 영상이 없다면
              </h2>
              <p>예시 영상(카페 인터뷰 · 01:12)으로 진행해 보세요.</p>
              <button type="button" className="btn btn-secondary" onClick={() => setSample(true)} disabled={sample}>
                예시 영상으로 진행
              </button>
            </div>
            {look.id === "c" ? (
              <div className="dz-sample-strip" aria-hidden="true">
                {[6, 14, 30, 44, 54, 66].map((at) => (
                  <span key={at} className="dz-sample-cell">
                    <SceneView compact t={at} mode="output" decisions={decisions} />
                  </span>
                ))}
              </div>
            ) : (
              <div className="dz-sample-still" aria-hidden="true">
                <SceneView compact t={14} mode="output" decisions={decisions} />
                {look.id === "b" ? (
                  <>
                    <span className="dz-gtag is-required dz-sample-tag is-one">
                      <span className="dz-gtag-word">필요</span>
                      <span className="dz-gtag-code">제17조①</span>
                    </span>
                    <span className="dz-gtag is-required dz-sample-tag is-two">
                      <span className="dz-gtag-word">필요</span>
                      <span className="dz-gtag-code">제2조 1호 가목</span>
                    </span>
                  </>
                ) : null}
              </div>
            )}
          </section>
        </section>

        <aside className="dz-home-aside">
          <section aria-labelledby="dz-recent-title">
            <h2 id="dz-recent-title" className="dz-aside-title">
              최근 작업
            </h2>
            <ul className="dz-recent">
              {RECENT.map((item) => {
                const attention = needsUser(item.status);
                return (
                  <li key={item.id}>
                    <Link to={`/design/${look.id}/${item.status === "COMPLETED" ? "result" : "review"}`} className={cx("dz-recent-item", attention && "needs-user")}>
                      <span className="dz-recent-name">{item.title}</span>
                      <span className={cx("dz-recent-status", attention && "is-waiting", item.status === "COMPLETED" && "is-done")}>{STATUS_LABEL[item.status]}</span>
                      <span className="dz-recent-when">{relativeTime(item.createdAt)}</span>
                      <ArrowRight size={15} aria-hidden="true" className="dz-recent-go" />
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
          <section aria-labelledby="dz-how-title">
            <h2 id="dz-how-title" className="dz-aside-title">
              진행 순서
            </h2>
            <ol className="dz-how">
              {STEPS.map(([name, text], i) => (
                <li key={name}>
                  <span className="dz-step-mark" aria-hidden="true">
                    {i + 1}
                  </span>
                  <strong>{name}</strong>
                  <span>{text}</span>
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </main>
    </Frame>
  );
}

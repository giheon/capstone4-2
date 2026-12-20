// /design: the three looks side by side (design 46, stage 1), with what each one is made of and what could go
// wrong with it, and a way into every screen built for it.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useRuns } from "../api/hooks";
import { LOOKS } from "./looks";

const SHARED = [
  "머리줄 48px와 한 줄 작업 바 48px. 작업 영역은 화면 위에서 96px 아래에 시작합니다.",
  "왼쪽은 영상과 대상 타임라인(목록 겸용)이고 화면에 붙어 있습니다. 행이 다섯을 넘으면 타임라인만 그 자리에서 스크롤하고, 목록 끝에 아래에 남은 건수가 보입니다.",
  "오른쪽은 고른 대상의 판단입니다. 분석 권고 → 판단 이유 → 근거 → 처리 → 변경 영향(처리를 바꾼 뒤) → 확인 사항 순서로 읽어 내려갑니다. 근거에는 판단 문장 끝 표시와 같은 번호가 붙습니다.",
  "처리 조작 줄은 판단 이유가 길어 화면 아래로 밀리면 결정 바 위에 붙어 있다가, 스크롤이 제자리에 닿으면 풀립니다.",
  "처리를 바꾸면 분석 권고와 사용자 수정이 판단과 목록 행 양쪽에 함께 남고, 변경 영향이 바로 보이는 자리로 옵니다.",
  "아래 결정 바에 수정 건수, 법적으로 필요한 모자이크 해제 경고, 감사 요청이 있습니다.",
  "Space 재생 · 일시정지, ← → 1초 이동(Shift와 함께 0.1초), ↑ ↓ 대상 이동. Tab으로 옮겨 간 버튼에서는 Space가 그 버튼을 누릅니다(키보드 기본 동작). 안내는 목록 위 단축키 버튼에 있습니다.",
];

const LIMITS = [
  "모의 백엔드의 예시 영상(그림 장면)으로 만든 화면입니다. 실제 영상의 캔버스 표시는 단계 3에서 확인합니다.",
  "수정은 화면 안에서만 유지되고 서버로 보내지 않습니다. 감사 요청과 분석 시작은 동작하지 않습니다.",
  "사실 탭은 읽기 전용이고, 결과 화면은 요약 · 대상별 판단 · 인용한 근거까지만 옮겼습니다.",
  "시안 나의 영상 위 근거 꼬리표와 시안 다의 장면 조각 띠는 그림 장면에서만 그립니다.",
  "대상 20건은 합성 자료입니다(판단 글은 예시 5건을 되풀이).",
  "창 높이가 700px보다 낮으면 영상 높이 260px를 지키고 대상 타임라인이 그 자리에서 스크롤합니다(1366×650에서 영상 462×260).",
];

/** a live screen at 1440×900, scaled to the width of its card */
function Shot({ src, title }: { src: string; title: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0.3);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => setScale(el.clientWidth / 1440);
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  return (
    <div className="dz-ccard-shot" ref={box}>
      {/* a picture of the screen, not a second copy to operate: the links under it open the real one */}
      <iframe src={src} title={title} loading="lazy" inert style={{ transform: `scale(${scale})` }} />
    </div>
  );
}

export function ComparePage() {
  const runs = useRuns();
  const demo = [...(runs.data ?? [])].reverse().find((r) => r.id.startsWith("demo_") && r.status === "COMPLETED");
  return (
    <div className="app-root theme-service dz-compare">
      <header className="dz-compare-head">
        <p className="dz-compare-where">PrivFrame · 설계 46 · 단계 1</p>
        <h1>화면 개편 시안 비교</h1>
        <p className="dz-compare-lead">
          같은 배치 위에 세 가지 모습을 올렸습니다. 시안이 바꾸는 것은 서체 · 색 · 밀도 · 고유 동작 넷뿐이고, 배치와 조작부는 셋이 같습니다.
        </p>
        <p className="dz-compare-lead dz-compare-decided">
          <strong>방향: 나 · 근거 붙은 모자이크</strong> (2026-12-19, 위임받은 결정). 기반(단계 2)을 이 방향으로 만듭니다. 방향 결정이고 마감 승인이 아니어서 관문 2에서 뒤집을 수 있습니다. 가 · 다는 비교용으로 그대로 둡니다.
        </p>
      </header>

      <main className="dz-compare-main">
        <section className="dz-compare-grid" aria-label="시안">
          {LOOKS.map((look) => (
            <article key={look.id} className="dz-ccard" aria-labelledby={`dz-ccard-${look.id}`}>
              <Shot src={`/design/${look.id}/review?bare=1`} title={`시안 ${look.letter} 계획 검토 미리보기`} />
              <h2 id={`dz-ccard-${look.id}`}>
                <span className="dz-ccard-letter">{look.letter}</span> {look.name}
              </h2>
              <p className="dz-ccard-source">{look.source}</p>
              <p className="dz-ccard-thesis">{look.thesis}</p>
              <dl className="dz-ccard-facts">
                <div>
                  <dt>색과 뜻</dt>
                  <dd>
                    <ul className="dz-swatches">
                      {look.colours.map((colour) => (
                        <li key={colour.name}>
                          <span className="dz-swatch" style={{ background: colour.value }} aria-hidden="true" />
                          <span>
                            <strong>{colour.name}</strong> {colour.job}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </dd>
                </div>
                <div>
                  <dt>서체</dt>
                  <dd>{look.type}</dd>
                </div>
                <div>
                  <dt>밀도</dt>
                  <dd>{look.density}</dd>
                </div>
                <div>
                  <dt>고유 동작</dt>
                  <dd>{look.signature}</dd>
                </div>
                <div>
                  <dt>위험</dt>
                  <dd>{look.risk}</dd>
                </div>
              </dl>
              <nav className="dz-ccard-links" aria-label={`시안 ${look.letter} 화면`}>
                <Link to={`/design/${look.id}/review`}>계획 검토</Link>
                <Link to={`/design/${look.id}/review?state=released`}>해제 경고</Link>
                <Link to={`/design/${look.id}/review?state=many`}>대상 20건</Link>
                <Link to={`/design/${look.id}/result`}>결과</Link>
                <Link to={`/design/${look.id}/home`}>홈</Link>
                <Link to={`/design/${look.id}/lab/runs`}>실험실 실행 목록</Link>
                {demo ? <Link to={`/design/${look.id}/lab/runs/${demo.id}`}>실험실 토폴로지</Link> : null}
              </nav>
            </article>
          ))}
        </section>

        <section className="dz-compare-notes">
          <div>
            <h2>세 시안이 같은 것</h2>
            <ul>
              {SHARED.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
          <div>
            <h2>시안의 한계</h2>
            <ul>
              {LIMITS.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
          <div>
            <h2>후보를 정한 과정</h2>
            <ul>
              <li>가는 계획에서 고정한 현행 정돈, 나는 제가 고른 방향, 다는 방향 절차의 무작위 배정(일곱 후보 중 여섯째)입니다.</li>
              <li>계획에 있던 &lsquo;판결문&rsquo;은 고르신 피할 모습(법률사무소 홈페이지: 세리프와 권위 연출)과 위험이 겹쳐 뺐습니다.</li>
              <li>절차가 낸 외부 후보 여섯 중 &lsquo;공항 사인 체계&rsquo;만 견줄 만했습니다(누구나 읽는 안내 표지). 짓지는 않았고, 셋이 다 맞지 않으면 다시 도출할 때의 첫 후보입니다.</li>
              <li>실험실은 고른 시안의 어두운 짝을 씁니다. 지금은 토큰만 바꿔 실제 화면에 입혔습니다.</li>
            </ul>
          </div>
        </section>
      </main>
    </div>
  );
}

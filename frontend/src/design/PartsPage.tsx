// /design/parts: the foundations of design 46 stage 2 on one page. The tokens the service theme is made of and
// the standard parts, each with its name and its states, drawn with the service's own sheets (no mock-up styles).
// It is a specimen to check against, not a screen of the product: development only, like the rest of /design.
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { AlertTriangle, CheckCircle2, Info, Plus, RotateCcw, ShieldAlert } from "lucide-react";
import type { CaseDetail, CaseStatus } from "../api/contract";
import { type StepId, WorkBar } from "../service/CasePage";
import { BrandMark, MockBadge, TabList, cx } from "../ui";
import { RESULT, REVIEW } from "./data";
import "./parts.css";

const COLOURS: [string, string, string][] = [
  ["--ink", "먹", "글자, 주 동작, 선택한 것, 틀"],
  ["--ink-2", "먹 2", "본문 다음 글자"],
  ["--muted", "흐린 먹", "부가 글자, 단위"],
  ["--line-2", "선 2", "조작부 테두리"],
  ["--line", "선", "면을 나누는 가는 선"],
  ["--surface-3", "면 3", "꼬리표 바탕, 눌린 자리"],
  ["--surface-2", "면 2", "한 단 물러난 면"],
  ["--surface", "면", "작업면"],
  ["--ground", "인장 파랑", "법적 근거에만"],
  ["--ground-soft", "인장 파랑 옅음", "해석 등급 근거의 바탕"],
  ["--err", "경고 빨강", "법적 필요 해제와 오류에만"],
  ["--warn", "확인 주황", "사용자 응답 · 확인 필요"],
  ["--ok", "완료 초록", "끝난 것, 연결됨"],
];

const TYPE: [string, string, string][] = [
  ["--fs-title", "제목", "처리 계획을 검토해 주세요"],
  ["--fs-section", "절 제목", "판단 이유"],
  ["--fs-body", "읽는 글", "동의하지 않은 직원의 얼굴은 영상에서 그 사람을 알아볼 수 있게 하므로 모자이크가 필요합니다."],
  ["--fs-ui", "조작부 · 이름표", "처리 방식 · 형태 · 구간"],
  ["--fs-small", "부가 글 · 표 칸", "00:05.0 ~ 00:38.0 · 타원"],
  ["--fs-note", "표시 · 건수 · 설명", "문장 끝의 표시를 누르면 그 문장이 기댄 자료가 보입니다."],
];

const SPACE = ["--s-1", "--s-2", "--s-3", "--s-4", "--s-5", "--s-6", "--s-8", "--s-10", "--s-12"];

/** the same case in the states the work bar has to tell apart */
const STATES: { id: string; name: string; status: CaseStatus; step: StepId; ended?: boolean; live: boolean; patch?: Partial<CaseDetail>; canPause?: boolean }[] = [
  { id: "running", name: "진행 중", status: "ANALYZING", step: "analyze", live: true },
  { id: "waiting", name: "응답 필요", status: "AWAITING_REVIEW", step: "review", live: true },
  { id: "audit", name: "응답 필요 · 단계 이름이 짧을 때", status: "AWAITING_AUDIT_CONFIRM", step: "audit", live: true },
  { id: "skipped", name: "대상 확인이 필요 없던 작업", status: "AWAITING_REVIEW", step: "review", live: true, patch: { identity: null } },
  { id: "paused", name: "멈춤", status: "PAUSED", step: "legal", live: false },
  { id: "done", name: "완료", status: "COMPLETED", step: "result", live: false },
  { id: "partial", name: "일부 구간만 실행", status: "COMPLETED", step: "legal", ended: true, live: false, patch: { stoppedAfter: "legal_analyst", report: null } },
  { id: "failed", name: "실패", status: "FAILED", step: "legal", live: false, patch: { report: null, error: "법적 판단 단계에서 모델 응답을 받지 못했습니다." } },
  {
    id: "long",
    name: "긴 파일 이름",
    status: "AWAITING_ANSWERS",
    step: "legal",
    live: true,
    patch: { upload: { filename: "2026-12-19_본사_1층_로비_CCTV_원본_카메라03_오전_근무교대_시간대_전체_보관용.mp4", sizeBytes: 48_000_000 } },
  },
  { id: "ways", name: "나가는 길이 모두 있을 때 (실제 백엔드의 구간 실험 실행)", status: "ANALYZING", step: "analyze", live: true, canPause: true, patch: { experimentId: "sx_demo" } },
];

function Part({ id, name, cls, rule, children }: { id: string; name: string; cls?: string; rule: string; children: ReactNode }) {
  return (
    <section className="pt-part" aria-labelledby={`pt-${id}`}>
      <header className="pt-part-head">
        <h3 id={`pt-${id}`}>{name}</h3>
        {cls ? <code className="mono">{cls}</code> : null}
        <p>{rule}</p>
      </header>
      <div className="pt-part-body">{children}</div>
    </section>
  );
}

export function PartsPage() {
  const [tab, setTab] = useState<"decisions" | "facts" | "questions">("decisions");
  const [choice, setChoice] = useState("limited");
  const [method, setMethod] = useState("mosaic");
  return (
    <div className="app-root theme-service pt">
      <header className="app-header">
        <Link to="/" className="brand" aria-label="PrivFrame 홈">
          <BrandMark />
          PrivFrame
        </Link>
        <nav className="category-nav" aria-label="영역">
          <Link to="/design" className="active" aria-current="page">
            기반 견본
          </Link>
          <Link to="/design">시안 비교</Link>
        </nav>
        <div className="header-right">
          <MockBadge title="개발용 견본 화면입니다. 서비스 화면이 아닙니다." />
          <Link to="/" className="btn btn-sm btn-secondary">
            <Plus size={15} aria-hidden="true" />
            <span>새 작업</span>
          </Link>
        </div>
      </header>

      <main className="pt-main">
        <header className="pt-intro">
          <h1>기반 견본</h1>
          <p>
            설계 46 단계 2. 서비스 테마의 토큰과 표준 부품을 한 장에 모았습니다. 방향은 나 · 근거 붙은 모자이크입니다. 화면은 각자의 단계(3~5)에서 이 부품으로 옮겨 가고, 이 장은 그때 대조하는 기준입니다.
          </p>
        </header>

        <h2 className="pt-h">토큰</h2>

        <Part id="colour" name="색" rule="색은 뜻이 있는 곳에만 씁니다. 주 동작과 선택은 먹이고, 파랑은 법적 근거, 빨강은 법적 필요 해제와 오류입니다.">
          <ul className="pt-swatches">
            {COLOURS.map(([token, name, job]) => (
              <li key={token}>
                <span className="pt-swatch" style={{ background: `var(${token})` }} aria-hidden="true" />
                <span className="pt-swatch-name">{name}</span>
                <code className="mono">{token}</code>
                <span className="pt-swatch-job">{job}</span>
              </li>
            ))}
          </ul>
        </Part>

        <Part id="treat" name="처리 표식" rule="모자이크와 유지는 색이 아니라 모양으로 가릅니다. 모자이크는 픽셀 무늬(영상 위에서는 점선), 유지는 빈 테두리(실선)입니다.">
          <div className="pt-row">
            <div className="segmented" role="radiogroup" aria-label="처리 방식">
              {(
                [
                  ["keep", "유지"],
                  ["mosaic", "모자이크"],
                ] as const
              ).map(([id, label]) => (
                <label key={id}>
                  <input type="radio" name="pt-method" value={id} checked={method === id} onChange={() => setMethod(id)} />
                  <span className={cx("seg-swatch", `swatch-${id}`)} aria-hidden="true" />
                  {label}
                </label>
              ))}
            </div>
            <div className="pt-track" aria-label="구간 표식 예">
              <span className="pt-seg seg-mosaic" style={{ left: "6%", width: "38%" }} title="모자이크 구간" />
              <span className="pt-seg seg-keep" style={{ left: "50%", width: "24%" }} title="유지 구간" />
              <span className="pt-seg seg-released" style={{ left: "80%", width: "14%" }} title="법적으로 필요한 모자이크를 푼 구간" />
            </div>
            <span className="pt-caption">모자이크 · 유지 · 법적 필요 해제</span>
          </div>
        </Part>

        <Part id="type" name="글자 역할" rule="규칙은 크기가 아니라 역할을 부릅니다. Pretendard 한 가지, 제목은 굵기 800.">
          <dl className="pt-type">
            {TYPE.map(([token, name, sample]) => (
              <div key={token}>
                <dt>
                  {name} <code className="mono">{token}</code>
                </dt>
                <dd style={{ fontSize: `var(${token})`, fontWeight: token === "--fs-title" ? "var(--fw-title)" : token === "--fs-section" ? 700 : undefined, lineHeight: token === "--fs-body" ? "var(--lh-body)" : undefined }}>{sample}</dd>
              </div>
            ))}
          </dl>
        </Part>

        <Part id="space" name="간격" rule="새로 쓰는 틈과 안쪽 여백은 아홉 단계에서 고릅니다: 4 · 8 · 12 · 16 · 20 · 24 · 32 · 40 · 48. 실험실과 함께 쓰는 옛 부품(버튼, 꼬리표, 탭, 표)의 안쪽 치수는 실험실 단계에서 맞춥니다.">
          <ul className="pt-space">
            {SPACE.map((token) => (
              <li key={token}>
                <span className="pt-space-bar" style={{ width: `var(${token})` }} aria-hidden="true" />
                <code className="mono">{token}</code>
              </li>
            ))}
          </ul>
        </Part>

        <h2 className="pt-h">틀</h2>

        <Part id="workbar" name="작업 바" cls=".workbar" rule="작업 화면마다 머리줄 아래 한 줄. 어느 영상인지, 일곱 단계 중 어디인지, 무엇을 기다리는지. 단계의 상태는 표식과 글자로 말합니다.">
          <div className="pt-bars">
            {STATES.map((state) => {
              const c = { ...(state.status === "COMPLETED" ? RESULT : REVIEW), status: state.status, ...state.patch } as CaseDetail;
              return (
                <figure key={state.id} data-state={state.id}>
                  <figcaption>{state.name}</figcaption>
                  <WorkBar c={c} current={state.step} ended={!!state.ended} live={state.live} canPause={!!state.canPause} />
                </figure>
              );
            })}
          </div>
        </Part>

        <h2 className="pt-h">표준 부품</h2>

        <Part id="btn" name="버튼" cls=".btn" rule="화면의 주 동작 하나만 채운 먹입니다. 나머지는 테두리나 글자만.">
          <div className="pt-row">
            <button type="button" className="btn btn-primary">
              감사 요청
            </button>
            <button type="button" className="btn btn-secondary">
              <RotateCcw size={15} aria-hidden="true" />
              모두 되돌리기
            </button>
            <button type="button" className="btn btn-ghost">
              닫기
            </button>
            <button type="button" className="btn btn-primary" disabled>
              분석 시작
            </button>
          </div>
          <div className="pt-row">
            <button type="button" className="btn btn-sm btn-secondary">
              작게 · 30
            </button>
            <button type="button" className="btn btn-secondary">
              보통 · 36
            </button>
            <button type="button" className="btn btn-lg btn-primary">
              크게 · 40
            </button>
            <button type="button" className="link-button">
              글자 버튼
            </button>
            <a className="link" href="#pt-btn">
              문장 안 링크
            </a>
          </div>
        </Part>

        <Part id="tag" name="꼬리표" cls=".tag" rule="짧은 상태와 분류. 법적으로 필요는 채움, 권고는 테두리. 근거의 권위는 한 색 안에서 무게로: 규범 채움, 해석 옅은 바탕, 참고 테두리.">
          <div className="pt-row">
            <span className="tag">기본</span>
            <span className="tag nec-required">법적으로 필요</span>
            <span className="tag nec-recommended">권고</span>
            <span className="tag authority-1">규범</span>
            <span className="tag authority-2">해석</span>
            <span className="tag authority-3">참고</span>
            <span className="tag fact-answer">사용자 답변</span>
          </div>
          <div className="pt-row">
            <span className="tag severity-high">높음</span>
            <span className="tag severity-medium">보통</span>
            <span className="tag severity-low">낮음</span>
            <span className="pt-caption">감사 소견의 심각도. 빨강을 법적 필요 해제와 오류에만 쓴다는 원칙과 겹치는 자리라, 색은 단계 4(감사 화면)에서 다시 정합니다.</span>
          </div>
        </Part>

        <Part id="notice" name="알림 상자" cls=".notice" rule="한 가지 모양에 색조 넷. 색조는 아이콘과 글로도 말합니다. 빨강은 법적 필요 해제와 오류에만 씁니다.">
          <div className="pt-stack">
            <p className="notice">
              <Info size={16} aria-hidden="true" />
              <span className="notice-body">다시 평가했습니다. 결정은 그대로입니다.</span>
              <button type="button" className="link-button">
                닫기
              </button>
            </p>
            <p className="notice tone-ok">
              <CheckCircle2 size={16} aria-hidden="true" />
              <span className="notice-body">감사 권고 3건을 모두 적용했습니다.</span>
            </p>
            <p className="notice tone-warn">
              <AlertTriangle size={16} aria-hidden="true" />
              <span className="notice-body">
                <strong className="notice-title">우선 확인 사항 2건</strong>
                명찰이 다시 보이는 00:52~00:55 구간도 모자이크가 필요한지 화면에서 확인하세요.
              </span>
            </p>
            <div className="notice tone-err" role="group" aria-label="경고 예">
              <ShieldAlert size={16} aria-hidden="true" />
              <span className="notice-body">
                <strong className="notice-title">법적으로 필요한 모자이크 해제 1건</strong>
                분석이 법적으로 필요하다고 판단한 처리입니다. 이대로 감사를 요청하면 감사 단계에서 요건 충족을 다시 확인합니다.
              </span>
              <button type="button" className="btn btn-sm btn-secondary">
                <RotateCcw size={14} aria-hidden="true" />
                되돌리기
              </button>
            </div>
          </div>
        </Part>

        <Part id="choice" name="선택 카드" cls=".choice" rule="라디오 하나와 그것을 고르면 어떻게 되는지. 고른 카드는 흰 바탕에 먹 테두리와 채운 라디오로 표시합니다. 고를 수 없는 카드는 점선 테두리입니다. 키보드의 위치는 카드 전체에 표시됩니다(Tab으로 들어가 ↑ ↓로 옮겨 보세요).">
          <fieldset className="choice-list pt-choices">
            <legend className="sr-only">공개 범위</legend>
            {(
              [
                ["public", "불특정 다수에게 공개", "유튜브·SNS 공개 게시, 공개 링크"],
                ["limited", "제한된 사람에게 공개", "수업·사내 공유·비공개 링크"],
                ["none", "공개하지 않음", "개인 보관 · 증거 제출"],
              ] as const
            ).map(([id, title, detail]) => (
              <label key={id} className={cx("choice", choice === id && "is-checked")}>
                <input type="radio" name="pt-choice" value={id} checked={choice === id} onChange={() => setChoice(id)} />
                <span className="choice-text">
                  <span className="choice-title">{title}</span>
                  <span className="choice-detail">{detail}</span>
                </span>
              </label>
            ))}
            <label className={cx("choice choice-quiet", choice === "unknown" && "is-checked")}>
              <input type="radio" name="pt-choice" value="unknown" checked={choice === "unknown"} onChange={() => setChoice("unknown")} />
              <span className="choice-text">
                <span className="choice-title">모름</span>
                <span className="choice-detail">안전한 쪽으로 가정합니다</span>
              </span>
            </label>
            <label className="choice choice-quiet">
              <input type="radio" name="pt-choice" value="later" disabled />
              <span className="choice-text">
                <span className="choice-title">나중에 답하기</span>
                <span className="choice-detail">이 질문은 지금 답해야 합니다</span>
              </span>
            </label>
          </fieldset>
        </Part>

        <Part id="tabs" name="탭" cls=".tabs" rule="← → Home End로 옮겨 갑니다. 탭 순서에는 고른 탭 하나만 들어갑니다.">
          <TabList
            label="검토 항목"
            idPrefix="pt-tab"
            panelId="pt-tabpanel"
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "decisions", label: "결정", count: 5 },
              { id: "facts", label: "사실", count: 3 },
              { id: "questions", label: "미답 질문", count: 1, attention: true },
            ]}
          />
          <div id="pt-tabpanel" role="tabpanel" aria-labelledby={`pt-tab-${tab}`} className="pt-tabpanel" tabIndex={0}>
            {tab === "decisions" ? "결정 5건" : tab === "facts" ? "사실 3건" : "미답 질문 1건"}
          </div>
        </Part>

        <Part id="dlist" name="구분 목록" cls=".dlist" rule="카드를 쌓는 대신 가는 선으로 행을 나눕니다.">
          <ul className="dlist">
            <li>
              <span className="dlist-main">
                <strong>카페 인터뷰 (예시 영상)</strong>
              </span>
              <span className="tag severity-medium">검토 필요</span>
              <span className="dlist-end num">3분 전</span>
            </li>
            <li>
              <span className="dlist-main">
                <strong>lobby-cam-0412.mp4</strong>
              </span>
              <span className="tag">완료</span>
              <span className="dlist-end num">어제</span>
            </li>
          </ul>
        </Part>

        <Part id="kv" name="키–값 목록" cls=".kv" rule="짧은 사실 여러 개. 이름 칸은 가장 긴 이름에 맞춥니다.">
          <dl className="kv">
            <dt>길이</dt>
            <dd className="num">1분 12초</dd>
            <dt>해상도</dt>
            <dd className="num">1920×1080 · 29.97 fps</dd>
            <dt>처리</dt>
            <dd>모자이크 3건 · 유지 2건</dd>
          </dl>
        </Part>

        <Part id="table" name="표" cls=".table" rule="수치는 오른쪽 정렬과 같은 폭 숫자. 머리 칸은 한 단 물러난 면.">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">대상</th>
                  <th scope="col">첫 권고</th>
                  <th scope="col">최종</th>
                  <th scope="col" className="num">
                    구간(초)
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>직원 얼굴</td>
                  <td>모자이크</td>
                  <td>모자이크</td>
                  <td className="num">42.0</td>
                </tr>
                <tr>
                  <td>번호판</td>
                  <td>모자이크</td>
                  <td>
                    모자이크 <span className="cell-note">구간 41.0~48.5초 → 40.0~48.7초</span>
                  </td>
                  <td className="num">8.7</td>
                </tr>
              </tbody>
            </table>
          </div>
        </Part>

        <Part id="decide" name="결정 바" cls=".decide-bar" rule="무엇을 바꿨는지와 이 화면의 동작 하나. 화면 아래에 붙어 늘 손이 닿습니다(이 장의 아래 끝에 있는 것이 견본입니다).">
          <p className="pt-caption">아래로 내려가도 화면 끝에 붙어 있습니다.</p>
        </Part>
      </main>

      <footer className="decide-bar" aria-label="결정 바 견본">
        <div className="decide-bar-summary">
          <strong>수정 1건</strong>
          <span>미답 질문 0</span>
        </div>
        <div className="decide-bar-end">
          <button type="button" className="btn btn-lg btn-secondary">
            <RotateCcw size={15} aria-hidden="true" />
            모두 되돌리기
          </button>
          <button type="button" className="btn btn-lg btn-primary">
            감사 요청
          </button>
        </div>
      </footer>
    </div>
  );
}

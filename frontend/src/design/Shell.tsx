// The frame every mock-up screen sits in (design 46, stage 1): the top header and the one-line work bar that
// replaces the case header and the stepper. The same for every look.
import type { ReactNode } from "react";
import { Link, NavLink, useSearchParams } from "react-router";
import { Activity, Check, Plus } from "lucide-react";
import type { CaseDetail } from "../api/contract";
import { STATUS_LABEL } from "../lib/format";
import { BrandMark, MockBadge, cx } from "../ui";
import { LOOKS, type Look } from "./looks";

export type Screen = "review" | "result" | "home";
export type Variant = "default" | "released" | "many";

const STEPS = ["업로드", "영상 분석", "대상 확인", "법적 판단", "계획 검토", "감사", "결과"];
const SCREENS: [Screen, string][] = [["review", "계획 검토"], ["result", "결과"], ["home", "홈"]];
const VARIANTS: [Variant, string][] = [["default", "기본"], ["released", "해제 경고"], ["many", "대상 20건"]];

const path = (look: string, screen: Screen, variant: Variant = "default") => `/design/${look}/${screen}${variant === "default" ? "" : `?state=${variant}`}`;

/** which look, screen and state is shown: only on the mock-ups, never part of a look (hidden with ?bare=1 for captures) */
function Switcher({ look, screen, variant }: { look: Look; screen: Screen; variant: Variant }) {
  return (
    <nav className="dz-switch" aria-label="시안 전환">
      <Link to="/design" className="dz-switch-home">
        시안 비교
      </Link>
      <span className="dz-switch-group">
        {LOOKS.map((l) => (
          <Link key={l.id} to={path(l.id, screen, variant)} className={cx(l.id === look.id && "is-on")} aria-current={l.id === look.id ? "page" : undefined} title={l.name}>
            {l.letter}
          </Link>
        ))}
      </span>
      <span className="dz-switch-group">
        {SCREENS.map(([id, label]) => (
          <Link key={id} to={path(look.id, id)} className={cx(id === screen && "is-on")}>
            {label}
          </Link>
        ))}
      </span>
      {screen === "review" ? (
        <span className="dz-switch-group">
          {VARIANTS.map(([id, label]) => (
            <Link key={id} to={path(look.id, "review", id)} className={cx(id === variant && "is-on")}>
              {label}
            </Link>
          ))}
        </span>
      ) : null}
    </nav>
  );
}

/** the seven steps on one line: done steps carry a check, the current one its number and name in full */
function Steps({ current, done }: { current: number; done: boolean }) {
  return (
    <nav className="dz-steps" aria-label="진행 단계">
      <ol>
        {STEPS.map((label, i) => {
          const isDone = done || i < current;
          const isCurrent = !done && i === current;
          return (
            <li key={label} className={cx("dz-step", isDone && "is-done", isCurrent && "is-current")} aria-current={isCurrent ? "step" : undefined}>
              <span className="dz-step-mark" aria-hidden="true">
                {isDone ? <Check size={11} strokeWidth={3} /> : i + 1}
              </span>
              <span className="dz-step-label">{label}</span>
              {isDone ? <span className="sr-only"> 완료</span> : null}
            </li>
          );
        })}
      </ol>
      <span className="dz-steps-short num">
        {done ? STEPS.length : current + 1} / {STEPS.length} {STEPS[done ? STEPS.length - 1 : current]}
      </span>
    </nav>
  );
}

interface FrameProps {
  look: Look;
  screen: Screen;
  variant?: Variant;
  /** the case the work bar is about; the home screen has none */
  c?: CaseDetail;
  children: ReactNode;
}

export function Frame({ look, screen, variant = "default", c, children }: FrameProps) {
  const [params] = useSearchParams();
  const bare = params.get("bare") === "1";
  const done = c?.status === "COMPLETED";
  const waiting = c?.status === "AWAITING_REVIEW";
  return (
    <div className={cx("app-root theme-service dz", `look-${look.id}`)} data-screen={screen}>
      <header className="dz-top">
        <Link to="/" className="dz-brand" aria-label="PrivFrame 홈">
          <BrandMark size={18} />
          PrivFrame
        </Link>
        <nav className="dz-nav" aria-label="영역">
          <NavLink to="/" aria-current="page" className="is-on">
            서비스
          </NavLink>
          <NavLink to="/lab">실험실</NavLink>
        </nav>
        {bare ? <span className="dz-top-gap" /> : <Switcher look={look} screen={screen} variant={variant} />}
        <div className="dz-top-end">
          <MockBadge />
          {screen !== "home" ? (
            <Link to="/" className="btn btn-sm dz-btn-top">
              <Plus size={15} aria-hidden="true" />새 작업
            </Link>
          ) : null}
        </div>
      </header>
      {c ? (
        <div className="dz-workbar">
          <div className="dz-case">
            <h1 className="dz-case-title">{c.title}</h1>
            <span className={cx("dz-case-status", waiting && "is-waiting", done && "is-done")}>{STATUS_LABEL[c.status]}</span>
          </div>
          <Steps current={done ? 6 : 4} done={done} />
          <div className="dz-workbar-end">
            <Link to="/lab/runs" className="dz-workbar-link">
              <Activity size={14} aria-hidden="true" />
              실험실에서 보기
            </Link>
          </div>
        </div>
      ) : null}
      {children}
    </div>
  );
}

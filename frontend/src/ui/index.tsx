import type { KeyboardEvent, ReactNode } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import type { Authority, Citation, CitationUse, Fact } from "../api/contract";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export function BrandMark({ size = 20 }: { size?: number }) {
  // a frame whose lower-right corner is covered: the product in one glyph
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" aria-hidden="true">
      <rect x="1.5" y="1.5" width="17" height="17" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <rect x="9" y="9" width="8.5" height="8.5" rx="1" fill="currentColor" />
    </svg>
  );
}

export function Spinner({ size = 14, label }: { size?: number; label?: string }) {
  return (
    <span className="spinner" role={label ? "status" : undefined} aria-label={label}>
      <Loader2 size={size} aria-hidden="true" />
    </span>
  );
}

const AUTHORITY_LABEL: Record<Authority, string> = { 1: "규범", 2: "해석", 3: "참고" };

function AuthorityTag({ level }: { level: Authority }) {
  return (
    <span className={`tag authority-${level}`} title={`권위 등급 ${level}`}>
      {AUTHORITY_LABEL[level]}
    </span>
  );
}

const USE_LABEL: Record<CitationUse, string> = { supports: "뒷받침", contrary: "반대", distinguished: "구별" };

function UseTag({ use }: { use: CitationUse }) {
  return <span className={cx("tag", "use-tag", `use-${use}`)}>{USE_LABEL[use]}</span>;
}

/**
 * One document. With `showUse`, how the analysis citing it uses it: a contrary or distinguished authority is not a
 * basis, and reads as one if the use is hidden. A merged list says, per document, where and how it was used.
 */
function CitationLine({ citation, showUse }: { citation: Citation; showUse?: boolean }) {
  const comparison = showUse ? citation.comparison : undefined;
  const compared = [comparison?.same && `같은 점: ${comparison.same}`, comparison?.different && `다른 점: ${comparison.different}`].filter(Boolean).join(" · ");
  const uses = citation.uses ?? [];
  return (
    <li className={cx("citation", citation.placeholder && "is-placeholder")} id={citation.ref ? `cite-${citation.ref}` : undefined}>
      <AuthorityTag level={citation.authority} />
      <span className="citation-label">
        {citation.ref ? <span className="mono citation-ref">{citation.ref}</span> : null}
        {citation.label}
        {showUse ? <UseTag use={citation.use ?? "supports"} /> : null}
      </span>
      {citation.dates ? <span className="citation-note citation-dates">{citation.dates}</span> : null}
      {citation.note ? <span className="citation-note">{citation.note}</span> : null}
      {compared ? <span className="citation-note">{compared}</span> : null}
      {uses.length ? (
        <span className="citation-note">
          쓰인 곳{" "}
          {uses.map((u, i) => (
            <span key={`${u.by}-${u.use}`}>
              {i ? " · " : ""}
              <span className="mono">{u.by}</span> {USE_LABEL[u.use]}
            </span>
          ))}
        </span>
      ) : null}
    </li>
  );
}

export function CitationList({ items, empty, showUse }: { items: Citation[]; empty?: string; showUse?: boolean }) {
  if (items.length === 0) return empty ? <p className="muted small">{empty}</p> : null;
  return (
    <ul className="citations">
      {items.map((c) => (
        <CitationLine key={c.id} citation={c} showUse={showUse} />
      ))}
    </ul>
  );
}

/**
 * Where a fact is from: the question it answers. A case stored before facts were only answers may hold others
 * (read off the video, or taken from a memo); those say so in a note of their own, shown as it was stored.
 */
export function FactOrigin({ fact }: { fact: Fact }) {
  if (fact.questionId) return <span className="tag fact-answer">{fact.questionId} 답변</span>;
  return <span className="tag">{(fact as { source?: string }).source ?? "예전 기록"}</span>;
}

export function SeverityTag({ severity }: { severity: "high" | "medium" | "low" }) {
  const label = { high: "심각", medium: "보통", low: "낮음" }[severity];
  return <span className={`tag severity-${severity}`}>{label}</span>;
}

export function RiskTag({ risk }: { risk: "high" | "medium" | "low" | "uncertain" }) {
  const label = { high: "위험 높음", medium: "위험 보통", low: "위험 낮음", uncertain: "불확실" }[risk];
  return <span className={`tag risk-${risk}`}>{label}</span>;
}

export function Meter({ value, max, label, tone }: { value: number; max: number; label?: string; tone?: "accent" | "warn" | "err" }) {
  const ratio = max > 0 ? Math.min(1, value / max) : 0;
  const auto = ratio >= 1 ? "err" : ratio >= 0.8 ? "warn" : "accent";
  return (
    <span className={`meter tone-${tone ?? auto}`} role="meter" aria-valuenow={value} aria-valuemin={0} aria-valuemax={max} aria-label={label}>
      <span className="meter-fill" style={{ width: `${ratio * 100}%` }} />
    </span>
  );
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty-state">
      <p className="empty-title">{title}</p>
      {children ? <div className="empty-body">{children}</div> : null}
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "알 수 없는 오류가 발생했습니다.";
  return (
    <div className="error-state" role="alert">
      <AlertTriangle size={16} aria-hidden="true" />
      <span>{message}</span>
      {onRetry ? (
        <button type="button" className="btn btn-sm btn-secondary" onClick={onRetry}>
          다시 시도
        </button>
      ) : null}
    </div>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="skeleton" aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className="skeleton-line" style={{ width: `${92 - i * 14}%` }} />
      ))}
    </div>
  );
}

export function MockBadge({ title = "M2 모의 백엔드로 동작합니다. 분석 결과는 예시 시나리오입니다." }: { title?: string }) {
  return (
    <span className="mock-badge" title={title}>
      모의<span className="mock-badge-rest">{"\u00a0"}데이터</span>
    </span>
  );
}

export interface TabItem<T extends string> {
  id: T;
  label: ReactNode;
  /** how many things the tab holds, shown beside its name */
  count?: number;
  /** the count is of things that wait for the user */
  attention?: boolean;
}

/**
 * 탭. One tab is in the tab order; ← → Home End move between the tabs and select as they go (the WAI-ARIA tabs
 * pattern with automatic activation). The panel is the caller's: give it role="tabpanel", the id passed as
 * `panelId`, and aria-labelledby={`${idPrefix}-${value}`}.
 */
export function TabList<T extends string>({
  tabs,
  value,
  onChange,
  label,
  idPrefix,
  panelId,
  className,
}: {
  tabs: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  label: string;
  idPrefix: string;
  panelId?: string;
  className?: string;
}) {
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const at = tabs.findIndex((tab) => tab.id === value);
    const moves: Record<string, number> = { ArrowRight: (at + 1) % tabs.length, ArrowLeft: (at + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1 };
    const to = moves[event.key];
    if (to === undefined) return;
    event.preventDefault();
    onChange(tabs[to].id);
    document.getElementById(`${idPrefix}-${tabs[to].id}`)?.focus();
  };
  return (
    <div className={cx("tabs", className)} role="tablist" aria-label={label} onKeyDown={onKeyDown}>
      {tabs.map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          id={`${idPrefix}-${tab.id}`}
          aria-selected={tab.id === value}
          aria-controls={panelId}
          tabIndex={tab.id === value ? 0 : -1}
          className={cx("tab", tab.id === value && "is-active")}
          onClick={() => onChange(tab.id)}
        >
          {tab.label}
          {tab.count !== undefined ? <span className={cx("tab-count num", tab.attention && "is-attention")}>{tab.count}</span> : null}
        </button>
      ))}
    </div>
  );
}

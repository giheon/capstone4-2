// The result (design 46 §5.2, stage 5): the record of a redaction, read as a document. Three parts — the contents,
// the document, and the output picture with the downloads — and the sections of the document in the order of the
// report. The document opens with the output's final state, counted on the screen from the final decisions, then
// what changed since the first recommendation, then the analysis' own summary as what it was before the review.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { CircleCheck, CircleX, TriangleAlert } from "lucide-react";
import type { CaseDetail } from "../../api/contract";
import { seconds } from "../../lib/format";
import { ErrorState, cx } from "../../ui";
import { caseDuration } from "../media";
import { momentOf } from "../review/model";
import { ResultMedia, type Seek } from "./Media";
import { AuditAdvice, Citations, History, Issues, Limits, Measures, Notices, Residual, Script, Verification } from "./Sections";
import { ChangeLog, FinalSummary, FirstSummary } from "./Summary";
import { Targets, foldId } from "./Targets";
import { Toc, useHere } from "./Toc";
import { type Entry, type SectionLink, entriesOf, finalOf, stamp } from "./model";

interface Place {
  el: HTMLElement | null;
  top: number;
  y: number;
}

export function ResultStage({ c }: { c: CaseDetail }) {
  const report = c.report;
  const plan = c.plan;
  const duration = caseDuration(c);
  const entries = useMemo(() => entriesOf(c), [c]);
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set());
  const [seek, setSeek] = useState<Seek>({ at: null, n: 0 });
  // a fold the page is sent to: it is opened, then brought up once it is drawn open
  const [sent, setSent] = useState<{ id: string; n: number } | null>(null);
  /** where the reader was when a time in the text brought the picture up: the control pressed and its place on the screen */
  const [readAt, setReadAt] = useState<Place | null>(null);
  const back = useRef<Place | null>(null);
  const picture = useRef<HTMLElement>(null);

  const guided = Boolean(report?.guide || report?.targets?.length);
  const final = useMemo(() => report ? finalOf(entries, c, report) : null, [entries, c, report]);
  const failed = final?.checks.fail ?? 0;
  // a warning (a local defect left after one more render) completes the case and stays visible (design 41)
  const warned = final?.checks.warn ?? 0;
  const sections = useMemo<SectionLink[]>(() => {
    if (!report) return [];
    // `when` is never defaulted: a section whose data is missing (undefined) must not be listed
    const has = (label: string, id: string, when: unknown, note?: SectionLink["note"]): SectionLink[] => (when ? [{ id, label, note }] : []);
    return [
      ...has("최종 처리 요약", "r-final", true),
      ...has("변경 내역", "r-changes", true),
      ...has("최초 분석 요약", "r-first", report.guide),
      ...has("대상별 판단", "r-targets", report.targets?.length),
      ...has("법적으로 필요한 처리 · 권고하는 처리", "r-measures", guided && report.measures),
      ...has("남는 식별 위험", "r-residual", guided && report.residual?.length),
      ...has("판단의 한계", "r-limits", guided && report.limits?.length),
      ...has("감사 권고", "r-audit", guided && report.audit?.length),
      ...has("쟁점별 분석", "r-issues", guided && report.issues?.length),
      ...has("출력 검증", "r-verify", true, failed ? { text: `실패 ${failed}`, tone: "err" } : warned ? { text: `경고 ${warned}`, tone: "warn" } : undefined),
      ...has("초 단위 스크립트", "r-script", true),
      ...has("쟁점별 분석", "r-issues", !guided && report.issues?.length),
      ...has("질문 · 수정 · 감사 기록", "r-history", true),
      ...has("알아 둘 점", "r-notices", true),
      ...has("인용한 근거", "r-citations", true),
    ];
  }, [report, guided, failed, warned]);
  const [here, go] = useHere(sections.map((s) => s.id));

  // back to the place the reader left, once the way back has gone from the page: the control pressed is put where it
  // was on the screen (the button that is taken away sits above the text on a narrow window, so the place is not a
  // scroll offset), and it gets the focus again
  useLayoutEffect(() => {
    const to = back.current;
    if (!to || readAt) return;
    back.current = null;
    if (to.el?.isConnected) {
      window.scrollBy({ top: to.el.getBoundingClientRect().top - to.top });
      to.el.focus({ preventScroll: true });
    } else window.scrollTo({ top: to.y });
  }, [readAt]);

  useEffect(() => {
    if (!sent) return;
    const target = document.getElementById(sent.id);
    target?.scrollIntoView({ block: "start" });
    target?.querySelector("summary")?.focus({ preventScroll: true });
  }, [sent]);
  // The report arrives after its case is loaded, so the browser may have looked for a linked section too early.
  useEffect(() => {
    const fragment = window.location.hash.slice(1);
    if (!fragment) return;
    let id: string;
    try {
      id = decodeURIComponent(fragment);
    } catch {
      return; // An incomplete percent escape in a shared address has no section to scroll to.
    }
    document.getElementById(id)?.scrollIntoView({ block: "start" });
  }, []);

  if (!report || !plan || !final) return null;
  // a case whose output failed verification is not marked complete, but its report is still worth reading
  const unfinished = c.status === "FAILED" || failed > 0;
  let conclusion = "출력 검증 결과가 기록되지 않았습니다";
  if (failed) conclusion = "출력 검증에 실패한 항목이 있습니다";
  else if (unfinished) conclusion = "작업을 완료하지 못했습니다";
  else if (warned) conclusion = "출력 검증에서 경고가 나왔습니다";
  else if (final.checks.pass) conclusion = `출력 검증 항목 ${final.checks.pass}개를 통과했습니다`;
  else if (final.checks.info) conclusion = "출력 검증에는 참고 항목만 기록됐습니다";
  const finished = stamp(report.finishedAt);

  const toggle = (id: string, isOpen: boolean) =>
    setOpen((now) => {
      if (now.has(id) === isOpen) return now;
      const next = new Set(now);
      if (isOpen) next.add(id);
      else next.delete(id);
      return next;
    });
  /** open a judgment and bring it up */
  const openFold = (id: string) => {
    toggle(id, true);
    go("r-targets");
    setSent((now) => ({ id, n: (now?.n ?? 0) + 1 }));
  };
  /** show a moment on the output picture; the picture is brought to the screen when it is not on it, with the way back */
  const show = (at: number) => {
    setSeek((now) => ({ at, n: now.n + 1 }));
    const frame = picture.current?.querySelector(".player-frame") ?? picture.current;
    if (!frame) return;
    const box = frame.getBoundingClientRect();
    const bars = (document.querySelector(".workbar") ?? document.querySelector(".app-header"))?.getBoundingClientRect().bottom ?? 0;
    if (box.top >= bars && box.bottom <= window.innerHeight) return;
    const pressed = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : null;
    setReadAt({ el: pressed, top: pressed?.getBoundingClientRect().top ?? 0, y: window.scrollY });
    frame.scrollIntoView({ block: "center" });
  };
  const showEntry = (entry: Entry) => {
    const at = momentOf(entry.final, c, duration);
    if (at !== null) show(at);
  };

  return (
    <div className="result">
      {unfinished ? (
        <ErrorState error={new Error(c.error ? `이 작업은 완료로 표시하지 않았습니다. ${c.error}` : "이 작업은 완료로 표시하지 않았습니다.")} />
      ) : null}
      <div className="result-grid">
      <header className="result-head">
        <h2 id="result-title" className="result-title">
          {conclusion}
        </h2>
        <p className={cx("result-state", unfinished ? "is-failed" : warned ? "is-warned" : "is-done")}>
          {unfinished ? <CircleX size={16} aria-hidden="true" /> : warned ? <TriangleAlert size={16} aria-hidden="true" /> : <CircleCheck size={16} aria-hidden="true" />}
          <span className="result-state-word">{failed ? "검증 실패" : unfinished ? "작업 실패" : warned ? `완료 · 검증 경고 ${warned}` : "완료"}</span>
          <span className="result-state-meta num">
            {finished ? `${finished} · ` : ""}처리 시간 {seconds(report.elapsedSec)}
          </span>
        </p>
      </header>
      <Toc sections={sections} here={here} onGo={go} />
      <ResultMedia
        c={c}
        seek={seek}
        unfinished={unfinished}
        canReturn={readAt !== null}
        onReturn={() => {
          back.current = readAt;
          setReadAt(null);
        }}
        frame={picture}
      />
      <article className="rdoc" aria-labelledby="result-title">
        <FinalSummary final={final} onOpen={(entry) => openFold(foldId(entry))} />
        <ChangeLog entries={entries} onOpen={(entry) => openFold(foldId(entry))} />
        {report.guide ? <FirstSummary guide={report.guide} entries={entries} onCard={(card) => openFold(`rt-${card}`)} /> : null}
        {report.targets?.length ? (
          <Targets
            entries={entries}
            refs={report.guide?.refs ?? {}}
            empty={report.guide?.empty ?? {}}
            open={open}
            onToggle={toggle}
            onAll={(ids) => setOpen(new Set(ids))}
            onShow={showEntry}
          />
        ) : null}
        {guided && report.measures ? <Measures measures={report.measures} /> : null}
        {guided && report.residual?.length ? <Residual lines={report.residual} /> : null}
        {guided && report.limits?.length ? <Limits limits={report.limits} /> : null}
        {guided && report.audit?.length ? <AuditAdvice audit={report.audit} /> : null}
        {/* the analyst's own record the cards were written from: after the conclusions, so it is a source, not a second reading */}
        {guided && report.issues?.length ? <Issues issues={report.issues} source={Boolean(report.guide)} /> : null}
        <Verification rows={report.verification} real={Boolean(c.media)} />
        <Script rows={report.script} onShow={(start, end) => show(c.media ? Math.min(duration, start + Math.min(0.5, (end - start) / 2)) : start + 0.5)} />
        {!guided && report.issues?.length ? <Issues issues={report.issues} source={false} /> : null}
        <History lines={report.history} />
        <Notices lines={report.notices} />
        <Citations items={report.citations} />
      </article>
      </div>
    </div>
  );
}

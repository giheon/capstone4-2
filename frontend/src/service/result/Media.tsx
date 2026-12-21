// The output picture with the downloads under it. On a wide window it stays beside the document while it is read,
// so a time pressed in the text moves a picture that is on the screen; on a narrow one it comes before the text.
// It owns the clock: a playing video redraws the picture and nothing of the document.
import { type RefObject, useState } from "react";
import { Download, FileDown, FileText, Undo2 } from "lucide-react";
import type { CaseDetail } from "../../api/contract";
import { api } from "../../api/client";
import { bytes } from "../../lib/format";
import { cx } from "../../ui";
import { CasePlayer, caseDuration } from "../media";

/** a moment the document asks the picture to show: `n` counts the requests, so the same moment can be asked for twice */
export interface Seek {
  at: number | null;
  n: number;
}

interface MediaProps {
  c: CaseDetail;
  seek: Seek;
  /** the output failed its checks: the video is not offered as the thing to take */
  unfinished: boolean;
  /** the page was scrolled to bring the picture up: where the reader was */
  canReturn: boolean;
  onReturn: () => void;
  frame: RefObject<HTMLElement | null>;
}

export function ResultMedia({ c, seek, unfinished, canReturn, onReturn, frame }: MediaProps) {
  const duration = caseDuration(c);
  const [t, setT] = useState(() => (c.media ? Math.min(1, duration / 3) : 12));
  const [view, setView] = useState<"output" | "original">("output");
  const [seen, setSeen] = useState(seek.n);
  if (seen !== seek.n) {
    setSeen(seek.n);
    if (seek.at !== null) setT(Math.min(duration, Math.max(0, seek.at)));
  }
  const report = c.report;
  const plan = c.plan;
  if (!report || !plan) return null;
  const media = c.media;
  return (
    <aside className="result-media" aria-label="출력 영상과 내려받기" ref={frame}>
      <div className="segmented view-toggle" role="radiogroup" aria-label="보기">
        <label>
          <input type="radio" name="result-view" checked={view === "output"} onChange={() => setView("output")} />
          출력
        </label>
        <label>
          <input type="radio" name="result-view" checked={view === "original"} onChange={() => setView("original")} />
          원본
        </label>
      </div>
      <CasePlayer c={c} t={t} onTime={setT} decisions={plan.decisions} mode={view} caption={view === "output" ? "출력 미리보기 · 예시 장면" : "원본 · 예시 장면"} />
      {canReturn ? (
        <button type="button" className="btn btn-sm btn-secondary result-return" onClick={onReturn}>
          <Undo2 size={14} aria-hidden="true" />
          읽던 자리로 돌아가기
        </button>
      ) : null}
      <div className="downloads">
        {media ? (
          media.output ? (
            <a className={cx("btn", unfinished ? "btn-secondary" : "btn-primary", "downloads-video")} href={`${media.output}?download=true`} download={report.output.filename} aria-describedby="video-download-note">
              <Download size={15} aria-hidden="true" />
              출력 영상 · {bytes(report.output.sizeBytes)}
            </a>
          ) : null
        ) : (
          <button type="button" className={cx("btn", unfinished ? "btn-secondary" : "btn-primary", "downloads-video")} disabled aria-describedby="video-download-note">
            <Download size={15} aria-hidden="true" />
            출력 영상 · {bytes(report.output.sizeBytes)}
          </button>
        )}
        {media?.reportHtml ? (
          <a className="btn btn-secondary" href={media.reportHtml} target="_blank" rel="noreferrer">
            <FileText size={15} aria-hidden="true" />
            보고서 열기
          </a>
        ) : null}
        <a className="btn btn-secondary" href={api.reportPdfUrl(c.id)} download>
          <FileDown size={15} aria-hidden="true" />
          보고서 PDF
        </a>
      </div>
      <p id="video-download-note" className="downloads-note">
        {media ? (
          <>
            <span className="mono">{report.output.filename}</span> · {report.output.codec}
            {unfinished ? " · 작업이 완료되지 않은 출력이므로 그대로 게시하지 마세요." : ""}
            {media.output ? "" : " · 출력 파일이 만들어지지 않았습니다."}
          </>
        ) : (
          "모의 백엔드는 영상 파일을 만들지 않습니다."
        )}
      </p>
    </aside>
  );
}

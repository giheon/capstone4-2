import { type DragEvent, type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { ChevronDown, ChevronRight, ChevronUp, CircleAlert, FileVideo, Upload } from "lucide-react";
import type { CaseDetail, CaseSummary } from "../api/contract";
import { useBackendConfig, useCases, useCreateCase, useUploadCase } from "../api/hooks";
import { bytes, needsUser, percent, relativeTime, seconds } from "../lib/format";
import { ErrorState, Skeleton, Spinner } from "../ui";
import { SceneView } from "./scene/SceneView";
import { StatusMark, statusTone, statusWords } from "./statusMark";
import { stepsExplained } from "./steps";
import { type ProbeResult, probeVideo, rememberThumbnail } from "./upload";

type Source = { kind: "file"; file: File; probe: ProbeResult | null } | { kind: "sample" } | null;

/** The video is the only thing the user gives: everything else the analysis needs to know, it asks on the way. */
export function HomePage() {
  const [source, setSource] = useState<Source>(null);
  const [dragging, setDragging] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const config = useBackendConfig();
  const real = config.data?.backend === "real";
  const create = useCreateCase();
  const upload = useUploadCase();
  const navigate = useNavigate();
  const busy = create.isPending || upload.isPending;
  const failure = create.error ?? upload.error;

  const choose = (file: File | undefined) => {
    if (!file) return;
    if (!file.type.startsWith("video/") && !/\.(mov|mp4|mkv|m4v|webm)$/i.test(file.name)) {
      setFileError(`"${file.name}"은(는) 영상 파일이 아닙니다. MP4·MOV·MKV 파일을 골라 주세요.`);
      return;
    }
    setFileError(null);
    setSource({ kind: "file", file, probe: null });
    void probeVideo(file).then((probe) =>
      setSource((current) => (current?.kind === "file" && current.file === file ? { ...current, probe } : current)),
    );
  };

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    choose(event.dataTransfer.files[0]);
  };

  // the backend kind decides how the case is created, so wait for it
  const ready = !!source && !busy && !!config.data;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!ready || !source) return;
    const opened = (detail: CaseDetail) => {
      if (source.kind === "file" && source.probe?.thumbnail) rememberThumbnail(detail.id, source.probe.thumbnail);
      navigate(`/cases/${detail.id}`);
    };
    if (real) {
      create.reset();
      upload.mutate({ file: source.kind === "file" ? source.file : undefined, sample: source.kind === "sample" }, { onSuccess: opened });
      return;
    }
    const body =
      source.kind === "sample"
        ? { filename: "카페_인터뷰.mov", sizeBytes: 44_355_584, sample: true }
        : {
            filename: source.file.name,
            sizeBytes: source.file.size,
            durationSec: source.probe?.durationSec,
            width: source.probe?.width,
            height: source.probe?.height,
            sample: false,
          };
    upload.reset();
    create.mutate(body, { onSuccess: opened });
  };

  const steps = stepsExplained(real);
  const needsSource = !busy && !source;

  return (
    <main id="main-content" tabIndex={-1} className="home">
      <section className="home-main" aria-labelledby="home-title">
        <header className="home-head">
          <h1 id="home-title" className="home-title">
            새 작업
          </h1>
          {/* each sentence keeps together where the line has room for it, so a line does not end one word into the next sentence */}
          <p className="home-lead">
            <span>영상에 찍힌 사람·글자·번호판을 찾아, 대상마다 유지할지 모자이크할지를 법령·판례 근거와 함께 제안합니다.</span>{" "}
            <span>올리는 것은 영상뿐이고, 영상으로 알 수 없는 사실만 진행하면서 묻습니다.</span>
          </p>
        </header>

        <form className={config.data?.sampleAvailable ? "new-case has-example" : "new-case"} onSubmit={submit} noValidate>
          {source === null ? (
            <label
              className={dragging ? "dropzone is-dragging" : "dropzone"}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <Upload size={22} aria-hidden="true" />
              <span className="dropzone-title">영상 파일을 끌어다 놓거나 눌러서 고르세요</span>
              <span className="dropzone-hint">MP4 · MOV · MKV, 5분 이하. 원본은 그대로 보존됩니다.</span>
              <input type="file" accept="video/*,.mov,.mkv" className="sr-only" onChange={(e) => choose(e.target.files?.[0])} />
            </label>
          ) : (
            <SourceCard
              source={source}
              real={real}
              locked={busy}
              onClear={() => {
                // what the server said about this video goes with it
                create.reset();
                upload.reset();
                setSource(null);
              }}
            />
          )}
          {fileError ? <ErrorState error={new Error(fileError)} /> : null}
          {source === null && config.data?.sampleAvailable ? (
            <div className="example-row">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  setFileError(null);
                  setSource({ kind: "sample" });
                }}
              >
                <FileVideo size={15} aria-hidden="true" />
                예시 영상 고르기
              </button>
              <span className="example-note">{real ? "올릴 영상이 없으면, 서버에 준비된 예시 영상으로 끝까지 진행해 볼 수 있습니다." : "올릴 영상이 없으면, 카페 인터뷰(01:12)로 끝까지 진행해 볼 수 있습니다."}</span>
            </div>
          ) : null}

          {config.isError ? <ErrorState error={config.error} onRetry={() => void config.refetch()} /> : null}
          {failure ? <ErrorState error={failure} /> : null}

          <div className="submit-row">
            <button type="submit" className="btn btn-primary btn-lg" disabled={!ready} aria-disabled={!ready} aria-describedby={needsSource ? "submit-note" : undefined}>
              {busy ? <Spinner label="작업 만드는 중" /> : null}
              분석 시작
            </button>
            {needsSource ? (
              <span id="submit-note" className="submit-note">
                영상을 먼저 고르세요.
              </span>
            ) : null}
          </div>
          {busy ? <UploadProgress fraction={upload.isPending ? upload.progress : null} sending={upload.isPending && source?.kind === "file"} sample={source?.kind === "sample"} /> : null}
        </form>
      </section>

      <aside className="home-aside">
        <RecentCases />
      </aside>

      <section className="home-how" aria-labelledby="how-title">
        <div className="how-head">
          <h2 id="how-title" className="home-section-title">
            진행 순서
          </h2>
          <p className="how-legend">
            <span className="tag">응답</span> 표시가 있는 단계에서만 사용자의 답을 기다립니다.
          </p>
        </div>
        {/* the work bar's seven steps, in its notation: a filled number where the case stands (here, the upload), an outlined one for a step to come */}
        <ol className="how-list">
          {steps.map((step, i) => (
            <li key={step.id} className={i === 0 ? "how-step is-here" : "how-step"} aria-current={i === 0 ? "step" : undefined}>
              <span className="step-mark" aria-hidden="true">
                {i + 1}
              </span>
              <span className="how-name">{step.label}</span>
              <span className="how-asks">
                {step.asks ? (
                  <span className="tag">
                    응답<span className="sr-only"> 단계: 사용자의 답을 기다릴 수 있습니다</span>
                  </span>
                ) : null}
              </span>
              <span className="how-text">{step.text}</span>
            </li>
          ))}
        </ol>
      </section>
    </main>
  );
}

/**
 * What is said while the case is being made. The one number is how much of the file the browser has sent, which
 * it measures; once the file is with the server nothing is measured, so the bar stops being a measure and says so.
 */
function UploadProgress({ fraction, sending, sample }: { fraction: number | null; sending: boolean; sample: boolean }) {
  // the mock backend takes no file, and the example video is already on the server: there is nothing to send
  if (!sending) return <p className="upload-progress" role="status">{sample ? "예시 영상으로 작업을 만드는 중입니다." : "작업을 만드는 중입니다."}</p>;
  const sent = (fraction ?? 0) >= 1;
  const value = sent ? 1 : (fraction ?? 0);
  return (
    <div className="upload-progress" role="status">
      <span className="upload-progress-label">
        {sent ? "올렸습니다. 서버가 영상을 확인하고 있습니다." : "영상을 올리는 중입니다."}
        {sent ? null : <span className="num">{percent(value)}</span>}
      </span>
      {sent ? (
        <span className="meter" role="progressbar" aria-label="서버 확인" aria-valuetext="서버가 영상을 확인하는 중">
          <span className="meter-fill is-indeterminate" />
        </span>
      ) : (
        <span className="meter" role="progressbar" aria-label="업로드 진행률" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
          <span className="meter-fill" style={{ width: `${value * 100}%` }} />
        </span>
      )}
    </div>
  );
}

function SourceCard({ source, real, locked, onClear }: { source: Exclude<Source, null>; real: boolean; locked: boolean; onClear: () => void }) {
  if (source.kind === "sample" && real) {
    return (
      <div className="source-card">
        <div className="source-thumb">
          <span className="source-thumb-empty">
            <FileVideo size={22} aria-hidden="true" />
          </span>
        </div>
        <div className="source-meta">
          <span className="source-name">예시 영상</span>
          <span className="source-note">서버에 준비된 예시 영상을 실제 파이프라인으로 분석합니다.</span>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClear} disabled={locked}>
          바꾸기
        </button>
      </div>
    );
  }
  if (source.kind === "sample") {
    return (
      <div className="source-card">
        <div className="source-thumb">
          <SceneView compact t={12} mode="original" />
        </div>
        <div className="source-meta">
          <span className="source-name">카페_인터뷰.mov</span>
          <span className="source-specs num">01:12 · 1920×1080 · 29.97 fps(가변) · HEVC Main 10 · 42.3 MB</span>
          <span className="source-note">예시 영상 · 인터뷰 대상 1명, 직원 1명, 창밖 차량 1대</span>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClear} disabled={locked}>
          바꾸기
        </button>
      </div>
    );
  }
  const { file, probe } = source;
  return (
    <div className="source-card">
      <div className="source-thumb">
        {probe?.thumbnail ? (
          <img src={probe.thumbnail} alt={`${file.name} 첫 장면`} />
        ) : (
          <span className="source-thumb-empty">{probe ? <FileVideo size={22} aria-hidden="true" /> : <Spinner label="미리보기 만드는 중" />}</span>
        )}
      </div>
      <div className="source-meta">
        <span className="source-name">{file.name}</span>
        <span className="source-specs num">
          {[probe?.durationSec ? seconds(probe.durationSec) : null, probe?.width ? `${probe.width}×${probe.height}` : null, bytes(file.size)]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {probe?.error ? <span className="source-note">{real ? `${probe.error} 분석은 서버에서 그대로 진행됩니다.` : probe.error}</span> : null}
        {real ? null : <span className="source-note">모의 백엔드는 파일을 받지 않고, 예시 시나리오의 분석 결과를 보여 줍니다.</span>}
      </div>
      <button type="button" className="btn btn-sm btn-ghost" onClick={onClear} disabled={locked}>
        바꾸기
      </button>
    </div>
  );
}

/** how many cases the list shows before the rest is opened */
const RECENT_SHOWN = 8;

function RecentCases() {
  const cases = useCases();
  const [open, setOpen] = useState(false);
  const all = cases.data ?? [];
  const waiting = all.filter((c) => needsUser(c.status)).length;
  const rest = all.length - RECENT_SHOWN;
  return (
    <section className="recent" aria-labelledby="recent-title">
      <div className="recent-head">
        <h2 id="recent-title" className="home-section-title">
          최근 작업
        </h2>
        {waiting ? (
          <span className="recent-waiting">
            <CircleAlert size={13} strokeWidth={2.25} aria-hidden="true" />
            응답 필요 <span className="num">{waiting}</span>
          </span>
        ) : null}
      </div>
      {cases.isLoading ? <Skeleton lines={3} /> : null}
      {cases.isError ? <ErrorState error={cases.error} onRetry={() => void cases.refetch()} /> : null}
      {cases.data && all.length === 0 ? <p className="recent-empty">아직 작업이 없습니다. 분석을 시작하면 여기에서 진행 상황을 다시 열 수 있습니다.</p> : null}
      {all.length > 0 ? (
        <ul className="dlist recent-list" id="recent-list">
          {(open ? all : all.slice(0, RECENT_SHOWN)).map((c) => (
            <RecentItem key={c.id} c={c} />
          ))}
        </ul>
      ) : null}
      {rest > 0 ? (
        <button type="button" className="btn btn-sm btn-ghost recent-more" aria-expanded={open} aria-controls="recent-list" onClick={() => setOpen(!open)}>
          {open ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
          {open ? `최근 ${RECENT_SHOWN}건만 보기` : `나머지 ${rest}건 보기`}
        </button>
      ) : null}
    </section>
  );
}

/** A case as a row: its name in full, then its state as the work bar says it (the mark and the words) and when it was started. */
function RecentItem({ c }: { c: CaseSummary }) {
  return (
    <li>
      <Link to={`/cases/${c.id}`} className={`recent-item is-${statusTone(c)}`}>
        <span className="recent-title">{c.upload?.filename ?? c.title}</span>
        <span className="recent-meta">
          <span className="recent-state">
            <span className="recent-mark" aria-hidden="true">
              <StatusMark c={c} />
            </span>
            {statusWords(c)}
          </span>
          <span className="recent-when">{relativeTime(c.createdAt)}</span>
        </span>
        <ChevronRight size={15} aria-hidden="true" className="recent-go" />
      </Link>
    </li>
  );
}

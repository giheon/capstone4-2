import { type DragEvent, type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { FileVideo, Upload } from "lucide-react";
import type { CaseDetail } from "../api/contract";
import { useBackendConfig, useCreateCase, useUploadCase } from "../api/hooks";
import { bytes, percent, seconds } from "../lib/format";
import { ErrorState, Spinner } from "../ui";
import { SceneView } from "./scene/SceneView";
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

  return (
    <main id="main-content" tabIndex={-1} className="home">
      <section className="home-main" aria-labelledby="home-title">
        <h1 id="home-title" className="home-title">영상 분석</h1>
        <form className="new-case" onSubmit={submit} noValidate>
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
              <span className="upload-icon"><Upload size={24} strokeWidth={1.75} aria-hidden="true" /></span>
              <span id="video-file-label" className="dropzone-title">영상 파일 선택</span>
              <span id="video-file-formats" className="dropzone-hint">MP4 · MOV · MKV · 최대 5분</span>
              <input type="file" accept="video/*,.mov,.mkv" className="sr-only" aria-labelledby="video-file-label" aria-describedby="video-file-formats" onChange={(e) => choose(e.target.files?.[0])} />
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
          {config.isError ? <ErrorState error={config.error} onRetry={() => void config.refetch()} /> : null}
          {failure ? <ErrorState error={failure} /> : null}

          {source ? (
            <div className="submit-row">
              <button type="submit" className="btn btn-primary btn-lg" disabled={!ready}>
                {busy ? <Spinner label="분석 준비 중" /> : null}
                분석 시작
              </button>
            </div>
          ) : config.data?.sampleAvailable ? (
            <button
              type="button"
              className="btn btn-ghost sample-choice"
              onClick={() => {
                setFileError(null);
                setSource({ kind: "sample" });
              }}
            >
              <FileVideo size={15} aria-hidden="true" />
              예시 영상 사용
            </button>
          ) : null}
          {busy ? <UploadProgress fraction={upload.isPending ? upload.progress : null} sending={upload.isPending && source?.kind === "file"} sample={source?.kind === "sample"} /> : null}
        </form>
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
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClear} disabled={locked}>
          영상 변경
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
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClear} disabled={locked}>
          영상 변경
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
        {real ? null : <span className="source-note">모의 실행 · 예시 결과 사용</span>}
      </div>
      <button type="button" className="btn btn-sm btn-ghost" onClick={onClear} disabled={locked}>
        영상 변경
      </button>
    </div>
  );
}

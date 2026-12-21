// `/lab/experiments`: section experiments — sets of runs over one stretch of the pipeline, one row per set.
// The whole-pipeline evaluation experiments of the later milestone live in PipelineExperiments.tsx.
import { Link, useParams } from "react-router";
import { FlaskConical } from "lucide-react";
import { useExperiments } from "../api/hooks";
import { experimentPath, useSections, useStageExperiments, useVideoSets } from "../api/stage";
import { relativeTime } from "../lib/format";
import { ErrorState, Skeleton } from "../ui";
import { StageExperimentView } from "./StageExperimentView";
import { AsksMark, ExperimentStatus, ProgressBar, RangeGlyph, money, rangeLabel } from "./stageParts";

export function ExperimentsPage() {
  const { experimentId } = useParams();
  return experimentId ? <StageExperimentView id={experimentId} /> : <ExperimentList />;
}

function ExperimentList() {
  const list = useStageExperiments();
  const sections = useSections();
  const sets = useVideoSets();
  const all = sections.data ?? [];
  const noVideos = sets.data !== undefined && !sets.data.some((s) => s.items.length > 0);
  return (
    <main id="main-content" tabIndex={-1} className="lab-page">
      <header className="lab-page-head">
        <h1 className="lab-title">실험</h1>
        <Link to="/lab/experiments/new" className="btn btn-primary">
          <FlaskConical size={15} aria-hidden="true" />새 구간 실험
        </Link>
      </header>

      <section className="lab-section" aria-labelledby="sx-list-title">
        <h2 id="sx-list-title" className="lab-section-title">
          구간 실험{list.data && ` ${list.data.length}개`}
        </h2>
        {list.isLoading ? <Skeleton lines={4} /> : null}
        {list.isError ? <ErrorState error={list.error} onRetry={() => void list.refetch()} /> : null}
        {list.data && list.data.length === 0 ? (
          <div className="empty-state">
            <p className="empty-title">아직 구간 실험이 없습니다</p>
            {noVideos ? <p className="empty-body">실험에 사용할 영상을 데이터셋에 추가하세요.</p> : null}
            <div className="empty-action sx-empty-actions">
              <Link to="/lab/experiments/new" className="btn btn-sm btn-primary">
                새 구간 실험
              </Link>
              {noVideos ? (
                <Link to="/lab/datasets" className="btn btn-sm btn-secondary">
                  영상 데이터셋 만들기
                </Link>
              ) : null}
            </div>
          </div>
        ) : null}
        {list.data && list.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table lab-table sx-list">
              <thead>
                <tr>
                  <th scope="col">실험</th>
                  <th scope="col">구간</th>
                  <th scope="col">기준 프로필</th>
                  <th scope="col" className="num">
                    조합
                  </th>
                  <th scope="col" className="num">
                    영상
                  </th>
                  <th scope="col">실행</th>
                  <th scope="col" className="num">
                    비용
                  </th>
                  <th scope="col">상태</th>
                  <th scope="col">최근 변경</th>
                </tr>
              </thead>
              <tbody>
                {list.data.map((x) => (
                  <tr key={x.id} data-experiment={x.id}>
                    <th scope="row">
                      <Link to={experimentPath(x.id)} className="exp-link">
                        {x.title}
                      </Link>
                      <span className="cell-note mono">{x.id}</span>
                    </th>
                    <td>
                      <span className="sx-range">
                        <RangeGlyph sections={all} from={x.from} to={x.to} />
                        {rangeLabel(all, x.from, x.to)}
                      </span>
                      {x.interactive ? (
                        <span className="cell-note">
                          <AsksMark title="이 구간은 사용자에게 묻습니다. 실행은 한 번에 1건씩 추가하고, 서비스 화면에서 직접 답합니다." />
                        </span>
                      ) : null}
                    </td>
                    <td>
                      <Link to={`/lab/profiles/${x.baseProfile.id}`} className="mono">
                        {x.baseProfile.name}
                      </Link>
                    </td>
                    <td className="num">{x.variants}개</td>
                    <td className="num">{x.items}개</td>
                    <td>
                      <span className="sx-progress-cell">
                        <ProgressBar done={x.progress.done} total={x.progress.total} label={`${x.title} 진행`} />
                        <span className="num">
                          {x.progress.done} / {x.progress.total}건
                        </span>
                      </span>
                      {x.progress.waiting ? <span className="cell-note sx-count-wait">응답 대기 {x.progress.waiting}건</span> : null}
                    </td>
                    <td className="num">
                      {money(x.costUsd)}
                      <span className="cell-note">상한 {money(x.costCapUsd)}</span>
                    </td>
                    <td>
                      <ExperimentStatus status={x.status} waiting={x.progress.waiting} total={x.progress.total} />
                    </td>
                    <td className="muted">{relativeTime(x.updatedAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      <PipelineExperimentsPointer />
    </main>
  );
}

/** the whole-pipeline evaluation experiments of the later milestone: shown only where there is something to open */
function PipelineExperimentsPointer() {
  const old = useExperiments();
  if (!old.data?.length) return null;
  return (
    <section className="lab-section sx-later" aria-labelledby="sx-later-title">
      <h2 id="sx-later-title" className="lab-section-title">
        전체 파이프라인 평가 실험 <span className="tag">모의 데이터</span>
      </h2>
      <div>
        <Link to="/lab/experiments/pipeline" className="btn btn-sm btn-secondary">
          평가 실험 열기
        </Link>
      </div>
    </section>
  );
}

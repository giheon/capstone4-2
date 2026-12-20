import { Link } from "react-router";
import { type DetectionRow, type PartCheck, type RegisteredEvaluator, useEvaluators, usePartChecks, useSections } from "../api/stage";
import { ErrorState, Skeleton } from "../ui";
import { directionText, sectionLabel } from "./stageParts";
import { TableWrap } from "./TableWrap";
import { VideoSets } from "./VideoSets";

export function DatasetsPage() {
  return (
    <main id="main-content" tabIndex={-1} className="lab-page">
      <header className="lab-page-head">
        <div>
          <h1 className="lab-title">데이터셋 · 평가기</h1>
          <p className="lab-lead">
            구간 실험이 돌리는 영상 데이터셋과, 실행이 끝나면 점수를 내는 평가기입니다. 평가셋의 상황 · 정답은 법률 코퍼스나 프롬프트에 들어가지 않고 채점에만 쓰입니다.
          </p>
        </div>
      </header>
      <VideoSets />
      <RegisteredEvaluators />
      <PartChecks />
    </main>
  );
}

/** what scores runs: the evaluators registered on the server (`GET /api/lab/evaluators`) */
function RegisteredEvaluators() {
  const q = useEvaluators();
  const sections = useSections();
  const label = (id: string) => sectionLabel(sections.data, id);
  return (
    <section className="lab-section" aria-labelledby="reg-ev-title">
      <h2 id="reg-ev-title" className="lab-section-title">
        평가기 {q.data?.length ?? "…"}
      </h2>
      <p className="lab-note">
        구간 실험의 실행이 끝나면, 그 실행이 지난 구간을 보는 평가기가 돌아 점수를 냅니다. 점수는 <Link to="/lab/experiments">실험</Link> 화면에서 조합별 · 데이터셋별로 평균됩니다.
        실행이 어느 구간까지 갔느냐에 따라 나오는 지표가 다릅니다.
      </p>
      {q.isLoading ? <Skeleton lines={2} /> : null}
      {q.isError ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : null}
      {q.data && q.data.length === 0 ? <p className="muted small">등록된 평가기가 없습니다.</p> : null}
      {q.data && q.data.length > 0 ? (
        <div className="ev-list" data-testid="registered-evaluators">
          {q.data.map((e) => (
            <EvaluatorCard key={e.id} evaluator={e} sectionLabel={label} />
          ))}
        </div>
      ) : null}
    </section>
  );
}

function EvaluatorCard({ evaluator: e, sectionLabel: label }: { evaluator: RegisteredEvaluator; sectionLabel: (id: string) => string }) {
  // metrics grouped by what they are about (the result, one module); an evaluator that does not say gets one group
  const groups: { name: string; metrics: RegisteredEvaluator["metrics"] }[] = [];
  for (const m of e.metrics) {
    const name = m.module ?? "";
    const group = groups.find((g) => g.name === name);
    if (group) group.metrics.push(m);
    else groups.push({ name, metrics: [m] });
  }
  return (
    <article className="ev-card" data-evaluator={e.id} aria-labelledby={`ev-${e.id}`}>
      <header className="ev-card-head">
        <h3 id={`ev-${e.id}`} className="ev-card-title">
          {e.label}
        </h3>
        <span className="mono muted small">{e.id}</span>
        <span className="ev-card-meta">
          지표 {e.metrics.length} · 보는 구간 {e.sections.map(label).join(" · ")}
        </span>
      </header>
      <p className="ev-card-desc">{e.description}</p>
      <TableWrap label={`${e.label} 지표 표`}>
        <table className="table lab-table ev-metric-table">
          <thead>
            <tr>
              <th scope="col">지표</th>
              <th scope="col">뜻</th>
              <th scope="col">값</th>
              <th scope="col">좋은 방향</th>
            </tr>
          </thead>
          {groups.map((g) => (
            <tbody key={g.name || "all"}>
              {g.name ? (
                <tr className="ev-group">
                  <th scope="colgroup" colSpan={4}>
                    {g.name}
                  </th>
                </tr>
              ) : null}
              {g.metrics.map((m) => (
                <tr key={m.id} data-metric={m.id}>
                  <th scope="row">
                    {m.label}
                    <span className="cell-note mono">{m.id}</span>
                  </th>
                  <td className="ev-meaning">{m.meaning || "—"}</td>
                  <td className="nowrap">{m.unit === "ratio" ? "0–100%" : m.unit === "count" ? "개수" : m.unit || "수"}</td>
                  <td className="nowrap">{directionText(m.direction) || "방향 없음"}</td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </TableWrap>
    </article>
  );
}

const SIDE_LABEL: Record<string, string> = { original: "원본", "960": "960px", "640": "640px" };
const pct = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "—");
const when = (iso: string) => iso.slice(0, 16).replace("T", " ");

/** the fourth axis: parts measured without a run, as the command line last kept them (`GET /api/lab/partchecks`) */
function PartChecks() {
  const q = usePartChecks();
  const detections = (q.data ?? []).filter((c) => c.check === "detect");
  const faces = detections.filter((c) => !c.kinds?.includes("plate"));
  const plates = detections.filter((c) => c.kinds?.includes("plate"));
  const retrieval = (q.data ?? []).filter((c) => c.check === "retrieval");
  return (
    <section className="lab-section" aria-labelledby="part-title">
      <h2 id="part-title" className="lab-section-title">
        부품 검사
      </h2>
      <p className="lab-note">
        파이프라인을 돌리지 않고 부품만 따로 잽니다. 검출기는 정답 박스가 있는 프레임에 그 모델만 돌려 정답 박스를 찾은 비율을, 검색은 데이터마다 고정한 질의로 필수 근거가 위쪽 몇 건 안에
        드는지를 셉니다. 로컬에서 돌고 비용이 들지 않습니다. 다시 재려면 <span className="mono">privframe-eval detect</span> ·{" "}
        <span className="mono">privframe-eval retrieval</span>.
      </p>
      {q.isLoading ? <Skeleton lines={2} /> : null}
      {q.isError ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : null}
      {q.data && q.data.length === 0 ? <p className="muted small">아직 잰 결과가 없습니다.</p> : null}
      {q.data && q.data.length > 0 ? (
        <div className="ev-list" data-testid="part-checks">
          {faces.map((c) => (
            <DetectionCard key={c.name} check={c} title="검출 재현율 · 얼굴 · 사람 · 화면 글자" />
          ))}
          {plates.length ? <PlateCard checks={plates} /> : null}
          {retrieval.map((c) => (
            <RetrievalCard key={c.name} check={c} />
          ))}
        </div>
      ) : null}
    </section>
  );
}

function CheckHead({ title, check, meta }: { title: string; check: PartCheck; meta: string }) {
  return (
    <header className="ev-card-head">
      <h3 className="ev-card-title">{title}</h3>
      <span className="ev-card-meta">
        {meta} · {when(check.at)}
      </span>
    </header>
  );
}

function DetectionCard({ check, title }: { check: PartCheck; title: string }) {
  const sides = check.all?.sides ?? [];
  return (
    <article className="ev-card" data-check={check.name}>
      <CheckHead title={title} check={check} meta={`${Object.values(check.parts).join(" · ")} · 데이터 ${check.items.length}건`} />
      <p className="ev-card-desc">정답 박스 가운데 검출기가 그 프레임에서 찾은 비율. 크기 구간별, 분석 해상도별(지금 파이프라인은 640px).</p>
      <div className="table-wrap">
        <table className="table lab-table ev-metric-table">
          <thead>
            <tr>
              <th scope="col">종류 · 크기</th>
              <th scope="col" className="num">
                정답 박스
              </th>
              {sides.map((s) => (
                <th key={s} scope="col" className="num">
                  {SIDE_LABEL[s] ?? s}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(check.all?.rows ?? []).map((row: DetectionRow) => (
              <tr key={`${row.kind}-${row.bucket}`}>
                <th scope="row">
                  {row.label} <span className="cell-note">{row.bucket}</span>
                </th>
                <td className="num">{row.boxes}</td>
                {sides.map((s) => (
                  <td key={s} className="num">
                    {pct(row.found[s] ?? 0, row.boxes)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}

/** plate detector candidates side by side: one row per candidate and size, at each analysis resolution */
function PlateCard({ checks }: { checks: PartCheck[] }) {
  const sides = checks[0].all?.sides ?? [];
  const latest = checks.map((c) => c.at).sort().at(-1) ?? "";
  return (
    <article className="ev-card" data-check="detect-plate">
      <header className="ev-card-head">
        <h3 className="ev-card-title">검출 재현율 · 번호판 (후보 비교)</h3>
        <span className="ev-card-meta">
          후보 {checks.length} · 데이터 {checks[0].items.length}건 · {when(latest)}
        </span>
      </header>
      <p className="ev-card-desc">정답 번호판 박스 가운데 검출기가 그 프레임에서 찾은 비율. 번호판 높이 구간별, 분석 해상도별.</p>
      <div className="table-wrap">
        <table className="table lab-table ev-metric-table">
          <thead>
            <tr>
              <th scope="col">후보 · 높이</th>
              <th scope="col" className="num">
                정답 박스
              </th>
              {sides.map((s) => (
                <th key={s} scope="col" className="num">
                  {SIDE_LABEL[s] ?? s}
                </th>
              ))}
            </tr>
          </thead>
          {checks.map((c) => (
            <tbody key={c.name}>
              <tr className="ev-group">
                <th scope="colgroup" colSpan={2 + sides.length}>
                  {c.parts.plate ?? c.name}
                </th>
              </tr>
              {(c.all?.rows ?? []).map((row) => (
                <tr key={row.bucket}>
                  <th scope="row">{row.bucket}</th>
                  <td className="num">{row.boxes}</td>
                  {sides.map((s) => (
                    <td key={s} className="num">
                      {pct(row.found[s] ?? 0, row.boxes)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </article>
  );
}

interface RetrievalItem {
  item: string;
  queries: number;
  needed: number;
  found: number;
  notInIndex?: number;
}

function RetrievalCard({ check }: { check: PartCheck }) {
  const items = check.items as RetrievalItem[];
  return (
    <article className="ev-card" data-check={check.name}>
      <CheckHead title={`검색 재현율@${check.k ?? 8}`} check={check} meta={Object.values(check.parts).join(" · ")} />
      <p className="ev-card-desc">
        데이터마다 고정한 질의(상황만 보고 만든 것)를 검색 부품에 넣어, 정답의 필수 근거가 위쪽 {check.k ?? 8}건 안에 한 번이라도 든 비율. 분석가가 한 번에 받는 결과 수와 같은 {check.k ?? 8}건을 봅니다.
      </p>
      <div className="table-wrap">
        <table className="table lab-table ev-metric-table">
          <thead>
            <tr>
              <th scope="col">데이터</th>
              <th scope="col" className="num">
                질의
              </th>
              <th scope="col" className="num">
                필수 근거
              </th>
              <th scope="col" className="num">
                찾음
              </th>
              <th scope="col" className="num">
                재현율
              </th>
              <th scope="col" className="num">
                색인에 없음
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.item}>
                <th scope="row">{it.item}</th>
                <td className="num">{it.queries}</td>
                <td className="num">{it.needed}</td>
                <td className="num">{it.found}</td>
                <td className="num">{pct(it.found, it.needed)}</td>
                <td className="num">{it.notInIndex ?? "—"}</td>
              </tr>
            ))}
            <tr className="ev-group">
              <th scope="row">합계</th>
              <td className="num">{items.reduce((n, it) => n + it.queries, 0)}</td>
              <td className="num">{check.needed}</td>
              <td className="num">{check.found}</td>
              <td className="num">{pct(check.found ?? 0, check.needed ?? 0)}</td>
              <td className="num">{check.notInIndex ?? "—"}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </article>
  );
}

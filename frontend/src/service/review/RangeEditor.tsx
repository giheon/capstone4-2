import type { Range } from "../../api/contract";
import { rangeText } from "../../lib/format";
import { sameRanges } from "./model";

/** The ranges of one decision, each typed as two numbers of seconds. `applied` is what the renderer will really use. */
export function RangeEditor({ ranges, applied, max, disabled, onChange }: { ranges: Range[]; applied: Range[] | undefined; max: number; disabled: boolean; onChange: (r: Range[]) => void }) {
  const set = (i: number, k: 0 | 1, v: number) => {
    const next = ranges.map((r) => [...r] as Range);
    next[i][k] = Math.max(0, Math.min(max, Number.isFinite(v) ? v : 0));
    if (next[i][0] > next[i][1]) next[i] = [next[i][1], next[i][0]];
    onChange(next);
  };
  // the renderer moves a boundary next to where the target appears or disappears onto that moment, and fits every range to whole frames
  const adjusted = applied && !sameRanges(applied, ranges) ? applied : null;
  return (
    <div className="ranges">
      <span className="ranges-label">구간</span>
      {ranges.map(([s, e], i) => (
        <span key={i} className="range">
          <label>
            <span className="sr-only">구간 {i + 1} 시작 (초)</span>
            <input className="input range-input num" type="number" step={0.1} min={0} max={max} value={s} disabled={disabled} onChange={(ev) => set(i, 0, Number(ev.target.value))} />
          </label>
          <span aria-hidden="true">–</span>
          <label>
            <span className="sr-only">구간 {i + 1} 끝 (초)</span>
            <input className="input range-input num" type="number" step={0.1} min={0} max={max} value={e} disabled={disabled} onChange={(ev) => set(i, 1, Number(ev.target.value))} />
          </label>
          <span className="muted small mono num">{rangeText([s, e])}</span>
        </span>
      ))}
      {adjusted ? (
        <p className="ranges-applied" role="status">
          실제 적용 구간 <span className="mono num">{adjusted.length ? adjusted.map(rangeText).join(", ") : "없음"}</span>
          <span className="muted"> · 대상이 나타나고 사라지는 순간과 프레임에 맞춘 값입니다.</span>
        </p>
      ) : null}
    </div>
  );
}

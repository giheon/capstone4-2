import { ArrowRight } from "lucide-react";
import { duration } from "../../lib/format";
import type { Entry } from "./data";
import { spanType, types, type SpanType } from "./semantics";

const tracks: SpanType[] = ["llm", "vlm", "tool", "retrieval"];
export function CallTimeline({ rows, now, open }: { rows: Entry[]; now: number; open: () => void }) {
  const lanes = tracks
    .map((type) => ({
      type,
      calls: rows.filter((r) => (r.events[0].kind === "llm" || r.events[0].kind === "tool.call") && spanType(r) === type),
    }))
    .filter((l) => l.calls.length);
  if (!lanes.length) return null;
  return (
    <section className="ri-scope">
      <header>
        <h3>호출 타임라인</h3>
        <button className="ri-action" onClick={open}>
          시간 분석 <ArrowRight size={13} />
        </button>
      </header>
      {lanes.map(({ type, calls }) => (
        <div className="ri-lane" key={type} data-family={types[type].family}>
          <span>{types[type].label}</span>
          <div className="ri-track" aria-hidden="true">
            {calls.map((r) => {
              const length = r.duration ?? 0;
              const start = r.events[0].kind === "llm" ? Math.max(0, r.t - length) : r.t;
              return (
                <i
                  key={r.seq}
                  data-point={!length || undefined}
                  style={{ left: (100 * start) / Math.max(1, now) + "%", width: (100 * length) / Math.max(1, now) + "%" }}
                />
              );
            })}
          </div>
          <small>{calls.length}회</small>
        </div>
      ))}
      <div className="ri-lane ri-ticks">
        <span />
        <div>
          <span>0초</span>
          <span>{duration(now)}</span>
        </div>
        <span />
      </div>
    </section>
  );
}

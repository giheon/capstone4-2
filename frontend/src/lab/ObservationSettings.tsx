import { titles, useTargets, useTraceLinks, type Destination, type Recording } from "../api/observability";

export function ObservationSettings({ value, set }: { value?: Recording; set: (v: Recording | undefined) => void }) {
  const targets = useTargets().data?.targets;
  if (!targets || !Object.keys(targets).length) return null;
  return <fieldset className="field"><legend>외부 실행 기록</legend>
    <label>기록 수준 <select value={value?.level ?? ""} onChange={e => {
      const level = e.target.value as Recording["level"] | "";
      set(level ? { level, destinations: (value?.destinations ?? []).filter(d => level !== "detail" || targets[d]?.detail) } : undefined);
    }}>
      <option value="">서버 기본 설정</option><option value="off">꺼짐</option><option value="basic">기본 · 수치와 실행 흐름</option><option value="detail">상세 · 텍스트 입력과 응답 포함</option>
    </select></label>
    {value && value.level !== "off" && (Object.keys(targets) as Destination[]).map(d => <label className="check" key={d}>
      <input type="checkbox" checked={value.destinations.includes(d)} disabled={value.level === "detail" && !targets[d]?.detail}
        onChange={e => set({ ...value, destinations: e.target.checked ? [...value.destinations, d] : value.destinations.filter(x => x !== d) })} />{titles[d]}
    </label>)}
  </fieldset>;
}

const statusNames: Record<string,string> = { queued: "전송 대기", unknown: "수신 여부 미확인", rejected: "수신 거절", expired: "전송 기한 종료", queue_full: "대기열 가득 참", delete_pending: "삭제 대기", deleting: "삭제 확인 중", deleted: "보존 기간 종료" };
export function ObservationLinks({ caseId }: { caseId: string }) {
  const targets = useTargets().data?.targets;
  const links = useTraceLinks(caseId, !!targets && Object.keys(targets).length > 0).data;
  if (!links?.length) return null;
  return <div className="field"><strong>외부 실행 기록</strong>{links.map(l => {
    const name = `${titles[l.destination]} · ${l.level === "basic" ? "비용·점수" : "상세 본문"} · ${l.trace.slice(0,8)}`;
    return l.url && l.status === "sent" ? <a key={l.destination+l.trace} href={l.url} target="_blank" rel="noopener noreferrer">{name} ↗</a> :
      <span key={l.destination+l.trace}>{name} · {statusNames[l.status] ?? l.status}</span>;
  })}</div>;
}

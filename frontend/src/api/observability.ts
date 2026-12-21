import { useQuery } from "@tanstack/react-query";
import { request } from "./client";
import { useBackendKind } from "./hooks";

export type Destination = "phoenix" | "langfuse" | "langsmith";
export type Recording = { level: "off" | "basic" | "detail"; destinations: Destination[] };
export const titles = { langfuse: "Langfuse", phoenix: "Phoenix", langsmith: "LangSmith" };
export type Targets = Partial<Record<Destination, { url: string; detail: boolean }>>;
export function useTargets() {
  const backend = useBackendKind();
  return useQuery({ queryKey: ["observation-targets"], enabled: backend === "real",
    queryFn: () => request<{ targets: Targets; inspector?: boolean }>("/observability"), retry: false });
}
type TraceLink = { destination: Destination; level: string; url: string | null; trace: string; status: string };
export function useTraceLinks(caseId: string, enabled: boolean) {
  return useQuery({ queryKey: ["observation-traces", caseId], enabled,
    queryFn: () => request<TraceLink[]>(`/observability/runs/${encodeURIComponent(caseId)}`), refetchInterval: 15000, retry: false });
}

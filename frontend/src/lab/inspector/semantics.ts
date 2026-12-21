import {
  Aperture,
  AudioLines,
  BookOpenText,
  Bot,
  CircuitBoard,
  CornerDownLeft,
  Database,
  GitBranch,
  GitCompareArrows,
  ListChecks,
  MessageSquare,
  MessagesSquare,
  ScanEye,
  SlidersHorizontal,
  Terminal,
  UserRound,
  Waypoints,
  Workflow,
} from "lucide-react";
import type { Entry } from "./data";

export const types = {
  stage: { label: "파이프라인 단계", icon: Workflow, family: "neutral" },
  agent: { label: "에이전트", icon: Bot, family: "model" },
  reasoning: { label: "모델 단계", icon: Waypoints, family: "model" },
  llm: { label: "LLM", icon: CircuitBoard, family: "model" },
  vlm: { label: "VLM", icon: ScanEye, family: "vision" },
  image: { label: "입력 프레임", icon: Aperture, family: "vision" },
  tool: { label: "Tool Call", icon: Terminal, family: "tool" },
  result: { label: "Tool Result", icon: CornerDownLeft, family: "tool" },
  retrieval: { label: "Retrieval", icon: BookOpenText, family: "evidence" },
  question: { label: "질문·답변", icon: MessagesSquare, family: "human" },
  system: { label: "System", icon: SlidersHorizontal, family: "neutral" },
  user: { label: "User", icon: UserRound, family: "human" },
  assistant: { label: "Assistant", icon: MessageSquare, family: "model" },
  toolMessage: { label: "Tool Message", icon: CornerDownLeft, family: "tool" },
  validation: { label: "검증", icon: ListChecks, family: "neutral" },
  state: { label: "상태 변경", icon: GitCompareArrows, family: "neutral" },
  limit: { label: "실행 한도", icon: SlidersHorizontal, family: "neutral" },
  checkpoint: { label: "체크포인트", icon: Database, family: "neutral" },
  edge: { label: "전이", icon: GitBranch, family: "neutral" },
  event: { label: "이벤트", icon: AudioLines, family: "neutral" },
} as const;
export type SpanType = keyof typeof types;
const visualNodes = new Set([
  "perceive/describe_persons",
  "perceive/describe_segments",
  "perceive/check_candidates",
  "legal_analyst/inspect_visual",
]);
export function spanType(row: Entry): SpanType {
  const e = row.events[0];
  switch (e.kind) {
    case "llm":
      return visualNodes.has(e.node) ? "vlm" : "llm";
    case "node.start":
    case "node.end":
      if (e.node.endsWith("/model")) return "reasoning";
      if (row.nodeKind === "agent") return "agent";
      return "stage";
    case "tool.call":
      return ["search_law", "get_document"].includes(e.tool) ? "retrieval" : "tool";
    case "tool.result":
      return "result";
    case "message":
      return e.role === "tool" ? "toolMessage" : e.role;
    case "interrupt":
    case "resume":
    case "renamed":
      return "question";
    case "validator":
      return "validation";
    case "budget":
      return "limit";
    case "state":
    case "run.status":
      return "state";
    case "checkpoint":
      return "checkpoint";
    case "edge":
      return "edge";
    default:
      return "event";
  }
}

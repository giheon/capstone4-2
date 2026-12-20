import type { CaseStatus } from "../api/contract";

export type StepId = "upload" | "analyze" | "identity" | "legal" | "review" | "audit" | "result";

/** The service's seven steps in display order. */
export const STEPS: { id: StepId; label: string }[] = [
  { id: "upload", label: "업로드" },
  { id: "analyze", label: "영상 분석" },
  { id: "identity", label: "대상 확인" },
  { id: "legal", label: "법적 판단" },
  { id: "review", label: "계획 검토" },
  { id: "audit", label: "감사" },
  { id: "result", label: "결과" },
];

export const stepNumber = (id: StepId): number => STEPS.findIndex((step) => step.id === id) + 1;
export const stepLabel = (id: StepId): string => STEPS[stepNumber(id) - 1].label;

/** What happens in a step, in one sentence, and whether the case can wait for the user there (the home's 진행 순서). */
export function stepsExplained(real: boolean): { id: StepId; label: string; text: string; asks: boolean }[] {
  const text: Record<StepId, string> = {
    upload: "영상을 올립니다. 원본은 그대로 보존됩니다.",
    analyze: "사람·글자·번호판과 장면을 찾습니다.",
    identity: "같은 사람인지 확실하지 않은 대상만 묻습니다.",
    legal: "판단에 필요한데 영상으로 알 수 없는 사실만 묻습니다.",
    review: "처리마다 판단 이유와 근거, 변경 영향을 보고 직접 고칩니다.",
    // the real backend's audit checks the plan against the protection requirements; the mock's is a second model
    audit: real ? "수정된 계획이 보호 요건을 모두 충족하는지 다시 검증합니다." : "다른 모델이 수정된 계획을 다시 검증합니다.",
    result: "출력 영상과 초 단위 보고서를 받고 검증 결과를 확인합니다.",
  };
  const asks: StepId[] = ["identity", "legal", "review", "audit"];
  return STEPS.map((step) => ({ ...step, text: text[step.id], asks: asks.includes(step.id) }));
}

/** the statuses a case works through on its own */
export type WorkingStatus = "QUEUED" | "ANALYZING" | "ANALYZING_LEGAL" | "PLANNING" | "AUDITING" | "RENDERING";

export interface WorkingGuide {
  /** what is being done now, in a sentence that ends in ~고 있습니다 */
  title: string;
  /** what this step does with the video */
  does: string;
  /** the step in which the user is asked or shown something next */
  next: StepId;
  /** what that will be */
  asked: string;
}

/**
 * What a case that is working on its own says: what it is doing, and what comes to the user next. No number and
 * no estimate: the run reports lines of what it did, and nothing that measures how far along it is.
 */
export function workingGuide(status: WorkingStatus, real: boolean): WorkingGuide {
  switch (status) {
    case "QUEUED":
      return {
        title: "영상 분석을 시작하려고 준비하고 있습니다",
        does: "작업을 만들었습니다. 곧 영상에서 사람·글자·번호판과 장면을 찾기 시작합니다.",
        next: "identity",
        asked: "같은 사람인지 확실하지 않은 대상이 있으면 묻습니다. 없으면 바로 법적 판단으로 넘어갑니다.",
      };
    case "ANALYZING":
      return {
        title: "영상에서 사람·글자·번호판과 장면을 찾고 있습니다",
        does: "원본은 그대로 두고 분석용 사본에서 찾습니다. 찾은 것은 영상 전체에서 같은 대상끼리 묶습니다.",
        next: "identity",
        asked: "같은 사람인지 확실하지 않은 대상이 있으면 묻습니다. 없으면 바로 법적 판단으로 넘어갑니다.",
      };
    case "ANALYZING_LEGAL":
      return {
        title: "법령과 판례를 찾아 대상마다 유지할지 모자이크할지 판단하고 있습니다",
        does: "찾은 대상마다 관련 법령·판례·가이드를 검색해 판단에 근거를 붙입니다.",
        next: "review",
        asked: "판단에 필요한데 영상으로 알 수 없는 사실이 있으면, 그 전에 이 화면이 질문으로 바뀝니다. 계획 검토에서는 대상마다 판단 이유와 근거를 보고 처리를 직접 고칩니다.",
      };
    case "PLANNING":
      return {
        title: "보호 요건을 구체적인 처리 계획으로 바꾸고 있습니다",
        does: "판단한 결과를 대상별 처리(유지·모자이크)와 그 구간으로 옮깁니다.",
        next: "review",
        asked: "대상마다 판단 이유와 근거, 변경 영향을 보고 처리를 직접 고칩니다.",
      };
    case "AUDITING":
      return {
        title: real ? "수정된 계획이 보호 요건을 모두 충족하는지 다시 검증하고 있습니다" : "다른 모델이 수정된 계획을 다시 검증하고 있습니다",
        does: "검토에서 정한 처리가 대상마다 보호 요건을 채우는지 확인합니다.",
        next: "audit",
        asked: "확인 사항이 나오면 권고를 적용할지 거부할지 정합니다. 없으면 바로 출력 영상을 만듭니다.",
      };
    case "RENDERING":
      return {
        title: "원본에 처리 결과를 입혀 출력 영상을 만들고 있습니다",
        does: "원본 영상에서 정한 구간에 모자이크를 적용합니다. 오디오·자막 스트림은 재인코딩 없이 복사하고, 회전과 색 정보 등 메타데이터도 확인합니다.",
        next: "result",
        asked: "출력 검증을 마치면 이 화면이 결과로 바뀝니다. 처리한 영상과 초 단위 보고서를 받습니다.",
      };
  }
}

/** the step a working status belongs to (the work bar's own rule, for the statuses a case works through on its own) */
export const WORKING_STEP: Record<WorkingStatus, StepId> = {
  QUEUED: "analyze",
  ANALYZING: "analyze",
  ANALYZING_LEGAL: "legal",
  PLANNING: "legal",
  AUDITING: "audit",
  RENDERING: "result",
};

export const isWorking = (status: CaseStatus): status is WorkingStatus => status in WORKING_STEP;

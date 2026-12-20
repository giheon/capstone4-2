import type { CaseDetail } from "../../api/contract";
import { WORKING_STEP, isWorking, workingGuide } from "../steps";
import { ActivityLog, CaseSoFar, NextStep, Progress, WorkingHead } from "./Progress";

/** A case working on its own before the output is made: the analysis of the video, the legal judgment, the planning, the audit. */
export function AnalyzingStage({ c }: { c: CaseDetail }) {
  const status = isWorking(c.status) ? c.status : "ANALYZING";
  // the real backend's audit checks the plan against the protection requirements; the mock's is a second model
  const guide = workingGuide(status, !!c.media);
  return (
    <Progress
      titleId="progress-title"
      main={
        <>
          <WorkingHead id="progress-title" title={guide.title} lead={guide.does} />
          <ActivityLog items={c.activity} />
        </>
      }
      side={
        <>
          <NextStep step={guide.next} here={WORKING_STEP[status] === guide.next}>
            {guide.asked}
          </NextStep>
          <CaseSoFar c={c} />
        </>
      }
    />
  );
}

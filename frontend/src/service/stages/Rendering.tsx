import type { CaseDetail } from "../../api/contract";
import { workingGuide } from "../steps";
import { ActivityLog, CaseSoFar, NextStep, Progress, RenderSteps, WorkingHead } from "./Progress";

/** what the output is checked for before the case is complete: the checks every run makes (the result screen lists them with their values) */
const OUTPUT_CHECKS = [
  "프레임 수 · 프레임별 타임스탬프 일치",
  "오디오 바이트 단위 일치",
  "메타데이터(회전 · 색 정보 · 챕터) 일치",
  "처리 영역 밖 화질(PSNR · SSIM)",
  "정한 구간 전체 프레임의 모자이크 적용",
];

export function RenderingStage({ c }: { c: CaseDetail }) {
  const guide = workingGuide("RENDERING", !!c.media);
  return (
    <Progress
      titleId="progress-title"
      main={
        <>
          <WorkingHead id="progress-title" title={guide.title} lead={guide.does} />
          <RenderSteps steps={c.renderSteps} />
          <ActivityLog items={c.activity} />
        </>
      }
      side={
        <>
          <NextStep step={guide.next} here>
            {guide.asked}
          </NextStep>
          <CaseSoFar c={c} />
          <section className="side-block" aria-labelledby="output-checks-title">
            <h2 id="output-checks-title" className="side-title">
              출력 검증 항목
            </h2>
            <ul className="check-list">
              {OUTPUT_CHECKS.map((check) => (
                <li key={check}>{check}</li>
              ))}
            </ul>
            <p className="next-note">하나라도 실패하면 작업을 완료로 표시하지 않습니다.</p>
          </section>
        </>
      }
    />
  );
}

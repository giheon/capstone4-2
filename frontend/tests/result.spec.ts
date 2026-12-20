// The result screen and the partial result on the mock backend (design 46, stage 5): what the document says, in
// which state. Where things are on the screen at each size is in layout.spec.ts (the last block).
import { type Page, expect, test } from "@playwright/test";
import {
  KEPT_REASON,
  barsBottom,
  changeLog,
  changeRow,
  changeRows,
  finalCount,
  finalSummary,
  firstOrigin,
  firstSummary,
  lightNotice,
  openCaseAs,
  openIssue,
  releaseNotice,
  result,
  resultIssues,
  resultLine,
  resultLines,
  resultMedia,
  resultSection,
  resultState,
  resultStateWord,
  resultTargets,
  resultToc,
  sampleToResult,
  sampleToResultReleased,
  sampleToReview,
  sectionNames,
  stageIn,
  targetOf,
  tocNames,
  tocNote,
  tocBar,
} from "./helpers";

test.use({ viewport: { width: 1440, height: 900 } });

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

const RED = "rgb(192, 39, 30)";
const colorOf = (page: Page, selector: string) => page.locator(selector).first().evaluate((el) => getComputedStyle(el).color);

for (const size of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
  test(`${size.width} px: opening a judgment from a change brings its name and keyboard focus below the navigation`, async ({ page }) => {
    await page.setViewportSize(size);
    await sampleToResult(page);
    const link = changeRow(page, "D-1").getByRole("button", { name: /판단 보기/ });
    await link.focus();
    await page.keyboard.press("Enter");
    const target = targetOf(page, "D-1");
    await expect(target).toHaveAttribute("open", "");
    const title = target.locator("> summary");
    const bar = await tocBar(page).boundingBox();
    const below = bar ? bar.y + bar.height : await barsBottom(page);
    await expect.poll(async () => (await title.boundingBox())!.y).toBeGreaterThanOrEqual(below);
    await expect(title).toBeInViewport({ ratio: 1 });
    await expect(title).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(target.getByRole("button", { name: /장면 보기/ }).first()).toBeFocused();
  });
}

test("the report opens at an encoded section and at its title for a malformed fragment", async ({ page }) => {
  await sampleToResult(page);
  const url = page.url().split("#")[0];
  await page.goto("about:blank");
  await page.goto(`${url}#r-%76erify`);
  await expect(page.getByRole("heading", { name: "출력 검증", exact: true })).toBeInViewport();
  await page.goto("about:blank");
  await page.goto(`${url}#r-%`);
  await expect(page.locator("#result-title")).toBeInViewport();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
});

test("the final state, what changed and the analysis' first summary are three sections, and the old summary is never the final state", async ({ page }) => {
  await sampleToResultReleased(page);
  await stageIn(page);
  // in this order, before the judgments; nothing is called just "요약"
  expect((await sectionNames(page)).slice(0, 4)).toEqual(["최종 처리 요약", "변경 내역", "최초 분석 요약", "대상별 판단"]);
  await expect(page.getByRole("heading", { name: "요약", exact: true })).toHaveCount(0);

  // the final state is counted from the final decisions: the name tag is kept, the audit's tattoo mask is in
  await expect(finalCount(page, "모자이크")).toHaveText("3건 (법적으로 필요 1 · 권고 1 · 감사에서 더함 1)");
  await expect(finalCount(page, "유지")).toHaveText("3건");
  await expect(finalCount(page, "감사 권고")).toHaveText("적용 3건 · 위험 수용 1건");
  // the example's nine checks: eight passed and one reference figure (VMAF)
  await expect(finalCount(page, "출력 검증")).toHaveText(/^통과 8\s*,?\s*참고 1$/);

  // the legally required mosaic that was taken off is said in red, in the final summary, with the way to its judgment
  const notice = releaseNotice(page);
  await expect(notice.locator(".notice-title")).toHaveText("법적으로 필요한 모자이크 해제 1건");
  await expect(notice).toContainText("분석이 법적으로 필요하다고 판단한 처리입니다");
  await expect(notice).toContainText("출력 영상에서 이 대상은 모자이크 없이 보입니다");
  await expect(notice).toContainText("person-3 명찰 글자");
  expect(await colorOf(page, "#r-final .notice.tone-err .notice-title")).toBe(RED);
  await expect(notice).toBeInViewport({ ratio: 1 });
  await expect(lightNotice(page)).toHaveCount(0);
  await expect(targetOf(page, "D-2")).not.toHaveAttribute("open", "");
  await notice.getByRole("button", { name: /판단 보기/ }).click();
  await expect(targetOf(page, "D-2")).toHaveAttribute("open", "");
  await expect(targetOf(page, "D-2").locator("> summary")).toBeInViewport({ ratio: 1 });

  // what changed since the first recommendation: one row per decision, in the report's own words, with who changed it
  await expect(changeRows(page)).toHaveCount(4);
  const released = changeRow(page, "D-2");
  await expect(released).toContainText("person-3 명찰 글자");
  await expect(released).toContainText("처리 모자이크 → 유지");
  await expect(released).toContainText("사용자 변경");
  // the user's edit is called by the glossary's word wherever the result names it, not by the record's "사용자 검토"
  await expect(page.locator("article.rdoc")).not.toContainText(/사용자 검토|검토 변경/);
  await expect(page.locator("#r-history")).toContainText(/사용자 변경 D-2 person-3 명찰 글자/);
  await expect(released).toContainText(`감사 F-REQ-2 위험 수용: REQ-2가 충족되지 않습니다 (사유: ${KEPT_REASON})`);
  await expect(released).toContainText("법적으로 필요한 모자이크 해제");
  await expect(changeRow(page, "D-1")).toContainText("형태 타원 → 윤곽");
  await expect(changeRow(page, "D-3")).toContainText("구간 41.0~48.5초 → 40.0~48.7초");
  await expect(changeRow(page, "D-6")).toContainText("감사에서 더한 결정");
  await expect(changeRow(page, "D-6")).toContainText("감사 F-1 적용");
  await expect(changeLog(page)).not.toContainText("person-2"); // a decision left as recommended is not a change

  // the analysis' summary keeps its words, under a note that says when it was written and what it does not know
  const origin = firstOrigin(page);
  await expect(origin).toContainText("검토 전");
  await expect(origin).toContainText("결정 3건이 바뀌고 1건이 더해졌");
  await expect(origin).toContainText("다시 쓰지 않");
  const stale = "모자이크 3건 중 법적으로 필요한 처리는 2건";
  await expect(firstSummary(page)).toContainText(stale);
  await expect(finalSummary(page)).not.toContainText(stale);
  // the note comes before the sentences it is about
  expect(await firstSummary(page).evaluate((el) => (el.querySelector(".rorigin")?.compareDocumentPosition(el.querySelector(".gtext") as Node) ?? 0) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();

  // the line of the released decision: the recommendation struck through, the final treatment with the warning mark
  const line = resultLine(page, "D-2");
  await expect(line.locator("s")).toHaveText("모자이크");
  await expect(line.locator(".treat.is-released")).toContainText("유지");
  await expect(line.getByLabel("법적으로 필요한 모자이크 해제")).toBeVisible();
  await expect(result(page)).not.toContainText(/흐림|가림|대안/);
});

test("a legally required mosaic that is shorter in the output is counted with the released one", async ({ page }) => {
  await sampleToResultReleased(page, { narrow: true });
  await stageIn(page);
  const notice = releaseNotice(page);
  await expect(notice.locator(".notice-title")).toHaveText("법적으로 필요한 모자이크 해제 1건 · 구간 축소 1건");
  await expect(notice).toContainText("출력 영상에서 해제한 대상과 줄인 구간은 모자이크 없이 보입니다");
  await expect(notice.locator("li")).toHaveCount(2);
  await expect(notice.locator("li", { hasText: "person-3 · 직원 얼굴" })).toContainText("구간 8.0초 축소");
  // it is still a mosaic of the output: counted as one, and its line keeps the mosaic mark with the change in words
  await expect(finalCount(page, "모자이크")).toHaveText("3건 (법적으로 필요 1 · 권고 1 · 감사에서 더함 1)");
  await expect(finalCount(page, "감사 권고")).toHaveText("적용 3건 · 위험 수용 2건");
  const line = resultLine(page, "D-1");
  await expect(line.locator(".treat.is-mosaic")).toBeVisible();
  await expect(line).toContainText("법적으로 필요한 모자이크 구간 축소");
  // the line says that the shape changed and who changed it; the ranges themselves are in the change log
  await expect(line).toContainText("형태 변경");
  await expect(line).not.toContainText("5.0~38.0초");
  await expect(changeRow(page, "D-1")).toContainText("구간 5.0~38.0초, 49.0~58.0초 → 5.0~30.0초, 49.0~58.0초");
});

test("with every recommendation applied nothing is in red, and the change log lists what the audit changed", async ({ page }) => {
  await sampleToResult(page);
  await stageIn(page);
  await expect(releaseNotice(page)).toHaveCount(0);
  await expect(finalCount(page, "모자이크")).toHaveText("4건 (법적으로 필요 2 · 권고 1 · 감사에서 더함 1)");
  await expect(finalCount(page, "유지")).toHaveText("2건");
  await expect(finalCount(page, "감사 권고")).toHaveText("적용 3건");
  await expect(changeRows(page)).toHaveCount(3);
  await expect(changeRows(page)).toContainText([/D-1.*형태 타원 → 윤곽.*감사/s, /D-3.*구간/s, /D-6.*감사에서 더한 결정/s]);
  await expect(firstOrigin(page)).toContainText("결정 2건이 바뀌고 1건이 더해졌");
  // the state is a line under the title, not a label over it
  await expect(resultStateWord(page)).toHaveText("완료");
  await expect(resultState(page)).toHaveClass(/is-done/);
  await expect(result(page).locator(".eyebrow")).toHaveCount(0);
  const [title, state] = [await page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ }).boundingBox(), await resultState(page).boundingBox()];
  expect(state!.y).toBeGreaterThanOrEqual(title!.y + title!.height - 1);
  // the three downloads' places: the video (the mock has no file to give), the PDF
  await expect(resultMedia(page).getByRole("link", { name: /보고서 PDF/ })).toHaveAttribute("href", /\/report\.pdf|report/);
  await expect(result(page)).not.toContainText(/구현 단계|M4/);
});

test("a judgment is one line per decision until it is opened; opened it is the whole record", async ({ page }) => {
  await sampleToResult(page);
  await stageIn(page);
  const report = (await (await page.request.get(`/api/cases/${new URL(page.url()).pathname.split("/").pop()}`)).json()).report;
  await expect(resultTargets(page)).toHaveCount(report.targets.length);
  await expect(resultLines(page)).toHaveCount(6);
  await expect(page.locator("details.rtarget[open]")).toHaveCount(0);

  // the line: the decision, the target, the final treatment and what it rests on, in the review's marks
  const staff = resultLine(page, "D-1");
  await expect(staff).toContainText("D-1");
  await expect(staff).toContainText("person-3 · 직원 얼굴");
  await expect(staff.locator(".treat.is-mosaic")).toHaveText("모자이크");
  await expect(staff.locator(".gtag.is-required")).toBeVisible();
  await expect(resultLine(page, "D-4").locator(".treat.is-keep")).toHaveText("유지");
  // a decision the audit added says so in words; its ground is the document its own citations name
  await expect(resultLine(page, "D-6")).toContainText("감사에서 더한 결정");
  await expect(resultLine(page, "D-6").locator(".gtag")).toBeVisible();
  // the marks keep their columns from one card to the next
  const lefts = await resultLines(page).locator(".treat").evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().left)));
  expect(new Set(lefts).size, `treatment marks at ${lefts.join(",")}`).toBe(1);

  // opened: first recommendation → final with who changed it, then the judgment in full, nothing cut
  const fold = targetOf(page, "D-1");
  await fold.locator("> summary").click();
  await expect(fold).toHaveAttribute("open", "");
  await expect(fold.locator(".rrecord dt")).toHaveText(["최초 권고", "최종", "변경", "감사"]);
  await expect(fold.locator(".rrecord")).toContainText("얼굴 모자이크 · 5.0~38.0초, 49.0~58.0초 · 법적으로 필요한 처리");
  await expect(fold.locator(".rrecord")).toContainText("형태 타원 → 윤곽");
  await expect(fold.locator(".rrecord")).toContainText("감사 F-3 적용");
  for (const label of ["판단 이유", "반대 · 예외 사정", "남는 식별 위험", "변경 영향", "확인 사항"]) await expect(fold.locator(".rtarget-sections dt", { hasText: label })).toBeVisible();
  // (words for a screen reader only are clipped to nothing on purpose: they are not text that is cut)
  const clipped = await fold.evaluate((el) =>
    [...el.querySelectorAll("*")]
      .filter((node) => !node.closest(".sr-only"))
      .filter((node) => getComputedStyle(node).textOverflow === "ellipsis" || /clamp/.test(getComputedStyle(node).getPropertyValue("-webkit-line-clamp")) || (node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).overflowX === "hidden")).length,
  );
  expect(clipped, "nothing in a judgment is cut or ellipsised").toBe(0);
  await fold.locator("> summary").click();
  await expect(fold).not.toHaveAttribute("open", "");

  // all at once, both ways
  await page.getByRole("button", { name: "모두 펼치기" }).click();
  await expect(page.locator("details.rtarget[open]")).toHaveCount(report.targets.length);
  await page.getByRole("button", { name: "모두 접기" }).click();
  await expect(page.locator("details.rtarget[open]")).toHaveCount(0);

  // the legal questions fold the same way: the question and its answer are the line
  await expect(resultIssues(page)).toHaveCount(5);
  await expect(page.locator("details.legal-issue[open]")).toHaveCount(0);
  const portrait = resultIssues(page).filter({ hasText: "인터뷰 대상의 얼굴을 그대로 둘 근거가 있는가" });
  await expect(portrait.locator("> summary .legal-issue-answer")).toHaveText("아니다");
  await expect(portrait.locator(".legal-issue-reasoning")).toBeHidden();
  await openIssue(portrait);
  await expect(portrait.locator(".legal-issue-reasoning")).toBeVisible();
});

test("a long table shows its head and opens in full; the checks of the output are never folded", async ({ page }) => {
  await sampleToResult(page);
  await openCaseAs(page, (detail) => {
    const row = detail.report.script[0];
    detail.report.script = Array.from({ length: 24 }, (_, i) => ({ ...row, start: i * 3, end: i * 3 + 3, scene: `장면 ${i + 1}` }));
  });
  const script = resultSection(page, "초 단위 스크립트");
  await expect(script.locator("tbody tr")).toHaveCount(8);
  await script.getByRole("button", { name: "전체 보기 (24행)" }).click();
  await expect(script.locator("tbody tr")).toHaveCount(24);
  await script.getByRole("button", { name: "처음 8행만 보기" }).click();
  await expect(script.locator("tbody tr")).toHaveCount(8);
  // a table a little over the head is shown whole: nothing is folded to hide two rows (openCaseAs reads the case as
  // the server has it, so the ten rows are made again)
  await openCaseAs(page, (detail) => {
    const row = detail.report.script[0];
    detail.report.script = Array.from({ length: 10 }, (_, i) => ({ ...row, start: i * 3, end: i * 3 + 3, scene: `장면 ${i + 1}` }));
  });
  await expect(resultSection(page, "초 단위 스크립트").locator("tbody tr")).toHaveCount(10);
  await expect(resultSection(page, "초 단위 스크립트").getByRole("button", { name: /전체 보기/ })).toHaveCount(0);
  const verification = resultSection(page, "출력 검증");
  await expect(verification.locator("tbody tr")).toHaveCount(9);
  await expect(verification.getByRole("button", { name: /전체 보기/ })).toHaveCount(0);
});

test("a failed verification: the banner, the state in words under the title, the contents' mark, and no primary download", async ({ page }) => {
  await sampleToResult(page);
  await openCaseAs(page, (detail) => {
    Object.assign(detail, { status: "FAILED", error: "출력 검증 실패: 프레임 수" });
    detail.report.verification[0].verdict = "fail";
  });
  await expect(page.getByRole("heading", { name: "출력 검증에 실패한 항목이 있습니다" })).toBeVisible();
  await expect(result(page).locator(".error-state")).toContainText("이 작업은 완료로 표시하지 않았습니다");
  await expect(resultStateWord(page)).toHaveText("검증 실패");
  await expect(resultState(page)).toHaveClass(/is-failed/);
  await expect(tocNote(page, "출력 검증")).toHaveText("실패 1");
  await expect(finalCount(page, "출력 검증")).toContainText("실패 1");
  await expect(resultMedia(page).locator(".btn-primary")).toHaveCount(0);
  await expect(resultSection(page, "출력 검증").locator("tbody tr.is-failed .verdict-fail")).toHaveText("실패");
});

test("empty and informational-only verification records do not claim a passed check", async ({ page }) => {
  await sampleToResult(page);
  await openCaseAs(page, (detail) => { detail.report.verification = []; });
  await expect(page.locator("#result-title")).toHaveText("출력 검증 결과가 기록되지 않았습니다");
  await expect(finalCount(page, "출력 검증")).toHaveText("기록 없음");
  await openCaseAs(page, (detail) => {
    detail.report.verification = [{
      check: "모자이크한 대상의 노출", original: "—", output: "실시 안 함 (이 설정에서 끔)", verdict: "info",
    }];
  });
  await expect(page.locator("#result-title")).toHaveText("출력 검증에는 참고 항목만 기록됐습니다");
  await expect(finalCount(page, "출력 검증")).toHaveText("참고 1");
  await expect(resultSection(page, "출력 검증")).toContainText("검사를 하지 않았습니다");
});

test("a report stored before the judgment cards: the contents list only what it has, and the final state is still counted", async ({ page }) => {
  await sampleToReview(page);
  await openCaseAs(page, (detail) => {
    detail.plan.guide = null;
    Object.assign(detail, {
      status: "COMPLETED",
      report: {
        finishedAt: "2026-11-02T03:10:00.000Z",
        elapsedSec: 61,
        costUsd: 0.21,
        output: { filename: "카페_인터뷰.privframe.mov", sizeBytes: 43_934_720, codec: "HEVC Main 10", droppedTags: [] },
        verification: [{ check: "프레임 수", original: "2160", output: "2160", verdict: "pass" }],
        script: [{ start: 5, end: 38, scene: "인터뷰", target: "person-3 얼굴", treatment: "모자이크 (타원)", basis: "REQ-1" }],
        history: [],
        notices: ["이 보고서는 법률 자문이 아닙니다."],
        citations: [],
      },
    });
  });
  await expect(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })).toBeVisible();
  expect(await tocNames(page)).toEqual(["최종 처리 요약", "변경 내역", "출력 검증", "초 단위 스크립트", "질문 · 수정 · 감사 기록", "알아 둘 점", "인용한 근거"]);
  expect(await tocNames(page)).toEqual(await sectionNames(page));
  await expect(finalCount(page, "모자이크")).toContainText("3건");
  await expect(finalCount(page, "유지")).toHaveText("2건");
  await expect(firstSummary(page)).toHaveCount(0);
  await expect(resultSection(page, "질문 · 수정 · 감사 기록")).toContainText("기록이 없습니다");
  await expect(resultSection(page, "인용한 근거")).toContainText(/없습니다/);
  await expect(resultToc(page).getByRole("link")).toHaveCount(7);
});

test("the report's own words for a user's edit are shown in the glossary's word, everything else as recorded", async ({ page }) => {
  await sampleToResult(page);
  // as the backend writes them (report.py): the measure's suffix, the record's `by`, the history line's prefix
  await openCaseAs(page, (detail) => {
    detail.report.measures.required = ["인물 1 얼굴 모자이크 · 0.0~17.2초 — 사용자 검토에서 바꿈, 최종: 유지", "인물 2 얼굴 모자이크 · 0.0~4.0초 — 감사에서 바꿈, 최종: 얼굴 모자이크 · 0.0~6.0초"];
    detail.report.history = ["검토 변경 D-1 인물 1: 처리 모자이크→유지", "감사 F-1 적용 — 문신 영역에 모자이크(사각형)를 추가합니다"];
  });
  const measures = resultSection(page, "법적으로 필요한 처리 · 권고하는 처리");
  await expect(measures.locator("li")).toHaveText(["인물 1 얼굴 모자이크 · 0.0~17.2초 — 사용자 변경, 최종: 유지", "인물 2 얼굴 모자이크 · 0.0~4.0초 — 감사에서 바꿈, 최종: 얼굴 모자이크 · 0.0~6.0초", /번호판/]);
  await expect(resultSection(page, "질문 · 수정 · 감사 기록").locator("li")).toHaveText(["사용자 변경 D-1 인물 1: 처리 모자이크→유지", "감사 F-1 적용 — 문신 영역에 모자이크(사각형)를 추가합니다"]);
});

test("the partial result says what the run made and what it did not", async ({ page }) => {
  await sampleToReview(page);
  await openCaseAs(page, (detail) => Object.assign(detail, { status: "COMPLETED", stoppedAfter: "review_guide", report: null }));
  await expect(page.getByRole("heading", { name: "요청한 구간까지만 실행한 실험용 실행입니다" })).toBeVisible();
  const made = page.locator(".partial-made");
  await expect(made.getByRole("heading", { name: "만든 것" })).toBeVisible();
  await expect(made).toContainText("결정 5건");
  const missing = page.locator(".partial-missing");
  await expect(missing.getByRole("heading", { name: "만들지 않은 것" })).toBeVisible();
  await expect(missing.locator("li")).toHaveText([/감사/, /출력 영상/, /출력 검증/, /보고서/]);
  await expect(page.locator(".result")).toHaveCount(0);
  // a run that ended after the legal judgment has no plan either
  await openCaseAs(page, (detail) => Object.assign(detail, { status: "COMPLETED", stoppedAfter: "legal_analyst", report: null, plan: null }));
  await expect(page.locator(".partial-missing li")).toHaveText([/처리 계획/, /감사/, /출력 영상/, /출력 검증/, /보고서/]);
});

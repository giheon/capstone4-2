import { expect, test, type Page } from "@playwright/test";
import {
  applyAll,
  applyChoice,
  answerNotes,
  caseFirst,
  caseSentences,
  caseSummary,
  caseTitle,
  change,
  changeTitle,
  editSummary,
  finding,
  findings,
  findingStill,
  folded,
  judgment,
  lane,
  laneHead,
  lanes,
  laneSegments,
  methodChoice,
  necessityTag,
  openCaseAs,
  pick,
  rangeFields,
  reason,
  rejectChoice,
  rejectReason,
  releaseChip,
  releasedLanes,
  reviewNeverSays,
  reviewPanel,
  sectionTitles,
  setMethod,
  timelineRows,
  toCheck,
  weakened,
  // fork home (design 46, stage 5)
  bodySent,
  chosenSource,
  newCase,
  reportsBodySent,
  startButton,
  uploadArea,
} from "./helpers";
// fork `result` (design 46, stage 5): the result as a document
import { firstSummary, resultSection, resultState, resultStateWord, sectionNames } from "./helpers";

test.beforeEach(async ({ request }) => {
  await request.post("/api/lab/settings", { data: { speed: 8 } });
});

async function startSample(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: /예시 영상/ }).click();
  await page.getByRole("button", { name: "분석 시작" }).click();
  await expect(page).toHaveURL(/\/cases\//);
  await expect(page.getByRole("heading", { name: /같은 사람인가요/ })).toBeVisible({ timeout: 60_000 });
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await expect(page.getByRole("heading", { name: /판단에 필요한 사실/ })).toBeVisible({ timeout: 60_000 });
}

test("the upload screen takes the video and nothing else", async ({ page }) => {
  await page.goto("/");
  const form = page.locator("form.new-case");
  // no memo to write and no way of analysing to choose: a video (or the example video) and the notice to confirm
  await expect(form.locator("textarea")).toHaveCount(0);
  await expect(form.locator('input[type="radio"]')).toHaveCount(0);
  await expect(form.locator('input[type="text"], select')).toHaveCount(0);
  await expect(form).not.toContainText(/메모|익명|장면 분석 방식|이 서버에서만/);
  await expect(form.locator('input[type="file"]')).toHaveCount(1);
  await expect(form.getByRole("button", { name: /예시 영상/ })).toBeVisible();
  await expect(form.getByRole("button", { name: "분석 시작" })).toHaveCount(0);

  // the video alone starts a case, and what is sent describes the file only
  await form.locator('input[type="file"]').setInputFiles({ name: "clip.mp4", mimeType: "video/mp4", buffer: Buffer.from("not really a video") });
  await expect(form.locator(".source-name")).toHaveText("clip.mp4");
  await expect(form.getByRole("checkbox")).toHaveCount(0); // nothing to tick: the video is the whole input
  const [sent] = await Promise.all([page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/cases"), form.getByRole("button", { name: "분석 시작" }).click()]);
  const body = sent.postDataJSON() as Record<string, unknown>;
  expect(body).toMatchObject({ filename: "clip.mp4", sample: false });
  expect(Object.keys(body).filter((key) => !["filename", "sizeBytes", "durationSec", "width", "height", "sample"].includes(key))).toEqual([]);
  await expect(page).toHaveURL(/\/cases\//);

  // the case knows nothing the user did not give or answer: no memo, no mode, and nothing read off the video is a fact
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  await expect(page.getByRole("heading", { name: /같은 사람인가요/ })).toBeVisible({ timeout: 60_000 });
  await page.getByLabel("같은 사람", { exact: true }).check();
  await page.getByRole("button", { name: "확인하고 계속" }).click();
  await expect(page.getByRole("heading", { name: /판단에 필요한 사실/ })).toBeVisible({ timeout: 60_000 });
  const detail = (await (await page.request.get(`/api/cases/${id}`)).json()) as { facts: unknown[]; targets: { kind: string }[] } & Record<string, unknown>;
  expect(detail).not.toHaveProperty("memo");
  expect(detail).not.toHaveProperty("mode");
  expect(detail.facts).toEqual([]); // a fact is an answer, and nothing has been answered yet
  expect(detail.targets.map((t) => t.kind)).not.toContain("metadata");
  // nothing stated the purpose, so the run still asks where the video will be published
  await expect(page.locator(".qcard", { hasText: "어디에 공개할 예정인가요" })).toBeVisible();
  await expect(answerNotes(page).locator(".facts")).toHaveCount(0);
});

test("the service home opens without requesting case history", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "GET" && new URL(req.url()).pathname === "/api/cases") requests.push(req.url());
  });
  await page.goto("/");
  await expect(newCase(page).getByRole("button", { name: /예시 영상/ })).toBeVisible();
  await expect(page.getByText("최근 작업", { exact: true })).toHaveCount(0);
  expect(requests).toHaveLength(0);
});

test("uploader goes from the sample video to a verified output", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();

  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });
  // redaction strength is not a user control
  await expect(page.getByLabel(/강도/)).toHaveCount(0);

  // something on screen is kept or covered with a mosaic: there is no other treatment to choose, for any target
  // (one target's judgment is open at a time, with the only treatment controls on the page)
  const methods = (id: string) => judgment(page).locator(`input[name="method-${id}"]`).evaluateAll((inputs) => inputs.map((input) => (input as HTMLInputElement).value));
  // only what is on screen is decided: the file's own tags are not a target, so nothing is "removed" from the file
  await expect(lanes(page)).toHaveCount(5);
  for (const id of ["D-1", "D-2", "D-3", "D-4", "D-5"]) {
    await pick(page, id);
    expect(await methods(id)).toEqual(["keep", "mosaic"]);
    await expect(judgment(page).locator('input[type="radio"][value="remove"]')).toHaveCount(0);
  }
  await pick(page, "D-1");
  await expect(judgment(page).getByRole("radiogroup", { name: "D-1 처리 방식" }).locator("label")).toHaveText(["유지", "모자이크"]);
  // and no other treatment, and nothing about the file, is named anywhere on the screen, whichever target is open
  await reviewNeverSays(page, /흐림|가림|대안/);
  await reviewNeverSays(page, /촬영 위치|파일 정보|삭제/);
  // every decision has its row on the timeline (the scene row comes first)
  await expect(timelineRows(page)).toHaveCount(6);
  await page.getByRole("button", { name: "감사 요청" }).click();

  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  expect(await findings(page).count()).toBeGreaterThan(0);
  await applyAll(page);
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();

  await expect(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })).toBeVisible({ timeout: 60_000 });
  // the checks are listed as the report has them, all passed; none is about tags taken out of the file
  const verification = page.locator("section", { has: page.getByRole("heading", { name: "출력 검증" }) });
  await expect(verification.getByRole("table")).toContainText("프레임 수");
  await expect(verification.locator("tbody tr")).toHaveCount(9);
  await expect(verification.locator(".verdict-fail")).toHaveCount(0);
  await expect(verification).not.toContainText("위치 메타데이터");
  // every row of the script is a moment of the video that can be jumped to
  const script = page.locator("table.script tbody tr");
  await expect(script.first()).toBeVisible();
  expect(await script.locator("td:first-child button").count()).toBe(await script.count());
  await expect(page.locator(".result")).not.toContainText(/흐림|가림|촬영 위치|파일 전체|삭제/);
  await expect(page.getByRole("link", { name: /보고서 PDF/ })).toBeVisible();

  // the legal analysis reaches the user, one question at a time, with its answer and what rests on it
  const issues = page.locator("section", { has: page.getByRole("heading", { name: "쟁점별 분석" }) });
  await expect(issues.locator(".legal-issue")).toHaveCount(5);
  const portrait = issues.locator(".legal-issue", { hasText: "인터뷰 대상의 얼굴을 그대로 둘 근거가 있는가" });
  await expect(portrait.locator(".legal-issue-answer")).toHaveText("아니다");
  // laid out as a line of text, not squeezed into a narrow column by a same-named rule elsewhere (the Lab's .issue did
  // that: one character a line, the question hundreds of pixels tall)
  expect((await portrait.locator(".legal-issue-question").boundingBox())?.height ?? Infinity).toBeLessThan(60);
  await expect(portrait.locator(".legal-issue-meta")).toContainText("공개까지 동의"); // the answered fact it rests on
  // a precedent the analysis set apart is marked so, not shown as if it supported the conclusion
  const precedent = portrait.locator(".citation", { hasText: "대법원 2021다219116" });
  await expect(precedent.locator(".use-tag")).toHaveText("구별");
  await expect(portrait.locator(".citation", { hasText: "제15조제1항제1호" }).locator(".use-tag")).toHaveText("뒷받침");
  // and the merged list says, per document, where and how it was used
  const merged = resultSection(page, "인용한 근거");
  await expect(merged.locator(".citation", { hasText: "대법원 2021다219116" })).toContainText("쓰인 곳 A-4 구별");
});

test("keeping a target against its requirement is caught by the audit", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  await setMethod(page, "D-2", "keep");
  await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
  await expect(change(page)).toBeVisible();
  await page.getByRole("button", { name: "감사 요청" }).click();

  // the finding names the requirement and shows the scene; applying it covers the name tag again
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  const unmet = finding(page, "REQ-2가 충족되지 않습니다");
  await expect(unmet).toHaveCount(1);
  await expect(findingStill(unmet)).toHaveCount(1);
  await applyAll(page);
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();
  await expect(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })).toBeVisible({ timeout: 60_000 });
  const row = page.locator("table.script tbody tr", { hasText: "명찰" });
  await expect(row.locator("td").nth(3)).toHaveText("모자이크 (사각형)");
  await expect(page.locator(".history")).toContainText("감사 F-REQ-2 적용");
});

/** the answers most tests give: published to everyone, the interviewee consented, no names in captions */
async function answerAll(page: Page) {
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });
}

test("the review guide sums the case up, says what to check first and explains each judgment", async ({ page }) => {
  await startSample(page);
  await answerAll(page);

  // the case in a few sentences, each ending in the marks it rests on, and what to look at first: behind the case's
  // one line, which is opened to read them
  const summary = caseSummary(page);
  await expect(caseTitle(page)).toHaveText("사안 판단");
  await expect(caseTitle(page)).toBeVisible();
  await summary.locator("summary").click();
  const sentences = await caseSentences(page).locator(".gline").count();
  expect(sentences).toBeGreaterThanOrEqual(2);
  expect(sentences).toBeLessThanOrEqual(4);
  await expect(caseSentences(page)).toContainText("법적으로 필요한 처리는 2건");
  const first = caseFirst(page);
  await expect(summary.getByRole("heading", { name: "우선 확인 사항" })).toBeVisible();
  await expect(first.locator("li")).not.toHaveCount(0);
  await expect(first).toContainText("직원이 영상 공개에 동의하지 않았다고 보았습니다");

  // one judgment per masked target (staff face, name tag, plate) and one per group of kept targets (interviewee, sign);
  // every decision is one row, and choosing it opens its judgment with its own controls and no other's
  await expect(lanes(page)).toHaveCount(5);
  const decisionOf: Record<string, string> = {};
  for (const id of ["D-1", "D-2", "D-3", "D-4", "D-5"]) {
    await pick(page, id);
    await expect(judgment(page)).toHaveCount(1);
    const card = await judgment(page).getAttribute("data-card");
    expect(card, `${id} has a judgment card`).toBeTruthy();
    decisionOf[card ?? ""] = id;
    await expect(judgment(page).locator(`input[name="method-${id}"]`)).toHaveCount(2);
    await expect(judgment(page).locator('input[type="radio"]')).toHaveCount(2);
  }
  expect(Object.keys(decisionOf).sort()).toEqual(["G-1", "G-2", "G-3", "G-4", "G-5"]);
  expect(decisionOf["G-1"]).toBe("D-1");

  // why and what to check are open; the rest is one click away, and "다른 해석" only where there is one
  await pick(page, decisionOf["G-1"]);
  expect(await sectionTitles(page).allInnerTexts()).toEqual(expect.arrayContaining(["판단 이유", "확인 사항"]));
  await expect(reason(page).locator(".gline").first()).toBeVisible();
  await expect(toCheck(page).locator(".gline").first()).toBeVisible();
  await expect(folded(page).locator("summary")).toHaveText(["반대 · 예외 사정", "남는 식별 위험", "근거 전체 3건"]);
  await pick(page, decisionOf["G-5"]);
  await expect(folded(page).locator("summary")).toHaveText(["반대 · 예외 사정", "남는 식별 위험", "다른 해석", "근거 전체 1건"]);

  // a mark under a sentence opens what it points to, and closes again
  await pick(page, decisionOf["G-1"]);
  const why = reason(page);
  const mark = why.locator("button.gref", { hasText: "E1" }).first();
  await mark.click();
  await expect(why.locator(".gref-note")).toHaveCount(1);
  await expect(why.locator(".gref-note")).toContainText("개인정보 보호법 제17조제1항");
  await expect(why.locator(".gref-note")).toContainText("시행 2026-03-17");
  await mark.click();
  await expect(why.locator(".gref-note")).toHaveCount(0);

  // a collapsed section opens with its sentences; one the analysis left empty says so
  const exceptions = folded(page, "반대 · 예외 사정");
  await exceptions.locator("summary").click();
  await expect(exceptions.locator(".gline").first()).toContainText("판단을 달리할 사정");
  await pick(page, decisionOf["G-2"]);
  await exceptions.locator("summary").click();
  await expect(exceptions).toContainText("분석에서 반대 근거나 예외 사정을 기록하지 않았습니다.");

  // the button at the end of an item names its target, chooses it and brings its judgment into view
  await page.evaluate(() => window.scrollTo(0, 0));
  const links = first.getByRole("button", { name: /^D-\d+ 보기$/ });
  expect(await links.count()).toBeGreaterThan(0);
  await expect(links.last()).toHaveText(/^D-\d+ 보기$/);
  await links.last().click();
  const sign = page.locator('article.judgment[data-card="G-5"]');
  await expect(sign).toBeInViewport();
  await expect(sign).toHaveAttribute("data-decision", decisionOf["G-5"]);
  await expect(laneHead(page, decisionOf["G-5"])).toHaveAttribute("aria-pressed", "true");

  await reviewNeverSays(page, /흐림|가림|대안|요건 미충족|법적 문제가 없|식별할 수 있습니다/);
});

test("taking off a required mask turns its judgment into a warning, counted at the head of the decisions and beside the audit request", async ({ page }) => {
  await startSample(page);
  await answerAll(page);
  const summary = weakened(page);
  const chip = releaseChip(page);
  await expect(summary).toHaveCount(0);
  await expect(chip).toHaveCount(0);

  // the user's click: the name tag's required mask switched to keep
  await setMethod(page, "D-2", "keep");
  await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
  await expect(judgment(page)).toHaveClass(/is-weakened-strong/);
  const warning = change(page);
  await expect(warning).toHaveClass(/is-strong/);
  await expect(warning).toHaveAttribute("role", "alert");
  await expect(changeTitle(page)).toHaveText("법적으로 필요한 모자이크 해제");
  await expect(warning.getByRole("button", { name: "되돌리기" })).toBeVisible();
  // counted at the head of the decisions, before the case's summary, and beside the audit request
  await expect(summary).toHaveClass(/is-strong/);
  await expect(reviewPanel(page).locator(":scope > *").first()).toHaveClass(/weakened/);
  await expect(summary.locator(".weakened-head h2").first()).toHaveText("법적으로 필요한 모자이크 해제 1건");
  await expect(summary).toContainText("분석이 법적으로 필요하다고 판단한 처리입니다");
  await expect(summary).toContainText("감사 단계에서 요건 충족을 다시 확인합니다");
  await expect(summary.locator(".weakened-list li")).toHaveCount(1);
  await expect(summary.locator(".weakened-list li")).toContainText(["D-2"]);
  await expect(summary.locator(".weakened-list li")).toContainText(["모자이크 → 유지"]);
  await expect(chip).toHaveText("법적으로 필요한 모자이크 해제 1건");
  await expect(chip).toBeInViewport();
  // where the target itself is drawn: its timeline row in red stripes, and its label on the preview
  await expect(lane(page, "D-2")).toHaveClass(/is-released/);
  await expect(laneSegments(page, "D-2").first()).toHaveClass(/is-released/);
  await page.getByLabel("재생 위치").fill("12"); // the name tag is on screen from 00:12 (the scene's barista at the counter)
  await expect(page.locator(".ov-released .ov-label")).toHaveText("D-2 유지 · 필수 해제");
  // the chip, seen from anywhere and with another target open, opens the judgment it counts
  await pick(page, "D-1");
  await page.evaluate(() => window.scrollTo(0, 0));
  await chip.click();
  await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
  await expect(judgment(page)).toBeInViewport();
  await expect(judgment(page)).toBeFocused();
  // the summary's own way to a target it lists does the same
  await pick(page, "D-1");
  await summary.locator(".weakened-list li", { hasText: "D-2" }).getByRole("button", { name: "보기" }).click();
  await expect(judgment(page)).toHaveAttribute("data-decision", "D-2");
  await expect(judgment(page)).toBeInViewport();

  // a recommended mask taken off is listed too, lighter, and is not counted beside the audit request
  await setMethod(page, "D-3", "keep");
  await expect(judgment(page)).toHaveClass(/is-weakened-light/);
  await expect(change(page)).toHaveClass(/is-light/);
  await expect(changeTitle(page)).toHaveText("권고 모자이크 해제");
  await expect(summary.locator(".weakened-light h2")).toHaveText("권고 모자이크 해제 1건");
  await expect(chip).toHaveText("법적으로 필요한 모자이크 해제 1건");
  // said without a verdict, and with the same word for the treatment everywhere
  await reviewNeverSays(page, /흐림|가림|대안|요건 미충족|법적 문제가 없|식별할 수 있습니다/);

  // one click in the summary puts the required mask back; what is left is only the recommendation
  await summary.locator(".weakened-list li", { hasText: "D-2" }).getByRole("button", { name: "되돌리기" }).click();
  await expect(releasedLanes(page)).toHaveCount(0);
  await expect(page.locator(".ov-released")).toHaveCount(0);
  await pick(page, "D-2");
  await expect(methodChoice(page, "D-2", "mosaic")).toBeChecked();
  await expect(judgment(page)).not.toHaveClass(/is-weakened/);
  await expect(change(page)).toHaveCount(0);
  await expect(summary).toHaveClass(/is-light/);
  await expect(chip).toHaveCount(0);

  // shortening a required mask is a warning too, until it is put back from the judgment
  await rangeFields(page).nth(1).fill("20");
  await expect(changeTitle(page)).toHaveText("법적으로 필요한 모자이크 구간 축소");
  await expect(change(page)).toHaveAttribute("role", "alert");
  await expect(summary.locator(".weakened-list li", { hasText: "D-2" })).toContainText("구간 18.0초 축소");
  await expect(chip).toHaveText("법적으로 필요한 모자이크 구간 축소 1건");
  await change(page).getByRole("button", { name: "되돌리기" }).click();
  await expect(rangeFields(page).nth(1)).toHaveValue("38");
  await expect(change(page)).toHaveCount(0);
  await expect(chip).toHaveCount(0);

  await summary.getByRole("button", { name: "되돌리기" }).click();
  await pick(page, "D-3");
  await expect(methodChoice(page, "D-3", "mosaic")).toBeChecked();
  await expect(summary).toHaveCount(0);
  await expect(editSummary(page)).toHaveText("변경 없음");
});

test("turning a mask off shows what the guide says it means, and the report follows it to the end", async ({ page }) => {
  await startSample(page);
  await answerAll(page);
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";

  // the name tag's mask is one the analysis judged legally required: turning it off says so, without a verdict
  await pick(page, "D-2");
  await expect(necessityTag(page, "required")).toContainText("법적으로 필요");
  await setMethod(page, "D-2", "keep");
  const warning = change(page);
  await expect(warning).toContainText("분석이 법적으로 필요하다고 판단한 처리입니다");
  await expect(warning).toContainText("감사 단계에서 요건 충족을 다시 확인합니다");
  await expect(warning).not.toContainText("요건 미충족");
  await expect(warning).toHaveAttribute("role", "alert");
  // the plate's mask is a recommendation, and says so when turned off; turned back on, nothing is said
  await pick(page, "D-3");
  await expect(necessityTag(page, "recommended")).toContainText("권고");
  await setMethod(page, "D-3", "keep");
  await expect(change(page)).toContainText("법적으로 필요한 처리로 판단하지 않은 권고입니다");
  // a recommended mask taken off is said quietly, and the judgment still names which of the target's masks it was
  await expect(change(page)).toHaveAttribute("role", "status");
  await expect(changeTitle(page)).toHaveText("권고 모자이크 해제");
  await setMethod(page, "D-3", "mosaic");
  await expect(change(page)).toHaveCount(0);

  // the plan as the guide first showed it is kept for the report, untouched by the edit
  const stored = async () => (await (await page.request.get(`/api/cases/${id}`)).json()) as Record<string, any>;
  await page.getByRole("button", { name: "감사 요청" }).click();
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  const plan = (await stored()).plan;
  expect(plan.recommended.decisions.find((d: { id: string }) => d.id === "D-2")).toMatchObject({ method: "mosaic", necessity: "required" });
  expect(plan.decisions.find((d: { id: string }) => d.id === "D-2")).toMatchObject({ method: "keep", source: "user" });

  // the user keeps the name tag against the audit's advice, with a reason; the rest is applied
  for (const f of await findings(page).all()) {
    if ((await f.textContent())?.includes("REQ-2가 충족되지 않습니다")) {
      await rejectChoice(f).check();
      await rejectReason(f).fill("명찰은 매장 안에서 이미 공개된 정보라 유지");
    } else await applyChoice(f).check();
  }
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();
  await expect(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })).toBeVisible({ timeout: 60_000 });
  const report = (await stored()).report;

  // the guide's summary is in the report as the analysis' first summary, after the final state and what changed
  // (stage 5: the summary is written before the review and is not the final state)
  await expect(firstSummary(page).getByRole("heading", { name: "최초 분석 요약" })).toBeVisible();
  expect((await sectionNames(page)).slice(0, 3)).toEqual(["최종 처리 요약", "변경 내역", "최초 분석 요약"]);

  // one section per judgment card, each from first recommendation to final, with who changed it
  const targets = page.locator("section.report-targets");
  await expect(targets.getByRole("heading", { name: "대상별 판단" })).toBeVisible();
  await expect(targets.locator(".rtarget")).toHaveCount(report.targets.length);
  const changed = targets.locator(".rtarget", { hasText: "처리 모자이크 → 유지" });
  await expect(changed).toHaveCount(1);
  await expect(changed).toContainText("명찰");
  await expect(changed).toContainText("사용자 변경");
  await expect(changed).toContainText("감사 F-REQ-2 위험 수용");
  await expect(changed.locator(".rrecord dt")).toContainText(["최초 권고", "최종", "변경", "감사"]);
  const staff = targets.locator(".rtarget").first();
  for (const label of ["판단 이유", "반대 · 예외 사정", "남는 식별 위험", "변경 영향", "확인 사항"]) await expect(staff).toContainText(label);

  // the final masks by necessity: the staff face required, the plate recommended, the kept name tag in neither
  const measures = page.locator("section", { has: page.getByRole("heading", { name: "법적으로 필요한 처리 · 권고하는 처리" }) });
  await expect(measures).toContainText("얼굴 모자이크 · 5.0~38.0초, 49.0~58.0초");
  await expect(measures).toContainText("번호판 모자이크 · 40.0~48.7초");
  await expect(measures).not.toContainText("명찰");
  await expect(page.getByRole("heading", { name: "남는 식별 위험" }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "판단의 한계" }).first()).toBeVisible();

  // the report never claims the video is lawful: the last notice says what the explanation is and is not
  await expect(page.locator(".notices li").last()).toHaveText(
    "이 보고서는 법률 자문이 아닙니다. 근거는 수집한 법령 · 판례 등 원문(수집 기준일 2026-11-13)에 한정됩니다. 설명 글은 AI가 분석 결과를 바탕으로 작성했으며, AI가 근거를 검색해 제시했다는 사실만으로 그 해석의 정확성이나 이 영상의 적법성이 보장되지 않습니다. 최종 판단과 책임은 게시하는 사람에게 있습니다.",
  );
  await expect(page.locator(".result")).not.toContainText(/흐림|가림|대안|법적 문제가 없|식별할 수 있습니다/);
});

test("a text read in more than one way shows every value and when, under its decision", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="yes"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  // the name tag (text-1, decision D-2) was read two ways: one target, one decision, every stretch listed in time
  // order; two distinct values, the first read again later in a stretch of its own
  await pick(page, "D-2");
  await expect(judgment(page)).toContainText("읽힌 값 2개");
  await expect(judgment(page).locator(".value-list li")).toHaveText([
    "“김○○ 바리스타” 00:05.0–00:30.5 · 18번 읽음",
    "“김○○ 바리스다” 00:31.0–00:38.0 · 4번 읽음",
    "“김○○ 바리스타” 00:52.0–00:55.0 · 5번 읽음",
  ]);
  // a text read one way has no list
  await pick(page, "D-5");
  await expect(judgment(page).locator(".value-list")).toHaveCount(0);
});

test("a late answer in review re-evaluates only the dependent decision", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="later"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  // without the consent answer the interviewee's face is covered conservatively
  await pick(page, "D-4");
  await expect(methodChoice(page, "D-4", "mosaic")).toBeChecked();
  await page.getByRole("tab", { name: /미답 질문/ }).click();
  await page.locator('input[name="deferred-Q2"][value="yes"]').check();
  await page.getByRole("button", { name: "답하고 다시 평가" }).click();
  await expect(page.getByRole("status")).toContainText("D-4", { timeout: 30_000 });
  await page.getByRole("tab", { name: /결정/ }).click();
  await pick(page, "D-4");
  await expect(methodChoice(page, "D-4", "keep")).toBeChecked();
});

test("the facts in review are the answers, and correcting one is answering its question again", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="unknown"]').check();
  await page.locator('input[name="q-Q3"][value="later"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });
  const id = new URL(page.url()).pathname.split("/").pop() ?? "";
  const stored = async () => (await (await page.request.get(`/api/cases/${id}`)).json()) as { facts: Record<string, string>[]; questions: { id: string; status: string; answer?: string }[] };

  // one fact for each answered question ("모름" is an answer, a question put off is not), each naming its question
  expect((await stored()).facts).toEqual([
    { key: "purpose.publication_scope", label: "공개 범위", value: "public", valueLabel: "불특정 다수에게 공개", questionId: "Q1" },
    { key: "person-2.publication_consent", label: "인터뷰 대상의 공개 동의", value: "unknown", valueLabel: "모름", questionId: "Q2" },
  ]);
  // consent is not known ("모름"), so the interviewee's face is covered conservatively
  await pick(page, "D-4");
  await expect(methodChoice(page, "D-4", "mosaic")).toBeChecked();
  await page.getByRole("tab", { name: /사실/ }).click();
  const facts = page.locator(".facts-editor .fact");
  await expect(facts).toHaveCount(2);
  await expect(facts.locator(".fact-label")).toHaveText(["공개 범위", "인터뷰 대상의 공개 동의"]);
  await expect(facts.locator(".tag")).toHaveText(["Q1 답변", "Q2 답변"]);
  await expect(page.locator(".facts-editor")).not.toContainText(/추론|장면 설명|촬영 장소|아동/); // nothing read off the video
  // the choices are the question's own, with "모름"
  expect(await facts.nth(1).locator("option").allTextContents()).toEqual([...(await page.request.get(`/api/cases/${id}`).then((r) => r.json())).questions[1].options.map((o: { label: string }) => o.label), "모름"]);

  // the interviewee did consent after all: the answer is corrected on Q2, and only what depends on it changes
  const [sent] = await Promise.all([
    page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === `/api/cases/${id}/answers`),
    facts.nth(1).locator("select").selectOption("yes"),
  ]);
  expect(sent.postDataJSON()).toEqual({ answers: [{ questionId: "Q2", value: "yes" }] });
  await expect(page.getByRole("status")).toContainText("D-4", { timeout: 30_000 });
  const after = await stored();
  expect(after.questions.find((q) => q.id === "Q2")).toMatchObject({ status: "answered", answer: "yes" });
  expect(after.facts.map((f) => [f.key, f.value, f.questionId])).toEqual([
    ["purpose.publication_scope", "public", "Q1"],
    ["person-2.publication_consent", "yes", "Q2"],
  ]);
  await page.getByRole("tab", { name: /결정/ }).click();
  await pick(page, "D-4");
  await expect(methodChoice(page, "D-4", "keep")).toBeChecked();

  // the same answer again changes nothing and is refused; there is no other way to write a fact
  expect((await page.request.post(`/api/cases/${id}/answers`, { data: { answers: [{ questionId: "Q2", value: "yes" }] } })).status()).toBe(409);
  expect((await page.request.post(`/api/cases/${id}/facts`, { data: { key: "person-2.publication_consent", value: "no" } })).ok()).toBe(false);
});

test("a run that covered only part of the pipeline says so and points to the Lab", async ({ page }) => {
  await startSample(page);
  const id = await openCaseAs(page, (detail) => Object.assign(detail, { status: "COMPLETED", stoppedAfter: "legal_analyst", report: null }));
  await expect(page.getByRole("heading", { name: "요청한 구간까지만 실행한 실험용 실행입니다" })).toBeVisible();
  await expect(page.locator(".stage-lead")).toContainText("법적 판단까지 실행하고 마쳤습니다");
  await expect(page.getByRole("link", { name: "실험실에서 이 실행 보기" })).toHaveAttribute("href", `/lab/runs/${id}`);
  // the steps it ran are done, the rest were never reached, and nothing claims a result
  await expect(page.locator(".step.is-done")).toHaveText([/업로드/, /영상 분석/, /대상 확인/, /법적 판단/]);
  await expect(page.locator(".step.is-current")).toHaveCount(0);
  await expect(page.locator(".workbar .case-status")).toHaveText("일부 구간만 실행");
  await expect(page.locator(".result")).toHaveCount(0);
});

test("a case stored with values that no longer exist is shown as stored, without them as a choice", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q1"][value="public"]').check();
  await page.locator('input[name="q-Q2"][value="later"]').check();
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible({ timeout: 60_000 });

  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  // a case stored when the file's own tags were a target and a memo came with the upload: a target of a kind,
  // a decision of a scope and a method, and a fact that is not the answer to a question
  const asStoredThen = (detail: Record<string, any>) => {
    Object.assign(detail, { memo: "예전 메모", mode: "anonymized_upload" });
    detail.targets.push({ id: "meta-location", kind: "metadata", label: "촬영 위치 정보", detail: "파일에 좌표가 기록되어 있음", ranges: [], cues: [], tracks: [], personal: true });
    detail.facts.push({ key: "purpose.goal.old", label: "예전 사실", value: "x", valueLabel: "메모에 적힌 값", provenance: "declared", source: "상황 메모", editable: false });
    detail.plan.decisions.push({ ...detail.plan.decisions[0], id: "D-9", targetId: "meta-location", targetLabel: "촬영 위치 정보", scope: "metadata", method: "remove", shape: undefined, ranges: [], satisfies: [] });
  };
  await openCaseAs(page, (detail) => {
    detail.plan.decisions.find((d: { id: string }) => d.id === "D-1").method = "blur";
    asStoredThen(detail);
  });
  await expect(page.getByRole("button", { name: "감사 요청" })).toBeVisible();
  await pick(page, "D-1");
  await expect(judgment(page).locator('input[name="method-D-1"]')).toHaveCount(2);
  await expect(judgment(page).locator('input[name="method-D-1"]:checked')).toHaveCount(0);
  await expect(judgment(page)).toContainText("저장된 처리 방식 ‘blur’");
  // the stored decision is still drawn as covered: the preview never shows it as the bare picture
  await expect(page.locator(".player-frame .scene .ov-mosaic")).not.toHaveCount(0);

  // the old decision is listed like any other, with the choices there are now and its stored word as it is
  await expect(timelineRows(page).filter({ hasText: "D-9" })).toHaveCount(1);
  await pick(page, "D-9");
  const old = judgment(page);
  await expect(old).toContainText("촬영 위치 정보");
  expect(await old.locator('input[name="method-D-9"]').evaluateAll((inputs) => inputs.map((input) => (input as HTMLInputElement).value))).toEqual(["keep", "mosaic"]);
  await expect(old.locator('input[name="method-D-9"]:checked')).toHaveCount(0);
  await expect(old).toContainText("저장된 처리 방식 ‘remove’");
  await page.getByRole("tab", { name: /사실/ }).click();
  // an old fact that answers no question is shown with the note it was stored with, and cannot be changed here
  const oldFact = page.locator(".facts-editor .fact", { hasText: "예전 사실" });
  await expect(oldFact.locator(".tag")).toHaveText("상황 메모");
  await expect(oldFact).toContainText("메모에 적힌 값");
  await expect(oldFact.locator("select")).toHaveCount(0);

  // the same case as a finished one: its report reads as it was written, the row about the file among the others
  await openCaseAs(page, (detail) => {
    asStoredThen(detail);
    Object.assign(detail, {
      status: "COMPLETED",
      report: {
        finishedAt: new Date().toISOString(),
        elapsedSec: 61,
        costUsd: 0.21,
        output: { filename: "카페_인터뷰.privframe.mov", sizeBytes: 43_934_720, codec: "HEVC Main 10", droppedTags: ["com.apple.quicktime.location.ISO6709"] },
        verification: [{ check: "위치 메타데이터 삭제", original: "태그 1개", output: "남은 태그 없음", verdict: "pass" }],
        script: [
          { start: 5, end: 38, scene: "인터뷰", target: "person-3 얼굴", treatment: "모자이크 (타원)", basis: "REQ-1" },
          { start: 0, end: 72, scene: "파일 전체", target: "촬영 위치 정보", treatment: "삭제", basis: "REQ-5" },
        ],
        history: [],
        notices: ["원본 파일의 촬영 위치 메타데이터는 계획에 따라 출력 파일에서 삭제했습니다."],
        citations: [],
      },
    });
  });
  await expect(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })).toBeVisible();
  await expect(page.locator("section", { has: page.getByRole("heading", { name: "출력 검증" }) }).locator("tbody tr")).toHaveText([/위치 메타데이터 삭제.*통과/]);
  const fileRow = page.locator("table.script tbody tr", { hasText: "촬영 위치 정보" });
  await expect(fileRow.locator("td")).toHaveText([/00:00\.0–01:12\.0/, "파일 전체", "촬영 위치 정보", "삭제", "REQ-5"]);
  await expect(page.locator(".notices")).toContainText("출력 파일에서 삭제했습니다");
  expect(errors).toEqual([]);
});

test("a verification warning completes the case in amber, and a check the profile turned off is said above the table", async ({ page }) => {
  await startSample(page);
  await page.locator('input[name="q-Q3"][value="no"]').check();
  await page.getByRole("button", { name: /답변 보내기/ }).click();
  await page.getByRole("button", { name: "감사 요청" }).click({ timeout: 60_000 });
  await expect(page.getByRole("heading", { name: /감사에서 확인할 사항/ })).toBeVisible({ timeout: 60_000 });
  await applyAll(page);
  await page.getByRole("button", { name: /출력 영상 만들기/ }).click();
  await expect(page.getByRole("heading", { name: /출력 검증 항목 \d+개를 통과했습니다/ })).toBeVisible({ timeout: 60_000 });

  // design 41: a local defect left after one more render is a warning, and the exposure check is off in the demo profile
  await openCaseAs(page, (detail) => {
    Object.assign(detail, { status: "COMPLETED", warnings: ["처리 영역 밖 PSNR-Y / SSIM"] });
    for (const row of detail.report.verification) {
      if (row.check === "처리 영역 밖 PSNR-Y / SSIM") Object.assign(row, { verdict: "warn", note: "기준 미달 1프레임 (346) · 훼손 면적 최대 0.18%" });
      if (row.check.startsWith("모자이크한 대상의 노출")) Object.assign(row, { verdict: "info", output: "실시 안 함 (이 설정에서 끔)", note: undefined });
    }
  });
  await expect(resultStateWord(page)).toHaveText("완료 · 검증 경고 1");
  await expect(resultState(page)).toHaveClass(/is-warned/);
  await expect(page.getByRole("heading", { name: "출력 검증에서 경고가 나왔습니다" })).toBeVisible();
  await expect(page.locator(".result .error-state")).toHaveCount(0); // no failure banner
  const verification = page.locator("section", { has: page.getByRole("heading", { name: "출력 검증" }) });
  const quality = verification.locator("tbody tr", { hasText: "처리 영역 밖 PSNR-Y / SSIM" });
  await expect(quality).toHaveClass(/is-warned/);
  await expect(quality.locator(".verdict-warn")).toHaveText("경고");
  await expect(verification.locator(".verdict-fail")).toHaveCount(0);
  await expect(verification).toContainText("모자이크한 대상을 다시 찾는 검사를 하지 않았습니다");
  await expect(verification.locator("tbody tr", { hasText: "모자이크한 대상의 노출" }).locator(".verdict-info")).toHaveText("참고");
});

/* ---------- fork home (design 46, stage 5): what the home does with a video, kept through the redesign ---------- */

test("a file that is not a video is refused by name, and the upload area stays to choose again", async ({ page }) => {
  await page.goto("/");
  await newCase(page).locator('input[type="file"]').setInputFiles({ name: "회의록.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await expect(newCase(page).getByRole("alert")).toHaveText('"회의록.txt"은(는) 영상 파일이 아닙니다. MP4·MOV·MKV 파일을 골라 주세요.');
  await expect(uploadArea(page)).toBeVisible();
  await expect(chosenSource(page)).toHaveCount(0);
  await expect(startButton(page)).toHaveCount(0);
  // a video chosen after it clears the refusal
  await newCase(page).locator('input[type="file"]').setInputFiles({ name: "clip.mp4", mimeType: "video/mp4", buffer: Buffer.from("not really a video") });
  await expect(newCase(page).getByRole("alert")).toHaveCount(0);
  await expect(chosenSource(page).locator(".source-name")).toHaveText("clip.mp4");
});

test("분석 시작 becomes available after selecting a video", async ({ page }) => {
  await page.goto("/");
  await expect(startButton(page)).toHaveCount(0);
  await expect(newCase(page)).not.toContainText("영상을 먼저 고르세요.");
  await expect(newCase(page).locator('input[type="file"]')).toHaveAccessibleName("영상 파일 선택");
  await newCase(page).getByRole("button", { name: /예시 영상/ }).click();
  await expect(startButton(page)).toBeEnabled();
  await expect(startButton(page)).toHaveAccessibleDescription("");
});

test("an upload says it is going up, and one the server refuses says why and keeps the video to try again", async ({ page }) => {
  // the upload itself belongs to the real backend: this page is told it talks to one, and the server's answer is made up here
  await page.route("**/api/config", (route) => route.fulfill({ json: { backend: "real", sampleAvailable: false } }));
  let answer: () => void = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route("**/api/cases", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    await held;
    await route.fulfill({ status: 413, json: { detail: "영상이 5분을 넘습니다. 5분 이하로 잘라서 올려 주세요." } });
  });
  await reportsBodySent(page);
  await page.goto("/");
  await expect(newCase(page).getByRole("button", { name: /예시 영상/ })).toHaveCount(0); // this server has no example video
  await newCase(page).locator('input[type="file"]').setInputFiles({ name: "clip.mp4", mimeType: "video/mp4", buffer: Buffer.from("not really a video") });
  await startButton(page).click();

  // while the browser sends it: the browser's own count
  const going = newCase(page).locator(".upload-progress");
  await expect(going).toHaveAttribute("role", "status");
  await expect(going).toContainText("영상을 올리는 중입니다.");
  await expect(going.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");

  // once it has left the browser and is with the server: said in words, the form is held, and no number is shown that nothing measures
  await bodySent(page);
  await expect(going).toContainText("올렸습니다. 서버가 영상을 확인하고 있습니다.");
  await expect(going).not.toContainText("%");
  await expect(going.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  await expect(startButton(page)).toBeDisabled();
  await expect(chosenSource(page).getByRole("button", { name: "영상 변경" })).toBeDisabled();

  answer();
  await expect(newCase(page).getByRole("alert")).toHaveText("영상이 5분을 넘습니다. 5분 이하로 잘라서 올려 주세요.");
  await expect(going).toHaveCount(0);
  await expect(chosenSource(page).locator(".source-name")).toHaveText("clip.mp4");
  await expect(startButton(page)).toBeEnabled();
  await expect(chosenSource(page).getByRole("button", { name: "영상 변경" })).toBeEnabled();
  await expect(page).toHaveURL(/\/$/);
});
